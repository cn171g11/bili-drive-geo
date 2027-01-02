#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""02_osm_snap_route.py — OSM 路网拼接、累计里程、折线交点精确求值与缺失节点清单。

输入：
  --osm <file>           路网：GeoJSON（LineString/MultiLineString FeatureCollection）或 Overpass JSON（way+geometry）
  --waypoints <file>     途径点/起终点 JSON：[{name, lat, lon, source?, raw_crs?, kind?}, ...]
  --extra-nodes <file>   从高德/百度/腾讯核验补充的节点（可带 raw_crs=GCJ-02/BD-09，自动转 WGS-84）
  --intersect <file>     待求交的跨线要素（高速/铁路等，GeoJSON 或 Overpass JSON），用折线几何求交
  --segments <file>      分段定义 JSON（可选；缺省按 way 的 ref/name 变化自动分段）
  --from/--to "lat,lon"  未提供 --waypoints 时可用起终点简化调用

输出（--outdir，默认 ./route_build/）：
  route.json             {lat, lon, s, j, length_km, engine, waypoints, crossings, missing}
  segdefs.json           [{name, short, color, lo, hi, desc}]
  missing_osm_nodes.json 未能挂接 OSM 的节点（供 Agent 触发高德/百度/腾讯回退查询）
  crossings.json         （提供 --intersect 时）折线交点求值结果

示例：
  python 02_osm_snap_route.py --osm road.geojson --waypoints wp.json --extra-nodes amap_nodes.json --outdir out/
  python 02_osm_snap_route.py --osm road.json --from 29.4855,105.7796 --to 29.35899,105.94595 --intersect rails.json
