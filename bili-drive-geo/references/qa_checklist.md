# 交付前质检清单（QA Checklist）

在生成 `viewer.html` 之前逐项检查；任一项不达标须回溯对应步骤，**不得静默交付**。


## 0.0 新版铁律门禁（2027-01-02 起，最高优先级，不满足禁止提交）

- [ ] **抽帧间隔 ≤0.4 s**：全片（含片头片尾过渡）按 ≤0.4 s 抽帧（≥2.5 fps），记录 fps/步长/时间区间/帧数，校验无 >0.4 s 缺口；严禁 1/2/4/15/30 s 等稀疏抽帧替代。
- [ ] **逐帧审阅 + OSINT 注释**：`frame_audit.jsonl` 覆盖抽出的每一帧（行数=帧数，时间无缺口），每行含 HUD 状态、画面内容/路牌/地标/环境观察、OSINT 推理依据与来源、`confidence`、`needs_review` 标记；无空泛/事后编造注释。
- [ ] **viewer 证据照片**：`viewer.html` 未内嵌全部抽帧画面；内嵌代表性证据照片 ≥16 张（全帧含 HUD，带时间戳/说明/对应事件或节点），覆盖片头/片尾/起终点/道路切换/枢纽/服务区/桥隧/政区或地名切换/实景路牌等。
- [ ] **禁止无数据推测途经点**：所有途经点/起终点/节点/锚点均有 `source` + 坐标证据（OSM/国内地图 POI/实景路牌/HUD 读数），未把行政区中心、城市中心或几何中点当作实际途经点；附录写明证据与误差。
- [ ] **禁止未核实穿过 HUD 地区 POI**：HUD 显示的地区/地名仅作线索；每个经过的县市/地名均经画面路牌/出口/匝道/桩号或 OSM 路网核实后才进入路线，未直接连到/穿过该地区行政中心或 POI；无法核实者标 `needs_review`。
- [ ] **低置信度必须画面识别推断**：低置信度/缺失/冲突路段不得插值猜测补全；须通过画面路牌/出口卡/桥隧名牌/里程碑/匝道/地标或 OSINT 交叉核实并记录证据；不能确认者禁止以“已确认”提交。
- [ ] **提交前逐项审查确认**：路线/节点/锚点/事件/逐帧审计/证据照片逐项人工复核，审查记录与复核人/日期写入 `SOURCE_NOTES.md` 与 `frame_audit.jsonl`；门禁脚本（clean/check/qc）全部通过后才可提交。
- [ ] **最高分辨率下载**：已使用可获得最高分辨率流（记录 qn/分辨率/编码/帧率/码率/时长校验；存在 4K/1080P60 时必须选最高）；优先 `yt-dlp`，回退 `bili_download --list` 选最高流并记录原因；禁止 720P/480P 等降级下载；`ffprobe` 校验分辨率与时长完整无截断。
- [ ] **凭证安全**：仓库任何文件（含文档/日志/脚本/示例/截图）不得包含 API Key、Cookie、Token 等敏感信息。

## 0. 视频类型与采集证据（按适用 profile 检查）

- [ ] 已记录视频类型及判定依据；高速 POV HUD 专用规则没有套用到普通视频/其他类型。类型或 HUD 语义不明时已先询问用户。
- [ ] 试点处理了用户要求的最短适用分 P；若该分 P 不是高速 POV HUD，已先确认策略而非擅自替换。
- [ ] 片头不计入路线、里程、事件或 HUD 覆盖；实际行程开始的原视频时间已记录，片头分界不清时已询问。
- [ ] 对适用高速 POV HUD，在 ≤0.4 s 逐帧审阅基础上使用原画面百米读数；对标号变化区间进行二分/定向复核，逐个保存出现的标号证据。
- [ ] 每个跳号均有前帧、后帧、中间回查帧和说明；已查证道路跳号/重置，未核实者标 `needs_review`，未补造编号。
- [ ] 同一里程下，其他作者 HUD 字段的每次已观察变化（出现/消失/内容变化）也有单独完整帧；未把“区间端点一样”当作无短暂变化证明。最大探测间隔及未能排除的区间均已记录。
- [ ] 保存的完整帧均可回查原视频时间；全画面 OCR 的目标限于作者 HUD，OCR 候选已对原画面复核，未将道路实景 OCR 混入 HUD。
- [ ] 可用弹幕已记录原文、时间、来源及与邻近 HUD/帧的匹配容差；弹幕仅作辅助，不自动代替或覆盖 HUD。
- [ ] 网络核验记录查询词、来源标题/URL、日期和匹配依据；未用网页信息编造视频中未出现的 HUD/坐标。
- [ ] 并行切段保留原视频偏移且复核接缝；CPU 长期高于 95% 时已降并发/暂停。

## A. 数据完整性与契约

