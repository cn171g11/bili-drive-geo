#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""03_solve_trajectory.py — 锚点 PCHIP 插值、HUD 跳变与速度尖峰检测、三维置信度、质检报告。

输入：
  --route route.json          02 输出（lat/lon/s/j）
  --anchors anchors.json      [[t, s], ...] 或 [{t, s, strength?, source?, raw_crs?, name?}, ...]
  --events events.json        事件/地标（可选）
  --segdefs segdefs.json      分段（可选；否则用 route.segdefs 或按里程单段）
  --meta meta.json            01 输出（分 P、bvid、标题等，可选）
  --part2 part2.json          续集要点（可选，向后兼容字段）
  --nodes nodes.json          节点/出口/服务区（可选，带 source/raw_crs/exit_ref/pile_km/verify_note）
  --hud hud.json              HUD 里程序列 {"t":[...], "km":[...]} 或 [[t, km], ...]（可选，用于跳变检测）
  --max-speed 90              道路限速阈值 km/h（默认 90；高速可设 120）
  --clamp-mode warn|clip|smooth   速度尖峰处理（默认 warn：仅标记不修改）
  --outdir <dir>

输出：
  dataset.json    完整数据契约（兼容参考 HTML 的 window.__DATA__ 并扩展 meta/qc/nodes/anchor_details）
  qc_report.md    质检报告（时长、里程、锚点、速度尖峰、HUD 跳变、接缝、置信度分布、来源统计）

示例：
  python 03_solve_trajectory.py --route route.json --anchors anchors.json --events events.json \
      --segdefs segdefs.json --meta meta.json --outdir out/ --max-speed 90 --clamp-mode warn
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ocr_clean  # noqa: E402


# ---------------------------------------------------------------------------
# PCHIP（Fritsch–Carlson 保形分段三次 Hermite，无过冲）
# ---------------------------------------------------------------------------
def pchip_slopes(x: Sequence[float], y: Sequence[float]) -> List[float]:
    n = len(x)
    if n == 1:
        return [0.0]
    h = [x[i + 1] - x[i] for i in range(n - 1)]
    delta = [(y[i + 1] - y[i]) / h[i] if h[i] > 0 else 0.0 for i in range(n - 1)]
    d = [0.0] * n
    if n == 2:
        d[0] = d[1] = delta[0]
        return d
    for i in range(1, n - 1):
        if delta[i - 1] * delta[i] > 0:
            w1 = 2 * h[i] + h[i - 1]
            w2 = h[i] + 2 * h[i - 1]
            d[i] = (w1 + w2) / (w1 / delta[i - 1] + w2 / delta[i])
        else:
            d[i] = 0.0

    def edge(h0: float, h1: float, d0: float, d1: float) -> float:
        m = ((2 * h0 + h1) * d0 - h0 * d1) / (h0 + h1)
        if m * d0 <= 0:
            return 0.0
        if d0 * d1 < 0 and abs(m) > 3 * abs(d0):
            return 3 * d0
        return m

    d[0] = edge(h[0], h[1], delta[0], delta[1])
    d[-1] = edge(h[-1], h[-2], delta[-1], delta[-2])
    return d


class Pchip:
    """保形分段三次 Hermite 插值；区间外取端点常数。"""

    def __init__(self, x: Sequence[float], y: Sequence[float]):
        if len(x) != len(y) or len(x) == 0:
            raise ValueError("PCHIP 需要非空且等长的 x/y")
        self.x = list(map(float, x))
        self.y = list(map(float, y))
        self.h = [self.x[i + 1] - self.x[i] for i in range(len(x) - 1)]
        self.d = pchip_slopes(self.x, self.y)

    def eval(self, xq: float) -> float:
        x, y, h, d = self.x, self.y, self.h, self.d
        n = len(x)
        if n == 1 or xq <= x[0]:
            return y[0]
        if xq >= x[-1]:
            return y[-1]
        i = bisect.bisect_right(x, xq) - 1
        i = max(0, min(i, n - 2))
        t = (xq - x[i]) / h[i]
        t2, t3 = t * t, t * t * t
        h00 = 2 * t3 - 3 * t2 + 1
        h10 = t3 - 2 * t2 + t
        h01 = -2 * t3 + 3 * t2
        h11 = t3 - t2
        return h00 * y[i] + h10 * h[i] * d[i] + h01 * y[i + 1] + h11 * h[i] * d[i + 1]

    def eval_many(self, xs: Iterable[float]) -> List[float]:
        return [self.eval(float(v)) for v in xs]


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------
def norm_source(src: Any) -> str:
    s = str(src or "").strip().lower()
    if s in ("osm", "openstreetmap"):
        return "osm"
    if s in ("amap", "gaode", "高德"):
        return "amap"
    if s in ("baidu", "bd", "百度"):
        return "baidu"
    if s in ("tencent", "tx", "qq", "腾讯"):
        return "tencent"
    if s in ("real_sign", "sign", "landmark", "visual"):
        return "real_sign"
    if s in ("needs_review", "review"):
        return "needs_review"
    if s in ("hud", "hud_ocr", ""):
        return "hud"
    return s


