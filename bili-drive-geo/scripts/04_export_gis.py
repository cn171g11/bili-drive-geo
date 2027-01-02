#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""04_export_gis.py — 从 dataset.json 导出 GeoJSON（总文件 + 分层）/ GPX / CSV。

输出（--outdir，默认与 dataset.json 同目录）：
  track.geojson        兼容视图：LineString 路线 + Point 事件 / 节点 / 强锚点
  all.geojson          全量 GeoJSON：所有图层合并（每条 feature 带 layer 属性）+ metadata（含 qc 摘要）
  geojson/             分层 GeoJSON（每个文件一个 FeatureCollection）：
    01_route_segments.geojson  按 segdefs 切分的分段 LineString
    02_route_line.geojson      完整路线 LineString
    03_per_second_points.geojson  逐秒 Point（t/part/part_t/s_km/v_kmh/seg/conf/bili_url）
    04_anchors.geojson         全部锚点 Point（strength/strong/source/raw_crs/suspect）
    05_events.geojson          事件 Point（title/desc/kind/source/raw_crs/exit_ref/pile_km/verify_note）
    06_nodes.geojson           节点/出口/服务区 Point（source/raw_crs/exit_ref/pile_km/verify_note）
    07_part2.geojson           续集要点 Point（t/s_km/title/desc）
  track.gpx            逐秒 <trkpt lat lon><time>（相对时间 2000-01-01T00:00:00Z + t 秒）+ <wpt> 关键地标
  per_second.csv       t, part, part_t, s_km, lat, lon, v_kmh, seg_idx, seg_name, conf, bili_url
  --zip                额外打包 <bvid|track>_geojson.zip（all.geojson + geojson/ 全部分层文件）

示例：
  python 04_export_gis.py --dataset out/dataset.json --outdir out/
  python 04_export_gis.py --dataset out/dataset.json --outdir out/ --zip
