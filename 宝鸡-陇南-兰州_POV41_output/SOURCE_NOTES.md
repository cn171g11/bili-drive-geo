# BV1oe2vzfEMJ《跨区自驾POV No.41：宝鸡→陇南→兰州（陕西省宝鸡市渭滨区→甘肃省兰州市七里河区）》重审数据说明（2027-01-02）

## 1. 口径
- 视频：BV1oe2vzfEMJ（跨区自驾POV No.41：宝鸡→陇南→兰州），单 P，实际时长 5746.457s（数据集 dur=5746s）
- 路线：Overpass OSM 高速/国道有向图 Dijkstra（G85/S28/S10/S60/G7011/G567/G8513/G75 + links）+ OSM link + OSRM 城市段，总长 **716.67 km**（片头约 717km，差 -0.05%）；路线途经点为 OSM 道路几何/作者高德短链起终点，**无行政区中心或城市中心 POI waypoint**
- 倍速：片头信息卡明确标注“后期 5.0X 加速”（非估算）
- HUD：顶部黄框（政区）+白框（道路/状态）；右上盾牌徽标+绿色服务区/停车区提醒卡+限速圆牌+小地图；底部 48 站固定进度条（每站盾牌+圆点+站名，红标位于槽位居中）；左上水印；无 0.1km 里程/速度数字

