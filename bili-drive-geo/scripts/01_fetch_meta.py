#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""01_fetch_meta.py — 视频元数据、分 P 全局秒偏移与抽帧计划清单。

输入：
  --bvid BV1xxxxxxxxx          B 站 BV 号（在线时调用 yt-dlp 读取标题/分 P 时长）
  --video p1.mp4 p2.mp4        本地视频（按分 P 顺序；用 ffprobe 读时长）
  --parts  "1:0-2326,2:2327-3387"  显式分 P 全局起止秒（离线/无 ffprobe 时最可靠）
  --durations "2326,1061"      各分 P 时长（秒），与 --video 对应
  --offline-manifest           不访问网络/不调用 yt-dlp/ffprobe，仅生成清单（需 --durations 或 --parts）

输出（默认目录 <bvid>_output/）：
  meta.json        统一元数据：bvid / title / record_date / parts[{p,start_s,end_s,duration_s}] / part_offsets / crs / route_engine
  frame_plan.json  抽帧计划：每条含 part、part_t（分 P 本地秒）、global_t（合并全局秒）、bili_url（p=<n>&t=<sec>）与 ffmpeg 命令

示例：
  python 01_fetch_meta.py --bvid BV1tXypz3E76 --offline-manifest --durations 1531
  python 01_fetch_meta.py --bvid BV1ZJU8zDEkZ --video p1.mp4 p2.mp4 --parts "1:0-2326,2:2327-3387"
  python 01_fetch_meta.py --video a.mp4 b.mp4 --durations 2326,1061 --interval 15 --dense-range 1844-2004
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def which(cmd: str) -> Optional[str]:
    return shutil.which(cmd)


