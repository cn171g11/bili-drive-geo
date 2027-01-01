#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ocr_clean.py — 通用行车视频 OCR 清洗、路线先验模糊匹配、多帧投票与待复核队列。

四层通用防线（不再只依赖个案黑名单）：
  1. 结构化正则归一化：高速/国省道编号（O/0、I/1、Z/2、尾部括号）、桩号 Kxx+xxx、距离尾缀、乱码符号检测。
  2. 路线先验词典模糊匹配（Route-Scoped Fuzzy Matching）：基于当前路线的 route/segdefs/waypoints/OSM 节点名，
     自动纠正未在全局词典中出现的错字或提出高置信度候选。
  3. 多帧时序多数投票（temporal_vote）：对同一块路牌/HUD 在连续时间窗口内的重复识别结果做投票去噪。
  4. 疑难帧待复核队列（ocr_review_queue）：无法确定或含乱码符号的文本自动标 ocr_suspect=true，
     产出带时间戳的复核清单，交由 Agent 用 VLM 裁切复读或高德/百度/腾讯核验。

命令行示例：
  python ocr_clean.py --selftest
  python ocr_clean.py --input raw_nodes.json --output clean_nodes.json --vocab segdefs.json
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# ---------------------------------------------------------------------------
# 通用高确定性错字词典（保留少量高频通用错字）
# ---------------------------------------------------------------------------
COMMON_TYPOS: List[Tuple[str, str]] = [
    ("电子察监", "电子警察"),
    ("乔长", "桥长"),
    ("迎进入", "欢迎进入"),
    ("G15福家高", "G15 沈海高速"),
    ("G92#家高进", "G92"),
    ("G92精家高选", "G92"),
    ("G92服家高", "G92"),
    ("皮绕城高速", "宁波绕城高速"),
    ("杭洲", "杭州"),
    ("宁坡", "宁波"),
    ("嘉光", "嘉兴"),
    ("招兴", "绍兴"),
    ("海监", "海盐"),
    ("慈奚", "慈溪"),
    ("高進", "高速"),
    ("高造", "高速"),
    ("亢州", "杭州"),
    ("弯环线", "湾环线"),
]

# 结构化正则归一化
# 注：不要按“G92 重复位”之类的假设处理 3 位 G 路号（如 G922] / G1522]）：
# G922] 多为 G9221 截断，G1522] 是真实路号 G1522；盲目截断会把 G92 与 G9221、G1522 与 G1521 混为不同高速。
# 因此仅剥除合法位数（G/S + 1~2 位、G + 4 位、S + 1~2 位）的尾部 ']'，3 位 G 编号交由下游结合上下文词典恢复并标待核。
REGEX_RULES: List[Tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"\s{2,}"), " ", "合并多余空格"),
    # 路号字母/数字混淆与尾部括号噪声：GI5 / G9Z / S9]
    (re.compile(r"\b([GSXY])I(\d{1,3})\b"), r"\g<1>1\2", "路号 I→1"),
    (re.compile(r"\b([GSXY])O(\d{1,3})\b"), r"\g<1>0\2", "路号 O→0"),
    (re.compile(r"\b([GSXY])(\d)Z\b"), r"\g<1>\g<2>2", "路号 Z→2"),
    (re.compile(r"\b(G\d{4})\]"), r"\g<1>", "去除 4 位国高尾部右括号"),
    (re.compile(r"\b([GS]\d{1,2})\]"), r"\g<1>", "去除 1–2 位国/省高尾部右括号"),
    # 常见 OCR 乱码距离单位后缀
    (re.compile(r"\s*([TB]km)\b", re.I), "", "去除误读距离单位后缀"),
    # 统一桩号 K 12 + 300 -> K12+300
    (re.compile(r"\bK\s*(\d{1,4})\s*\+\s*(\d{1,3})\b", re.I), r"K\1+\2", "桩号格式归一化"),
]

