# BV1Ht421P77i《【175km·横贯浙北！】S12申嘉湖高速(浙江段)(杭垓~浙沪界/白滩港大桥)自驾行车记录〔POV528〕（杭垓→白滩港大桥，S12申嘉湖高速）（重审：2.5fps 逐帧审计版）》重审数据说明（2027-01-02）

## 1. 口径
- UP 主：RDS_小霸王；单 P，视频实际时长 1352.57s（数据集 dur=1353s，t=0…1353）
- 路线：重审路线修正（2027-01-02）：按 HUD 路名牌盾牌/道路名（['S12', 'S32']/['塘麻线', '无名道路', '申嘉湖高速']）从 Overpass 拉取 OSM 3463 条 highway=motorway/trunk/primary/secondary way，按 oneway 构建有向图，Dijkstra 求主线路径 172.39 km（OSM 节点级），起终点用 OSRM 短连接 2.94+6.21 km；原 OSRM 路线 183.13 km → 181.54 km（作者简介记录 175.0 km）。road_usage=[{'refs': ['S12'], 'name': '申嘉湖高速', 'km': 170.44}, {'refs': [], 'name': '', 'km': 1.81}, {'refs': ['S32'], 'name': '申嘉湖高速', 'km': 0.15}] 途经点：湖州市黄麻线(30.56348,119.42428)；S12申嘉湖高速(30.82528,120.06530)；上海市金山区S32申嘉湖高速(30.94772,120.99946)；GCJ-02→WGS-84 转换后重算/核验；GCJ-02→WGS-84 转换后重算/核验
- 路线全长 **176.00 km**（1037 顶点，OSRM/OSM；作者简介记录里程 175.0 km）
- 倍速：简介未标注，按系列惯例估算 5.0×（playback_speed_estimated=true）；按 OSM 出口锚点区间校核：折算后区间均速约 104.1 km/h，全程平均 94.7 km/h
- HUD：顶部白字绿描边政区牌；左下路名牌（高速盾牌+方向+英文名；匝道/服务区阶段显示「匝道 Ramp」/「XX服务区」）；中下“下一出口”白卡 + 限速圆牌（匝道/服务区阶段隐藏）；右上/左侧水印；无 0.1km 里程、无速度表、无小地图

## 2. 最高分辨率下载与校验（铁律 8）
- 优先尝试 `yt-dlp`：{"cmd": "yt-dlp --no-playlist --skip-download --print ...", "returncode": 1, "stdout": "", "stderr": "ERROR: [BiliBili] 1Ht421P77i: Unable to download webpage: HTTP Error 412: Precondition Failed (caused by <HTTPError 412: Precondition Failed>)\n"}
- 回退原因：yt-dlp 访问 B 站网页/接口失败（HTTP 412 风控或不可用），回退 bili_download.py 枚举全部流并取最高分辨率/最高码率流
- 实际选用流：{"tool": "bili_download.py", "qn": 80, "qn_label": "1080P", "codec": "avc", "codecid": 7, "codec_str": "avc1.640033", "width": 1920, "height": 1080, "fps": 30.0, "bandwidth_mbps": 2.75}
- ffprobe 校验：1920×1080 @ 30/1 fps，h264，时长 1352.57s，443.5 MB（完整无截断）

## 3. 重审处理链（≤0.4s 逐帧全片审计）
1. 全片 2.5fps（步长 0.4s）流式解码共 **3382 帧**（t=0–1352.4s；视频尾 1352.57s，尾部补帧 1 帧，尾部间隔 0.17s ≤0.4s）。
2. 逐帧计算画面特征（亮度/蓝天/云白/植被/灰路面/帧差/切换）与帧哈希，写入 `frame_audit.jsonl`（每帧一行：t / 帧 key / 帧哈希 / HUD 全字段 / 画面观察 / OSINT 推理来源 / confidence / needs_review / 复核标记）。
3. HUD 状态提取：顶部政区（640 帧白填色+绿描边二值化 rec-only OCR 每 2.4s 周期+掩码触发，聚类去噪+2.5fps 掩码模板边界细化 ±0.4s，逐状态 1080p 裁剪复核）；左下路名牌/下一出口卡/限速圆牌（二值文字掩码逐帧分段，逐状态 1080p 裁剪 RapidOCR 复核，OCR 误字按离线行政区词典 + OSM 名称核正并保留原始读数）。
4. 出口核验：Overpass API（OpenStreetMap `highway=motorway_junction`，2027-01-02 查询）取路线 600m 内节点，按 HUD 出口编号/站名/路线顺序匹配并投影到路线；匹配结果写入 `anchors.json`（强锚点）与 `exits.json`/`nodes.json`。**未匹配或仅编号匹配但名称不符者如实标注 needs_review，不作锚点/节点。**
5. 锚点：仅起终点（作者简介高德路线短链解析坐标，source=amap）+ OSM 核验出口通过时刻（source=osm，strength=2）；**不再使用任何 5s/15s 匀速线性插值锚点，不使用行政区中心/几何中心/未核实 POI**。锚点 26 个（强 18 / 弱 8），区间折算车速校核见 `meta.route_verify.anchor_interval_check`。
6. `03_solve_trajectory.py --playback-speed 5 --max-speed 130 --clamp-mode warn` → 轨迹/质检（PCHIP）；`05_build_viewer.py --clean --check --zip-gis --evimg-dir evimg` 重建 viewer/GIS/zip。
7. 证据照片：`evimg/` 共 **20 张**全帧 1080p 照片（含 HUD、时间戳、画面说明、对应事件/节点），viewer 仅内嵌这些代表性照片（不内嵌全部抽帧）。

