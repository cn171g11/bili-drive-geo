#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bili_download.py — 下载 B 站视频流（DASH/MP4，仅标准库），用于离线抽帧与 HUD OCR。

解决的问题：
  - yt-dlp 在部分网络环境访问 B 站返回 412；本脚本直接调用 B 站 Web API 并携带完整浏览器请求头 + buvid3 cookie。
  - playurl 加 try_look=1&fourk=1&fnval=4048 才能取到 1080p 及以上 DASH 流；默认优先 AVC（H.264，兼容性最好）1080p。

用法：
  python bili_download.py --bvid BV18fnZzDEJG --list
  python bili_download.py --bvid BV18fnZzDEJG --qn 80 --codec avc --out /tmp/BV18fnZzDEJG_1080p.m4s
  python bili_download.py --bvid BV18fnZzDEJG --audio --outdir /tmp/bili_dl   # 同时下载音频 m4a
  python bili_download.py --selftest
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Referer": "https://www.bilibili.com/",
    "Origin": "https://www.bilibili.com",
}

QN_LABEL = {
    127: "8K", 126: "杜比视界", 125: "HDR", 120: "4K", 116: "1080P60", 80: "1080P", 74: "720P60",
    64: "720P", 32: "480P", 16: "360P", 6: "240P",
}
CODEC_ID = {"avc": 7, "hevc": 12, "av1": 13}


def _get_json(url: str, cookie: str = "", timeout: int = 20) -> Tuple[Optional[Any], str]:
    headers = dict(HEADERS)
    if cookie:
        headers["Cookie"] = cookie
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace")), ""
    except Exception as e:  # noqa: BLE001
        return None, str(e)


def get_buvid3(timeout: int = 15) -> str:
    j, _ = _get_json("https://api.bilibili.com/x/frontend/finger/spi", timeout=timeout)
    if isinstance(j, dict) and isinstance(j.get("data"), dict):
        return str(j["data"].get("b_3") or "")
    return ""


def pick_stream(videos: Sequence[Dict[str, Any]], qn: int = 80, codec: str = "avc") -> Optional[Dict[str, Any]]:
    """从 DASH video 列表选流：先按 codec 优先级过滤，再按清晰度 ≤ qn 取最高，带宽最大者优先。"""
    if not videos:
        return None
    order = []
    if codec == "any":
        order = [CODEC_ID["avc"], CODEC_ID["hevc"], CODEC_ID["av1"]]
    else:
        order = [CODEC_ID.get(codec, 7), CODEC_ID["avc"], CODEC_ID["hevc"], CODEC_ID["av1"]]
    for cid in order:
        pool = [v for v in videos if int(v.get("codecid", 0)) == cid]
        if not pool and codec == "any":
            pool = list(videos)
        if not pool:
            continue
        le = [v for v in pool if int(v.get("id", 0)) <= qn]
        if le:
            le.sort(key=lambda v: (int(v.get("id", 0)), int(v.get("bandwidth", 0))), reverse=True)
            return le[0]
        # 没有 ≤ qn 的流：取最低清晰度（最接近请求 qn），同清晰度取带宽最大
        pool.sort(key=lambda v: (int(v.get("id", 0)), -int(v.get("bandwidth", 0))))
        return pool[0]
    return None