"""
from __future__ import annotations

import argparse
import heapq
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coord_transform as ct  # noqa: E402

R_EARTH = 6371008.8
PALETTE = [
    "#e67e22", "#e74c3c", "#2e9e5b", "#2471c9", "#d4a017", "#8e44ad", "#16a085", "#a93226",
    "#d35400", "#27ae60", "#2980b9", "#7d3c98", "#b7950b", "#5d6d7e", "#c0392b", "#1f6f8b",
]


# ---------------------------------------------------------------------------
# 几何工具
# ---------------------------------------------------------------------------
def hav_m(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, [a[0], a[1], b[0], b[1]])
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R_EARTH * math.asin(math.sqrt(h))


def project_point_seg(p: Tuple[float, float], a: Tuple[float, float], b: Tuple[float, float]) -> Tuple[float, float]:
    """点 p 到线段 a-b 的投影：返回 (t∈[0,1], 距离 m)（局部等距投影，足够 10 km 尺度使用）。"""
    lat0 = (a[0] + b[0] + p[0]) / 3.0
    kx = 111320.0 * math.cos(math.radians(lat0))
    ky = 111320.0
    ax, ay = (a[1] - p[1]) * kx, (a[0] - p[0]) * ky
    bx, by = (b[1] - p[1]) * kx, (b[0] - p[0]) * ky
    dx, dy = bx - ax, by - ay
    den = dx * dx + dy * dy
    if den < 1e-12:
        return 0.0, math.hypot(ax, ay)
    t = max(0.0, min(1.0, -(ax * dx + ay * dy) / den))
    cx, cy = ax + t * dx, ay + t * dy
    return t, math.hypot(cx, cy)


def seg_intersect(p1: Tuple[float, float], p2: Tuple[float, float],
                  q1: Tuple[float, float], q2: Tuple[float, float]) -> Optional[Tuple[float, float]]:
    """平面线段求交：返回 (t, u) 参数；无交点返回 None。"""
    rx, ry = p2[0] - p1[0], p2[1] - p1[1]
    sx, sy = q2[0] - q1[0], q2[1] - q1[1]
    den = rx * sy - ry * sx
    if abs(den) < 1e-15:
        return None
    qpx, qpy = q1[0] - p1[0], q1[1] - p1[1]
    t = (qpx * sy - qpy * sx) / den
    u = (qpx * ry - qpy * rx) / den
    if -1e-9 <= t <= 1 + 1e-9 and -1e-9 <= u <= 1 + 1e-9:
        return max(0.0, min(1.0, t)), max(0.0, min(1.0, u))
    return None


def polyline_intersections(route_geom: Sequence[Tuple[float, float]], route_s: Sequence[float],
                           cross_geom: Sequence[Tuple[float, float]],
                           cross_s: Optional[Sequence[float]] = None) -> List[Dict[str, Any]]:
    """路线折线与跨线折线求交（逐线段精确求交，不用首尾弦长近似）。"""
    if len(route_geom) < 2 or len(cross_geom) < 2:
        return []
    lat0 = route_geom[len(route_geom) // 2][0]
    lon0 = route_geom[len(route_geom) // 2][1]
    kx = 111320.0 * math.cos(math.radians(lat0))
    ky = 111320.0

    def xy(p: Tuple[float, float]) -> Tuple[float, float]:
        return ((p[1] - lon0) * kx, (p[0] - lat0) * ky)

    rxy = [xy(p) for p in route_geom]
    cxy = [xy(p) for p in cross_geom]
    # bbox 预筛
    rminx = min(p[0] for p in rxy); rmaxx = max(p[0] for p in rxy)
    rminy = min(p[1] for p in rxy); rmaxy = max(p[1] for p in rxy)
    out: List[Dict[str, Any]] = []
    for j in range(len(cxy) - 1):
        q1, q2 = cxy[j], cxy[j + 1]
        if max(q1[0], q2[0]) < rminx - 1 or min(q1[0], q2[0]) > rmaxx + 1:
            continue
        if max(q1[1], q2[1]) < rminy - 1 or min(q1[1], q2[1]) > rmaxy + 1:
            continue
        for i in range(len(rxy) - 1):
            p1, p2 = rxy[i], rxy[i + 1]
            if max(p1[0], p2[0]) < min(q1[0], q2[0]) - 1 or min(p1[0], p2[0]) > max(q1[0], q2[0]) + 1:
                continue
            if max(p1[1], p2[1]) < min(q1[1], q2[1]) - 1 or min(p1[1], p2[1]) > max(q1[1], q2[1]) + 1:
                continue
            hit = seg_intersect(p1, p2, q1, q2)
            if hit is None:
                continue
            t, u = hit
            s_r = route_s[i] + t * (route_s[i + 1] - route_s[i])
            lat = route_geom[i][0] + t * (route_geom[i + 1][0] - route_geom[i][0])
            lon = route_geom[i][1] + t * (route_geom[i + 1][1] - route_geom[i][1])
            s_c = None
            if cross_s is not None and j + 1 < len(cross_s):
                s_c = cross_s[j] + u * (cross_s[j + 1] - cross_s[j])
            out.append({"s_route": round(s_r, 4), "lat": round(lat, 7), "lon": round(lon, 7),
                        "s_cross": None if s_c is None else round(s_c, 4),
                        "route_seg": i, "cross_seg": j})
    out.sort(key=lambda x: x["s_route"])
    # 去重（5 m 内合并）
    ded: List[Dict[str, Any]] = []
    for h in out:
        if ded and hav_m((ded[-1]["lat"], ded[-1]["lon"]), (h["lat"], h["lon"])) < 5.0:
            continue
        ded.append(h)
    return ded


# ---------------------------------------------------------------------------
# 路网读取
# ---------------------------------------------------------------------------
def _norm_oneway(v: Any) -> bool:
    return str(v).strip().lower() in ("yes", "true", "1", "-1")


def load_ways(path: Path) -> List[Dict[str, Any]]:
    """读取 GeoJSON 或 Overpass JSON，返回 way 列表。"""
    obj = json.loads(path.read_text(encoding="utf-8"))
    ways: List[Dict[str, Any]] = []
    if isinstance(obj, dict) and obj.get("type") == "FeatureCollection":
        for f in obj.get("features", []):
            g = f.get("geometry") or {}
            props = f.get("properties") or {}
            t = g.get("type")
            lines: List[List[Tuple[float, float]]] = []
            if t == "LineString":
                lines = [[(float(p[1]), float(p[0])) for p in g.get("coordinates", [])]]
            elif t == "MultiLineString":
                lines = [[(float(p[1]), float(p[0])) for p in ln] for ln in g.get("coordinates", [])]
            for ln in lines:
                if len(ln) >= 2:
                    ways.append({
                        "id": props.get("id") or f.get("id") or len(ways),
                        "ref": str(props.get("ref") or ""),
                        "name": str(props.get("name") or ""),
                        "highway": str(props.get("highway") or ""),
                        "oneway": _norm_oneway(props.get("oneway", False)),
                        "geom": ln,
                    })
    elif isinstance(obj, dict) and "elements" in obj:  # Overpass
        for e in obj["elements"]:
            if e.get("type") != "way":
                continue
            tags = e.get("tags") or {}
            geom = e.get("geometry")
            if not geom:
                continue
            ln = [(float(p["lat"]), float(p["lon"])) for p in geom]
            if len(ln) < 2:
                continue
            ow = _norm_oneway(tags.get("oneway", ""))
            if str(tags.get("oneway", "")).strip() == "-1":
                ln = ln[::-1]
            ways.append({
                "id": e.get("id", len(ways)),
                "ref": str(tags.get("ref") or ""),
                "name": str(tags.get("name") or ""),
                "highway": str(tags.get("highway") or ""),
                "oneway": ow,
                "geom": ln,
            })
    elif isinstance(obj, list):
        for i, w in enumerate(obj):
            if "geometry" in w and w["geometry"].get("type") == "LineString":
                ln = [(float(p[1]), float(p[0])) for p in w["geometry"]["coordinates"]]
                ways.append({"id": w.get("id", i), "ref": str(w.get("ref") or ""), "name": str(w.get("name") or ""),
                             "highway": str(w.get("highway") or ""), "oneway": bool(w.get("oneway", False)), "geom": ln})
    if not ways:
        raise ValueError("未从 %s 读到任何 LineString 道路要素" % path)
    return ways


# ---------------------------------------------------------------------------
# 路网图
# ---------------------------------------------------------------------------
class RoadGraph:
    def __init__(self, merge_m: float = 15.0):
        self.merge_m = merge_m
        self.coord: Dict[int, Tuple[float, float]] = {}
        self.adj: Dict[int, List[List[Any]]] = {}
        self.ways: List[Dict[str, Any]] = []
        self._grid: Dict[Tuple[int, int], List[int]] = {}
        self._cell = 0.0002  # ≈22 m

    def _cell_key(self, p: Tuple[float, float]) -> Tuple[int, int]:
        return (int(math.floor(p[0] / self._cell)), int(math.floor(p[1] / self._cell)))

    def _near_endpoint(self, p: Tuple[float, float]) -> Optional[int]:
        cx, cy = self._cell_key(p)
        best: Optional[int] = None
        bd = 1e18
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for n in self._grid.get((cx + dx, cy + dy), []):
                    d = hav_m(p, self.coord[n])
                    if d < bd:
                        bd, best = d, n
        if best is not None and bd <= self.merge_m:
            return best
        return None

    def add_node(self, p: Tuple[float, float], force_new: bool = False) -> int:
        if not force_new:
            n = self._near_endpoint(p)
            if n is not None:
                return n
        nid = len(self.coord)
        self.coord[nid] = p
        self._grid.setdefault(self._cell_key(p), []).append(nid)
        self.adj.setdefault(nid, [])
        return nid

    def add_way(self, way: Dict[str, Any]) -> int:
        idx = len(self.ways)
        self.ways.append(way)
        geom = way["geom"]
        ids = [self.add_node(geom[0])]
        for p in geom[1:-1]:
            ids.append(self.add_node(p, force_new=True))
        ids.append(self.add_node(geom[-1]))
        for i in range(len(geom) - 1):
            a, b = ids[i], ids[i + 1]
            if a == b:
                continue
            L = hav_m(geom[i], geom[i + 1])
            self.adj.setdefault(a, []).append([b, L, idx])
            if not way["oneway"]:
                self.adj.setdefault(b, []).append([a, L, idx])
        return idx

    def nearest_node(self, p: Tuple[float, float]) -> Tuple[Optional[int], float]:
        best: Optional[int] = None
        bd = 1e18
        for nid, q in self.coord.items():
            d = hav_m(p, q)
            if d < bd:
                bd, best = d, nid
        return best, bd

    def _split_candidate_edge(self, a: int, b: int, t: float) -> int:
        """把投影点 (a→b 上参数 t) 落成图中节点：靠近端点直接复用，否则在线段内插点并劈开（保留单向性）。"""
        if t <= 0.02:
            return a
        if t >= 0.98:
            return b
        pa, pb = self.coord[a], self.coord[b]
        np_ = (pa[0] + t * (pb[0] - pa[0]), pa[1] + t * (pb[1] - pa[1]))
        nid = self.add_node(np_, force_new=True)
        has_ab = any(e[0] == b for e in self.adj.get(a, []))
        has_ba = any(e[0] == a for e in self.adj.get(b, []))
        wi = next(e[2] for e in self.adj[a] if e[0] == b)
        La, Lb = hav_m(np_, pa), hav_m(np_, pb)
        if has_ab:
            self.adj[a].append([nid, La, wi]); self.adj[nid].append([b, Lb, wi])
        if has_ba:
            self.adj[b].append([nid, Lb, wi]); self.adj[nid].append([a, La, wi])
        return nid

    def snap_candidates(self, lat: float, lon: float, max_m: float = 250.0, k: int = 6) -> List[Dict[str, Any]]:
        """返回距离 max_m 内的 k 个候选吸附点（最近线段优先，含最近节点兜底）。
        用于分幅高速/单向匝道：最近线段可能在对向车道，由上层按『可达性 + 路径最短』选择正确车道。"""
        p = (lat, lon)
        k = max(1, int(k))
        edges: List[Tuple[float, int, int, float]] = []  # (d, a, b, t)
        seen = set()
        for a, lst in self.adj.items():
            for b, L, wi in lst:
                key = (a, b, wi)
                if key in seen:
                    continue
                seen.add(key)
                t, d = project_point_seg(p, self.coord[a], self.coord[b])
                if d <= max_m:
                    edges.append((d, a, b, t))
        edges.sort(key=lambda x: x[0])
        out: List[Dict[str, Any]] = []
        used_nodes = set()
        for d, a, b, t in edges[:k]:
            nid = self._split_candidate_edge(a, b, t)
            if nid in used_nodes:
                continue
            used_nodes.add(nid)
            out.append({"node": nid, "snap_m": round(d, 1), "how": "edge"})
        best_n, best_nd = self.nearest_node(p)
        if best_n is not None and best_nd <= max_m and best_n not in used_nodes:
            out.append({"node": best_n, "snap_m": round(best_nd, 1), "how": "node"})
        out.sort(key=lambda x: x["snap_m"])
        return out

    def snap_point(self, lat: float, lon: float, max_m: float = 250.0) -> Tuple[Optional[int], Optional[float]]:
        """把点吸附到路网：优先投影到最近线段（必要时在线段内插点并劈开），否则用最近节点。"""
        cands = self.snap_candidates(lat, lon, max_m, k=6)
        if not cands:
            _, best_nd = self.nearest_node((lat, lon))
            return None, best_nd
        c = cands[0]
        return c["node"], c["snap_m"]

    def dijkstra(self, src: int, dst: int) -> Optional[Tuple[List[int], List[int]]]:
        if src == dst:
            return [src], []
        dist: Dict[int, float] = {src: 0.0}
        prev: Dict[int, Tuple[int, int]] = {}
        pq: List[Tuple[float, int]] = [(0.0, src)]
        while pq:
            d, u = heapq.heappop(pq)
            if d > dist.get(u, 1e18) + 1e-9:
                continue
            if u == dst:
                break
            for v, L, wi in self.adj.get(u, []):
                nd = d + L
                if nd < dist.get(v, 1e18) - 1e-9:
                    dist[v] = nd
                    prev[v] = (u, wi)
                    heapq.heappush(pq, (nd, v))
        if dst not in dist:
            return None
        path: List[int] = []
        ways: List[int] = []
        cur = dst
        while cur != src:
            u, wi = prev[cur]
            path.append(cur)
            ways.append(wi)
            cur = u
        path.append(src)
        path.reverse()
        ways.reverse()
        return path, ways


# ---------------------------------------------------------------------------
# 分段（segdefs）
# ---------------------------------------------------------------------------
def auto_segments(route_s: Sequence[float], edge_way_idx: Sequence[int], ways: Sequence[Dict[str, Any]],
                  min_len_km: float = 0.15) -> List[Dict[str, Any]]:
    """按 way 的 ref/name 变化自动分段；edge_way_idx[i] 是顶点 i→i+1 的 way 索引。"""
    n = len(route_s)
    if n < 2:
        return []
    runs: List[Dict[str, Any]] = []
    for i in range(n - 1):
        w = ways[edge_way_idx[i]] if i < len(edge_way_idx) and edge_way_idx[i] < len(ways) else None
        label = (w["ref"] if w else "", w["name"] if w else "")
        if runs and runs[-1]["label"] == label:
            runs[-1]["hi"] = route_s[i + 1]
        else:
            runs.append({"label": label, "lo": route_s[i], "hi": route_s[i + 1], "ways": set()})
        if w is not None:
            runs[-1]["ways"].add(str(w.get("id")))
    # 合并过短分段
    merged: List[Dict[str, Any]] = []
    for r in runs:
        if merged and (r["hi"] - r["lo"]) < min_len_km:
            merged[-1]["hi"] = r["hi"]
            merged[-1]["ways"] |= r["ways"]
        elif merged and (merged[-1]["hi"] - merged[-1]["lo"]) < min_len_km:
            merged[-1]["hi"] = r["hi"]
            merged[-1]["ways"] |= r["ways"]
            merged[-1]["label"] = r["label"] if r["label"][0] or r["label"][1] else merged[-1]["label"]
        else:
            merged.append(r)
    out: List[Dict[str, Any]] = []
    for i, r in enumerate(merged):
        ref, name = r["label"]
        full = ("%s %s" % (ref, name)).strip() or "未命名路段"
        short = (ref or name or ("路段%d" % (i + 1)))[:18]
        out.append({
            "name": full,
            "short": short,
            "color": PALETTE[i % len(PALETTE)],
            "lo": round(r["lo"], 3),
            "hi": round(r["hi"], 3),
            "desc": "OSM 路网自动分段（way %s）" % ",".join(sorted(r["ways"])[:6]),
        })
    return out


def apply_segment_spec(segments: Sequence[Dict[str, Any]], route_s: Sequence[float],
                       edge_way_idx: Sequence[int], ways: Sequence[Dict[str, Any]],
                       auto: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把用户给定的 --segments（含 match/s_range）落到 s 区间；缺区间的用 auto 结果补齐。"""
    out: List[Dict[str, Any]] = []
    for i, sg in enumerate(segments):
        lo = hi = None
        sr = sg.get("s_range")
        if sr and len(sr) == 2:
            lo, hi = float(sr[0]), float(sr[1])
        else:
            match = sg.get("match") or {}
            refs = set(match.get("refs") or [])
            names = set(match.get("names") or [])
            hit_s: List[float] = []
            for k in range(len(route_s) - 1):
                wi = edge_way_idx[k] if k < len(edge_way_idx) else -1
                if 0 <= wi < len(ways):
                    w = ways[wi]
                    if (w["ref"] in refs) or (w["name"] in names):
                        hit_s.append(route_s[k]); hit_s.append(route_s[k + 1])
            if hit_s:
                lo, hi = min(hit_s), max(hit_s)
        if lo is None or hi is None:
            # 用 auto 的第 i 段兜底
            if i < len(auto):
                lo, hi = auto[i]["lo"], auto[i]["hi"]
            else:
                continue
        out.append({
            "name": sg.get("name") or sg.get("short") or ("路段%d" % (i + 1)),
            "short": sg.get("short") or sg.get("name") or ("路段%d" % (i + 1)),
            "color": sg.get("color") or PALETTE[i % len(PALETTE)],
            "lo": round(lo, 3), "hi": round(hi, 3),
            "desc": sg.get("desc") or "",
        })
    out.sort(key=lambda x: x["lo"])
    return out


