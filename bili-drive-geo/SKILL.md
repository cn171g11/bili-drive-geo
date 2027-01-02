---
name: bili-drive-geo
description: 把 B 站行车记录仪/实拍驾驶视频（支持多分 P 合并）复原为逐秒地理信息数据集与单文件离线 HTML 查看器。适用于用户给出 B 站 BV 号（或本地视频）、要求“行车视频/驾驶 POV/高速全程/路线轨迹复原/逐秒定位/地理信息数据集/里程牌与出口目录/离线路线 HTML”等场景。多模态识别（路牌、地标、分 P 接缝、起终点）与多源核验由 Agent 完成，几何计算、坐标转换、插值求解、质检、GIS 导出与 HTML 注入由 scripts/ 下确定性 Python 脚本完成。
---

# bili-drive-geo

## 铁律（强制规定，2027-01-02 起生效，优先级高于本文后续一切冲突描述）

以下 7 条为不可违反的交付铁律；与旧 SOP/旧示例/旧配置冲突时，一律以本铁律为准，不满足者不得提交 `example` 分支：

1. **抽帧间隔 ≤ 0.4 秒（硬性）**：全片（含片头、片尾、过渡、黑场）必须按 ≤0.4 s 的间隔抽帧（等效帧率 ≥2.5 fps）；**严禁**任何大于 0.4 s 的抽帧间隔或跳段抽样。需要捕捉瞬时变化时进一步加密。抽帧记录须写明 fps/步长、覆盖的时间区间与帧数，可验证无缺口。
2. **每一帧必须看完并留下 OSINT 注释**：对每条按 ≤0.4 s 抽出的帧逐帧审阅（不得只抽样看关键帧），产出逐帧审计文件 `frame_audit.jsonl`（每行至少含：`t`、帧文件/证据 key、HUD 全部字段状态、画面内容/路牌/地标/环境观察、OSINT 推理依据与来源、`confidence`、疑点/待核标记）。画面内容注释必须基于画面识别与 OSINT 推理（路牌、出口/服务区/桥隧名、桩号、建筑/地貌/天气/昼夜、车流等），不得用模板空话或事后猜测填充；看不清的字段必须标 `needs_review`。
3. **viewer.html 证据照片规则**：`viewer.html` **不得内嵌全部抽帧画面**；但必须内嵌**不少于 16 张有代表性的证据照片**（带时间戳、画面说明、与事件/节点的对应关系），覆盖片头/片尾/起点/终点/主要道路切换/枢纽/服务区/桥隧/地名或政区切换/实景路牌等关键节点；照片须来自上述 ≤0.4 s 抽帧并保留原始全帧（含 HUD），不得用示意图、地图截图或生成图冒充。
4. **严禁无数据推测途经点**：没有坐标/路网/画面证据时，**严禁**把行政区中心、城市中心点、几何中点或臆测点当作实际途经点、起终点或锚点；每个途经点/节点必须能追溯到 OSM 节点/关系、高德/百度/腾讯 POI、实景路牌或 HUD 读数之一，并记录 `source`、`raw_crs`、证据帧/查询依据与误差。
5. **严禁未核实即穿过 HUD 显示的地区 POI**：HUD 显示的省/市/县/区名或地名只能作为线索；**未经过画面路牌、出口/互通、匝道几何、里程/桩号或 OSM 路网核实时，严禁**把路线直接连到或穿过该地区的行政中心/POI（如县城、市中心、景区点）；必须核实车辆实际所在道路并记录核验方式与不确定性。
6. **低置信度必须靠画面识别推断路线**：当 OSM/坐标/锚点存在缺失、冲突或低置信度时，**严禁**凭经验或插值猜测补全；必须通过识别画面（路牌/出口卡/服务区/桥隧名牌/里程碑/车道与匝道/地标等）与 OSINT 多源交叉核实后推断路线，无法确认的路段/节点标 `needs_review` 并禁止以“已确认”交付。
7. **提交前逐项审查确认**：每个数据集在提交前必须完成“逐帧审计 + 路线/节点/锚点/事件/证据照片”的逐项人工复核确认（审查记录写入 `SOURCE_NOTES.md`/`qc_report.md`/`frame_audit.jsonl` 的复核字段），并跑通 `clean_dataset.py --check`、`05_build_viewer.py --clean --check`、`check_qc_report.py`；未经审查确认的数据严禁提交。
8. **最高分辨率下载（硬性）**：下载视频**严禁**为节省带宽/时间而选用低分辨率或低码率流；必须使用该视频**能够获取到的最高分辨率**（同分辨率下优先最高码率/原始帧率，如存在 4K/1080P60 必须选最高；默认 1080P AVC 仅在确无更高分辨率时使用），并在 `meta.json`/`SOURCE_NOTES.md` 记录实际选用的流（qn/分辨率/编码/帧率/带宽/时长校验）。工具**优先使用 `yt-dlp`**（最高画质 `bv*+ba/b` 或 `-f bestvideo+bestaudio`）；若 B 站页面/接口被 412 风控或 yt-dlp 不可用，回退 `scripts/bili_download.py --list` 枚举全部流并选择最高分辨率流（必要时再选最高码率编码），并在说明中如实记录回退原因；不得以工具受限为由降级到 720P/480P 及以下。下载后必须用 `ffprobe` 校验实际分辨率与完整时长（禁止截断文件进入抽帧审计）。

