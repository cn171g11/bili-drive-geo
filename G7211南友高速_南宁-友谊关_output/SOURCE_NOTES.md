# BV1QNCtzREvx《东盟客货大通道，G7211南友高速A道无伤通关~》来源与口径说明

## 1. 视频与处理范围

| 项目 | 值 |
|---|---|
| BVID / 标题 | BV1QNCtzREvx ／ 东盟客货大通道，G7211南友高速A道无伤通关~ |
| 录制日期 | 2026-12-12（01_fetch_meta） |
| 分 P / 时长 | 单 P，2093 s（34:53），1080p |
| 简介口径 | G7211 南友高速为 G72 泉南高速延长线；本次制作**根据绕城高速走**，走那安快速路也对 |
| 行径 | 南宁市区（长塘入口）→ 那容立交 → G7201 南宁绕城高速南半环 → 高岭立交 → G7211 南友高速 / AH1 → 崇左、宁明、凭祥 → 友谊关景区 |
| 途经政区（顶部绿牌） | 南宁市青秀区 → 邕宁区 → 良庆区 → 江南区 → 崇左市扶绥县 → 江州区 → 宁明县 → 凭祥市 |

## 2. 处理链（main 分支 skill 7 步 SOP）

1. `01_fetch_meta.py`：元数据、分 P 时长（`dur=2093`）。
2. 视觉/HUD 识别：`ffmpeg fps=2` 全片 4186 帧（1920×1080）；RapidOCR 三区域 `step=8`（4 s 间隔）全片低采样，另对 0–704 s 做 0.5 s 步长高采样复证。区域：顶部政区绿牌 `(560,0,1360,80)`、左侧国家高速盾牌/方向/立交牌 `(0,450,230,900)`、右侧限速信息卡 `(1740,480,1920,920)`。三区域全片共 1572 帧次 OCR，归并出 8 段政区、4 段盾牌、10 处路牌/立交点、16 次限速切换。
3. 路线几何：OSM Overpass `rel(911963)`（G7211 南友高速）、`rel(11576469)`（G7201 南宁绕城高速）的 way 几何建图（`key=(round(lat,5),round(lon,5))`），端点桥接（同 ref <1.2 km / 跨 ref <2 km）+ Dijkstra，得高岭立交→友谊关 **198.78 km / 1368 顶点**；OSRM public route **单腿**（多点 legs 会异常绕路，故仅用 2 点单腿）补齐仙葫/长塘入口→高岭立交 **35.61 km / 375 点**。拼接后 **1741 顶点 / 234.384 km**，相邻近重合点已去重。
4. 锚点对齐：**本视频无 0.1 km 里程读数、无导航剩余公里数**。逐秒里程由「HUD 切换时刻 + OSM 节点投影里程」联合标定的分段线性 `s(t)` 给出：起点 `t=18 s → s=0`，高岭立交 `t=454 s ↔ OSM 39.222 km`（HUD「高岭立交」434.5–454 s、AH1 自 455 s 接续），终点 `t=2093 s ↔ OSM 友谊关 234.384 km`。倍速 **4×（估算）** 下折算车速 81 / 107 km/h。交叉验证：`t=772 s` 扶绥县界 → 77.09 km（扶绥服务区 79.98 km）、`t=1160 s` 江州区 → 123.29 km（渠旧出口 122.76 km）、`t=1340 s` 限速降为 100/80 → 144.72 km（崇左出口 146.67 km）、`t=1892 s` 收费站路段 → 210.45 km（凭祥收费站 220.39 km），均在合理范围。最终 255 锚点（强 45 / 弱 210，中位间隔 10 s），37 处 OSM 节点（含 8 处东段补漏）投影里程作强锚点。
5. `03_solve_trajectory.py --playback-speed 4 --max-speed 120 --clamp-mode warn`：2094 秒样本、234.384 km，v_max=107.6 km/h、均速 100.8 km/h、spikes=0、conf high=279/mid=1815/low=0。
6. `04_export_gis.py --zip`（由 05 的 `--zip-gis` 触发）：`all.geojson`（2432 features）+ `geojson/01..07` 七分层、GPX（2094 trkpt / 79 wpt）、逐秒 CSV、zip。
7. `05_build_viewer.py --clean --check --cleaned-dataset-out`：单文件 `viewer.html`（0.80 MB）；`clean_dataset.py --check`（0 error）、`check_qc_report.py`（一致）、HTML 硬编码文案门禁（0 error）均通过。

## 3. 倍速与速度口径

- 标题/简介**未标注倍速**。由 `s(t)` 标定与高速主线限速（120/100）反推 **4×（估算，`playback_speed_estimated=true`，±10%）**：234.384 km ÷ (2093−18) s × 3600 ÷ 4 ≈ 100.8 km/h 平均，主线 107 km/h、绕城段 81 km/h，与右侧限速卡 120/100 及匝道 40/60 相符。`sec.v` 已除以 4 折算为实际驾驶车速，`sec.v_raw_video_kmh` 为视频时间推进速度。若真实倍速不同，`sec.v` 带同比例系统误差，但逐秒里程/坐标不受影响。

