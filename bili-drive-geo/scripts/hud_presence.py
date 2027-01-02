#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hud_presence.py — 用像素特征 0.5s 粒度精确检测 HUD 卡片/横幅/BGM 胶囊的出现区间（无需 OCR）。

为什么不用帧差：视频场景在动、HUD 半透明，帧差噪声大；但作者叠加的卡片/横幅有稳定的『纯色块』像素特征：
  - 绿色卡片（右下出口卡/通过牌/距离卡）：G 明显高于 R、B，占比 ≥ 阈值即判为出现；
  - 白色卡片/横幅/预告牌/BGM 胶囊：近白像素占比 ≥ 阈值。
先由本脚本得到精确 [t0,t1] 出现区间，再对每个区间中段抽 1 帧做 OCR 核对内容，可大幅减少 OCR 调用并避免漏帧。

预设（1920x1080 基准；其他分辨率自动按比例换算）：
  ru_green      (1400,700,1920,975)  右侧上/中区：出口通过牌、服务区卡、距离提示卡
  rl_green      (1400,975,1920,1080) 右下『下一出口』卡
  bgm_white     (800,995,1235,1055)  底部居中 BGM 胶囊
  banner_white  (235,8,1450,120)     顶部区县横幅
  tl_white      (0,740,500,890)      左上方向牌/并行提示/零公里卡

用法：
  python hud_presence.py --frames /tmp/frames_2fps --fps 2 --preset ru_green --out /tmp/presence_ru.json
  python hud_presence.py --frames /tmp/frames_2fps --fps 2 --preset banner_white --threshold 0.35 --min-len 1.5
  python hud_presence.py --frames DIR --feature green --region 1400,700,1920,975 --threshold 0.08
  python hud_presence.py --selftest
依赖：Pillow、numpy（缺失时仅 --selftest 可用）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

PRESETS: Dict[str, Dict[str, Any]] = {
    "ru_green": {"feature": "green", "region": (1400, 700, 1920, 975), "threshold": 0.08, "min_len": 1.0, "min_gap": 0.5},
    "rl_green": {"feature": "green", "region": (1400, 975, 1920, 1080), "threshold": 0.08, "min_len": 1.0, "min_gap": 0.5},
    "bgm_white": {"feature": "white", "region": (800, 995, 1235, 1055), "threshold": 0.05, "min_len": 1.0, "min_gap": 0.5},
    "banner_white": {"feature": "white", "region": (235, 8, 1450, 120), "threshold": 0.35, "min_len": 1.5, "min_gap": 1.0},
    "tl_white": {"feature": "white", "region": (0, 740, 500, 890), "threshold": 0.10, "min_len": 1.0, "min_gap": 0.5},
}


def find_runs(values: Sequence[float], threshold: float, min_len: float = 1.0, min_gap: float = 0.5,
              dt: float = 0.5, t0: float = 0.0) -> List[List[float]]:
    """在一维逐帧特征序列中提取连续出现区间 [a,b]（含端点，单位秒）。
    min_gap：中断不超过该秒数仍视为同一段（容忍横幅瞬时闪烁/遮挡）；min_len：短于该时长丢弃。"""
    runs: List[List[float]] = []
    cur: Optional[List[float]] = None
    for i, v in enumerate(values):
        t = t0 + i * dt
        if v >= threshold:
            if cur is None:
                cur = [t, t]
            else:
                cur[1] = t
        else:
            if cur is not None and t - cur[1] > min_gap + 1e-9:
                if cur[1] - cur[0] + dt >= min_len - 1e-9:
                    runs.append([round(cur[0], 2), round(cur[1], 2)])
                cur = None
    if cur is not None and cur[1] - cur[0] + dt >= min_len - 1e-9:
        runs.append([round(cur[0], 2), round(cur[1], 2)])
    return runs


def feature_masks(arr: Any, feature: str) -> Any:
    """arr: HxWx3 int 数组；返回布尔掩码（green 卡片 / white 近白）。"""
    import numpy as np
    R, G, B = arr[..., 0], arr[..., 1], arr[..., 2]
    if feature == "green":
        return (G > 80) & (G < 185) & (R < 110) & (B < 125) & (G > R + 25)
    if feature == "white":
        return (R > 210) & (G > 210) & (B > 205)
    raise ValueError("未知 feature：%r（支持 green / white）" % feature)