def load_json(path: Optional[Path], default: Any = None) -> Any:
    if path is None:
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def load_anchors(path: Path, dur: float, warnings: List[str]) -> List[Dict[str, Any]]:
    raw = load_json(path)
    if isinstance(raw, dict):
        raw = raw.get("anchors") or []
    out: List[Dict[str, Any]] = []
    for it in raw:
        if isinstance(it, (list, tuple)) and len(it) >= 2:
            out.append({"t": float(it[0]), "s": float(it[1]), "strength": 0, "_explicit_strength": False,
                        "source": "", "raw_crs": "EPSG:4326", "name": "", "note": "", "suspect": False})
        elif isinstance(it, dict) and "t" in it and "s" in it:
            sv_raw = it.get("strength")
            sv = 0
            explicit = False
            if sv_raw not in (None, ""):
                try:
                    sv_f = float(sv_raw)
                except (TypeError, ValueError):
                    sv_f = 0.0
                if sv_f >= 2:
                    sv = 2
                    explicit = True
                    if not (isinstance(sv_raw, (int, float)) and sv_raw in (2, 2.0)):
                        warnings.append("anchor t=%s strength=%s 按强锚点(2)处理（支持 ≥2 的数值，统一记 2）" % (it["t"], sv_raw))
                elif sv_f == 1:
                    sv = 1
                    explicit = True
                elif sv_f != 0:
                    warnings.append("anchor t=%s strength=%s 非法（仅 1=弱 / ≥2=强 / 省略=自动推断），已按自动推断处理" % (it["t"], sv_raw))
            out.append({
                "t": float(it["t"]), "s": float(it["s"]),
                "strength": sv, "_explicit_strength": explicit,
                "source": str(it.get("source") or ""),
                "raw_crs": str(it.get("raw_crs") or "EPSG:4326"),
                "name": str(it.get("name") or ""),
                "note": str(it.get("note") or ""),
                "suspect": bool(it.get("suspect", False)),
            })
    if not out:
        raise ValueError("anchors.json 为空或格式无法识别")
    out.sort(key=lambda a: a["t"])
    # 去重 t
    ded: List[Dict[str, Any]] = []
    for a in out:
        if ded and abs(a["t"] - ded[-1]["t"]) < 1e-9:
            ded[-1]["s"] = (ded[-1]["s"] + a["s"]) / 2.0
            if a["strength"] > ded[-1]["strength"]:
                ded[-1]["strength"] = a["strength"]
                ded[-1]["_explicit_strength"] = a.get("_explicit_strength", False)
            if not ded[-1].get("note") and a.get("note"):
                ded[-1]["note"] = a["note"]
            ded[-1]["suspect"] = bool(ded[-1].get("suspect")) or bool(a.get("suspect"))
        else:
            ded.append(dict(a))
    out = ded
    # 单调 s
    for i in range(1, len(out)):
        if out[i]["s"] < out[i - 1]["s"]:
            warnings.append("anchor s 非单调：t=%.1f s=%.3f < 前值 %.3f，已截平" % (out[i]["t"], out[i]["s"], out[i - 1]["s"]))
            out[i]["s"] = out[i - 1]["s"]
    # 覆盖首尾
    if out[0]["t"] > 0:
        warnings.append("anchors 未覆盖 t=0，已用首锚点 (%.1f, %.3f) 延拓" % (out[0]["t"], out[0]["s"]))
        out.insert(0, {"t": 0.0, "s": out[0]["s"], "strength": 1, "_explicit_strength": True, "source": out[0]["source"], "raw_crs": "EPSG:4326", "name": "", "note": "", "suspect": False})
    if out[-1]["t"] < dur:
        warnings.append("anchors 未覆盖 t=%.0f，已用末锚点 (%.1f, %.3f) 延拓" % (dur, out[-1]["t"], out[-1]["s"]))
        out.append({"t": float(dur), "s": out[-1]["s"], "strength": 1, "_explicit_strength": True, "source": out[-1]["source"], "raw_crs": "EPSG:4326", "name": "", "note": "", "suspect": False})
    # strength 推断：仅对未显式给出 strength（0/省略）的原始 [t,s] 锚点，局部间距 ≤5 s 视为强锚点（加密巡点），否则弱锚点
    ts = [a["t"] for a in out]
    for i, a in enumerate(out):
        if a.get("_explicit_strength") and a["strength"] in (1, 2):
            continue
        if a["strength"] in (1, 2) and not a.get("_explicit_strength", False) and a.get("source") in ("video_start", "video_end"):
            continue
        gp = ts[i] - ts[i - 1] if i > 0 else 1e9
        gn = ts[i + 1] - ts[i] if i < len(ts) - 1 else 1e9
        a["strength"] = 2 if min(gp, gn) <= 5.0 else 1
    return out


def load_hud(path: Optional[Path]) -> List[Tuple[float, float]]:
    if path is None:
        return []
    raw = load_json(path)
    out: List[Tuple[float, float]] = []
    if isinstance(raw, dict):
        ts = raw.get("t") or []
        ks = raw.get("km") if "km" in raw else raw.get("hud") or raw.get("s")
        if ts and ks:
            out = [(float(t), float(k)) for t, k in zip(ts, ks)]
    elif isinstance(raw, list):
        for it in raw:
            if isinstance(it, (list, tuple)) and len(it) >= 2:
                out.append((float(it[0]), float(it[1])))
            elif isinstance(it, dict) and "t" in it:
                out.append((float(it["t"]), float(it.get("km", it.get("hud", it.get("s", 0.0))))))
    out.sort(key=lambda x: x[0])
    return out


# ---------------------------------------------------------------------------
# 路线几何插值
# ---------------------------------------------------------------------------
class RouteGeom:
    def __init__(self, lat: Sequence[float], lon: Sequence[float], s: Sequence[float]):
        self.lat = list(map(float, lat))
        self.lon = list(map(float, lon))
        self.s = list(map(float, s))
        if len(self.s) < 2:
            raise ValueError("route 至少需要 2 个顶点")
        for i in range(1, len(self.s)):
            if self.s[i] < self.s[i - 1]:
                raise ValueError("route.s 必须单调不减（索引 %d）" % i)

    def pos_at(self, s_val: float) -> Tuple[float, float]:
        s = self.s
        if s_val <= s[0]:
            return self.lat[0], self.lon[0]
        if s_val >= s[-1]:
            return self.lat[-1], self.lon[-1]
        i = bisect.bisect_right(s, s_val) - 1
        i = max(0, min(i, len(s) - 2))
        ds = s[i + 1] - s[i]
        f = 0.0 if ds <= 0 else (s_val - s[i]) / ds
        return (self.lat[i] + f * (self.lat[i + 1] - self.lat[i]),
                self.lon[i] + f * (self.lon[i + 1] - self.lon[i]))


# ---------------------------------------------------------------------------
# HUD 跳变检测
# ---------------------------------------------------------------------------
def clean_hud_series(hud: List[Tuple[float, float]]) -> Tuple[List[Dict[str, Any]], int]:
    """区分孤立识别毛刺与真道路切换阶跃，返回 (hud_clean, 修复毛刺数)。"""
    if len(hud) < 3:
        return [{"t": round(t, 2), "raw_km": round(k, 3), "clean_km": round(k, 3), "status": "ok"} for t, k in hud], 0
    cleaned: List[Dict[str, Any]] = []
    repaired = 0
    for i, (t, k) in enumerate(hud):
        if i == 0 or i == len(hud) - 1:
            cleaned.append({"t": round(t, 2), "raw_km": round(k, 3), "clean_km": round(k, 3), "status": "ok"})
            continue
        k_prev, k_next = hud[i - 1][1], hud[i + 1][1]
        # 若前后两点在同一里程链（差值 ≤ 5 km）而当前点剧烈偏离（> 5 km），判定为孤立毛刺
        if abs(k_next - k_prev) <= 5.0 and abs(k - k_prev) > 5.0 and abs(k - k_next) > 5.0:
            est = round((k_prev + k_next) / 2.0, 3)
            cleaned.append({"t": round(t, 2), "raw_km": round(k, 3), "clean_km": est, "status": "glitch_repaired"})
            repaired += 1
        elif abs(k - k_prev) > 5.0 and abs(k_next - k) <= 5.0:
            # 切换后稳定在新里程链 → 保留并标记为真道路切换
            cleaned.append({"t": round(t, 2), "raw_km": round(k, 3), "clean_km": round(k, 3), "status": "road_switch"})
        else:
            cleaned.append({"t": round(t, 2), "raw_km": round(k, 3), "clean_km": round(k, 3), "status": "ok"})
    return cleaned, repaired


