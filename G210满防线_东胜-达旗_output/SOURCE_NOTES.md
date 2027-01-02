# BV1EDS3zrEtS《【北出鄂尔多斯市·58km东胜至达旗】G210满防线(S214东神线~S41关碾房)自驾行车记录〔POV1251〕》来源与口径说明

## 1. 视频与 HUD 版式

| 项目 | 值 |
|---|---|
| BVID / 标题 | BV1EDS3zrEtS ／ 【北出鄂尔多斯市·58km东胜至达旗】G210满防线(S214东神线~S41关碾房)自驾行车记录〔POV1251〕 |
| UP 主 | RDS_小霸王（行车记录 POV 系列） |
| 拍摄 / 发布 | 2023-07 ／ 2026-12-25 |
| 时长 / 分 P | 626 s，单 P，1080p |
| 简介记录里程 | 58 km |
| 路线折线 | 360 顶点 / 65.827 km |

**统一 HUD 版式（本批 5 个视频共用）**：顶部蓝色/绿色描边政区牌、左下白底路名牌（中文+拼音，高速视频含国家高速盾牌与方向）、右上 UP 主水印；高速视频另有中下方「下一出口」信息卡与圆形限速牌。**没有** 0.1 km 里程牌、剩余公里数导航卡、速度表或百米进度条。

## 2. 处理链（main 分支 skill 7 步 SOP）

1. `01_fetch_meta.py` 口径：B 站 Web API 元数据（单 P）。
2. 抽帧与 OCR：`ffmpeg fps=2` 全片抽帧；RapidOCR 双区域 4 s 低采样全片 OCR（顶部政区 `(0,0,900,200)`、左下路名牌 `(0,880,450,1080)`），高速视频补中下方卡 `(700,930,1220,1080)`。
3. 路线几何：OSM Overpass：G210 走廊 `way[ref=G210]` + name~满防线/东康/绕城 共 243 条 way（东胜→达拉特旗，bbox 39.55–40.59N, 109.73–110.09E）建端点图后存在 8–12 个连通分量、中段共线段缺失；改用 OSRM public route 单腿（OSM 路网）从东胜 (39.8167,109.9901) 到关碾房方向 (40.3000,110.0300)，得 360 顶点 / 65.827 km
4. 里程标定：65.827 km ÷ (616−8) s × 3600 ÷ 4 ≈ 97.5 km/h；简介 58 km / 626 s 折算 83.4 km/h，倍速 4× 为估算（±10%）
5. `03_solve_trajectory.py --playback-speed 4 --max-speed 120 --clamp-mode warn` 解算。
6. `04_export_gis.py --zip`（由 05 `--zip-gis` 触发）：`all.geojson` + `geojson/01..07`、GPX、逐秒 CSV、zip。
7. `05_build_viewer.py --clean --check` + `clean_dataset.py --check` + `check_qc_report.py`：全部 0 error。

## 3. 倍速与速度口径

- 标题/简介未标注倍速；按 65.827 km ÷ (616−8) s × 3600 ÷ 4 ≈ 97.5 km/h；简介 58 km / 626 s 折算 83.4 km/h，倍速 4× 为估算（±10%） 估算 **4×**（`playback_speed_estimated=true`，±10%）。`sec.v` 已按该倍率折算为实际驾驶车速，`sec.v_raw_video_kmh` 为视频时间推进速度。

## 4. HUD 通用版式字段

`hud_layout=generic_hud`（非 G92 面板版式）：`sec.hud` 为文本摘要、`sec.top` 为牌面整句，`clean_dataset` 走通用分支（仅文本级清洗）。

| 字段 | 内容 |
|---|---|
| `sec.district` / `regions` | 2 段政区牌 |
| `sec.shield` / `segdefs` | 2 段道路/盾牌、2 个分段 |
| `signs` / `events` | 5 条牌面、9 条事件 |
| `exits` / `nodes` | 0 处 OSM 节点投影 |
| `sec.remain_km` / `marks100` | 全空 / `[]`（无里程读数，未编造百米点） |

## 5. 诚实披露与已知局限

1. **逐秒里程不是 HUD 读数**：`sec.remain_km` 全空、`marks100=[]`；里程由匀速插值曲线给出。
2. **倍速 4× 为估算**（±10%），速度字段带同比例系统误差，坐标不受影响。
3. **OSM 走廊不连通改 OSRM**：G210 在东胜—达旗间与 G65/东康快速路共线，Overpass `ref=G210` 查询得到 8–12 个连通分量、中段缺失，无法拼成连续路径；改用 OSRM public route（同属 OSM 路网）单腿补齐，几何 65.827 km 比简介 58 km 长 13.5%，可能包含视频未走的市区接驳/绕行段，已按整条折线解算并披露。
4. **政区牌第二行**：原 top 区 (0,0,900,110) 只覆盖第一行「内蒙古自治区鄂尔多斯市」，补跑 (0,0,900,200) 后得到「东胜区 / 达拉特旗」切换，才确定 2 段政区。
5. 「画道」「响沙湾服务区」等短时 OCR 文本仅作路牌事件，未当作 OSM 节点或坐标依据；`objects=[]`、未做实景龙门架全片 OCR。
6. 未使用弹幕/评论、第三方国内地图回退或 VLM 复读；OSM/OSRM 数据截至查询时点。

## 6. 文件清单

`viewer.html`、`dataset.json`、`qc_report.md`、`ocr_clean_report.json`、`ocr_review_queue.json`、`SOURCE_NOTES.md`、`SHA256SUMS.txt`、`all.geojson` + `geojson/01..07`、`track.geojson`、`track.gpx`、`per_second.csv`、`per_second_hud.csv`、`BV1EDS3zrEtS_geojson.zip`，以及各扩展目录 JSON。