- [ ] `dataset.json` 含顶层键 `dur / route / sec / segdefs / anchors / events / part2 / meta / qc / nodes`。
- [ ] `sec` 各数组长度 = `dur + 1`；`route.s` 单调不减且 `route.s[0] = 0`。
- [ ] `sec.s` 在 `[0, route.s[-1]]` 内；`sec.lat/lon` 与 `sec.s` 在 `route` 上严格对应（随机抽 5 秒复核）。
- [ ] 所有坐标均为 **WGS-84 / EPSG:4326**；不存在未转换的 GCJ-02 / BD-09（抽查 `raw_crs` 与坐标落点是否在路网上）。
- [ ] 每条节点/锚点/事件都有 `source` 与 `raw_crs`；缺失 `source` 的条目按 `hud` 计并在 `qc.source_breakdown` 中体现。
- [ ] `segdefs` 的 `lo/hi` 覆盖 `[0, route.s[-1]]` 无缺口、无重叠（最后一段 `hi` 可 ≥ 总里程）。

## B. 质量门禁（硬性）

- [ ] **分 P 接缝**：`qc.seam_gap_km ≤ 0.05`；`qc.seam_evidence` 记录了接缝两侧锚点与证据；不达标须回溯。
- [ ] **跨高速 / 跨铁路节点**：使用折线几何交点求值（`02 --intersect` 或等价），`route.json.crossings` 有 `s_route`；**禁止**用首尾弦长近似。
- [ ] **HUD 跳变**：道路切换窗口前后 HUD 里程跳变点已识别（`qc.hud_outliers`），跳变瞬间读数未被直接绑定为出口/服务区锚点；命中锚点已标 `suspect` 并降权（`hud_suspect_anchor_count`）。
- [ ] **速度尖峰**：`v > speed_limit_kmh`（默认 90 km/h）的秒数已统计（`qc.speed_spike_count`），`clamp_mode=warn` 时页面/报告必须显式展示；`clip/smooth` 时 `qc.speed_adjustments` 非空且调整后 `speed_spike_count` 归零或说明残留。
- [ ] **置信度**：`conf` 由三维打分（锚点间隔 + 锚点强度 + 速度尖峰惩罚）生成，`qc.conf_distribution` 高/中/低均有区分度（不是单一值刷满）；`conf=2` 不应出现在速度尖峰秒。
- [ ] **OSM 缺失节点**：`missing_osm_nodes.json` 为空，或其中每个节点都已完成“高德 → 百度 → 腾讯 → 官方资料”回退并在 `extra_nodes.json` 记录 `source/raw_crs/verify_note`；仍无解者标 `needs_review` 且 `verify_note` 写清候选与误差。
- [ ] **不编造坐标**：任何节点/锚点都能追溯到 OSM 节点、地图平台 POI、实景路牌或 HUD 读数之一。

## C. 页面与数据一致性（自动生成，无硬编码）

- [ ] `viewer.html` 通过 `05_build_viewer.py` 由 `dataset.json` 注入生成，且同目录已同步生成 `track.gpx` 与 GeoJSON（`track.geojson` / `all.geojson` / `geojson/01..07_*.geojson`）；页面所有统计数字（时长、总里程、分段数、锚点总数、速度峰值、尖峰数、接缝误差、置信度分布、来源统计）与 `dataset.json` 一致。
- [ ] 页面无硬编码的时长 / 里程 / 路由引擎名称（搜索模板中不应出现具体数字常量）。
- [ ] 顶部 eyebrow / hero 统计 / 方法卡 / 质检表 / 页脚 均随数据集变化。
- [ ] 地图：内置高德矢量图与卫星图（含路网注记开关）可正常切换，GCJ-02 路线与底图对齐，亮色 / 暗色模式切换正常（暗色下仅反色矢量底图、不反色路线与文字）；离线内嵌瓦片（如有）或纯底色模式均可正常显示并点击跳转。
- [ ] 速度曲线 `v(t)`：分段背景色、>阈值尖峰红点、点击跳转、当前秒游标均正常。
- [ ] 信息卡显示 **分 P 本地时钟**（如 `Part2 00:45`）与 **剩余里程**，不再显示与路线里程重复的“行程距离”。
- [ ] B 站跳转链接：`p` 与 `t`（分 P 本地秒）计算正确；多分 P 场景下 Part2 的链接应带 `p=2`。
- [ ] 导出按钮：GPX / GeoJSON / CSV 均能下载且内容非空、行数 = `dur+1`（CSV）/ `dur+1` 个 trkpt（GPX）。
- [ ] 逐秒明细表默认采样渲染（全部 / 每 5s / 每 15s / 仅地标），3000+ 行数据不一次性渲染全部行。
- [ ] 键盘：`Space` 播放/暂停、`←/→` ±1 s、`Shift+←/→` ±10 s。
- [ ] 节点/出口列表显示来源徽标（OSM / 高德 / 百度 / 腾讯 / HUD / 实景牌 / 待复核）。