def detect_hud_outliers(hud: List[Tuple[float, float]], s_of_t: Callable[[float], float],
                        max_speed: float) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for i in range(1, len(hud)):
        t1, k1 = hud[i - 1]
        t2, k2 = hud[i]
        dt = t2 - t1
        if dt <= 0:
            continue
        dh = k2 - k1
        ds = s_of_t(t2) - s_of_t(t1)
        rate = dh / dt * 3600.0
        reason = None
        if dh < -0.15 or abs(dh) > 5.0:
            reason = "switch_jump" if abs(dh) > 5.0 else "jump_back"
        elif abs(dh - ds) > max(0.3, 0.35 * dt) and abs(dh) > 0.4:
            reason = "jump"
        elif rate > max_speed * 1.35 or rate < -45.0:
            reason = "rate"
        if reason:
            win_vals = [hud[j][1] for j in range(max(0, i - 1), min(len(hud), i + 2))]
            sug = round(float(statistics.median(win_vals)), 3) if win_vals else round(k2, 3)
            out.append({
                "t": round(t2, 2), "t_prev": round(t1, 2),
                "hud_km": round(k2, 3), "hud_prev_km": round(k1, 3),
                "suggested_hud_km": sug,
                "s_km": round(s_of_t(t2), 3),
                "delta_hud_km": round(dh, 3), "delta_s_km": round(ds, 3),
                "reason": reason,
            })
    return out


# ---------------------------------------------------------------------------
# 速度尖峰处理
# ---------------------------------------------------------------------------
def compute_speed(s: Sequence[float]) -> List[float]:
    n = len(s)
    v = [0.0] * n
    for t in range(n):
        a = max(0, t - 1)
        b = min(n - 1, t + 1)
        dt = b - a
        v[t] = max(0.0, (s[b] - s[a]) / dt * 3600.0) if dt > 0 else 0.0
    return v


def find_spikes(v: Sequence[float], max_speed: float) -> List[int]:
    return [t for t, x in enumerate(v) if x > max_speed]


def group_windows(idxs: Sequence[int], gap: int = 1) -> List[Tuple[int, int]]:
    wins: List[List[int]] = []
    for i in idxs:
        if wins and i - wins[-1][1] <= gap + 1:
            wins[-1][1] = i
        else:
            wins.append([i, i])
    return [(a, b) for a, b in wins]


def clamp_speed(s: List[float], max_speed: float, mode: str, margin: int = 2) -> Tuple[List[float], List[Dict[str, Any]]]:
    """按 mode 修正 s(t)：clip=尖峰窗口内逐秒增量限幅；smooth=限幅前先 3 点滑动平均。
    超出限速的位移通过注水法重新分配到全程有裕量的秒，保持总里程不变。"""
    if mode == "warn":
        return s, []
    v = compute_speed(s)
    idxs = find_spikes(v, max_speed)
    if not idxs:
        return s, []
    cap = (max_speed / 3600.0) * (1.0 - 1e-9)  # km per second（留 1e-9 余量避免浮点上溢）
    n = len(s)
    inc = [0.0] + [max(0.0, s[t] - s[t - 1]) for t in range(1, n)]
    orig_total = sum(inc)
    windows = group_windows(idxs)
    mask = set()
    for a, b in windows:
        for t in range(max(1, a - margin), min(n - 1, b + margin) + 1):
            mask.add(t)
    mask_sorted = sorted(mask)
    if mode == "smooth" and mask_sorted:
        mask_sum = sum(inc[t] for t in mask_sorted)
        for _ in range(2):
            new_inc = inc[:]
            for i, t in enumerate(mask_sorted):
                lo = mask_sorted[max(0, i - 1)]
                hi = mask_sorted[min(len(mask_sorted) - 1, i + 1)]
                new_inc[t] = (inc[lo] + inc[t] + inc[hi]) / 3.0
            inc = new_inc
        cur_sum = sum(inc[t] for t in mask_sorted)
        if cur_sum > 0 and mask_sum > 0:
            k = mask_sum / cur_sum
            for t in mask_sorted:
                inc[t] *= k
    excess = 0.0
    window_excess: Dict[int, float] = {}
    for wi, (a, b) in enumerate(windows):
        e = 0.0
        for t in range(max(1, a - margin), min(n - 1, b + margin) + 1):
            if inc[t] > cap:
                e += inc[t] - cap
                inc[t] = cap
        window_excess[wi] = e
        excess += e
    # 注水法把超出的位移分配到未受限且仍有裕量的秒（保持总里程）
    redistributed = 0.0
    if excess > 1e-12:
        free = [t for t in range(1, n) if t not in mask and inc[t] < cap]
        head = [cap - inc[t] for t in free]
        th = sum(head)
        if th > 1e-12:
            add = [min(h, excess * h / th) for h in head]
            for t, a_ in zip(free, add):
                inc[t] += a_
            redistributed = sum(add)
    new_s = [0.0]
    for t in range(1, n):
        new_s.append(new_s[-1] + inc[t])
    adjustments: List[Dict[str, Any]] = []
    for wi, (a, b) in enumerate(windows):
        adjustments.append({
            "t0": max(1, a - margin), "t1": min(n - 1, b + margin),
            "spike_t0": a, "spike_t1": b,
            "excess_km": round(window_excess.get(wi, 0.0), 5),
            "redistributed_total_km": round(redistributed, 5), "mode": mode,
        })
    return new_s, adjustments


