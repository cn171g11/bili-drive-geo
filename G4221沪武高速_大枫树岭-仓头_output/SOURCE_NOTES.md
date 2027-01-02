# BV1aNB9BAEgS《【走出大别山 横贯皖中南！234km湖北界至无为】G4221沪武高速 S11巢黄高速(大枫树岭隧道~仓头服务区)自驾行车记录〔POV995〕（大枫树岭隧道→仓头服务区，G4221沪武高速）（重审：2.5fps 逐帧审计版）》重审数据说明（2027-01-02）

## 1. 口径
- UP 主：RDS_小霸王；单 P，视频实际时长 1639.28s（数据集 dur=1640s，t=0…1640）
- 路线： 途经点：黄冈市G4221沪武高速(30.80269,115.86064)；安庆市G4221沪武高速(30.91103,116.82587)；芜湖市S11巢黄高速(31.37690,117.95246)；GCJ-02→WGS-84 转换后重算/核验；GCJ-02→WGS-84 转换后重算/核验
- 路线全长 **234.29 km**（1011 顶点，OSRM/OSM；作者简介记录里程 234.4 km）
- 路线审计修正：候选A/旧路线 253.51 km（较作者 234.4 km 多 8.15%）——高德短链终点（31.376329,117.951483，仓头服务区侧）落在对向车道/服务区一侧，OSRM 越过终点至前方无为东互通（17）掉头后折返 8.8 km 再回到终点，多计 19.22 km；重审按“首次经过终点附近（≤0.5km）处 + 短链终点坐标”截断折返段，路线修正为 **234.29 km**（-0.05% vs 作者 234.4 km）。HUD 片尾下一出口卡「17 无为东站」至片尾仍显示、未通过（t=1569.6–1612.8s 后进入仓头服务区卡），按核验规则标 needs_review、不作锚点/节点，不猜其位置。
- 倍速：简介未标注，按系列惯例估算 5.0×（playback_speed_estimated=true）；按 OSM 出口锚点区间校核：折算后区间均速约 106.0 km/h，全程平均 104.0 km/h
- HUD：顶部白字绿描边政区牌；左下路名牌（高速盾牌+方向+英文名；匝道/服务区阶段显示「匝道 Ramp」/「XX服务区」）；中下“下一出口”白卡 + 限速圆牌（匝道/服务区阶段隐藏）；右上/左侧水印；无 0.1km 里程、无速度表、无小地图

## 2. 最高分辨率下载与校验（铁律 8）
- 优先尝试 `yt-dlp`：{"cmd": "yt-dlp --no-playlist --skip-download --print ...", "returncode": 1, "stdout": "", "stderr": "ERROR: [BiliBili] 1aNB9BAEgS: Unable to download webpage: HTTP Error 412: Precondition Failed (caused by <HTTPError 412: Precondition Failed>)\n"}
- 回退原因：yt-dlp 访问 B 站网页/接口失败（HTTP 412 风控或不可用），回退 bili_download.py 枚举全部流并取最高分辨率/最高码率流
- 实际选用流：{"tool": "bili_download.py", "qn": 80, "qn_label": "1080P", "codec": "avc", "codecid": 7, "codec_str": "avc1.640032", "width": 1920, "height": 1080, "fps": 30.0, "bandwidth_mbps": 4.2}
- ffprobe 校验：1920×1080 @ 30/1 fps，h264，时长 1639.28s，819.9 MB（完整无截断）

## 3. 重审处理链（≤0.4s 逐帧全片审计）
1. 全片 2.5fps（步长 0.4s）流式解码共 **4099 帧**（t=0–1639.2s；视频尾 1639.28s，尾部补帧 1 帧，尾部间隔 0.08s ≤0.4s）。
2. 逐帧计算画面特征（亮度/蓝天/云白/植被/灰路面/帧差/切换）与帧哈希，写入 `frame_audit.jsonl`（每帧一行：t / 帧 key / 帧哈希 / HUD 全字段 / 画面观察 / OSINT 推理来源 / confidence / needs_review / 复核标记）。
3. HUD 状态提取：顶部政区（640 帧白填色+绿描边二值化 rec-only OCR 每 2.4s 周期+掩码触发，聚类去噪+2.5fps 掩码模板边界细化 ±0.4s，逐状态 1080p 裁剪复核）；左下路名牌/下一出口卡/限速圆牌（二值文字掩码逐帧分段，逐状态 1080p 裁剪 RapidOCR 复核，OCR 误字按离线行政区词典 + OSM 名称核正并保留原始读数）。
4. 出口核验：Overpass API（OpenStreetMap `highway=motorway_junction`，2027-01-02 查询）取路线 600m 内节点，按 HUD 出口编号/站名/路线顺序匹配并投影到路线；匹配结果写入 `anchors.json`（强锚点）与 `exits.json`/`nodes.json`。**未匹配或仅编号匹配但名称不符者如实标注 needs_review，不作锚点/节点。**
5. 锚点：仅起终点（作者简介高德路线短链解析坐标，source=amap）+ OSM 核验出口通过时刻（source=osm，strength=2）；**不再使用任何 5s/15s 匀速线性插值锚点，不使用行政区中心/几何中心/未核实 POI**。锚点 21 个（强 19 / 弱 2），区间折算车速校核见 `meta.route_verify.anchor_interval_check`。
6. `03_solve_trajectory.py --playback-speed 5 --max-speed 130 --clamp-mode warn` → 轨迹/质检（PCHIP）；`05_build_viewer.py --clean --check --zip-gis --evimg-dir evimg` 重建 viewer/GIS/zip。
7. 证据照片：`evimg/` 共 **20 张**全帧 1080p 照片（含 HUD、时间戳、画面说明、对应事件/节点），viewer 仅内嵌这些代表性照片（不内嵌全部抽帧）。

