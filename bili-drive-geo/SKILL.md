---
name: bili-drive-geo
description: 把 B 站行车记录仪/实拍驾驶视频（支持多分 P 合并）复原为逐秒地理信息数据集与单文件离线 HTML 查看器。适用于用户给出 B 站 BV 号（或本地视频）、要求“行车视频/驾驶 POV/高速全程/路线轨迹复原/逐秒定位/地理信息数据集/里程牌与出口目录/离线路线 HTML”等场景。多模态识别（路牌、地标、分 P 接缝、起终点）与多源核验由 Agent 完成，几何计算、坐标转换、插值求解、质检、GIS 导出与 HTML 注入由 scripts/ 下确定性 Python 脚本完成。
---

# bili-drive-geo

## 原则

- **Agent 负责**：看视频（抽帧/路牌/地标/分 P 接缝/起终点）、多源核验（OSM 优先，缺失时高德→百度→腾讯→官方资料）、判断锚点强弱。
- **脚本负责**：几何拼接、累计里程、折线交点、坐标系转换、PCHIP 插值、速度尖峰/HUD 跳变检测、置信度打分、GIS 导出、HTML 注入。**不要让模型心算坐标或里程。**

## 输入 / 输出契约

- 输入：`--bvid BVxxxxxxxx`（可加 `--video p1.mp4 p2.mp4`）或本地视频 + 分 P 时长。
- 输出目录统一为 **`<bvid>_output/`**（本地视频无 BV 号时为 `drive_output/`）：

```
<bvid>_output/
├── meta.json / frame_plan.json        # 01
├── route.json / segdefs.json / missing_osm_nodes.json / crossings.json   # 02
├── dataset.json / qc_report.md        # 03
├── track.geojson / all.geojson / geojson/01..07_*.geojson   # 04（GeoJSON 必须输出）
├── track.gpx / per_second.csv         # 04
└── viewer.html                        # 05
```

- `dataset.json` 完全向后兼容参考 HTML 的 `window.__DATA__`（`dur/route/sec/segdefs/anchors/events/part2`）并扩展 `meta/qc/nodes/anchor_details`，字段定义见 [references/schema.md](references/schema.md)。
- **交付必须同时输出 GeoJSON**：`all.geojson`（全量合并，feature 带 `layer`）+ `geojson/` 分层（路线分段、路线、逐秒点、锚点、事件、节点、part2）；需要打包时用 `04_export_gis.py --zip` 生成 `<bvid>_geojson.zip`。

## 标准 7 步 SOP

1. **元数据与抽帧** — `python scripts/01_fetch_meta.py --bvid <BV> --parts "1:0-2326,2:2327-3387"`（离线加 `--offline-manifest --durations ...`），得到 `meta.json`（含 `part_offsets`）与 `frame_plan.json`（含 `part_t`/`global_t`/`bili_url`）；按计划用 ffmpeg 抽帧（常规 15 s，复杂路段 4 s，见 [references/landmark_rules.md](references/landmark_rules.md)）。
2. **视觉地标识别** — 逐帧/抽帧读 HUD 与实景路牌，产出 `anchors.json`、`events.json`、`nodes.json`（每条带 `source` / `raw_crs` / 可选 `exit_ref` / `pile_km` / `verify_note`）；运行 `scripts/ocr_clean.py` 清洗 OCR 错字并核查出口编号/桩号混用（规则见 landmark_rules.md §4）。
3. **路线骨架与节点核验** — `python scripts/02_osm_snap_route.py --osm road.json --waypoints wp.json --extra-nodes extra.json --intersect rails.json --outdir <bvid>_output`：OSM 优先；`missing_osm_nodes.json` 中的节点按 **高德→百度→腾讯→官方资料** 回退查询，写入 `extra_nodes.json`（`raw_crs` 非 EPSG:4326 会自动经 `scripts/coord_transform.py` 转 WGS-84）后重跑，直到缺失清单清零或全部标 `needs_review`。
4. **强/弱锚点对齐与加密** — 强锚点=出口/互通/服务区/枢纽/桥隧/铁路交汇/大型路口/分 P 接缝/起终点（`strength:2`）；弱锚点=15 s 巡检（`strength:1` 或原始 `[t,s]`）；复杂路段 4 s 加密。
5. **轨迹求解与质检** — `python scripts/03_solve_trajectory.py --route route.json --anchors anchors.json --events events.json --segdefs segdefs.json --meta meta.json --hud hud.json --max-speed 90 --clamp-mode warn --outdir <bvid>_output`：PCHIP 插值、HUD 跳变检测、速度尖峰、三维置信度、接缝误差，输出 `dataset.json` + `qc_report.md`。
6. **GIS 导出（含 GeoJSON 全量交付）** — `python scripts/04_export_gis.py --dataset <bvid>_output/dataset.json --outdir <bvid>_output --zip`：输出 `all.geojson`、`geojson/01_route_segments…07_part2.geojson`（分层）、`track.geojson`（兼容视图）、`track.gpx`、`per_second.csv`，`--zip` 另打包 `<bvid>_geojson.zip`。
7. **输出 HTML（内置高德矢量/卫星瓦片 + 亮/暗模式）并同步导出 GPX 与 GeoJSON** — `python scripts/05_build_viewer.py --dataset <bvid>_output/dataset.json --out <bvid>_output/viewer.html`。模板内置高德矢量图（`webrd0x style=8`）与卫星图（`webst0x style=6` + 可选路网注记 `style=8`）切换，前端自动执行 `WGS-84 → GCJ-02` 对齐并支持亮色 / 暗色模式；联网环境可加 `--fetch-tiles amap_vec,amap_sat --tile-zooms 10,12,13` 直接把瓦片 base64 内嵌进单文件 HTML，或用 `--tiles-dir` / `--tiles-sat-dir` 注入本地瓦片。**默认自动联动 `04_export_gis.py`**，在 HTML 同目录同步写出 `track.gpx`、`track.geojson`、`all.geojson`、`geojson/01..07_*.geojson` 与 `per_second.csv`（加 `--zip-gis` 可一并打包 GeoJSON 压缩包，加 `--skip-gis` 才跳过）。

