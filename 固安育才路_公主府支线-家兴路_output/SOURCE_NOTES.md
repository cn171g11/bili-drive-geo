# BV15521zWE9b《【廊坊固安·纵穿县城】固安育才路自驾行车记录》来源与口径说明

## 1. 视频与 HUD 版式

| 项目 | 值 |
|---|---|
| BVID / 标题 | BV15521zWE9b ／【廊坊固安·纵穿县城】固安育才路(公主府支线~家兴路)自驾行车记录〔POV1257〕 |
| UP 主 / 系列 | RDS_小霸王 ／ 河北公路POV(316) |
| 拍摄 / 发布 | 2026.7 ／ 2026-12-30 |
| 时长 / 分 P | 194 s，单 P，1080p |
| 简介记录里程 | **7.2 km**（附高德路线链接） |
| 行径 | 公主府支线 → 育才南路 → 育才路 → 育才北路 → 家兴路 |

**统一 HUD 版式（本批 5 个视频共用）**：顶部左侧蓝色政区牌、左下白底路名牌（中文 + 拼音）、右上「RDS_小霸王 bilibili」水印。**没有** 0.1 km 里程牌、剩余公里数导航卡、速度表或百米进度条。片头 0–7 s 为版权声明卡通画面，不计入路线。

## 2. 处理链（main 分支 skill 7 步 SOP）

1. `01_fetch_meta.py` 口径：B 站 Web API 元数据（单 P 195 s，实际 ffprobe 194.23 s）。
2. 抽帧与 OCR：`ffmpeg fps=2` → 388 帧（1920×1080）；RapidOCR 双区域 `step=4`（2 s 间隔）全片 97 帧次 × 2：顶部政区 `(0,0,900,110)`、左下路名牌 `(0,880,450,1080)`。归并出 5 段路名牌（公主府支线 8–10、育才南路 12–84、育才路 86–124、育才北路 126–176、家兴路 178–182）与全程固定政区「河北省廊坊市固安县」。
3. 路线几何：Overpass `way["name"~"育才"](39.35,116.20,39.55,116.40)` 得 8 条 secondary way（育才南路 3 / 育才路 1 / 育才北路 4），端点图（`key=(round(lat,6),round(lon,6))`）+ 0.1 km 桥接 + Dijkstra，得 **30 顶点 / 5.921 km** 单向车道链。way 名分界投影：育才南路/育才路 2.567 km、育才路/育才北路 3.718 km、北端 5.921 km。
4. 里程标定：无里程 HUD，采用 HUD 路名牌切换 + OSM way 分界联合标定的 **4× 匀速 `s(t)`**（`t=8 → 0`、`t=184 → 5.921 km`）。交叉验证：`s(86)=2.63` 对育才南路/育才路分界 2.567 km、`s(126)=3.97` 对育才路/育才北路分界 3.718 km、`s(178)=5.72` 对北端 5.921 km，偏差均 ≤0.25 km。4× 折算均速 30.3 km/h，与简介 7.2 km / 194 s 折算 33.4 km/h 相符。
5. `03_solve_trajectory.py --playback-speed 4 --max-speed 120 --clamp-mode warn` → 194 秒样本、5.921 km、v_max/均速、spikes=0。
6. `04_export_gis.py --zip`（由 05 `--zip-gis` 触发）：`all.geojson` + `geojson/01..07`、GPX、逐秒 CSV、zip。
7. `05_build_viewer.py --clean --check` + `clean_dataset.py --check` + `check_qc_report.py`：全部 0 error。

## 3. 诚实披露与已知局限

1. **逐秒里程不是 HUD 读数**：`sec.remain_km` 全空、`marks100=[]`；里程由匀速插值曲线给出，精度低于有里程 HUD 的复原产物。
2. **倍速 4× 为估算**（±10%）；速度字段带同比例系统误差，坐标不受影响。
3. **OSM 折线 5.921 km vs 简介记录里程 7.2 km**：差 1.279 km（约 18%），为起点公主府支线接驳段与终点家兴路段未纳入 `name~育才` 走廊所致；未强行外推坐标，几何端点严格取自 OSM 节点。简介的高德路线链接仅作交叉参考，未用于坐标生成。
4. **单向车道链**：OSM 育才路为双向分离 way，Dijkstra 取其中一条连续车道链；实际车辆在部分路段可能位于相邻车道（横向差数十米），未逐点吸附。
5. **政区牌全片固定**，故 `regions` 仅 1 条；`objects=[]`、`sec.bridge` 为空，未做实景龙门架/店招 OCR。
6. 未使用弹幕/评论、第三方国内地图回退或 VLM 复读；OSM 数据截至查询时点。

## 4. 文件清单

`viewer.html`、`dataset.json`、`qc_report.md`、`ocr_clean_report.json`、`ocr_review_queue.json`、`SOURCE_NOTES.md`、`SHA256SUMS.txt`、`all.geojson` + `geojson/01..07`、`track.geojson`、`track.gpx`、`per_second.csv`、`per_second_hud.csv`、`BV15521zWE9b_geojson.zip`，以及各扩展目录 JSON。
