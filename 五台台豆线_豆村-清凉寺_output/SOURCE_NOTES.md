# BV1oZ2LzrELR《【忻州五台·自驾清凉寺】五台台豆线(G239豆村~五台山清凉寺)自驾行车记录〔POV1255〕》来源与口径说明

## 1. 视频与 HUD 版式

| 项目 | 值 |
|---|---|
| BVID / 标题 | BV1oZ2LzrELR ／ 【忻州五台·自驾清凉寺】五台台豆线(G239豆村~五台山清凉寺)自驾行车记录〔POV1255〕 |
| UP 主 | RDS_小霸王（行车记录 POV 系列） |
| 拍摄 / 发布 | 2025-05 ／ 2026-12-27 |
| 时长 / 分 P | 391 s，单 P，1080p |
| 简介记录里程 | 23.5 km |
| 路线折线 | 402 顶点 / 22.961 km |

**统一 HUD 版式（本批 5 个视频共用）**：顶部蓝色/绿色描边政区牌、左下白底路名牌（中文+拼音，高速视频含国家高速盾牌与方向）、右上 UP 主水印；高速视频另有中下方「下一出口」信息卡与圆形限速牌。**没有** 0.1 km 里程牌、剩余公里数导航卡、速度表或百米进度条。

## 2. 处理链（main 分支 skill 7 步 SOP）

1. `01_fetch_meta.py` 口径：B 站 Web API 元数据（单 P）。
2. 抽帧与 OCR：`ffmpeg fps=2` 全片抽帧；RapidOCR 双区域 4 s 低采样全片 OCR（顶部政区 `(0,0,900,200)`、左下路名牌 `(0,880,450,1080)`），高速视频补中下方卡 `(700,930,1220,1080)`。
3. 路线几何：OSM Overpass：五台县「台豆线」11 条 primary way（name=台豆线，840 顶点）端点图 + 0.15 km 桥接 + Dijkstra；再以 OSM way(544961009)「清凉寺」投影 s=22.961 km（偏差 0.375 km）截断折线，得 402 顶点 / 22.961 km，与简介记录 23.5 km 差 0.539 km
4. 里程标定：22.961 km ÷ (380−8) s × 3600 ÷ 4 ≈ 55.4 km/h（山区公路）；简介 23.5 km / 391 s 折算 54.1 km/h，倍速 4× 为估算（±10%）
5. `03_solve_trajectory.py --playback-speed 4 --max-speed 120 --clamp-mode warn` 解算。
6. `04_export_gis.py --zip`（由 05 `--zip-gis` 触发）：`all.geojson` + `geojson/01..07`、GPX、逐秒 CSV、zip。
7. `05_build_viewer.py --clean --check` + `clean_dataset.py --check` + `check_qc_report.py`：全部 0 error。

## 3. 倍速与速度口径

- 标题/简介未标注倍速；按 22.961 km ÷ (380−8) s × 3600 ÷ 4 ≈ 55.4 km/h（山区公路）；简介 23.5 km / 391 s 折算 54.1 km/h，倍速 4× 为估算（±10%） 估算 **4×**（`playback_speed_estimated=true`，±10%）。`sec.v` 已按该倍率折算为实际驾驶车速，`sec.v_raw_video_kmh` 为视频时间推进速度。

## 4. HUD 通用版式字段

`hud_layout=generic_hud`（非 G92 面板版式）：`sec.hud` 为文本摘要、`sec.top` 为牌面整句，`clean_dataset` 走通用分支（仅文本级清洗）。

| 字段 | 内容 |
|---|---|
| `sec.district` / `regions` | 1 段政区牌 |
| `sec.shield` / `segdefs` | 2 段道路/盾牌、2 个分段 |
| `signs` / `events` | 3 条牌面、8 条事件 |
| `exits` / `nodes` | 2 处 OSM 节点投影 |
| `sec.remain_km` / `marks100` | 全空 / `[]`（无里程读数，未编造百米点） |

## 5. 诚实披露与已知局限

1. **逐秒里程不是 HUD 读数**：`sec.remain_km` 全空、`marks100=[]`；里程由匀速插值曲线给出，精度低于有里程 HUD 的复原产物。
2. **倍速 4× 为估算**（±10%），速度字段带同比例系统误差，坐标不受影响。
3. **路线按清凉寺投影截断**：OSM 台豆线走廊全长 40.088 km（豆村→台怀），视频仅到清凉寺，故以 OSM way(544961009) 清凉寺投影 s=22.961 km（横向偏差 0.375 km）截取；与简介记录里程 23.5 km 差 0.539 km，未强行外推坐标。
4. **单向车道链**：Dijkstra 取一条连续车道链，山区道路双车道分离处可能与实际车道有数十米横向差，未逐点吸附。
5. 政区牌全片固定，`regions` 仅 1 条；`objects=[]`、`sec.bridge` 为空，未做实景龙门架/店招 OCR。
6. 未使用弹幕/评论、第三方国内地图回退或 VLM 复读；OSM 数据截至查询时点。

## 6. 文件清单

`viewer.html`、`dataset.json`、`qc_report.md`、`ocr_clean_report.json`、`ocr_review_queue.json`、`SOURCE_NOTES.md`、`SHA256SUMS.txt`、`all.geojson` + `geojson/01..07`、`track.geojson`、`track.gpx`、`per_second.csv`、`per_second_hud.csv`、`BV1oZ2LzrELR_geojson.zip`，以及各扩展目录 JSON。
