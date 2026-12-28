#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""coord_transform.py — 国内地图坐标系（GCJ-02 / BD-09）与 WGS-84 精确双向转换。

用途：
  * 高德 / 腾讯 返回的坐标一般为 GCJ-02；百度返回 BD-09；OSM / GPS 为 WGS-84（EPSG:4326）。
  * 任何国内地图来源的坐标在写入数据集、做路网求交之前，必须先经本脚本转换为 WGS-84。

命令行示例：
  # 单点
  python coord_transform.py --lat 30.123456 --lon 120.456789 --from-crs GCJ-02 --to-crs EPSG:4326
  # 批量（JSON / GeoJSON / CSV 自动识别）
  python coord_transform.py --input amap_pois.json --output amap_pois_wgs84.json --from-crs GCJ-02 --to-crs EPSG:4326
  python coord_transform.py --input baidu.csv --output baidu_wgs84.csv --from-crs BD-09 --to-crs EPSG:4326
  # 自检（往返误差）
  python coord_transform.py --selftest
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

Point = Tuple[float, float]  # (lat, lon)

# ---------------------------------------------------------------------------
# 常量（GCJ-02 标准算法使用的 Krasovsky 1940 椭球参数）
# ---------------------------------------------------------------------------
GCJ_A = 6378245.0
GCJ_EE = 0.00669342162296594323
X_PI = math.pi * 3000.0 / 180.0

CRS_ALIASES = {
    "EPSG:4326": "EPSG:4326",
    "WGS84": "EPSG:4326",
    "WGS-84": "EPSG:4326",
    "WGS 84": "EPSG:4326",
    "4326": "EPSG:4326",
    "GCJ-02": "GCJ-02",
    "GCJ02": "GCJ-02",
    "GCJ": "GCJ-02",
    "AMAP": "GCJ-02",
    "高德": "GCJ-02",
    "TENCENT": "GCJ-02",
    "腾讯": "GCJ-02",
    "BD-09": "BD-09",
    "BD09": "BD-09",
    "BAIDU": "BD-09",
    "百度": "BD-09",
}


def normalize_crs(name: str) -> str:
    """把各种别名规范化为 EPSG:4326 / GCJ-02 / BD-09。"""
    if not name:
        raise ValueError("CRS 名称不能为空")
    key = str(name).strip().upper()
    if key in CRS_ALIASES:
        return CRS_ALIASES[key]
    raise ValueError(
        "无法识别的坐标系 %r；支持 EPSG:4326/WGS84、GCJ-02(高德/腾讯)、BD-09(百度)" % (name,)
    )


# ---------------------------------------------------------------------------
# GCJ-02 <-> WGS-84
# ---------------------------------------------------------------------------
def _out_of_china(lat: float, lon: float) -> bool:
    return not (72.004 <= lon <= 137.8347 and 0.8293 <= lat <= 55.8271)