## 4. 逐帧审计统计
- 抽帧帧率 2.5fps，步长 0.4s，帧数 **3382**，覆盖 0–1352.4s；`frame_audit.jsonl` 行数 = 3382
- 相位：片头 0–4.8s（非路线）；行车 4.8–1342.8s；片尾 1342.8–1353s（非路线，若有）
- 行车区间内逐帧 HUD 状态：政区 20 段；路名牌/卡片 15 段；下一出口卡 23 个出口（含隐藏间隔）；限速 3 个非空变化段
- 置信度：字段 confidence 由 03 sec.conf + 当前 HUD 状态 OCR 分数综合；needs_review 帧在 `frame_audit.jsonl` 中 `rv=review`
- 证据照片：20 张（`evidence.json` + `evimg/`）

## 5. 出口/节点核验结果（Overpass 2027-01-02）
- 路线 600m 内 OSM `motorway_junction` 节点：32 个；HUD 出口 23 个，其中 OSM 匹配 16 个、needs_review 7 个
- needs_review 清单：['168 报福站：OSM node/1886350457 name=报福 ref= 距路线 570.5m；匹配 name_exact（OSM 命名节点，距主线 570.5m）；Overpass 2027-01-02 查询 highway=motorway_junction', '118 和平站：OSM node/4710024370 name=和平 ref= 距路线 413.6m；匹配 name_exact（OSM 命名节点，距主线 413.6m）；Overpass 2027-01-02 查询 highway=motorway_junction', '66 南浔南站：OSM node/1978629129 name=南浔南 ref= 距路线 440.9m；匹配 name_exact（OSM 命名节点，距主线 440.9m）；Overpass 2027-01-02 查询 highway=motorway_junction', '61 练市枢纽：OSM node/10905567666 name=练市 ref=10 距路线 1196.0m；匹配 name_exact（OSM 命名节点，距主线 1196.0m）；Overpass 2027-01-02 查询 highway=motorway_junction', '51 濮院站：OSM node/5015745052 name=濮院 ref= 距路线 540.2m；匹配 name_exact（OSM 命名节点，距主线 540.2m）；Overpass 2027-01-02 查询 highway=motorway_junction', '25 油车港站：OSM node/1649156869 name=油车港 ref= 距路线 646.0m；匹配 name_exact（OSM 命名节点，距主线 646.0m）；Overpass 2027-01-02 查询 highway=motorway_junction', '81 朱枫公路站：未匹配到 OSM motorway_junction（Overpass 2027-01-02 查询无对应节点/name/ref）；位置为轨迹推算，needs_review', '路名牌方向 OCR 待核：X322 塘河桥方向 塘麻线 Tangheqiao-Mapikeng Hwy', '路名牌方向 OCR 待核：浙离速 S12 湖州/浦东机场方向 申嘉湖高速 Shanghai-Jiaxing-Huzhou Expwy', '路名牌方向 OCR 待核：浙高速 S12 浦东机场方向 申嘉湖高速 Shanghai-Jiaxing-Huzhou Expwy', '路名牌方向 OCR 待核：高速 S12 浦东机场方向 申嘉湖高速 Shanghai-Jiaxing-Huzhou Expwy', '路名牌方向 OCR 待核：浙高速 S12 浦东机场方向 申嘉湖高速 Shanghai-Jiaxing-Huzhou Expwy', '路名牌方向 OCR 待核：浙离速 S12 浦东机方向 申嘉湖高速 Shanghai-Jiaxing-Huzhou Expwy', '路名牌方向 OCR 待核：沪离速 S32 浦东机场方向 申嘉湖高速 Shanghai-Jiaxing-Huzhou Expwy']
- 锚点统计：26（强 18 / 弱 8）；来源 {'video_boundary': 2, 'amap': 2, 'osm': 16, 'hud': 6}
- 路线与 HUD 出口顺序核验：全部单调一致

## 6. 数据统计（来自 dataset.qc）
- 总里程 176.00 km；分段 4 段；事件 51；节点 12；锚点 26
- 速度（已除以 5×）：最高 185.3 km/h，平均 93.6 km/h，阈值 130，尖峰 83；置信度 {'high': 161, 'mid': 633, 'low': 560}
- 来源统计：{'osm': 42, 'amap': 6, 'baidu': 0, 'tencent': 0, 'hud': 33, 'needs_review': 6, 'real_sign': 0, 'video_boundary': 2}

