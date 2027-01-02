# BV1isUXz2E6U《跨区自驾POV No.40：兰州→酒泉（兰州市安宁区→酒泉市金塔县）》来源与口径说明

## 1. 视频与处理范围

| 项目 | 值 |
|---|---|
| BVID | BV1isUXz2E6U |
| 标题 | 跨区自驾POV No.40：兰州→酒泉（兰州市安宁区→酒泉市金塔县） |
| 分 P | 2 个：p1 = 4917 s（2026-08-26 录制，**主版本**，含道路标志标牌/导航 HUD）；p2 = 4603 s（2026-04-16 录制，同线路第二版本） |
| 本次解算 | **仅 p1**（dur=4916 s，1 fps 全片 4916 帧）。p2 画面除左下行车记录仪时间戳外无任何叠加 HUD，无法做同精度逐秒复原，未纳入解算；未用 p2 数据编造锚点 |
| 录制日期 | 2026-08-26（01_fetch_meta + 简介） |
| 行径 | G6 京藏高速 → G30 连霍高速 → 甘高速 S65 酒航高速；简介标注共线 S13 中川机场联络线、S06 酒嘉高速 |
| 途经政区 | 兰州市安宁区/永登县 → 武威市天祝/古浪/凉州 → 金昌市永昌县 → 张掖市山丹/甘州/临泽/高台 → 酒泉市肃州区/金塔县（简介与 HUD 政区牌一致） |

## 2. 处理链（main 分支 skill 7 步 SOP）

1. `01_fetch_meta.py`：元数据 + 分 P 时长。
2. 视觉/HUD 识别：`ffmpeg fps=1` 全片 4916 帧（1280×720）；RapidOCR 对顶部政区/盾牌区 1 fps 全量 OCR（4916 行）、右上导航卡「下一节点 + 剩余公里数」1 fps 全量 OCR（4916 行）、4190–4915 s 金塔南蓝色服务区卡补 OCR；底部 45 节点出口进度条用逐帧红色圆点颜色检测（4916 帧）得到离散跳格时刻。
3. 路线几何：OSM Overpass `way[highway=motorway][ref~"^(G6|G30|S65|S13|S06|S102)"]` 走廊几何 + `rel(18360631)`（G30 霍尔果斯方向）、`rel(17571421)`（S65 酒航高速）；端点图加跨 ref 桥接边后 Dijkstra 分段寻路，拼接 **2980 顶点 / 719.934 km**。G30 西向 relation 自身被 OSM 拆为多个连通分量，故采用端点图拼接而非直接 relation 顺序。
4. 锚点对齐：**以右上导航卡剩余公里数为主证据**——按「目标切换（剩余距离突增 >12 km）」划 12 段，逐段递推 S(目标)，得到 3910 个逐秒清洁绝对里程点；再线性标定 `CAL=1.00829`（递推末值 714.01 km → OSM 折线 719.934 km）对齐首尾。OSM 36 处 `motorway_junction` 投影里程用于交叉核对（平均偏差 <0.05 km）。最终 533 锚点（强 44 / 弱 489，中位间隔 10 s）。
5. `03_solve_trajectory.py --playback-speed 6 --max-speed 120 --clamp-mode warn`：4917 秒、719.934 km，v_max=116.5 km/h、均速 87.6 km/h、spikes=0、conf high=353/mid=4564/low=0。
6. `04_export_gis.py --zip`（由 05 的 `--zip-gis` 触发）：GeoJSON（总+7 分层）、GPX、逐秒 CSV、zip。
7. `05_build_viewer.py --clean --check`：`viewer.html`（1.61 MB 单文件）、清洗版 dataset；门禁 `clean_dataset.py --check`、`check_qc_report.py` 全部 0 error。

## 3. 倍速与速度口径

- 简介/标题**未标注倍速**。由导航卡剩余公里数递减率 0.1465 km/s（视频时间）与折算后均速 ≈88 km/h 反推 **6×（估算，`playback_speed_estimated=true`，±10%）**；`sec.v` 已除以 6 折算为实际驾驶车速，`sec.v_raw_video_kmh` 为视频时间推进速度。若真实倍速不同，`sec.v` 带同比例系统误差，但逐秒里程/坐标不受影响。

