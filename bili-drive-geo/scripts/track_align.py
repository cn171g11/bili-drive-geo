#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""track_align.py — 外部轨迹（GPX/GeoJSON）时间偏移自动校准与停留/断录区分。

独立实现（仅借鉴多设备时间对齐与停留/断录判定思路，不含任何第三方 AGPL 代码）。

功能：
  1. load_track：读取 GPX（<trkpt lat lon><time>）或 GeoJSON（Point/LineString 带时间戳）。
  2. detect_stays_and_gaps：对相邻轨迹点间隔 > gap_min_s（默认 300 s）的区间，
     若两端位移 ≤ stay_radius_m（默认 50 m）且间隔 ≤ stay_max_s（默认 3600 s）判为 stay（停留），否则判为 gap（断录）。
  3. estimate_offset：给定已知视频锚点 [{t, lat, lon}] 与轨迹，搜索使平均球面距离最小的时间偏移
     （支持 --speed-scale 处理如 8x 倍速视频），并提示附近是否存在相近次优解（歧义预警）。

命令行示例：
  python track_align.py --track logger.gpx --anchors video_anchors.json --speed-scale 8.0 --out align_result.json
  python track_align.py --selftest
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

R_EARTH = 6371008.8


def hav_m(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, [a[0], a[1], b[0], b[1]])
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2.0 * R_EARTH * math.asin(math.sqrt(min(1.0, h)))


def _parse_iso(ts: str) -> float:
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def load_track(path: Path) -> List[Dict[str, float]]:
    """读取 GPX 或 GeoJSON，返回按时间升序的 [{"t": unix_s, "lat": .., "lon": ..}]。"""
    suf = path.suffix.lower()
    pts: List[Dict[str, float]] = []
    if suf == ".gpx":
        tree = ET.parse(path)
        root = tree.getroot()
        for el in root.iter():
            if not el.tag.endswith("trkpt"):
                continue
            lat = el.attrib.get("lat")
            lon = el.attrib.get("lon")
            t_el = None
            for ch in el:
                if ch.tag.endswith("time") and ch.text:
                    t_el = ch.text
                    break
            if lat is not None and lon is not None and t_el:
                pts.append({"t": _parse_iso(t_el), "lat": float(lat), "lon": float(lon)})
    else:
        obj = json.loads(path.read_text(encoding="utf-8"))
        feats = obj.get("features") if isinstance(obj, dict) else (obj if isinstance(obj, list) else [])
        for f in feats or []:
            if isinstance(f, dict) and f.get("type") == "Feature":
                g = f.get("geometry") or {}
                props = f.get("properties") or {}
                if g.get("type") == "Point" and len(g.get("coordinates") or []) >= 2:
                    t_raw = props.get("time") or props.get("timestamp") or props.get("t")
                    if t_raw is None:
                        continue
                    t_val = _parse_iso(t_raw) if isinstance(t_raw, str) else float(t_raw)
                    pts.append({"t": t_val, "lat": float(g["coordinates"][1]), "lon": float(g["coordinates"][0])})
            elif isinstance(f, dict) and "lat" in f and "lon" in f and ("t" in f or "time" in f):
                t_raw = f.get("t", f.get("time"))
                t_val = _parse_iso(t_raw) if isinstance(t_raw, str) else float(t_raw)
                pts.append({"t": t_val, "lat": float(f["lat"]), "lon": float(f["lon"])})
    pts.sort(key=lambda p: p["t"])
    return pts


def interp_track(track: Sequence[Dict[str, float]], times: Sequence[float], t_query: float) -> Optional[Tuple[float, float]]:
    if not track:
        return None
    if t_query < times[0] or t_query > times[-1]:
        return None
    i = bisect.bisect_right(times, t_query) - 1
    i = max(0, min(i, len(track) - 2)) if len(track) >= 2 else 0
    if len(track) == 1 or times[i + 1] == times[i]:
        return (track[i]["lat"], track[i]["lon"])
    f = (t_query - times[i]) / (times[i + 1] - times[i])
    lat = track[i]["lat"] + f * (track[i + 1]["lat"] - track[i]["lat"])
    lon = track[i]["lon"] + f * (track[i + 1]["lon"] - track[i]["lon"])
    return (lat, lon)


def detect_stays_and_gaps(track: Sequence[Dict[str, float]], gap_min_s: float = 300.0,
                          stay_radius_m: float = 50.0, stay_max_s: float = 3600.0) -> List[Dict[str, Any]]:
    """区分停留（stay）与断录（gap）。"""
    out: List[Dict[str, Any]] = []
    for i in range(1, len(track)):
        a, b = track[i - 1], track[i]
        dt = b["t"] - a["t"]
        if dt <= gap_min_s:
            continue
        dist = hav_m((a["lat"], a["lon"]), (b["lat"], b["lon"]))
        kind = "stay" if (dist <= stay_radius_m and dt <= stay_max_s) else "gap"
        out.append({
            "kind": kind,
            "t0": round(a["t"], 2),
            "t1": round(b["t"], 2),
            "duration_s": round(dt, 1),
            "distance_m": round(dist, 1),
        })
    return out


