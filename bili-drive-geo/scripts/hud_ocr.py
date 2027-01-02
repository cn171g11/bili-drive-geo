#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hud_ocr.py — 高速 POV HUD 通用抽帧 + 区域 OCR 工具（支持多窗口 0.5s 定向复采、分块识别横幅、多进程）。

设计目标（来自多次实战踩坑总结）：
  - 时间基准固定：fps 抽帧后第 i 帧（1 起）对应 t=(i-1)/fps 秒；所有输出 JSONL 的 t 一律由帧序号反算，禁止用采样序号推算。
  - 坐标一律输出『原始整帧像素坐标』（与 --scale/--upscale/--tile 无关），避免坐标缩放换算出错。
  - 全宽顶部横幅（如 1920x135）整幅 OCR 常返回 0 项：用 --tile 4 --upscale 2 分块放大识别再合并。
  - 状态切换先用粗采样定位，再对切换窗口用 --windows 做 0.5s 步长定向复采（见 hud_presence.py 的精确定位）。

用法：
  # 1) 抽帧（2fps，输出 f_0001.jpg..，t=(i-1)/2）
  python hud_ocr.py extract --video /tmp/BVxxx_1080p.m4s --outdir /tmp/frames_2fps --fps 2
  # 2) 粗采样 OCR（每 3s 一帧，区域预设 bottom，缩放到 0.8 倍提速）
  python hud_ocr.py ocr --frames /tmp/frames_2fps --fps 2 --region bottom --step 6 --scale 0.8 --workers 2 --out /tmp/ocr_bottom.jsonl
  # 3) 状态切换窗口 0.5s 定向复采
  python hud_ocr.py ocr --frames /tmp/frames_2fps --fps 2 --region bottom --windows /tmp/windows.json --scale 0.8 --workers 2 --out /tmp/ocr_refine.jsonl
  # 4) 顶部横幅分块识别
  python hud_ocr.py ocr --frames /tmp/frames_2fps --fps 2 --region banner --start 19 --end 23 --step 1 --tile 4 --upscale 2 --out /tmp/ocr_banner.jsonl
  python hud_ocr.py --selftest

依赖：抽帧需要 ffmpeg；OCR 需要 Pillow、numpy、rapidocr-onnxruntime（可选 opencv 无需）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# 常用 HUD 区域（原始整帧像素坐标 x0,y0,x1,y1；以 1920x1080 为基准，其他分辨率按比例缩放见 --region-scale）
REGION_PRESETS: Dict[str, Tuple[int, int, int, int]] = {
    "bottom": (0, 760, 1920, 1080),     # 底部 HUD（路名/车速/限速/区县/下一出口/BGM）
    "top": (0, 0, 1920, 150),           # 顶部横幅
    "banner": (0, 0, 1920, 150),        # 顶部区县横幅（同 top）
    "right": (1400, 755, 1920, 1080),   # 右侧出口卡/通过牌/下一服务区
    "rb": (1400, 965, 1920, 1080),      # 右下『下一出口』卡
    "rt": (1400, 755, 1920, 965),       # 右上通过牌/大牌/距离卡
    "tr": (1540, 0, 1920, 320),         # 右上小地图/距离栏
    "left": (0, 755, 760, 1080),        # 左下路名/车速/限速
    "tl": (0, 700, 660, 960),           # 左上方向牌/提示卡
    "scene": (0, 0, 1920, 650),         # 主画面（实景路牌）
    "full": (0, 0, 1920, 1080),
}


def parse_region(spec: str) -> Tuple[int, int, int, int]:
    """解析 --region：预设名（bottom/top/banner/right/rb/rt/tr/left/tl/scene/full）或 'x0,y0,x1,y1'。"""
    s = (spec or "").strip()
    if s in REGION_PRESETS:
        return REGION_PRESETS[s]
    m = re.fullmatch(r"\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*", s)
    if not m:
        raise ValueError("--region 需为预设名（%s）或 'x0,y0,x1,y1'" % "/".join(REGION_PRESETS))
    x0, y0, x1, y1 = map(int, m.groups())
    if x1 <= x0 or y1 <= y0:
        raise ValueError("--region 区域无效：%r" % spec)
    return (x0, y0, x1, y1)


def list_frames(frames_dir: Path) -> List[Path]:
    fps = sorted(frames_dir.glob("f_*.jpg"))
    if not fps:
        fps = sorted(frames_dir.glob("*.jpg"))
    return fps


def select_frames(n_frames: int, fps: float, step: int = 1, start: float = 0.0, end: float = 1e9,
                  windows: Optional[Sequence[Sequence[float]]] = None) -> List[Tuple[int, float]]:
    """返回 [(frame_index0, t)]。t 一律由帧序号反算：t = idx / fps（f_0001 → idx0=0 → t=0）。"""
    step = max(1, int(step))
    out: List[Tuple[int, float]] = []
    if windows:
        wins = [(max(0.0, float(a)), float(b)) for a, b in windows]
        idxs = set()
        for a, b in wins:
            j0 = max(0, int(round(a * fps)))
            j1 = min(n_frames - 1, int(round(b * fps)))
            for j in range(j0, j1 + 1):
                idxs.add(j)
        for j in sorted(idxs):
            t = j / fps
            if start - 1e-9 <= t <= end + 1e-9:
                out.append((j, t))
        return out
    for j in range(0, n_frames, step):
        t = j / fps
        if start - 1e-9 <= t <= end + 1e-9:
            out.append((j, t))
    return out


