#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cn_poi_lookup.py — 免 API Key 多源国内 POI 兜底查询（输出可直接喂给 02_osm_snap_route.py）。

改编自 Oldcircle/geo-sleuth (MIT License) 的 scripts/poi.py：
  * 360 地图搜索（so）：免 Key 返回 GCJ-02 坐标与省/市/区/地址，自动经 coord_transform.py 转为 WGS-84 并保留 raw_crs="GCJ-02"。
  * OSM Nominatim（osm）：免 Key 返回 WGS-84 坐标。
  * 百度地图搜索建议（sug）：免 Key 返回「城市 + 区县 + 名称」（无坐标），用于确认同名高速出口/服务区分布。
  * 注意：高德/腾讯官方 API 需 Key，百度网页搜索有 CAPTCHA，因此默认组合免 Key 的 so + osm + sug；
    如已通过其他途径取得高德/百度/腾讯坐标，直接写入 extra_nodes.json 即可。

示例：
  python cn_poi_lookup.py "庵东互通" --city 宁波 --out extra_nodes.json
  python cn_poi_lookup.py "慈城服务区" --city 宁波市 --sources so,osm,sug
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coord_transform as ct  # noqa: E402

UA_BROWSER = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
UA_OSM = "bili-drive-geo/1.0 (driving video route reconstruction; adapted from geo-sleuth MIT)"


def _hav_m(a: Sequence[float], b: Sequence[float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, [a[0], a[1], b[0], b[1]])
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(h))


