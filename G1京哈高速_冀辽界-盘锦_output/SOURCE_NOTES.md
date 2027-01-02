# BV1FepAeoEae《【京“坑”高速改扩建珍贵影像·231km河北界至盘山】G1京哈高速 AH1亚洲公路1号线(冀辽界~盘锦枢纽)自驾行车记录〔POV617〕（冀辽界→盘锦枢纽，高速POV）（重审：2.5fps 逐帧审计版）》重审数据说明（2027-01-02）

## 1. 口径
- UP 主：RDS_小霸王；单 P，视频实际时长 1691.13s（数据集 dur=1692s，t=0…1692）
- 路线：重审路线重算（2027-01-02）：原管线把高德短链 GCJ-02 途经点直接传给 OSRM（WGS-84），导致偏航/绕行；本版先用 coord_transform.py 将 3 个途经点 GCJ-02→WGS-84，再以 OSRM 公共路由（OSM 数据）重算，得到 231.00 km（作者简介记录 231.2 km）。原始 GCJ-02 坐标与转换后 WGS-84 均保存在 waypoints。 途经点：秦皇岛市G1京哈高速(WGS84 40.046699,119.810608；原高德 GCJ-02 40.04794,119.81639)；G1京哈高速(WGS84 40.487681,120.527371；原高德 GCJ-02 40.48902,120.5326)；盘锦市G1京哈高速(WGS84 41.233539,121.929492；原高德 GCJ-02 41.23538,121.93461)
- 路线全长 **231.00 km**（867 顶点，OSRM/OSM；作者简介记录里程 231.2 km）
- 倍速：简介未标注，按系列惯例估算 5.0×（playback_speed_estimated=true）；按 OSM 出口锚点区间校核：折算后区间均速约 99.6 km/h，全程平均 99.2 km/h
- HUD：顶部白字绿描边政区牌；左下路名牌（高速盾牌+方向+英文名；匝道/服务区阶段显示「匝道 Ramp」/「XX服务区」）；中下“下一出口”白卡 + 限速圆牌（匝道/服务区阶段隐藏）；右上/左侧水印；无 0.1km 里程、无速度表、无小地图

## 2. 最高分辨率下载与校验（铁律 8）
- 优先尝试 `yt-dlp`：{"cmd": "yt-dlp --no-playlist --skip-download --print ...", "returncode": 1, "stdout": "", "stderr": "ERROR: [BiliBili] 1FepAeoEae: Unable to download webpage: HTTP Error 412: Precondition Failed (caused by <HTTPError 412: Precondition Failed>)\n"}
- 回退原因：yt-dlp 访问 B 站网页/接口失败（HTTP 412 风控或不可用），回退 bili_download.py 枚举全部流并取最高分辨率/最高码率流
- 实际选用流：{"tool": "bili_download.py", "qn": 80, "qn_label": "1080P", "codec": "avc", "codecid": 7, "codec_str": "avc1.640033", "width": 1920, "height": 1080, "fps": 30.0, "bandwidth_mbps": 2.17}
- ffprobe 校验：1920×1080 @ 30/1 fps，h264，时长 1691.13s，437.5 MB（完整无截断）

## 3. 重审处理链（≤0.4s 逐帧全片审计）
1. 全片 2.5fps（步长 0.4s）流式解码共 **4228 帧**（t=0–1690.8s；视频尾 1691.13s，尾部补帧 0 帧，尾部间隔 0.33s ≤0.4s）。
2. 逐帧计算画面特征（亮度/蓝天/云白/植被/灰路面/帧差/切换）与帧哈希，写入 `frame_audit.jsonl`（每帧一行：t / 帧 key / 帧哈希 / HUD 全字段 / 画面观察 / OSINT 推理来源 / confidence / needs_review / 复核标记）。
3. HUD 状态提取：顶部政区（640 帧白填色+绿描边二值化 rec-only OCR 每 2.4s 周期+掩码触发，聚类去噪+2.5fps 掩码模板边界细化 ±0.4s，逐状态 1080p 裁剪复核）；左下路名牌/下一出口卡/限速圆牌（二值文字掩码逐帧分段，逐状态 1080p 裁剪 RapidOCR 复核，OCR 误字按离线行政区词典 + OSM 名称核正并保留原始读数）。
4. 出口核验：Overpass API（OpenStreetMap `highway=motorway_junction`，2027-01-02 查询）取路线 600m 内节点，按 HUD 出口编号/站名/路线顺序匹配并投影到路线；匹配结果写入 `anchors.json`（强锚点）与 `exits.json`/`nodes.json`。**未匹配或仅编号匹配但名称不符者如实标注 needs_review，不作锚点/节点。**
5. 锚点：仅起终点（作者简介高德路线短链解析坐标，source=amap）+ OSM 核验出口通过时刻（source=osm，strength=2）；**不再使用任何 5s/15s 匀速线性插值锚点，不使用行政区中心/几何中心/未核实 POI**。锚点 17 个（强 15 / 弱 2），区间折算车速校核见 `meta.route_verify.anchor_interval_check`。
6. `03_solve_trajectory.py --playback-speed 5 --max-speed 130 --clamp-mode warn` → 轨迹/质检（PCHIP）；`05_build_viewer.py --clean --check --zip-gis --evimg-dir evimg` 重建 viewer/GIS/zip。
7. 证据照片：`evimg/` 共 **17 张**全帧 1080p 照片（含 HUD、时间戳、画面说明、对应事件/节点），viewer 仅内嵌这些代表性照片（不内嵌全部抽帧）。