> 说明：铁律第 1 条的“≤0.4 s 抽帧”约束的是**视频抽帧与逐帧审计**；允许在已逐帧审计的基础上对 HUD/路牌做变化触发 OCR 或人工复核，但不得以“变化触发”为由跳看未审阅的帧。viewer 仅内嵌代表性证据照片（≥16 张），全部逐帧审计记录保存在 `frame_audit.jsonl` 与抽帧缓存/证据目录中，不整体塞入 HTML。
> 凭证/API Key 等敏感信息一律不得写入仓库（包括文档、脚本、日志、示例），仅可经环境变量或本地临时配置使用。

## 原则

- **先识别视频类型，再选采集策略**：高速 POV、普通行车记录、固定机位/城市道路和带作者叠加 HUD 的视频不能互相套用同一套抽样规则。视频类型或 HUD 语义不清时先询问用户，不推断有加速、里程牌或详细 HUD。
- **Agent 负责**：按视频类型看视频（抽帧/路牌/地标/分 P 接缝/起终点/作者 HUD）、多源核验（OSM 优先，缺失时高德→百度→腾讯→官方资料）、判断锚点强弱。
- **脚本负责**：几何拼接、累计里程、折线交点、坐标系转换、PCHIP 插值、速度尖峰/HUD 跳变检测、置信度打分、GIS 导出、HTML 注入。**不要让模型心算坐标或里程。**

## 输入 / 输出契约

- 输入：`--bvid BVxxxxxxxx`（可加 `--video p1.mp4 p2.mp4`）或本地视频 + 分 P 时长。
- 输出目录统一为 **`<bvid>_output/`**（本地视频无 BV 号时为 `drive_output/`）：

```
<bvid>_output/
├── meta.json / frame_plan.json        # 01
├── route.json / segdefs.json / missing_osm_nodes.json / crossings.json   # 02
├── dataset.json / qc_report.md        # 03
├── track.geojson / all.geojson / geojson/01..07_*.geojson   # 04（GeoJSON 必须输出）
├── track.gpx / per_second.csv         # 04
└── viewer.html                        # 05
```

- `dataset.json` 完全向后兼容参考 HTML 的 `window.__DATA__`（`dur/route/sec/segdefs/anchors/events/part2`）并扩展 `meta/qc/nodes/anchor_details`，字段定义见 [references/schema.md](references/schema.md)。
- **交付必须同时输出 GeoJSON**：`all.geojson`（全量合并，feature 带 `layer`）+ `geojson/` 分层（路线分段、路线、逐秒点、锚点、事件、节点、part2）；需要打包时用 `04_export_gis.py --zip` 生成 `<bvid>_geojson.zip`。

## 标准 7 步 SOP