# 竖排/两行小字交错 OCR 可拆出的标准短语（仅当两列拆出后全部命中词典才自动拆解，避免误拆真实地点并列）
VERTICAL_PHRASES = {
    "团雾路段", "谨慎驾驶", "前方出口", "靠右行驶", "提前靠右", "临近出口", "各行其道",
    "保持车距", "控制车速", "减速慢行", "注意安全", "严禁倒车", "严禁停车", "严禁变道",
    "禁止超车", "停车", "倒车", "依次通行", "交替通行", "减速让行",
}

# 上下文 token 前缀补全：首字符缺失（如“州湾跨海大桥”“口车辆提前”），仅作用于独立 token 开头，避免句中误补
TOKEN_PREFIX_RULES: List[Tuple[str, str]] = [
    ("州湾跨海大桥", "杭州湾跨海大桥"),
    ("州湾大桥南接线", "杭州湾大桥南接线"),
    ("兴港区", "嘉兴港区"),
    ("湾环线", "杭州湾环线"),
    ("州绕城高速", "杭州绕城高速"),
    ("口车辆提前", "出口车辆提前"),
    ("方大型枢纽", "前方大型枢纽"),
    ("波城区", "宁波城区"),
]
TOKEN_EXACT_RULES: Dict[str, str] = {
    "姚西": "余姚西",
}


def _apply_context_rules(text: str) -> Tuple[str, List[str]]:
    """按 ｜ 分隔的 token 做边界安全的前缀/整词补全。"""
    if not text:
        return text, []
    changes: List[str] = []
    parts = re.split(r"[｜|]", text)
    out_parts: List[str] = []
    for part in parts:
        lead_len = len(part) - len(part.lstrip())
        lead = part[:lead_len]
        tok = part.strip()
        nt = tok
        for pre, full in TOKEN_PREFIX_RULES:
            if nt.startswith(pre) and not nt.startswith(full):
                nt = full + nt[len(pre):]
                changes.append("补全缺失前缀:%s→%s" % (pre, full))
                break
        if nt in TOKEN_EXACT_RULES:
            changes.append("纠正站名")
            nt = TOKEN_EXACT_RULES[nt]
        if nt.endswith("北线杭浦"):
            nt = nt[:-2] + "（杭浦）"
            changes.append("补全括号")
        out_parts.append(lead + nt)
    if not changes:
        return text, []
    return " ｜ ".join(x.strip() for x in out_parts), changes


def _segment_phrases(s: str) -> Optional[List[str]]:
    """用 VERTICAL_PHRASES 做完全覆盖的最长优先切分；不能全覆盖返回 None。"""
    out: List[str] = []
    i = 0
    phrases = sorted(VERTICAL_PHRASES, key=len, reverse=True)
    while i < len(s):
        hit = None
        for p in phrases:
            if s.startswith(p, i):
                hit = p
                break
        if hit is None:
            return None
        out.append(hit)
        i += len(hit)
    return out if len(out) >= 2 else None


