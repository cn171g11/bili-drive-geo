#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dataset_compat.py — dataset.json 兼容归一化（标准布局与 HUD 扩展布局互通）。

支持两类输入并统一为标准消费结构（扩展字段原样保留）：
  1. 标准布局（03_solve_trajectory.py 输出）：
     dur / route(s,lat,lon,j) / sec(s,lat,lon,v,seg,conf) / segdefs(lo,hi) / anchors / events / part2 / meta / qc / nodes
  2. HUD 扩展布局（高速 POV 逐帧复原输出）：
     meta.dur / sec(km,t,hud,district,limit,shield,top) / segdefs(km0,km1,t0,t1,hud0,hud1,shield) /
     anchors / events / marks100 / signs / exits / hudTop / regions / limits / objects

归一化补齐的兼容字段：
  * dur            ← dur | meta.dur | len(sec.s)-1
  * sec.s          ← sec.s | sec.km
  * sec.conf       ← 0..1 浮点置信度 → 2/1/0 等级
  * route.j        ← route.j | route.s[-1]
  * segdefs.lo/hi  ← segdefs.lo/hi | segdefs.km0/km1
  * segdefs.t0/t1  ← 由 sec.seg 时间区间推断（缺失时）
  * events / 扩展目录条目缺 lat/lon 时按 km（route 内插）或 t（sec 反查）补齐