1. **元数据与采集计划** — `python scripts/01_fetch_meta.py --bvid <BV> --parts "1:0-2326,2:2327-3387"`（离线加 `--offline-manifest --durations ...`），得到 `meta.json`（含 `part_offsets`）与 `frame_plan.json`（含 `part_t`/`global_t`/`bili_url`）。在线元数据默认走 B 站 Web API（带浏览器头+buvid3，抗 412），失败再回退 yt-dlp（`--meta-source auto|api|yt-dlp`）；下载 1080p 视频流用 `scripts/bili_download.py --bvid <BV> --list` / `--qn 80 --codec avc`。`01` 的 15 s / 4 s 仅为历史通用路线锚点计划，**不再满足铁律第 1 条**；实际处理必须按 ≤0.4 s 间隔全片抽帧并逐帧审计（`frame_audit.jsonl`），见“铁律”与 §“高速 POV HUD 采集配置”。
2. **视觉地标 / HUD 识别** — 按视频类型执行对应采集 profile。一般路面重建可读实景路牌；作者已清晰标注高速 POV HUD 时，按 §“高速 POV HUD 采集配置”保存完整视频帧并对所选帧全画面 OCR，但只把作者 HUD 字段作为提取目标。产出 `anchors.json`、`events.json`、`nodes.json`（每条带 `source` / `raw_crs` / 可选 `exit_ref` / `pile_km` / `verify_note`）；运行 `scripts/ocr_clean.py` 清洗 OCR 错字并核查编号混用（规则见 landmark_rules.md §4）。
3. **路线骨架与节点核验** — `python scripts/02_osm_snap_route.py --osm road.json --waypoints wp.json --extra-nodes extra.json --intersect rails.json --outdir <bvid>_output`：OSM 优先；分幅高速/单向匝道默认每点取最多 6 个候选吸附点并按『可达+路径最短』自动选车道（`--snap-candidates 6`，`1` 为旧最近点行为），解决邻点吸附到对向车道导致的绕圈/不连通；`missing_osm_nodes.json` 中的节点按 **高德→百度→腾讯→官方资料** 回退查询，写入 `extra_nodes.json`（`raw_crs` 非 EPSG:4326 会自动经 `scripts/coord_transform.py` 转 WGS-84）后重跑，直到缺失清单清零或全部标 `needs_review`。
4. **强/弱锚点对齐与加密** — 强锚点=出口/互通/服务区/枢纽/桥隧/铁路交汇/大型路口/分 P 接缝/起终点（`strength:2`）；弱锚点可 15 s 巡检插值（`strength:1`），但抽帧与逐帧审计必须 ≤0.4 s；低置信度路段不得依赖插值猜测，必须用画面识别路牌/出口/桩号等补强强锚点并记录证据（见铁律）。
5. **轨迹求解与质检** — `python scripts/03_solve_trajectory.py --route route.json --anchors anchors.json --events events.json --segdefs segdefs.json --meta meta.json --hud hud.json --max-speed 90 --clamp-mode warn --outdir <bvid>_output`：PCHIP 插值、HUD 跳变检测、速度尖峰、三维置信度、接缝误差，输出 `dataset.json` + `qc_report.md`。加速视频用 `--playback-speed <倍速>`（缺省读取 `meta.playback_speed`）自动把 `sec.v` 折算为实际驾驶车速并保留 `sec.v_raw_video_kmh`，`--max-speed` 按实际车速口径判断尖峰；`--keep-video-speed` 可保留视频时间速度。锚点 `strength` 支持 ≥2 统一按强锚点(2)，`note/suspect` 原样透传到 `anchor_details`。
6. **GIS 导出（含 GeoJSON 全量交付）** — `python scripts/04_export_gis.py --dataset <bvid>_output/dataset.json --outdir <bvid>_output --zip`：输出 `all.geojson`、`geojson/01_route_segments…07_part2.geojson`（分层）、`track.geojson`（兼容视图）、`track.gpx`、`per_second.csv`，`--zip` 另打包 `<bvid>_geojson.zip`。
7. **输出 HTML（内置高德矢量/卫星瓦片 + 亮/暗模式）并同步导出 GPX 与 GeoJSON** — `python scripts/05_build_viewer.py --dataset <bvid>_output/dataset.json --out <bvid>_output/viewer.html --check`（`--clean` 时会把清洗后的数据集写出为 `*_cleaned.json` 并被 GIS 导出使用，可用 `--cleaned-dataset-out` 指定）（携带 HUD 扩展目录 `marks100`/`exits`/`hudTop`/`objects` 等时务必先清洗并加 `--clean --check`，同时输出 `ocr_clean_report.json` 与 `ocr_review_queue.json`；清洗在 `dataset_compat.normalize_dataset` 之前执行，也可用 `scripts/clean_dataset.py --dataset ... --output ... --check` 单独执行）。模板内置高德矢量图（`webrd0x style=8`）与卫星图（`webst0x style=6` + 可选路网注记 `style=8`）切换，前端自动执行 `WGS-84 → GCJ-02` 对齐并支持亮色 / 暗色模式；联网环境可加 `--fetch-tiles amap_vec,amap_sat --tile-zooms 10,12,13` 直接把瓦片 base64 内嵌进单文件 HTML，或用 `--tiles-dir` / `--tiles-sat-dir` 注入本地瓦片。当 `dataset.json` 携带 HUD 扩展目录时，查看器自动追加“路线分段与关键节点 / 百米里程牌目录 / 里程预告·出口·服务区·枢纽 / 路牌标识与警告标识目录 / 画面 HUD 叠加信息总表”以及地图百米点/路牌叠加，字段缺省时对应区块隐藏；`scripts/dataset_compat.py` 自动归一化标准布局与 HUD 扩展布局（`meta.dur`、`sec.km`、`segdefs.km0/km1`、0..1 置信度等），可用 `--title` 覆盖页面标题。**默认自动联动 `04_export_gis.py`**，在 HTML 同目录同步写出 `track.gpx`、`track.geojson`、`all.geojson`、`geojson/01..07_*.geojson` 与 `per_second.csv`（加 `--zip-gis` 可一并打包 GeoJSON 压缩包，加 `--skip-gis` 才跳过）。