## 4. HUD 通用版式字段

`hud_layout=generic_hud`（非 G92 面板版式）：`sec.hud` 为文本摘要、`sec.top` 为方向/立牌整句，`clean_dataset` 走通用分支（仅文本级 OCR 清洗）。

| 字段 | 来源与内容 |
|---|---|
| `sec.district` / `regions` | 顶部绿色政区牌，8 段：青秀 18→邕宁 108→良庆 282→江南 370.5→扶绥 772→江州 1160→宁明 1404→凭祥 1740 |
| `sec.shield` / `segdefs` | G72+G80 接驳（0–103）→ G7201 南宁绕城（104–453）→ G7211 南友高速+AH1（454–2093），3 段 |
| `sec.limit` / `limits` | 右侧限速信息卡 16 次切换：120/100 主线 → 40 匝道（那容/高岭）→ 100 隧道 → 100/80（1340 s 崇左段）→ 80 → 60 → 40 收费站/隧道 → 80 → 40（友谊关景区前） |
| `sec.top` / `hudTop` | 「友谊关方向」持续牌面（103–2060 s）+ 4 处立交/终点牌短时叠加；hudTop 按 (盾牌,整句) 归并 13 段 |
| `signs` | 盾牌 3 + 政区 8 + 方向/立交牌 10 + 限速 16 = 37 条 |
| `exits` / `nodes` | 37 处 OSM 互通/收费站/服务区/景区节点投影 + `s(t)` 反查时刻 |
| `events` | 42 条（片头、起点、10 路牌、8 政区、4 盾牌、16 限速、高岭转换、收费站、终点） |
| `sec.remain_km` / `marks100` | 全空 / `[]`——HUD 无剩余公里数与 0.1 km 里程读数，未编造百米点 |

## 5. 诚实披露与已知局限

1. **逐秒里程非 HUD 直接读数**：该视频为「作者叠加式路牌 HUD」（政区/盾牌/方向/限速牌），没有导航卡剩余公里数或 0.1 km 里程牌。里程曲线由 HUD 切换时刻与 OSM 节点投影联合标定的分段线性 `s(t)` 插值得到，定位精度低于有里程读数 HUD 的复原产物；**`sec.remain_km` 全空、`marks100=[]`**，未把任何画面数字伪装成里程证据。
2. **倍速 4× 为估算**（±10%），速度字段带同比例系统误差；逐秒坐标仅依赖 `s(t)` 与 OSM 几何。
3. **路线为混合来源**：OSM relation 图 + Dijkstra（198.78 km）与 OSRM 单腿（35.61 km）拼接。G7201 relation 北/东段在仙葫—那容附近存在缺口，OSRM 单腿几何的 lon 上界 108.464（未走 relation 最东侧 108.58 外环），可能与作者实际行驶的绕城车道有数百米至数公里差异；已保留各自来源说明，未强行吸附。
4. **政区切换只作事件，不强制绑定里程**：`s(t)` 曲线在宁明县界（t=1404 → 152.34 km）与 OSM 地名推断的县界（约 160–168 km）存在约 8–16 km 偏差；`t=1740` 凭祥市 → 192.35 km 与夏石出口 205.36 km 也差约 13 km。属作者政区牌切换点与实际行政区界/预告距离的不确定性，未据此强行扭曲曲线。
5. **东段 OSM 节点稀疏**：`osm_proj` 原始 30 个投影节点集中在 G7211 段；另从 Overpass `motorway_junction`/`toll_booth` 补投 8 个东段节点（仙葫、玉洞、五象西、12、16、119、68B、215），其中纯编号节点（12/16/119/68B/215）按牌面编号保留、未编造中文名。
6. **OCR 待复核标记**：`qc_report.md` 1 条警告为 03 通用 OCR 质检对锚点/事件文本的 23 条模糊匹配标记（`qc.ocr_review_queue_count=23`）；05 清洗后的 `ocr_review_queue.json` 为空、`ocr_clean_report.json` fixes=0，属误报，按流程保留标记不静默删除。
7. **右侧/左侧牌为作者叠加 HUD**：画面边缘固定的绿底白字盾牌、政区牌与限速信息卡为后期叠加（非实景牌面 OCR），与 SKILL「不把真实道路场景牌面混为 HUD 字段」并不冲突；`objects=[]`、`sec.bridge` 为空，未做全片实景龙门架 OCR。
8. 未使用弹幕/评论、第三方国内地图回退（OSM 节点覆盖充分）或 VLM 复读；OSM 数据截至查询时点，若路网更新，几何与里程会有变化。

## 6. 文件清单

`viewer.html`、`dataset.json`、`qc_report.md`、`ocr_clean_report.json`、`ocr_review_queue.json`、`SOURCE_NOTES.md`、`SHA256SUMS.txt`、`all.geojson` + `geojson/01..07`、`track.geojson`、`track.gpx`、`per_second.csv`、`per_second_hud.csv`、`BV1QNCtzREvx_geojson.zip`，以及 `exits/hudTop/regions/limits/objects/signs/segdefs/route/anchors/anchor_details/events/nodes/marks100/meta/missing_osm_nodes.json`。