## 2. 最高分辨率下载与校验
- 优先尝试 yt-dlp：{"cmd": "yt-dlp --no-playlist --skip-download --print ...", "returncode": 1, "stdout": "", "stderr": "ERROR: [BiliBili] 1oe2vzfEMJ: Unable to download webpage: HTTP Error 412: Precondition Failed (caused by <HTTPError 412: Precondition Fail
- 回退原因：yt-dlp 访问 B 站网页/接口失败（HTTP 412 风控或不可用），回退 bili_download.py 枚举全部流并取最高分辨率/最高码率流
- 实际选用流：{"tool": "bili_download.py", "qn": 80, "qn_label": "1080P", "codec": "avc", "codecid": 7, "codec_str": "avc1.640032", "width": 1920, "height": 1080, "fps": 30.0, "bandwidth_mbps": 3.45}
- ffprobe 校验：1920×1080 @ 30/1 fps，h264，时长 5746.457438s（完整无截断）

## 3. 重审处理链（≤0.4s 逐帧全片审计）
1. 全片 2.5fps（步长 0.4s）流式解码共 **14367 帧**（t=0–5746.4s；视频尾 5746.457s，尾部补帧 1 帧，尾部间隔 0.057s ≤0.4s）。
2. 每帧：画面特征（亮度/蓝天/云白/植被/灰路面/帧差/切换）+ 帧哈希 + 底部进度条红标 x 坐标（红色像素带 y≈967–980 原片坐标映射）+ HUD 区域掩码。
3. HUD 状态：顶部黄/白框、右上盾牌/服务区卡/限速圆牌逐状态 1080p 裁剪 OCR 复核旧逐秒底稿（verify_hud.json）；底部红标逐帧检测槽位跳变 → 47 站过站时刻（2.5fps ±0.4s，与旧 0.5s 值差 ≤0.4s）。
4. Overpass API（OpenStreetMap `highway=motorway_junction`，2027-01-02 查询）对 48 个站点坐标逐一 100m 内检索核验（node id/name/ref/距离），结果写入 nodes/exits 并在 meta.route_verify 汇总。
5. 锚点重建：**删除旧 646 个 10s 均匀线性插值弱锚点**；仅保留起终点/视频边界 + Overpass 直接 name/ref 核验通过的站点强锚点（共 38 个，强 35 / 弱 3）；未核验站点仅保留在 exits/nodes 并标 needs_review。
6. `03_solve_trajectory.py --playback-speed 5.0 --max-speed 130 --clamp-mode warn` 重算轨迹/质检；`05_build_viewer.py --clean --check --zip-gis --evimg-dir evimg` 重建 viewer/GIS/zip。
7. 证据照片 `evimg/` 共 **24 张**全帧 1080p（含 HUD、时间戳、画面说明、对应事件/节点），viewer 仅内嵌代表性照片（不嵌全部抽帧）。

## 4. 逐帧审计统计
- `frame_audit.jsonl` 行数 = **14367**（2.5fps，0–5746.4s，尾部间隔 0.057s）
- 相位：片头 0–10s（非路线）；行车 10–5731s；片尾 5731–5746s（淡出/BGM/End 卡，非路线）
- 行车段逐帧 HUD：政区 14 段、道路/盾牌 13 段、限速 76 段、服务区卡相位 22 段、站点进度槽位 0–47（47 次过站）
- HUD 状态复核：政区 14/14；盾牌/道路 12/13；限速 66/70（另 4 段旧底稿不符已按多帧复核修正/标 needs_review）；服务区卡相位 17/22；站点节点 OSM 命中 42/48、直接 name/ref 通过 34/48
- 证据照片：24 张（`evidence.json` + `evimg/`）

## 5. 站点/节点核验结果（Overpass 2027-01-02）
- needs_review 站点（不作为锚点）：#10 李家河（未找到 OSM motorway_junction 节点；旧核验备注含投影/校准/插值/未显示等不确定项）; #11 栗川（OSM 节点名称“”与站名“栗川”不一致；旧核验备注含投影/校准/插值/未显示等不确定项）; #15 纸坊（OSM 节点名称“”与站名“纸坊”不一致；旧核验备注含投影/校准/插值/未显示等不确定项）; #18 望子关（未找到 OSM motorway_junction 节点；旧核验备注含投影/校准/插值/未显示等不确定项）; #22 武都（OSM 节点名称“”与站名“武都”不一致；旧核验备注含投影/校准/插值/未显示等不确定项）; #26 宕昌东（OSM 节点名称“临江铺”与站名“宕昌东”不一致；旧核验备注含投影/校准/插值/未显示等不确定项）; #35 路园（OSM 节点名称“”与站名“路园”不一致；旧核验备注含投影/校准/插值/未显示等不确定项）; #38 玉井（OSM 节点名称“临洮南”与站名“玉井”不一致；旧核验备注含投影/校准/插值/未显示等不确定项）; #39 玉井（未找到 OSM motorway_junction 节点；旧核验备注含投影/校准/插值/未显示等不确定项）; #40 高家堡（未找到 OSM motorway_junction 节点；旧核验备注含投影/校准/插值/未显示等不确定项）; #43 辛店（OSM 节点名称“”与站名“辛店”不一致；旧核验备注含投影/校准/插值/未显示等不确定项）; #44 安家嘴（OSM 节点名称“”与站名“安家嘴”不一致；旧核验备注含投影/校准/插值/未显示等不确定项）; #47 兰州南（未找到 OSM motorway_junction 节点；旧核验备注含投影/校准/插值/未显示等不确定项）; #48 晏家坪（未找到 OSM motorway_junction 节点）
- 终点站晏家坪：片尾 5731s 淡出，片中未显示驶过（needs_review，位置取 OSRM 城市段终点）。
- 分段：12 段（沿用旧分段并同步至新 sec.seg 整数秒区间）

## 6. 数据统计（dataset.qc）
- 总里程 716.67 km；分段 12；事件 166；节点 48；锚点 38（强 35）
- 速度（已除以 5×）：最高 128.6 km/h，平均 89.8 km/h，阈值 130，尖峰 0；置信度 {'high': 356, 'mid': 5331, 'low': 60}
- 来源统计：{'osm': 112, 'amap': 0, 'baidu': 0, 'tencent': 0, 'hud': 41, 'needs_review': 19, 'real_sign': 2, 'video_boundary': 2}

## 7. 已知局限（诚实披露）
1. HUD 政区/盾牌/限速/服务区卡相位边界沿用旧逐秒底稿（原 5s OCR，时间边界 ±5s；已逐状态 1080p OCR 抽核标签，未确认项在 regions/limits/hudTop/objects.json 标 needs_review）；底部 48 站过站时刻由本次 2.5fps 进度条红标逐帧检测重算（±0.4s）。
2. 48 站中 OSM 节点核验直接 name/ref 通过 34 站，其余 14 站（无 OSM 节点/无名互通/投影校准/名称不一致/片尾未过站）标 needs_review，且不作为锚点；详见 meta.route_verify.stations_needs_review。
3. 倍速 5.0× 来自片头信息卡明确标注（非估算）；sec.v 已按 5× 折算；按新强锚点 PCHIP 求解后速度尖峰 0 个（阈值 130 km/h，clamp-mode=warn，未静默修改，详见 qc_report.md）。
4. 无 0.1km 里程读数 marks100=[]；逐秒位置为起终点/已核验站点强锚点间沿 OSM 路线的 PCHIP 求解，非 HUD 里程读数；站间细部车速/匝道绕行误差未逐秒测量。
5. 未抓取弹幕/评论/BGM；实景路牌仅保留旧人工核对的两块（出口80 临洮、G75 终点/进入市区牌）及片头/片尾卡；signs 其余为空。

## 8. 审查确认记录（铁律 7）
- 审查日期：2027-01-02；执行：TRAE Agent（多模态关键帧复核 + 脚本逐帧特征/红标检测 + 1080p OCR 抽核 + Overpass 核验）
- [x] 全片 ≤0.4s 抽帧无缺口（14367 帧，尾部 0.057s）
- [x] 逐帧审阅注释 `frame_audit.jsonl`（行数=14367）
- [x] viewer 仅内嵌代表性证据照片 24 张（≥16，全帧含 HUD）
- [x] 删除无证据均匀插值弱锚点；锚点/节点有 source/raw_crs/verify_note/Overpass 证据；未使用行政区中心/未核实 POI
- [x] 未核实站点/终点/HUD 状态标 needs_review，不静默补全
- [x] 最高分辨率流下载与 ffprobe 校验；凭证/API Key 未写入仓库
- [x] `clean_dataset.py --check` / `05_build_viewer.py --clean --check` / `check_qc_report.py` 已运行
