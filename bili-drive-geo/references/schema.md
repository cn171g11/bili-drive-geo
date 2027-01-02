> **新版铁律新增交付物（2027-01-02 起，强制）**：
> - `frame_audit.jsonl`：按 ≤0.4 s（≥2.5 fps）抽出的**每一帧**一行，字段建议：`t`（原视频秒）、`frame`（帧/证据 key 或路径）、`hud`（顶部/底部/叠加字段状态）、`scene`（画面内容：道路/路牌/出口/服务区/桥隧/建筑/地貌/天气/昼夜/车流等观察）、`osint`（OSINT 推理与来源/检索关键词）、`confidence`（0–1 或 high/mid/low）、`needs_review`（bool）、`note`。
> - `evimg/`（或 `evidence/`）：至少 16 张代表性全帧照片（含 HUD、带时间戳），在 `events/nodes/objects` 或 `evidence.json` 中引用；`viewer.html` 只内嵌这些代表性照片，**不得内嵌全部抽帧**。
> - 路线/节点/锚点的每个途经点须在 `source/raw_crs/verify_note` 中给出可追溯证据；禁止用行政区中心/几何中心作为无证据途经点。
>
# 数据契约与 Schema（bili-drive-geo）

本文件定义 `dataset.json`（即查看器 `window.__DATA__`）的完整字段、单位、坐标系约定与 `source` 枚举。
`dataset.json` **完全向后兼容**参考 HTML 的 `window.__DATA__`（顶层键 `dur` / `route` / `sec` / `segdefs` / `anchors` / `events` / `part2`），并向外扩展 `meta` / `qc` / `nodes` / `anchor_details`。
另支持 HUD 逐帧复原布局的可选扩展字段（`marks100` / `signs` / `exits` / `hudTop` / `regions` / `limits` / `objects` 等，见 §14）；`scripts/dataset_compat.py` 会在 04 / 05 读取时自动归一化两种布局。

---

## 1. 顶层结构

| 键 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `dur` | int | 是 | 视频总时长（秒）。逐秒数组长度为 `dur + 1`（下标 = 全局秒 0…dur） |
| `route` | object | 是 | 路线折线，见 §2 |
| `sec` | object | 是 | 逐秒解，见 §3 |
| `segdefs` | array | 是 | 分段定义，见 §4 |
| `anchors` | array | 是 | 里程锚点 `[[t, s], ...]`，按 t 升序、s 单调不减 |
| `events` | array | 是 | 地标 / 事件，见 §5 |
| `part2` | array | 否 | 续集要点（向后兼容）：`[{t, s, title, desc}]`，无分 P 时为 `[]` |
| `meta` | object | 否（扩展） | 元数据，见 §6 |
| `qc` | object | 否（扩展） | 质检指标，见 §7 |
| `nodes` | array | 否（扩展） | 节点 / 出口 / 服务区清单，见 §8 |
| `anchor_details` | array | 否（扩展） | 锚点明细（强度 / 来源 / 是否可疑），见 §9 |

### 单位约定

| 量 | 单位 | 说明 |
|---|---|---|
| 时间 `t` | 秒（s） | 合并分 P 后的**全局秒**，从 0 开始；分 P 本地秒 = `t - part.start_s` |
| 里程 `s` | 千米（km） | 沿 `route` 折线的累计里程，起点 `s[0] = 0` |
| 经纬度 | 度（°） | **WGS-84 / EPSG:4326**，顺序 `[lon, lat]`（GeoJSON）或分开的 `lat` / `lon` 数组 |
| 速度 `v` | km/h | 由 `Δs/Δt × 3600` 计算（逐秒中心差分）；若给出视频加速倍率（`--playback-speed` 或 `meta.playback_speed`），自动除以倍率折算为实际驾驶车速 |
| 速度 `v_raw_video_kmh` | km/h | 未折算的视频时间推进速度（原值保留，便于复核倍速折算） |
| 置信度 `conf` | 2 / 1 / 0 | 2=高，1=中，0=低 |
| 锚点强度 `strength` | 2 / 1 | 2=强锚点（地标/出口/互通/桥隧/接缝等精确点位），1=弱锚点（巡检插值点）。输入允许任意 ≥2 的数值（统一记 2 并写 warning）；仅省略/0 时才按间隔自动推断，不再覆盖显式强度 |

---

## 2. `route`

