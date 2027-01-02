# BV1YK2DzPEo3 逐秒地理复原数据集 — 数据说明与已知局限

## 1. 视频与分 P
- B 站视频：`BV1YK2DzPEo3`《伴随白昼与夜幕的转变,让这一年进行收官,在桂林的山山水水中向着桂林高新出发~》
- 单 P，时长 369 s（06:09，1080p），`meta.record_date=2026-10-04`（取自视频简介“拍摄时间: 2026.10.04”）
- 简介关键信息：POV69 池头枢纽→桂林高新；途经 桂林市临桂区、雁山区、灵川县；**拍摄倍速 4**；作者自述“视频里程:38km”；“共经过 3 个高速互通，无服务区”；BGM 2 首（遇川 / 繁星小镇）

## 2. 数据来源与处理链
| 环节 | 方法 | 结果 |
|---|---|---|
| 元数据/直链 | B 站 `web-interface/view`、`playurl` | 单 P 1080p，369 s |
| 抽帧 | ffmpeg `fps=2` 全片 | 739 帧（1920×1080） |
| HUD OCR | RapidOCR（onnxruntime，4 进程）对底部全宽 HUD 区 `(0,760,1920,1080)` 全量 OCR | 739 帧 × 2 fps，切换点按 0.5 s 相邻帧核对 |
| 路线几何 | OSM Overpass：G65 包茂高速（桂林—梧州段）→ 马面枢纽 → S2201 桂林绕城高速（衡阳方向），WGS-84 | 212 顶点，**39.195 km** |
| 互通/收费站节点 | OSM `motorway_junction` 出口 508 马面枢纽、37 象山互通、20 高新互通；`toll_booth` 桂林高新收费站 | 4 处，坐标为 OSM 节点 |
| 轨迹求解 | `03_solve_trajectory.py --playback-speed 4 --max-speed 120 --clamp-mode warn` | 184 锚点（强 6 / 弱 178），速度 0–117.1 km/h，均速 95.3 km/h |
| 清洗与门禁 | `clean_dataset.py`（非 G92 面板版式 → 通用分支 `generic_text_only`）+ `05_build_viewer.py --clean --check` | 0 error；OCR 复核队列 7 条 |
| GIS 导出 | `05_build_viewer.py --zip-gis` | all.geojson（逐秒/锚点/事件/节点/分段）、7 个分层 GeoJSON、track.gpx、per_second.csv、zip |

## 3. 数据集口径
- **版式**：`meta.hud_layout=generic_hud`（作者叠加信息 HUD：左下路线/下一出口面板、中下出口预告、右下政区 + BGM + 出口倒计时卡；**无 0.1 km 里程读数**）。`sec.hud` 为文本摘要，`sec.top` 为整句，故清洗走通用分支（只做文本级清洗，不改写 sec.top / hudTop / limits / regions 跨表结构）。
- **盾牌（`sec.shield`）**：`G65`（t≈5–144）→ `G65→S2201`（144–155 马面枢纽转换卡）→ `S2201`（155–351）→ `S2201·高新互通`（351–362 匝道/ETC）→ `桂林高新`（362–369 收费站）
- **政区（`sec.district` / `regions`）**：临桂区（5–159）→ 雁山区（159–273）→ 灵川县（273–305）→ 雁山区（305–320）→ 灵川县（320–369），5 次切换
- **限速（`sec.limit` / `limits`）**：HUD 左侧圆牌 120 / 60（互通匝道）/ 40（渠化），共 9 段；`limits.json` 记录每次变化
- **出口（`exits`）**：508 马面枢纽（G65→S2201）、37 象山互通、20 高新互通、桂林高新收费站（ETC 出口），`pass_t` 取通过时刻，`km` 取 OSM 节点投影里程
- **桥隧名牌（`sec.bridge` / `objects`）**：白竹境大桥 353m、港建大桥 548m、桂磨大桥 195m、大圩大桥 163m（仅 HUD 名牌，OSM 该段无桥名字段）
- **marks100**：`[]`（HUD 无 0.1 km 里程读数，**不编造百米点**）；`sec.remain_km` 全为 `null`

## 4. 质量指标（来自 dataset.qc）
- 时长 369 s；总里程 39.195 km；分段 3 段（G65 0–16.406 / S2201 16.522–38.73 / 高新互通—收费站 38.787–39.195）
- 锚点 184（强 6 / 弱 178，中位间隔 2.0 s）；事件 21；节点 10
- 速度：最高 117.1 km/h，平均 95.3 km/h，阈值 120 km/h，尖峰 0（clamp-mode=warn）
- 置信度：高 25（6.8%）、中 345（93.2%）、低 0
- 来源统计：osm 183、hud 32，其余 0
- 扩展：exits 4、hudTop 17、regions 5、limits 9、objects 11、signs 9、marks100 0

## 5. 已知局限（诚实披露）
1. **里程与作者口径差异**：OSM 实测 39.195 km，作者简介写“视频里程:38km”（可能是不同起终点或取整）。数据集采用 OSM 矢量量算值，未按 38 km 反向缩放。
2. **倍速来源**：`playback_speed=4.0`（`playback_speed_estimated=false`）取自视频简介作者标注“拍摄倍速:4”，不是由 HUD 独立标定；`sec.v` 已除以 4 折算为实际驾驶车速，`sec.v_raw_video_kmh` 保留视频时间推进速度（最高 468.2 km/h）。
3. **首尾常值延拓**：t=0–5 为片头倍速声明卡，无路线锚点，按首锚点 (5.0 s, 0 km) 延拓；t=362–369 为桂林高新收费站停留 + 片尾，按末锚点常值延拓（03 已写入 `qc.warnings`）。这两段的速度/里程不是实测。
4. **桥名为 HUD 名牌显示区间**（约 2–5 s），不等于桥头到桥尾的实际长度；4 处桥名均无 OSM 对应名称可交叉验证。
5. **OCR 时间精度**：HUD 为 2 fps 采样，状态切换时刻误差约 ±0.5 s；出口预告中的“预计到达还需要 N min”为作者 HUD 自带计算值，仅作展示，未参与里程/速度计算。
6. **OCR 复核队列 7 条为模糊匹配误报**：`ocr_review_queue.json` 中条目来自通用质检对事件标题中文标点/短语相邻 token 的模糊匹配（如“通过马面枢纽”→“马面枢纽”、“接近出口 508”→“出口 508”），不是真实 OCR 错字；按流程保留标记，未改动标题。
7. **限速为 HUD 显示值**：`limits` 记的是作者 HUD 圆牌读数（120/60/40），不是 OSM `maxspeed` 也不代表全线法定限速；`speed_limit_kmh=120` 仅作速度尖峰预警阈值。
8. **未做交叉口/铁路求值**：`crossings.json` 为空；本片未出现铁路道口信息，亦未做跨线桥/河流交点几何求值。
9. **未使用弹幕/评论/第三方地图**：仅 B 站 HUD 画面 + OSM 矢量两类证据，未用高德/百度/腾讯回退核验。
10. **坐标**：统一 WGS-84（EPSG:4326）；viewer 内高德底图为 GCJ-02，由页面前端转换对齐。

## 6. 门禁结果
- `clean_dataset.py --check`：**OK 0 error**
- `05_build_viewer.py --clean --check --zip-gis`：**OK 0 error**（数据集一致性 + HTML 文案门禁）
- `check_qc_report.py --dataset dataset.json --report qc_report.md`：**通过**（spikes=0，threshold=120.0 km/h，mode=warn）
- 警告 3 条（均见 `qc.warnings`）：t=0 首锚点延拓、OCR 复核 7 条、t=362 尾部延拓