# ---------------------------------------------------------------------------
# 节点文件读取（waypoints / extra nodes）
# ---------------------------------------------------------------------------
def load_node_list(path: Path) -> List[Dict[str, Any]]:
    obj = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(obj, dict):
        for k in ("waypoints", "nodes", "items", "points"):
            if k in obj and isinstance(obj[k], list):
                obj = obj[k]
                break
    if not isinstance(obj, list):
        raise ValueError("%s 应为节点数组" % path)
    out: List[Dict[str, Any]] = []
    for i, it in enumerate(obj):
        if not isinstance(it, dict):
            continue
        lat = it.get("lat", it.get("latitude"))
        lon = it.get("lon", it.get("lng", it.get("longitude")))
        if lat is None or lon is None:
            continue
        out.append({
            "name": str(it.get("name") or it.get("title") or ("WP%d" % (i + 1))),
            "lat": float(lat), "lon": float(lon),
            "source": str(it.get("source") or "osm"),
            "raw_crs": str(it.get("raw_crs") or it.get("crs") or "EPSG:4326"),
            "kind": str(it.get("kind") or ""),
            "exit_ref": str(it.get("exit_ref") or ""),
            "pile_km": str(it.get("pile_km") or ""),
            "verify_note": str(it.get("verify_note") or it.get("note") or ""),
            "note": str(it.get("verify_note") or it.get("note") or ""),
        })
    return out