## 视频类型与高速 POV HUD 采集配置

### A. 类型约束与试点顺序

- 处理前记录类型判定（如高速 POV / 普通行车记录 / 城市道路 / 固定机位），依据为用户说明、标题/描述、视频时长或初始画面。标题只能帮助分类，不能代替画面证据。
- 只有确认视频具有作者叠加的高速 POV HUD 后才启用以下“百米里程 + HUD 状态变化”配置。普通视频不默认加速、不假设存在百米里程或全套 HUD；没有对应 profile 时先问用户。
- 用户要求试点时，先核对列表中最短分 P 的实际时长并选择它。若该分 P 不是已确认的高速 POV HUD 类型，暂停并询问是否仍按该类型规则试点，不能静默改用另一段。
- 片头不属于路线。片头中的示例 HUD、路线预览、地点名称不计入路线、里程、事件或 HUD 覆盖。保留原视频时间戳；从实际行程开始时间建立路线时间轴。分界不清时先询问。

### B. HUD 字段清单

以用户提供的 HUD 样例/视频实际界面为准，逐帧检查画面所有区域，不只看右上角：当前道路及道路编号/盾牌、最近地点/目的地与距离（包括“最近的三个地点”栏）、作者叠加的百米里程信息、小地图、行政区、出口/服务区/枢纽/桥隧及其他信息面板、交通标志/限速、路口详情、其他作者叠加路牌。不要把真实道路场景中的牌面混为作者 HUD 字段；除非该视频 profile 明确要求，否则不对道路实景做 OCR。

### C. 百米标号粗搜与二分捕捉

