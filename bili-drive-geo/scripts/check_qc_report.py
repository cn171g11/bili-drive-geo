#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查 qc_report.md 中的速度尖峰统计及告警是否与 dataset.json 一致。

用法：
  python scripts/check_qc_report.py --dataset <bvid>_output/dataset.json \
      --report <bvid>_output/qc_report.md
  python scripts/check_qc_report.py --selftest
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence


SPEED_LINE = re.compile(
    r"^- 速度尖峰：(?P<count>\d+) 个（clamp-mode=(?P<mode>warn|clip|smooth)；处理前 "
    r"(?P<before>\d+) 个，调整窗口 (?P<adjustments>\d+) 个）$"
)
NUMBER = r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?"
LIMIT_LINE = re.compile(rf"^- 最高 {NUMBER} km/h，平均 {NUMBER} km/h，阈值 (?P<limit>{NUMBER}) km/h$")
SPIKE_WARNING = "速度尖峰告警："
RESIDUAL_WARNING = "速度尖峰处理后仍残留："
PROCESS_WARNING = "速度尖峰处理异常："
SPIKE_WARNING_PATTERN = re.compile(
    rf"^速度尖峰告警：(?P<count>\d+) 个速度尖峰超过 (?P<limit>{NUMBER}) km/h 阈值"
    r"（clamp-mode=warn，未修正轨迹）；"
)
RESIDUAL_WARNING_PATTERN = re.compile(
    rf"^速度尖峰处理后仍残留：(?P<count>\d+) 个尖峰超过 (?P<limit>{NUMBER}) km/h 阈值"
    r"（clamp-mode=(?P<mode>clip|smooth)，已调整窗口 (?P<adjustments>\d+) 个）；"
)
PROCESS_WARNING_PATTERN = re.compile(
    r"^速度尖峰处理异常：(?P<mode>clip|smooth) 模式检测到 (?P<count>\d+) 个处理前尖峰，"
    r"但未记录速度调整窗口。$"
)


