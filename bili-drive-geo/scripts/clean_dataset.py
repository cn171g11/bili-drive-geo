#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clean_dataset.py — 数据集级 OCR 清洗、跨表一致性重建与交付门禁（仅标准库）。

职责：
  1. 调用 ocr_clean.clean_text 做确定性 OCR 错字归一化，并在此基础上处理高速 HUD 面板的结构问题：
     - HUD 里程换路边界单秒尖峰（同段左侧多点最小二乘外推修正）；
     - sec.top 预告面板错字/竖排交错/编号误读/距离粘连/桥名混入/P 图标误标；
     - 未能确认出口编号的面板不加“出口 N”前缀，按牌面原样文字展示，记录到 sec.top_suspect 与复核队列，绝不编造桩号或编号。
  2. 重建跨表一致性：sec.top / sec.bridge 与 hudTop 同步；sec.limit / sec.district 与 limits / regions 同步；
     exits 的 hud / hudPass 与对应时刻 sec.hud 对齐；segdefs 的 t0/t1、km0/km1、lo/hi、hud0/hud1 与 sec 对齐。
  3. 提供 --check 门禁：检查数据一致性及 HTML 静态文案/脚本中的硬编码统计（时长 mm:ss、无据帧数、分 P 数、OSM 节点数、分段数、锚点数）。
  4. 提供 patch_reference_html：把同版式参考 HTML 的 window.__DATA__ 与硬编码文案/表头替换为清洗后数据与准确口径。

命令行：
  python clean_dataset.py --selftest
  python clean_dataset.py --dataset raw.json --output clean.json --report ocr_clean_report.json --review-out ocr_review_queue.json
  python clean_dataset.py --check --dataset clean.json --html viewer.html
  python clean_dataset.py --reference-html ref.html --patched-html out.html --dataset clean.json
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from ocr_clean import clean_text, detect_ocr_suspects

ROAD_REF_FULL_RE = re.compile(r"^[GS]\d{1,4}$")
DIST_TAIL_RE = re.compile(r"(\d+(?:\.\d+)?)\s*km\s*$", re.I)
BARE_KM_TAIL_RE = re.compile(r"(?:\s|^)km\s*$", re.I)
BRIDGE_HINT_RE = re.compile(r"桥|隧道|米")
OSM_EXIT_NUM_RE = re.compile(r"出口\s*(\d+)[A-Za-z]?")
HUD_STAKE_RE = re.compile(r"HUD 里程\s*[0-9.]+\s*→\s*[0-9.]+\s*km")
P_ICON_JUNK_RE = re.compile(r"^P[A-Z]{0,3}X$")
SMALL_K_FRAG_RE = re.compile(r"^\d{1,3}\s*k$", re.I)
JUNK_LABEL_TOKEN_RE = re.compile(r"^[wW][yY*]?[mM0-9]*$")
ROAD_CAPTION_RE = re.compile(r"^(?:杭绍甬高速|沪昆高速|沈海高速)\s+")


def _sec_km(sec: Dict[str, Any]) -> List[float]:
    km = sec.get("km")
    if isinstance(km, list) and km:
        return km
    return sec.get("s") or []


def _fmt_dist(d: float) -> str:
    if abs(d - round(d)) < 1e-6:
        return str(int(round(d)))
    return "%.1f" % d


def _fmt_hud_label(h: Any) -> str:
    if h is None:
        return ""
    return "K%.1f" % float(h)


def _fmt_stake(h: Any) -> str:
    """把 0.1 km 精度读数转为 Kxx+xxx 桩号格式。"""
    if h is None:
        return ""
    total_m = int(round(float(h) * 10)) * 100
    km, rem = divmod(total_m, 1000)
    return "K%d+%03d" % (km, rem)


def _linear_fit(xs: List[float], ys: List[float]) -> Tuple[float, float]:
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den <= 1e-12:
        return my, 0.0
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
    inter = my - slope * mx
    return inter, slope


def _is_numeric_series(arr: Any) -> bool:
    """判断序列是否为数值型（None/空串忽略）；用于区分『HUD 桩号数字序列』与『HUD 文本摘要序列』两种版式。"""
    if not isinstance(arr, (list, tuple)):
        return False
    seen = 0
    for x in arr:
        if x is None or x == "":
            continue
        if isinstance(x, bool):
            return False
        if isinstance(x, (int, float)):
            seen += 1
            continue
        try:
            float(str(x))
            seen += 1
        except (TypeError, ValueError):
            return False
    return seen > 0


def is_panel_layout(D: Dict[str, Any]) -> bool:
    """是否为 G92 面板版式（sec.hud 为 0.1km 桩号数值序列、sec.top 为『出口 N / P』面板 token）。
    其他 HUD 风格（sec.hud 为文本摘要、sec.top 为整句）返回 False，清洗与门禁走通用分支，避免误改/误报。"""
    sec = D.get("sec") or {}
    meta = D.get("meta") or {}
    layout = meta.get("hud_layout")
    if layout:
        return str(layout) in ("panel_v1", "panel")
    return _is_numeric_series(sec.get("hud") or [])


def find_hud_spikes(sec: Dict[str, Any]) -> List[Dict[str, Any]]:
    """检测同一路段内、左侧相邻点线性趋势无法解释的单秒离群读数（换路边界错贴等）。"""
    hud = sec.get("hud") or []
    seg = sec.get("seg") or []
    out: List[Dict[str, Any]] = []
    if not _is_numeric_series(hud):
        return out
    for t, h in enumerate(hud):
        if h is None or h == "":
            continue
        try:
            hv = float(h)
        except (TypeError, ValueError):
            continue
        xs: List[float] = []
        ys: List[float] = []
        u = t - 1
        while u >= 0 and t - u <= 15 and len(xs) < 4:
            seg_ok = (not seg) or (seg[u] == seg[t])
            hu = hud[u]
            if hu is not None and hu != "" and seg_ok:
                try:
                    yv = float(hu)
                except (TypeError, ValueError):
                    break
                xs.insert(0, float(u))
                ys.insert(0, float(yv))
            elif len(xs) >= 2:
                break
            u -= 1
        if len(xs) < 3:
            continue
        inter, slope = _linear_fit(xs, ys)
        if abs(slope) >= 2.0:
            continue
        pred = inter + slope * t
        if abs(hv - pred) > 3.0:
            out.append({"t": t, "old": h, "new": round(pred, 2)})
    return out


def clean_hud_spikes(sec: Dict[str, Any]) -> List[Dict[str, Any]]:
    spikes = find_hud_spikes(sec)
    hud = sec.get("hud") or []
    for item in spikes:
        hud[item["t"]] = item["new"]
    return spikes


def _clean_panel_label(label: str, is_service: bool = False) -> str:
    s = label or ""
    s = s.replace("2Okm", "20km")
    s = re.sub(r"(\d)O(?=\s*km\b)", r"\g<1>0", s)
    s = re.sub(r"\[([GS]\d{1,4})\]", r"\1", s)
    s = ROAD_CAPTION_RE.sub("", s)
    words = [w for w in s.split() if w and not JUNK_LABEL_TOKEN_RE.match(w)]
    s = " ".join(words)
    if "施工封闭" in s:
        s = re.sub(r"[（(]+\s*施工封闭\s*[)）]*", "（施工封闭）", s)
        s = re.sub(r"\s+（", "（", s)
    return s.strip()


def _recover_road_bracket(text_label: str, local_voc: Counter) -> str:
    """借助当前时刻附近的路线盾牌候选恢复 G922] / G152] 等被截断的括号噪声，唯一匹配才替换。"""
    words = text_label.split()
    changed = False
    out: List[str] = []
    for w in words:
        m = re.match(r"^([GS])(\d{1,3})\]$", w)
        if m:
            prefix = m.group(1) + m.group(2)
            cands = sorted({r for r in local_voc if r.startswith(prefix)})
            if len(cands) == 1:
                out.append(cands[0])
                changed = True
                continue
        m2 = re.match(r"^G(\d{3})$", w)
        if m2 and w not in local_voc:
            cands = sorted({r for r in local_voc if r.startswith(w)})
            if len(cands) == 1:
                out.append(cands[0])
                changed = True
                continue
        out.append(w)
    if not changed:
        return text_label
    return " ".join(out)


def _shield_voc(sec: Dict[str, Any], segdefs: Sequence[Dict[str, Any]], t: int) -> Counter:
    voc: Counter = Counter()
    shields = sec.get("shield") or []
    n = len(shields)
    lo = max(0, t - 40)
    hi = min(n, t + 41)
    for u in range(lo, hi):
        for ref in re.findall(r"[GS]\d{1,4}", str(shields[u] or "")):
            voc[ref] += 1
    seg_arr = sec.get("seg") or []
    if t < len(seg_arr) and segdefs:
        sg_idx = seg_arr[t]
        if isinstance(sg_idx, int) and 0 <= sg_idx < len(segdefs):
            for ref in re.findall(r"[GS]\d{1,4}", str(segdefs[sg_idx].get("shield") or "")):
                voc[ref] += 1
    return voc


def _clean_exit_body(body: str, local_voc: Counter) -> Tuple[str, Optional[float], bool, List[str]]:
    """返回 (label, dist_km 或 None, 是否丢失误距离数字的裸 km, 规则说明)。"""
    rules: List[str] = []
    s = body.strip()
    missing_dist = False
    m = DIST_TAIL_RE.search(s)
    if m:
        dist: Optional[float] = float(m.group(1))
        label = s[:m.start()].strip()
    else:
        dist = None
        label = s
        if BARE_KM_TAIL_RE.search(s):
            label = BARE_KM_TAIL_RE.sub("", s).strip()
            missing_dist = True
            rules.append("距离裸 km 缺少数值")

    if " 乐" in label and label.endswith("乐"):
        label = label[:-2].rstrip()
        rules.append("去除距离前误识汉字 乐")
    if " " in label:
        head_w, tail_tok = label.rsplit(" ", 1)
        if len(tail_tok) == 1 and tail_tok == "东" and head_w.endswith("东"):
            label = head_w
            rules.append("去除粘连重复地名尾字")

    label = _clean_panel_label(label, is_service=False)
    recovered = _recover_road_bracket(label, local_voc)
    if recovered != label:
        rules.append("上下文盾牌恢复路号:%s→%s" % (label, recovered))
        label = recovered

    dm = re.search(r"(\d+)$", label)
    if dm and dist is not None and dm.group(1) == _fmt_dist(dist):
        label = label[:dm.start()].rstrip()
        rules.append("去除出口名后粘连的重复距离数字")
    label = re.sub(r"\s{2,}", " ", label).strip()
    return label, dist, missing_dist, rules


