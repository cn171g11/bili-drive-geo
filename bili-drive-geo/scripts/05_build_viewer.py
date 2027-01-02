#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""05_build_viewer.py — 把 dataset.json + 可选瓦片/证据图注入 viewer_template.html，生成单文件 viewer.html。

内置底图能力：
  * 模板自带高德矢量图（webrd0x style=8）、高德卫星图（webst0x style=6 + 可选路网注记 style=8）在线切换，
    并在前端自动执行 WGS-84 → GCJ-02 对齐，支持亮色 / 暗色两种主题模式。
  * 如需完全离线内嵌瓦片，可通过 --tiles-dir / --tiles-sat-dir 注入已有瓦片，
    或在联网环境使用 --fetch-tiles amap_vec,amap_sat 自动沿路线抓取高德瓦片并 base64 内嵌。

模板占位符：
  /*__INJECT_DATA__*/null         -> dataset.json
  /*__INJECT_TILES__*/{}          -> 矢量/主底图 {"z_x_y": "<base64 jpg/png>", ...}
  /*__INJECT_TILES_SAT__*/{}      -> 卫星底图 {"z_x_y": "<base64 jpg/png>", ...}
  /*__INJECT_TILES_META__*/{}     -> {"source": "...", "crs": "GCJ-02|EPSG:4326", "default_theme": "light|dark", "default_basemap": "auto|..."}
  /*__INJECT_EVIMG__*/{}          -> {"ev_xx": "<base64 jpg>", ...}

示例：
  python 05_build_viewer.py --dataset out/dataset.json --out out/viewer.html
  python 05_build_viewer.py --dataset out/dataset.json --fetch-tiles amap_vec,amap_sat --tile-zooms 10,12,13 --out out/viewer.html
  python 05_build_viewer.py --dataset out/dataset.json --tiles-dir tiles_vec/ --tiles-sat-dir tiles_sat/ --tiles-crs GCJ-02 --default-theme dark --out out/viewer.html
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from dataset_compat import extended_counts, normalize_dataset

PLACEHOLDER_DATA = "/*__INJECT_DATA__*/null"
PLACEHOLDER_TILES = "/*__INJECT_TILES__*/{}"
PLACEHOLDER_TILES_SAT = "/*__INJECT_TILES_SAT__*/{}"
PLACEHOLDER_TILES_META = "/*__INJECT_TILES_META__*/{}"
PLACEHOLDER_EVIMG = "/*__INJECT_EVIMG__*/{}"

IMG_EXT = {".jpg", ".jpeg", ".png", ".webp"}


def _b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _out_of_china(lat: float, lon: float) -> bool:
    return lon < 72.004 or lon > 137.8347 or lat < 0.8293 or lat > 55.8271


def _t_lat(x: float, y: float) -> float:
    r = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    r += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    r += (160.0 * math.sin(y / 12.0 * math.pi) + 320.0 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return r


def _t_lon(x: float, y: float) -> float:
    r = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    r += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    r += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return r


def wgs84_to_gcj02(lat: float, lon: float) -> Tuple[float, float]:
    """WGS-84 → GCJ-02（与 coord_transform.py 保持一致，避免外部依赖）。"""
    if _out_of_china(lat, lon):
        return lat, lon
    a = 6378245.0
    ee = 0.00669342162296594323
    d_lat = _t_lat(lon - 105.0, lat - 35.0)
    d_lon = _t_lon(lon - 105.0, lat - 35.0)
    rad_lat = lat / 180.0 * math.pi
    magic = 1.0 - ee * math.sin(rad_lat) ** 2
    sqrt_magic = math.sqrt(magic)
    d_lat = (d_lat * 180.0) / ((a * (1.0 - ee)) / (magic * sqrt_magic) * math.pi)
    d_lon = (d_lon * 180.0) / (a / sqrt_magic * math.cos(rad_lat) * math.pi)
    return lat + d_lat, lon + d_lon


def _latlon_to_tile(lat: float, lon: float, z: int) -> Tuple[int, int]:
    lat_c = max(-85.0511, min(85.0511, lat))
    n = 1 << z
    tx = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat_c)
    ty = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return max(0, min(n - 1, tx)), max(0, min(n - 1, ty))