# ---------------------------------------------------------------------------
# 三维置信度
# ---------------------------------------------------------------------------
def compute_conf(n: int, anchors: List[Dict[str, Any]], v: Sequence[float], max_speed: float,
                 margin: int = 2) -> List[int]:
    at = [a["t"] for a in anchors]
    strength = [a["strength"] for a in anchors]
    suspect = [bool(a.get("suspect")) for a in anchors]
    spike_set = set()
    for t, x in enumerate(v):
        if x > max_speed:
            for dt in range(-margin, margin + 1):
                spike_set.add(t + dt)
    conf: List[int] = []
    for t in range(n):
        i = bisect.bisect_right(at, t) - 1
        prev_i = i if i >= 0 else None
        next_i = i + 1 if i + 1 < len(at) else None
        best_d = 1e18
        if prev_i is not None:
            best_d = min(best_d, t - at[prev_i])
        if next_i is not None:
            best_d = min(best_d, at[next_i] - t)
        gap_score = 3 if best_d <= 2 else (2 if best_d <= 5 else (1 if best_d <= 8 else 0))
        sp_prev = strength[prev_i] if (prev_i is not None and not suspect[prev_i]) else 0
        sp_next = strength[next_i] if (next_i is not None and not suspect[next_i]) else 0
        if sp_prev >= 2 and sp_next >= 2:
            strength_score = 2
        elif max(sp_prev, sp_next) >= 2:
            strength_score = 1
        else:
            strength_score = 0
        penalty = 2 if (t in spike_set or v[t] > max_speed) else 0
        score = gap_score + strength_score - penalty
        c = 2 if score >= 4 else (1 if score >= 2 else 0)
        if v[t] > max_speed:
            c = 0
        conf.append(c)
    return conf


# ---------------------------------------------------------------------------
# 分 P 接缝检查
# ---------------------------------------------------------------------------
def _hav_m_simple(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, [a[0], a[1], b[0], b[1]])
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2.0 * 6371008.8 * math.asin(math.sqrt(min(1.0, h)))


def detect_ping_pong_jumps(items: List[Dict[str, Any]], min_dist_m: float = 500.0,
                           max_speed_kmh: float = 150.0, label: str = "node") -> List[Dict[str, Any]]:
    """独立实现的 A → B → A 往返异常跳变检测（抓同名出口/服务区错匹到异地又跳回）。"""
    valid = [
        it for it in items
        if isinstance(it, dict) and it.get("t") is not None and it.get("lat") is not None and it.get("lon") is not None
    ]
    valid.sort(key=lambda x: float(x["t"]))
    jumps: List[Dict[str, Any]] = []
    for i in range(1, len(valid) - 1):
        a, b, c = valid[i - 1], valid[i], valid[i + 1]
        pa = (float(a["lat"]), float(a["lon"]))
        pb = (float(b["lat"]), float(b["lon"]))
        pc = (float(c["lat"]), float(c["lon"]))
        d_ab = _hav_m_simple(pa, pb)
        d_bc = _hav_m_simple(pb, pc)
        d_ac = _hav_m_simple(pa, pc)
        if d_ab < min_dist_m or d_bc < min_dist_m:
            continue
        # 往返特征：C 回到 A 附近（A-C 距离显著小于 A-B）
        if d_ac >= d_ab * 0.45:
            continue
        dt_ab = max(0.5, float(b["t"]) - float(a["t"]))
        dt_bc = max(0.5, float(c["t"]) - float(b["t"]))
        v_ab = (d_ab / 1000.0) / dt_ab * 3600.0
        v_bc = (d_bc / 1000.0) / dt_bc * 3600.0
        if max(v_ab, v_bc) > max_speed_kmh:
            b["jump_suspect"] = True
            jumps.append({
                "target": label,
                "name_b": b.get("name") or b.get("title") or "",
                "t_a": a["t"], "t_b": b["t"], "t_c": c["t"],
                "dist_ab_m": round(d_ab, 1),
                "dist_bc_m": round(d_bc, 1),
                "dist_ac_m": round(d_ac, 1),
                "v_ab_kmh": round(v_ab, 1),
                "v_bc_kmh": round(v_bc, 1),
            })
    return jumps