def deinterleave_vertical(text: str) -> Tuple[str, List[str]]:
    """拆解两行汉字交错 OCR（每段 token 为两行各一字拼成的 2 字块，或两列整列粘连）。"""
    if not text or "｜" not in text and "|" not in text:
        # 两 token 整体粘连形式如“严倒停 ｜ 禁车车”仍含分隔符；纯无分隔串不盲拆
        return text, []
    parts = [p.strip() for p in re.split(r"[｜|]", text)]
    changes: List[str] = []

    # 情形 1：两个等长 token（如“严倒停 ｜ 禁车车”）为 2×N 矩阵按列读出
    if len(parts) == 2 and parts[0] and len(parts[0]) == len(parts[1]) and len(parts[0]) >= 2:
        a, b = parts
        colmaj = "".join(a[i] + b[i] for i in range(len(a)))
        seg = _segment_phrases(colmaj)
        if seg:
            return " ｜ ".join(seg), ["竖排两列转置拆解:%s" % "、".join(seg)]

    # 情形 2：连续 >=3 个 2 字 token 子序列交错（允许前后混有正常 2 字地名，如“北岸 ｜ 前提…”）
    n = len(parts)
    used = [False] * n
    repl: Dict[int, List[str]] = {}
    # 找最长合法子区间
    best: List[Tuple[int, int, List[str]]] = []
    for i in range(n):
        for j in range(i + 3, n + 1):
            sub = parts[i:j]
            if any(len(t) != 2 for t in sub):
                continue
            ca = "".join(t[0] for t in sub)
            cb = "".join(t[1] for t in sub)
            if ca in VERTICAL_PHRASES and cb in VERTICAL_PHRASES:
                best.append((i, j, [ca, cb]))
    best.sort(key=lambda x: -(x[1] - x[0]))
    covered = [False] * n
    for i, j, pair in best:
        if any(covered[i:j]):
            continue
        for k in range(i, j):
            covered[k] = True
        repl[i] = pair
        for k in range(i + 1, j):
            repl[k] = []  # 占位，重组时跳过
    if not repl:
        return text, []
    out_tokens: List[str] = []
    for i in range(n):
        if i in repl:
            out_tokens.extend(repl[i])
        else:
            out_tokens.append(parts[i])
    cleaned = " ｜ ".join(t for t in out_tokens if t)
    changes.append("竖排双行交错拆解")
    return cleaned, changes


# 疑似乱码字符检测（用于触发 VLM 复读队列）
GARBLED_CHAR_RE = re.compile(r"[#\[\]{}\\^*~`§@]|(?<![A-Za-z0-9])[a-z]{3,}(?![A-Za-z])")
ROAD_REF_RE = re.compile(r"\b([GSXY]\d{1,4})\b")
DIST_TAIL_RE = re.compile(r"\s*(\d+(?:\.\d+)?(?:\s*[→\-]\s*\d+(?:\.\d+)?)?\s*km)\s*$", re.I)
EXIT_NUM_IN_TEXT_RE = re.compile(r"出口\s*([A-Za-z]?\d{1,4}[A-Za-z]?)")
# 出口编号后粘连多余字符/位数的可疑模式（如 出口 3018 G1504）
SUSPECT_EXIT_RE = re.compile(r"出口\s*(\d{4,})\s+([GSXY]\d{1,4})")


def clean_text(text: Any) -> Tuple[str, List[str]]:
    """通用确定性 OCR 清洗，返回 (清洗后文本, 修改说明列表)。"""
    if text is None:
        return "", []
    s = str(text)
    orig = s
    changes: List[str] = []

    for bad, good in COMMON_TYPOS:
        if bad in s and (good not in s or bad != good):
            # 防止 "欢迎进入" 重复变成 "欢欢迎进入"
            if bad == "迎进入" and "欢迎进入" in s:
                continue
            s = s.replace(bad, good)
            changes.append("%s→%s" % (bad, good))

    # 先拆竖排交错字块，避免后续空格/分词规则掩盖交错结构
    s, chg = deinterleave_vertical(s)
    changes.extend(chg)

    s, chg = _apply_context_rules(s)
    changes.extend(chg)

    for pat, repl, desc in REGEX_RULES:
        ns = pat.sub(repl, s)
        if ns != s:
            s = ns
            changes.append(desc)

    if "■" in s:
        s = re.sub(r"\s*■+\s*", " ", s)
        s = re.sub(r"\s{2,}", " ", s)
        changes.append("去除 OCR 方块占位符")

    s = s.strip()
    if s == orig:
        return s, []
    return s, changes


def clean_name(name: Any) -> Dict[str, Any]:
    """清洗节点/出口/服务区名称，分离粘连距离与出口编号。"""
    raw = "" if name is None else str(name)
    cleaned, changes = clean_text(raw)
    dist = ""
    m = DIST_TAIL_RE.search(cleaned)
    if m:
        dist = m.group(1).strip()
        cleaned = cleaned[:m.start()].strip()
        changes.append("分离距离尾缀:%s" % dist)
    exit_ref = ""
    em = EXIT_NUM_IN_TEXT_RE.search(cleaned)
    if em:
        exit_ref = em.group(1)
    return {
        "raw": raw,
        "name": cleaned,
        "dist": dist,
        "exit_ref": exit_ref,
        "changes": changes,
    }