def estimate_offset(track: Sequence[Dict[str, float]], anchors: Sequence[Dict[str, float]],
                    min_offset_s: float = -3600.0, max_offset_s: float = 3600.0,
                    coarse_step_s: float = 10.0, fine_step_s: float = 1.0,
                    speed_scale: float = 1.0) -> Dict[str, Any]:
    """两级网格搜索最佳时间偏移 offset_s，使得 track_t = anchor.t * speed_scale + offset_s 平均误差最小。"""
    if len(anchors) < 2 or len(track) < 2:
        raise ValueError("自动对齐至少需要 2 个锚点和 2 个轨迹点")
    times = [p["t"] for p in track]

    def score(offset_s: float) -> Tuple[Optional[float], int]:
        errs: List[float] = []
        for a in anchors:
            tq = a["t"] * speed_scale + offset_s
            pos = interp_track(track, times, tq)
            if pos is not None:
                errs.append(hav_m((a["lat"], a["lon"]), pos))
        # 至少需要命中 2 个或半数以上锚点
        if len(errs) < max(2, len(anchors) // 2):
            return None, len(errs)
        return sum(errs) / len(errs), len(errs)

    best_off: Optional[float] = None
    best_err = float("inf")
    best_hits = 0
    off = min_offset_s
    while off <= max_offset_s + 1e-9:
        err, hits = score(off)
        if err is not None and err < best_err:
            best_err, best_off, best_hits = err, off, hits
        off += coarse_step_s

    if best_off is None:
        return {"ok": False, "reason": "搜索范围内锚点与轨迹时间无足够重叠"}

    # 细搜索
    fine_min = max(min_offset_s, best_off - coarse_step_s * 2)
    fine_max = min(max_offset_s, best_off + coarse_step_s * 2)
    off = fine_min
    while off <= fine_max + 1e-9:
        err, hits = score(off)
        if err is not None and err < best_err:
            best_err, best_off, best_hits = err, off, hits
        off += fine_step_s

    # 歧义检测：距离最佳解 ≥ 60 s 处是否存在误差在 1.2× 以内的次优解
    ambiguous = False
    for probe in (best_off - 3600.0, best_off + 3600.0, best_off - 60.0, best_off + 60.0):
        if min_offset_s <= probe <= max_offset_s:
            e2, _ = score(probe)
            if e2 is not None and e2 <= max(best_err * 1.2, best_err + 15.0):
                ambiguous = True
                break

    return {
        "ok": True,
        "best_offset_s": round(best_off, 2),
        "speed_scale": speed_scale,
        "mean_error_m": round(best_err, 2),
        "matched_anchors": best_hits,
        "total_anchors": len(anchors),
        "ambiguous": ambiguous,
    }


def selftest() -> int:
    # 构造一条向北匀速行驶 20 m/s 的轨迹（含一次 600s 停留与一次 600s 断录跳跃）
    base_lat, base_lon = 30.0, 121.0
    m_per_deg = 111320.0
    track: List[Dict[str, float]] = []
    for t in range(0, 120, 5):
        track.append({"t": float(1000 + t), "lat": base_lat + (20.0 * t) / m_per_deg, "lon": base_lon})
    # 停留 600 s（位移 10 m <= 50 m）
    last_lat = track[-1]["lat"]
    track.append({"t": 1720.0, "lat": last_lat + 10.0 / m_per_deg, "lon": base_lon})
    # 断录 600 s（位移 1000 m > 50 m）
    track.append({"t": 2320.0, "lat": last_lat + 1010.0 / m_per_deg, "lon": base_lon})

    segments = detect_stays_and_gaps(track, gap_min_s=300.0, stay_radius_m=50.0, stay_max_s=3600.0)
    assert len(segments) == 2 and segments[0]["kind"] == "stay" and segments[1]["kind"] == "gap", segments

    # 视频 8x 倍速，且真实起始 unix 时间为 1020（即 offset = 1020）
    true_offset = 1020.0
    anchors = []
    for vt in (0.0, 2.5, 5.0, 7.5, 10.0):
        rt = vt * 8.0 + true_offset
        pos = interp_track(track, [p["t"] for p in track], rt)
        assert pos is not None
        anchors.append({"t": vt, "lat": pos[0], "lon": pos[1]})

    res = estimate_offset(track, anchors, min_offset_s=900.0, max_offset_s=1150.0,
                          coarse_step_s=5.0, fine_step_s=1.0, speed_scale=8.0)
    assert res["ok"] and abs(res["best_offset_s"] - true_offset) <= 1.0 and res["mean_error_m"] < 2.0, res
    print("track_align selftest OK:", res, "segments:", [s["kind"] for s in segments])
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="外部轨迹时间偏移自动对齐与停留/断录检测")
    ap.add_argument("--track", type=Path, help="外部轨迹文件（GPX 或 GeoJSON）")
    ap.add_argument("--anchors", type=Path, help="已知视频锚点 JSON：[{t, lat, lon}, ...]")
    ap.add_argument("--speed-scale", type=float, default=1.0, help="视频倍速（如 8x 速填 8.0）")
    ap.add_argument("--min-offset", type=float, default=-3600.0)
    ap.add_argument("--max-offset", type=float, default=3600.0)
    ap.add_argument("--out", type=Path, default=None, help="输出对齐结果 JSON")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.track or not args.anchors:
        ap.error("需要 --track 与 --anchors，或 --selftest")
    track = load_track(args.track)
    anchors = json.loads(args.anchors.read_text(encoding="utf-8"))
    if isinstance(anchors, dict):
        anchors = anchors.get("anchors") or anchors.get("nodes") or []
    res = estimate_offset(track, anchors, args.min_offset, args.max_offset, speed_scale=args.speed_scale)
    res["stays_and_gaps"] = detect_stays_and_gaps(track)
    out_txt = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        args.out.write_text(out_txt, encoding="utf-8")
        print("wrote ->", args.out)
    else:
        print(out_txt)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
