# bili-drive-geo

把 B 站行车记录仪 / 实拍驾驶视频（支持多分 P 合并）复原为**逐秒地理信息数据集**与**单文件离线 HTML 查看器**的 Agent Skill。

- 多模态识别（路牌、地标、分 P 接缝、起终点）与多源核验由 Agent 完成；
- 几何拼接、坐标转换、插值求解、质检、GIS 导出与 HTML 注入由 `bili-drive-geo/scripts/` 下确定性 Python 脚本完成。

## 仓库结构

```
.
├── bili-drive-geo/                  # Skill 本体（安装 / 使用时复制这个目录）
│   ├── SKILL.md                     # 入口：原则、输入输出契约、7 步 SOP、质量门禁
│   ├── THIRD_PARTY_NOTICES.md       # 第三方许可声明
│   ├── assets/                      # viewer 模板与全国车牌 / 区号 / 行政区划数据
│   ├── references/                  # schema、地标规则、QA 清单
│   └── scripts/                     # 求解、导出与质检脚本
├── BV1ZJU8zDEkZ_output/             # 示例输出（对应 B 站视频 BV1ZJU8zDEkZ）
├── LICENSE
└── README.md
```

## 安装与使用

把 `bili-drive-geo/` 整个目录放进所用 Agent 的 skills 目录即可（目录名保持 `bili-drive-geo`，入口为 `SKILL.md`）。

触发场景示例：给出行车视频的 BV 号（或本地视频），要求「行车视频 / 驾驶 POV / 高速全程 / 路线轨迹复原 / 逐秒定位 / 地理信息数据集 / 离线路线 HTML」等。完整流程见 [bili-drive-geo/SKILL.md](bili-drive-geo/SKILL.md)。

### 运行环境

- Python 3.9+；核心流程（`01`–`05`、`coord_transform`、`ocr_clean`、`cn_*`、`streetview_links`、`track_align`）仅用标准库。
- 可选脚本：`visual_anchor_match.py` 需要 `Pillow`、`numpy`、`opencv-python`。`ocr_multiscale.py` 需要 `Pillow`，在 macOS 优先使用 Apple Vision（通过 PyObjC），在其他平台或 Vision 不可用时改用 `rapidocr-onnxruntime` 和 `numpy`。
- 抽帧需要 `ffmpeg`；`01_fetch_meta.py` 联网获取 B 站视频信息（也支持 `--offline-manifest`）。

### 离线 QC 检查

示例发布前可运行速度尖峰报告一致性门禁：

```bash
python bili-drive-geo/scripts/check_qc_report.py --dataset BV1ZJU8zDEkZ_output/dataset.json --report BV1ZJU8zDEkZ_output/qc_report.md
python bili-drive-geo/scripts/check_qc_report.py --selftest
```

检查器会拒绝摘要与数据集中的尖峰数、阈值、处理模式不一致的情况，并要求未截平的尖峰出现在数据集警告与报告清单中。

## 示例输出

[`BV1ZJU8zDEkZ_output/`](BV1ZJU8zDEkZ_output/) 来自原压缩包。公开版已遮蔽示例中的车辆号牌，保留轨迹与时间数据。下载 [`viewer.html`](BV1ZJU8zDEkZ_output/viewer.html) 后用浏览器打开，即可离线查看轨迹与数据。此示例没有底图瓦片，也不会在线加载底图；当前 skill 的[查看器生成脚本](bili-drive-geo/scripts/05_build_viewer.py)支持联网底图和可选的离线瓦片嵌入。

| 文件 | 内容 |
|---|---|
| `viewer.html` | 单文件离线查看器：可交互浏览路线、锚点和数据；此示例未包含底图瓦片，地图画布只有路线和空白底色 |
| `dataset.json` | 全量数据集：`dur / route / sec / segdefs / anchors / events / part2` + `meta / qc / nodes / anchor_details` |
| `all.geojson`、`geojson/01..07_*.geojson` | 全量合并（带 `layer`）与分层 GeoJSON：路线分段、路线、逐秒点、锚点、事件、节点、part2 |
| `track.geojson`、`track.gpx` | 兼容视图轨迹与 GPX |
| `per_second.csv` | 逐秒轨迹表 |
| `meta.json`、`frame_plan.json`、`route.json`、`segdefs.json`、`anchors.json`、`events.json`、`part2.json`、`qc_report.md` | 各阶段中间产物与质检报告 |
| `BV1ZJU8zDEkZ_geojson.zip` | 全部 GeoJSON 的打包副本 |

示例来自 B 站公开视频 [BV1ZJU8zDEkZ](https://www.bilibili.com/video/BV1ZJU8zDEkZ)：双桥中学 → 永川（两集合并，录制日期 2026-05-24）。重建路线长 33.272 km，覆盖 56 分 27 秒，含 352 个锚点、78 个事件。更多指标见[质检报告](BV1ZJU8zDEkZ_output/qc_report.md)。

## 许可证

本项目的原创代码与文档采用 [MIT License](LICENSE)。第三方组件及数据保留各自的许可，详见[第三方声明](bili-drive-geo/THIRD_PARTY_NOTICES.md)。示例路线使用 © [OpenStreetMap 贡献者](https://www.openstreetmap.org/copyright)的道路数据，原地图数据依据 ODbL 授权；仓库不含原视频。
