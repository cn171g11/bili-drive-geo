#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""visual_anchor_match.py — 跨视频视觉锚点复用（两阶段：全局检索 + 局部特征点几何核验）。

独立实现（仅借鉴两阶段视觉地点重识别思路，不含任何第三方 AGPL 代码）。

两阶段设计：
  * Stage 1（全局检索）：默认使用轻量 dHash + HSV/RGB 颜色直方图余弦相似度（CPU 离线零依赖模型下载）；
    若后续环境安装了 GPU 地点识别模型，可扩展替换。
  * Stage 2（局部特征几何核验）：若环境安装了 OpenCV (cv2)，使用 ORB 特征点 + Lowe Ratio Test
    + RANSAC 单应性内点计数确认是否为同一龙门架/桥墩/收费站/地标；
    否则优雅降级并标记 needs_local_verify=true。

命令行示例：
  python visual_anchor_match.py index --images anchors_dir/ --meta anchors_meta.json --out anchor_index.json
  python visual_anchor_match.py query --index anchor_index.json --image new_frame.jpg --top-k 5
  python visual_anchor_match.py --selftest
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import numpy as np
    from PIL import Image
    HAS_PIL_NP = True
except ImportError:
    HAS_PIL_NP = False

try:
    import cv2
    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False


def compute_dhash(img: "Image.Image", size: int = 8) -> str:
    g = img.convert("L").resize((size + 1, size), Image.Resampling.BILINEAR)
    arr = np.asarray(g, dtype=np.int16)
    diff = arr[:, 1:] > arr[:, :-1]
    bits = "".join("1" if b else "0" for b in diff.flatten())
    return bits


def hamming_sim(b1: str, b2: str) -> float:
    if not b1 or len(b1) != len(b2):
        return 0.0
    same = sum(1 for a, b in zip(b1, b2) if a == b)
    return same / len(b1)


def compute_color_hist(img: "Image.Image", bins: int = 8) -> List[float]:
    small = img.convert("RGB").resize((128, 128), Image.Resampling.BILINEAR)
    arr = np.asarray(small, dtype=np.float32)
    vec: List[float] = []
    for ch in range(3):
        h, _ = np.histogram(arr[:, :, ch], bins=bins, range=(0, 256))
        vec.extend(h.astype(np.float32).tolist())
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [round(x / norm, 5) for x in vec]


def cosine_sim(v1: Sequence[float], v2: Sequence[float]) -> float:
    if not v1 or len(v1) != len(v2):
        return 0.0
    return sum(a * b for a, b in zip(v1, v2))