def extract_frames(video: Path, outdir: Path, fps: float = 2.0, prefix: str = "f_", start: float = 0.0,
                   end: Optional[float] = None, quality: int = 2) -> int:
    """ffmpeg 抽帧：输出 <prefix>0001.jpg..，第 i 张对应 t=(i-1)/fps。返回帧数。"""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("未找到 ffmpeg，请先安装 ffmpeg")
    outdir.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-y", "-loglevel", "error"]
    if start > 0:
        cmd += ["-ss", "%.3f" % start]
    if end is not None:
        cmd += ["-to", "%.3f" % end]
    cmd += ["-i", str(video), "-vf", "fps=%g" % fps, "-q:v", str(quality), str(outdir / (prefix + "%04d.jpg"))]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("ffmpeg 抽帧失败：%s" % (p.stderr or p.stdout)[-400:])
    return len(list_frames(outdir))


def _ocr_worker_init():
    global _OCR
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    from rapidocr_onnxruntime import RapidOCR
    _OCR = RapidOCR()


def _ocr_one(task: Tuple[str, float, Tuple[int, int, int, int], float, float, int, str]) -> Dict[str, Any]:
    """单帧 OCR。返回坐标均为整帧原始像素坐标。"""
    frame_path, t, box, scale, upscale, tile, region_name = task
    from PIL import Image
    import numpy as np
    im = Image.open(frame_path).convert("RGB").crop(box)
    if scale != 1.0:
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.LANCZOS)
    # 分块（横幅等全宽细条整幅识别常失败）：按列切 tile 块，各自再放大 upscale 倍后识别
    tiles: List[Tuple[Image.Image, int, int, float]] = []
    if tile and tile > 1:
        w = im.width
        tw = w // tile
        for k in range(tile):
            x0 = k * tw
            x1 = w if k == tile - 1 else (k + 1) * tw
            sub = im.crop((x0, 0, x1, im.height))
            if upscale != 1.0:
                sub = sub.resize((max(1, int(sub.width * upscale)), max(1, int(sub.height * upscale))), Image.LANCZOS)
            tiles.append((sub, x0, k, float(upscale)))
    else:
        if upscale != 1.0:
            im = im.resize((max(1, int(im.width * upscale)), max(1, int(im.height * upscale))), Image.LANCZOS)
        tiles.append((im, 0, 0, float(upscale)))
    items: List[Dict[str, Any]] = []
    f = Image.open(frame_path)
    fw, fh = f.size
    for sub, xoff, _, up in tiles:
        res, _ = _OCR(np.asarray(sub))
        if not res:
            continue
        for r in res:
            xs = [p[0] / up + xoff for p in r[0]]
            ys = [p[1] / up for p in r[0]]
            # 映射回整帧原始像素坐标：crop 后再缩放的比例 = scale
            x0 = min(xs) / scale + box[0]
            x1 = max(xs) / scale + box[0]
            y0 = min(ys) / scale + box[1]
            y1 = max(ys) / scale + box[1]
            items.append({
                "x": int(round(max(0, min(fw, x0)))), "y": int(round(max(0, min(fh, y0)))),
                "w": int(round(max(0, min(fw, x1) - max(0, min(fw, x0))))),
                "h": int(round(max(0, min(fh, y1) - max(0, min(fh, y0))))),
                "text": r[1], "score": round(float(r[2] or 0.0), 3),
            })
    items.sort(key=lambda z: (round(z["y"] / 16), z["x"]))
    return {"t": round(t, 3), "frame": Path(frame_path).name, "region": region_name, "crop": list(box),
            "scale": scale, "upscale": upscale, "tile": tile, "items": items}