```json
{
  "lat": [29.4855, 29.4858, "..."],
  "lon": [105.77955, 105.77915, "..."],
  "s":   [0.0, 0.0511, "..."],
  "j":   26.47
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `lat` / `lon` | number[] | 路线折线顶点（WGS-84） |
| `s` | number[] | 顶点累计里程（km），单调不减，`s[0]=0` |
| `j` | number | 关键节点里程（km）。02 脚本默认写总里程；可用 `--seam-name` / `--j` 指定分 P 接缝或枢纽处里程（参考数据中 `j=26.47` 即接缝附近双龙路口） |

02 脚本输出的 `route.json` 还附带 `length_km`、`engine`、`waypoints`、`crossings`、`missing`、`vertex_count`，供 03 使用；`dataset.route` 只保留 `lat/lon/s/j` 四个键以兼容参考 HTML。

---

## 3. `sec`（逐秒解）

```json
{
  "s":    [0.0, 0.001, "..."],
  "lat":  [29.4855, 29.485508, "..."],
  "lon":  [105.77955, 105.77954, "..."],
  "v":    [4.8, 4.8, "..."],
  "seg":  [0, 0, "..."],
  "conf": [2, 2, "..."]
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `s` | number[] | 逐秒累计里程（km），长度 `dur+1` |
| `lat` / `lon` | number[] | 逐秒坐标（WGS-84），由 `s(t)` 在 `route` 折线上线性内插 |
| `v` | number[] | 逐秒估算速度（km/h），`v ≥ 0`；有倍速时已折算为实际驾驶速度（见 §6 `playback_speed`） |
| `v_raw_video_kmh` | number[] | （扩展，03 起始终输出）未折算的视频时间推进速度（km/h），`v = v_raw_video_kmh / 倍速` |
| `seg` | int[] | 所在分段下标（对应 `segdefs`） |
| `conf` | int[] | 置信度 2/1/0，见 §7.3 三维打分 |
| `district` / `limit` / `shield` / `top` / `bridge` / `hud` 等 | 字符串数组 | HUD 扩展字段（可选，见 §14）；`hud` 在 G92 面板版式为 0.1km 数值序列，在通用 HUD 版式为文本摘要 |

---

## 4. `segdefs`

```json
[{"name": "双龙西路", "short": "双龙西路", "color": "#e74c3c", "lo": 0.46, "hi": 1.253, "desc": "..."}]
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `name` | string | 路段全名 |
| `short` | string | 短名（时间轴 / 图例 / 徽标用） |
| `color` | string | 十六进制颜色（`#rrggbb`） |
| `lo` / `hi` | number | 该路段在 `route.s` 上的起止里程（km）；最后一段 `hi` 可为 99 或总里程 |
| `desc` | string | 说明（来源、way id、判定依据等） |

---

## 5. `events`

```json
{
  "t": 15,
  "title": "起点叠加：成渝公路·双桥中学",
  "desc": "画面叠字……",
  "kind": "anchor",
  "source": "real_sign",
  "raw_crs": "EPSG:4326",
  "exit_ref": "80",
  "pile_km": "K44+500",
  "verify_note": "OSM way 51716527 匝道起点",
  "img": "ev_01"
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `t` | 是 | 全局秒 |
| `title` / `desc` | 是 | 标题与说明 |
| `kind` | 是 | `start` / `end` / `anchor` / `landmark` / `info` / `warning` / `exit` / `junction` / `service` / `bridge` / `tunnel` / `city` 等；`start/end/anchor/landmark/node/exit/junction/service/bridge` 会在地图上生成标注点 |
| `source` | 否 | 数据来源，见 §10；缺省按 `hud` 统计 |
| `raw_crs` | 否 | 原始坐标系，见 §11；缺省 `EPSG:4326` |
| `exit_ref` | 否 | 高速出口编号（如 `"80"`、`"1437"`） |
| `pile_km` | 否 | 桩号（如 `"K44+500"`） |
| `verify_note` | 否 | 核验说明 / 误差说明 |
| `img` | 否 | 证据图 key（对应 `window.__EVIMG__`） |

---

## 6. `meta`

```json
{
  "bvid": "BV1ZJU8zDEkZ",
  "title": "双桥中学 → 永川（两集合并）",
  "record_date": "2026-05-24",
  "parts": [
    {"p": 1, "start_s": 0, "end_s": 2326, "duration_s": 2327},
    {"p": 2, "start_s": 2327, "end_s": 3387, "duration_s": 1061}
  ],
  "part_offsets": [0, 2327],
  "crs": "EPSG:4326",
  "route_engine": "osm+valhalla",
  "speed_warn_kmh": 90
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `bvid` | string | B 站 BV 号；本地视频可为空 |
| `title` | string | 视频标题 |
| `record_date` | string | 拍摄日期 `YYYY-MM-DD`（可空） |
| `parts` | array | 分 P 列表：`p` 为 B 站分 P 序号（从 1 起），`start_s`/`end_s` 为**全局秒**闭区间，`duration_s = end_s - start_s + 1` |
| `part_offsets` | int[] | 各分 P 起始全局秒（= `parts[i].start_s`） |
| `crs` | string | 固定 `"EPSG:4326"`（WGS-84） |
| `route_engine` | string | 路线来源标识：`osm` / `osm+valhalla` / `osrm` / `amap+osm` 等 |
| `speed_warn_kmh` | number | 速度预警阈值（与 `qc.speed_limit_kmh` 一致） |
| `playback_speed` | number | 视频加速倍率（如 4 / 6 / 8；默认 1.0）。03 求解时自动读取并折算 `sec.v`；可用 `--playback-speed` 覆盖或 `--keep-video-speed` 保留视频时间速度 |
| `playback_speed_estimated` | bool | 倍速是否为估算值（画面/简介未标注时置 true，并在 `speed_note` 说明） |
| `speed_note` | string | 速度口径说明（倍速来源、是否估算、`sec.v` 与 `sec.v_raw_video_kmh` 关系） |
| `desc` | string | 视频简介（01 在线获取时写入） |
| `hud_layout` | string | 可选：`panel_v1`=G92 面板版式（`sec.hud` 为数值桩号序列）；省略时按 `sec.hud` 是否数值自动判定 |
| `qc_summary` | object | 可选：`dur_s/total_km/official_km/osm_note` 等摘要 |

> 查看器的 B 站跳转链接由 `meta.bvid` + `meta.parts` 自动计算：`https://www.bilibili.com/video/<bvid>?p=<p>&t=<分P本地秒>`。

---

## 7. `qc`

```json
{
  "dur_s": 3387,
  "total_km": 33.272,
  "anchor_count": 352,
  "strong_anchor_count": 147,
  "weak_anchor_count": 205,
  "anchor_interval_median_s": 9.0,
  "max_speed_kmh": 112.9,
  "mean_speed_kmh": 35.3,
  "speed_limit_kmh": 90.0,
  "speed_spike_count": 71,
  "speed_spikes": [{"t": 455, "v_kmh": 90.2, "s_km": 1.94}],
  "speed_spike_windows": [{"t0": 455, "t1": 460, "max_v_kmh": 93.9}],
  "speed_spikes_before_clamp": 71,
  "clamp_mode": "warn",
  "speed_adjustments": [],
  "seam_gap_km": 0.0003,
  "seam_evidence": [{"seam_t": 2326, "part_prev": 1, "part_next": 2,
                      "anchor_prev": {"t": 2326, "s": 26.42},
                      "anchor_next": {"t": 2327, "s": 26.42},
                      "v_local_kmh": 0.9, "gap_km": 0.0003}],
  "hud_outlier_count": 0,
  "hud_outliers": [],
  "hud_suspect_anchor_count": 0,
  "source_breakdown": {"osm": 0, "amap": 0, "baidu": 0, "tencent": 0, "hud": 430, "needs_review": 0, "real_sign": 0},
  "conf_distribution": {"high": 605, "mid": 2108, "low": 675},
  "missing_osm_nodes": [],
  "warnings": []
}
```

### 7.0 倍速与 HUD 剩余里程核对（扩展）

| 字段 | 说明 |
|---|---|
| `qc.playback_speed` / `qc.speed_scale_applied` | 使用的倍速与折算系数（`--keep-video-speed` 时 scale=1） |
| `qc.v_raw_video_max_kmh` / `qc.v_raw_video_mean_kmh` | 视频时间推进速度的最大/均值（km/h） |
| `qc.speed_note` | 口径说明（与 `meta.speed_note` 一致） |
| `qc.hud_remain_check` | 当画面大数字实为『剩余里程 km』时的核对结果：`{samples, pearson_r, rmse_km, mean_offset_km, max_abs_offset_km}`；`pearson_r` 接近 1 方可确认口径 |
| `qc.hud_sampling` | 画面信息采集口径摘要（抽帧 fps、OCR 步长、定向复采窗口数、像素特征检测等） |
| `qc.screen_info_checks` | 画面信息跨表一致性检查说明（列表） |

### 7.1 速度尖峰
- 定义：`v[t] > speed_limit_kmh`（默认 90 km/h；高速场景可用 `--max-speed 120`）。
- `speed_spikes` 最多保留 300 条（完整数量见 `speed_spike_count`）；`speed_spike_windows` 为连续尖峰窗口。
- `--clamp-mode`：
  - `warn`：仅标记，不改 `sec`（`speed_spike_count` 仍 > 0，由页面与质检报告显式展示）。
  - `clip`：在尖峰窗口（±`--spike-margin` 秒）内对逐秒增量做注水限幅，保持窗口总位移不变。
  - `smooth`：限幅后再对窗口内增量做 3 点滑动平均并重新限幅（同样保持总位移）。
  - `speed_adjustments` 记录每个被调整窗口的 `t0/t1/spike_t0/spike_t1/excess_km/shift_after_km/mode`。

### 7.2 HUD 跳变与接缝
- `hud_outliers`：由 `--hud` 输入的 HUD 里程序列与 `s(t)` 对比产生，`reason` 取值：
  - `switch_jump`：单步变化 |Δ| > 5 km（道路切换 / 里程重置）
  - `jump_back`：单步回退 < −0.15 km
  - `jump`：|Δhud − Δs| 明显偏离
  - `rate`：折算速率超过限速 1.35 倍或低于 −45 km/h
- 位于跳变点 ±2 s 内且 `source=hud` 的锚点被标 `suspect`、强度降为 1（`hud_suspect_anchor_count`），不参与高置信度打分。
- `seam_gap_km`：各分 P 接缝误差的最大值。接缝误差 = |s(下段首锚点) − (s(上段末锚点) + v_local·Δt)|，`v_local` 取上段末锚点与前一个锚点的局部速度。门限 `≤ 0.05 km`。

### 7.3 置信度三维打分
```
gap_score      = 3 (最近锚点 ≤2s) / 2 (≤5s) / 1 (≤8s) / 0 (其余)
strength_score = 2 (前后锚点均强) / 1 (一侧强) / 0 (均弱或缺失；suspect 锚点按弱计)
penalty        = 2 (处于速度尖峰 ±margin 秒窗口内)
score = gap_score + strength_score - penalty
conf  = 2 (score ≥ 4)；1 (score ≥ 2)；0 (其余)
若 v[t] > speed_limit_kmh 则强制 conf = 0
```

---

## 8. `nodes`（节点 / 出口 / 服务区 / 地标）

```json
{
  "t": 147.3,
  "s": 35.45,
  "name": "嘉兴枢纽（出口 80）",
  "kind": "junction",
  "lat": 30.77832,
  "lon": 120.91876,
  "source": "osm",
  "raw_crs": "EPSG:4326",
  "exit_ref": "80",
  "pile_km": "K79+300",
  "verify_note": "OSM 步云互通节点；视频 t=146 实景牌“出口80 嘉兴/杭州｜G92 宁波｜G1521 苏州”"
}
```

| 字段 | 说明 |
|---|---|
| `t` / `s` | 全局秒 / 路线里程（至少给一个；给 `t` 可由 `sec` 反查 `s`） |
| `name` | 节点名（出口名 / 服务区名 / 地标名） |
| `kind` | `exit` / `service` / `junction` / `landmark` / `bridge` / `tunnel` / `city` 等 |
| `lat` / `lon` | 可选；WGS-84。缺省时用 `s`（或 `t`）在路线上内插 |
| `source` | 数据来源，见 §10 |
| `raw_crs` | 原始坐标系，见 §11（坐标已转 WGS-84，此字段保留原始值） |
| `exit_ref` / `pile_km` / `verify_note` | 可选扩展 |

---

## 9. `anchor_details`

```json
[{"t": 2326, "s": 26.42, "strength": 2, "source": "real_sign", "raw_crs": "EPSG:4326", "name": "双龙路口前排队", "suspect": false}]
```

- 与 `anchors`（`[[t, s], ...]`）一一对应，供导出强锚点与统计来源。
- 输入 `anchors.json` 支持两种形式：
  - `[[t, s], ...]`（弱/强由局部间距推断：相邻间隔 ≤5 s 视为强锚点）；
  - `[{"t":..,"s":..,"strength":2,"source":"osm","raw_crs":"EPSG:4326","name":".."}, ...]`。

---

## 10. `source` 枚举

| 值 | 含义 | 典型场景 |
|---|---|---|
| `osm` | OpenStreetMap（Overpass / OSM 矢量 / OSM 路由引擎） | 道路几何、motorway_junction 出口节点、服务区、行政区界 |
| `amap` | 高德地图（GCJ-02，入库前须转 WGS-84） | OSM 无节点时的出口/服务区/收费站/桩号核验 |
| `baidu` | 百度地图（BD-09，入库前须转 WGS-84） | 高德无结果时的交叉核验 |
| `tencent` | 腾讯地图（GCJ-02，入库前须转 WGS-84） | 高德/百度均缺失时的补充 |
| `hud` | 视频 HUD 叠加读数 / 画面文字（含未标注来源的条目） | 里程角标、预告栏、限速、政区 |
| `real_sign` | 实景路牌 / 地标（人工逐帧核对） | 龙门架指路牌、出口牌、桥梁牌 |
| `needs_review` | 多源仍无唯一匹配，待人工复核 | `missing_osm_nodes.json` 中未回退成功的节点 |

> 任何条目都必须显式记录 `source` 与 `raw_crs`；多源仍无唯一匹配时标 `needs_review` 并保留误差说明，**严禁编造坐标**。

---

## 11. 坐标系约定

| 坐标系 | EPSG | 使用者 | 入库要求 |
|---|---|---|---|
| WGS-84 | EPSG:4326 | OSM、GPS、本数据集 | 数据集统一使用；`crs = "EPSG:4326"` |
| GCJ-02 | — | 高德、腾讯 | 用 `scripts/coord_transform.py --from-crs GCJ-02 --to-crs EPSG:4326` 转换后入库，`raw_crs` 记 `GCJ-02` |
| BD-09 | — | 百度 | 用 `scripts/coord_transform.py --from-crs BD-09 --to-crs EPSG:4326` 转换后入库，`raw_crs` 记 `BD-09` |

批量转换命令：

```bash
python scripts/coord_transform.py --input amap_nodes.json --output amap_nodes_wgs84.json --from-crs GCJ-02 --to-crs EPSG:4326
python scripts/coord_transform.py --input baidu_nodes.csv  --output baidu_nodes_wgs84.csv  --from-crs BD-09  --to-crs EPSG:4326
python scripts/coord_transform.py --selftest
```

---

## 12. 中间文件

| 文件 | 生成脚本 | 说明 |
|---|---|---|
| `meta.json` | 01 | 分 P、偏移、抽帧参数 |
| `frame_plan.json` | 01 | 抽帧清单（含 `part_t` / `global_t` / `bili_url` / ffmpeg 命令） |
| `route.json` | 02 | 路线几何 + `waypoints` / `crossings` / `missing` |
| `segdefs.json` | 02 | 分段 |
| `missing_osm_nodes.json` | 02 | 未挂接 OSM 的节点（触发高德/百度/腾讯回退） |
| `crossings.json` | 02 | 折线交点求值结果（跨高速/铁路等） |
| `dataset.json` | 03 | 完整数据契约（本文件主体） |
| `qc_report.md` | 03 | 质检报告 |
| `track.geojson` | 04 | 兼容视图：LineString 路线 + 事件 / 节点 / 强锚点 Point |
| `all.geojson` | 04 | **全量 GeoJSON**：所有图层合并（feature 带 `layer`）+ `metadata.qc_summary` |
| `geojson/01_route_segments.geojson` … `07_part2.geojson` | 04 | **分层 GeoJSON**（见 §13） |
| `track.gpx` / `per_second.csv` | 04 | GPX 轨迹（逐秒 trkpt + wpt）/ 逐秒 CSV |
| `<bvid>_geojson.zip` | 04（`--zip`） | `all.geojson` + `geojson/` 打包 |
| `viewer.html` | 05 | 单文件离线查看器 |

### `per_second.csv` 列

`t, part, part_t, s_km, lat, lon, v_kmh, seg_idx, seg_name, conf, bili_url`

- `part`：分 P 序号（1 起）；`part_t`：分 P 本地秒；`bili_url`：`https://www.bilibili.com/video/<bvid>?p=<part>&t=<part_t>`（无 `bvid` 时为空）。

---

## 13. GeoJSON 交付（04 输出）

所有 GeoJSON 均为 WGS-84（EPSG:4326）、`[lon, lat]` 顺序的 `FeatureCollection`；`all.geojson` 与分层文件共用同一套 feature 属性（多一个 `layer` 字段）。

| 文件 | `layer` | 几何 | 关键属性 |
|---|---|---|---|
| `all.geojson` | 全部 | LineString + Point | `layer`、`source`、`raw_crs`；`metadata.feature_counts` / `metadata.qc_summary` |
| `geojson/01_route_segments.geojson` | `route_segment` | LineString（按 `segdefs` 的 `lo/hi` 切分） | `seg`、`name`、`short`、`color`、`lo_km`、`hi_km`、`desc` |
| `geojson/02_route_line.geojson` | `route` | LineString（完整路线） | `length_km`、`vertex_count`、`j`、`route_engine` |
| `geojson/03_per_second_points.geojson` | `per_second` | Point（`dur+1` 个） | `t`、`part`、`part_t`、`s_km`、`v_kmh`、`seg`、`seg_name`、`conf`、`bili_url` |
| `geojson/04_anchors.geojson` | `anchor` | Point（全部锚点） | `t`、`s_km`、`strength`、`strong`、`name`、`source`、`raw_crs`、`suspect` |
| `geojson/05_events.geojson` | `event` | Point | `t`、`title`、`desc`、`kind`、`s_km`、`source`、`raw_crs`、`exit_ref`、`pile_km`、`verify_note`、`bili_url` |
| `geojson/06_nodes.geojson` | `node` | Point | `name`、`kind`、`s_km`、`source`、`raw_crs`、`exit_ref`、`pile_km`、`verify_note`、`t` |
| `geojson/07_part2.geojson` | `part2` | Point（按 `s` 定位） | `t`、`s_km`、`title`、`desc`、`source`、`raw_crs` |

- `track.geojson` 为兼容视图（路线 + 事件 + 节点 + 强锚点，属性同分层文件）。
- `--zip` 生成 `<bvid|track>_geojson.zip`：`all.geojson` + `geojson/01..07`。
- `all.geojson.metadata.qc_summary` 摘要：`anchor_count`、`strong_anchor_count`、`speed_limit_kmh`、`max_speed_kmh`、`speed_spike_count`、`clamp_mode`、`seam_gap_km`、`hud_outlier_count`、`conf_distribution`、`source_breakdown`。

---

## 14. 扩展查看器数据（可选，HUD 逐帧复原布局）

高速 POV 等逐帧复原场景可在 `dataset.json` 中额外提供下列目录；查看器据此自动显示 **百米里程牌目录 / 里程预告·出口·服务区·枢纽 / 路牌标识与警告标识目录 / 画面 HUD 叠加信息总表** 四个区块，并在地图上叠加百米点与路牌标记。字段缺省时对应区块自动隐藏，不影响标准布局。

### 14.1 兼容归一化（`scripts/dataset_compat.py`）

| 目标字段 | 来源 | 规则 |
|---|---|---|
| `dur` | `dur` / `meta.dur` / `len(sec.s)-1` | 依次回退 |
| `sec.s` | `sec.s` / `sec.km` | 缺失时用 `km` 别名 |
| `sec.conf` | 0..1 浮点 / 0..2 整数 | 浮点按 `≥0.85→2`、`≥0.6→1`、其余 `0` 映射为等级 |
| `route.j` | `route.j` / `route.s[-1]` | 缺失时取总里程 |
| `segdefs.lo/hi` | `lo/hi` 或 `km0/km1` | 兼容两种分段命名 |
| `segdefs.t0/t1` | `t0/t1` 或按 `sec.seg` 推断 | 缺失时从逐秒分段反推 |
| 条目 `lat/lon` | `km`（route 内插）或 `t`（sec 反查） | `events` 及下列扩展目录缺失坐标时自动补齐 |

### 14.2 `sec` / `segdefs` / `meta` / `events` 扩展字段

| 对象 | 字段 | 说明 |
|---|---|---|
| `sec` | `t` | 逐秒时间（缺省即下标 0…dur） |
| `sec` | `hud` | HUD 里程读数（km，0.1 km 分辨率，可 `null`） |
| `sec` | `km` / `district` / `limit` / `shield` / `top` | 路线累计里程（`s` 的别名，标准 HTML 依赖此名）、政区、限速牌、路线盾牌、清洗后的顶部预告栏文本（逐秒数组） |
| `sec` | `bridge` / `top_suspect` | 与 `top` 等长：拆出的桥梁/隧道长度与桥名标签（逐秒文本）；`top_suspect` 为含未确认出口编号面板（已按牌面原样展示、不加 `出口 N` 前缀）或需回看复核面板内容的整数秒索引数组 |
| `segdefs[]` | `idx` / `t0` / `t1` | 分段序号与起止**整数秒**闭区间，由 `sec.seg == idx` 的时间范围导出，相邻段首尾相接不重叠 |
| `segdefs[]` | `km0` / `km1` / `lo` / `hi` | `sec.km[t0]` / `sec.km[t1]`（`lo/hi` 同步），不再沿用切换瞬间小数十进制导致与逐秒数组错位 |
| `segdefs[]` | `hud0` / `hud1` / `hud_km0` / `hud_km1` / `shield` | `hud0/hud1` 为按 0.1 km 读数四舍五入的 `Kxx+xxx` 桩号，`hud_km0/hud_km1` 保留 `sec.hud` 原始浮点值，`shield` 为盾牌文本 |
| `meta` | `km_total` / `trans` | 路线总里程与关键转向点时间（可选） |
| `events[]` | `tag` / `hud` / `km` / `lat` / `lon` / `seg` | 证据卡标签、HUD 桩号、里程、坐标、所在分段 |

### 14.3 扩展目录

| 键 | 条目字段 | 用途 / 查看器区块 |
|---|---|---|
| `marks100` | `hud`, `t`, `km`, `lat`, `lon`, `seg`, `label`, `whole` | 0.1 km 百米里程牌目录、地图百米点 |
| `signs` | `t`, `kind`, `kindLabel`, `src`（`real`/`hud`）, `text`, `hud`, `km`, `lat`, `lon`, `seg`, `hudLabel` | 路牌标识与警告标识目录、地图路牌标记 |
| `exits` | `num`, `name`, `kind`（`exit`/`service`/`junction`）, `kindLabel`, `title`, `distText`, `t0`, `t1`, `km`, `lat`, `lon`, `osm`, `off`, `hud`, `hudLabel`, `hudPass`, `hudPassLabel`, `src` | 里程预告 · 出口 · 服务区 · 枢纽。`t0/t1` 为**首见 / 预告消失时刻**（`t1` 不必然等于驶过出口桩号瞬间）；`hud/hudLabel` 为 `t0` 秒的 `sec.hud` 读数，`hudPass/hudPassLabel` 为 `t1` 秒的 `sec.hud` 读数。HUD 圆牌在部分路段显示 3 位编号（如 `430`/`451`），OSM `ref` 为 4 位（如 `1430`），保留各自来源口径 |
| `hudTop` | `t0`, `t1`, `hud`, `km`, `lat`, `lon`, `shields`, `exits`, `services`, `bridge`, `hudLabel`, `hudLabel2`, `top`, `ocr_suspect`（可选） | HUD 总表 ① 顶部预告栏。清洗后按 `(shield, top, bridge)` 连续相同区间分组生成，`t0/t1` 为整秒闭区间，`top` 等于区间内每一秒的 `sec.top[t]`，`exits`/`services`/`bridge` 分别对应出口/方向面板、服务区面板与 `sec.bridge`；区间覆盖 `sec.top_suspect` 中的秒时 `ocr_suspect=true` |
| `regions` | `t`, `name`, `hud`, `km`, `lat`, `lon`, `hudLabel` | HUD 总表 ② 政区。`t` 为整数秒（该政区字符串在 `sec.district` 中首次出现的变化起点秒），保证 `sec.district[t] == name` |
| `limits` | `t`, `text`, `hud`, `km`, `lat`, `lon`, `hudLabel` | HUD 总表 ③ 限速变化。`t` 为整数秒变化起点，`sec.limit[t] == text`，变化起点集合与 `sec.limit` 完全一致 |
| `objects` | `t0`, `t1`, `kind`, `kindLabel`, `text`, `hud`, `km`, `lat`, `lon`, `hudLabel`, `ocr_suspect`（可选） | HUD 总表 ④ 沿途桥梁 / 通道与提示信息：包含画面龙门架、桥梁名牌与 HUD 提示 OCR，**不局限于“HUD 右侧栏”**；含疑点残片或已剔除图标误读的条目标 `ocr_suspect: true` 并在页面显示“待核” |
| `meta.ocr_clean` | `applied`, `top_suspect_seconds`, `objects_ocr_suspect`, `review_items`, `note` | 清洗摘要与口径说明（统计数字由脚本写入，供查看器质检表自动展示） |

### 14.4 查看器生成

```bash
python scripts/05_build_viewer.py --dataset dataset.json --out viewer.html \
  --title "G92 杭州湾环线高速 全程 POV（8倍速）" \
  --tiles-json tiles.json --evimg-json evimg.json \
  --tiles-crs EPSG:4326 --tile-source osm --default-basemap offline
```

- `--title` 可覆盖 `meta.title`（扩展布局常无 `meta.title`）。
- `--tiles-json` / `--evimg-json` 的值为 base64 字符串（`{"z_x_y": "<base64>"}` / `{"ev_xx": "<base64>"}`），与单文件离线 HTML 内嵌数据一致。
- 地图叠加层提供“百米点 / 路牌”开关；百米点仅在中高缩放层级绘制，避免全览时过密。

### 14.5 OCR 清洗与一致性门禁（`clean_dataset.py`）

推荐在 `05_build_viewer.py` 归一化之前先清洗原始 `dataset.json`，或者直接在 `05` 上加 `--clean --check`：

```bash
# 单独清洗原始数据（幂等：对清洗结果重复执行结果不变）
python scripts/clean_dataset.py \
  --dataset raw_dataset.json --output dataset.json \
  --report ocr_clean_report.json --review-out ocr_review_queue.json --check

# 一键清洗 + 生成 HTML + 门禁（写入 ocr_clean_report.json / ocr_review_queue.json）
python scripts/05_build_viewer.py --dataset raw_dataset.json --clean --check \
  --out viewer.html --title "G92 杭州湾环线高速 全程 POV（8倍速）" \
  --tiles-json tiles.json --evimg-json evimg.json \
  --tiles-crs EPSG:4326 --tile-source osm --default-basemap offline --skip-gis

# 对已清洗数据与已有 HTML 单独跑门禁
python scripts/clean_dataset.py --dataset dataset.json --check --html viewer.html
```

- 清洗动作：修正 HUD 换路边界单秒里程尖峰（同段左邻点线性外推）；`ocr_clean` 错字/竖排交错/上下文前缀清洗；路号截断（如 `G922]`）按邻近盾牌唯一候选恢复；明显少数派误读出口号由同标签距离一致多帧投票修正；桥梁标签拆入 `sec.bridge`。
- **绝不编造**：编号无法唯一确认的面板去掉 `出口 ?` 前缀、按牌面文字展示并记入 `sec.top_suspect` 与 `ocr_review_queue.json`；纯道路编号面板（如 `G15` 预告方向）不自动补号；不确定的截断路名只标 `ocr_suspect` 不改写。
- `05` 的 `--check` 与 `clean_dataset.py --check --html` 检查：`sec.top` 零 `?` 与零结构疑点、`sec.hud` 无残留尖峰、`segdefs` 与 `sec` 对齐、`exits` 桩号对齐、`limits/regions` 与逐秒数组一致、`hudTop` 与 `sec` 同步；同时拒绝 HTML 静态文案与页面脚本中与 `meta.dur` 冲突的 `mm:ss`（如 `25:32`）、无 `meta.frame_count` 支撑的“N 帧”、与 `meta.parts` 不符的“N 个分P”、与 `nodes` 不符的“N 个 OSM…”、与 `segdefs` 不符的“划分 N 段”、与 `anchors` 不符的“N 个锚点”，以及“逐帧记录每一个 0.1 km”之类夸大口径。
- 同版式参考 HTML（含 `sec.km` / `sec.t` / 浮点 `sec.conf` 契约的原版页面）可用 `--reference-html 原.html --patched-html 修正.html --dataset 清洗后dataset.json --check` 生成修正副本；不会改写只读上传原件。
- `marks100` 的时间与坐标为 0.1 km 刻度序列的相邻锚点内插结果，文案必须如实描述，不得写成“逐帧记录每一个百米刻度”。
- `nodes` 未提供时不硬编码“N 个 OSM 出口/服务区节点”；`meta.parts` 未提供时不硬编码“共 N 个分P”。
- 版式自适应（03 起）：`clean_dataset.py` 通过 `is_panel_layout(D)` 区分 G92 面板版式（`sec.hud` 为数值桩号序列、`sec.top` 为『出口 N / P』面板 token）与通用 HUD 版式（`sec.hud` 为文本、`sec.top` 为整句摘要）。非面板版式下 `--clean` 只做文本级 OCR 清洗，不改写 `sec.top / hudTop / limits / regions` 结构；`--check` 仅执行与版式无关的门禁（OCR 疑点、objects 标注等），不会误报 G92 专属规则。
- `05_build_viewer.py --clean` 会把清洗并归一化后的数据集写出（默认 `<out目录>/<dataset名>_cleaned.json`，可用 `--cleaned-dataset-out` 指定），并让同步调用的 `04_export_gis.py` 读取该清洗版，避免 HTML 用清洗数据而 GPX/GeoJSON 用原始数据的不一致。

### 14.6 通用 HUD 版式字段（非 G92 面板）

适用于作者 HUD 无 0.1km 里程读数、但包含丰富叠加卡片的高速 POV（参考 `BV18fnZzDEJG_output/` 与 `BV1JKp76kESM_output/`，示例仅保存在开发分支）：

| 对象 | 字段 | 说明 |
|---|---|---|
| `sec` | `remain_km` | 画面大数字（若经 `pearson_r≈1` 核对为剩余里程 km）；无该显示则为 `null` |
| `sec` | `road` / `overlay` / `bgm` / `phase` / `region` / `popup` | 路名/节点状态、叠加提示、BGM 曲名、阶段（intro/ramp/drive/toll）、顶部横幅、右上+左上卡片合并文本 |
| `sec` | `next_km` / `next_shields` / `exit_num` / `exit_name` | 下一出口静态距离（HUD 显示值）、盾牌/路名、出口号与名称 |
| `sec` | `rt_card` / `tl_card` | 右侧卡片原文、左上提示卡原文（逐秒） |
| `exits[]` | `pass_t` / `cur_t0` / `cur_t1` / `hudPass` / `hudPassLabel` / `page` / `via` / `service` / `popup` / `guide` | `pass_t` 为通过出口的精确时刻（0.5s 核对）；`cur_t0/cur_t1` 为通过牌/大牌显示区间；`hudPass` 为通过牌全文；`popup/guide` 为下一出口卡摘要 |
| `objects[]` | `kind`：`opening` / `banner` / `dir` / `ah5` / `merge_end` / `merge_start` / `zero` / `service` / `service_next` / `bgm` / `bridge` / `tunnel` / `toll` / `landmark` | 片头卡、区县横幅、方向牌、AH5 卡、并行提示、零公里、服务区卡、BGM 胶囊、桥隧/收费站卡等全部画面叠加信息 |
| `signs[]` | `kind`：`exit_sign` / `distance_board` / `direction_board` / `real`；`dir` / `shield` / `t1` | 出口通过牌、距离提示卡、虚拟方向牌与实景牌（收费站、广告牌等） |
| `regions[]` | `t` / `t1` / `short` / `plate` / `feature` / `intro` / `panel_text` | 顶部区县横幅：起止秒、车牌简称、风景名胜栏、横幅全文、拼装文本 |
| `limits[]` | `t` / `t1` / `text` | 限速/ETC 徽标变化段（`text` 为 HUD 显示原样，如 `120/60`、`100/60`、`ETC 20`、`40`、`60`） |

此外建议随数据集一并交付 `screen_info_per_second.json`（逐秒全部画面字段，便于程序消费）与 `per_second_hud.csv`（逐秒 HUD 表，UTF-8 BOM），可由构建脚本按 `sec` 逐秒数组直接导出；字段与 `sec` 一致。采集与核对流程见 [hud_pipeline.md](hud_pipeline.md)。