# 疑点检测补充正则
INVALID_G3_RE = re.compile(r"(?<![A-Za-z0-9])G\d{3}(?![0-9])")
EXIT_NO_NUM_RE = re.compile(r"(?:^|[｜|\s])(?<!前方)(?<!临近)(?<!下一)出口\s+(?![0-9?])(?=\S)")
EXIT_DIST_MISSING_RE = re.compile(r"出口[^｜|]{0,30}\s+km\b")
EXIT_DUP_DIST_RE = re.compile(r"[一-鿿]\d+\s+\d+\s*km")


def detect_ocr_suspects(text: str) -> List[str]:
    """检测通用 OCR 乱码迹象与结构性缺失（? 占位、出口号缺失、3 位国高漏位、距离数值缺失/重复）。"""
    if not text:
        return []
    issues: List[str] = []
    if GARBLED_CHAR_RE.search(text):
        issues.append("含疑似乱码符号或异常小写英文串")
    if SUSPECT_EXIT_RE.search(text):
        issues.append("出口编号≥4位且紧跟高速编号，疑似粘连或误读")
    if INVALID_G3_RE.search(text):
        issues.append("国高编号为 3 位 G+数字，疑漏位或截断")
    if "?" in text or "\ufffd" in text:
        issues.append("含未识别字符占位（?/�）")
    if EXIT_NO_NUM_RE.search(text):
        issues.append("出口后缺少数字编号")
    if EXIT_DIST_MISSING_RE.search(text):
        issues.append("出口距离缺少数值仅有 km")
    if EXIT_DUP_DIST_RE.search(text):
        issues.append("出口名称后疑似重复距离数字")
    return issues


def build_route_vocab(segdefs: Optional[Sequence[Dict[str, Any]]] = None,
                      waypoints: Optional[Sequence[Dict[str, Any]]] = None,
                      nodes: Optional[Sequence[Dict[str, Any]]] = None) -> List[str]:
    """从当前路线的 segdefs / waypoints / 已知节点中构建先验词典。"""
    vocab: set[str] = set()
    for sg in segdefs or []:
        for k in ("name", "short", "shield"):
            val = str(sg.get(k) or "").strip()
            for tok in re.split(r"[\s·/→\-（）()、，,｜|]+", val):
                tok = tok.strip()
                if len(tok) >= 2:
                    vocab.add(tok)
    for src_list in (waypoints or [], nodes or []):
        for it in src_list:
            if not isinstance(it, dict):
                continue
            # 只把高可信来源（非 hud）的节点名放入先验词典
            if str(it.get("source") or "").lower() in ("hud", "hud_ocr", "needs_review"):
                continue
            val = str(it.get("name") or "").strip()
            for tok in re.split(r"[\s·/→\-（）()、，,｜|]+", val):
                tok = tok.strip()
                if len(tok) >= 2:
                    vocab.add(tok)
    return sorted(vocab, key=len, reverse=True)


def fuzzy_match_vocab(text: str, vocab: Sequence[str], cutoff: float = 0.72) -> List[Dict[str, Any]]:
    """对输入文本中与先验词典高度相似但非完全一致的片段给出纠错候选。"""
    if not text or not vocab:
        return []
    suggestions: List[Dict[str, Any]] = []
    tokens = [t.strip() for t in re.split(r"[\s·/→\-（）()、，,｜|]+", text) if len(t.strip()) >= 2]
    vocab_set = set(vocab)
    seen = set()
    for tok in tokens:
        if tok in vocab_set or tok in seen:
            continue
        # 跳过纯数字与纯距离
        if re.fullmatch(r"\d+(?:\.\d+)?(?:km|m|s)?", tok, re.I) or ROAD_REF_RE.fullmatch(tok):
            continue
        matches = difflib.get_close_matches(tok, vocab, n=2, cutoff=cutoff)
        for m in matches:
            ratio = round(difflib.SequenceMatcher(None, tok, m).ratio(), 3)
            if ratio < 1.0 and abs(len(tok) - len(m)) <= 2:
                suggestions.append({"token": tok, "candidate": m, "similarity": ratio})
                seen.add(tok)
                break
    return suggestions