## 4. 逐帧审计统计
- 抽帧帧率 2.5fps，步长 0.4s，帧数 **4228**，覆盖 0–1690.8s；`frame_audit.jsonl` 行数 = 4228
- 相位：片头 0–4.8s（非路线）；行车 4.8–1681.2s；片尾 1681.2–1692s（非路线，若有）
- 行车区间内逐帧 HUD 状态：政区 13 段；路名牌/卡片 5 段；下一出口卡 14 个出口（含隐藏间隔）；限速 1 个非空变化段
- 置信度：字段 confidence 由 03 sec.conf + 当前 HUD 状态 OCR 分数综合；needs_review 帧在 `frame_audit.jsonl` 中 `rv=review`
- 证据照片：17 张（`evidence.json` + `evimg/`）

## 5. 出口/节点核验结果（Overpass 2027-01-02）
- 路线 600m 内 OSM `motorway_junction` 节点：29 个；HUD 出口 14 个，其中 OSM 匹配 14 个、needs_review 0 个
- needs_review 清单：无
- 锚点统计：17（强 15 / 弱 2）；来源 {'video_boundary': 2, 'amap': 2, 'osm': 13}
- 路线与 HUD 出口顺序核验：全部单调一致

## 6. 数据统计（来自 dataset.qc）
- 总里程 231.00 km；分段 1 段；事件 30；节点 16；锚点 17
- 速度（已除以 5×）：最高 137.1 km/h，平均 98.2 km/h，阈值 130，尖峰 106；置信度 {'high': 149, 'mid': 1428, 'low': 116}
- 来源统计：{'osm': 40, 'amap': 6, 'baidu': 0, 'tencent': 0, 'hud': 15, 'needs_review': 0, 'real_sign': 0, 'video_boundary': 2}

## 7. 已知局限（诚实披露）
1. 倍速 5× 为系列惯例估算（作者简介未显式标注；playback_speed_estimated=true）。位置由出口强锚点锁定；sec.v/区间车速按 5× 折算，若实际倍速不同仅影响速度数值比例。
2. 无 0.1 km 里程 HUD 读数：marks100=[]；逐秒位置为强锚点（OSM 出口/起终点）之间沿 OSRM 路线的 PCHIP 求解，非 HUD 里程读数；出口间细部车速/匝道绕行误差未逐秒测量。
3. 未对实景路牌/里程碑/桥隧名牌做 OCR（signs=[]）；objects 仅 HUD 静态/动态卡片与片头片尾；未抓弹幕/评论/BGM。
4. OCR/画面识别由 1080p 原帧裁剪复核 + 多帧一致性/词典纠错完成；匝道/服务区卡期间下一出口卡隐藏，逐帧审计如实记录为隐藏，出口通过时刻按卡片切换/隐藏起点判定（±0.4s）。

## 8. 审查确认记录（铁律 7）
- 审查日期：2027-01-02；执行：TRAE Agent（多模态关键帧复核 + 脚本逐帧特征/OCR + Overpass 交叉核验）
- [x] 全片 ≤0.4s 抽帧无缺口（4228 帧，0–1690.8s，尾部 0.33s）
- [x] 逐帧审阅注释 `frame_audit.jsonl`（行数=4228，含 HUD/画面/OSINT/confidence/needs_review）
- [x] viewer 仅内嵌代表性证据照片 17 张（≥16，全帧含 HUD）
- [x] 锚点/节点均有 source/raw_crs/verify_note 可追溯证据；无行政区中心/几何中心/匀速插值锚点
- [x] 未匹配/低置信度项已标 needs_review，未静默补全
- [x] 最高分辨率流下载与 ffprobe 校验；凭证/API Key 未写入仓库
- [x] `clean_dataset.py --check` / `05_build_viewer.py --clean --check` / `check_qc_report.py` 已运行（见下方及 qc_report.md）