def pick_audio(audios: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not audios:
        return None
    return sorted(audios, key=lambda a: int(a.get("bandwidth", 0)), reverse=True)[0]


def fetch_info(bvid: str, part: int = 1, cookie: str = "") -> Tuple[Optional[Dict[str, Any]], str]:
    if not cookie:
        b3 = get_buvid3()
        cookie = ("buvid3=%s" % b3) if b3 else ""
    j, err = _get_json("https://api.bilibili.com/x/web-interface/view?bvid=%s" % bvid, cookie=cookie, timeout=20)
    if not isinstance(j, dict) or j.get("code") != 0 or not j.get("data"):
        return None, "view API 失败：%s" % (err or (j or {}).get("message") or "unknown（可能触发风控，可加 --cookie 'SESSDATA=...; buvid3=...'）")
    d = j["data"]
    pages = d.get("pages") or [{"page": 1, "cid": d.get("cid"), "part": d.get("title"), "duration": d.get("duration")}]
    pg = next((p for p in pages if int(p.get("page", 1)) == int(part)), None)
    if pg is None:
        return None, "未找到分 P %d（共 %d P）" % (part, len(pages))
    return {"bvid": bvid, "cid": pg.get("cid"), "title": d.get("title"), "part_title": pg.get("part"),
            "duration": pg.get("duration"), "pages": len(pages), "cookie": cookie}, ""


def fetch_playurl(bvid: str, cid: Any, qn: int = 80, cookie: str = "") -> Tuple[Optional[Dict[str, Any]], str]:
    url = ("https://api.bilibili.com/x/player/playurl?bvid=%s&cid=%s&qn=%d&fnver=0&fnval=4048&fourk=1&try_look=1"
           % (bvid, cid, qn))
    j, err = _get_json(url, cookie=cookie, timeout=25)
    if not isinstance(j, dict) or j.get("code") != 0 or not j.get("data"):
        return None, "playurl API 失败：%s" % (err or (j or {}).get("message") or "unknown")
    return j["data"], ""


def download(url: str, out: Path, cookie: str = "", referer: str = "https://www.bilibili.com/", chunk: int = 1 << 20) -> int:
    headers = dict(HEADERS)
    headers["Referer"] = referer
    headers["Accept"] = "*/*"
    if cookie:
        headers["Cookie"] = cookie
    req = urllib.request.Request(url, headers=headers)
    out.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with urllib.request.urlopen(req, timeout=60) as resp, open(out, "wb") as f:
        clen = resp.headers.get("Content-Length")
        while True:
            buf = resp.read(chunk)
            if not buf:
                break
            f.write(buf)
            total += len(buf)
            if clen:
                sys.stdout.write("\r  %s: %.1f / %.1f MB" % (out.name, total / 1048576.0, int(clen) / 1048576.0))
            else:
                sys.stdout.write("\r  %s: %.1f MB" % (out.name, total / 1048576.0))
            sys.stdout.flush()
    sys.stdout.write("\n")
    return total


def selftest() -> int:
    videos = [
        {"id": 80, "codecid": 7, "codecs": "avc1", "width": 1920, "height": 1080, "bandwidth": 3000000},
        {"id": 80, "codecid": 12, "codecs": "hev1", "width": 1920, "height": 1080, "bandwidth": 2800000},
        {"id": 116, "codecid": 7, "codecs": "avc1", "width": 1920, "height": 1080, "bandwidth": 6000000},
        {"id": 64, "codecid": 7, "codecs": "avc1", "width": 1280, "height": 720, "bandwidth": 1500000},
    ]
    assert pick_stream(videos, 80, "avc")["bandwidth"] == 3000000
    assert pick_stream(videos, 80, "hevc")["codecid"] == 12
    assert pick_stream(videos, 120, "avc")["id"] == 116
    assert pick_stream(videos, 32, "avc")["id"] == 64
    assert pick_stream(videos, 80, "any")["codecid"] == 7
    assert pick_audio([{"bandwidth": 64000}, {"bandwidth": 192000}])["bandwidth"] == 192000
    print("bili_download selftest OK")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="下载 B 站视频流（DASH/MP4，仅标准库；抗 412，1080p AVC 优先）")
    ap.add_argument("--bvid", default="", help="BV 号")
    ap.add_argument("--part", type=int, default=1, help="分 P（默认 1）")
    ap.add_argument("--qn", type=int, default=80, help="目标清晰度 id（80=1080P, 64=720P, 32=480P, 16=360P；默认 80）")
    ap.add_argument("--codec", choices=["avc", "hevc", "av1", "any"], default="avc", help="编码偏好（默认 avc）")
    ap.add_argument("--out", type=Path, default=None, help="输出视频文件（默认 /tmp/<bvid>_<qn>p.m4s）")
    ap.add_argument("--audio", action="store_true", help="同时下载音频（保存为 <out 去扩展>_audio.m4a）")
    ap.add_argument("--list", action="store_true", help="仅列出可用流，不下载")
    ap.add_argument("--cookie", default="", help="可选 Cookie（如 'SESSDATA=...; buvid3=...'）")
    ap.add_argument("--selftest", action="store_true", help="离线自检选流逻辑")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.bvid:
        ap.error("需要 --bvid")

    info, err = fetch_info(args.bvid, args.part, args.cookie)
    if info is None:
        print("ERROR: %s" % err, file=sys.stderr)
        return 2
    data, err = fetch_playurl(args.bvid, info["cid"], args.qn, info["cookie"])
    if data is None:
        print("ERROR: %s" % err, file=sys.stderr)
        return 3
    dash = data.get("dash") or {}
    videos = dash.get("video") or []
    audios = dash.get("audio") or []
    if args.list or not videos:
        print("视频：%s（P%d %s，时长 %ss，cid=%s）" % (info["title"], args.part, info.get("part_title"), info.get("duration"), info["cid"]))
        if videos:
            for v in sorted(videos, key=lambda x: (int(x.get("id", 0)), int(x.get("bandwidth", 0))), reverse=True):
                print("  video id=%-3d %-8s codecid=%-2d %-10s %sx%s fps=%s bw=%.2f Mbps" % (
                    int(v.get("id", 0)), QN_LABEL.get(int(v.get("id", 0)), "?"), int(v.get("codecid", 0)),
                    str(v.get("codecs", "")), v.get("width"), v.get("height"), v.get("frameRate", "?"),
                    int(v.get("bandwidth", 0)) / 1e6))
            for a in audios:
                print("  audio id=%-3d %s bw=%.1f kbps" % (int(a.get("id", 0)), a.get("codecs", ""), int(a.get("bandwidth", 0)) / 1e3))
        else:
            print("  （无 DASH 流，回退 durl；可用清晰度：%s）" % [QN_LABEL.get(int(x), x) for x in (data.get("accept_quality") or [])])
        if args.list:
            return 0

    referer = "https://www.bilibili.com/video/%s" % args.bvid
    out = args.out or Path("/tmp/%s_%s.m4s" % (args.bvid, QN_LABEL.get(args.qn, str(args.qn)).lower().replace("60", "")))
    if videos:
        v = pick_stream(videos, args.qn, args.codec)
        if not v:
            print("ERROR: 未找到可用视频流", file=sys.stderr)
            return 4
        print("选择视频流：id=%s(%s) codecid=%s %sx%s bw=%.2f Mbps" % (
            v.get("id"), QN_LABEL.get(int(v.get("id", 0)), "?"), v.get("codecid"),
            v.get("width"), v.get("height"), int(v.get("bandwidth", 0)) / 1e6))
        n = download(v["baseUrl"], out, info["cookie"], referer)
        print("视频已保存：%s（%.1f MB）" % (out, n / 1048576.0))
        if args.audio:
            a = pick_audio(audios)
            if a:
                aout = out.with_name(out.stem + "_audio.m4a")
                na = download(a["baseUrl"], aout, info["cookie"], referer)
                print("音频已保存：%s（%.1f MB）" % (aout, na / 1048576.0))
        return 0
    # 回退：durl 渐进流
    durl = data.get("durl") or []
    if not durl:
        print("ERROR: playurl 未返回可下载地址", file=sys.stderr)
        return 4
    n = download(durl[0]["url"], out, info["cookie"], referer)
    print("渐进流已保存：%s（%.1f MB）" % (out, n / 1048576.0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