def _clean_service_body(body: str) -> Tuple[str, Optional[float], int]:
    """解析 P 服务区面板：返回 (名称, 距离 km 或 None, 候选距离个数)。名称可能为空或为纯路号。"""
    s = body.strip()
    s = s.replace("2Okm", "20km")
    s = re.sub(r"(\d)O(?=\s*km\b)", r"\g<1>0", s)
    s = re.sub(r"\s+[A-Za-z](?=\s*km\b)", "", s)
    dists = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*km", s)]
    name_part = re.sub(r"\s*\d+(?:\.\d+)?\s*km", " ", s)
    name_part = re.sub(r"km\b", " ", name_part, flags=re.I)
    name = _clean_panel_label(name_part, is_service=True)
    name = re.sub(r"\s+[A-Za-z]$", "", name).strip()
    if "南 岸" not in name and "南岸" in name and "施工封闭" in name:
        rest = name.replace("南岸", "").replace("施工封闭", "")
        rest = re.sub(r"[（()）\s]", "", rest)
        if not rest:
            name = "南岸（施工封闭）"
    if not name:
        if dists:
            d_val = min(dists)
        else:
            d_val = None
        return ("", d_val, len(dists))
    if len(dists) <= 1:
        if dists:
            d_val = dists[0]
        else:
            d_val = None
        return (name, d_val, len(dists))
    return (name, None, len(dists))


def _join_tokens(tokens: Sequence[str]) -> str:
    out: List[str] = []
    seen = set()
    for tok in tokens:
        tok = tok.strip()
        if tok and tok not in seen:
            seen.add(tok)
            out.append(tok)
    return " ｜ ".join(out)


