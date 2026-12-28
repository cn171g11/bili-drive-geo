#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""streetview_links.py — 为待复核节点（needs_review / 缺失 OSM 节点）生成多平台街景与地图核验链接。

独立实现：自动将 WGS-84 坐标转换为 GCJ-02（高德）与 BD-09（百度），
同时附带 Panoramax、Mapillary（开放街景）与 OpenStreetMap 直达链接，方便人工肉眼复核。

命令行示例：
  python streetview_links.py --input missing_osm_nodes.json --out-json sv_links.json --out-md streetview_review.md
  python streetview_links.py --selftest
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coord_transform as ct  # noqa: E402


def build_links(lat: float, lon: float, name: str = "", raw_crs: str = "EPSG:4326") -> Dict[str, str]:
    crs = ct.normalize_crs(raw_crs)
    if crs != "EPSG:4326":
        wlat, wlon = ct.convert(lat, lon, crs, "EPSG:4326")
    else:
        wlat, wlon = lat, lon
    glat, glon = ct.wgs84_to_gcj02(wlat, wlon)
    blat, blon = ct.wgs84_to_bd09(wlat, wlon)
    q_name = urllib.parse.quote(name or "点位")
    return {
        "osm": "https://www.openstreetmap.org/?mlat=%.6f&mlon=%.6f#map=17/%.6f/%.6f" % (wlat, wlon, wlat, wlon),
        "panoramax": "https://api.panoramax.xyz/#focus=map&map=17/%.6f/%.6f" % (wlat, wlon),
        "mapillary": "https://www.mapillary.com/app/?lat=%.6f&lng=%.6f&z=17" % (wlat, wlon),
        "amap": "https://uri.amap.com/marker?position=%.6f,%.6f&name=%s" % (glon, glat, q_name),
        "baidu": "https://api.map.baidu.com/marker?location=%.6f,%.6f&title=%s&output=html&coord_type=bd09ll" % (blat, blon, q_name),
    }


def generate_review(items: Sequence[Dict[str, Any]], only_review: bool = False) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        if only_review and str(it.get("source") or "").lower() not in ("needs_review", "hud") and not it.get("hud_suspect") and not it.get("ocr_suspect"):
            continue
        lat, lon = it.get("lat"), it.get("lon")
        if lat is None or lon is None:
            continue
        name = str(it.get("name") or it.get("title") or "未命名节点")
        raw_crs = str(it.get("raw_crs") or "EPSG:4326")
        links = build_links(float(lat), float(lon), name, raw_crs=raw_crs)
        out.append({
            "name": name,
            "lat_wgs84": round(float(lat), 6),
            "lon_wgs84": round(float(lon), 6),
            "source": it.get("source") or "",
            "note": it.get("verify_note") or it.get("reason") or "",
            "links": links,
        })
    return out


def to_markdown(rows: Sequence[Dict[str, Any]]) -> str:
    lines = ["# 街景与多平台地图人工复核清单", ""]
    if not rows:
        lines.append("- 当前无待复核节点。")
        return "\n".join(lines) + "\n"
    for i, r in enumerate(rows, 1):
        lk = r["links"]
        lines.append(
            "%d. **%s**（`%.6f, %.6f`，来源 `%s`）%s\n"
            "   - [OSM](%s) · [Panoramax](%s) · [Mapillary](%s) · [高德](%s) · [百度](%s)" % (
                i, r["name"], r["lat_wgs84"], r["lon_wgs84"], r["source"] or "-",
                (" — " + r["note"]) if r["note"] else "",
                lk["osm"], lk["panoramax"], lk["mapillary"], lk["amap"], lk["baidu"],
            )
        )
    return "\n".join(lines) + "\n"


def selftest() -> int:
    links = build_links(30.300032, 121.189505, "庵东出口")
    for k in ("osm", "panoramax", "mapillary", "amap", "baidu"):
        assert k in links and links[k].startswith("https://"), (k, links)
    # 确认高德/百度链接不是原封不动的 WGS-84 坐标（中国大陆内存在明显 GCJ-02/BD-09 偏移）
    assert "121.189505" not in links["amap"], links["amap"]
    assert "30.300032" not in links["baidu"], links["baidu"]
    md = to_markdown(generate_review([{"name": "庵东出口", "lat": 30.300032, "lon": 121.189505, "source": "needs_review"}], only_review=True))
    assert "Panoramax" in md and "Mapillary" in md and "高德" in md and "百度" in md
    print("streetview_links selftest OK (5 platforms, CRS-shifted for amap/baidu)")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="生成多平台街景与地图核验链接清单")
    ap.add_argument("--input", type=Path, help="dataset.json / missing_osm_nodes.json / nodes.json")
    ap.add_argument("--only-review", action="store_true", help="仅导出 needs_review / hud / suspect 节点")
    ap.add_argument("--out-json", type=Path, default=None)
    ap.add_argument("--out-md", type=Path, default=None)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.input:
        ap.error("需要 --input 或 --selftest")
    raw = json.loads(args.input.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        items = raw.get("nodes") or (raw.get("qc") or {}).get("missing_osm_nodes") or []
    else:
        items = raw
    rows = generate_review(items, only_review=args.only_review)
    if args.out_json:
        args.out_json.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        print("wrote ->", args.out_json)
    md = to_markdown(rows)
    if args.out_md:
        args.out_md.write_text(md, encoding="utf-8")
        print("wrote ->", args.out_md)
    else:
        print(md)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