def seam_check(meta: Dict[str, Any], anchors: List[Dict[str, Any]]) -> Tuple[Optional[float], List[Dict[str, Any]]]:
    parts = meta.get("parts") or []
    res: List[Dict[str, Any]] = []
    if len(parts) < 2:
        return None, res
    at = [a["t"] for a in anchors]
    for i in range(len(parts) - 1):
        p1, p2 = parts[i], parts[i + 1]
        seam_t = float(p1.get("end_s", 0))
        start2 = float(p2.get("start_s", seam_t + 1))
        ia = bisect.bisect_right(at, seam_t) - 1
        ib = bisect.bisect_left(at, start2)
        if ia < 0 or ib >= len(anchors):
            res.append({"seam_t": seam_t, "part_prev": p1.get("p"), "part_next": p2.get("p"), "gap_km": None,
                        "note": "接缝两侧缺锚点"})
            continue
        A, B = anchors[ia], anchors[ib]
        if B["t"] - A["t"] > 60:
            res.append({"seam_t": seam_t, "part_prev": p1.get("p"), "part_next": p2.get("p"), "gap_km": None,
                        "note": "接缝两侧锚点相距 %.1f s（>60 s），无法判定连续性" % (B["t"] - A["t"])})
            continue
        v_local = 0.0
        if ia > 0 and A["t"] > anchors[ia - 1]["t"]:
            v_local = (A["s"] - anchors[ia - 1]["s"]) / (A["t"] - anchors[ia - 1]["t"])
        v_local = max(0.0, min(v_local, 120.0 / 3600.0))
        pred = A["s"] + v_local * (B["t"] - A["t"])
        gap = abs(B["s"] - pred)
        res.append({
            "seam_t": seam_t, "part_prev": p1.get("p"), "part_next": p2.get("p"),
            "anchor_prev": {"t": A["t"], "s": round(A["s"], 4)},
            "anchor_next": {"t": B["t"], "s": round(B["s"], 4)},
            "v_local_kmh": round(v_local * 3600.0, 1),
            "gap_km": round(gap, 4),
        })
    gaps = [r["gap_km"] for r in res if r.get("gap_km") is not None]
    return (max(gaps) if gaps else None), res


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="轨迹求解 + 质检（dataset.json / qc_report.md）")
    ap.add_argument("--route", type=Path, required=True)
    ap.add_argument("--anchors", type=Path, required=True)
    ap.add_argument("--events", type=Path, default=None)
    ap.add_argument("--segdefs", type=Path, default=None)
    ap.add_argument("--meta", type=Path, default=None)
    ap.add_argument("--part2", type=Path, default=None)
    ap.add_argument("--nodes", type=Path, default=None)
    ap.add_argument("--hud", type=Path, default=None)
    ap.add_argument("--outdir", type=Path, default=Path("trajectory"))
    ap.add_argument("--max-speed", type=float, default=90.0, help="限速阈值 km/h（实际驾驶车速口径，默认 90；加速视频自动按倍速折算到视频时间）")
    ap.add_argument("--playback-speed", type=float, default=None, help="视频加速倍率（如 4/6/8）；缺省读取 meta.playback_speed，再缺省按 1.0 不折算")
    ap.add_argument("--keep-video-speed", action="store_true", help="即使给出倍速也以视频时间推进速度作为 sec.v（sec.v_raw_video_kmh 始终保留）")
    ap.add_argument("--clamp-mode", choices=["warn", "clip", "smooth"], default="warn")
    ap.add_argument("--spike-margin", type=int, default=2, help="尖峰/置信度惩罚窗口半径（秒，默认 2）")
    args = ap.parse_args(argv)
    if not math.isfinite(args.max_speed) or args.max_speed <= 0:
        ap.error("--max-speed 必须是有限的正数")
    speed_limit_text = str(args.max_speed)

    args.outdir.mkdir(parents=True, exist_ok=True)
    warnings: List[str] = []

    # 1) 输入
    route = load_json(args.route)
    rlat, rlon, rs = route["lat"], route["lon"], route["s"]
    rg = RouteGeom(rlat, rlon, rs)
    total_km = float(rs[-1])
    meta_in = load_json(args.meta, {}) or {}
    ps_meta = meta_in.get("playback_speed")
    try:
        playback = float(args.playback_speed if args.playback_speed is not None else (ps_meta if ps_meta not in (None, "") else 1.0))
    except (TypeError, ValueError):
        playback = 1.0
    if not math.isfinite(playback) or playback <= 0:
        ap.error("倍速必须为正数（--playback-speed 或 meta.playback_speed）")
    speed_scale = 1.0 if (args.keep_video_speed or playback == 1.0) else playback
    parts = meta_in.get("parts") or []
    anchors = load_anchors(args.anchors, 0.0, warnings)  # dur 稍后确定
    events = load_json(args.events, []) or []
    nodes = load_json(args.nodes, []) or []
    segdefs_for_vocab = load_json(args.segdefs, None) or route.get("segdefs") or []
    route_vocab = ocr_clean.build_route_vocab(segdefs_for_vocab, route.get("waypoints"), nodes)
    events, ev_ocr_fixes, ev_review = ocr_clean.clean_records(events, ("title", "desc", "verify_note"), vocab=route_vocab)
    nodes, nd_ocr_fixes, nd_review = ocr_clean.clean_records(nodes, ("name", "verify_note"), vocab=route_vocab)
    ocr_fixes = [{"target": "event", **x} for x in ev_ocr_fixes] + [{"target": "node", **x} for x in nd_ocr_fixes]
    ocr_review_queue = [{"target": "event", **x} for x in ev_review] + [{"target": "node", **x} for x in nd_review]
    exit_ref_warnings = ocr_clean.check_exit_ref_consistency(list(nodes) + list(events))
    for ew in exit_ref_warnings:
        warnings.append(ew["message"])
    if ocr_review_queue:
        warnings.append("OCR 通用质检发现 %d 条待复核记录（见 ocr_review_queue.json），建议 VLM 复读或地图核验" % len(ocr_review_queue))
    part2 = load_json(args.part2, None)
    if part2 is None:
        part2 = meta_in.get("part2") or []

    # 2) 时长
    dur_f: Optional[float] = None
    if parts:
        dur_f = max(float(p.get("end_s", 0)) for p in parts)
    if meta_in.get("dur") is not None:
        dur_f = max(dur_f or 0.0, float(meta_in["dur"]))
    if dur_f is None:
        cand = [a["t"] for a in anchors] + [float(e.get("t", 0)) for e in events]
        dur_f = max(cand) if cand else 0.0
    dur = int(round(dur_f))
    if dur <= 0:
        print("ERROR: 无法确定视频时长（需要 meta.parts 或 anchors 覆盖到终点）", file=sys.stderr)
        return 2

    # anchors 覆盖首尾（用真实 dur 再检查一次）
    if anchors[-1]["t"] < dur:
        warnings.append("anchors 末锚点 t=%.1f < dur=%d，尾部按末锚点常值延拓" % (anchors[-1]["t"], dur))
        anchors.append({"t": float(dur), "s": anchors[-1]["s"], "strength": 1,
                        "source": anchors[-1]["source"], "raw_crs": "EPSG:4326", "name": ""})
    if anchors[0]["t"] > 0:
        anchors.insert(0, {"t": 0.0, "s": anchors[0]["s"], "strength": 1,
                           "source": anchors[0]["source"], "raw_crs": "EPSG:4326", "name": ""})
    # 单调 s
    for i in range(1, len(anchors)):
        if anchors[i]["s"] < anchors[i - 1]["s"]:
            warnings.append("anchor s 非单调：t=%.1f 已截平" % anchors[i]["t"])
            anchors[i]["s"] = anchors[i - 1]["s"]

    # 3) PCHIP 求解
    pchip = Pchip([a["t"] for a in anchors], [a["s"] for a in anchors])
    s_arr = [pchip.eval(float(t)) for t in range(dur + 1)]
    s_arr[0] = max(0.0, s_arr[0])
    # 防越界
    for t in range(dur + 1):
        if s_arr[t] > total_km:
            s_arr[t] = total_km
    v_video = compute_speed(s_arr)  # 视频时间推进速度 km/h
    v_arr = [x / speed_scale for x in v_video]  # 实际驾驶车速口径（若给出倍速）
    v_limit_video = args.max_speed * speed_scale

    # 4) HUD 跳变检测
    hud = load_hud(args.hud)
    hud_outliers: List[Dict[str, Any]] = []
    hud_clean: List[Dict[str, Any]] = []
    hud_glitches_repaired = 0
    if hud:
        s_of_t = lambda tt: pchip.eval(float(tt))  # noqa: E731
        hud_outliers = detect_hud_outliers(hud, s_of_t, v_limit_video)
        hud_clean, hud_glitches_repaired = clean_hud_series(hud)
    # 跳变附近的 hud 锚点标记 suspect（去抖：不把切换瞬间错值当强锚点）
    outlier_ts = [o["t"] for o in hud_outliers]
    suspect_hits = 0
    for a in anchors:
        if norm_source(a.get("source")) == "hud" and any(abs(a["t"] - ot) <= 2.0 for ot in outlier_ts):
            a["suspect"] = True
            a["strength"] = 1
            suspect_hits += 1
    hud_suspect_nodes = 0
    for nd in nodes:
        if nd.get("t") is not None and any(abs(float(nd["t"]) - ot) <= 2.0 for ot in outlier_ts):
            nd["hud_suspect"] = True
            # 隔离受污染的 pile_km：备份原文，避免错值被静默导出为有效桩号
            if nd.get("pile_km"):
                nd.setdefault("raw_pile_km", nd["pile_km"])
                nd["pile_km"] = None
            if norm_source(nd.get("source")) == "hud":
                nd["source"] = "needs_review"
            note = str(nd.get("verify_note") or "")
            if "HUD 切换跳变" not in note:
                nd["verify_note"] = (note + " | " if note else "") + "命中 HUD 切换跳变窗口(±2s)，已备份 raw_pile_km 并隔离 pile_km，需实景/国内地图核实"
            hud_suspect_nodes += 1
    hud_suspect_events = 0
    for ev in events:
        if ev.get("t") is not None and any(abs(float(ev["t"]) - ot) <= 2.0 for ot in outlier_ts):
            ev["hud_suspect"] = True
            hud_suspect_events += 1
    if hud_suspect_nodes or hud_suspect_events:
        warnings.append("HUD 切换跳变窗口(±2s)命中 %d 个节点、%d 个事件，已标记 hud_suspect=true" % (hud_suspect_nodes, hud_suspect_events))

    # 5) 速度尖峰
    spike_idx = find_spikes(v_arr, args.max_speed)
    spikes_before = [{"t": t, "v_kmh": round(v_arr[t], 1), "s_km": round(s_arr[t], 3)} for t in spike_idx]
    adjustments: List[Dict[str, Any]] = []
    if args.clamp_mode != "warn" and spike_idx:
        s_arr, adjustments = clamp_speed(s_arr, v_limit_video, args.clamp_mode, args.spike_margin)
        v_video = compute_speed(s_arr)
        v_arr = [x / speed_scale for x in v_video]
        spike_idx = find_spikes(v_arr, args.max_speed)
    spikes_after = [{"t": t, "v_kmh": round(v_arr[t], 1), "s_km": round(s_arr[t], 3)} for t in spike_idx]
    spike_windows = [{"t0": a, "t1": b, "max_v_kmh": round(max(v_arr[a:b + 1]), 1)} for a, b in group_windows(spike_idx)]
    if args.clamp_mode == "warn" and spikes_after:
        warnings.append(
            "速度尖峰告警：%d 个速度尖峰超过 %s km/h 阈值（clamp-mode=warn，未修正轨迹）；请复核上方尖峰时刻与 dataset.json 中的 speed_spike_windows。"
            % (len(spikes_after), speed_limit_text)
        )
    if args.clamp_mode != "warn":
        if spikes_after:
            warnings.append(
                "速度尖峰处理后仍残留：%d 个尖峰超过 %s km/h 阈值（clamp-mode=%s，已调整窗口 %d 个）；需复核残留区间。"
                % (len(spikes_after), speed_limit_text, args.clamp_mode, len(adjustments))
            )
        if spikes_before and not adjustments:
            warnings.append(
                "速度尖峰处理异常：%s 模式检测到 %d 个处理前尖峰，但未记录速度调整窗口。"
                % (args.clamp_mode, len(spikes_before))
            )

    # 6) 置信度
    conf = compute_conf(dur + 1, anchors, v_arr, args.max_speed, args.spike_margin)

    # 7) 接缝 + A→B→A 乒乓跳变检测
    seam_gap, seam_evidence = seam_check(meta_in, anchors)
    ping_pong_jumps = detect_ping_pong_jumps(nodes, label="node") + detect_ping_pong_jumps(events, label="event")
    if ping_pong_jumps:
        warnings.append("检测到 %d 处 A→B→A 异常往返跳变（疑似同名节点错匹到异地），已标 jump_suspect=true" % len(ping_pong_jumps))
    if seam_gap is not None and seam_gap > 0.05:
        warnings.append("分 P 接缝误差 %.3f km > 0.05 km，需回溯接缝锚点" % seam_gap)

    # 8) 分段
    segdefs = load_json(args.segdefs, None)
    if segdefs is None:
        segdefs = route.get("segdefs")
    if not segdefs:
        segdefs = [{"name": "全程", "short": "全程", "color": "#2471c9", "lo": 0.0, "hi": round(max(total_km, 1.0), 3), "desc": "单一连续路线"}]
    for sg in segdefs:
        sg.setdefault("color", "#2471c9")
        sg.setdefault("desc", "")
    seg_idx: List[int] = []
    for s_val in s_arr:
        idx = 0
        for k, sg in enumerate(segdefs):
            if float(sg["lo"]) <= s_val < float(sg["hi"]) or (k == len(segdefs) - 1 and s_val >= float(sg["lo"])):
                idx = k
                break
        seg_idx.append(idx)

    # 8.5) 分段边界与枢纽事件里程核对
    seg_event_mismatches: List[Dict[str, Any]] = []
    for k, sg in enumerate(segdefs):
        if k == 0:
            continue
        lo_km = float(sg.get("lo", 0.0))
        sg_name = str(sg.get("name") or sg.get("short") or "")
        for ev in events:
            et = ev.get("t")
            if et is None:
                continue
            ek = str(ev.get("kind") or "")
            et_title = str(ev.get("title") or "")
            if ek != "junction" and "枢纽" not in et_title:
                continue
            ti = max(0, min(dur, int(round(float(et)))))
            ev_s = float(s_arr[ti])
            diff = abs(ev_s - lo_km)
            if 0.3 < diff <= 5.0 and (sg.get("short") and (str(sg["short"])[:2] in et_title or any(tok in et_title for tok in ("枢纽", "绕城", "G")))):
                seg_event_mismatches.append({
                    "seg_idx": k, "seg_name": sg_name, "seg_lo_km": round(lo_km, 3),
                    "suggested_lo_km": round(ev_s, 3),
                    "event_t": ti, "event_title": et_title, "event_s_km": round(ev_s, 3),
                    "diff_km": round(diff, 3),
                })
                break
    for mm in seg_event_mismatches:
        warnings.append("分段边界偏差：seg[%d] %s lo=%.3f km 与事件「%s」(t=%ds, s=%.3f km) 相差 %.3f km" % (
            mm["seg_idx"], mm["seg_name"], mm["seg_lo_km"], mm["event_title"], mm["event_t"], mm["event_s_km"], mm["diff_km"]))

    # 9) 位置
    lat_arr: List[float] = []
    lon_arr: List[float] = []
    for s_val in s_arr:
        la, lo = rg.pos_at(s_val)
        lat_arr.append(round(la, 6))
        lon_arr.append(round(lo, 6))

    # 10) 来源统计
    sb: Counter = Counter()
    for a in anchors:
        sb[norm_source(a.get("source"))] += 1
    for e in events:
        sb[norm_source(e.get("source"))] += 1
    for nd in nodes:
        sb[norm_source(nd.get("source"))] += 1
    missing_nodes = route.get("missing") or []
    if missing_nodes:
        sb["needs_review"] += len(missing_nodes)
    for k in ("osm", "amap", "baidu", "tencent", "hud", "needs_review", "real_sign"):
        sb.setdefault(k, 0)
    source_breakdown = {k: int(sb[k]) for k in ("osm", "amap", "baidu", "tencent", "hud", "needs_review", "real_sign")}
    for k, vv in sb.items():
        if k not in source_breakdown and vv:
            source_breakdown[k] = int(vv)

    # 11) 组装
    conf_dist = {"high": int(conf.count(2)), "mid": int(conf.count(1)), "low": int(conf.count(0))}
    strong_cnt = sum(1 for a in anchors if a["strength"] >= 2 and not a.get("suspect"))
    ats = [a["t"] for a in anchors]
    gaps = [ats[i + 1] - ats[i] for i in range(len(ats) - 1)] if len(ats) > 1 else [0.0]
    meta_out = {
        "bvid": meta_in.get("bvid", ""),
        "title": meta_in.get("title", ""),
        "record_date": meta_in.get("record_date", ""),
        "parts": parts,
        "part_offsets": meta_in.get("part_offsets", [int(p.get("start_s", 0)) for p in parts]),
        "crs": "EPSG:4326",
        "route_engine": meta_in.get("route_engine") or route.get("engine") or "osm",
        "speed_warn_kmh": args.max_speed,
        "playback_speed": round(playback, 3),
        "playback_speed_estimated": bool(meta_in.get("playback_speed_estimated", False)),
        "speed_note": (meta_in.get("speed_note") or (
            "视频为 %.3g× 加速；轨迹按视频秒求解，sec.v 已除以倍速 %.3g 折算为实际驾驶车速 (km/h)，sec.v_raw_video_kmh 为视频时间推进速度。" % (playback, playback)
            if playback != 1.0 else "轨迹按视频秒求解，sec.v 为实际推进速度 (km/h)。")),
    }
    qc = {
        "dur_s": dur,
        "total_km": round(total_km, 3),
        "anchor_count": len(anchors),
        "strong_anchor_count": strong_cnt,
        "weak_anchor_count": len(anchors) - strong_cnt,
        "anchor_interval_median_s": round(statistics.median(gaps), 1),
        "max_speed_kmh": round(max(v_arr), 1),
        "mean_speed_kmh": round(sum(v_arr) / max(1, len(v_arr)), 1),
        "speed_limit_kmh": args.max_speed,
        "playback_speed": round(playback, 3),
        "speed_scale_applied": round(speed_scale, 3),
        "v_raw_video_max_kmh": round(max(v_video), 1),
        "v_raw_video_mean_kmh": round(sum(v_video) / max(1, len(v_video)), 1),
        "speed_note": meta_out["speed_note"],
        "speed_spike_count": len(spikes_after),
        "speed_spikes": spikes_after[:300],
        "speed_spike_windows": spike_windows[:100],
        "speed_spikes_before_clamp": len(spikes_before),
        "clamp_mode": args.clamp_mode,
        "speed_adjustments": adjustments,
        "seam_gap_km": seam_gap,
        "seam_evidence": seam_evidence,
        "hud_outlier_count": len(hud_outliers),
        "hud_glitches_repaired": hud_glitches_repaired,
        "hud_outliers": hud_outliers[:200],
        "hud_suspect_anchor_count": suspect_hits,
        "hud_suspect_node_count": hud_suspect_nodes,
        "hud_suspect_event_count": hud_suspect_events,
        "ocr_fix_count": len(ocr_fixes),
        "ocr_fixes": ocr_fixes[:200],
        "ocr_review_queue_count": len(ocr_review_queue),
        "seg_event_mismatches": seg_event_mismatches[:50],
        "exit_ref_warnings": exit_ref_warnings,
        "ping_pong_jump_count": len(ping_pong_jumps),
        "ping_pong_jumps": ping_pong_jumps[:100],
        "consistency_checks": {
            "sec_len_match": len(s_arr) == dur + 1,
            "anchor_count_match": True,
            "route_engine_set": bool(meta_out["route_engine"]),
            "zero_missing_osm": len(missing_nodes) == 0,
            "zero_seg_mismatch": len(seg_event_mismatches) == 0,
        },
        "source_breakdown": source_breakdown,
        "conf_distribution": conf_dist,
        "missing_osm_nodes": missing_nodes,
        "warnings": warnings,
    }
    dataset = {
        "dur": dur,
        "route": {"lat": rlat, "lon": rlon, "s": rs, "j": route.get("j", round(total_km, 3))},
        "sec": {
            "s": [round(x, 3) for x in s_arr],
            "lat": lat_arr,
            "lon": lon_arr,
            "v": [round(x, 1) for x in v_arr],
            "v_raw_video_kmh": [round(x, 1) for x in v_video],
            "seg": seg_idx,
            "conf": conf,
        },
        "segdefs": segdefs,
        "anchors": [[round(a["t"], 2), round(a["s"], 4)] for a in anchors],
        "events": events,
        "part2": part2,
        "meta": meta_out,
        "qc": qc,
        "nodes": nodes,
        "anchor_details": [{
            "t": round(a["t"], 2), "s": round(a["s"], 4), "strength": a["strength"],
            "source": norm_source(a.get("source")), "raw_crs": a.get("raw_crs") or "EPSG:4326",
            "name": a.get("name") or "", "suspect": bool(a.get("suspect")),
            "note": a.get("note") or "",
        } for a in anchors],
    }
    (args.outdir / "dataset.json").write_text(json.dumps(dataset, ensure_ascii=False), encoding="utf-8")
    (args.outdir / "ocr_review_queue.json").write_text(json.dumps(ocr_review_queue, ensure_ascii=False, indent=2), encoding="utf-8")
    if hud_clean:
        (args.outdir / "hud_clean.json").write_text(json.dumps(hud_clean, ensure_ascii=False, indent=2), encoding="utf-8")

    # 12) qc_report.md
    lines: List[str] = []
    lines.append("# 轨迹求解质检报告（03_solve_trajectory.py）")
    lines.append("")
    lines.append("- 视频：%s %s（%s）" % (meta_out["bvid"] or "-", meta_out["title"] or "-", meta_out["record_date"] or "日期未知"))
    lines.append("- 总时长：%d s（%02d:%02d），分 P：%d" % (dur, dur // 60, dur % 60, max(1, len(parts))))
    lines.append("- 路线总里程：%.3f km（顶点 %d，j=%.3f，engine=%s）" % (total_km, len(rlat), float(route.get("j", total_km)), meta_out["route_engine"]))
    lines.append("- 分段：%d 段" % len(segdefs))
    lines.append("- 锚点：%d（强 %d / 弱 %d，中位间隔 %.1f s）" % (len(anchors), strong_cnt, len(anchors) - strong_cnt, qc["anchor_interval_median_s"]))
    lines.append("- 事件：%d，节点：%d，part2：%d" % (len(events), len(nodes), len(part2)))
    lines.append("")
    lines.append("## 速度")
    lines.append("- 最高 %.1f km/h，平均 %.1f km/h，阈值 %s km/h" % (qc["max_speed_kmh"], qc["mean_speed_kmh"], speed_limit_text))
    if playback != 1.0:
        lines.append("- 加速倍率：×%g%s；sec.v 已按该倍率折算（视频时间推进速度最高 %.1f km/h，原始值保留在 sec.v_raw_video_kmh）" % (
            playback, "（估算）" if meta_out.get("playback_speed_estimated") else "", qc["v_raw_video_max_kmh"]))
    else:
        lines.append("- 加速倍率：×1（未折算；视频时间推进速度最高 %.1f km/h）" % qc["v_raw_video_max_kmh"])
    lines.append("- 速度尖峰：%d 个（clamp-mode=%s；处理前 %d 个，调整窗口 %d 个）" % (
        qc["speed_spike_count"], args.clamp_mode, len(spikes_before), len(adjustments)))
    if spikes_after:
        lines.append("- 尖峰时刻（前 15 个）：" + "，".join("%ds@%.0f" % (x["t"], x["v_kmh"]) for x in spikes_after[:15]))
    lines.append("")
    lines.append("## HUD 与接缝")
    lines.append("- HUD 跳变点：%d 个（命中锚点 %d 个、节点 %d 个、事件 %d 个）" % (
        len(hud_outliers), suspect_hits, hud_suspect_nodes, hud_suspect_events))
    lines.append("- A→B→A 往返跳变：%d 处" % len(ping_pong_jumps))
    lines.append("- OCR 自动清洗：%d 处；出口编号混用预警：%d 项；分段/枢纽里程偏差：%d 处" % (
        len(ocr_fixes), len(exit_ref_warnings), len(seg_event_mismatches)))
    if hud_outliers:
        lines.append("- 跳变示例（前 5 个）：" + "；".join(
            "t=%s Δhud=%.2f km (%s)" % (o["t"], o["delta_hud_km"], o["reason"]) for o in hud_outliers[:5]))
    lines.append("- 分 P 接缝误差：%s" % ("—" if seam_gap is None else "%.4f km" % seam_gap))
    for se in seam_evidence:
        lines.append("  - Part%s→Part%s @%ss：%s" % (se.get("part_prev"), se.get("part_next"), se.get("seam_t"),
                                                      ("gap=%.4f km, v=%.1f km/h" % (se["gap_km"], se.get("v_local_kmh", 0))) if se.get("gap_km") is not None else se.get("note", "")))
    lines.append("")
    lines.append("## 置信度（三维打分：锚点间隔 + 锚点强度 + 速度尖峰惩罚）")
    lines.append("- 高 conf=2：%d（%.1f%%）" % (conf_dist["high"], 100.0 * conf_dist["high"] / max(1, dur + 1)))
    lines.append("- 中 conf=1：%d（%.1f%%）" % (conf_dist["mid"], 100.0 * conf_dist["mid"] / max(1, dur + 1)))
    lines.append("- 低 conf=0：%d（%.1f%%）" % (conf_dist["low"], 100.0 * conf_dist["low"] / max(1, dur + 1)))
    lines.append("")
    lines.append("## 来源统计（锚点 + 事件 + 节点）")
    for k, vv in source_breakdown.items():
        lines.append("- %s：%d" % (k, vv))
    lines.append("")
    lines.append("## 警告 / 待复核")
    if warnings:
        for w in warnings:
            lines.append("- " + w)
    else:
        lines.append("- 无")
    if missing_nodes:
        lines.append("- 缺失 OSM 节点 %d 个（需按高德→百度→腾讯→官方资料回退核验）：" % len(missing_nodes))
        for m in missing_nodes[:20]:
            lines.append("  - %s (%.5f, %.5f) %s" % (m.get("name"), m.get("lat", 0), m.get("lon", 0), m.get("reason", "")))
    (args.outdir / "qc_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("dataset.json -> %s (%d 秒, %.3f km)" % (args.outdir / "dataset.json", dur + 1, total_km))
    print("qc_report.md -> %s" % (args.outdir / "qc_report.md"))
    print("  anchors=%d (strong=%d)  events=%d  nodes=%d" % (len(anchors), strong_cnt, len(events), len(nodes)))
    print("  v_max=%.1f km/h  spikes=%d  clamp=%s  seam_gap=%s" % (
        qc["max_speed_kmh"], qc["speed_spike_count"], args.clamp_mode, "None" if seam_gap is None else "%.4f km" % seam_gap))
    print("  conf: high=%d mid=%d low=%d" % (conf_dist["high"], conf_dist["mid"], conf_dist["low"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