def scan(frames_dir: Path, feature: str, region: Tuple[int, int, int, int], threshold: float,
         min_len: float = 1.0, min_gap: float = 0.5, fps: float = 2.0, workers: int = 1) -> Dict[str, Any]:
    import numpy as np
    from PIL import Image
    frames = sorted(frames_dir.glob("f_*.jpg")) or sorted(frames_dir.glob("*.jpg"))
    if not frames:
        raise RuntimeError("目录中未找到帧：%s" % frames_dir)
    with Image.open(frames[0]) as im0:
        fw, fh = im0.size
    x0, y0, x1, y1 = region
    if (fw, fh) != (1920, 1080):
        sx, sy = fw / 1920.0, fh / 1080.0
        x0, y0, x1, y1 = int(round(x0 * sx)), int(round(y0 * sy)), int(round(x1 * sx)), int(round(y1 * sy))
    # 缩到 480x270 计算占比（足够稳定且快 16 倍）
    k = 4
    values: List[float] = []
    for fp in frames:
        im = Image.open(fp).convert("RGB").resize((fw // k, fh // k), Image.BILINEAR)
        arr = np.asarray(im).astype(int)
        mask = feature_masks(arr, feature)
        sub = mask[max(0, y0 // k):max(1, y1 // k), max(0, x0 // k):max(1, x1 // k)]
        values.append(float(sub.mean()) if sub.size else 0.0)
    dt = 1.0 / fps
    runs = find_runs(values, threshold, min_len=min_len, min_gap=min_gap, dt=dt)
    return {"frames": len(frames), "fps": fps, "feature": feature, "region": [x0, y0, x1, y1],
            "threshold": threshold, "min_len": min_len, "min_gap": min_gap, "runs": runs,
            "series": [round(v, 4) for v in values]}


def selftest() -> int:
    vals = [0, 0, 0.2, 0.2, 0.2, 0, 0, 0.2, 0.2, 0, 0, 0]
    runs = find_runs(vals, 0.08, min_len=1.0, min_gap=0.5, dt=0.5)
    # 1.0–2.0 与 3.5–4.0 两段；中间 1.0s 中断（>min_gap=0.5 断开）
    assert runs[0] == [1.0, 2.0], runs
    assert runs[1] == [3.5, 4.0], runs
    # min_gap 放宽到 1.0：中间 1.0s 缺失被容忍合并为 [1.0,4.0]
    runs2 = find_runs(vals, 0.08, min_len=1.0, min_gap=1.0, dt=0.5)
    assert runs2 == [[1.0, 4.0]], runs2
    print("hud_presence selftest OK (区间提取 / 中断容忍 / 最小时长)")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="像素特征检测 HUD 卡片/横幅/BGM 出现区间（0.5s 粒度）")
    ap.add_argument("--frames", type=Path, help="帧目录（f_0001.jpg..）")
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--preset", choices=sorted(PRESETS), default=None)
    ap.add_argument("--feature", choices=["green", "white"], default=None)
    ap.add_argument("--region", default=None, help="x0,y0,x1,y1（1920x1080 基准）")
    ap.add_argument("--threshold", type=float, default=None)
    ap.add_argument("--min-len", type=float, default=None)
    ap.add_argument("--min-gap", type=float, default=None)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--no-series", action="store_true", help="输出不包含逐帧原始占比序列（减小体积）")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.frames:
        ap.error("需要 --frames（或 --selftest）")
    cfg: Dict[str, Any] = dict(PRESETS[args.preset]) if args.preset else {"feature": "green", "region": (0, 0, 1920, 1080),
                                                                          "threshold": 0.08, "min_len": 1.0, "min_gap": 0.5}
    if args.feature:
        cfg["feature"] = args.feature
    if args.region:
        x0, y0, x1, y1 = [int(float(x)) for x in args.region.split(",")]
        cfg["region"] = (x0, y0, x1, y1)
    if args.threshold is not None:
        cfg["threshold"] = args.threshold
    if args.min_len is not None:
        cfg["min_len"] = args.min_len
    if args.min_gap is not None:
        cfg["min_gap"] = args.min_gap
    res = scan(args.frames, cfg["feature"], tuple(cfg["region"]), cfg["threshold"],
               min_len=cfg["min_len"], min_gap=cfg["min_gap"], fps=args.fps)
    if args.no_series:
        res.pop("series", None)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        print("presence -> %s（%d 段）" % (args.out, len(res["runs"])))
    for a, b in res["runs"]:
        print("  %.1f–%.1f" % (a, b))
    return 0


if __name__ == "__main__":
    sys.exit(main())