## 多源地理信息查询与回退（硬性）

- 确定道路名称/编号、高速出口编号与名称、服务区、枢纽互通、桥梁隧道、桩号、行政区边界：**优先 OpenStreetMap（Overpass / OSM 矢量）**。
- 若 OSM **无对应节点 / 名称编号缺失 / 疑似过期 / 与实景路牌冲突**，**必须**继续查询**高德、百度、腾讯**等国内地图平台交叉核验（可用搜索/API/网页方式），不得留空或仅凭 HUD 里程粗估落点。
- 国内地图坐标入库前**必须**经 `scripts/coord_transform.py` 转为 **WGS-84（EPSG:4326）**：高德/腾讯 `GCJ-02`、百度 `BD-09`。
- 每条节点/锚点/事件显式记录 `source`（`osm`/`amap`/`baidu`/`tencent`/`real_sign`/`hud`/`needs_review`）与 `raw_crs`（`EPSG:4326`/`GCJ-02`/`BD-09`）；多源无唯一匹配标 `needs_review` 并写误差说明，**严禁编造坐标**。

## 硬性质量门禁（不达标须回溯）

| 门禁 | 要求 | 检查位置 |
|---|---|---|
| 分 P 接缝 | `seam_gap_km ≤ 0.05`，且记录接缝证据 | `qc.seam_gap_km` / `qc.seam_evidence` |
| 跨高速/跨铁路 | 必须**折线几何交点求值**，严禁弦长近似 | `02 --intersect` → `route.json.crossings` |
| HUD 切换跳变 | 切换窗口前后跳变点去抖/过滤，禁止把切换瞬间错值绑定到出口/服务区 | `qc.hud_outliers` / `hud_suspect_anchor_count` |
| 速度峰值 | 超过道路等级限速阈值（默认 90 km/h）须预警或 `clip/smooth`，不得静默 | `qc.speed_spike_count` / `speed_adjustments` |
| 置信度 | 三维打分：锚点间隔 + 锚点强度 + 局部速度异常 | `qc.conf_distribution` / `sec.conf` |
| 页面文案 | 统计数字（锚点总数、时长、引擎名等）由 `dataset.json` 自动生成，禁止硬编码 | `viewer_template.html` 无数字常量 |

完整交付前检查见 [references/qa_checklist.md](references/qa_checklist.md)。

## 脚本清单

| 脚本 | 作用 |
|---|---|
| `scripts/coord_transform.py` | GCJ-02 / BD-09 / WGS-84 精确双向转换（单点 + JSON/GeoJSON/CSV 批量 + `--selftest`） |
| `scripts/ocr_clean.py` | 四层通用 OCR 处理：正则归一化、路线先验模糊匹配、多帧时序投票、待复核队列 `ocr_review_queue.json`（+ `--selftest`） |
| `scripts/ocr_multiscale.py` | 三遍多尺度切片 OCR（全图+放大+10%重叠分块，关闭语言纠错防路名改错；源自 `geo-sleuth` MIT） |
| `scripts/cn_poi_lookup.py` | 免 API Key 多源国内 POI 兜底查询（360地图 `GCJ-02→WGS-84` + OSM Nominatim + 百度建议，源自 `geo-sleuth` MIT） |
| `scripts/cn_clue_lookup.py` | 离线查询全国车牌简称、座机区号与行政区划（`assets/cn_data/`，辅助交叉核验政区走廊） |
| `scripts/track_align.py` | 外部 GPX/GeoJSON 轨迹时间偏移自动对齐（支持倍速）与停留/断录区分（独立实现） |
| `scripts/visual_anchor_match.py` | 跨视频两阶段视觉锚点复用（dHash+直方图全局检索 + OpenCV ORB/RANSAC 几何核验） |
| `scripts/streetview_links.py` | 为待复核节点生成 OSM / Panoramax / Mapillary / 高德 / 百度五平台核验链接（自动偏转坐标系） |
| `scripts/01_fetch_meta.py` | 元数据、分 P 偏移、抽帧计划（支持 `--offline-manifest`） |
| `scripts/02_osm_snap_route.py` | 路网拼接、累计里程、折线交点求值、缺失节点清单 |
| `scripts/03_solve_trajectory.py` | PCHIP 轨迹求解、HUD 跳变/速度尖峰、置信度、质检报告 |
| `scripts/check_qc_report.py` | 速度尖峰统计、阈值、模式与报告/数据集警告一致性门禁（含 `--selftest`） |
| `scripts/04_export_gis.py` | GeoJSON / GPX / CSV 导出 |
| `scripts/05_build_viewer.py` | 生成内置高德矢量/卫星瓦片与亮暗主题的单文件 `viewer.html`（支持 `--fetch-tiles` 离线内嵌），并默认同步输出 `track.gpx` 与 GeoJSON |

## 参考文档

- [references/schema.md](references/schema.md) — `dataset.json` 完整 Schema、单位、坐标系、`source` 枚举、中间文件
- [references/landmark_rules.md](references/landmark_rules.md) — 强/弱锚点判定、采样加密、OSM 缺失回退（高德→百度→腾讯→官方）、OCR 清洗
- [references/qa_checklist.md](references/qa_checklist.md) — 交付前必查项