1. **在 ≤0.4 s 逐帧抽帧与逐帧审阅（铁律 1/2）前提下，仅对 HUD 数字区域做变化触发/定向 OCR**：先逐帧查看全画面，读取右上方小地图左侧“里程信息”区域（以实际视频 HUD 位置为准）的原画面数字；保留 HUD 清晰的完整帧作基准。不要先用 OCR 归一化值代替原数字。
2. 以原画面里程读数的实际变化区间为搜索区间，用二分法递归取中间完整帧，直到每个发生变化的百米标号都被捕捉并能给出原视频时间。原始 OCR 字符串、人工核对值、置信度/疑点和时间都保留；模糊时回看原帧，不猜数字。
3. 若连续采样发现百米标号跳号，立即在前后已知标号之间二分回查中间帧，记录前帧/后帧/中间帧与每帧原始读数。确认是漏采还是道路自身里程跳变、换路/重置；路线本身的跳号必须结合道路编号/作者 HUD 与外部地图或官方资料查证，保留来源与说明，不能自动补号或把不同道路里程拼成单调序列。
4. **百米标号没变但其他 HUD 内容变了也单独留帧**。对每次已观察到的面板/字段变化（出现、消失、文本/数字/道路编号改变）保留一帧完整画面及时间；短暂出现又消失的字段也要记录。不能仅凭区间两端 HUD 相同就断言中间从未变化；需在区间内增加中间探测/缩短探测间隔。若现有采样不足以排除短暂状态，标记“覆盖未证实”的时间区间，不得声称无遗漏。
5. 所有取证图保存**含 HUD 的完整视频帧**，并对选中的完整帧运行全画面 OCR。OCR 结果用于候选识别，最终字段以原始画面核对；仅抽取作者 HUD，不扩展成道路实景识别。
6. 每条 HUD 状态记录至少含 BV、P、原视频 `part_t`、全局 `global_t`（如已有偏移）、原图路径、HUD 区域/字段名、原始 OCR 文本、核对后值、状态变化类型、置信度/复核标记。每个里程值只保留能对应到原图的证据帧；同一个里程下多个 HUD 变化分别记录。

### C2. 通用高速 HUD 工具链（无 0.1km 里程读数也可用）

- 抽帧：`python scripts/hud_ocr.py extract --video <mp4> --outdir <dir> --fps 2.5`（**≥2.5 fps，即间隔 ≤0.4 s，铁律 1；禁止 fps 2/1 或更稀**），约定 `f_0001.jpg → t=0`、`t=(i-1)/fps`。
- 区域 OCR：`python scripts/hud_ocr.py ocr --frames <dir> --region bottom --step 6 --scale 0.85 --workers 2 --out ocr.jsonl`（输出整帧原始像素坐标；时间由帧序号反算）。对粗采样发现的切换时刻，用 `--windows windows.json` 做 0.5s 步长定向复采；全宽顶部横幅用 `--tile 4 --upscale 2`。
- 卡片出现区间：`python scripts/hud_presence.py --frames <dir> --preset ru_green|rl_green|bgm_white|banner_white|tl_white --out runs.json`（在 ≤0.4 s 抽帧上做像素特征检测，再对区间中段 OCR 核对；逐帧审阅不得省略）。
- 左侧大数字需先判定语义：若标定为『剩余里程 km』且与轨迹里程强相关（r≈1），记录到 `sec.remain_km` 与 `qc.hud_remain_check`，禁止当车速；无 HUD 0.1km 读数则 `marks100=[]`。
- 详细流程、难点与失败对照见 [references/hud_pipeline.md](references/hud_pipeline.md)。

### D. 弹幕时间线匹配与网络查证

- 弹幕可能提示出口、桥隧、地点、路线或里程。可抓取弹幕出现的原视频时间、原文和可用来源标识，并与相邻完整帧/HUD 时间匹配；记录时间容差和匹配依据。
- 弹幕只是辅助线索，不能替代原画面 HUD，也不能因弹幕文字靠近某一帧就自动绑定为同一事件。考虑弹幕延迟、错别字、玩笑和错误信息；与 HUD 冲突时保留冲突并以原画面为主，必要时标 `needs_review`。
- 允许网络查询验证弹幕或 HUD 提到的道路、出口、桥隧等信息。记录查询关键词、来源标题/URL、查询日期、匹配依据和误差；网络资料只能核实，不得反向编造视频未显示的 HUD 或坐标。

### E. 资源与并行

- 允许按分 P 或互不重叠的时间段切分任务并行处理，也可由多个 Agent 负责不同片段；切段需记录原视频时间偏移，并在接缝处复核，避免重复/遗漏。
- 并发数应按设备实时负载控制，避免 CPU 长期高于 95%；接近该阈值或影响网络/系统响应时降低并发或暂停。不要为追求速度而同时启动过多 OCR/解码任务。
- 试点先校准实际 OCR/采样成本与字段覆盖，报告估算时间和资源使用；只有试点输出格式和覆盖检查通过后再扩大范围。