def validate(qc: Dict[str, Any], report: str) -> List[str]:
    errors: List[str] = []
    mode = qc.get("clamp_mode")
    count = qc.get("speed_spike_count")
    before = qc.get("speed_spikes_before_clamp")
    limit = qc.get("speed_limit_kmh")
    adjustments = qc.get("speed_adjustments")
    qc_warnings = qc.get("warnings")
    if (mode not in ("warn", "clip", "smooth") or type(count) is not int or count < 0
            or type(before) is not int or before < 0 or type(limit) not in (int, float)
            or not 0 < limit <= sys.float_info.max or not isinstance(adjustments, list)
            or not isinstance(qc_warnings, list) or not all(isinstance(w, str) for w in qc_warnings)):
        return ["dataset.qc 的速度质检字段缺失或格式无效。"]
    adjustment_count = len(adjustments)

    lines = report.splitlines()
    speed_rows = [m for line in lines if (m := SPEED_LINE.fullmatch(line))]
    limit_rows = [m for line in lines if (m := LIMIT_LINE.fullmatch(line))]
    if len(speed_rows) != 1:
        return ["报告必须且只能有一行可解析的速度尖峰摘要。"]
    if len(limit_rows) != 1:
        errors.append("报告必须且只能有一行可解析的速度阈值摘要。")

    row = speed_rows[0]
    if int(row["count"]) != count:
        errors.append("报告速度尖峰数与 dataset.qc.speed_spike_count 不一致。")
    if row["mode"] != mode:
        errors.append("报告 clamp-mode 与 dataset.qc.clamp_mode 不一致。")
    if int(row["before"]) != before:
        errors.append("报告处理前尖峰数与 dataset.qc.speed_spikes_before_clamp 不一致。")
    if int(row["adjustments"]) != adjustment_count:
        errors.append("报告调整窗口数与 dataset.qc.speed_adjustments 不一致。")
    if limit_rows and float(limit_rows[0]["limit"]) != limit:
        errors.append("报告速度阈值与 dataset.qc.speed_limit_kmh 不一致。")

    heading = "## 警告 / 待复核"
    if lines.count(heading) != 1:
        return errors + ["报告必须有且仅有一个“警告 / 待复核”部分。"]
    warning_lines = []
    for line in lines[lines.index(heading) + 1:]:
        if line.startswith("## "):
            break
        if line.startswith("- "):
            warning_lines.append(line[2:])
    # 缺失 OSM 节点由独立字段提供，在常规告警之后显示。
    missing = qc.get("missing_osm_nodes")
    if isinstance(missing, list) and missing:
        osm_summary = "缺失 OSM 节点 %d 个（需按高德→百度→腾讯→官方资料回退核验）：" % len(missing)
        if warning_lines and warning_lines[-1] == osm_summary:
            warning_lines.pop()
    if "无" in warning_lines and (warning_lines != ["无"] or qc_warnings):
        errors.append("警告摘要写“无”，但报告或 dataset.qc.warnings 中存在告警。")
    if warning_lines != (qc_warnings or ["无"]):
        errors.append("报告警告清单必须与 dataset.qc.warnings 完全一致（缺失 OSM 节点另列）。")

    spike_warnings = [line for line in warning_lines if line.startswith(SPIKE_WARNING)]
    residual_warnings = [line for line in warning_lines if line.startswith(RESIDUAL_WARNING)]
    process_warnings = [line for line in warning_lines if line.startswith(PROCESS_WARNING)]
    if mode == "warn" and count > 0:
        if len(spike_warnings) != 1:
            errors.append("warn 模式有速度尖峰时必须显式报告一条速度尖峰告警。")
        else:
            match = SPIKE_WARNING_PATTERN.match(spike_warnings[0])
            if not match or int(match["count"]) != count or float(match["limit"]) != limit:
                errors.append("速度尖峰告警未准确列出尖峰数、阈值和 warn 模式。")
    elif spike_warnings:
        errors.append("仅在 warn 模式且有速度尖峰时才应列出 warn 模式尖峰告警。")
    if mode in ("clip", "smooth") and count > 0:
        if len(residual_warnings) != 1:
            errors.append("clip/smooth 模式仍有速度尖峰时必须显式说明残留尖峰。")
        else:
            match = RESIDUAL_WARNING_PATTERN.match(residual_warnings[0])
            if (not match or int(match["count"]) != count or match["mode"] != mode
                    or int(match["adjustments"]) != adjustment_count or float(match["limit"]) != limit):
                errors.append("残留尖峰告警未准确列出数量、阈值、处理模式和调整窗口数。")
    elif residual_warnings:
        errors.append("没有残留速度尖峰时不应保留处理后残留告警。")
    if mode in ("clip", "smooth") and before > 0 and not adjustment_count:
        if len(process_warnings) != 1:
            errors.append("检测到处理前尖峰却没有调整窗口时，必须说明处理异常。")
        else:
            match = PROCESS_WARNING_PATTERN.fullmatch(process_warnings[0])
            if not match or match["mode"] != mode or int(match["count"]) != before:
                errors.append("尖峰处理异常告警未准确列出处理模式和处理前尖峰数。")
    elif process_warnings:
        errors.append("存在调整窗口或无处理前尖峰时不应保留“未记录调整”的处理异常告警。")
    return errors


