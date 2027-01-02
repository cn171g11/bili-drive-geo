# bili-drive-geo

把 B 站行车记录仪 / 实拍驾驶视频（支持多分 P 合并）复原为**逐秒地理信息数据集**与**单文件离线 HTML 查看器**的 Agent Skill。

- 多模态识别（路牌、地标、分 P 接缝、起终点）与多源核验由 Agent 完成；
- 几何拼接、坐标转换、插值求解、质检、GIS 导出与 HTML 注入由 `bili-drive-geo/scripts/` 下确定性 Python 脚本完成。

## 视频类型与 POV HUD 采集约束

开始处理前先识别视频类型，再选择对应的采集策略。高速 POV 的百米里程/HUD 规则不自动套用到普通行车或其他视频；类型或 HUD 语义不清时先询问用户。试点按用户要求先选列表中最短的适用分 P；若它不是确认过的高速 POV HUD，则暂停确认策略。片头不属于路线，实际行程开始前的路线/HUD 信息不计入结果。

确认是作者叠加 HUD 的高速 POV 后：以里程信息原画面百米号为主索引，粗采样后对标号变化区间二分；发现跳号就回查中间完整帧，并查证道路本身的跳号/换路/重置。里程不变时，其他作者 HUD 字段（道路、最近地点/距离、小地图、行政区、出口/桥隧/枢纽、限速、路口等）变化也要另留完整帧。对选中的完整帧做全画面 OCR，但只提取作者 HUD，不识别道路实景；OCR 结果必须回看原画面确认。

弹幕可作为辅助线索：记录原文、出现时间、来源及与邻近 HUD 的匹配容差，不能替代 HUD 或因时间接近就自动绑定。网络查询须记录关键词、来源 URL、日期和匹配依据。并行任务需保留分段原时间偏移并复核接缝；按设备负载限制并发，CPU 长期接近/超过 95% 时降并发或暂停。详细步骤与 QA 门禁见 [高速 POV HUD 规则](bili-drive-geo/references/landmark_rules.md#0-视频类型与作者-hud-策略) 和 [QA 清单](bili-drive-geo/references/qa_checklist.md)。

## 仓库结构与分支约定

- **`main` 分支只存放 Skill 本体**（`bili-drive-geo/`、`README.md`、`LICENSE`、`.gitignore`），不提交任何示例输出、视频产物或临时文件。
- **示例输出与转换产物只保存在开发分支**（如 `trae/agent-*` 或独立的 `examples` 分支），合并/推送时不要把 `*_output/`、`*.zip`、`viewer.html` 等带入 `main`。

```
.
├── bili-drive-geo/                  # Skill 本体（main 仅此目录 + README/LICENSE；安装 / 使用时复制这个目录）
│   ├── SKILL.md                     # 入口：原则、输入输出契约、7 步 SOP、质量门禁
│   ├── THIRD_PARTY_NOTICES.md       # 第三方许可声明
│   ├── assets/                      # viewer 模板与全国车牌 / 区号 / 行政区划数据
│   ├── references/                  # schema、地标规则、QA 清单、HUD 采集流水线
│   └── scripts/                     # 下载、求解、HUD OCR、导出与质检脚本
├── LICENSE
└── README.md
```

示例输出（`BV1ZJU8zDEkZ_output/`、`BV18fnZzDEJG_output/`、`BV1JKp76kESM_output/`、`BV1tXypz3E76_output/` 等）位于开发分支，不在 `main` 中。

## 安装与使用

把 `bili-drive-geo/` 整个目录放进所用 Agent 的 skills 目录即可（目录名保持 `bili-drive-geo`，入口为 `SKILL.md`）。

触发场景示例：给出行车视频的 BV 号（或本地视频），要求「行车视频 / 驾驶 POV / 高速全程 / 路线轨迹复原 / 逐秒定位 / 地理信息数据集 / 离线路线 HTML」等。完整流程见 [bili-drive-geo/SKILL.md](bili-drive-geo/SKILL.md)。

### 运行环境

- Python 3.9+；核心流程（`01`–`05`、`bili_download`、`coord_transform`、`ocr_clean`、`cn_*`、`streetview_links`、`track_align`）仅用标准库。
- 可选脚本：`visual_anchor_match.py` 需要 `Pillow`、`numpy`、`opencv-python`；`hud_ocr.py` / `hud_presence.py` 需要 `Pillow`、`numpy`，其中 `hud_ocr.py` 的 OCR 需要 `rapidocr-onnxruntime`；`ocr_multiscale.py` 需要 `Pillow`，在 macOS 优先使用 Apple Vision（通过 PyObjC），在其他平台或 Vision 不可用时改用 `rapidocr-onnxruntime` 和 `numpy`。
- 抽帧需要 `ffmpeg`。B 站元数据默认走 Web API（抗 412，`--meta-source api` 可强制），失败回退 yt-dlp；下载 1080P 视频流用 `bili_download.py --bvid <BV> --qn 80 --codec avc`（`--list` 查看可用流）；也支持 `--offline-manifest`。

### 离线 QC 检查

示例发布前可运行速度尖峰报告一致性门禁：

```bash
python bili-drive-geo/scripts/check_qc_report.py --dataset BV1ZJU8zDEkZ_output/dataset.json --report BV1ZJU8zDEkZ_output/qc_report.md
python bili-drive-geo/scripts/check_qc_report.py --selftest
```

检查器会拒绝摘要与数据集中的尖峰数、阈值、处理模式不一致的情况，并要求未截平的尖峰出现在数据集警告与报告清单中。

携带 HUD 扩展目录（`sec.top` / `exits` / `hudTop` / `objects` 等）的数据集，交付 HTML 前请执行 OCR 清洗与跨表一致性门禁：

```bash
python bili-drive-geo/scripts/05_build_viewer.py --dataset raw_dataset.json --clean --check --skip-gis --out viewer.html
python bili-drive-geo/scripts/clean_dataset.py --dataset dataset.json --check --html viewer.html
python bili-drive-geo/scripts/clean_dataset.py --selftest
```

`clean_dataset.py` 负责 OCR 错字与 HUD 边界尖峰清洗、跨表索引同步，并把无法确认的出口编号原样保留牌面文字、列入 `top_suspect` 与 `ocr_review_queue.json`（不编造编号）；门禁会拦截残留 `?`、跨表不一致以及页面硬编码的时长、帧数、分 P 数、锚点数等冲突文案。脚本会按 `sec.hud` 是否为数值桩号序列自动识别 G92 面板版式与通用 HUD 版式：通用版式只做文本级清洗与通用门禁，不改写其 `sec.top/hudTop/limits/regions` 结构；`05 --clean` 会把清洗后的数据集写出（`*_cleaned.json`）并用于同步 GIS 导出。

## 示例输出（仅开发分支）

以下示例位于开发分支，`main` 分支不包含示例目录（仅作 skill 存储）。[`BV1ZJU8zDEkZ_output/`](BV1ZJU8zDEkZ_output/) 来自原压缩包。公开版已遮蔽示例中的车辆号牌，保留轨迹与时间数据。下载 [`viewer.html`](BV1ZJU8zDEkZ_output/viewer.html) 后用浏览器打开，即可离线查看轨迹与数据。此示例没有底图瓦片，也不会在线加载底图；当前 skill 的[查看器生成脚本](bili-drive-geo/scripts/05_build_viewer.py)支持联网底图和可选的离线瓦片嵌入。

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