## D. 导出物检查

- [ ] **GeoJSON 必须输出**：`all.geojson` 存在且 feature 数 = `route + route_segment + per_second + anchor + event + node + part2`；`geojson/` 下 01–07 七个分层文件齐全且各自可被 JSON 解析。
- [ ] `all.geojson.metadata.qc_summary` 与 `dataset.qc` 一致（锚点数、速度峰值/尖峰数、接缝误差、置信度分布、来源统计）。
- [ ] `geojson/03_per_second_points.geojson` 点数 = `dur+1`，属性含 `t/part/part_t/s_km/v_kmh/seg/seg_name/conf/bili_url`。
- [ ] 所有 GeoJSON 坐标为 WGS-84、`[lon, lat]` 顺序；属性含 `source`、`raw_crs`。
- [ ] `track.geojson`：1 条 LineString + 事件/节点/强锚点 Point；属性含 `source`、`raw_crs`、`exit_ref`、`pile_km`、`verify_note`（如有）。
- [ ] `track.gpx`：`<trkpt lat lon><time>` 数量 = `dur+1`；`<wpt>` 含关键地标。
- [ ] `per_second.csv`：列 `t, part, part_t, s_km, lat, lon, v_kmh, seg_idx, seg_name, conf, bili_url`；`part_t = t − part.start_s`；`bili_url` 正确。
- [ ] `qc_report.md` 已生成，包含时长、里程、锚点、速度尖峰、HUD 跳变、接缝、置信度分布、来源统计、警告/待复核清单。
- [ ] 如交付需要打包：`<bvid>_geojson.zip` 内为 `all.geojson` + `geojson/01..07`（`04_export_gis.py --zip`）。
- [ ] **速度 QC 一致性门禁**：`python scripts/check_qc_report.py --dataset <bvid>_output/dataset.json --report <bvid>_output/qc_report.md` 通过；修改检查器时先运行 `python scripts/check_qc_report.py --selftest`。`warn` 模式仍有尖峰时，`dataset.qc.warnings` 与报告的“警告 / 待复核”必须列出相同尖峰数、阈值和模式，不得显示“无”。

## E. 交付目录

```
<bvid>_output/
├── meta.json
├── frame_plan.json
├── route.json
├── segdefs.json
├── missing_osm_nodes.json
├── dataset.json
├── qc_report.md
├── track.geojson
├── all.geojson
├── geojson/
│   ├── 01_route_segments.geojson
│   ├── 02_route_line.geojson
│   ├── 03_per_second_points.geojson
│   ├── 04_anchors.geojson
│   ├── 05_events.geojson
│   ├── 06_nodes.geojson
│   └── 07_part2.geojson
├── track.gpx
├── per_second.csv
├── <bvid>_geojson.zip（--zip 时）
└── viewer.html
```

## 通用高速 HUD 版式补充检查（无 0.1km 读数 / 加速视频）

- [ ] 抽帧时间基准 `f_0001.jpg → t=0`、`t=(i-1)/fps`，OCR 输出坐标已还原为整帧原始像素。
- [ ] 粗采样 + 切换窗口 0.5s 定向复采已覆盖所有离散状态切换（出口通过/限速/区县/BGM/服务区/桥隧/收费站）。
- [ ] 右下卡片、左上方向牌/并行提示、BGM 胶囊、顶部横幅的出现区间已用像素特征或逐帧核对精确到 0.5s；短暂卡片（3–5s）未漏。
- [ ] 顶部区县横幅全文用分块放大 OCR + 原帧逐字核对；OCR 原文与通行写法不同处已注明（如“秦赢政”）。
- [ ] 左侧大数字语义已核实（剩余里程 km 需与轨迹里程 Pearson r≈1、RMSE 1–2km），未误当车速；`marks100` 未编造。
- [ ] 加速倍速来源（画面/简介/估算）已写入 `meta.playback_speed`、`playback_speed_estimated`、`speed_note`；`sec.v` 与 `sec.v_raw_video_kmh` 关系正确，`qc` 速度阈值按实际车速口径。
- [ ] HUD 出口号/名称与 OSM 不一致时两套口径均保留（`osm` + `verify_note`）；OSM 缺失节点标估计依据与误差，不编造坐标。
- [ ] 如用 `02 --snap-candidates` 自动选了非最近车道，waypoints 的 `note` 中有记录；02 输出长度与人工核对一致。
- [ ] `05 --clean --check` 通过且 `viewer.html` 与 `track.gpx/GeoJSON` 使用同一清洗版数据集；浏览器实测页面无 JS 报错、关键秒 HUD 行数据正确。
- [ ] 交付目录打包 zip 并用 `zipfile.testzip()` 校验；示例/产物未提交到 `main` 分支。