def _transform_lat(x: float, y: float) -> float:
    ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (160.0 * math.sin(y / 12.0 * math.pi) + 320.0 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return ret


def _transform_lon(x: float, y: float) -> float:
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return ret


def _gcj_delta(lat: float, lon: float) -> Tuple[float, float]:
    dlat = _transform_lat(lon - 105.0, lat - 35.0)
    dlon = _transform_lon(lon - 105.0, lat - 35.0)
    radlat = lat / 180.0 * math.pi
    magic = math.sin(radlat)
    magic = 1.0 - GCJ_EE * magic * magic
    sqrtmagic = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((GCJ_A * (1.0 - GCJ_EE)) / (magic * sqrtmagic) * math.pi)
    dlon = (dlon * 180.0) / (GCJ_A / sqrtmagic * math.cos(radlat) * math.pi)
    return dlat, dlon


def wgs84_to_gcj02(lat: float, lon: float) -> Point:
    """WGS-84 -> GCJ-02（高德/腾讯）。国外坐标原样返回。"""
    if _out_of_china(lat, lon):
        return (lat, lon)
    dlat, dlon = _gcj_delta(lat, lon)
    return (lat + dlat, lon + dlon)


def gcj02_to_wgs84(lat: float, lon: float, iterations: int = 12) -> Point:
    """GCJ-02 -> WGS-84（迭代反解，精度优于 1e-9 度）。"""
    if _out_of_china(lat, lon):
        return (lat, lon)
    # 迭代法：w <- w - (f(w) - g)，f 为正向偏移
    wlat, wlon = lat, lon
    for _ in range(max(1, iterations)):
        glat, glon = wgs84_to_gcj02(wlat, wlon)
        dlat, dlon = glat - lat, glon - lon
        wlat -= dlat
        wlon -= dlon
        if abs(dlat) < 1e-10 and abs(dlon) < 1e-10:
            break
    return (wlat, wlon)


# ---------------------------------------------------------------------------
# BD-09 <-> GCJ-02 <-> WGS-84
# ---------------------------------------------------------------------------
def gcj02_to_bd09(lat: float, lon: float) -> Point:
    """GCJ-02 -> BD-09（百度）。"""
    x, y = lon, lat
    z = math.hypot(x, y) + 0.00002 * math.sin(y * X_PI)
    theta = math.atan2(y, x) + 0.000003 * math.cos(x * X_PI)
    return (z * math.sin(theta) + 0.006, z * math.cos(theta) + 0.0065)


def bd09_to_gcj02(lat: float, lon: float) -> Point:
    """BD-09 -> GCJ-02（标准解析近似，误差 < 1e-5 度）。"""
    x, y = lon - 0.0065, lat - 0.006
    z = math.hypot(x, y) - 0.00002 * math.sin(y * X_PI)
    theta = math.atan2(y, x) - 0.000003 * math.cos(x * X_PI)
    return (z * math.sin(theta), z * math.cos(theta))


def bd09_to_wgs84(lat: float, lon: float) -> Point:
    """BD-09 -> WGS-84（先转 GCJ-02，再迭代反解）。"""
    glat, glon = bd09_to_gcj02(lat, lon)
    return gcj02_to_wgs84(glat, glon)


def wgs84_to_bd09(lat: float, lon: float) -> Point:
    """WGS-84 -> BD-09。"""
    glat, glon = wgs84_to_gcj02(lat, lon)
    return gcj02_to_bd09(glat, glon)


def convert(lat: float, lon: float, src: str, dst: str) -> Point:
    """任意两种受支持坐标系之间的转换入口。"""
    s, d = normalize_crs(src), normalize_crs(dst)
    if s == d:
        return (lat, lon)
    if s == "EPSG:4326" and d == "GCJ-02":
        return wgs84_to_gcj02(lat, lon)
    if s == "EPSG:4326" and d == "BD-09":
        return wgs84_to_bd09(lat, lon)
    if s == "GCJ-02" and d == "EPSG:4326":
        return gcj02_to_wgs84(lat, lon)
    if s == "GCJ-02" and d == "BD-09":
        return gcj02_to_bd09(lat, lon)
    if s == "BD-09" and d == "EPSG:4326":
        return bd09_to_wgs84(lat, lon)
    if s == "BD-09" and d == "GCJ-02":
        return bd09_to_gcj02(lat, lon)
    raise ValueError("不支持的转换：%s -> %s" % (s, d))


# ---------------------------------------------------------------------------
# 批量处理：JSON / GeoJSON / CSV
# ---------------------------------------------------------------------------
def _looks_like_geojson(obj: Any) -> bool:
    return isinstance(obj, dict) and obj.get("type") in (
        "FeatureCollection",
        "Feature",
        "Point",
        "MultiPoint",
        "LineString",
        "MultiLineString",
        "Polygon",
        "MultiPolygon",
    )


def _convert_geojson(obj: Any, src: str, dst: str) -> Any:
    def conv_geom(g: Dict[str, Any]) -> Dict[str, Any]:
        t = g.get("type")
        c = g.get("coordinates")

        def pt(p: Sequence[float]) -> List[float]:
            la, lo = convert(float(p[1]), float(p[0]), src, dst)
            return [round(lo, 7), round(la, 7)]

        if t == "Point":
            g["coordinates"] = pt(c)
        elif t in ("MultiPoint", "LineString"):
            g["coordinates"] = [pt(p) for p in c]
        elif t in ("MultiLineString", "Polygon"):
            g["coordinates"] = [[pt(p) for p in ring] for ring in c]
        elif t == "MultiPolygon":
            g["coordinates"] = [[[pt(p) for p in ring] for ring in poly] for poly in c]
        return g

    if obj.get("type") == "FeatureCollection":
        for f in obj.get("features", []):
            _convert_geojson(f, src, dst)
    elif obj.get("type") == "Feature":
        if obj.get("geometry"):
            conv_geom(obj["geometry"])
        props = obj.get("properties") or {}
        props.setdefault("raw_crs", src)
        props["crs"] = dst
    else:
        conv_geom(obj)
    return obj


def _convert_json_value(obj: Any, src: str, dst: str, lat_keys=("lat", "latitude"), lon_keys=("lon", "lng", "longitude")) -> Any:
    if isinstance(obj, list):
        return [_convert_json_value(x, src, dst, lat_keys, lon_keys) for x in obj]
    if isinstance(obj, dict):
        if _looks_like_geojson(obj):
            return _convert_geojson(obj, src, dst)
        out: Dict[str, Any] = {}
        lat_k = next((k for k in lat_keys if k in obj), None)
        lon_k = next((k for k in lon_keys if k in obj), None)
        for k, v in obj.items():
            out[k] = _convert_json_value(v, src, dst, lat_keys, lon_keys)
        if lat_k and lon_k and isinstance(obj[lat_k], (int, float)) and isinstance(obj[lon_k], (int, float)):
            la, lo = convert(float(obj[lat_k]), float(obj[lon_k]), src, dst)
            out[lat_k] = round(la, 7)
            out[lon_k] = round(lo, 7)
            out.setdefault("raw_crs", src)
            out["crs"] = dst
        return out
    return obj


def convert_json_file(inp: Path, outp: Path, src: str, dst: str) -> int:
    obj = json.loads(inp.read_text(encoding="utf-8"))
    conv = _convert_json_value(obj, src, dst)
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(conv, ensure_ascii=False, indent=1), encoding="utf-8")
    return _count_points(obj)