def verify_local_orb(img_path_a: str, img_path_b: str, max_features: int = 1000,
                     ratio: float = 0.75, min_inliers: int = 15) -> Dict[str, Any]:
    """Stage 2：使用 OpenCV ORB + Lowe Ratio Test + RANSAC 验证两帧是否拍到同一固定地标。"""
    if not HAS_CV2:
        return {"available": False, "good_matches": 0, "inliers": 0, "verified": False, "needs_local_verify": True}
    im1 = cv2.imread(img_path_a, cv2.IMREAD_GRAYSCALE)
    im2 = cv2.imread(img_path_b, cv2.IMREAD_GRAYSCALE)
    if im1 is None or im2 is None:
        return {"available": True, "good_matches": 0, "inliers": 0, "verified": False, "error": "读取图像失败"}

    orb = cv2.ORB_create(nfeatures=max_features)
    kp1, des1 = orb.detectAndCompute(im1, None)
    kp2, des2 = orb.detectAndCompute(im2, None)
    if des1 is None or des2 is None or len(kp1) < 8 or len(kp2) < 8:
        return {"available": True, "good_matches": 0, "inliers": 0, "verified": False}

    bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False)
    matches = bf.knnMatch(des1, des2, k=2)
    good = []
    for pair in matches:
        if len(pair) == 2 and pair[0].distance < ratio * pair[1].distance:
            good.append(pair[0])

    inliers = 0
    if len(good) >= 8:
        src_pts = np.float32([kp1[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
        dst_pts = np.float32([kp2[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
        _, mask = cv2.findHomography(src_pts, dst_pts, cv2.RANSAC, 5.0)
        if mask is not None:
            inliers = int(mask.ravel().sum())

    return {
        "available": True,
        "good_matches": len(good),
        "inliers": inliers,
        "verified": inliers >= min_inliers,
        "needs_local_verify": False,
    }


def build_index(entries: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not HAS_PIL_NP:
        raise RuntimeError("需要 Pillow 和 numpy")
    index: List[Dict[str, Any]] = []
    for it in entries:
        p = Path(it["image_path"])
        if not p.exists():
            continue
        im = Image.open(p)
        index.append({
            "id": it.get("id") or p.stem,
            "image_path": str(p.resolve()),
            "bvid": it.get("bvid") or "",
            "t": it.get("t"),
            "lat": it.get("lat"),
            "lon": it.get("lon"),
            "name": it.get("name") or p.stem,
            "source": it.get("source") or "verified_anchor",
            "dhash": compute_dhash(im),
            "hist": compute_color_hist(im),
        })
    return index


def query_index(index: Sequence[Dict[str, Any]], query_img: Path, top_k: int = 5,
                verify_local: bool = True, min_inliers: int = 15) -> List[Dict[str, Any]]:
    if not HAS_PIL_NP:
        raise RuntimeError("需要 Pillow 和 numpy")
    im = Image.open(query_img)
    qd = compute_dhash(im)
    qh = compute_color_hist(im)

    scored: List[Dict[str, Any]] = []
    for item in index:
        s_hash = hamming_sim(qd, item.get("dhash", ""))
        s_hist = cosine_sim(qh, item.get("hist", []))
        global_score = round(0.55 * s_hash + 0.45 * s_hist, 4)
        scored.append({
            "id": item["id"],
            "name": item.get("name"),
            "bvid": item.get("bvid"),
            "t": item.get("t"),
            "lat": item.get("lat"),
            "lon": item.get("lon"),
            "image_path": item["image_path"],
            "global_score": global_score,
            "dhash_sim": round(s_hash, 4),
            "hist_sim": round(s_hist, 4),
        })
    scored.sort(key=lambda x: x["global_score"], reverse=True)
    top = scored[:top_k]
    if verify_local:
        for cand in top:
            cand["local_verify"] = verify_local_orb(str(query_img), cand["image_path"], min_inliers=min_inliers)
    return top


def selftest() -> int:
    if not HAS_PIL_NP:
        print("SKIP: Pillow/numpy 未安装")
        return 0
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        # 生成一张带几何纹理的基准图（模拟路牌/桥墩）及其轻微亮度变化版本、以及无关图
        rng = np.random.default_rng(42)
        base = np.zeros((240, 320, 3), dtype=np.uint8)
        base[:, :] = (40, 90, 140)
        for k in range(18):
            x = int(rng.integers(20, 260))
            y = int(rng.integers(20, 190))
            w = int(rng.integers(15, 50))
            h = int(rng.integers(15, 45))
            col = tuple(int(c) for c in rng.integers(120, 255, size=3))
            base[y:y + h, x:x + w] = col
        # 模拟另一视频同地点（轻微亮度变化 + 2px 平移）
        same = np.clip(base.astype(np.int16) + 18, 0, 255).astype(np.uint8)
        same = np.roll(same, shift=2, axis=1)
        # 无关图（完全不同的颜色与结构）
        other = np.full((240, 320, 3), (20, 160, 40), dtype=np.uint8)
        other[100:140, 60:260] = (230, 220, 200)

        p_base = d / "anchor_a.jpg"
        p_other = d / "anchor_b.jpg"
        p_query = d / "query.jpg"
        Image.fromarray(base).save(p_base)
        Image.fromarray(other).save(p_other)
        Image.fromarray(same).save(p_query)

        idx = build_index([
            {"id": "a", "name": "嘉兴枢纽龙门架", "image_path": str(p_base), "lat": 30.7838, "lon": 120.9262},
            {"id": "b", "name": "无关路段", "image_path": str(p_other), "lat": 31.0, "lon": 121.0},
        ])
        res = query_index(idx, p_query, top_k=2, verify_local=True, min_inliers=15)
        assert res[0]["id"] == "a" and res[0]["global_score"] > res[1]["global_score"], res
        if HAS_CV2:
            assert res[0]["local_verify"]["verified"] is True, res[0]["local_verify"]
            assert res[1]["local_verify"]["verified"] is False, res[1]["local_verify"]
        print("visual_anchor_match selftest OK:", {
            "cv2": HAS_CV2,
            "top1_id": res[0]["id"],
            "top1_global": res[0]["global_score"],
            "top1_inliers": res[0]["local_verify"].get("inliers"),
            "top1_verified": res[0]["local_verify"].get("verified"),
            "top2_inliers": res[1]["local_verify"].get("inliers"),
        })
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="跨视频视觉锚点两阶段检索与 ORB+RANSAC 核验")
    ap.add_argument("--selftest", action="store_true")
    sub = ap.add_subparsers(dest="cmd")

    p_idx = sub.add_parser("index", help="从已知锚点元数据构建视觉索引")
    p_idx.add_argument("--meta", type=Path, required=True, help="JSON 列表：[{id,name,image_path,lat,lon,bvid,t}]")
    p_idx.add_argument("--out", type=Path, required=True)

    p_q = sub.add_parser("query", help="用新视频关键帧检索可复用锚点")
    p_q.add_argument("--index", type=Path, required=True)
    p_q.add_argument("--image", type=Path, required=True)
    p_q.add_argument("--top-k", type=int, default=5)
    p_q.add_argument("--min-inliers", type=int, default=15)
    p_q.add_argument("--no-local", action="store_true")

    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.cmd == "index":
        entries = json.loads(args.meta.read_text(encoding="utf-8"))
        idx = build_index(entries)
        args.out.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
        print("indexed %d anchor image(s) -> %s" % (len(idx), args.out))
        return 0
    if args.cmd == "query":
        idx = json.loads(args.index.read_text(encoding="utf-8"))
        res = query_index(idx, args.image, top_k=args.top_k, verify_local=not args.no_local, min_inliers=args.min_inliers)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    ap.error("请指定 index / query / --selftest")
    return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
