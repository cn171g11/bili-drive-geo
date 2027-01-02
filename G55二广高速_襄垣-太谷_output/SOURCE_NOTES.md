# BV1L6sH6QE3D《【长晋跨市 走出太行山·120km襄垣至太谷】G55二广高速(G2211襄垣~S2002东阳)自驾行车记录〔POV1224〕》来源与口径说明

## 1. 视频与 HUD 版式

| 项目 | 值 |
|---|---|
| BVID / 标题 | BV1L6sH6QE3D ／ 【长晋跨市 走出太行山·120km襄垣至太谷】G55二广高速(G2211襄垣~S2002东阳)自驾行车记录〔POV1224〕 |
| UP 主 | RDS_小霸王（行车记录 POV 系列） |
| 拍摄 / 发布 | 2025-04 ／ 2026-11-15 |
| 时长 / 分 P | 1114 s，单 P，1080p |
| 简介记录里程 | 119.8 km |
| 路线折线 | 967 顶点 / 131.345 km |

**统一 HUD 版式（本批 5 个视频共用）**：顶部蓝色/绿色描边政区牌、左下白底路名牌（中文+拼音，高速视频含国家高速盾牌与方向）、右上 UP 主水印；高速视频另有中下方「下一出口」信息卡与圆形限速牌。**没有** 0.1 km 里程牌、剩余公里数导航卡、速度表或百米进度条。

## 2. 处理链（main 分支 skill 7 步 SOP）

1. `01_fetch_meta.py` 口径：B 站 Web API 元数据（单 P）。
2. 抽帧与 OCR：`ffmpeg fps=2` 全片抽帧；RapidOCR 双区域 4 s 低采样全片 OCR（顶部政区 `(0,0,900,200)`、左下路名牌 `(0,880,450,1080)`），高速视频补中下方卡 `(700,930,1220,1080)`。
3. 路线几何：OSM Overpass：`way[ref=G55]` 与 `name~二广高速` 共 358 条 motorway way（bbox 36.55–37.66N, 112.57–112.96E，2450 顶点）；端点图（`key=(round(lat,6),round(lon,6))`）+ 0.2 km 桥接 + Dijkstra，两个连通分量对应上下行车道，取其中一条连续链 967 顶点 / 131.345 km
4. 里程标定：131.345 km ÷ (1104−8) s × 3600 ÷ 4 ≈ 107.6 km/h；简介 119.8 km / 1114 s 折算 96.8 km/h；下一出口桩号差 20 km / 180 s 折算 100 km/h，三者共同支持 4×（估算 ±10%）
5. `03_solve_trajectory.py --playback-speed 4 --max-speed 120 --clamp-mode warn` 解算。
6. `04_export_gis.py --zip`（由 05 `--zip-gis` 触发）：`all.geojson` + `geojson/01..07`、GPX、逐秒 CSV、zip。
7. `05_build_viewer.py --clean --check` + `clean_dataset.py --check` + `check_qc_report.py`：全部 0 error。

## 3. 倍速与速度口径

- 标题/简介未标注倍速；按 131.345 km ÷ (1104−8) s × 3600 ÷ 4 ≈ 107.6 km/h；简介 119.8 km / 1114 s 折算 96.8 km/h；下一出口桩号差 20 km / 180 s 折算 100 km/h，三者共同支持 4×（估算 ±10%） 估算 **4×**（`playback_speed_estimated=true`，±10%）。`sec.v` 已按该倍率折算为实际驾驶车速，`sec.v_raw_video_kmh` 为视频时间推进速度。

## 4. HUD 通用版式字段

`hud_layout=generic_hud`（非 G92 面板版式）：`sec.hud` 为文本摘要、`sec.top` 为牌面整句，`clean_dataset` 走通用分支（仅文本级清洗）。

| 字段 | 内容 |
|---|---|
| `sec.district` / `regions` | 4 段政区牌 |
| `sec.shield` / `segdefs` | 1 段道路/盾牌、4 个分段 |
| `signs` / `events` | 10 条牌面、18 条事件 |
| `exits` / `nodes` | 2 处 OSM 节点投影 |
| `sec.remain_km` / `marks100` | 全空 / `[]`（无里程读数，未编造百米点） |

## 5. 诚实披露与已知局限

1. **逐秒里程不是 HUD 读数**：`sec.remain_km` 全空、`marks100=[]`；下一出口卡为出口桩号与限速信息，不是剩余公里数，未当作里程读数。
2. **倍速 4× 为估算**（±10%），由简介里程/时长与下一出口桩号递减率交叉验证。
3. **OSM 折线 131.345 km vs 记录里程 119.8 km**（差 9.6%）：OSM 走廊端点由 `near()` 选到上下行车道链的最近顶点，可能包含视频未走的匝道/接驳段；未强行截断或外推坐标。
4. **单向车道链**：358 条 motorway way 分为 2 个连通分量（上下行），Dijkstra 取其中一条链；未逐点吸附到实际车道。
5. 下一出口卡仅在 20–300 s 区间被 4 s 采样捕获（71 行），其余时段该卡可能未出现或 OCR 未命中；`limits` 仅记录 4 次可靠切换，不声称全片覆盖。
6. 政区牌 OCR 存在少量错字（如「山西省晋中 | 中市榆社县」），已按时序投票归并；`objects=[]`、未做实景龙门架全片 OCR。
7. 未使用弹幕/评论、第三方国内地图回退或 VLM 复读；OSM 数据截至查询时点。

## 6. 文件清单

`viewer.html`、`dataset.json`、`qc_report.md`、`ocr_clean_report.json`、`ocr_review_queue.json`、`SOURCE_NOTES.md`、`SHA256SUMS.txt`、`all.geojson` + `geojson/01..07`、`track.geojson`、`track.gpx`、`per_second.csv`、`per_second_hud.csv`、`BV1L6sH6QE3D_geojson.zip`，以及各扩展目录 JSON。