## 4. HUD 通用版式字段

`hud_layout=generic_hud`（非 G92 面板版式）：`sec.hud` 为文本摘要、`sec.top` 为「下一节点：X」整句，`clean_dataset` 走通用分支（仅文本级清洗）。

| 字段 | 来源与内容 |
|---|---|
| `sec.district` / `regions` | 顶部绿色政区牌，12 段（安宁区→永登县→天祝→古浪→凉州→永昌→山丹→甘州→临泽→高台→肃州→金塔） |
| `sec.shield` / `segdefs` | G6（10–108 s）→ G30（109–4466 s）→ S65（4467–4916 s），3 段 |
| `sec.remain_km` | 导航卡剩余公里数逐秒读数（4777 个有效秒，段内线性补洞），**本次里程求解主证据** |
| `sec.top` / `hudTop` | 导航卡下一节点（12 段目标）；hudTop 按 (盾牌,政区,目标) 连续段归并 26 段 |
| `sec.limit` / `limits` | 导航卡内圆形限速牌 120（G30）/ 80（S65），仅 2 次切换 |
| `exits` / `nodes` | 36 处 OSM 互通投影 + 导航卡里程曲线反查时刻 |
| `signs` | 盾牌 3 + 政区 12 + 导航卡目标切换 12 共 27 条 |
| `marks100` | `[]`——HUD 无 0.1 km 里程读数，未编造百米点 |

## 5. 诚实披露与已知局限

1. **只解算 p1**：p2（4603 s）为无 HUD 的同线路第二版本，未纳入逐秒复原；`meta.parts` 仅列 p1，`part2=[]`。
2. **倍速 6× 为估算**，标题/简介未标注；速度字段带 ±10% 系统误差。
3. **里程标定**：导航卡递推与 OSM 折线存在约 0.8% 系统差（CAL=1.00829），已线性对齐首尾；中段与 OSM 互通投影偏差多在 2–4 km 内，未逐点强制吸附。
4. **进度条 45 节点名称**未逐一人工核对（OCR 为旋转两字/三字竖排，识别不完整），故 `exits` 采用 36 处 OSM 互通节点；进度条跳格时刻仅作交叉核对，未作为强锚点直接写入。
5. **导航卡目标名后半段 OCR 不稳定**（如「東州/肃州」「目标8/目标9」），递推只用剩余距离数值（可靠），名称仅作标签，不用于地理定位。
6. **未做全片中部实地龙门架/桥隧名牌 OCR**：`objects=[]`，`sec.bridge` 为空；`limits` 仅 2 条来自导航卡圆形限速牌，未做独立限速牌全片 OCR。
7. **S06 酒嘉高速共线**：HUD 在 4470 s 附近短暂叠加 S06 盾牌与「肃航一级公路」，已记入 `signs`/说明，未单独拆分为第 4 段。
8. **3 条 QC 警告**（与 `qc_report.md` 一致）：t=3270 锚点非单调已截平；15 条 OCR 待复核记录（`ocr_review_queue.json`，为 `ocr_clean` 模糊匹配标题/verify_note 标点邻近 token 的误报，非真实错字，按流程保留标记）；末锚点 t=4910<dur 尾部常值延拓。
9. 未使用弹幕/评论、第三方地图回退或 VLM 复读；OSM 数据截至查询时点，若路网更新，几何与里程会有变化。

## 6. 文件清单

`viewer.html`、`dataset.json`、`qc_report.md`、`ocr_clean_report.json`、`ocr_review_queue.json`、`SHA256SUMS.txt`、`all.geojson` + `geojson/01..07`、`track.geojson`、`track.gpx`、`per_second.csv`、`per_second_hud.csv`、`BV1isUXz2E6U_geojson.zip`，以及 `exits/hudTop/regions/limits/objects/signs/segdefs/route/anchors/anchor_details/events/nodes/marks100/meta/missing_osm_nodes.json`。