## 多源地理信息查询与回退（硬性）

- 确定道路名称/编号、高速出口编号与名称、服务区、枢纽互通、桥梁隧道、桩号、行政区边界：**优先 OpenStreetMap（Overpass / OSM 矢量）**。
- 若 OSM **无对应节点 / 名称编号缺失 / 疑似过期 / 与实景路牌冲突**，**必须**继续查询**高德、百度、腾讯**等国内地图平台交叉核验（可用搜索/API/网页方式），不得留空或仅凭 HUD 里程粗估落点。
- 国内地图坐标入库前**必须**经 `scripts/coord_transform.py` 转为 **WGS-84（EPSG:4326）**：高德/腾讯 `GCJ-02`、百度 `BD-09`。
- 每条节点/锚点/事件显式记录 `source`（`osm`/`amap`/`baidu`/`tencent`/`real_sign`/`hud`/`needs_review`）与 `raw_crs`（`EPSG:4326`/`GCJ-02`/`BD-09`）；多源无唯一匹配标 `needs_review` 并写误差说明，**严禁编造坐标**。

## 硬性质量门禁（不达标须回溯）

| 门禁 | 要求 | 检查位置 |
|---|---|---|
| 分 P 接缝 | `seam_gap_km ≤ 0.05`，且记录接缝证据 | `qc.seam_gap_km` / `qc.seam_evidence` |
| 跨高速/跨铁路 | 必须**折线几何交点求值**，严禁弦长近似 | `02 --intersect` → `route.json.crossings` |
| HUD 切换跳变 | 切换窗口前后跳变点去抖/过滤，禁止把切换瞬间错值绑定到出口/服务区 | `qc.hud_outliers` / `hud_suspect_anchor_count` |
| 速度峰值 | 超过道路等级限速阈值（默认 90 km/h）须预警或 `clip/smooth`，不得静默 | `qc.speed_spike_count` / `speed_adjustments` |
| 置信度 | 三维打分：锚点间隔 + 锚点强度 + 局部速度异常 | `qc.conf_distribution` / `sec.conf` |
| 页面文案 | 统计数字（锚点总数、时长、分段数、出口条目等）由 `dataset.json` 自动生成，禁止硬编码无数据支撑的帧数、分 P 数、OSM 节点数、锚点数 | `viewer_template.html` 无数字常量；`clean_dataset.py --check --html` |
| 逐帧审计与证据照片（铁律） | 抽帧间隔 ≤0.4 s 无缺口；`frame_audit.jsonl` 逐帧注释齐全；`viewer.html` 仅内嵌代表性证据照片且数量 ≥16（非全部抽帧）；每个途经点/节点有证据、无行政中心点猜测、无未核实 HUD 地区 POI 穿越 | `frame_audit.jsonl` / `evimg/`（≥16 张）/ `meta.frame_audit` / 人工复核记录 |
| OCR 与跨表一致性 | HUD 文本经清洗与多帧投票；无法确认编号的面板不加 `出口 ?` 也不编造号码，列入 `sec.top_suspect` 与复核队列；`hudTop/limits/regions/exits/segdefs` 与逐秒 `sec` 完全一致 | `scripts/clean_dataset.py --check` / `05_build_viewer.py --clean --check` |

完整交付前检查见 [references/qa_checklist.md](references/qa_checklist.md)。

## 脚本清单