def to_wgs84(nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for n in nodes:
        raw = ct.normalize_crs(n.get("raw_crs") or "EPSG:4326")
        if raw != "EPSG:4326":
            la, lo = ct.convert(n["lat"], n["lon"], raw, "EPSG:4326")
            n = dict(n, lat=round(la, 7), lon=round(lo, 7))
        n["raw_crs"] = raw  # 记录原始坐标系；lat/lon 已是 WGS-84
        out.append(n)
    return out


def parse_latlon(spec: str) -> Tuple[float, float]:
    parts = [x.strip() for x in spec.replace("，", ",").split(",")]
    if len(parts) != 2:
        raise ValueError("坐标格式应为 'lat,lon'：%r" % spec)
    return float(parts[0]), float(parts[1])


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="OSM 路网拼接 + 累计里程 + 折线交点求值")
    ap.add_argument("--osm", type=Path, required=True, help="路网 GeoJSON / Overpass JSON")
    ap.add_argument("--waypoints", type=Path, help="途径点 JSON（起终点/关键节点，按顺序）")
    ap.add_argument("--extra-nodes", type=Path, help="高德/百度/腾讯核验补充节点 JSON（可带 raw_crs）")
    ap.add_argument("--from", dest="from_pt", default="", help="起点 'lat,lon'（无 --waypoints 时）")
    ap.add_argument("--to", dest="to_pt", default="", help="终点 'lat,lon'（无 --waypoints 时）")
    ap.add_argument("--intersect", type=Path, help="跨线要素文件（高速/铁路），做折线求交")
    ap.add_argument("--segments", type=Path, help="分段定义 JSON")
    ap.add_argument("--outdir", type=Path, default=Path("route_build"), help="输出目录")
    ap.add_argument("--max-snap-m", type=float, default=250.0, help="节点吸附路网的最大距离（米，默认 250）")
    ap.add_argument("--snap-candidates", type=int, default=6, help="每个途径点的候选吸附点数（默认 6；1=仅最近点，旧行为）。分幅高速/单向车道自动选可达且路径最短的车道")
    ap.add_argument("--snap-penalty", type=float, default=0.02, help="候选吸附评分中每 km 吸附距离的惩罚系数（默认 0.02，仅用于打破平局/避免绕远）")
    ap.add_argument("--merge-m", type=float, default=15.0, help="路网端点合并容差（米，默认 15）")
    ap.add_argument("--seam-name", default="", help="分 P 接缝对应的 waypoint 名称（写入 route.j）")
    ap.add_argument("--j", type=float, default=None, help="直接指定 route.j（默认=总里程）")
    ap.add_argument("--engine", default="osm", help="路线引擎标识（如 osm / osm+valhalla / osrm）")
    args = ap.parse_args(argv)

    args.outdir.mkdir(parents=True, exist_ok=True)
    ways = load_ways(args.osm)
    print("loaded %d ways from %s" % (len(ways), args.osm))

    # 1) 节点（waypoints + extra_nodes，统一转 WGS-84）
    wps: List[Dict[str, Any]] = []
    if args.waypoints:
        wps = to_wgs84(load_node_list(args.waypoints))
    elif args.from_pt and args.to_pt:
        la1, lo1 = parse_latlon(args.from_pt)
        la2, lo2 = parse_latlon(args.to_pt)
        wps = [{"name": "起点", "lat": la1, "lon": lo1, "source": "osm", "raw_crs": "EPSG:4326", "kind": "start", "note": ""},
               {"name": "终点", "lat": la2, "lon": lo2, "source": "osm", "raw_crs": "EPSG:4326", "kind": "end", "note": ""}]
    if not wps:
        print("ERROR: 需要 --waypoints 或 --from/--to", file=sys.stderr)
        return 2
    if args.extra_nodes:
        extras = to_wgs84(load_node_list(args.extra_nodes))
        by_name = {w["name"]: w for w in wps}
        for ex in extras:
            if ex["name"] in by_name:
                tgt = by_name[ex["name"]]
                tgt["lat"], tgt["lon"] = ex["lat"], ex["lon"]
                tgt["source"], tgt["raw_crs"] = ex["source"], ex["raw_crs"]
                tgt["note"] = (tgt.get("note") or "") + (" | replaced by %s" % ex["source"])
            else:
                wps.append(ex)
        print("extra_nodes: %d 个已合入途径点" % len(extras))

    # 2) 建图
    g = RoadGraph(merge_m=args.merge_m)
    for w in ways:
        g.add_way(w)
    print("graph: %d nodes, %d edges" % (len(g.coord), sum(len(v) for v in g.adj.values())))

    # 3) 吸附（每个途径点取最多 K 个候选，分幅高速/单向车道由后续 DP 选可达且路径最短者）
    snapped: List[Dict[str, Any]] = []
    missing: List[Dict[str, Any]] = []
    cand_lists: List[List[Dict[str, Any]]] = []
    for wp in wps:
        cands = g.snap_candidates(wp["lat"], wp["lon"], args.max_snap_m, k=args.snap_candidates)
        if not cands:
            _, dist = g.nearest_node((wp["lat"], wp["lon"]))
            nm = wp["name"]
            missing.append({
                "name": nm, "lat": wp["lat"], "lon": wp["lon"],
                "source": wp["source"], "raw_crs": wp["raw_crs"],
                "exit_ref": wp.get("exit_ref") or "",
                "pile_km": wp.get("pile_km") or "",
                "reason": "no road within %.0f m" % args.max_snap_m,
                "nearest_m": None if dist is None else round(dist, 1),
                "fallback_order": ["amap", "baidu", "tencent", "official"],
                "fallback_queries": {
                    "amap": "%s 高速 互通/服务区 (GCJ-02)" % nm,
                    "baidu": "%s 高速 互通/服务区 (BD-09)" % nm,
                    "tencent": "%s 高速 互通/服务区 (GCJ-02)" % nm,
                    "official": "%s 交通厅/高速集团 公告" % nm,
                },
                "extra_nodes_template": {
                    "name": nm, "lat": None, "lon": None,
                    "source": "amap", "raw_crs": "GCJ-02",
                    "kind": wp.get("kind") or "exit",
                    "exit_ref": wp.get("exit_ref") or "",
                    "pile_km": wp.get("pile_km") or "",
                    "verify_note": "待填入核验依据与坐标来源",
                },
            })
            print("  MISS %-16s (%.5f, %.5f) nearest %.0f m" % (wp["name"], wp["lat"], wp["lon"], dist or -1))
        else:
            snapped.append(wp)
            cand_lists.append(cands)
            print("  cand %-16s %d 个候选，最近 %.0f m（%s）" % (
                wp["name"], len(cands), cands[0]["snap_m"], cands[0]["how"]))

    if len(snapped) < 2:
        print("ERROR: 可吸附的途径点不足 2 个（缺失节点见 missing_osm_nodes.json）；"
              "请先用高德/百度/腾讯补充坐标写入 extra_nodes.json 后重跑", file=sys.stderr)
        (args.outdir / "missing_osm_nodes.json").write_text(
            json.dumps(missing, ensure_ascii=False, indent=2), encoding="utf-8")
        return 3

    # 4) 候选路径 DP（Viterbi）：在每点候选中选『相邻可达 + 总路径最短 + 吸附距离小』的组合
    K = len(snapped)
    INF = float("inf")
    cache: Dict[Tuple[int, int], Optional[Tuple[float, List[int], List[int]]]] = {}

    def leg_len(u: int, v: int) -> Optional[Tuple[float, List[int], List[int]]]:
        key = (u, v)
        if key in cache:
            return cache[key]
        res = g.dijkstra(u, v)
        if res is None:
            cache[key] = None
            return None
        path, wids = res
        plen = 0.0
        for k in range(1, len(path)):
            plen += hav_m(g.coord[path[k - 1]], g.coord[path[k]]) / 1000.0
        cache[key] = (plen, path, wids)
        return cache[key]

    dp_cost: List[List[float]] = []
    dp_back: List[List[Optional[Dict[str, Any]]]] = []
    pen = max(0.0, args.snap_penalty)
    dp_cost.append([pen * c["snap_m"] / 1000.0 for c in cand_lists[0]])
    dp_back.append([None for _ in cand_lists[0]])
    for i in range(1, K):
        cur_cost = [INF] * len(cand_lists[i])
        cur_back: List[Optional[Dict[str, Any]]] = [None] * len(cand_lists[i])
        for bi, cb in enumerate(cand_lists[i]):
            for ai, ca in enumerate(cand_lists[i - 1]):
                if dp_cost[i - 1][ai] >= INF:
                    continue
                leg = leg_len(ca["node"], cb["node"])
                if leg is None:
                    continue
                plen, path, wids = leg
                cand_cost = dp_cost[i - 1][ai] + plen + pen * cb["snap_m"] / 1000.0
                if cand_cost < cur_cost[bi] - 1e-12:
                    cur_cost[bi] = cand_cost
                    cur_back[bi] = {"prev": ai, "leg": leg}
        dp_cost.append(cur_cost)
        dp_back.append(cur_back)
    if min(dp_cost[-1]) >= INF:
        failed = 0
        for i in range(1, K):
            ok = any(leg_len(ca["node"], cb["node"]) is not None
                     for ca in cand_lists[i - 1] for cb in cand_lists[i])
            if not ok:
                failed = i
                break
        if failed == 0:
            failed = K - 1
        print("ERROR: 路网不连通：%s -> %s（已尝试每点 %d 个候选吸附点；请检查路网方向/单行道或补充中间途径点）" % (
            snapped[failed - 1]["name"], snapped[failed]["name"], args.snap_candidates), file=sys.stderr)
        return 4
    best_b = min(range(len(dp_cost[-1])), key=lambda x: dp_cost[-1][x])
    chosen: List[int] = [0] * K
    legs: List[Optional[Dict[str, Any]]] = [None] * K
    chosen[K - 1] = best_b
    for i in range(K - 1, 0, -1):
        bk = dp_back[i][chosen[i]]
        legs[i] = bk["leg"]
        chosen[i - 1] = bk["prev"]

    geom: List[Tuple[float, float]] = []
    edge_ways: List[int] = []
    wp_idx: List[int] = []
    for i in range(K - 1):
        path, wids = legs[i + 1][1], legs[i + 1][2]
        if i == 0:
            geom.append(g.coord[path[0]])
            wp_idx.append(0)
        for k in range(1, len(path)):
            geom.append(g.coord[path[k]])
            edge_ways.append(wids[k - 1])
        wp_idx.append(len(geom) - 1)
    for wi, wp in enumerate(snapped):
        c = g.coord[cand_lists[wi][chosen[wi]]["node"]]
        chosen_c = cand_lists[wi][chosen[wi]]
        note = wp.get("note") or ""
        if chosen[wi] != 0:
            note = (note + " | " if note else "") + "自动选可达车道候选 #%d/%d（最近候选 %.0f m 不可达或绕行更远）" % (
                chosen[wi] + 1, len(cand_lists[wi]), cand_lists[wi][0]["snap_m"])
        wp.update(node=chosen_c["node"], snap_m=chosen_c["snap_m"], lat=c[0], lon=c[1],
                  snap_how=chosen_c["how"], snap_candidates=len(cand_lists[wi]), note=note)
        print("  snap %-16s -> (%.5f, %.5f) %.0f m（候选 #%d/%d）" % (
            wp["name"], c[0], c[1], chosen_c["snap_m"], chosen[wi] + 1, len(cand_lists[wi])))

    # 5) 累计里程
    s_arr = [0.0]
    for i in range(1, len(geom)):
        s_arr.append(s_arr[-1] + hav_m(geom[i - 1], geom[i]) / 1000.0)
    for i, wp in enumerate(snapped):
        wp["s"] = round(s_arr[wp_idx[i]], 3)
    length_km = round(s_arr[-1], 3)
    print("route: %d vertices, %.3f km" % (len(geom), length_km))

    # 6) 分段
    auto = auto_segments(s_arr, edge_ways, ways)
    if args.segments:
        spec = json.loads(args.segments.read_text(encoding="utf-8"))
        if isinstance(spec, dict):
            spec = spec.get("segments") or spec.get("segdefs") or []
        segdefs = apply_segment_spec(spec, s_arr, edge_ways, ways, auto)
    else:
        segdefs = auto
    print("segdefs: %d 段" % len(segdefs))

    # 7) 折线求交
    crossings: List[Dict[str, Any]] = []
    if args.intersect:
        cways = load_ways(args.intersect)
        for cw in cways:
            cs = [0.0]
            for k in range(1, len(cw["geom"])):
                cs.append(cs[-1] + hav_m(cw["geom"][k - 1], cw["geom"][k]) / 1000.0)
            hits = polyline_intersections(geom, s_arr, cw["geom"], cs)
            for h in hits:
                h.update({"name": cw["name"] or cw["ref"] or ("way %s" % cw["id"]),
                          "ref": cw["ref"], "highway": cw["highway"], "source": "osm", "raw_crs": "EPSG:4326"})
                crossings.append(h)
        crossings.sort(key=lambda x: x["s_route"])
        (args.outdir / "crossings.json").write_text(json.dumps(crossings, ensure_ascii=False, indent=2), encoding="utf-8")
        print("crossings: %d" % len(crossings))

    # 8) route.j
    j_val = length_km
    if args.j is not None:
        j_val = args.j
    elif args.seam_name:
        hit = [w for w in snapped if w["name"] == args.seam_name]
        if hit:
            j_val = hit[0]["s"]

    route = {
        "lat": [round(p[0], 7) for p in geom],
        "lon": [round(p[1], 7) for p in geom],
        "s": [round(x, 4) for x in s_arr],
        "j": round(j_val, 3),
        "length_km": length_km,
        "engine": args.engine,
        "waypoints": [{k: w.get(k) for k in ("name", "lat", "lon", "s", "source", "raw_crs", "kind", "exit_ref", "pile_km", "verify_note", "snap_m", "snap_how", "snap_candidates", "note")} for w in snapped],
        "crossings": crossings,
        "missing": missing,
        "vertex_count": len(geom),
    }
    (args.outdir / "route.json").write_text(json.dumps(route, ensure_ascii=False, indent=1), encoding="utf-8")
    (args.outdir / "segdefs.json").write_text(json.dumps(segdefs, ensure_ascii=False, indent=1), encoding="utf-8")
    (args.outdir / "missing_osm_nodes.json").write_text(json.dumps(missing, ensure_ascii=False, indent=2), encoding="utf-8")

    print("wrote %s / %s / %s" % (args.outdir / "route.json", args.outdir / "segdefs.json", args.outdir / "missing_osm_nodes.json"))
    if missing:
        print("WARNING: %d 个节点未挂接 OSM，请按 references/landmark_rules.md 用高德→百度→腾讯→官方资料核验后写入 extra_nodes.json 重跑" % len(missing))
    return 0


if __name__ == "__main__":
    sys.exit(main())