def _count_points(obj: Any) -> int:
    if isinstance(obj, list):
        return sum(_count_points(x) for x in obj)
    if isinstance(obj, dict):
        if _looks_like_geojson(obj):
            if obj.get("type") == "FeatureCollection":
                return sum(_count_points(f) for f in obj.get("features", []))
            return 1
        return 1 if ("lat" in obj and ("lon" in obj or "lng" in obj)) else sum(_count_points(v) for v in obj.values())
    return 0


def convert_csv_file(inp: Path, outp: Path, src: str, dst: str, lat_col: str = "lat", lon_col: str = "lon") -> int:
    with inp.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError("CSV 没有表头：%s" % inp)
        fields = list(reader.fieldnames)
        if lat_col not in fields or lon_col not in fields:
            cand_lat = [c for c in fields if c.lower() in ("lat", "latitude", "wgs84_lat")]
            cand_lon = [c for c in fields if c.lower() in ("lon", "lng", "longitude", "wgs84_lon")]
            if cand_lat and cand_lon:
                lat_col, lon_col = cand_lat[0], cand_lon[0]
            else:
                raise ValueError("CSV 中找不到经纬度列（--lat-col / --lon-col）：%s" % fields)
        rows = list(reader)
    n = 0
    for r in rows:
        try:
            la, lo = float(r[lat_col]), float(r[lon_col])
        except (TypeError, ValueError):
            continue
        nla, nlo = convert(la, lo, src, dst)
        r[lat_col], r[lon_col] = "%.7f" % nla, "%.7f" % nlo
        if "raw_crs" in r and not r["raw_crs"]:
            r["raw_crs"] = src
        if "crs" in r:
            r["crs"] = dst
        n += 1
    outp.parent.mkdir(parents=True, exist_ok=True)
    with outp.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    return n


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------
def selftest() -> int:
    pts = [
        (39.908692, 116.397477),  # 天安门附近
        (31.230416, 121.473701),  # 上海
        (30.274084, 120.155070),  # 杭州
        (29.563010, 106.551557),  # 重庆
    ]
    worst = 0.0
    for la, lo in pts:
        g = wgs84_to_gcj02(la, lo)
        w = gcj02_to_wgs84(*g)
        b = wgs84_to_bd09(la, lo)
        w2 = bd09_to_wgs84(*b)
        e1 = math.hypot(w[0] - la, w[1] - lo)
        e2 = math.hypot(w2[0] - la, w2[1] - lo)
        worst = max(worst, e1, e2)
        print(
            "wgs(%.6f,%.6f) -> gcj(%.6f,%.6f) -> wgs err %.2e | -> bd(%.6f,%.6f) -> wgs err %.2e"
            % (la, lo, g[0], g[1], e1, b[0], b[1], e2)
        )
        assert e1 < 1e-6 and e2 < 2e-5, "往返误差过大"
        # 反向一致性
        assert math.hypot(*(a - b for a, b in zip(gcj02_to_bd09(*g), b))) < 1e-6
        assert math.hypot(*(a - b for a, b in zip(bd09_to_gcj02(*b), g))) < 1e-5
    print("selftest OK, worst roundtrip error = %.2e deg (~%.3f m)" % (worst, worst * 111320))
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="GCJ-02 / BD-09 / WGS-84 坐标转换（单点 + 批量）")
    ap.add_argument("--lat", type=float, help="单点纬度")
    ap.add_argument("--lon", type=float, help="单点经度")
    ap.add_argument("--from-crs", default="GCJ-02", help="源坐标系：EPSG:4326 / GCJ-02 / BD-09")
    ap.add_argument("--to-crs", default="EPSG:4326", help="目标坐标系：EPSG:4326 / GCJ-02 / BD-09")
    ap.add_argument("--input", type=Path, help="批量输入文件（.json / .geojson / .csv）")
    ap.add_argument("--output", type=Path, help="批量输出文件")
    ap.add_argument("--lat-col", default="lat", help="CSV 纬度列名（默认 lat）")
    ap.add_argument("--lon-col", default="lon", help="CSV 经度列名（默认 lon）")
    ap.add_argument("--selftest", action="store_true", help="运行往返精度自检")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    src = normalize_crs(args.from_crs)
    dst = normalize_crs(args.to_crs)

    if args.input:
        if not args.output:
            ap.error("批量模式需要 --output")
        if not args.input.exists():
            print("ERROR: 输入文件不存在：%s" % args.input, file=sys.stderr)
            return 2
        suf = args.input.suffix.lower()
        try:
            if suf == ".csv":
                n = convert_csv_file(args.input, args.output, src, dst, args.lat_col, args.lon_col)
            else:
                n = convert_json_file(args.input, args.output, src, dst)
        except Exception as e:  # noqa: BLE001
            print("ERROR: %s" % e, file=sys.stderr)
            return 1
        print("converted %d point(s): %s -> %s (%s -> %s)" % (n, args.input, args.output, src, dst))
        return 0

    if args.lat is None or args.lon is None:
        ap.error("需要 --lat/--lon（单点）或 --input/--output（批量），或 --selftest")
    la, lo = convert(args.lat, args.lon, src, dst)
    print(json.dumps({"lat": round(la, 7), "lon": round(lo, 7), "from_crs": src, "to_crs": dst}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