def _route_tiles(dataset: Dict[str, Any], zooms: List[int], pad: int = 1, max_tiles: int = 180) -> List[Tuple[int, int, int]]:
    route = dataset.get("route") or {}
    lats = route.get("lat") or []
    lons = route.get("lon") or []
    if not lats or not lons:
        return []
    gcj_pts = [wgs84_to_gcj02(float(la), float(lo)) for la, lo in zip(lats, lons)]
    keys: List[Tuple[int, int, int]] = []
    seen = set()
    for z in zooms:
        # 低缩放层级用 bbox 覆盖全图；高缩放层级只抓沿路线缓冲格子，避免矩形爆炸
        if z <= 11:
            g_lats = [p[0] for p in gcj_pts]
            g_lons = [p[1] for p in gcj_pts]
            tx0, ty0 = _latlon_to_tile(max(g_lats), min(g_lons), z)
            tx1, ty1 = _latlon_to_tile(min(g_lats), max(g_lons), z)
            for ty in range(max(0, ty0 - pad), ty1 + pad + 1):
                for tx in range(max(0, tx0 - pad), tx1 + pad + 1):
                    k = (z, tx, ty)
                    if k not in seen:
                        seen.add(k)
                        keys.append(k)
        else:
            step = max(1, len(gcj_pts) // 200)
            for la, lo in gcj_pts[::step]:
                cx, cy = _latlon_to_tile(la, lo, z)
                for ty in range(max(0, cy - pad), cy + pad + 1):
                    for tx in range(max(0, cx - pad), cx + pad + 1):
                        k = (z, tx, ty)
                        if k not in seen:
                            seen.add(k)
                            keys.append(k)
        if len(keys) >= max_tiles:
            keys = keys[:max_tiles]
            break
    return keys


def fetch_amap_tiles(
    dataset: Dict[str, Any],
    layer: str,
    zooms: List[int],
    max_tiles: int = 180,
    timeout: float = 8.0,
) -> Dict[str, str]:
    """沿路线抓取高德瓦片（GCJ-02）并转为 base64。"""
    keys = _route_tiles(dataset, zooms, pad=1, max_tiles=max_tiles)
    if not keys:
        return {}
    out: Dict[str, str] = {}
    ok = 0
    fail = 0
    headers = {"User-Agent": "Mozilla/5.0 (compatible; bili-drive-geo/1.0)"}
    for z, tx, ty in keys:
        sub = ((tx + ty) & 3) + 1
        if layer == "amap_vec":
            url = f"https://webrd0{sub}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={tx}&y={ty}&z={z}"
        elif layer == "amap_sat":
            url = f"https://webst0{sub}.is.autonavi.com/appmaptile?style=6&x={tx}&y={ty}&z={z}"
        else:
            continue
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
                if data and len(data) > 200:
                    out[f"{z}_{tx}_{ty}"] = base64.b64encode(data).decode("ascii")
                    ok += 1
                else:
                    fail += 1
        except (urllib.error.URLError, TimeoutError, OSError):
            fail += 1
            if ok == 0 and fail >= 3:
                print(f"WARN: 抓取高德瓦片（{layer}）连续失败，跳过离线抓取（仍可通过在线模式加载）。", file=sys.stderr)
                break
    print(f"  fetch {layer}: ok={ok}, fail={fail} (zooms={zooms})")
    return out


def load_tiles(tiles_json: Optional[Path], tiles_dir: Optional[Path]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if tiles_dir:
        if not tiles_dir.is_dir():
            raise FileNotFoundError("瓦片目录不存在：%s" % tiles_dir)
        for f in sorted(tiles_dir.iterdir()):
            if f.suffix.lower() in IMG_EXT and f.stem.count("_") == 2:
                out[f.stem] = _b64(f)
    if tiles_json:
        raw = json.loads(tiles_json.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("--tiles-json 应为 {key: base64|path} 字典")
        base = tiles_json.parent
        for k, v in raw.items():
            if not isinstance(v, str):
                continue
            if len(v) > 200 or v.startswith("/9j/") or v.startswith("iVBOR"):
                out[k] = v  # 已是 base64
            else:
                p = Path(v) if Path(v).is_absolute() else base / v
                if p.exists() and p.suffix.lower() in IMG_EXT:
                    out[k] = _b64(p)
                else:
                    out[k] = v
    return out


def load_evimg(evimg_json: Optional[Path], evimg_dir: Optional[Path]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if evimg_dir and evimg_dir.is_dir():
        for f in sorted(evimg_dir.iterdir()):
            if f.suffix.lower() in IMG_EXT:
                out[f.stem] = _b64(f)
    if evimg_json:
        raw = json.loads(evimg_json.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            base = evimg_json.parent
            for k, v in raw.items():
                if not isinstance(v, str):
                    continue
                if len(v) > 200 or v.startswith("/9j/") or v.startswith("iVBOR"):
                    out[k] = v
                else:
                    p = Path(v) if Path(v).is_absolute() else base / v
                    if p.exists() and p.suffix.lower() in IMG_EXT:
                        out[k] = _b64(p)
    return out


def inject_json(obj: Any) -> str:
    """JSON 序列化并转义 </ 防止提前闭合 <script>。"""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="生成单文件 viewer.html（内置高德矢量/卫星瓦片与亮暗主题）")
    ap.add_argument("--dataset", type=Path, required=True)
    ap.add_argument("--template", type=Path, default=Path(__file__).resolve().parent.parent / "assets" / "viewer_template.html")
    ap.add_argument("--title", default=None, help="覆盖页面标题（写入 meta.title；缺省用 dataset.meta.title）")
    ap.add_argument("--out", type=Path, default=None, help="输出 viewer.html（默认 dataset 同目录）")
    ap.add_argument("--tiles-json", type=Path, default=None, help="矢量/主瓦片 JSON（key=z_x_y -> base64 或图片路径）")
    ap.add_argument("--tiles-dir", type=Path, default=None, help="矢量/主瓦片目录（文件名 z_x_y.jpg/png）")
    ap.add_argument("--tiles-sat-json", type=Path, default=None, help="卫星瓦片 JSON（key=z_x_y -> base64 或图片路径）")
    ap.add_argument("--tiles-sat-dir", type=Path, default=None, help="卫星瓦片目录（文件名 z_x_y.jpg/png）")
    ap.add_argument("--tiles-crs", choices=["EPSG:4326", "GCJ-02"], default=None, help="内嵌瓦片坐标系（自动抓取高德时默认为 GCJ-02）")
    ap.add_argument("--tile-source", default=None, help="内嵌瓦片来源说明（如 amap / osm）")
    ap.add_argument("--fetch-tiles", default="", help="联网抓取并内嵌高德瓦片：amap_vec,amap_sat（逗号分隔）")
    ap.add_argument("--tile-zooms", default="10,12,13", help="自动抓取瓦片层级（默认 10,12,13）")
    ap.add_argument("--max-tiles", type=int, default=180, help="每层最大抓取瓦片数（默认 180）")
    ap.add_argument("--default-theme", choices=["light", "dark"], default="light", help="默认主题模式（默认 light）")
    ap.add_argument("--default-basemap", choices=["auto", "amap_vec", "amap_sat", "offline", "none"], default="auto", help="默认底图（默认 auto：有离线瓦片用离线，否则高德矢量）")
    ap.add_argument("--evimg-json", type=Path, default=None, help="证据图 JSON（key -> base64 或路径）")
    ap.add_argument("--evimg-dir", type=Path, default=None, help="证据图目录（文件名 = key）")
    ap.add_argument("--skip-gis", action="store_true", help="仅生成 HTML（默认同步输出 track.gpx 与 GeoJSON）")
    ap.add_argument("--zip-gis", action="store_true", help="同步打包 <bvid>_geojson.zip")
    ap.add_argument("--clean", action="store_true", help="生成前先用 clean_dataset.clean_dataset 清洗 OCR 并重建跨表一致性（在 normalize_dataset 之前执行）")
    ap.add_argument("--check", action="store_true", help="对数据集与生成 HTML 执行 clean_dataset 一致性/文案门禁，有 error 返回非零")
    ap.add_argument("--clean-report", type=Path, default=None, help="--clean 时清洗报告输出路径（默认 <out目录>/ocr_clean_report.json）")
    ap.add_argument("--review-out", type=Path, default=None, help="--clean 时复核队列输出路径（默认 <out目录>/ocr_review_queue.json）")
    ap.add_argument("--cleaned-dataset-out", type=Path, default=None, help="--clean 时清洗后数据集输出路径（默认 <out目录>/<dataset名>_cleaned.json），并供 04 导出 GIS 使用")
    args = ap.parse_args(argv)

    if not args.dataset.exists():
        print("ERROR: dataset 不存在：%s" % args.dataset, file=sys.stderr)
        return 2
    if not args.template.exists():
        print("ERROR: 模板不存在：%s" % args.template, file=sys.stderr)
        return 2
    clean_report = None
    cleaned_ds_path = None
    try:
        D_in = json.loads(args.dataset.read_text(encoding="utf-8"))
        if args.clean:
            from clean_dataset import clean_dataset
            D_in, clean_report = clean_dataset(D_in)
        D = normalize_dataset(D_in)
    except (ValueError, TypeError) as exc:
        print("ERROR: dataset 无法归一化：%s" % exc, file=sys.stderr)
        return 2
    if args.title:
        D.setdefault("meta", {})["title"] = args.title
    missing = [k for k in ("dur", "route", "sec", "segdefs") if k not in D]
    if missing:
        print("ERROR: dataset 缺少必需键：%s" % ", ".join(missing), file=sys.stderr)
        return 2
    if not D["sec"].get("s"):
        print("ERROR: dataset 缺少 sec.s（或 sec.km）", file=sys.stderr)
        return 2
    tpl = args.template.read_text(encoding="utf-8")
    for ph in (PLACEHOLDER_DATA, PLACEHOLDER_TILES):
        if ph not in tpl:
            print("ERROR: 模板缺少占位符 %s" % ph, file=sys.stderr)
            return 2

    tiles_vec = load_tiles(args.tiles_json, args.tiles_dir)
    tiles_sat = load_tiles(args.tiles_sat_json, args.tiles_sat_dir)
    evimg = load_evimg(args.evimg_json, args.evimg_dir)

    fetched_amap = False
    if args.fetch_tiles:
        layers = [x.strip() for x in args.fetch_tiles.split(",") if x.strip() and x.strip() != "none"]
        zooms = sorted({int(z.strip()) for z in args.tile_zooms.split(",") if z.strip().isdigit()})
        if "amap_vec" in layers and not tiles_vec:
            got = fetch_amap_tiles(D, "amap_vec", zooms, max_tiles=args.max_tiles)
            if got:
                tiles_vec.update(got)
                fetched_amap = True
        if "amap_sat" in layers and not tiles_sat:
            got = fetch_amap_tiles(D, "amap_sat", zooms, max_tiles=args.max_tiles)
            if got:
                tiles_sat.update(got)
                fetched_amap = True

    tiles_crs = args.tiles_crs or ("GCJ-02" if fetched_amap else "EPSG:4326")
    tile_source = args.tile_source or ("amap" if fetched_amap else ("offline" if (tiles_vec or tiles_sat) else "amap_online"))
    tiles_meta = {
        "source": tile_source,
        "crs": tiles_crs,
        "default_theme": args.default_theme,
        "default_basemap": args.default_basemap,
    }

    html = tpl.replace(PLACEHOLDER_DATA, inject_json(D))
    html = html.replace(PLACEHOLDER_TILES, inject_json(tiles_vec))
    if PLACEHOLDER_TILES_SAT in html:
        html = html.replace(PLACEHOLDER_TILES_SAT, inject_json(tiles_sat))
    if PLACEHOLDER_TILES_META in html:
        html = html.replace(PLACEHOLDER_TILES_META, inject_json(tiles_meta))
    if PLACEHOLDER_EVIMG in html:
        html = html.replace(PLACEHOLDER_EVIMG, inject_json(evimg))

    out = args.out or (args.dataset.parent / "viewer.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print("viewer.html -> %s (%.2f MB)" % (out, out.stat().st_size / 1048576.0))
    gis_dataset = args.dataset
    if clean_report is not None:
        cleaned_ds_path = args.cleaned_dataset_out or (out.parent / (args.dataset.stem + "_cleaned.json"))
        cleaned_ds_path.parent.mkdir(parents=True, exist_ok=True)
        cleaned_ds_path.write_text(json.dumps(D, ensure_ascii=False, indent=1), encoding="utf-8")
        gis_dataset = cleaned_ds_path
        print("  --clean: 清洗后数据集 -> %s（GIS 导出将使用该文件）" % cleaned_ds_path)
    print("  dataset: %d 秒, %d 段, %d 事件, %d 节点, %d 锚点" % (
        int(D.get("dur", 0)) + 1, len(D.get("segdefs") or []), len(D.get("events") or []),
        len(D.get("nodes") or []), len(D.get("anchors") or [])))
    ext = extended_counts(D)
    if ext:
        print("  扩展数据: " + ", ".join("%s=%d" % (k, v) for k, v in ext.items()))
    print("  tiles_vec=%d  tiles_sat=%d  evimg=%d  crs=%s  default_theme=%s  default_basemap=%s" % (
        len(tiles_vec), len(tiles_sat), len(evimg), tiles_crs, args.default_theme, args.default_basemap))

    if clean_report is not None:
        rep_path = args.clean_report or (out.parent / "ocr_clean_report.json")
        rev_path = args.review_out or (out.parent / "ocr_review_queue.json")
        rep_path.parent.mkdir(parents=True, exist_ok=True)
        rev_path.parent.mkdir(parents=True, exist_ok=True)
        rep_out = {k: v for k, v in clean_report.items() if k != "review"}
        rep_path.write_text(json.dumps(rep_out, ensure_ascii=False, indent=2), encoding="utf-8")
        rev_path.write_text(json.dumps(clean_report.get("review", []), ensure_ascii=False, indent=2), encoding="utf-8")
        st = clean_report.get("stats") or {}
        print("  --clean: mode=%s fixes=%s top_suspect_seconds=%s review_items=%s -> %s , %s" % (
            "panel_v1" if st.get("hudTop_rows") is not None else "generic_text_only",
            st.get("round_auto_fixes", st.get("text_typos_fixed", 0)),
            st.get("top_suspect_seconds", 0),
            st.get("review_items", 0), rep_path, rev_path))

    if args.check:
        from clean_dataset import check_dataset, check_html
        issues = check_dataset(D) + check_html(html, D)
        errs = [x for x in issues if x.get("level") == "error"]
        for e in errs[:30]:
            print("CHECK ERROR [%s] %s" % (e.get("code"), e.get("msg")), file=sys.stderr)
        if errs:
            print("ERROR: --check 未通过（%d 个 error）" % len(errs), file=sys.stderr)
            return 1
        print("  --check OK: 0 error（数据集一致性 + HTML 文案门禁通过）")

    if not args.skip_gis:
        import subprocess
        gis_script = Path(__file__).resolve().parent / "04_export_gis.py"
        if not gis_script.exists():
            print("ERROR: 未找到 04_export_gis.py，无法同步导出 GPX/GeoJSON", file=sys.stderr)
            return 2
        cmd = [sys.executable, str(gis_script), "--dataset", str(gis_dataset), "--outdir", str(out.parent)]
        if args.zip_gis:
            cmd.append("--zip")
        rc = subprocess.call(cmd)
        if rc != 0:
            print("ERROR: 同步导出 GPX/GeoJSON 失败（exit=%d）" % rc, file=sys.stderr)
            return rc
    return 0


if __name__ == "__main__":
    sys.exit(main())