## 4. 逐帧审计统计
- 抽帧帧率 2.5fps，步长 0.4s，帧数 **4099**，覆盖 0–1639.2s；`frame_audit.jsonl` 行数 = 4099
- 相位：片头 0–7.2s（非路线）；行车 7.2–1629.2s；片尾 1629.2–1640s（非路线，若有）
- 行车区间内逐帧 HUD 状态：政区 6 段；路名牌/卡片 13 段；下一出口卡 19 个出口（含隐藏间隔）；限速 5 个非空变化段
- 置信度：字段 confidence 由 03 sec.conf + 当前 HUD 状态 OCR 分数综合；needs_review 帧在 `frame_audit.jsonl` 中 `rv=review`
- 证据照片：20 张（`evidence.json` + `evimg/`）

## 5. 出口/节点核验结果（Overpass 2027-01-02）
- 路线 600m 内 OSM `motorway_junction` 节点：25 个；HUD 出口 19 个，其中 OSM 匹配 17 个、needs_review 2 个
- needs_review 清单：['494 桐城南枢纽：未匹配到 OSM motorway_junction（Overpass 2027-01-02 查询无对应节点/name/ref）；位置为轨迹推算，needs_review', '17 无为东站：未匹配到 OSM motorway_junction（Overpass 2027-01-02 查询无对应节点/name/ref）；位置为轨迹推算，needs_review']
- 锚点统计：21（强 19 / 弱 2）；来源 {'video_boundary': 2, 'amap': 2, 'osm': 17}
- 路线与 HUD 出口顺序核验：全部单调一致

## 6. 数据统计（来自 dataset.qc）
- 总里程 234.29 km；分段 4 段；事件 36；节点 19；锚点 21
- 速度（已除以 5×）：最高 131.1 km/h，平均 102.8 km/h，阈值 130，尖峰 9；置信度 {'high': 192, 'mid': 1436, 'low': 13}
- 来源统计：{'osm': 51, 'amap': 6, 'baidu': 0, 'tencent': 0, 'hud': 16, 'needs_review': 1, 'real_sign': 0, 'video_boundary': 2}

## 7. 已知局限（诚实披露）
1. 倍速 5× 为系列惯例估算（作者简介未显式标注；playback_speed_estimated=true）。位置由出口强锚点锁定；sec.v/区间车速按 5× 折算，若实际倍速不同仅影响速度数值比例。
2. needs_review / 待核项：494 桐城南枢纽：未匹配到 OSM motorway_junction（Overpass 2027-01-02 查询无对应节点/name/ref）；位置为轨迹推算，needs_review；17 无为东站：未匹配到 OSM motorway_junction（Overpass 2027-01-02 查询无对应节点/name/ref）；位置为轨迹推算，needs_review
3. 无 0.1 km 里程 HUD 读数：marks100=[]；逐秒位置为强锚点（OSM 出口/起终点）之间沿 OSRM 路线的 PCHIP 求解，非 HUD 里程读数；出口间细部车速/匝道绕行误差未逐秒测量。
4. 未对实景路牌/里程碑/桥隧名牌做 OCR（signs=[]）；objects 仅 HUD 静态/动态卡片与片头片尾；未抓弹幕/评论/BGM。
5. OCR/画面识别由 1080p 原帧裁剪复核 + 多帧一致性/词典纠错完成；匝道/服务区卡期间下一出口卡隐藏，逐帧审计如实记录为隐藏，出口通过时刻按卡片切换/隐藏起点判定（±0.4s）。

## 8. 审查确认记录（铁律 7）
- 审查日期：2027-01-02；执行：TRAE Agent（多模态关键帧复核 + 脚本逐帧特征/OCR + Overpass 交叉核验）
- [x] 全片 ≤0.4s 抽帧无缺口（4099 帧，0–1639.2s，尾部 0.08s）
- [x] 逐帧审阅注释 `frame_audit.jsonl`（行数=4099，含 HUD/画面/OSINT/confidence/needs_review）
- [x] viewer 仅内嵌代表性证据照片 20 张（≥16，全帧含 HUD）
- [x] 锚点/节点均有 source/raw_crs/verify_note 可追溯证据；无行政区中心/几何中心/匀速插值锚点
- [x] 未匹配/低置信度项已标 needs_review，未静默补全
- [x] 最高分辨率流下载与 ffprobe 校验；凭证/API Key 未写入仓库
- [x] `clean_dataset.py --check` / `05_build_viewer.py --clean --check` / `check_qc_report.py` 已运行（见下方及 qc_report.md）