def temporal_vote(samples: Sequence[Dict[str, Any]], window_s: float = 3.0,
                  text_key: str = "text") -> List[Dict[str, Any]]:
    """多帧时序多数投票：对 window_s 秒内的重复 OCR 读数去抖并给出置信度。

    samples: [{"t": 15.0, "text": "..."}, ...]
    返回按时间窗口聚类后的结果：[{"t0":..,"t1":..,"winner":..,"votes":..,"total":..,"vote_ratio":..,"variants":{...}}]
    """
    ordered = sorted(
        [x for x in samples if isinstance(x, dict) and x.get("t") is not None],
        key=lambda x: float(x["t"]),
    )
    if not ordered:
        return []
    clusters: List[List[Dict[str, Any]]] = []
    for item in ordered:
        t = float(item["t"])
        if clusters and t - float(clusters[-1][-1]["t"]) <= window_s:
            clusters[-1].append(item)
        else:
            clusters.append([item])

    results: List[Dict[str, Any]] = []
    for cl in clusters:
        cnt: Counter[str] = Counter()
        for it in cl:
            cleaned, _ = clean_text(it.get(text_key, ""))
            if cleaned:
                cnt[cleaned] += 1
        if not cnt:
            continue
        winner, votes = cnt.most_common(1)[0]
        total = sum(cnt.values())
        results.append({
            "t0": round(float(cl[0]["t"]), 2),
            "t1": round(float(cl[-1]["t"]), 2),
            "winner": winner,
            "votes": votes,
            "total": total,
            "vote_ratio": round(votes / total, 3),
            "variants": dict(cnt),
        })
    return results