def _http_get(url: str, ua: str = UA_BROWSER, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001
        print("请求失败 (%s): %s" % (url[:60], str(e)[:160]), file=sys.stderr)
        return ""


def search_so(kw: str, city: Optional[str], n: int) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    q: Dict[str, Any] = {"keyword": kw, "batch": 1, "number": n, "ext": 1, "sid": 1000}
    if city:
        q["cityname"] = city
    raw = _http_get("https://restapi.map.so.com/newapi?" + urllib.parse.urlencode(q))
    if not raw:
        return [], []
    try:
        d = json.loads(raw)
    except json.JSONDecodeError:
        print("360 地图返回非 JSON: %s" % raw[:120], file=sys.stderr)
        return [], []
    rows: List[Dict[str, Any]] = []
    for p in d.get("poi") or []:
        if not p.get("x") or not p.get("y"):
            continue
        wlat, wlon = ct.gcj02_to_wgs84(float(p["y"]), float(p["x"]))
        rows.append({
            "source": "so360",
            "raw_crs": "GCJ-02",
            "crs": "EPSG:4326",
            "name": p.get("name", ""),
            "city": p.get("city", ""),
            "area": p.get("area", ""),
            "address": p.get("address", ""),
            "type": p.get("cat_new_name") or p.get("type", ""),
            "lat": round(wlat, 7),
            "lon": round(wlon, 7),
        })
    cities = [
        {"city": c.get("name"), "province": c.get("province"), "count": c.get("resultnum")}
        for c in d.get("citysuggestion") or []
    ]
    return rows, cities


def search_osm(kw: str, city: Optional[str], n: int, country: str = "cn") -> List[Dict[str, Any]]:
    q: Dict[str, Any] = {
        "q": ("%s %s" % (kw, city)) if city else kw,
        "format": "jsonv2",
        "limit": n,
        "accept-language": "zh-CN,en",
    }
    if country:
        q["countrycodes"] = country
    raw = _http_get("https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(q), ua=UA_OSM)
    if not raw:
        return []
    try:
        d = json.loads(raw)
    except json.JSONDecodeError:
        print("Nominatim 返回非 JSON: %s" % raw[:120], file=sys.stderr)
        return []
    out: List[Dict[str, Any]] = []
    for p in d:
        out.append({
            "source": "osm",
            "raw_crs": "EPSG:4326",
            "crs": "EPSG:4326",
            "name": p.get("name") or p.get("display_name", "").split(",")[0],
            "city": "",
            "area": "",
            "address": p.get("display_name", ""),
            "type": "%s/%s" % (p.get("category"), p.get("type")),
            "lat": round(float(p["lat"]), 7),
            "lon": round(float(p["lon"]), 7),
        })
    return out


def search_sug(kw: str) -> List[Dict[str, Any]]:
    q = {"wd": kw, "cid": 1, "type": 0, "newmap": 1, "ie": "utf-8"}
    raw = _http_get("https://map.baidu.com/su?" + urllib.parse.urlencode(q))
    if not raw:
        return []
    try:
        d = json.loads(raw)
    except json.JSONDecodeError:
        return []
    out: List[Dict[str, Any]] = []
    for s in d.get("s") or []:
        parts = s.split("$")
        if len(parts) >= 4:
            out.append({"source": "baidu_sug", "city": parts[0], "area": parts[1], "name": parts[3]})
    return out


def dedupe_pois(rows: Sequence[Dict[str, Any]], dist_m: float = 150.0) -> List[Dict[str, Any]]:
    """按 150m 距离 + 名称包含关系去重（保留先命中的源）。"""
    uniq: List[Dict[str, Any]] = []
    for r in rows:
        hit = False
        for u in uniq:
            if _hav_m((r["lat"], r["lon"]), (u["lat"], u["lon"])) < dist_m:
                if r["name"] in u["name"] or u["name"] in r["name"]:
                    hit = True
                    break
        if not hit:
            uniq.append(r)
    return uniq


def selftest() -> int:
    rows = [
        {"name": "庵东互通", "lat": 30.2931, "lon": 121.1872, "source": "osm", "raw_crs": "EPSG:4326"},
        {"name": "庵东互通出口", "lat": 30.2933, "lon": 121.1874, "source": "so360", "raw_crs": "GCJ-02"},
        {"name": "慈城服务区", "lat": 29.9950, "lon": 121.4160, "source": "so360", "raw_crs": "GCJ-02"},
    ]
    d = dedupe_pois(rows)
    assert len(d) == 2 and d[0]["source"] == "osm", d
    print("cn_poi_lookup selftest OK (dedupe 3->2)")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="免 API Key 多源国内 POI 兜底查询（360地图 + OSM + 百度建议）")
    ap.add_argument("keyword", nargs="?", default="", help="高速出口/互通/服务区/地标名")
    ap.add_argument("--city", default="", help="地级市或直辖市名（勿填区县名，以免 360 地图静默切换城市）")
    ap.add_argument("--sources", default="so,osm,sug", help="查询源（逗号分隔）：so,osm,sug")
    ap.add_argument("--limit", type=int, default=8, help="每源最多返回条数")
    ap.add_argument("--country", default="cn", help="Nominatim 国家代码（默认 cn）")
    ap.add_argument("--kind", default="exit", help="写入 --out 时的节点类型（exit/service/junction）")
    ap.add_argument("--out", type=Path, default=None, help="输出为 extra_nodes.json 兼容格式")
    ap.add_argument("--selftest", action="store_true", help="离线自检（去重逻辑）")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.keyword:
        ap.error("需要 keyword 或 --selftest")

    srcs = {x.strip().lower() for x in args.sources.split(",") if x.strip()}
    rows: List[Dict[str, Any]] = []
    if "so" in srcs:
        so_rows, cities = search_so(args.keyword, args.city or None, args.limit)
        if args.city and so_rows:
            city_key = re.sub(r"市$", "", args.city)
            if not any(city_key in (r["city"] + r["area"] + r["address"]) for r in so_rows):
                print("注意：360 地图结果中不含 %r——请传地级市/直辖市名到 --city，把区县名放到 keyword 里！" % args.city, file=sys.stderr)
        rows.extend(so_rows)
        if cities and not args.city:
            print("360 地图全国同名分布：", ", ".join("%s(%s)" % (c["city"], c["count"]) for c in cities[:20]))
    if "osm" in srcs:
        rows.extend(search_osm(args.keyword, args.city or None, args.limit, args.country))
    if "sug" in srcs:
        sugs = search_sug(args.keyword)
        if sugs:
            print("百度建议（仅用于确认区县归属，无坐标）：",
                  "; ".join("%s%s %s" % (s["city"], s["area"], s["name"]) for s in sugs[:12]))

    uniq = dedupe_pois(rows)
    print("\n共 %d 个候选坐标（已统一转为 WGS-84 / EPSG:4326）：" % len(uniq))
    for i, r in enumerate(uniq, 1):
        print("  %02d  %-20s  %.6f, %.6f  [%s/%s]  %s" % (
            i, r["name"][:20], r["lat"], r["lon"], r["source"], r["raw_crs"], r.get("address", "")[:50]))

    if args.out:
        out_items = [{
            "name": r["name"],
            "lat": r["lat"],
            "lon": r["lon"],
            "source": r["source"],
            "raw_crs": r["raw_crs"],
            "crs": "EPSG:4326",
            "kind": args.kind,
            "verify_note": "cn_poi_lookup %s: %s" % (r["source"], r.get("address", "")[:60]),
        } for r in uniq]
        args.out.write_text(json.dumps(out_items, ensure_ascii=False, indent=2), encoding="utf-8")
        print("-> %s（核对无误后传入 02_osm_snap_route.py --extra-nodes）" % args.out)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main())