def clean_sec_top(sec: Dict[str, Any], segdefs: Sequence[Dict[str, Any]],
                  exits_list: Sequence[Dict[str, Any]]) -> Tuple[List[str], List[str], Dict[str, Any]]:
    """清洗 sec.top，返回 (新 top 数组, 每秒 top_suspect 秒索引数组, 统计与样例信息 dict)。

    同步把桥梁/隧道/长度标签写入 sec.bridge（原地扩展 sec 字典，保持与 top 等长）。
    """
    n = len(sec.get("top") or [])
    if n == 0:
        return [], [], {}
    km = _sec_km(sec)
    seg_of = sec.get("seg") or []
    raw_top = list(sec.get("top") or [])
    prev_bridge = sec.get("bridge")
    has_prev_bridge = isinstance(prev_bridge, list) and len(prev_bridge) == n

    items: List[Dict[str, Any]] = []
    bridges: List[List[str]] = [[] for _ in range(n)]
    row_suspect = [False] * n
    stats = {
        "hud_spikes_fixed": 0,
        "text_typos_fixed": 0,
        "exit_num_fixed": 0,
        "exit_num_filled": 0,
        "label_voted": 0,
        "dist_filled_or_fixed": 0,
        "bridge_moved": 0,
        "panels_unnumbered": 0,
        "panels_dropped_garbage": 0,
        "dedup_tokens": 0,
        "p_misclass_reclassed": 0,
        "multi_p_resolved": 0,
        "top_suspect_seconds": 0,
    }
    num_fix_samples: List[Dict[str, Any]] = []
    prev_suspect_init = set(sec.get("top_suspect") or [])
    prev_suspect_set = prev_suspect_init

    # Pass A：逐 token 结构解析
    for t in range(n):
        raw_line = str(raw_top[t] or "")
        local_voc = _shield_voc(sec, segdefs, t)
        toks = [x.strip() for x in re.split(r"[｜|]", raw_line) if x.strip()]
        for tok in toks:
            c, chg = clean_text(tok)
            if chg:
                stats["text_typos_fixed"] += 1
            if not c:
                continue
            # 已有 bridge 字段且该 token 不在 top（二次清洗幂等）时不会出现在 toks 中，下面统一合并
            if c.startswith("出口"):
                rest = c[2:].strip()
                m = re.match(r"^(\d+|\?)\s*(.*)$", rest)
                if m:
                    num_s = m.group(1)
                    body = m.group(2).strip()
                else:
                    num_s = "?"
                    body = rest
                label, dist, missing_dist, rules = _clean_exit_body(body, local_voc)
                num_val: Optional[str] = None if num_s == "?" else num_s
                items.append({
                    "t": t, "kind": "exit", "num": num_val, "orig_num": num_s,
                    "label": label, "dist": dist, "missing_dist": missing_dist,
                    "raw": tok, "rules": rules, "suspect": False,
                })
            elif c.startswith("P"):
                body = c[1:].strip()
                name, dist, dcand = _clean_service_body(body)
                items.append({
                    "t": t, "kind": "service", "num": None, "orig_num": None,
                    "label": name, "dist": dist, "dist_cands": dcand,
                    "raw": tok, "rules": [], "suspect": False,
                })
            else:
                if t not in prev_suspect_set and BRIDGE_HINT_RE.search(c):
                    btxt = re.sub(r"(\D)\s*(\d+(?:\.\d+)?米)$", r"\1 \2", c)
                    bridges[t].append(btxt)
                    stats["bridge_moved"] += 1
                else:
                    # 非“出口/P”前缀也非桥梁的面板文本（含首轮的未编号预告残串）：保留在 top 并标待核
                    items.append({
                        "t": t, "kind": "panel", "num": None, "orig_num": None,
                        "label": c, "dist": None, "raw": tok, "rules": ["非标准面板/提示文本"],
                        "suspect": True, "already_panel_str": True,
                    })

    # 二次清洗幂等保护：已清洗过的行中，sec.top 里已不含桥名，现有 sec.bridge 必须保留并合并
    if has_prev_bridge:
        for t in range(n):
            for b in str(prev_bridge[t] or "").split("｜"):
                b = b.strip()
                if b and b not in bridges[t]:
                    bridges[t].append(b)

    by_t: List[List[int]] = [[] for _ in range(n)]
    for idx, it in enumerate(items):
        by_t[it["t"]].append(idx)

    # 服务区同屏多 P 消歧与纯路号 P 误标处理
    p_global_freq: Counter = Counter()
    for it in items:
        if it["kind"] == "service" and it["label"] and not ROAD_REF_FULL_RE.match(it["label"]):
            p_global_freq[it["label"]] += 1

    for t in range(n):
        svc_idxs = [i for i in by_t[t] if items[i]["kind"] == "service"]
        if not svc_idxs:
            continue
        non_road_svcs = [i for i in svc_idxs if items[i]["label"] and not ROAD_REF_FULL_RE.match(items[i]["label"])]
        keep_svc: Optional[int] = None
        if non_road_svcs:
            keep_svc = max(non_road_svcs, key=lambda i: p_global_freq[items[i]["label"]])
        for i in svc_idxs:
            it = items[i]
            name = it["label"]
            if not name:
                near_names = set()
                for u in range(max(0, t - 5), min(n, t + 6)):
                    if u == t:
                        continue
                    for j in by_t[u]:
                        o = items[j]
                        if o["kind"] == "service" and o["label"] and not ROAD_REF_FULL_RE.match(o["label"]):
                            near_names.add(o["label"])
                if len(near_names) == 1:
                    it["label"] = next(iter(near_names))
                    stats["label_voted"] += 1
                else:
                    it["drop"] = True
                    row_suspect[t] = True
                    stats["panels_dropped_garbage"] += 1
                    continue
            if ROAD_REF_FULL_RE.match(it["label"]):
                it["kind"] = "panel_exit"
                it["num"] = None
                it["orig_num"] = None
                stats["p_misclass_reclassed"] += 1
                continue
            if keep_svc is not None and i != keep_svc:
                # HUD 同一时刻只有一块白底 P 服务区框；非主 P 多为相邻预告框被误贴 P，改判为方向面板
                it["kind"] = "panel_exit"
                it["num"] = None
                it["orig_num"] = None
                stats["multi_p_resolved"] += 1
                stats["p_misclass_reclassed"] += 1

    # 多候选距离的 P 面板：用 ±15s 同名邻居期望距离挑选
    for idx, it in enumerate(items):
        if it.get("kind") != "service" or it.get("drop") or it.get("dist") is not None:
            continue
        t = it["t"]
        label = it["label"]
        raw_ds = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*km", it["raw"])]
        neigh_d: List[float] = []
        for u in range(max(0, t - 15), min(n, t + 16)):
            if u == t:
                continue
            for j in by_t[u]:
                o = items[j]
                if o["kind"] == "service" and o["label"] == label and o.get("dist") is not None:
                    d_u = float(o["dist"]) - (km[t] - km[u]) if km else float(o["dist"])
                    neigh_d.append(d_u)
        if raw_ds:
            exp_d = sorted(neigh_d)[len(neigh_d) // 2] if neigh_d else None
            if exp_d is not None:
                chosen = min(raw_ds, key=lambda d: abs(d - exp_d))
            else:
                chosen = raw_ds[-1]
            it["dist"] = chosen
            stats["dist_filled_or_fixed"] += 1
        else:
            row_suspect[t] = True

    # 建立按编号 / 按标签的索引用于多帧投票（便于重复调用时基于当前 items）
    by_num: Dict[str, List[int]] = {}
    for idx, it in enumerate(items):
        if it["kind"] in ("exit", "panel_exit") and it["num"]:
            by_num.setdefault(it["num"], []).append(idx)

    # Pass B：同编号窗口内标签众数投票（修正“石湖荡 新浜”串列、“59]”、“G1504]”、缺字空标签等）
    for idx, it in enumerate(items):
        if it["kind"] not in ("exit", "panel_exit") or not it["num"] or it.get("drop"):
            continue
        t = it["t"]
        num = it["num"]
        cand_idx = [j for j in by_num.get(num, []) if j != idx and abs(items[j]["t"] - t) <= 25]
        same_seg = [j for j in cand_idx if not seg_of or seg_of[items[j]["t"]] == seg_of[t]]
        pool = same_seg if len(same_seg) >= 3 else cand_idx
        cnt: Counter = Counter(items[j]["label"] for j in pool if items[j]["label"])
        if not cnt:
            continue
        modal, mc = cnt.most_common(1)[0]
        cur_l = it["label"]
        cur_l_cnt = cnt.get(cur_l, 0)
        latin_junk = bool(re.search(r"[A-Za-z]{2,}", cur_l)) and not ROAD_REF_FULL_RE.match(cur_l)
        label_suspicious = ("[" in cur_l or "]" in cur_l or not cur_l or latin_junk)
        if label_suspicious and cur_l_cnt == 0 and mc >= 3 and cur_l != modal:
            it["label"] = modal
            stats["label_voted"] += 1

    # 重建标签索引（供 ? 编号恢复与错误编号纠正）
    by_label: Dict[str, List[int]] = {}
    for idx, it in enumerate(items):
        if it["kind"] in ("exit", "panel_exit") and it["num"] and it["label"] and not it.get("drop"):
            by_label.setdefault(it["label"], []).append(idx)

    def _dist_ok(it_e: Dict[str, Any], s: Dict[str, Any], tol: float = 1.2) -> bool:
        if it_e.get("dist") is None or s.get("dist") is None or not km:
            return True
        u = s["t"]
        t = it_e["t"]
        expected_s = it_e["dist"] - (km[u] - km[t])
        return abs(s["dist"] - expected_s) <= tol

    # Pass C：恢复“出口 ?”编号（严格唯一 + 距离一致性，恢复不了就不加出口前缀）
    for idx, it in enumerate(items):
        if it["kind"] not in ("exit", "panel_exit") or it["num"] or it.get("drop"):
            continue
        t = it["t"]
        label = it["label"]
        if label and not ROAD_REF_FULL_RE.match(label):
            pool = [j for j in by_label.get(label, []) if abs(items[j]["t"] - t) <= 45]
            same_seg = [j for j in pool if not seg_of or seg_of[items[j]["t"]] == seg_of[t]]
            cand_pool = same_seg if same_seg else pool
            matched = [j for j in cand_pool if _dist_ok(it, items[j])]
            votes: Counter = Counter(items[j]["num"] for j in matched)
            if it.get("dist") is None:
                min_votes = 2
            else:
                min_votes = 1
            if len(votes) == 1 and sum(votes.values()) >= min_votes:
                cand_num = next(iter(votes))
                used_nums = {
                    items[j]["num"]
                    for j in by_t[t]
                    if items[j]["kind"] in ("exit", "panel_exit")
                    and items[j]["num"]
                    and not items[j].get("drop")
                }
                if cand_num not in used_nums:
                    it["num"] = cand_num
                    stats["exit_num_filled"] += 1
        if not it["num"]:
            # 标签为空时尝试从相邻秒同槽位且距离匹配的面板恢复标签与编号
            if not label and it.get("dist") is not None:
                slot_candidates = Counter()
                for u in range(max(0, t - 8), min(n, t + 9)):
                    if u == t:
                        continue
                    my_exit_like = [i for i in by_t[t] if items[i]["kind"] in ("exit", "panel_exit") and not items[i].get("drop")]
                    pos = my_exit_like.index(idx) if idx in my_exit_like else 0
                    other_exit_like = [i for i in by_t[u] if items[i]["kind"] in ("exit", "panel_exit") and not items[i].get("drop")]
                    for delta in (0, -1, 1):
                        p2 = pos + delta
                        if 0 <= p2 < len(other_exit_like):
                            o = items[other_exit_like[p2]]
                            if o["num"] and o["label"] and _dist_ok(it, o, tol=1.2):
                                slot_candidates[(o["num"], o["label"])] += 1
                if len(slot_candidates) == 1:
                    (n_val, l_val), votes = next(iter(slot_candidates.items()))
                    if votes >= 2:
                        it["num"] = n_val
                        it["label"] = l_val
                        stats["exit_num_filled"] += 1

    # Pass C2：纠正少数派/孤立错误出口号（如 96/961 瓜沥、3018 G1504、首秒 50 大港）
    # 先按 (label) 建立修正后索引
    by_label2: Dict[str, List[int]] = {}
    for idx, it in enumerate(items):
        if it["kind"] == "exit" and it["num"] and it["label"]:
            by_label2.setdefault(it["label"], []).append(idx)

    osm_num_by_name: Dict[str, str] = {}
    osm_entry_by_name: Dict[str, Dict[str, Any]] = {}
    for x in exits_list or []:
        if not isinstance(x, dict) or x.get("kind") != "exit":
            continue
        name = str(x.get("name") or "").strip()
        osm_txt = str(x.get("osm") or "")
        m_osm = OSM_EXIT_NUM_RE.search(osm_txt)
        if name and m_osm and name not in osm_num_by_name:
            osm_num_by_name[name] = m_osm.group(1)
            osm_entry_by_name[name] = x

    for idx, it in enumerate(items):
        if it["kind"] != "exit" or not it["num"] or it.get("drop"):
            continue
        t = it["t"]
        label = it["label"]
        if not label:
            row_suspect[t] = True
            continue
        pool = [j for j in by_label2.get(label, []) if j != idx and abs(items[j]["t"] - t) <= 25]
        same_seg = [j for j in pool if not seg_of or seg_of[items[j]["t"]] == seg_of[t]]
        use_pool = same_seg if same_seg else pool
        matched = [j for j in use_pool if _dist_ok(it, items[j])]
        votes: Counter = Counter(items[j]["num"] for j in matched)
        cur_votes = votes.get(it["num"], 0)
        replaced = False
        new_num = it["num"]
        if votes:
            best_num, best_v = votes.most_common(1)[0]
            if best_num != it["num"] and best_v >= 4 and best_v >= 4 * max(1, cur_votes):
                new_num = best_num
                replaced = True
        if not replaced and cur_votes == 0 and it["num"] in (it.get("orig_num") or ""):
            pair_self_cnt = sum(1 for j in pool if items[j]["num"] == it["num"])
            osm_num = osm_num_by_name.get(label)
            if osm_num and osm_num != it["num"] and pair_self_cnt == 0 and it.get("dist") is None:
                x_osm = osm_entry_by_name.get(label) or {}
                ek = x_osm.get("km")
                near_ok = True
                if isinstance(ek, (int, float)) and km:
                    near_ok = abs(float(ek) - float(km[t])) <= 3.5
                if near_ok:
                    new_num = osm_num
                    replaced = True
        if replaced:
            old_num = it["num"]
            it["num"] = new_num
            stats["exit_num_fixed"] += 1
            if len(num_fix_samples) < 100:
                num_fix_samples.append({"t": t, "label": label, "old": old_num, "new": new_num, "raw": it["raw"]})

    # Pass D：裸 km 距离数值补全（±10s 同编号同标签邻居递推一致时）
    by_nl: Dict[Tuple[str, str], List[int]] = {}
    for idx, it in enumerate(items):
        if it["kind"] == "exit" and it["num"] and it.get("dist") is not None and not it.get("drop"):
            by_nl.setdefault((it["num"], it["label"]), []).append(idx)
    for idx, it in enumerate(items):
        if it.get("missing_dist"):
            t = it["t"]
            ests: List[float] = []
            for j in by_nl.get((it["num"], it["label"]), []):
                u = items[j]["t"]
                if 0 < abs(u - t) <= 10:
                    ests.append(float(items[j]["dist"]) - (km[t] - km[u]))
            if len(ests) >= 2 and (max(ests) - min(ests)) <= 2.5:
                it["dist"] = max(0.0, float(round(sum(ests) / len(ests))))
                stats["dist_filled_or_fixed"] += 1
            else:
                row_suspect[t] = True

    # 组装每秒输出
    for t in range(n):
        if t in prev_suspect_init:
            row_suspect[t] = True
    new_top: List[str] = []
    new_bridge: List[str] = []
    suspect_seconds: List[int] = []
    for t in range(n):
        out_toks: List[str] = []
        seen_keys = set()
        for idx in by_t[t]:
            it = items[idx]
            if it.get("drop"):
                continue
            kind = it["kind"]
            label = it["label"]
            dist = it.get("dist")
            dist_txt = (" " + _fmt_dist(dist) + "km") if dist is not None else ""
            if kind == "service":
                key = ("P", label)
                if key in seen_keys:
                    stats["dedup_tokens"] += 1
                    continue
                seen_keys.add(key)
                out_toks.append("P " + label + dist_txt)
            elif kind in ("exit", "panel_exit") and it["num"]:
                key = ("exit", str(it["num"]))
                if key in seen_keys:
                    stats["dedup_tokens"] += 1
                    continue
                seen_keys.add(key)
                out_toks.append(("出口 " + str(it["num"]) + " " + label).rstrip() + dist_txt)
            else:
                if kind == "panel" and it.get("already_panel_str"):
                    panel_txt = label
                else:
                    panel_txt = (label + dist_txt).strip()
                if panel_txt and len(label.strip()) >= 2 and re.search(r"[一-鿿A-Za-z]", label):
                    row_suspect[t] = True
                    key = ("panel", panel_txt)
                    if key in seen_keys:
                        stats["dedup_tokens"] += 1
                    else:
                        seen_keys.add(key)
                        out_toks.append(panel_txt)
                        stats["panels_unnumbered"] += 1
                else:
                    row_suspect[t] = True
                    stats["panels_dropped_garbage"] += 1

        joined_top = _join_tokens(out_toks)
        safe_toks = []
        for tok in [x.strip() for x in joined_top.split("｜") if x.strip()]:
            iss = detect_ocr_suspects(tok)
            if "?" in tok or iss:
                row_suspect[t] = True
                stats["panels_dropped_garbage"] += 1
                continue
            safe_toks.append(tok)
        new_top.append(_join_tokens(safe_toks))
        new_bridge.append(_join_tokens(bridges[t]))
        if row_suspect[t]:
            suspect_seconds.append(t)

    sec["top"] = new_top
    sec["bridge"] = new_bridge
    sec["top_suspect"] = suspect_seconds
    stats["top_suspect_seconds"] = len(suspect_seconds)
    info = {"stats": stats, "num_fix_samples": num_fix_samples}
    return new_top, suspect_seconds, info


def rebuild_hudtop(sec: Dict[str, Any]) -> List[Dict[str, Any]]:
    """按 (shield, top, bridge) 连续相同分组重建 hudTop，保证区间内每一秒与 sec 完全一致。"""
    n = len(sec.get("top") or [])
    hud = sec.get("hud") or []
    km = _sec_km(sec)
    lat = sec.get("lat") or []
    lon = sec.get("lon") or []
    shield = sec.get("shield") or []
    top = sec.get("top") or []
    bridge = sec.get("bridge") or [""] * n
    t_arr = sec.get("t") or list(range(n))
    suspect_set = set(sec.get("top_suspect") or [])
    out: List[Dict[str, Any]] = []

    i = 0
    while i < n:
        key = (str(shield[i] or "") if i < len(shield) else "",
               str(top[i] or ""),
               str(bridge[i] or "") if i < len(bridge) else "")
        j = i
        while j + 1 < n:
            kj = (str(shield[j + 1] or "") if j + 1 < len(shield) else "",
                  str(top[j + 1] or ""),
                  str(bridge[j + 1] or "") if j + 1 < len(bridge) else "")
            if kj != key:
                break
            j += 1
        if key[1] or key[2]:
            t0 = int(round(float(t_arr[i])))
            t1 = int(round(float(t_arr[j])))
            h0 = hud[i] if i < len(hud) else None
            tk = [x.strip() for x in key[1].split("｜") if x.strip()]
            exits_s = [x for x in tk if not x.startswith("P ")]
            services_s = [x for x in tk if x.startswith("P ")]
            row = {
                "t0": t0,
                "t1": t1,
                "hud": h0,
                "km": round(float(km[i]), 3) if i < len(km) and km[i] is not None else None,
                "lat": lat[i] if i < len(lat) else None,
                "lon": lon[i] if i < len(lon) else None,
                "shields": key[0],
                "exits": " ｜ ".join(exits_s),
                "services": " ｜ ".join(services_s),
                "bridge": key[2],
                "hudLabel": _fmt_hud_label(h0),
                "hudLabel2": "",
                "top": key[1],
            }
            if any(t in suspect_set for t in range(t0, t1 + 1)):
                row["ocr_suspect"] = True
            out.append(row)
        i = j + 1
    return out


def rebuild_limits_regions(sec: Dict[str, Any], kind: str) -> List[Dict[str, Any]]:
    arr_key = "limit" if kind == "limit" else "district"
    vals = sec.get(arr_key) or []
    if not vals:
        return []
    hud = sec.get("hud") or []
    km = _sec_km(sec)
    lat = sec.get("lat") or []
    lon = sec.get("lon") or []
    t_arr = sec.get("t") or list(range(len(vals)))
    out: List[Dict[str, Any]] = []
    prev_val = None
    for i, v in enumerate(vals):
        vv = str(v or "")
        if vv and vv != prev_val:
            t = int(round(float(t_arr[i])))
            h = hud[i] if i < len(hud) else None
            entry = {
                "t": t,
                "hud": h,
                "km": round(float(km[i]), 3) if i < len(km) and km[i] is not None else None,
                "lat": lat[i] if i < len(lat) else None,
                "lon": lon[i] if i < len(lon) else None,
                "hudLabel": _fmt_hud_label(h),
            }
            if kind == "limit":
                entry["text"] = vv
            else:
                entry["name"] = vv
            out.append(entry)
        prev_val = vv
    return out


def update_exits(exits_list: Sequence[Dict[str, Any]], sec: Dict[str, Any]) -> int:
    hud = sec.get("hud") or []
    if not hud:
        return 0
    n = len(hud)
    changed = 0
    for x in exits_list or []:
        if not isinstance(x, dict):
            continue
        t0 = x.get("t0")
        if t0 is not None:
            i0 = max(0, min(n - 1, int(round(float(t0)))))
            h0 = hud[i0]
            lbl0 = _fmt_hud_label(h0)
            if x.get("hud") != h0 or x.get("hudLabel") != lbl0:
                x["hud"] = h0
                x["hudLabel"] = lbl0
                changed += 1
        t1 = x.get("t1")
        if t1 is not None:
            i1 = max(0, min(n - 1, int(round(float(t1)))))
            h1 = hud[i1]
            lbl1 = _fmt_hud_label(h1)
            x["hudPass"] = h1
            x["hudPassLabel"] = lbl1
    return changed


def align_segdefs(segdefs: Sequence[Dict[str, Any]], sec: Dict[str, Any]) -> int:
    seg_arr = sec.get("seg") or []
    hud = sec.get("hud") or []
    km = _sec_km(sec)
    changed = 0
    if not seg_arr or not km:
        return 0
    for i, sg in enumerate(segdefs or []):
        if not isinstance(sg, dict):
            continue
        ts = [t for t, v in enumerate(seg_arr) if v == i]
        if not ts:
            continue
        t0, t1 = ts[0], ts[-1]
        km0 = round(float(km[t0]), 3)
        km1 = round(float(km[t1]), 3)
        h0 = hud[t0] if t0 < len(hud) else None
        h1 = hud[t1] if t1 < len(hud) else None
        hud0 = _fmt_stake(h0)
        hud1 = _fmt_stake(h1)
        pairs = [("t0", t0), ("t1", t1), ("km0", km0), ("km1", km1),
                 ("lo", km0), ("hi", km1), ("hud_km0", h0), ("hud_km1", h1),
                 ("hud0", hud0), ("hud1", hud1)]
        for k, v in pairs:
            if sg.get(k) != v:
                sg[k] = v
                changed += 1
        desc = str(sg.get("desc") or "")
        if HUD_STAKE_RE.search(desc) and h0 is not None and h1 is not None:
            nd = HUD_STAKE_RE.sub("HUD 里程 %.1f→%.1f km" % (float(h0), float(h1)), desc)
            if nd != desc:
                sg["desc"] = nd
                changed += 1
    return changed


def clean_objects(objects: Sequence[Dict[str, Any]]) -> Tuple[int, int, List[Dict[str, Any]]]:
    changed = 0
    review: List[Dict[str, Any]] = []
    suspect_count = 0
    for i, o in enumerate(objects or []):
        if not isinstance(o, dict):
            continue
        raw = str(o.get("text") or "")
        c, chg = clean_text(raw)
        kept: List[str] = []
        for tok in [x.strip() for x in re.split(r"[｜|]", c) if x.strip()]:
            if P_ICON_JUNK_RE.match(tok) or SMALL_K_FRAG_RE.match(tok):
                continue
            if tok not in kept:
                kept.append(tok)
        nc = " ｜ ".join(kept)
        if not nc:
            nc = c.strip()
        issues = detect_ocr_suspects(nc)
        extra_bad = bool(re.search(r"\bPHX\b|GZHOU|OSHAN|\bwym\b|(^|｜\s*)(甫|海|台|甬)高速|入减速车道|定车道行驶", nc))
        paren_bad = (nc.count("(") != nc.count(")")) or (nc.count("（") != nc.count("）"))
        prev_sus = bool(o.get("ocr_suspect"))
        is_sus = bool(issues or extra_bad or paren_bad or prev_sus)
        if nc != raw or chg or is_sus != prev_sus or is_sus != (o.get("ocr_suspect") is True):
            if nc != raw:
                changed += 1
            o["text"] = nc
        if is_sus:
            o["ocr_suspect"] = True
            suspect_count += 1
            why = list(issues)
            if extra_bad:
                why.append("含英文/残片误读或缺字截断路名串")
            if paren_bad:
                why.append("括号不配对，疑似竖排/双行 OCR 残片")
            if not why:
                why.append("上游标注待核")
            review.append({
                "source": "objects",
                "index": i,
                "t": o.get("t0"),
                "t0": o.get("t0"),
                "t1": o.get("t1"),
                "text": nc,
                "reasons": why,
            })
        elif "ocr_suspect" in o:
            o.pop("ocr_suspect", None)
    return changed, suspect_count, review


def clean_dataset(D_raw: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """清洗主入口，返回 (清洗后新 dataset, report)。report['review'] 供写出 ocr_review_queue.json。"""
    D = copy.deepcopy(D_raw)
    report: Dict[str, Any] = {"stats": {}, "fixes": {}, "review": []}
    sec = D.get("sec")
    if not isinstance(sec, dict) or not sec.get("top") or not is_panel_layout(D_raw):
        meta = D.setdefault("meta", {})
        oc = meta.get("ocr_clean") if isinstance(meta.get("ocr_clean"), dict) else {}
        changed = 0
        for key in ("signs", "objects", "events", "exits"):
            for rec in D.get(key) or []:
                if isinstance(rec, dict):
                    for f in ("text", "title", "desc", "name", "kindLabel", "hudPass"):
                        if isinstance(rec.get(f), str):
                            nc, chg = clean_text(rec[f])
                            if chg:
                                rec[f] = nc
                                changed += 1
        oc["applied"] = True
        oc["script_clean"] = {
            "mode": "generic_text_only",
            "note": "非 G92 面板版式（sec.hud 非数值桩号序列或 sec.top 非面板 token）；仅执行文本级 OCR 清洗，不改写 sec.top / hudTop / limits / regions 跨表结构",
            "text_fixes": changed,
        }
        meta["ocr_clean"] = oc
        report["stats"] = {"text_typos_fixed": changed}
        return D, report

    spikes = clean_hud_spikes(sec)
    report["fixes"]["hud_spikes"] = spikes

    _new_top, suspect_seconds, top_info = clean_sec_top(
        sec, D.get("segdefs") or [], D.get("exits") or []
    )
    stats = dict(top_info["stats"])
    stats["hud_spikes_fixed"] = len(spikes)

    # objects 清洗（含 OCR 错字与待核标注）
    obj_changed, obj_sus_count, obj_review = clean_objects(D.get("objects") or [])
    stats["objects_text_fixed"] = obj_changed
    stats["objects_ocr_suspect"] = obj_sus_count

    # signs / events / exits 基础文本清洗
    basic_fix_cnt = 0
    for s in D.get("signs") or []:
        if isinstance(s, dict) and isinstance(s.get("text"), str):
            nc, chg = clean_text(s["text"])
            if chg:
                s["text"] = nc
                basic_fix_cnt += 1
            if detect_ocr_suspects(nc):
                s["ocr_suspect"] = True
    for e in D.get("events") or []:
        if not isinstance(e, dict):
            continue
        for f in ("title", "desc", "tag"):
            if isinstance(e.get(f), str):
                nc, chg = clean_text(e[f])
                # 核实原帧：桥长标签位于顶部盾牌下方（顶部 HUD 区），非“右侧栏”
                if f == "desc" and "HUD 右侧显示" in nc and ("桥" in nc or "米" in nc):
                    nc = nc.replace("HUD 右侧显示", "HUD 左上盾牌下方显示")
                    chg.append("桥长标签位置描述修正")
                if chg:
                    e[f] = nc
                    basic_fix_cnt += 1
    for x in D.get("exits") or []:
        if isinstance(x, dict):
            for f in ("title", "name", "kindLabel", "distText"):
                if isinstance(x.get(f), str):
                    nc, chg = clean_text(x[f])
                    if chg:
                        x[f] = nc
                        basic_fix_cnt += 1
    stats["other_text_fixed"] = basic_fix_cnt

    # 跨表一致性重建
    hud_top = rebuild_hudtop(sec)
    D["hudTop"] = hud_top
    D["limits"] = rebuild_limits_regions(sec, "limit")
    D["regions"] = rebuild_limits_regions(sec, "region")
    exits_changed = update_exits(D.get("exits") or [], sec)
    seg_changed = align_segdefs(D.get("segdefs") or [], sec)
    stats["hudTop_rows"] = len(hud_top)
    stats["limits_rows"] = len(D["limits"])
    stats["regions_rows"] = len(D["regions"])
    stats["exits_rows_updated"] = exits_changed
    stats["segdefs_fields_updated"] = seg_changed

    # 复核队列（按连续秒合并相同清洗后文本的 top 待核区间，纯状态驱动保证幂等）
    review: List[Dict[str, Any]] = []
    groups: List[Dict[str, Any]] = []
    for t in suspect_seconds:
        key = sec["top"][t]
        if groups and groups[-1]["_key"] == key and groups[-1]["t1"] + 1 == t:
            groups[-1]["t1"] = t
        else:
            groups.append({"_key": key, "t0": t, "t1": t})
    for g in groups:
        t0, t1 = g["t0"], g["t1"]
        review.append({
            "source": "sec.top",
            "t": t0 if t0 == t1 else "%d-%d" % (t0, t1),
            "t0": t0,
            "t1": t1,
            "seconds": t1 - t0 + 1,
            "hud": (sec.get("hud") or [None] * (t0 + 1))[t0] if t0 < len(sec.get("hud") or []) else None,
            "text": sec["top"][t0],
            "reasons": ["含未确认出口编号的面板、已剔除的误读碎片或需人工回看的 HUD 预告内容（未编造出口号）"],
        })
    review.extend(obj_review)
    for s_i, s in enumerate(D.get("signs") or []):
        if isinstance(s, dict) and s.get("ocr_suspect"):
            review.append({"source": "signs", "index": s_i, "t": s.get("t"), "text": s.get("text"), "reasons": detect_ocr_suspects(str(s.get("text") or "")) or ["上游标注待核"]})

    round_fixes = (
        len(spikes)
        + stats["exit_num_fixed"]
        + stats["exit_num_filled"]
        + stats["label_voted"]
        + stats["dist_filled_or_fixed"]
        + stats["p_misclass_reclassed"]
        + stats["text_typos_fixed"]
        + obj_changed
        + basic_fix_cnt
    )
    stats["round_auto_fixes"] = round_fixes
    stats["review_items"] = len(review)

    note = (
        "OCR 错字经 ocr_clean 归一化与多帧投票清洗；换路边界 HUD 单秒尖峰已用同段左邻点线性外推修正；"
        "桥梁/隧道长度标签单独放入 sec.bridge；sec.top 出口编号优先保留 HUD 原显示（部分路段 HUD 圆牌为 3 位编号，"
        "如 G15 段 430/451 对应 OSM 四位编号 1430/1451，口径差异见说明）；编号无法唯一确认的预告面板不加“出口 ?”前缀，"
        "按牌面文字展示并列入 sec.top_suspect 与 ocr_review_queue.json，绝不编造出口号或距离。"
    )
    meta = D.setdefault("meta", {})
    meta["ocr_clean"] = {
        "applied": True,
        "top_suspect_seconds": len(suspect_seconds),
        "objects_ocr_suspect": obj_sus_count,
        "review_items": len(review),
        "note": note,
    }
    report["stats"] = stats
    report["num_fix_samples"] = top_info["num_fix_samples"]
    report["review"] = review
    return D, report


# ---------------------------------------------------------------------------
# 一致性门禁：dataset 与 HTML
# ---------------------------------------------------------------------------

def check_dataset(D: Dict[str, Any]) -> List[Dict[str, str]]:
    issues: List[Dict[str, str]] = []

    def err(code: str, msg: str) -> None:
        issues.append({"level": "error", "code": code, "msg": msg})

    sec = D.get("sec") or {}
    panel = is_panel_layout(D)
    n = len(sec.get("t") or sec.get("s") or sec.get("km") or [])
    hud = sec.get("hud") or []
    hud_numeric = _is_numeric_series(hud)

    if hud_numeric:
        for sp in find_hud_spikes(sec):
            err("hud_spike", "sec.hud 存在未处理的单秒离群值：t=%s %s -> 期望约 %s" % (sp["t"], sp["old"], sp["new"]))

    top = sec.get("top") or []
    suspect_arr = sec.get("top_suspect")
    suspect_set = set(suspect_arr or []) if isinstance(suspect_arr, list) else set()
    if panel:
        for t, s in enumerate(top):
            s = str(s or "")
            if "?" in s:
                err("top_question_mark", "sec.top[%d] 仍含 '?' 占位：%s" % (t, s[:80]))
            iss = detect_ocr_suspects(s)
            if iss:
                err("top_suspect_syntax", "sec.top[%d] 仍含 OCR 结构疑点 %s：%s" % (t, iss, s[:80]))
            for tok in [x.strip() for x in s.split("｜") if x.strip()]:
                if not tok.startswith("出口 ") and not tok.startswith("P ") and t not in suspect_set:
                    err("top_unflagged_unnumbered", "sec.top[%d] 存在未标待核的非出口/P 面板 token：%s" % (t, tok[:60]))
                if re.match(r"^出口 \d+\s*$", tok):
                    err("top_empty_exit_name", "sec.top[%d] 出口名缺失：%s" % (t, tok[:60]))
    else:
        for t, s in enumerate(top):
            s = str(s or "")
            if re.search(r"出口\s*\?", s):
                err("top_question_mark", "sec.top[%d] 仍含『出口 ?』占位：%s" % (t, s[:80]))

    for i, o in enumerate(D.get("objects") or []):
        if not isinstance(o, dict):
            continue
        txt = str(o.get("text") or "")
        if detect_ocr_suspects(txt) and not o.get("ocr_suspect"):
            err("object_unflagged_suspect", "objects[%d] 含疑点但未标 ocr_suspect：%s" % (i, txt[:80]))
        if "PHX" in txt:
            err("object_icon_junk", "objects[%d] 仍含 P 图标误读 PHX" % i)

    # segdefs 对齐
    seg_arr = sec.get("seg") or []
    km = _sec_km(sec)
    segdefs = D.get("segdefs") or []
    if seg_arr and km and segdefs and all(isinstance(x, (int, float)) for x in seg_arr):
        prev_t1: Optional[int] = None
        for i, sg in enumerate(segdefs):
            if not isinstance(sg, dict):
                continue
            t0, t1 = sg.get("t0"), sg.get("t1")
            if t0 is None or t1 is None:
                continue  # 通用版式 segdefs 可只含 lo/hi 与 km 边界，不要求时间字段
            if float(t0) != round(float(t0)) or float(t1) != round(float(t1)):
                err("segdef_time_not_int", "segdefs[%d].t0/t1 非整秒：%s/%s" % (i, t0, t1))
                continue
            i0, i1 = int(round(float(t0))), int(round(float(t1)))
            if i0 > i1 or i1 >= len(seg_arr):
                err("segdef_range", "segdefs[%d] 时间区间越界：%s-%s" % (i, t0, t1))
                continue
            if prev_t1 is not None and i0 <= prev_t1:
                err("segdef_overlap", "segdefs[%d] 与前一段 t0/t1 重叠：%s <= %s" % (i, i0, prev_t1))
            prev_t1 = i1
            seg_vals = {seg_arr[t] for t in range(i0, i1 + 1) if t < len(seg_arr)}
            if seg_vals and seg_vals != {i} and seg_vals != {sg.get("idx", i)}:
                err("segdef_seg_mismatch", "segdefs[%d] 区间 [%d,%d] 内 sec.seg 值 %s 与下标不一致" % (i, i0, i1, sorted(seg_vals)))
            keys_km = ("km0", "km1", "lo", "hi") if ("km0" in sg or "km1" in sg) else ("km0", "km1")
            for key in keys_km:
                if key in sg and sg[key] is not None:
                    ref_k = km[i0] if key in ("km0", "lo") else km[i1]
                    if ref_k is not None and abs(float(sg[key]) - float(ref_k)) > 0.05:
                        err("segdef_km_mismatch", "segdefs[%d].%s=%s 与 sec.km 边界值 %.3f 不一致" % (i, key, sg[key], float(ref_k)))
            if hud_numeric:
                for k, idx_t in (("hud0", i0), ("hud1", i1)):
                    hv = hud[idx_t] if idx_t < len(hud) else None
                    if hv is not None and sg.get(k) != _fmt_stake(hv):
                        err("segdef_hud_mismatch", "segdefs[%d].%s=%s 与 sec.hud[%d]=%s 格式/数值不一致" % (i, k, sg.get(k), idx_t, hv))

    # exits 首见/消失桩号对齐（仅 G92 面板版式）
    if hud_numeric and panel:
        nh = len(hud)
        for i, x in enumerate(D.get("exits") or []):
            if not isinstance(x, dict):
                continue
            if x.get("t0") is not None and "hud" in x:
                idx0 = max(0, min(nh - 1, int(round(float(x["t0"])))))
                eh = hud[idx0]
                if eh is not None:
                    if x.get("hud") is None or abs(float(x["hud"]) - float(eh)) > 0.15:
                        err("exit_hud_mismatch", "exits[%d] hud=%s 与 sec.hud[%d]=%s 不一致（首见桩号未对齐）" % (i, x.get("hud"), idx0, eh))
            if x.get("t1") is not None and "hudPass" in x:
                idx1 = max(0, min(nh - 1, int(round(float(x["t1"])))))
                eh1 = hud[idx1]
                if eh1 is not None and (x.get("hudPass") is None or abs(float(x["hudPass"]) - float(eh1)) > 0.15):
                    err("exit_hudpass_mismatch", "exits[%d] hudPass=%s 与 sec.hud[%d]=%s 不一致" % (i, x.get("hudPass"), idx1, eh1))

    # limits / regions 与逐秒数组完全一致（仅 G92 面板版式；通用版式 district/name 命名口径不同）
    for key, field, arr_key in ((("limits", "text", "limit"), ("regions", "name", "district")) if panel else ()):
        rows = D.get(key)
        arr = sec.get(arr_key)
        if isinstance(rows, list) and rows and isinstance(arr, list) and arr:
            ts_seen = set()
            for j, r in enumerate(rows):
                if not isinstance(r, dict) or r.get("t") is None:
                    err(key + "_schema", "%s[%d] 缺少整数 t" % (key, j))
                    continue
                ti = int(round(float(r["t"])))
                ts_seen.add(ti)
                if ti < 0 or ti >= len(arr) or str(arr[ti] or "") != str(r.get(field) or ""):
                    err(key + "_mismatch", "%s[%d] t=%d %s=%r 与 sec.%s[%d]=%r 不一致" % (key, j, ti, field, r.get(field), arr_key, ti, arr[ti] if 0 <= ti < len(arr) else None))
            expected_starts = set()
            prev_v = ""
            for i, v in enumerate(arr):
                vv = str(v or "")
                if vv and vv != prev_v:
                    expected_starts.add(i)
                prev_v = vv
            if ts_seen != expected_starts:
                missing_s = sorted(expected_starts - ts_seen)[:5]
                extra_s = sorted(ts_seen - expected_starts)[:5]
                err(key + "_incomplete", "%s 变化起点集合与 sec.%s 不一致（缺 %s，多 %s）" % (key, arr_key, missing_s, extra_s))

    # hudTop 与 sec.top/sec.bridge/sec.hud 完全同步
    htop = D.get("hudTop")
    if panel and isinstance(htop, list) and htop and top:
        bridge_arr = sec.get("bridge") or [""] * len(top)
        for j, h in enumerate(htop):
            if not isinstance(h, dict):
                continue
            t0, t1 = h.get("t0"), h.get("t1")
            if t0 is None or t1 is None:
                err("hudTop_time", "hudTop[%d] 缺少 t0/t1" % j)
                continue
            a, b = int(round(float(t0))), int(round(float(t1)))
            for t in range(a, b + 1):
                if 0 <= t < len(top):
                    row_top = h.get("top")
                    if row_top is not None and row_top != str(top[t] or ""):
                        err("hudTop_top_mismatch", "hudTop[%d] 区间 %d-%d 内 t=%d 的预告与 sec.top 不一致" % (j, a, b, t))
                    elif row_top is None:
                        merged = " ｜ ".join(x for x in (str(h.get("exits") or ""), str(h.get("services") or "")) if x)
                        tk_a = set(x.strip() for x in merged.split("｜") if x.strip())
                        tk_b = set(x.strip() for x in str(top[t] or "").split("｜") if x.strip())
                        if tk_a != tk_b:
                            err("hudTop_top_mismatch", "hudTop[%d] t=%d 的预告 token 集合与 sec.top 不一致" % (j, t))
                    if "bridge" in h and str(h.get("bridge") or "") != str(bridge_arr[t] or ""):
                        err("hudTop_bridge_mismatch", "hudTop[%d] t=%d 桥梁/提示与 sec.bridge 不一致" % (j, t))
                    if t in suspect_set and not h.get("ocr_suspect"):
                        err("hudTop_suspect_unflagged", "hudTop[%d] 覆盖待核秒 t=%d 但未标 ocr_suspect" % (j, t))
            if hud and a < len(hud) and hud[a] is not None and h.get("hud") is not None:
                if abs(float(h["hud"]) - float(hud[a])) > 0.15:
                    err("hudTop_hud_mismatch", "hudTop[%d].hud 与首秒 sec.hud[%d] 不一致" % (j, a))

    meta = D.get("meta") or {}
    if meta.get("dur") is not None and D.get("dur") is not None:
        if int(meta["dur"]) != int(D["dur"]):
            err("meta_dur_mismatch", "meta.dur=%s 与 dur=%s 不一致" % (meta.get("dur"), D.get("dur")))
    return issues


def _strip_data_json_from_js(script: str) -> str:
    """去掉脚本中注入的 window.__DATA__ / const D 大型 JSON 字面量，避免把数据内容当成页面硬编码文案。"""
    out = script
    for prefix in ("window.__DATA__=", "const D=", "const D =", "window.__DATA__ ="):
        start = 0
        while True:
            idx = out.find(prefix, start)
            if idx < 0:
                break
            jpos = idx + len(prefix)
            while jpos < len(out) and out[jpos] in " \t\n":
                jpos += 1
            if jpos >= len(out) or out[jpos] != "{":
                start = jpos
                continue
            try:
                _, end = json.JSONDecoder().raw_decode(out, jpos)
            except ValueError:
                start = jpos + 1
                continue
            repl = prefix + "{}"
            out = out[:idx] + repl + out[end:]
            start = idx + len(repl)
    return out


def _mmss_str(sec_val: float) -> str:
    s = int(round(sec_val))
    return "%02d:%02d" % (s // 60, s % 60)


def check_html(html: str, D: Dict[str, Any]) -> List[Dict[str, str]]:
    """检查 HTML 静态文案与页面脚本中是否有与 dataset 冲突或无数据支撑的硬编码统计。"""
    issues: List[Dict[str, str]] = []

    def err(code: str, msg: str) -> None:
        issues.append({"level": "error", "code": code, "msg": msg})

    scripts = re.findall(r"<script\b[^>]*>([\s\S]*?)</script>", html, re.I)
    static = re.sub(r"<script\b[^>]*>[\s\S]*?</script>", "", html, flags=re.I)
    js_only = "\n".join(_strip_data_json_from_js(s) for s in scripts)
    meta = D.get("meta") or {}
    dur = meta.get("dur", D.get("dur"))
    seg_len = len(D.get("segdefs") or [])
    nodes_len = len(D.get("nodes") or [])
    anchors_len = len(D.get("anchors") or [])
    parts = meta.get("parts") if isinstance(meta.get("parts"), list) else []

    for scope_name, text in (("static", static), ("js", js_only)):
        if dur is not None:
            for m in re.finditer(r"(?<!\d)(\d{1,3}):(\d{2})(?!\d)", text):
                val = int(m.group(1)) * 60 + int(m.group(2))
                if int(m.group(2)) >= 60:
                    continue
                if abs(val - float(dur)) <= 30 and val != int(round(float(dur))):
                    err("hardcoded_dur_mismatch", "%s 中出现与 dur=%s（%s）冲突的时长 %s" % (scope_name, dur, _mmss_str(float(dur)), m.group(0)))

        for m in re.finditer(r"([\d][\d,]{2,})\s*帧", text):
            fc = meta.get("frame_count")
            num_val = int(m.group(1).replace(",", ""))
            if fc is None:
                err("unbacked_frame_count", "%s 含无 dataset.meta.frame_count 支撑的帧数文案：%s 帧" % (scope_name, m.group(1)))
            elif num_val != int(fc):
                err("frame_count_mismatch", "%s 帧数 %s 与 meta.frame_count=%s 不一致" % (scope_name, m.group(1), fc))

        for m in re.finditer(r"(\d+)\s*个分P", text):
            claimed = int(m.group(1))
            if not parts or len(parts) != claimed:
                err("parts_count_mismatch", "%s 硬编码“%s 个分P”，但 meta.parts 长度为 %d" % (scope_name, claimed, len(parts)))

        for m in re.finditer(r"(\d+)\s*个\s*OSM(?:\s*出口|节点|出口/服务区节点)?", text):
            claimed = int(m.group(1))
            if claimed != nodes_len:
                err("osm_nodes_claim_mismatch", "%s 硬编码“%d 个 OSM …”，但 dataset.nodes 长度为 %d" % (scope_name, claimed, nodes_len))

        for m in re.finditer(r"划分\s*(\d+)\s*段", text):
            claimed = int(m.group(1))
            if claimed != seg_len:
                err("seg_count_claim_mismatch", "%s 硬编码“划分 %d 段”，但 segdefs 长度为 %d" % (scope_name, claimed, seg_len))

        for m in re.finditer(r"(?<![\w.])(\d[\d,]*)\s*个(?:通过时间)?锚点", text):
            claimed = int(m.group(1).replace(",", ""))
            if claimed != anchors_len:
                err("anchor_count_claim_mismatch", "%s 硬编码“%s 个锚点”，但 anchors 长度为 %d" % (scope_name, m.group(1), anchors_len))

        if "逐帧记录每一个 0.1 km" in text or "逐帧记录每一个百米" in text:
            err("marks100_overclaim", "%s 声称逐帧独立实测每一个 0.1 km 刻度，与插值口径不符" % scope_name)

    # ④ 区块若仍声称“与实景分开/仅 HUD 右侧栏”而 objects 混有实景或左上桥名
    if "HUD 右侧栏" in static and any(o.get("kind") in ("bridge", "info") for o in (D.get("objects") or []) if isinstance(o, dict)):
        err("objects_panel_location_copy", "静态文案仍称 objects 全部来自“HUD 右侧栏”，与已核实的实景/左上桥名混入事实不符")

    return issues


# ---------------------------------------------------------------------------
# 同版式参考 HTML 补丁（不修改只读 .uploads 原件，输出独立修正版 HTML）
# ---------------------------------------------------------------------------

def patch_reference_html(html: str, D_clean: Dict[str, Any]) -> Tuple[str, List[str]]:
    out = html
    notes: List[str] = []

    # 1. 替换 window.__DATA__ JSON（保留 sec.t/sec.km/sec.conf 0..1 浮点契约）
    marker = "window.__DATA__="
    mpos = out.find(marker)
    if mpos < 0:
        raise ValueError("参考 HTML 未找到 window.__DATA__=")
    jpos = mpos + len(marker)
    _, dend = json.JSONDecoder().raw_decode(out, jpos)
    d_json = json.dumps(D_clean, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    out = out[:jpos] + d_json + out[dend:]
    notes.append("已替换 window.__DATA__ 为清洗后数据集")

    # 2. 静态文案精确替换（缺失则抛错，避免静默漏改）
    static_repls: List[Tuple[str, str]] = [
        ("（学水学水，25:32，8 倍速）", "（学水学水，25:31，8 倍速）"),
        ("<h2>路线分段与关键节点</h2><p>按 HUD 盾牌与里程连续性划分 6 段；",
         "<h2>路线分段与关键节点</h2><p>按 HUD 盾牌与里程连续性划分 <span id=\"segCntStatic\">6</span> 段；"),
        ("<h2>逐秒位置表（1,532 秒）</h2>", "<h2 id=\"secTableTitle\">逐秒位置表</h2>"),
        ("逐帧记录每一个 0.1 km 刻度，并按 OSM 路线线形换算为实地坐标。",
         "按 0.1 km 刻度序列整理（各刻度时间为序列内插值，非逐帧独立实测），并按 OSM 路线线形换算为实地坐标。"),
        ("（石湖荡 50、新浜 56、枫泾 64、嘉善 76、海宁南 140、瓜沥 196、柯桥 205、绍兴 215、余姚 271、陆埠 280、新浦 1437、前湾新区东 1430、嘉兴港区 377、G15 出口 374 等 43 个锚点）",
         "（共 " + "<span id=\"anchorCntStatic\">" + str(len(D_clean.get("anchors") or [])) + "</span> 个锚点，具体以 dataset.anchors 为准）"),
        ("<p>HUD 顶部预告栏逐条整理：出口编号、名称、预告距离、出现/通过时间，并挂接 OSM 互通节点（motorway_junction）的实际坐标；含实景龙门架/出口牌文本对照。</p>",
         "<p>HUD 顶部预告栏逐条整理：首见与预告消失时间、首见 HUD 里程与消失时 HUD 里程（消失时刻接近出口桩号），坐标挂接 OSM 互通节点；HUD 圆牌在部分路段显示 3 位编号（如 430），与 OSM 4 位 ref（如 1430）为编号口径差异，均保留原始来源口径。</p>"),
        ("<th>HUD 预告</th><th>首次出现</th><th>通过时间</th><th>HUD 桩号</th><th>坐标</th>",
         "<th>HUD 预告</th><th>首见时间</th><th>预告消失</th><th>首见 HUD</th><th>消失时 HUD</th><th>坐标</th>"),
        ("<p>视频开头声明“含AI生成内容 / 仅用于装饰！请不要用作参考资料！”。HUD 的里程、出口编号、服务区、桥梁长度等经与 OSM 核对高度一致，但本页仍将其与实景信息分开标注，逐项保留原始读数。</p>",
         "<p>顶部预告、政区、限速与桥梁标签已经 OCR 清洗并与逐秒字段同步；未能确认出口编号的面板保留牌面文字并标“含待核编号”（对应 sec.top_suspect），④ 为沿途桥梁/通道与提示信息（含实景龙门架、左上桥名标签与 HUD 提示 OCR，未确认项标“待核”），不与实景混为一谈。</p>"),
        ("<th>时间</th><th>HUD 里程</th><th>盾牌</th><th>出口预告</th><th>服务区</th><th>桥梁/节点</th>",
         "<th>时间</th><th>首秒 HUD 里程</th><th>盾牌</th><th>出口/方向预告</th><th>服务区</th><th>桥梁/提示</th>"),
        ("<h3 class=\"subhead\">④ 沿途桥梁 / 通道 / 立交与警告提示（HUD 右侧栏）</h3>",
         "<h3 class=\"subhead\">④ 沿途桥梁 / 通道与提示信息（含画面标识与 HUD 文本 OCR）</h3>"),
        ("<tr><th>#</th><th>起止时间</th><th>类别</th><th>内容</th><th>HUD 里程</th><th>坐标</th></tr>",
         "<tr><th>#</th><th>起止时间</th><th>类别</th><th>状态</th><th>内容</th><th>HUD 里程</th><th>坐标</th></tr>"),
    ]
    for old, new in static_repls:
        if old not in out:
            raise ValueError("参考 HTML 静态替换锚点未找到：" + old[:60])
        out = out.replace(old, new)
    notes.append("静态表头与说明文案已更新")

    # 静态 method 卡片：去掉无数据支撑的硬编码帧数/节点数/锚点数/分P计数
    m_start = out.find('<div class="method-grid">')
    m_end = out.find('<table class="acc-table" id="accTable">')
    if m_start < 0 or m_end < 0 or m_end <= m_start:
        raise ValueError("未找到 method-grid / accTable 区间")
    new_method_html = (
        '<div class="method-grid">\n'
        '      <div class="method-card"><h3>视频来源与时间轴</h3><p>B 站 <b>BV1tXypz3E76</b>《G92杭州湾环线高速 全程POV （8倍速）》，UP 主 学水学水。原视频提供多个剪辑版本（同一行驶时间轴的不同剪辑），本页复原时长 <b id="methodDurText">25:31</b>（以 <code>D.meta.dur</code> 为准）。</p></div>\n'
        '      <div class="method-card"><h3>OCR 清洗与多帧核对</h3><p>HUD 里程角标与顶部预告、盾牌、桥梁标签、政区、限速牌经识别后，统一做 OCR 错字归一化、竖排交错拆解、多帧投票与换路边界尖峰剔除；编号无法唯一确认的面板不加出口号，列入 <code>ocr_review_queue.json</code>。</p></div>\n'
        '      <div class="method-card"><h3>坐标与路线</h3><p>路线线形来自 OpenStreetMap（WGS-84），分段与逐秒位置与 <code>sec.seg</code>/<code>sec.km</code> 严格对齐；百米点与预告坐标按 OSM 路线里程内插，不是独立 GPS 实测点。</p></div>\n'
        '      <div class="method-card"><h3>声明与局限</h3><p>视频内 HUD 为后期叠加界面，原片含“含AI生成内容”等声明。HUD 圆牌编号存在 3 位/4 位混用（如 430/1430、451/1451），本页保留 HUD 与 OSM 各自来源口径；标“待核”条目请以原帧复核为准。</p></div>\n'
        '    </div>\n\n    '
    )
    out = out[:m_start] + new_method_html + out[m_end:]
    notes.append("method 静态卡片去除硬编码统计")

    # 3. 第二个业务 <script> 内的 JS 文案与渲染逻辑
    script_matches = list(re.finditer(r"<script>([\s\S]*?)</script>", out))
    biz = None
    for m in script_matches:
        if "(function(){" in m.group(1) and "window.__DATA__" in m.group(1):
            biz = m
            break
    if biz is None:
        raise ValueError("未找到业务 <script> 块")
    js = biz.group(1)

    js_repls = [
        ("['25:31', '视频时长（8× 速度）']", "[fmt(DUR), '视频时长（8× 速度）']"),
        ("['45,933', '逐帧读取帧数'],", "[N.toLocaleString(), '逐秒位置记录'],"),
        ("$('infoTop').textContent = s.top[i]||'—';",
         "const _ts = new Set(s.top_suspect||[]); $('infoTop').textContent = (s.top[i]||'—') + (_ts.has(i)?'（含待核项）':'');"),
        ("+(x.t1!=null?fmt(x.t1):'—')+'</td><td>'+x.hudLabel+'</td><td>'+x.lat",
         "+(x.t1!=null?fmt(x.t1):'—')+'</td><td>'+x.hudLabel+'</td><td>'+(x.hudPassLabel||'—')+'</td><td>'+x.lat"),
    ]
    for old, new in js_repls:
        if old not in js:
            raise ValueError("参考 JS 替换锚点未找到：" + old[:40])
        js = js.replace(old, new)
    notes.append("exits 行已插入 hudPassLabel 列")

    # hudTop 行加待核标记；objects 行加状态列
    old_top_row = "tbTop.innerHTML=D.hudTop.map((h,i)=>'<tr data-t=\"'+h.t0+'\"><td>'+(i+1)+'</td><td>'+fmt(h.t0)+'–'+fmt(h.t1)+'</td><td>'+h.hudLabel+'</td><td>'+h.shields+'</td>"
    new_top_row = "tbTop.innerHTML=D.hudTop.map((h,i)=>'<tr data-t=\"'+h.t0+'\"><td>'+(i+1)+'</td><td>'+fmt(h.t0)+'–'+fmt(h.t1)+(h.ocr_suspect?' <span class=\"kind-tag warn\">含待核编号</span>':'')+'</td><td>'+h.hudLabel+'</td><td>'+h.shields+'</td>"
    if old_top_row not in js:
        raise ValueError("未找到 tbTop 行模板")
    js = js.replace(old_top_row, new_top_row)

    old_obj_cell = "'</span></td><td style=\"white-space:normal;min-width:260px\">'+r.text+'</td>"
    new_obj_cell = "'</span></td><td>'+(r.ocr_suspect?'<span class=\"kind-tag warn\">待核</span>':'—')+'</td><td style=\"white-space:normal;min-width:260px\">'+r.text+'</td>"
    if old_obj_cell not in js:
        raise ValueError("未找到 tbObj 状态列插入点")
    js = js.replace(old_obj_cell, new_obj_cell)

    # accTable rows 改为由 D 动态生成
    m_anchor = "const tb=document.querySelector('#accTable tbody');"
    if m_anchor not in js:
        raise ValueError("未找到 #accTable tbody 锚点")
    a_s = js.index("const rows=[", js.index(m_anchor))
    a_e = js.index("tb.innerHTML=rows.map", a_s)
    if a_s < 0 or a_e < 0:
        raise ValueError("未找到 accTable rows 定义")
    new_acc = (
        "const rows=[\n"
        "    ['视频与时长','B站 '+(D.meta.bvid||'—')+'（时长 '+fmt(DUR)+'）','全片按单一复原时间轴整理，时长 '+DUR+' s（'+fmt(DUR)+'），逐秒位置记录 '+N+' 行；分 P 元数据未在 dataset.meta.parts 中提供时不另写分 P 计数。'],\n"
        "    ['HUD 里程（0.1 km）','HUD 里程角标识别 + 清洗','以 0.1 km 角标读数为里程基准；换路边界单秒离群读数已剔除修正（详见 ocr_clean_report.json）。'],\n"
        "    ['HUD 预告 / 政区 / 限速','变化帧 OCR + 规则清洗 + 多帧投票','已清洗常见错字、竖排交错与粘连；含未确认编号面板的秒数：'+(D.sec.top_suspect||[]).length+' s（标“含待核项”）。'],\n"
        "    ['沿途桥梁与提示 objects','画面 OCR + 人工规则清洗','共 '+D.objects.length+' 条，其中标待核 '+D.objects.filter(o=>o.ocr_suspect).length+' 条；含实景龙门架/桥梁名牌与 HUD 提示，来源已区分标注。'],\n"
        "    ['路线线形','OpenStreetMap（ODbL）','OSM 路线累计 '+D.meta.km_total.toFixed(2)+' km，分段 '+SEG.length+' 段；分段区间与逐秒 seg/km 一致。'],\n"
        "    ['桩号↔坐标映射与锚点','里程锚点分段内插','共 '+(D.anchors||[]).length+' 个锚点；出口表“首见 HUD”取首见秒读数，“消失时 HUD”取预告消失秒读数。'],\n"
        "    ['百米点','HUD 0.1 km + OSM 内插','共 '+D.marks100.length+' 个；0.1 km 刻度序列内插时间，非逐帧独立实测坐标，误差约 ±50–100 m。'],\n"
        "    ['声明','视频画面原文','片头含“含AI生成内容”“仅用于装饰”等提示；HUD 为后期叠加界面，本页保留原始来源口径并对待核项显式标注。'],\n"
        "  ];\n  "
    )
    js = js[:a_s] + new_acc + js[a_e:]

    # 分段计数与逐秒标题在 JS 中写回
    anchor_boot = "window.__seek = seek;"
    if anchor_boot in js:
        js = js.replace(
            anchor_boot,
            "var _sc=$('segCntStatic'); if(_sc)_sc.textContent=SEG.length; var _stt=$('secTableTitle'); if(_stt)_stt.textContent='逐秒位置表（'+N.toLocaleString()+' 秒）'; var _ac=$('anchorCntStatic'); if(_ac)_ac.textContent=(D.anchors||[]).length; var _md=$('methodDurText'); if(_md)_md.textContent=fmt(DUR); window.__seek = seek;",
            1,
        )

    out = out[:biz.start(1)] + js + out[biz.end(1):]
    notes.append("业务 JS 表头行、信息卡、accTable 已同步")
    return out, notes


# ---------------------------------------------------------------------------
# selftest 与 CLI
# ---------------------------------------------------------------------------

def _build_selftest_data() -> Dict[str, Any]:
    seg = [0] * 40 + [1] * 30
    hud = [50.0 + 0.2 * i for i in range(40)] + [10.0 + 0.2 * (i - 40) for i in range(30)]
    hud[39] = 150.0
    top = [""] * 70
    for t in range(40):
        top[t] = "出口 ? 海天一洲 %dkm" % max(1, 20 - t // 2)
    for t in range(5, 25):
        top[t] = "出口 50 大港 ｜ 出口 45 石湖荡 5km ｜ 杭州湾跨海大桥 1000米"
    top[10] = "出口 30 大港 ｜ 出口 ? 大港 4km ｜ 乔长100m"
    for t in range(42, 60):
        top[t] = "出口 45 大港 1km ｜ P G15"
    sec = {
        "t": list(range(70)),
        "s": [i * 0.2 for i in range(70)],
        "km": [i * 0.2 for i in range(70)],
        "hud": hud,
        "lat": [30.0] * 70,
        "lon": [121.0] * 70,
        "v": [50.0] * 70,
        "seg": seg,
        "conf": [0.9] * 70,
        "district": ["上海市"] * 35 + ["浙江省"] * 35,
        "limit": ["120 km/h"] * 20 + ["100 km/h"] * 50,
        "shield": ["G92"] * 40 + ["G92 / G15"] * 30,
        "top": top,
    }
    segdefs = [
        {"idx": 0, "name": "A", "short": "A", "t0": 0, "t1": 39.5, "km0": 0, "km1": 7.9, "desc": "HUD 里程 50.0→58.0 km"},
        {"idx": 1, "name": "B", "short": "B", "t0": 39.5, "t1": 69.5, "km0": 8.0, "km1": 13.9, "desc": ""},
    ]
    exits_list = [
        {"kind": "exit", "num": 45, "name": "大港", "title": "出口 45 · 大港", "t0": 10.0, "t1": 60.0, "km": 5.0, "hud": 1.0, "hudLabel": "K1.0", "osm": "大港（出口 45） 互通"},
    ]
    objects = [
        {"t0": 10, "t1": 11, "kind": "bridge", "kindLabel": "桥梁", "text": "乔长3201m ｜ 入减速车道 ｜ PHX"},
        {"t0": 20, "t1": 21, "kind": "warning", "kindLabel": "警告", "text": "前方出口 ｜ 提前靠右"},
    ]
    return {
        "dur": 69,
        "meta": {"dur": 69, "bvid": "BVTEST"},
        "route": {"lat": [30.0, 30.1], "lon": [121.0, 121.1], "s": [0.0, 14.0]},
        "sec": sec,
        "segdefs": segdefs,
        "events": [{"t": 10, "title": "测试", "desc": "HUD 右侧显示桥长"}],
        "exits": exits_list,
        "objects": objects,
        "anchors": [[0, 0.0], [40, 8.0]],
    }


def selftest() -> int:
    D0 = _build_selftest_data()
    D1, rep = clean_dataset(D0)
    iss = check_dataset(D1)
    errs = [x for x in iss if x["level"] == "error"]
    assert not errs, errs
    assert "?" not in "".join(D1["sec"]["top"])
    assert "乔长" not in json.dumps(D1["objects"], ensure_ascii=False)
    assert "PHX" not in json.dumps(D1["objects"], ensure_ascii=False)
    assert D1["objects"][1].get("ocr_suspect") is not True
    assert D1["objects"][0].get("ocr_suspect") is True
    # 幂等验证
    D2, _ = clean_dataset(D1)
    assert D2 == D1, "clean_dataset 非幂等"
    # 门禁能抓出脏数据与脏 HTML
    dirty_html = (
        '<html><body><p>时长 01:15（25:32）</p><p>共 3 个分P，45,933 帧，46 个 OSM 出口/服务区节点，划分 9 段</p>'
        '<p>逐帧记录每一个 0.1 km 刻度</p></body></html>'
    )
    h_iss = check_html(dirty_html, D1)
    codes = {x["code"] for x in h_iss if x["level"] == "error"}
    for want in ("hardcoded_dur_mismatch", "parts_count_mismatch", "unbacked_frame_count", "osm_nodes_claim_mismatch", "seg_count_claim_mismatch", "marks100_overclaim"):
        assert want in codes, (want, codes)
    print("clean_dataset selftest OK (stats=%s)" % json.dumps({k: v for k, v in rep["stats"].items() if k != "sec_row_parsed"}, ensure_ascii=False))
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="数据集 OCR 清洗、跨表一致性重建与门禁")
    ap.add_argument("--dataset", type=Path, help="输入 dataset.json")
    ap.add_argument("--output", type=Path, help="清洗后输出 dataset.json")
    ap.add_argument("--report", type=Path, help="输出 ocr_clean_report.json")
    ap.add_argument("--review-out", type=Path, help="输出 ocr_review_queue.json")
    ap.add_argument("--check", action="store_true", help="对 dataset / HTML 执行一致性门禁（有 error 返回非零）")
    ap.add_argument("--html", type=Path, help="--check 时同时检查的 HTML 文件")
    ap.add_argument("--reference-html", type=Path, help="同版式参考 HTML（只读输入）")
    ap.add_argument("--patched-html", type=Path, help="参考 HTML 清洗修正版输出路径")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    if args.reference_html:
        if not args.patched_html:
            ap.error("--reference-html 需搭配 --patched-html")
        if not args.dataset or not args.dataset.exists():
            ap.error("--reference-html 需要搭配 --dataset 指定清洗后数据")
        D_use = json.loads(args.dataset.read_text(encoding="utf-8"))
        raw_html = args.reference_html.read_text(encoding="utf-8")
        patched, notes = patch_reference_html(raw_html, D_use)
        args.patched_html.parent.mkdir(parents=True, exist_ok=True)
        args.patched_html.write_text(patched, encoding="utf-8")
        print("patched reference html -> %s (%s)" % (args.patched_html, "；".join(notes)))
        if args.check:
            iss = check_dataset(D_use) + check_html(patched, D_use)
            errs = [x for x in iss if x["level"] == "error"]
            for x in errs[:20]:
                print("ERROR [%s] %s" % (x["code"], x["msg"]))
            if errs:
                return 1
            print("check OK: 0 error (%s)" % args.patched_html)
        return 0

    if not args.dataset or not args.dataset.exists():
        print("ERROR: 需要 --dataset 指定存在的文件", file=sys.stderr)
        return 2
    D_raw = json.loads(args.dataset.read_text(encoding="utf-8"))

    if args.check and not args.output and not args.reference_html:
        iss = check_dataset(D_raw)
        if args.html:
            iss += check_html(args.html.read_text(encoding="utf-8"), D_raw)
        errs = [x for x in iss if x["level"] == "error"]
        for e in errs[:30]:
            print("ERROR [%s] %s" % (e["code"], e["msg"]))
        if errs:
            return 1
        print("check OK: 0 error (%s)" % args.dataset)
        return 0

    D_clean, report = clean_dataset(D_raw)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(D_clean, ensure_ascii=False, indent=2), encoding="utf-8")
        print("clean dataset -> %s" % args.output)
    if args.report:
        rep_out = {k: v for k, v in report.items() if k != "review"}
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(rep_out, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.review_out:
        args.review_out.parent.mkdir(parents=True, exist_ok=True)
        args.review_out.write_text(json.dumps(report["review"], ensure_ascii=False, indent=2), encoding="utf-8")

    if args.check:
        iss = check_dataset(D_clean)
        if args.html and args.html.exists():
            iss += check_html(args.html.read_text(encoding="utf-8"), D_clean)
        errs = [x for x in iss if x["level"] == "error"]
        for e in errs[:30]:
            print("ERROR [%s] %s" % (e["code"], e["msg"]))
        if errs:
            return 1
        print("check OK: 0 error")
    if report.get("stats"):
        print("clean stats: %s" % json.dumps({k: v for k, v in report["stats"].items() if k != "sec_row_parsed"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