## 7. 已知局限（诚实披露）
1. 倍速 5× 为系列惯例估算（作者简介未显式标注；playback_speed_estimated=true）。位置由出口强锚点锁定；sec.v/区间车速按 5× 折算，若实际倍速不同仅影响速度数值比例。
2. needs_review / 待核项：168 报福站：OSM node/1886350457 name=报福 ref= 距路线 570.5m；匹配 name_exact（OSM 命名节点，距主线 570.5m）；Overpass 2027-01-02 查询 highway=motorway_junction；118 和平站：OSM node/4710024370 name=和平 ref= 距路线 413.6m；匹配 name_exact（OSM 命名节点，距主线 413.6m）；Overpass 2027-01-02 查询 highway=motorway_junction；66 南浔南站：OSM node/1978629129 name=南浔南 ref= 距路线 440.9m；匹配 name_exact（OSM 命名节点，距主线 440.9m）；Overpass 2027-01-02 查询 highway=motorway_junction；61 练市枢纽：OSM node/10905567666 name=练市 ref=10 距路线 1196.0m；匹配 name_exact（OSM 命名节点，距主线 1196.0m）；Overpass 2027-01-02 查询 highway=motorway_junction；51 濮院站：OSM node/5015745052 name=濮院 ref= 距路线 540.2m；匹配 name_exact（OSM 命名节点，距主线 540.2m）；Overpass 2027-01-02 查询 highway=motorway_junction；25 油车港站：OSM node/1649156869 name=油车港 ref= 距路线 646.0m；匹配 name_exact（OSM 命名节点，距主线 646.0m）；Overpass 2027-01-02 查询 highway=motorway_junction；81 朱枫公路站：未匹配到 OSM motorway_junction（Overpass 2027-01-02 查询无对应节点/name/ref）；位置为轨迹推算，needs_review；路名牌方向 OCR 待核：X322 塘河桥方向 塘麻线 Tangheqiao-Mapikeng Hwy；路名牌方向 OCR 待核：浙离速 S12 湖州/浦东机场方向 申嘉湖高速 Shanghai-Jiaxing-Huzhou Expwy；路名牌方向 OCR 待核：浙高速 S12 浦东机场方向 申嘉湖高速 Shanghai-Jiaxing-Huzhou Expwy；路名牌方向 OCR 待核：高速 S12 浦东机场方向 申嘉湖高速 Shanghai-Jiaxing-Huzhou Expwy；路名牌方向 OCR 待核：浙高速 S12 浦东机场方向 申嘉湖高速 Shanghai-Jiaxing-Huzhou Expwy；路名牌方向 OCR 待核：浙离速 S12 浦东机方向 申嘉湖高速 Shanghai-Jiaxing-Huzhou Expwy；路名牌方向 OCR 待核：沪离速 S32 浦东机场方向 申嘉湖高速 Shanghai-Jiaxing-Huzhou Expwy
3. 无 0.1 km 里程 HUD 读数：marks100=[]；逐秒位置为强锚点（OSM 出口/起终点）之间沿 OSRM 路线的 PCHIP 求解，非 HUD 里程读数；出口间细部车速/匝道绕行误差未逐秒测量。
4. 未对实景路牌/里程碑/桥隧名牌做 OCR（signs=[]）；objects 仅 HUD 静态/动态卡片与片头片尾；未抓弹幕/评论/BGM。
5. OCR/画面识别由 1080p 原帧裁剪复核 + 多帧一致性/词典纠错完成；匝道/服务区卡期间下一出口卡隐藏，逐帧审计如实记录为隐藏，出口通过时刻按卡片切换/隐藏起点判定（±0.4s）。

## 8. 审查确认记录（铁律 7）
- 审查日期：2027-01-02；执行：TRAE Agent（多模态关键帧复核 + 脚本逐帧特征/OCR + Overpass 交叉核验）
- [x] 全片 ≤0.4s 抽帧无缺口（3382 帧，0–1352.4s，尾部 0.17s）
- [x] 逐帧审阅注释 `frame_audit.jsonl`（行数=3382，含 HUD/画面/OSINT/confidence/needs_review）
- [x] viewer 仅内嵌代表性证据照片 20 张（≥16，全帧含 HUD）
- [x] 锚点/节点均有 source/raw_crs/verify_note 可追溯证据；无行政区中心/几何中心/匀速插值锚点
- [x] 未匹配/低置信度项已标 needs_review，未静默补全
- [x] 最高分辨率流下载与 ffprobe 校验；凭证/API Key 未写入仓库
- [x] `clean_dataset.py --check` / `05_build_viewer.py --clean --check` / `check_qc_report.py` 已运行（见下方及 qc_report.md）