"""
from __future__ import annotations

import bisect
import copy
from typing import Any, Dict, List, Optional, Tuple

SEG_COLORS = ["#e67e22", "#2e9e5b", "#2f7ed8", "#8e5bd0", "#d9534f", "#0f8ea8", "#b8860b", "#c2185b"]
EXTENDED_KEYS = ("marks100", "signs", "exits", "hudTop", "regions", "limits", "objects")


def _num(v: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        if v is None or isinstance(v, bool):
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def pos_at_s(route: Dict[str, Any], s_val: float) -> Tuple[float, float]:
    """沿路线折线按累计里程 s_val（km）线性内插，返回 (lat, lon)。"""
    s = route.get("s") or []
    lat = route.get("lat") or []
    lon = route.get("lon") or []
    if not s or len(s) != len(lat) or len(s) != len(lon):
        return 0.0, 0.0
    if s_val <= s[0]:
        return float(lat[0]), float(lon[0])
    if s_val >= s[-1]:
        return float(lat[-1]), float(lon[-1])
    i = max(0, min(bisect.bisect_right(s, s_val) - 1, len(s) - 2))
    ds = s[i + 1] - s[i]
    f = 0.0 if ds <= 0 else (s_val - s[i]) / ds
    return float(lat[i]) + f * (float(lat[i + 1]) - float(lat[i])), float(lon[i]) + f * (float(lon[i + 1]) - float(lon[i]))


def _normalize_conf(conf: Any) -> Any:
    """把 0..1 浮点置信度映射为 2/1/0 等级；已是 2/1/0 的保持不变。"""
    if not isinstance(conf, list) or not conf:
        return conf
    vals = [x for x in conf if isinstance(x, (int, float)) and not isinstance(x, bool)]
    if not vals:
        return [0] * len(conf)
    fractional = any(abs(float(x) - round(float(x))) > 1e-6 for x in vals)
    if fractional or (max(vals) <= 1.0 and any(isinstance(x, float) for x in conf)):
        out: List[int] = []
        for x in conf:
            v = _num(x, 0.0) or 0.0
            out.append(2 if v >= 0.85 else (1 if v >= 0.6 else 0))
        return out
    return [int(round(float(x))) if isinstance(x, (int, float)) and not isinstance(x, bool) else 0 for x in conf]


def _fill_latlon(items: List[Any], route: Dict[str, Any], sec: Dict[str, Any]) -> None:
    """为缺少 lat/lon 的条目按 km（route 内插）或 t（sec 反查）补齐。"""
    slat = sec.get("lat") or []
    slon = sec.get("lon") or []
    for it in items:
        if not isinstance(it, dict):
            continue
        if it.get("lat") is not None and it.get("lon") is not None:
            continue
        km = _num(it.get("km", it.get("s")))
        if km is not None and route.get("s"):
            la, lo = pos_at_s(route, km)
            if it.get("lat") is None:
                it["lat"] = round(la, 6)
            if it.get("lon") is None:
                it["lon"] = round(lo, 6)
            continue
        t = _num(it.get("t", it.get("t0")))
        if t is not None and slat and slon:
            idx = max(0, min(int(round(t)), min(len(slat), len(slon)) - 1))
            if it.get("lat") is None:
                it["lat"] = slat[idx]
            if it.get("lon") is None:
                it["lon"] = slon[idx]


def normalize_dataset(D: Dict[str, Any]) -> Dict[str, Any]:
    """返回归一化后的新对象（不修改入参）。缺少必需结构时抛出 ValueError。"""
    if not isinstance(D, dict):
        raise TypeError("dataset 顶层必须是 JSON 对象")
    out = copy.deepcopy(D)

    meta = out.get("meta")
    if not isinstance(meta, dict):
        meta = {}
        out["meta"] = meta
    route = out.get("route")
    if not isinstance(route, dict):
        raise ValueError("dataset 缺少 route")
    sec = out.get("sec")
    if not isinstance(sec, dict):
        raise ValueError("dataset 缺少 sec")

    # dur
    dur = out.get("dur", meta.get("dur"))
    if dur is None:
        for key in ("s", "km", "lat", "lon", "v", "seg", "conf"):
            arr = sec.get(key)
            if isinstance(arr, list) and arr:
                dur = len(arr) - 1
                break
    if dur is None:
        raise ValueError("dataset 缺少 dur（或 meta.dur）")
    out["dur"] = int(round(float(dur)))

    # route.s / route.j
    if not isinstance(route.get("s"), list) or not route["s"]:
        if isinstance(route.get("km"), list) and route["km"]:
            route["s"] = list(route["km"])
        else:
            route["s"] = [0.0] * len(route.get("lat") or [])
    if route.get("j") is None:
        route["j"] = route["s"][-1] if route["s"] else 0.0

    # sec.s / t / conf 及逐秒数组兜底
    if not isinstance(sec.get("s"), list) or not sec["s"]:
        if isinstance(sec.get("km"), list) and sec["km"]:
            sec["s"] = list(sec["km"])
    if not isinstance(sec.get("s"), list) or not sec["s"]:
        raise ValueError("dataset 缺少 sec.s（或 sec.km）")
    n = len(sec["s"])
    if "conf" in sec:
        sec["conf"] = _normalize_conf(sec["conf"])
    for key, default in (("lat", 0.0), ("lon", 0.0), ("v", None), ("seg", 0), ("conf", 0)):
        arr = sec.get(key)
        if not isinstance(arr, list):
            sec[key] = [default] * n if default is not None else [None] * n
    if "t" not in sec:
        sec["t"] = list(range(n))

    # segdefs
    segdefs = out.get("segdefs")
    if not isinstance(segdefs, list):
        segdefs = []
        out["segdefs"] = segdefs
    total = route["s"][-1] if route.get("s") else 0.0
    seg_arr = sec.get("seg") or []
    for i, sg in enumerate(segdefs):
        if not isinstance(sg, dict):
            continue
        sg.setdefault("idx", i)
        sg.setdefault("name", sg.get("short") or ("分段 %d" % (i + 1)))
        sg.setdefault("short", sg.get("name"))
        sg.setdefault("color", SEG_COLORS[i % len(SEG_COLORS)])
        sg.setdefault("desc", "")
        if sg.get("lo") is None:
            sg["lo"] = float(sg["km0"]) if sg.get("km0") is not None else 0.0
        if sg.get("hi") is None:
            sg["hi"] = float(sg["km1"]) if sg.get("km1") is not None else float(total)
        if sg.get("t0") is None or sg.get("t1") is None:
            ts = [t for t, v in enumerate(seg_arr) if v == i]
            if ts:
                if sg.get("t0") is None:
                    sg["t0"] = ts[0]
                if sg.get("t1") is None:
                    sg["t1"] = ts[-1]

    # anchors / events / part2
    for key, default in (("anchors", []), ("events", []), ("part2", [])):
        if not isinstance(out.get(key), list):
            out[key] = default

    # 补齐事件与扩展目录的坐标
    _fill_latlon(out["events"], route, sec)
    for key in EXTENDED_KEYS:
        items = out.get(key)
        if isinstance(items, list) and items:
            _fill_latlon(items, route, sec)

    if meta.get("km_total") is None:
        meta["km_total"] = round(float(total), 3)
    return out


def extended_counts(D: Dict[str, Any]) -> Dict[str, int]:
    """返回非空扩展目录条数，供 05_build_viewer.py 输出生成摘要。"""
    out: Dict[str, int] = {}
    for key in EXTENDED_KEYS:
        items = D.get(key)
        if isinstance(items, list) and items:
            out[key] = len(items)
    return out


if __name__ == "__main__":
    import json
    import sys
    if len(sys.argv) < 2:
        print("usage: dataset_compat.py <dataset.json>", file=sys.stderr)
        sys.exit(2)
    d = normalize_dataset(json.loads(open(sys.argv[1], encoding="utf-8").read()))
    print("ok: dur=%d, sec=%d, segdefs=%d, events=%d" % (
        d["dur"], len(d["sec"]["s"]), len(d["segdefs"]), len(d["events"])))
    for k in EXTENDED_KEYS:
        if isinstance(d.get(k), list):
            print("  %s=%d" % (k, len(d[k])))