def check_exit_ref_consistency(items: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """检查出口编号是否混用常规 1–3 位出口号与 4 位桩号式编号（如 1430/1437）。"""
    short_refs: List[Dict[str, Any]] = []
    long_refs: List[Dict[str, Any]] = []
    for it in items:
        ref = str(it.get("exit_ref") or "").strip()
        if not ref:
            continue
        digits = re.sub(r"[A-Za-z\s]", "", ref)
        if not digits.isdigit():
            continue
        val = int(digits)
        rec = {
            "name": it.get("name") or it.get("title") or "",
            "exit_ref": ref,
            "pile_km": it.get("pile_km") or "",
            "source": it.get("source") or "",
        }
        if val >= 1000:
            long_refs.append(rec)
        else:
            short_refs.append(rec)

    warnings: List[Dict[str, Any]] = []
    if short_refs and long_refs:
        warnings.append({
            "type": "mixed_exit_ref_digits",
            "short_count": len(short_refs),
            "long_count": len(long_refs),
            "long_samples": long_refs[:10],
            "message": "检测到 %d 个常规 1–3 位出口编号与 %d 个 4 位（≥1000）桩号式出口编号混用，建议用实景路牌或高德/百度/腾讯核实并拆分 exit_ref 与 pile_km"
            % (len(short_refs), len(long_refs)),
        })
    return warnings


def clean_records(records: Sequence[Dict[str, Any]], fields: Sequence[str],
                  vocab: Optional[Sequence[str]] = None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """批量清洗记录列表，返回 (清洗后列表, 自动修改日志, 待复核队列 ocr_review_queue)。"""
    out: List[Dict[str, Any]] = []
    fixes: List[Dict[str, Any]] = []
    review_queue: List[Dict[str, Any]] = []
    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            out.append(rec)
            continue
        new_rec = dict(rec)
        rec_issues: List[str] = []
        rec_candidates: List[Dict[str, Any]] = []
        for f in fields:
            val = new_rec.get(f)
            if not isinstance(val, str) or not val:
                continue
            cleaned, chg = clean_text(val)
            if chg:
                new_rec.setdefault("raw_" + f, val)
                new_rec[f] = cleaned
                fixes.append({
                    "index": idx,
                    "field": f,
                    "raw": val,
                    "cleaned": cleaned,
                    "rules": chg,
                })
            # 通用乱码检测
            sus = detect_ocr_suspects(cleaned)
            if sus:
                rec_issues.extend(["%s:%s" % (f, x) for x in sus])
            # 路线先验词典模糊匹配（仅提候选，不静默替换）
            if vocab:
                cands = fuzzy_match_vocab(cleaned, vocab)
                if cands:
                    rec_candidates.extend([{"field": f, **c} for c in cands])
        # 自动从名称/标题提取缺失的 exit_ref（非破坏性）
        if not new_rec.get("exit_ref"):
            label = str(new_rec.get("name") or new_rec.get("title") or "")
            em = EXIT_NUM_IN_TEXT_RE.search(label)
            if em:
                new_rec["exit_ref"] = em.group(1)
                new_rec["exit_ref_inferred"] = True
        if rec_issues or rec_candidates:
            new_rec["ocr_suspect"] = True
            review_queue.append({
                "index": idx,
                "t": new_rec.get("t"),
                "name": new_rec.get("name") or new_rec.get("title") or "",
                "source": new_rec.get("source") or "",
                "issues": rec_issues,
                "fuzzy_candidates": rec_candidates,
                "action": "建议裁切对应时间戳画面交由 VLM 复读，或用高德/百度/腾讯核验官方名称",
            })
        out.append(new_rec)
    return out, fixes, review_queue


def selftest() -> int:
    cases = [
        ("出口 43 G15福家高 17km", "出口 43 G15 沈海高速 17km"),
        ("出口 24 G92#家高进 10km", "出口 24 G92 10km"),
        ("出口 24 G92精家高选 9km", "出口 24 G92 9km"),
        ("出口 24 G92服家高 9km", "出口 24 G92 9km"),
        ("迎进入浙江省", "欢迎进入浙江省"),
        ("皮绕城高速", "宁波绕城高速"),
        ("慈城大桥 ｜ 乔长3201m", "慈城大桥 ｜ 桥长3201m"),
        ("GI5 K 1472 + 700", "G15 K1472+700"),
        ("S9]", "S9"),
        ("G9221]", "G9221"),
        ("G1522]", "G1522"),
        ("G1521]", "G1521"),
        ("国家高進", "国家高速"),
        ("国家高造", "国家高速"),
        ("州湾跨海大桥", "杭州湾跨海大桥"),
        ("湾环线北线", "杭州湾环线北线"),
        ("湾环线北线杭浦", "杭州湾环线北线（杭浦）"),
        ("州绕城高速", "杭州绕城高速"),
        ("团谨 ｜ 雾慎 ｜ 路驾 ｜ 段驶", "团雾路段 ｜ 谨慎驾驶"),
        ("前靠 ｜ 方右 ｜ 出行 ｜ 口驶", "前方出口 ｜ 靠右行驶"),
        ("北岸 ｜ 前提 ｜ 方前 ｜ 出靠 ｜ 口右", "北岸 ｜ 前方出口 ｜ 提前靠右"),
        ("严倒停 ｜ 禁车车", "严禁倒车 ｜ 停车"),
        ("嘉善 ｜ 嘉兴 ｜ 杭州", "嘉善 ｜ 嘉兴 ｜ 杭州"),
    ]
    for raw, exp in cases:
        got, chg = clean_text(raw)
        assert got == exp, "OCR 清洗失败: %r -> %r (期望 %r)" % (raw, got, exp)
        if raw != exp:
            assert chg, "应记录修改规则: %r" % raw
    # 2. 路线先验模糊匹配
    vocab = build_route_vocab(
        segdefs=[{"name": "G1504 宁波绕城高速", "short": "宁波绕城"}],
        nodes=[{"name": "慈城互通", "source": "osm"}, {"name": "沈海高速", "source": "amap"}],
    )
    fuz = fuzzy_match_vocab("宁坡绕城", vocab, cutoff=0.7)
    assert fuz and fuz[0]["candidate"] in ("宁波绕城", "宁波绕城高速"), fuz
    # 3. 多帧时序投票
    voted = temporal_vote([
        {"t": 10.0, "text": "G92#家高进"},
        {"t": 10.5, "text": "G92"},
        {"t": 11.0, "text": "G92"},
        {"t": 20.0, "text": "欢迎进入浙江省"},
    ], window_s=2.0)
    assert len(voted) == 2 and voted[0]["winner"] == "G92" and voted[0]["vote_ratio"] == 1.0, voted
    # 4. 乱码检测（通用规则，不依赖黑名单）
    assert detect_ocr_suspects("未知高速#123")
    assert detect_ocr_suspects("出口 3018 G1504 13km")
    assert not detect_ocr_suspects("出口 189 S4 2km")
    assert not detect_ocr_suspects("前方出口 ｜ 提前靠右")
    assert not detect_ocr_suspects("临近出口 ｜ 提前靠右")
    assert detect_ocr_suspects("G922]")
    assert detect_ocr_suspects("出口 50 石湖荡 ｜ 出口 56 新浜 km")
    assert detect_ocr_suspects("出口 ? 海天一洲 15km")
    assert detect_ocr_suspects("出口 G1521 5km")

    print("ocr_clean selftest OK (regex=%d, fuzzy=OK, vote=OK, suspect=OK)" % len(cases))
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="通用 OCR 清洗、模糊匹配、多帧投票与待复核队列")
    ap.add_argument("--input", type=Path, help="输入 JSON（nodes / events / samples 列表）")
    ap.add_argument("--output", type=Path, help="输出清洗后 JSON")
    ap.add_argument("--vocab", type=Path, help="可选先验词典 JSON（segdefs / waypoints / nodes）")
    ap.add_argument("--review-out", type=Path, help="可选输出待复核队列 ocr_review_queue.json")
    ap.add_argument("--mode", choices=["clean", "vote"], default="clean", help="clean=清洗记录 / vote=多帧投票")
    ap.add_argument("--window-s", type=float, default=3.0, help="vote 模式时间窗口（秒）")
    ap.add_argument("--fields", default="name,title,desc,verify_note", help="clean 模式要清洗的字段（逗号分隔）")
    ap.add_argument("--selftest", action="store_true", help="运行内置测试用例")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.input or not args.output:
        ap.error("需要 --input/--output 或 --selftest")
    data = json.loads(args.input.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        print("ERROR: 输入 JSON 应为数组", file=sys.stderr)
        return 2

    if args.mode == "vote":
        voted = temporal_vote(data, window_s=args.window_s)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(voted, ensure_ascii=False, indent=2), encoding="utf-8")
        print("temporal_vote: %d raw -> %d cluster(s)" % (len(data), len(voted)))
        return 0

    vocab: List[str] = []
    if args.vocab and args.vocab.exists():
        vdata = json.loads(args.vocab.read_text(encoding="utf-8"))
        if isinstance(vdata, list):
            vocab = build_route_vocab(segdefs=vdata, nodes=vdata)
    fields = [x.strip() for x in args.fields.split(",") if x.strip()]
    cleaned, fixes, review_queue = clean_records(data, fields, vocab=vocab)
    mix_warns = check_exit_ref_consistency(cleaned)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.review_out:
        args.review_out.write_text(json.dumps(review_queue, ensure_ascii=False, indent=2), encoding="utf-8")
    print("cleaned %d record(s), %d fix(es), %d review item(s), %d exit_ref warning(s)" % (
        len(cleaned), len(fixes), len(review_queue), len(mix_warns)))
    for w in mix_warns:
        print("WARNING:", w["message"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