| 脚本 | 作用 |
|---|---|
| `scripts/coord_transform.py` | GCJ-02 / BD-09 / WGS-84 精确双向转换（单点 + JSON/GeoJSON/CSV 批量 + `--selftest`） |
| `scripts/ocr_clean.py` | 四层通用 OCR 处理：正则归一化、路线先验模糊匹配、多帧时序投票、待复核队列 `ocr_review_queue.json`（+ `--selftest`） |
| `scripts/ocr_multiscale.py` | 三遍多尺度切片 OCR（全图+放大+10%重叠分块，关闭语言纠错防路名改错；源自 `geo-sleuth` MIT） |
| `scripts/cn_poi_lookup.py` | 免 API Key 多源国内 POI 兜底查询（360地图 `GCJ-02→WGS-84` + OSM Nominatim + 百度建议，源自 `geo-sleuth` MIT） |
| `scripts/cn_clue_lookup.py` | 离线查询全国车牌简称、座机区号与行政区划（`assets/cn_data/`，辅助交叉核验政区走廊） |
| `scripts/track_align.py` | 外部 GPX/GeoJSON 轨迹时间偏移自动对齐（支持倍速）与停留/断录区分（独立实现） |
| `scripts/visual_anchor_match.py` | 跨视频两阶段视觉锚点复用（dHash+直方图全局检索 + OpenCV ORB/RANSAC 几何核验） |
| `scripts/streetview_links.py` | 为待复核节点生成 OSM / Panoramax / Mapillary / 高德 / 百度五平台核验链接（自动偏转坐标系） |
| `scripts/bili_download.py` | 下载 B 站视频流（DASH/MP4，仅标准库；浏览器头+buvid3 抗 412，`try_look=1&fourk=1&fnval=4048` 取 1080P，默认 AVC；支持 `--list/--qn/--codec/--audio/--selftest`） |
| `scripts/hud_ocr.py` | 高速 POV HUD 抽帧 + 区域 OCR（预设区域、粗采样、`--windows` 0.5s 定向复采、`--tile/--upscale` 横幅分块、多进程；坐标统一为整帧原始像素、时间 `t=(i-1)/fps`；`--selftest`） |
| `scripts/hud_presence.py` | 像素特征检测 HUD 卡片/横幅/BGM 胶囊出现区间（0.5s 粒度；预设 `ru_green/rl_green/bgm_white/banner_white/tl_white`；`--selftest`） |
| `scripts/01_fetch_meta.py` | 元数据、分 P 偏移、抽帧计划（支持 `--offline-manifest`；在线默认 B 站 Web API 失败回退 yt-dlp，`--meta-source auto\|api\|yt-dlp`） |
| `scripts/02_osm_snap_route.py` | 路网拼接、累计里程、折线交点求值、缺失节点清单 |
| `scripts/03_solve_trajectory.py` | PCHIP 轨迹求解、HUD 跳变/速度尖峰、置信度、质检报告 |
| `scripts/check_qc_report.py` | 速度尖峰统计、阈值、模式与报告/数据集警告一致性门禁（含 `--selftest`） |
| `scripts/04_export_gis.py` | GeoJSON / GPX / CSV 导出（读取时自动归一化扩展布局） |
| `scripts/clean_dataset.py` | 数据集级 OCR 清洗（HUD 尖峰剔除、预告面板错字/编号/距离清洗、拆出 `sec.bridge`、待核 `sec.top_suspect` 与复核队列）、`hudTop/limits/regions/exits/segdefs` 跨表一致重建、`--check`（dataset + HTML 硬编码文案门禁）及参考 HTML 修正版生成（仅标准库，幂等） |
| `scripts/05_build_viewer.py` | 生成内置高德矢量/卫星瓦片、亮暗主题与 HUD 扩展目录区块的单文件 `viewer.html`（支持 `--fetch-tiles` 离线内嵌与 `--title`，`--clean` 生成前清洗、`--check` 交付门禁），并默认同步输出 `track.gpx` 与 GeoJSON（`--skip-gis` 可跳过） |
| `scripts/dataset_compat.py` | `dataset.json` 兼容归一化：标准布局 ↔ HUD 扩展布局（`meta.dur`、`sec.km`、`segdefs.km0/km1`、浮点置信度、缺失坐标补齐） |

## 参考文档

- [references/schema.md](references/schema.md) — `dataset.json` 完整 Schema、单位、坐标系、`source` 枚举、中间文件
- [references/landmark_rules.md](references/landmark_rules.md) — 强/弱锚点判定、采样加密、OSM 缺失回退（高德→百度→腾讯→官方）、OCR 清洗
- [references/qa_checklist.md](references/qa_checklist.md) — 交付前必查项
- [references/hud_pipeline.md](references/hud_pipeline.md) — 高速 POV HUD 采集流水线（抽帧/OCR/窗口复采/像素区间/大数字语义核对/倍速/踩坑对照）