def selftest() -> int:
    base = {
        "clamp_mode": "warn",
        "speed_spike_count": 2,
        "speed_spikes_before_clamp": 2,
        "speed_limit_kmh": 90.0,
        "speed_adjustments": [],
        "warnings": ["速度尖峰告警：2 个速度尖峰超过 90 km/h 阈值（clamp-mode=warn，未修正轨迹）；请复核。"],
    }
    report = "\n".join([
        "- 最高 91.0 km/h，平均 40.0 km/h，阈值 90 km/h",
        "- 速度尖峰：2 个（clamp-mode=warn；处理前 2 个，调整窗口 0 个）",
        "## 警告 / 待复核",
        "- " + base["warnings"][0],
    ])
    assert not validate(base, report)
    assert validate({**base, "warnings": []}, report)
    assert validate(base, report.replace("速度尖峰：2 个", "速度尖峰：1 个"))
    assert validate(base, report.replace("阈值 90 km/h", "阈值 91 km/h"))
    assert validate(base, report.replace("阈值 90 km/h", "阈值 .. km/h"))
    fractional_warning = base["warnings"][0].replace("90 km/h", "90.55 km/h")
    fractional = {**base, "speed_limit_kmh": 90.55, "warnings": [fractional_warning]}
    fractional_report = report.replace("阈值 90 km/h", "阈值 90.55 km/h").replace(
        base["warnings"][0], fractional_warning)
    assert not validate(fractional, fractional_report)
    assert validate(base, report.replace("- " + base["warnings"][0], "- 无"))
    residual_warning = "速度尖峰处理后仍残留：1 个尖峰超过 90 km/h 阈值（clamp-mode=clip，已调整窗口 1 个）；需复核残留区间。"
    clipped = {**base, "clamp_mode": "clip", "speed_spike_count": 1, "speed_spikes_before_clamp": 2,
               "speed_adjustments": [{"t0": 1, "t1": 2}], "warnings": [residual_warning]}
    clipped_report = report.replace("- " + base["warnings"][0], "- " + residual_warning)
    clipped_report = clipped_report.replace("速度尖峰：2 个", "速度尖峰：1 个")
    clipped_report = clipped_report.replace("clamp-mode=warn", "clamp-mode=clip")
    clipped_report = clipped_report.replace("调整窗口 0 个", "调整窗口 1 个")
    assert not validate(clipped, clipped_report)
    assert validate({**clipped, "warnings": []}, clipped_report)
    assert validate({**clipped, "speed_spike_count": 0, "warnings": []}, clipped_report)
    smooth_warning = residual_warning.replace("clip", "smooth")
    smooth = {**clipped, "clamp_mode": "smooth", "warnings": [smooth_warning]}
    smooth_report = clipped_report.replace(residual_warning, smooth_warning).replace("clamp-mode=clip", "clamp-mode=smooth")
    assert not validate(smooth, smooth_report)
    no_adjustment_warning = "速度尖峰处理异常：clip 模式检测到 2 个处理前尖峰，但未记录速度调整窗口。"
    no_adjustment = {**clipped, "speed_spikes_before_clamp": 2, "speed_adjustments": [],
                     "warnings": [residual_warning.replace("已调整窗口 1 个", "已调整窗口 0 个"), no_adjustment_warning]}
    no_adjustment_report = clipped_report.replace("调整窗口 1 个", "调整窗口 0 个")
    no_adjustment_report = no_adjustment_report.replace(residual_warning, no_adjustment["warnings"][0])
    no_adjustment_report += "\n- " + no_adjustment_warning
    assert not validate(no_adjustment, no_adjustment_report)
    smooth_no_adjustment = {
        **no_adjustment,
        "clamp_mode": "smooth",
        "warnings": [w.replace("clip", "smooth") for w in no_adjustment["warnings"]],
    }
    smooth_no_adjustment_report = no_adjustment_report.replace("clip", "smooth")
    assert not validate(smooth_no_adjustment, smooth_no_adjustment_report)
    assert validate({**smooth_no_adjustment, "warnings": smooth_no_adjustment["warnings"][:-1]},
                    smooth_no_adjustment_report.rsplit("\n", 1)[0])
    assert validate(base, report + "\n- 未登记的额外告警。")
    extra = {**base, "warnings": base["warnings"] + ["额外告警。"]}
    assert not validate(extra, report + "\n- 额外告警。")
    missing = {**base, "missing_osm_nodes": [{}]}
    with_osm = report + "\n- 缺失 OSM 节点 1 个（需按高德→百度→腾讯→官方资料回退核验）：\n  - 示例节点"
    assert not validate(missing, with_osm)
    assert validate(missing, with_osm + "\n- 未登记的额外告警。")
    incorrect_warning = base["warnings"][0].replace("2 个", "12 个")
    assert validate({**base, "warnings": [incorrect_warning]}, report.replace(base["warnings"][0], incorrect_warning))
    print("check_qc_report selftest OK (告警清单完全匹配、warn数值/阈值、clip/smooth残留及未调整告警)")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="检查速度尖峰 QC 数据与报告摘要一致性")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--selftest", action="store_true")
    group.add_argument("--dataset", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.report is None:
        parser.error("使用 --dataset 时必须同时提供 --report")
    try:
        dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
        report = args.report.read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        print("ERROR: 无法读取输入：%s" % exc, file=sys.stderr)
        return 2
    qc = dataset.get("qc") if isinstance(dataset, dict) else None
    if not isinstance(qc, dict):
        print("ERROR: dataset 缺少 qc 对象", file=sys.stderr)
        return 2
    errors = validate(qc, report)
    if errors:
        for error in errors:
            print("FAIL: " + error, file=sys.stderr)
        return 1
    print("QC 报告一致性通过：spikes=%d，threshold=%s km/h，mode=%s。" % (
        qc["speed_spike_count"], qc["speed_limit_kmh"], qc["clamp_mode"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