"""
from __future__ import annotations

import argparse
import bisect
import csv
import json
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from dataset_compat import normalize_dataset


def pos_at_s(route: Dict[str, Any], s_val: float) -> Tuple[float, float]:
    s = route["s"]
    lat = route["lat"]
    lon = route["lon"]
    if s_val <= s[0]:
        return lat[0], lon[0]
    if s_val >= s[-1]:
        return lat[-1], lon[-1]
    i = bisect.bisect_right(s, s_val) - 1
    i = max(0, min(i, len(s) - 2))
    ds = s[i + 1] - s[i]
    f = 0.0 if ds <= 0 else (s_val - s[i]) / ds
    return lat[i] + f * (lat[i + 1] - lat[i]), lon[i] + f * (lon[i + 1] - lon[i])


def slice_route(route: Dict[str, Any], lo: float, hi: float) -> List[List[float]]:
    """按里程区间 [lo, hi] 截取路线折线（端点线性内插），返回 [[lon, lat], ...]。"""
    s = route["s"]
    lat = route["lat"]
    lon = route["lon"]
    total = s[-1]
    lo = max(float(s[0]), min(float(lo), total))
    hi = max(lo, min(float(hi), total))
    coords: List[List[float]] = []

    def add_pt(sv: float) -> None:
        la, l_o = pos_at_s(route, sv)
        p = [round(l_o, 6), round(la, 6)]
        if not coords or coords[-1] != p:
            coords.append(p)

    add_pt(lo)
    i0 = bisect.bisect_right(s, lo)
    i1 = bisect.bisect_left(s, hi)
    for i in range(i0, i1):
        if lo < s[i] < hi:
            add_pt(s[i])
    add_pt(hi)
    return coords


def part_of_t(meta: Dict[str, Any], t: int) -> Tuple[int, int]:
    """返回 (part 序号, 分 P 本地秒)。无分 P 信息时返回 (1, t)。"""
    parts = meta.get("parts") or []
    if not parts:
        return 1, t
    for p in parts:
        st = int(round(float(p.get("start_s", 0))))
        en = int(round(float(p.get("end_s", st))))
        if st <= t <= en:
            return int(p.get("p", 1)), t - st
    if t < int(round(float(parts[0].get("start_s", 0)))):
        return int(parts[0].get("p", 1)), t - int(round(float(parts[0].get("start_s", 0))))
    last = parts[-1]
    return int(last.get("p", len(parts))), t - int(round(float(last.get("start_s", 0))))


def bili_url(meta: Dict[str, Any], t: int) -> str:
    bvid = meta.get("bvid") or ""
    if not bvid:
        return ""
    parts = meta.get("parts") or []
    if parts:
        p, pt = part_of_t(meta, t)
        return "https://www.bilibili.com/video/%s?p=%d&t=%d" % (bvid, p, max(0, pt))
    return "https://www.bilibili.com/video/%s?t=%d" % (bvid, max(0, t))


def gpx_time(base: datetime, t: int) -> str:
    return (base + timedelta(seconds=int(t))).strftime("%Y-%m-%dT%H:%M:%SZ")


def xml_escape(s: Any) -> str:
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&apos;"))


def feat(geom: Dict[str, Any], props: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "Feature", "geometry": geom, "properties": props}


def layer_fc(name: str, feats: List[Dict[str, Any]], meta: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "FeatureCollection", "name": name,
            "metadata": {"bvid": meta.get("bvid", ""), "crs": meta.get("crs") or "EPSG:4326",
                         "route_engine": meta.get("route_engine", ""), "layer": name, "count": len(feats)},
            "features": feats}


def write_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="导出 GeoJSON（总文件+分层）/ GPX / CSV")
    ap.add_argument("--dataset", type=Path, required=True)
    ap.add_argument("--outdir", type=Path, default=None, help="输出目录（默认 dataset 同目录）")
    ap.add_argument("--time-base", default="2000-01-01T00:00:00Z", help="GPX 相对时间基准（默认 2000-01-01T00:00:00Z）")
    ap.add_argument("--zip", action="store_true", help="额外打包 <bvid|track>_geojson.zip（all.geojson + geojson/）")
    args = ap.parse_args(argv)

    try:
        D = normalize_dataset(json.loads(args.dataset.read_text(encoding="utf-8")))
    except (ValueError, TypeError) as exc:
        print("ERROR: dataset 无法归一化：%s" % exc, file=sys.stderr)
        return 2
    for k in ("dur", "route", "sec", "segdefs"):
        if k not in D:
            print("ERROR: dataset 缺少必需键 %r" % k, file=sys.stderr)
            return 2
    outdir = args.outdir or args.dataset.parent
    outdir.mkdir(parents=True, exist_ok=True)
    gdir = outdir / "geojson"
    gdir.mkdir(parents=True, exist_ok=True)

    meta = D.get("meta") or {}
    qc = D.get("qc") or {}
    route = D["route"]
    sec = D["sec"]
    segdefs = D.get("segdefs") or []
    dur = int(D["dur"])
    total_km = round(float(route["s"][-1]), 3)
    base = datetime.strptime(args.time_base, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    crs = meta.get("crs") or "EPSG:4326"
    layers: Dict[str, List[Dict[str, Any]]] = {}

    # ---------------- 02_route_line ----------------
    route_line = feat(
        {"type": "LineString", "coordinates": [[round(lo, 6), round(la, 6)] for la, lo in zip(route["lat"], route["lon"])]},
        {"layer": "route", "name": meta.get("title") or meta.get("bvid") or "route", "length_km": total_km,
         "vertex_count": len(route["s"]), "j": route.get("j"), "route_engine": meta.get("route_engine", ""),
         "source": meta.get("route_engine") or "osm", "raw_crs": crs})
    layers["route"] = [route_line]

    # ---------------- 01_route_segments ----------------
    seg_feats: List[Dict[str, Any]] = []
    for i, sg in enumerate(segdefs):
        lo = float(sg.get("lo", 0.0))
        hi = float(sg.get("hi", total_km))
        hi = min(hi, total_km) if hi > total_km and lo < total_km else hi
        coords = slice_route(route, lo, min(hi, total_km) if i == len(segdefs) - 1 else hi)
        if len(coords) < 2:
            continue
        seg_feats.append(feat({"type": "LineString", "coordinates": coords}, {
            "layer": "route_segment", "seg": i, "name": sg.get("name", ""), "short": sg.get("short", ""),
            "color": sg.get("color", ""), "lo_km": round(lo, 3), "hi_km": round(hi, 3), "desc": sg.get("desc", ""),
            "source": "osm", "raw_crs": crs}))
    layers["route_segment"] = seg_feats

    # ---------------- 03_per_second_points ----------------
    ps_feats: List[Dict[str, Any]] = []
    for t in range(dur + 1):
        p, pt = part_of_t(meta, t)
        seg_i = sec["seg"][t]
        seg_name = segdefs[seg_i].get("short", "") if 0 <= seg_i < len(segdefs) else ""
        v_val = sec["v"][t]
        v_kmh = 0.0 if v_val is None else float(v_val)
        ps_feats.append(feat({"type": "Point", "coordinates": [round(sec["lon"][t], 6), round(sec["lat"][t], 6)]}, {
            "layer": "per_second", "t": t, "part": p, "part_t": pt, "s_km": round(float(sec["s"][t]), 3),
            "v_kmh": round(v_kmh, 1), "seg": seg_i, "seg_name": seg_name, "conf": sec["conf"][t],
            "bili_url": bili_url(meta, t), "source": "hud", "raw_crs": crs}))
    layers["per_second"] = ps_feats

    # ---------------- 04_anchors ----------------
    anc_feats: List[Dict[str, Any]] = []
    ad = D.get("anchor_details")
    if ad:
        for a in ad:
            s_val = float(a.get("s", 0))
            la, lo = pos_at_s(route, s_val)
            anc_feats.append(feat({"type": "Point", "coordinates": [round(lo, 6), round(la, 6)]}, {
                "layer": "anchor", "t": a.get("t"), "s_km": round(s_val, 3), "strength": int(a.get("strength", 1)),
                "strong": int(a.get("strength", 1)) >= 2 and not a.get("suspect"),
                "name": a.get("name", ""), "source": a.get("source", "hud"),
                "raw_crs": a.get("raw_crs", crs), "suspect": bool(a.get("suspect"))}))
    else:
        for it in D.get("anchors") or []:
            if not isinstance(it, (list, tuple)) or len(it) < 2:
                continue
            t, s_val = float(it[0]), float(it[1])
            la, lo = pos_at_s(route, s_val)
            anc_feats.append(feat({"type": "Point", "coordinates": [round(lo, 6), round(la, 6)]}, {
                "layer": "anchor", "t": t, "s_km": round(s_val, 3), "strength": 1, "strong": False,
                "name": "", "source": "hud", "raw_crs": crs, "suspect": False}))
    layers["anchor"] = anc_feats

    # ---------------- 05_events ----------------
    ev_feats: List[Dict[str, Any]] = []
    for ev in D.get("events") or []:
        t = max(0, min(dur, int(round(float(ev.get("t", 0))))))
        props: Dict[str, Any] = {
            "layer": "event", "t": t, "title": ev.get("title", ""), "desc": ev.get("desc", ""),
            "kind": ev.get("kind", "info"), "s_km": round(float(sec["s"][t]), 3),
            "source": ev.get("source", "hud"), "raw_crs": ev.get("raw_crs", crs), "bili_url": bili_url(meta, t)}
        for k in ("exit_ref", "pile_km", "verify_note"):
            if ev.get(k) not in (None, ""):
                props[k] = ev[k]
        ev_feats.append(feat({"type": "Point", "coordinates": [round(sec["lon"][t], 6), round(sec["lat"][t], 6)]}, props))
    layers["event"] = ev_feats

    # ---------------- 06_nodes ----------------
    nd_feats: List[Dict[str, Any]] = []
    for nd in D.get("nodes") or []:
        s_val = nd.get("s")
        if s_val is None and nd.get("t") is not None:
            t = max(0, min(dur, int(round(float(nd["t"])))))
            s_val = sec["s"][t]
        if nd.get("lat") is not None and nd.get("lon") is not None:
            la, lo = float(nd["lat"]), float(nd["lon"])
        elif s_val is not None:
            la, lo = pos_at_s(route, float(s_val))
        else:
            continue
        props = {"layer": "node", "name": nd.get("name", ""), "kind": nd.get("kind", ""),
                 "s_km": None if s_val is None else round(float(s_val), 3),
                 "source": nd.get("source", "hud"), "raw_crs": nd.get("raw_crs", crs)}
        for k in ("exit_ref", "pile_km", "verify_note", "t"):
            if nd.get(k) not in (None, ""):
                props[k] = nd[k]
        nd_feats.append(feat({"type": "Point", "coordinates": [round(lo, 6), round(la, 6)]}, props))
    layers["node"] = nd_feats

    # ---------------- 07_part2 ----------------
    p2_feats: List[Dict[str, Any]] = []
    for it in D.get("part2") or []:
        s_val = it.get("s")
        if s_val is None:
            continue
        la, lo = pos_at_s(route, float(s_val))
        p2_feats.append(feat({"type": "Point", "coordinates": [round(lo, 6), round(la, 6)]}, {
            "layer": "part2", "t": it.get("t"), "s_km": round(float(s_val), 3),
            "title": it.get("title", ""), "desc": it.get("desc", ""),
            "source": it.get("source", "hud"), "raw_crs": it.get("raw_crs", crs)}))
    layers["part2"] = p2_feats

    # ---------------- 写分层文件 ----------------
    split_names = {
        "route_segment": "01_route_segments.geojson",
        "route": "02_route_line.geojson",
        "per_second": "03_per_second_points.geojson",
        "anchor": "04_anchors.geojson",
        "event": "05_events.geojson",
        "node": "06_nodes.geojson",
        "part2": "07_part2.geojson",
    }
    for layer, fname in split_names.items():
        write_json(gdir / fname, layer_fc(layer, layers.get(layer, []), meta))

    # ---------------- 合并 all.geojson ----------------
    all_feats: List[Dict[str, Any]] = []
    for layer in ("route", "route_segment", "per_second", "anchor", "event", "node", "part2"):
        all_feats.extend(layers.get(layer, []))
    all_fc = {
        "type": "FeatureCollection",
        "name": (meta.get("title") or meta.get("bvid") or "track") + " · all layers",
        "metadata": {
            "bvid": meta.get("bvid", ""), "title": meta.get("title", ""), "record_date": meta.get("record_date", ""),
            "crs": crs, "route_engine": meta.get("route_engine", ""), "dur_s": dur, "total_km": total_km,
            "parts": meta.get("parts") or [],
            "feature_counts": {k: len(layers.get(k, [])) for k in split_names},
            "qc_summary": {
                "anchor_count": qc.get("anchor_count"), "strong_anchor_count": qc.get("strong_anchor_count"),
                "speed_limit_kmh": qc.get("speed_limit_kmh"), "max_speed_kmh": qc.get("max_speed_kmh"),
                "speed_spike_count": qc.get("speed_spike_count"), "clamp_mode": qc.get("clamp_mode"),
                "seam_gap_km": qc.get("seam_gap_km"), "hud_outlier_count": qc.get("hud_outlier_count"),
                "conf_distribution": qc.get("conf_distribution"), "source_breakdown": qc.get("source_breakdown"),
            },
            "note": "每条 feature 的 properties.layer 取值：route / route_segment / per_second / anchor / event / node / part2；坐标均为 WGS-84 (EPSG:4326) [lon, lat]。",
        },
        "features": all_feats,
    }
    write_json(outdir / "all.geojson", all_fc)

    # ---------------- track.geojson（兼容视图：路线 + 事件 + 节点 + 强锚点） ----------------
    compat_feats = [route_line] + ev_feats + nd_feats + [
        f for f in anc_feats if f["properties"].get("strong")]
    track_fc = {
        "type": "FeatureCollection", "name": meta.get("title") or meta.get("bvid") or "track",
        "metadata": {"bvid": meta.get("bvid", ""), "crs": crs, "route_engine": meta.get("route_engine", ""),
                     "feature_counts": {"route": 1, "event": len(ev_feats), "node": len(nd_feats),
                                        "anchor_strong": len(compat_feats) - 1 - len(ev_feats) - len(nd_feats)}},
        "features": compat_feats}
    write_json(outdir / "track.geojson", track_fc)

    # ---------------- GPX ----------------
    g: List[str] = []
    g.append('<?xml version="1.0" encoding="UTF-8"?>')
    g.append('<gpx version="1.1" creator="bili-drive-geo/04_export_gis.py" xmlns="http://www.topografix.com/GPX/1/1">')
    g.append('  <metadata><name>%s</name><time>%s</time></metadata>' % (
        xml_escape(meta.get("title") or meta.get("bvid") or "track"), gpx_time(base, 0)))
    wpts: List[Tuple[int, str, str, float, float]] = []
    for ev in D.get("events") or []:
        t = max(0, min(dur, int(round(float(ev.get("t", 0))))))
        wpts.append((t, ev.get("title", ""), ev.get("desc", ""), sec["lat"][t], sec["lon"][t]))
    for nd in D.get("nodes") or []:
        t = nd.get("t")
        if t is None:
            continue
        t = max(0, min(dur, int(round(float(t)))))
        la, lo = (float(nd["lat"]), float(nd["lon"])) if nd.get("lat") is not None else (sec["lat"][t], sec["lon"][t])
        wpts.append((t, nd.get("name", ""), nd.get("verify_note", nd.get("kind", "")), la, lo))
    wpts.sort(key=lambda x: x[0])
    for t, name, desc, la, lo in wpts:
        g.append('  <wpt lat="%.6f" lon="%.6f"><time>%s</time><name>%s</name><desc>%s</desc></wpt>' % (
            la, lo, gpx_time(base, t), xml_escape(name), xml_escape(desc)))
    g.append('  <trk><name>%s</name><trkseg>' % xml_escape(meta.get("title") or meta.get("bvid") or "track"))
    for t in range(dur + 1):
        g.append('    <trkpt lat="%.6f" lon="%.6f"><time>%s</time></trkpt>' % (
            sec["lat"][t], sec["lon"][t], gpx_time(base, t)))
    g.append('  </trkseg></trk>')
    g.append('</gpx>')
    (outdir / "track.gpx").write_text("\n".join(g) + "\n", encoding="utf-8")

    # ---------------- CSV ----------------
    cols = ["t", "part", "part_t", "s_km", "lat", "lon", "v_kmh", "seg_idx", "seg_name", "conf", "bili_url"]
    with (outdir / "per_second.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for t in range(dur + 1):
            p, pt = part_of_t(meta, t)
            seg_i = sec["seg"][t]
            seg_name = segdefs[seg_i]["short"] if 0 <= seg_i < len(segdefs) else ""
            v_val = sec["v"][t]
            v_kmh = 0.0 if v_val is None else float(v_val)
            w.writerow([t, p, pt, "%.3f" % sec["s"][t], "%.6f" % sec["lat"][t], "%.6f" % sec["lon"][t],
                        "%.1f" % v_kmh, seg_i, seg_name, sec["conf"][t], bili_url(meta, t)])

    # ---------------- 可选 zip ----------------
    zip_path = None
    if args.zip:
        stem = meta.get("bvid") or "track"
        zip_path = outdir / ("%s_geojson.zip" % stem)
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            z.write(outdir / "all.geojson", "all.geojson")
            for layer, fname in split_names.items():
                z.write(gdir / fname, "geojson/" + fname)

    print("all.geojson    -> %s (%d features: %s)" % (
        outdir / "all.geojson", len(all_feats),
        ", ".join("%s=%d" % (k, len(layers.get(k, []))) for k in split_names)))
    print("geojson/       -> %s (%d 个分层文件)" % (gdir, len(split_names)))
    print("track.geojson  -> %s (%d features)" % (outdir / "track.geojson", len(compat_feats)))
    print("track.gpx      -> %s (%d trkpt, %d wpt)" % (outdir / "track.gpx", dur + 1, len(wpts)))
    print("per_second.csv -> %s (%d rows)" % (outdir / "per_second.csv", dur + 1))
    if zip_path is not None:
        print("geojson zip    -> %s (%.1f KB)" % (zip_path, zip_path.stat().st_size / 1024.0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