def run_json(cmd: List[str], timeout: int = 90) -> Tuple[Optional[Any], str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        return None, str(e)
    if p.returncode != 0:
        return None, (p.stderr or p.stdout or "").strip()[:400]
    try:
        return json.loads(p.stdout), ""
    except Exception as e:  # noqa: BLE001
        return None, "JSON 解析失败: %s" % e


def ffprobe_duration(path: Path, ffprobe: str = "ffprobe") -> Optional[float]:
    exe = which(ffprobe)
    if not exe:
        return None
    try:
        p = subprocess.run(
            [exe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=60,
        )
        if p.returncode != 0:
            return None
        return float(p.stdout.strip())
    except Exception:  # noqa: BLE001
        return None


def ytdlp_meta(bvid: str, ytdlp: str = "yt-dlp") -> Tuple[Optional[Dict[str, Any]], str]:
    exe = which(ytdlp)
    if not exe:
        return None, "未找到 yt-dlp（可 pip install yt-dlp，或改用 --video / --offline-manifest）"
    url = "https://www.bilibili.com/video/%s" % bvid
    data, err = run_json([exe, "--dump-single-json", "--no-warnings", "--skip-download", url], timeout=120)
    if data is None:
        return None, "yt-dlp 调用失败：%s" % err
    info: Dict[str, Any] = {"title": data.get("title") or bvid, "upload_date": data.get("upload_date"), "parts": []}
    entries = data.get("entries")
    if entries:
        for i, e in enumerate(entries, 1):
            dur = e.get("duration")
            info["parts"].append({"p": int(e.get("page") or i), "title": e.get("title") or "P%d" % i,
                                  "duration_s": float(dur) if dur else None})
    else:
        dur = data.get("duration")
        info["parts"].append({"p": 1, "title": data.get("title") or bvid,
                              "duration_s": float(dur) if dur else None})
    return info, ""


def parse_parts_arg(spec: str) -> List[Dict[str, Any]]:
    """解析 '1:0-2326,2:2327-3387' -> [{p,start_s,end_s,duration_s}]"""
    parts: List[Dict[str, Any]] = []
    for item in [x.strip() for x in spec.split(",") if x.strip()]:
        m = re.fullmatch(r"(?:p?)?(\d+)\s*:\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)", item, flags=re.I)
        if not m:
            raise ValueError("--parts 格式错误：%r（应形如 1:0-2326,2:2327-3387）" % item)
        p = int(m.group(1))
        st = float(m.group(2))
        en = float(m.group(3))
        if en < st:
            raise ValueError("--parts 区间终点小于起点：%r" % item)
        parts.append({"p": p, "start_s": st, "end_s": en, "duration_s": en - st + 1})
    parts.sort(key=lambda x: x["p"])
    return parts


def parse_durations(spec: str) -> List[float]:
    out = []
    for x in [t.strip() for t in spec.split(",") if t.strip()]:
        out.append(float(x))
    if not out or any(d <= 0 for d in out):
        raise ValueError("--durations 需为逗号分隔的正数秒：%r" % spec)
    return out


def build_parts_from_durations(durs: Sequence[float], videos: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    parts: List[Dict[str, Any]] = []
    cur = 0.0
    for i, d in enumerate(durs, 1):
        start = cur
        end = cur + d - 1
        part: Dict[str, Any] = {"p": i, "start_s": start, "end_s": end, "duration_s": d}
        if videos and i - 1 < len(videos):
            part["video"] = str(videos[i - 1])
        parts.append(part)
        cur = end + 1
    return parts


def mmss(sec: float) -> str:
    s = int(round(sec))
    return "%02d:%02d" % (s // 60, s % 60)


def bili_url(bvid: str, p: int, part_t: float) -> str:
    if not bvid:
        return ""
    return "https://www.bilibili.com/video/%s?p=%d&t=%d" % (bvid, p, int(max(0, round(part_t))))


def parse_range(spec: str) -> Optional[Tuple[float, float]]:
    if not spec:
        return None
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*", spec)
    if not m:
        raise ValueError("--dense-range 格式错误：%r（应形如 1844-2004）" % spec)
    a, b = float(m.group(1)), float(m.group(2))
    return (min(a, b), max(a, b))


# ---------------------------------------------------------------------------
# 抽帧计划
# ---------------------------------------------------------------------------
def build_frame_plan(parts: List[Dict[str, Any]], bvid: str, interval: float, dense_interval: float,
                     dense_range: Optional[Tuple[float, float]], frames_subdir: str = "frames") -> List[Dict[str, Any]]:
    plan: List[Dict[str, Any]] = []
    seen: set = set()
    for part in parts:
        p = part["p"]
        start, end = part["start_s"], part["end_s"]
        video = part.get("video") or ("<part%d_video>" % p)
        times: List[float] = []
        t = start
        while t <= end + 1e-6:
            times.append(round(t, 2))
            t += interval
        if end not in times:
            times.append(round(end, 2))
        if dense_range:
            d0, d1 = max(start, dense_range[0]), min(end, dense_range[1])
            if d0 <= d1:
                t = d0
                while t <= d1 + 1e-6:
                    times.append(round(t, 2))
                    t += dense_interval
        for g in sorted(set(times)):
            key = round(g, 2)
            if key in seen:
                continue
            seen.add(key)
            part_t = round(g - start, 2)
            fname = "%s/frame_p%d_%07.2fs.jpg" % (frames_subdir, p, part_t)
            plan.append({
                "part": p,
                "p": p,
                "part_t": part_t,
                "global_t": key,
                "bvid": bvid,
                "bili_url": bili_url(bvid, p, part_t),
                "file": fname,
                "cmd": "ffmpeg -y -loglevel error -ss %.2f -i %s -frames:v 1 -q:v 2 %s" % (part_t, video, fname),
                "dense": bool(dense_range and dense_range[0] <= g <= dense_range[1]),
            })
    plan.sort(key=lambda x: (x["global_t"], x["p"]))
    return plan


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="B 站行车视频元数据与抽帧计划（meta.json + frame_plan.json）")
    ap.add_argument("--bvid", default="", help="B 站 BV 号，例如 BV1tXypz3E76")
    ap.add_argument("--video", nargs="*", default=[], help="本地视频路径（按分 P 顺序）")
    ap.add_argument("--parts", default="", help="显式分 P 全局起止秒：'1:0-2326,2:2327-3387'")
    ap.add_argument("--durations", default="", help="各分 P 时长（秒），逗号分隔")
    ap.add_argument("--interval", type=float, default=15.0, help="常规抽帧间隔（秒，默认 15）")
    ap.add_argument("--dense-interval", type=float, default=4.0, help="复杂路段加密间隔（秒，默认 4）")
    ap.add_argument("--dense-range", default="", help="加密的全局秒区间，例如 1844-2004")
    ap.add_argument("--title", default="", help="标题（离线模式可手动指定）")
    ap.add_argument("--record-date", default="", help="拍摄日期 YYYY-MM-DD（可选）")
    ap.add_argument("--outdir", type=Path, default=None, help="输出目录（默认 <bvid>_output/）")
    ap.add_argument("--offline-manifest", action="store_true", help="离线清单模式：不访问网络、不调用 yt-dlp/ffprobe")
    ap.add_argument("--yt-dlp", default="yt-dlp", help="yt-dlp 可执行文件（默认 yt-dlp）")
    ap.add_argument("--ffprobe", default="ffprobe", help="ffprobe 可执行文件（默认 ffprobe）")
    ap.add_argument("--frames-subdir", default="frames", help="抽帧输出子目录名（写入命令，不实际执行）")
    args = ap.parse_args(argv)

    notes: List[str] = []
    bvid = args.bvid.strip()
    outdir = args.outdir or Path("%s_output" % (bvid or "drive"))
    outdir.mkdir(parents=True, exist_ok=True)

    title = args.title
    record_date = args.record_date
    parts: List[Dict[str, Any]] = []
    source = "offline-manifest"

    # 1) 分 P 结构
    if args.parts:
        parts = parse_parts_arg(args.parts)
        source = "parts-arg"
    elif args.video and not args.offline_manifest:
        durs = parse_durations(args.durations) if args.durations else []
        if not durs:
            for v in args.video:
                d = ffprobe_duration(Path(v), args.ffprobe)
                if d is None:
                    notes.append("ffprobe 无法读取 %s 的时长；请改用 --durations 或 --parts" % v)
                else:
                    durs.append(round(d))
        if len(durs) == len(args.video):
            parts = build_parts_from_durations(durs, args.video)
            source = "local+ffprobe" if not args.durations else "local+durations"
        else:
            notes.append("视频数与时长数不一致（%d vs %d），尝试按 --durations 建单 P 序列" % (len(args.video), len(durs)))
            if durs:
                parts = build_parts_from_durations(durs, args.video)
                source = "local+durations"
    elif args.durations:
        parts = build_parts_from_durations(parse_durations(args.durations), args.video)
        source = "offline-manifest"
    elif bvid and not args.offline_manifest:
        info, err = ytdlp_meta(bvid, args.yt_dlp)
        if info is None:
            print("ERROR: %s" % err, file=sys.stderr)
            print("提示：离线环境请加 --offline-manifest --durations <秒,...>（或 --parts 1:0-2326,2:2327-3387）", file=sys.stderr)
            return 2
        title = title or info["title"]
        record_date = record_date or (info.get("upload_date") and
                                      "%s-%s-%s" % (info["upload_date"][:4], info["upload_date"][4:6], info["upload_date"][6:8]) or "")
        durs = [p["duration_s"] for p in info["parts"]]
        if any(d is None for d in durs):
            print("ERROR: yt-dlp 未返回分 P 时长，请改用 --parts 或 --durations", file=sys.stderr)
            return 2
        parts = build_parts_from_durations(durs)
        source = "yt-dlp"
    else:
        print("ERROR: 需要 --bvid / --video / --durations / --parts 之一；离线请加 --offline-manifest 并给 --durations 或 --parts", file=sys.stderr)
        return 2

    if not parts:
        print("ERROR: 未能确定分 P 结构", file=sys.stderr)
        return 2

    # 2) 偏移与总时长
    part_offsets = [int(round(p["start_s"])) for p in parts]
    total_dur = int(round(parts[-1]["end_s"]))
    for p in parts:
        p["duration_s"] = round(p["duration_s"], 2)
        p["start_s"] = round(p["start_s"], 2)
        p["end_s"] = round(p["end_s"], 2)

    # 3) 抽帧计划
    dense_range = parse_range(args.dense_range)
    plan = build_frame_plan(parts, bvid, args.interval, args.dense_interval, dense_range, args.frames_subdir)

    meta: Dict[str, Any] = {
        "bvid": bvid,
        "title": title or (bvid or "drive"),
        "record_date": record_date,
        "parts": parts,
        "part_offsets": part_offsets,
        "dur": total_dur,
        "crs": "EPSG:4326",
        "route_engine": "",
        "frame_interval_s": args.interval,
        "dense_interval_s": args.dense_interval,
        "dense_range": list(dense_range) if dense_range else [],
        "source": source,
        "frame_plan_file": "frame_plan.json",
        "notes": notes,
    }
    (outdir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (outdir / "frame_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")

    print("meta.json  -> %s" % (outdir / "meta.json"))
    print("frame_plan -> %s (%d 帧)" % (outdir / "frame_plan.json", len(plan)))
    print("  bvid=%s  title=%s  parts=%d  total_dur=%ss  source=%s" % (bvid or "-", meta["title"], len(parts), total_dur, source))
    for p in parts:
        print("  Part%d: 全局 %s–%s (%ss, %d 帧)" % (
            p["p"], mmss(p["start_s"]), mmss(p["end_s"]), int(p["duration_s"]),
            sum(1 for x in plan if x["part"] == p["p"])))
    if notes:
        for n in notes:
            print("  NOTE: %s" % n)
    print("下一步：按 frame_plan.json 抽帧并做视觉地标识别（见 references/landmark_rules.md）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