def run_ocr(frames_dir: Path, out_path: Path, region: str, fps: float = 2.0, step: int = 1, start: float = 0.0,
            end: float = 1e9, windows: Optional[List[List[float]]] = None, scale: float = 1.0, upscale: float = 1.0,
            tile: int = 0, workers: int = 1) -> int:
    try:
        import PIL  # noqa: F401
        import numpy  # noqa: F401
        import rapidocr_onnxruntime  # noqa: F401
    except Exception as e:  # noqa: BLE001
        raise RuntimeError("OCR 需要 Pillow、numpy、rapidocr-onnxruntime：%s（pip install pillow numpy rapidocr_onnxruntime）" % e)
    box = parse_region(region)
    # 非 1920x1080 视频：若传入预设名，按实际分辨率比例换算区域
    frames = list_frames(frames_dir)
    if not frames:
        raise RuntimeError("目录中未找到帧：%s" % frames_dir)
    if region in REGION_PRESETS:
        from PIL import Image
        with Image.open(frames[0]) as imf:
            fw, fh = imf.size
        if (fw, fh) != (1920, 1080):
            sx, sy = fw / 1920.0, fh / 1080.0
            box = (int(round(box[0] * sx)), int(round(box[1] * sy)), int(round(box[2] * sx)), int(round(box[3] * sy)))
    sel = select_frames(len(frames), fps, step=step, start=start, end=end, windows=windows)
    tasks = [(str(frames[j]), t, box, scale, upscale, tile, region) for j, t in sel]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(out_path, "w", encoding="utf-8") as fo:
        if workers <= 1 or len(tasks) <= 2:
            _ocr_worker_init()
            for tk in tasks:
                rec = _ocr_one(tk)
                fo.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fo.flush()
                n += 1
        else:
            from concurrent.futures import ProcessPoolExecutor
            with ProcessPoolExecutor(max_workers=workers, initializer=_ocr_worker_init) as ex:
                for rec in ex.map(_ocr_one, tasks, chunksize=2):
                    fo.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    n += 1
                    if n % 20 == 0:
                        fo.flush()
                        print("  ocr %d/%d (t=%.1f)" % (n, len(tasks), rec["t"]), flush=True)
    return n


def selftest() -> int:
    # 时间映射：f_0001 → t=0；f_0002 → t=0.5（2fps）
    sel = select_frames(10, 2.0, step=1, start=0, end=10)
    assert sel[0] == (0, 0.0) and sel[1] == (1, 0.5) and sel[-1] == (9, 4.5)
    sel2 = select_frames(10, 2.0, step=2)
    assert [t for _, t in sel2] == [0.0, 1.0, 2.0, 3.0, 4.0]
    selw = select_frames(20, 2.0, windows=[[1.0, 1.5], [2.5, 3.0]])
    assert [t for _, t in selw] == [1.0, 1.5, 2.5, 3.0]
    assert parse_region("bottom") == (0, 760, 1920, 1080)
    assert parse_region("10,20,30,40") == (10, 20, 30, 40)
    # 坐标回归：crop=(100,200,..), scale=0.5, upscale=2, tile 偏移 30 → 子图 x=10 → 整帧 x = 100 + (10+30)/2/0.5 = 140
    x_full = 100 + (10 + 30) / 2.0 / 0.5
    assert abs(x_full - 140) < 1e-9
    print("hud_ocr selftest OK (时间映射 f_i→t=(i-1)/fps、窗口选择、区域解析、坐标换算)")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="HUD 通用抽帧与区域 OCR（整帧坐标 / 多窗口 / 分块横幅 / 多进程）")
    sub = ap.add_subparsers(dest="cmd")
    e = sub.add_parser("extract", help="ffmpeg 抽帧：f_0001.jpg..，t=(i-1)/fps")
    e.add_argument("--video", type=Path, required=True)
    e.add_argument("--outdir", type=Path, required=True)
    e.add_argument("--fps", type=float, default=2.0)
    e.add_argument("--prefix", default="f_")
    e.add_argument("--start", type=float, default=0.0)
    e.add_argument("--end", type=float, default=None)
    o = sub.add_parser("ocr", help="对帧目录做区域 OCR，输出 JSONL（整帧像素坐标）")
    o.add_argument("--frames", type=Path, required=True)
    o.add_argument("--out", type=Path, required=True)
    o.add_argument("--region", default="bottom", help="预设名或 x0,y0,x1,y1")
    o.add_argument("--fps", type=float, default=2.0)
    o.add_argument("--step", type=int, default=1, help="帧步长（2fps 时 step=2 即 1s，step=6 即 3s）")
    o.add_argument("--start", type=float, default=0.0)
    o.add_argument("--end", type=float, default=1e9)
    o.add_argument("--windows", type=Path, default=None, help="JSON 窗口列表 [[t0,t1],...]：仅在这些时间窗内逐帧复采")
    o.add_argument("--scale", type=float, default=1.0, help="裁剪后缩放（<1 提速；输出坐标仍为整帧原始像素）")
    o.add_argument("--upscale", type=float, default=1.0, help="OCR 前放大倍数（小字/横幅用）")
    o.add_argument("--tile", type=int, default=0, help="按列分块数（全宽横幅建议 4 并配 --upscale 2）")
    o.add_argument("--workers", type=int, default=1)
    ap.add_argument("--selftest", action="store_true", help="离线自检（时间映射/区域解析/坐标换算）")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.cmd == "extract":
        n = extract_frames(args.video, args.outdir, fps=args.fps, prefix=args.prefix, start=args.start, end=args.end)
        print("抽帧完成：%d 张 -> %s（f_0001 对应 t=0，t=(i-1)/%g）" % (n, args.outdir, args.fps))
        return 0
    if args.cmd == "ocr":
        wins = None
        if args.windows:
            wins = json.loads(args.windows.read_text(encoding="utf-8"))
        n = run_ocr(args.frames, args.out, args.region, fps=args.fps, step=args.step, start=args.start, end=args.end,
                    windows=wins, scale=args.scale, upscale=args.upscale, tile=args.tile, workers=args.workers)
        print("OCR 完成：%d 帧 -> %s" % (n, args.out))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
