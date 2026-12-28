#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ocr_multiscale.py — 三遍多尺度切片 OCR（全图 + 放大 + 10% 重叠分块放大 + 关闭语言纠错）。

改编自 Oldcircle/geo-sleuth (MIT License) 的 scripts/ocr.py，并集成 scripts/ocr_clean.py：
  * macOS 优先用 Apple Vision，强制关闭语言纠错（setUsesLanguageCorrection_(False)），
    避免系统自作聪明把路号、高速出口名“纠正”错。
  * 其他系统自动回退 RapidOCR（rapidocr-onnxruntime）。
  * 对 pass=up / tile（只有放大或分块才读出的文字）显式标记，提醒 Agent 回原图放大复核。

示例：
  python ocr_multiscale.py frame.jpg --tiles 2x2 --upscale 2 --out ocr.json --draw ocr.png
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ocr_clean  # noqa: E402


def _iou(a: List[int], b: List[int]) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x1 - x0) * max(0, y1 - y0)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


class VisionOCR:
    name = "apple-vision"

    def __init__(self, langs: List[str]):
        import Quartz  # noqa: F401
        import Vision
        self.Vision = Vision
        self.langs = langs

    def run(self, im: Any) -> List[Dict[str, Any]]:
        import io
        from Foundation import NSData
        Vision = self.Vision
        buf = io.BytesIO()
        im.convert("RGB").save(buf, format="PNG")
        data = NSData.dataWithBytes_length_(buf.getvalue(), len(buf.getvalue()))
        handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        req.setUsesLanguageCorrection_(False)  # 关键：关闭语言纠错，防止专有名词/路号被改错
        try:
            req.setRecognitionLanguages_(self.langs)
        except Exception:  # noqa: BLE001
            pass
        ok, err = handler.performRequests_error_([req], None)
        if not ok:
            raise RuntimeError("Vision failed: %s" % err)
        w_img, h_img = im.size
        out: List[Dict[str, Any]] = []
        for obs in req.results() or []:
            cand = obs.topCandidates_(1)
            if not cand:
                continue
            text = str(cand[0].string())
            conf = float(cand[0].confidence())
            bb = obs.boundingBox()
            x, y, w, h = bb.origin.x, bb.origin.y, bb.size.width, bb.size.height
            out.append({
                "text": text,
                "conf": round(conf, 3),
                "box": [int(x * w_img), int((1 - y - h) * h_img), int((x + w) * w_img), int((1 - y) * h_img)],
            })
        return out


class RapidOCRBackend:
    name = "rapidocr"

    def __init__(self, langs: List[str]):
        from rapidocr_onnxruntime import RapidOCR
        self.ocr = RapidOCR()

    def run(self, im: Any) -> List[Dict[str, Any]]:
        import numpy as np
        res, _ = self.ocr(np.array(im.convert("RGB"))[:, :, ::-1])
        out: List[Dict[str, Any]] = []
        for box, text, conf in res or []:
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            out.append({
                "text": str(text),
                "conf": round(float(conf), 3),
                "box": [int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))],
            })
        return out


def get_backend(langs: List[str]) -> Any:
    if sys.platform == "darwin":
        try:
            return VisionOCR(langs)
        except Exception as e:  # noqa: BLE001
            print("Apple Vision 不可用 (%s)，回退 RapidOCR" % str(e)[:120], file=sys.stderr)
    try:
        return RapidOCRBackend(langs)
    except Exception as e:  # noqa: BLE001
        sys.exit("未找到可用 OCR 后端（请安装 rapidocr-onnxruntime）：%s" % e)


def recognize_multiscale(im: Any, be: Any, upscale: float, tiles: Tuple[int, int], min_conf: float) -> List[Dict[str, Any]]:
    from PIL import Image
    w_img, h_img = im.size
    found: List[Dict[str, Any]] = []

    def add(items: List[Dict[str, Any]], pass_name: str, ox: int = 0, oy: int = 0, scale: float = 1.0) -> None:
        for it in items:
            raw_txt = str(it.get("text") or "").strip()
            if it["conf"] < min_conf or not raw_txt:
                continue
            b = it["box"]
            box = [int(ox + b[0] / scale), int(oy + b[1] / scale), int(ox + b[2] / scale), int(oy + b[3] / scale)]
            cleaned, rules = ocr_clean.clean_text(raw_txt)
            new: Dict[str, Any] = {
                "text": cleaned,
                "raw_text": raw_txt,
                "ocr_rules": rules,
                "conf": it["conf"],
                "box": box,
                "pass": pass_name,
                "needs_verify": pass_name != "full" or bool(ocr_clean.detect_ocr_suspects(cleaned)),
            }
            for old in found:
                if _iou(old["box"], box) > 0.4:
                    if new["conf"] > old["conf"] + 0.05 or (len(new["text"]) > len(old["text"]) and new["conf"] >= old["conf"] - 0.1):
                        old.update(new)
                    break
            else:
                found.append(new)

    add(be.run(im), "full")
    if upscale and upscale > 1:
        big = im.resize((int(w_img * upscale), int(h_img * upscale)), Image.LANCZOS)
        add(be.run(big), "up", scale=upscale)
    r, c = tiles
    if r * c > 1:
        tw, th = w_img / c, h_img / r
        for i in range(r):
            for j in range(c):
                # 每块保留 10% 重叠，避免路牌文字在切边处被切断
                x0, y0 = max(0, int(j * tw - tw * 0.1)), max(0, int(i * th - th * 0.1))
                x1, y1 = min(w_img, int((j + 1) * tw + tw * 0.1)), min(h_img, int((i + 1) * th + th * 0.1))
                s = max(upscale or 1.0, 2.0)
                crop = im.crop((x0, y0, x1, y1)).resize((int((x1 - x0) * s), int((y1 - y0) * s)), Image.LANCZOS)
                add(be.run(crop), "tile", ox=x0, oy=y0, scale=s)
    found.sort(key=lambda t: -t["conf"])
    return found


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="三遍多尺度切片 OCR（源自 geo-sleuth MIT）")
    ap.add_argument("image")
    ap.add_argument("--langs", default="zh-Hans,zh-Hant,en")
    ap.add_argument("--upscale", type=float, default=2.0)
    ap.add_argument("--tiles", default="2x2")
    ap.add_argument("--min-conf", type=float, default=0.3)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--draw", type=Path, default=None)
    args = ap.parse_args(argv)

    from PIL import Image, ImageDraw
    im = Image.open(args.image)
    t0 = time.time()
    be = get_backend([x.strip() for x in args.langs.split(",") if x.strip()])
    r, c = (int(v) for v in args.tiles.lower().split("x"))
    found = recognize_multiscale(im, be, args.upscale, (r, c), args.min_conf)
    w_img, h_img = im.size
    print("%s: %d items, %.1fs (%dx%d)" % (be.name, len(found), time.time() - t0, w_img, h_img))
    for t in found:
        flag = " [待原图复核]" if t["needs_verify"] else ""
        print("  %.2f  %-4s  %s%s" % (t["conf"], t["pass"], t["text"], flag))
    if args.out:
        args.out.write_text(
            json.dumps({"image": args.image, "size": [w_img, h_img], "backend": be.name, "items": found}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    if args.draw:
        d = ImageDraw.Draw(im)
        for t in found:
            col = "lime" if t["pass"] == "full" else "yellow"
            d.rectangle(t["box"], outline=col, width=2)
        im.save(args.draw)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main())
