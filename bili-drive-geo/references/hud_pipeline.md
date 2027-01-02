> **新版铁律优先（2027-01-02）**：本文中出现的 0.5 s/1 s/2 fps 等粗采样参数仅可用于“变化触发/复核定位”的辅助步骤；实际交付必须按 ≤0.4 s（≥2.5 fps）全片抽帧并逐帧审阅、写入 `frame_audit.jsonl`，且 `viewer.html` 仅内嵌 ≥16 张代表性证据照片而非全部抽帧。与下文冲突处以 SKILL.md“铁律”章节为准。

# 高速 POV HUD 采集与核对流水线（实战优化版）

本文件总结多次高速 POV 视频（含 G92 杭州湾 4× 视频与 G2503 南京绕城 6× 估算视频）转换中的有效流程与踩坑修正，配合 `scripts/hud_ocr.py`、`scripts/hud_presence.py`、`scripts/bili_download.py` 使用。

## 0. 素材获取（抗 412）

- **不要依赖 yt-dlp 单路径**：部分网络环境访问 B 站会 412。直接调 B 站 Web API，携带完整浏览器请求头（UA/Accept/Accept-Language/Origin/Referer）与 `buvid3` cookie（`/x/frontend/finger/spi` 可匿名获取）。
- **元数据**：`01_fetch_meta.py --meta-source api`（`auto` 会先 API 后 yt-dlp），可拿到 title/desc/分 P 时长。
- **1080p 视频流**：`bili_download.py --bvid <BV> --list` 查看清晰度；下载加 `try_look=1&fourk=1&fnval=4048` 才能拿到 1080P DASH；默认优先 AVC（codecid=7，兼容性最好）。如需核对音频/口播可加 `--audio`。
- 交付物不要放进 `main` 分支；`main` 仅存放 skill 本体，示例输出放开发分支（如 `trae/agent-*`）。

## 1. 抽帧与时间基准（最容易出错）

```bash
python scripts/hud_ocr.py extract --video /tmp/<BV>_1080p.m4s --outdir /tmp/frames_2fps --fps 2
```

- 约定：`f_0001.jpg` 对应 `t = 0`，`f_i` 对应 `t = (i-1)/fps`。**任何采样脚本都必须用帧序号反算 t，不能用采样序号推算**（曾出现 `t=i*step/2` 导致时间戳整体翻倍的错误）。
- 2fps（0.5s 粒度）足够定位 HUD 切换；30fps 原帧仅在需要逐帧复核时再取。

## 2. 三层采集法（省 OCR 时间且不漏画面）

1. **粗采样全字段 OCR**：对底部 HUD 区域 `bottom=(0,760,1920,1080)` 每 1–3s 一帧（`--step`），覆盖全部字段（路名/区县/限速/下一出口/通过牌/服务信息/BGM/大数字）。`--scale 0.85` 提速，坐标会自动还原到整帧原始像素。
2. **切换窗口 0.5s 定向复采**：对粗采样中字段发生变化的时刻 `tc`，取 `[tc-4, tc+2]` 秒窗口用 `--windows` 逐帧复采，精确定位切换秒（如出口通过时刻、限速变化、区县切换、BGM 起止）。`nj_refine` 实战证明 22 个窗口约 530 帧即可把全片所有离散状态切换定位到 ±0.5s。
3. **像素特征定位卡片出现区间**（`hud_presence.py`）：绿色卡片/白色横幅/BGM 胶囊有稳定纯色块特征，0.5s 粒度计算占比即可精确得到 `[t0,t1]`，再对区间中段 OCR 1 帧即可读出内容。比全幅逐帧 OCR 快一个数量级，也不会漏掉只出现 3–4s 的通过牌。
   - 预设：`ru_green`（右侧通过牌/服务区/距离卡）、`rl_green`（下一出口卡）、`bgm_white`、`banner_white`、`tl_white`（左上方向牌/并行提示/零公里）。
   - 注意：帧差法在动态场景 + 半透明 HUD 下噪声大，不要用帧差判卡片切换。

## 3. 难点与对策

- **全宽顶部横幅 OCR 返回 0 项**：整幅 1920×135 识别不到。用 `--tile 4 --upscale 2` 分块放大；文字仍需人工逐字核对原帧（如“秦赢政”按画面保留并注明通行写法）。
- **BGM 胶囊只在切歌后显示约 4–5s**：不要以为常显；用 `bgm_white` 预设抓区间，OCR 读曲名，逐首记录。
- **左侧大数字不一定是车速**：G92 是 0.1km HUD 里程，G2503 是『剩余里程 km』（163→0）。核对方法：把大数字与轨迹里程做相关（`233 - s` 或 `163 - s` 标定后 Pearson r≈1、RMSE≈1–2km，仅含 1km 取整误差）。确认后在 `meta`/`qc` 写明口径，绝不把它当车速写进 `sec.v`。
- **无 0.1km 里程读数**：`marks100` 留空，不编造百米点；`hudTop/limits/regions/exits/objects/signs` 仍应完整产出。
- **加速视频的倍速**：画面/简介未标注倍速时，HUD 无车速读数。`03 --playback-speed` / `meta.playback_speed` 可统一折算 `sec.v`；估算值务必设置 `meta.playback_speed_estimated=true` 并在 `speed_note` 说明，`sec.v_raw_video_kmh` 保留视频时间推进速度。可用全片 `官方里程/视频秒` 与常见倍速反推合理范围（如 163km/963s≈609km/h，6×≈101km/h 最接近高速均速）。
- **桥隧/收费站/环线零公里等短暂卡片**：3s 粗采样可能只命中 1 帧，边界误差 ±1–3s，应在 `qc` 注明；能定位到切换窗口的尽量 0.5s 复采。

## 4. 逐秒表与交付

- 建议产物：`dataset.json`（含 `sec` 扩展字段）、`exits.json`、`hudTop.json`、`regions.json`、`limits.json`、`objects.json`、`signs.json`、`events.json`、`nodes.json`、`screen_info_per_second.json`、`per_second_hud.csv`、`qc_report.md`、`viewer.html`、`track.gpx`、GeoJSON 分层与 zip。
- `exits[]`：记录 `next` 卡阶段（t0/t1）、通过牌出现区间（cur_t0/cur_t1）、`pass_t`、通过牌全文 `hudPass`、下一出口静态距离与盾牌。注意 HUD 下一出口卡的 `Xkm` 常是两出口里程桩之差（静态），不是实时倒计时。
- 地图/出口名与 OSM 不一致时（如 HUD 26 横梁 vs OSM ref 27、HUD 99 天后村 vs OSM ref 313 扬子江大道、HUD 111 浦口 vs OSM 111 张店），两套口径都写入 `osm`/`verify_note`，不要覆盖其一。
- OSM 缺失出口（如 150 新集、79 殷巷）：按相邻出口里程差 + 匀速衔接估计 `s`，标为弱锚点并在 `verify_note` 写明估计依据与误差范围。

## 5. 常见失败与修复对照

| 现象 | 原因 | 修复/规避 |
|---|---|---|
| OCR 全部缺帧/时间翻倍 | 用采样序号算 t | `hud_ocr.py` 统一 `t=(frame_idx)/fps` |
| 坐标错位/缩放不匹配 | 缩放后坐标未还原 | `hud_ocr.py` 输出整帧原始像素坐标 |
| 横幅读不出字 | 全宽整幅检测失败 | `--tile 4 --upscale 2` + 人工核对 |
| 轨道 27km 绕圈 / 路网不连通 | 分幅单向高速吸附到对向车道 | `02 --snap-candidates 6`（自动选可达且最短车道，k=1 即旧行为） |
| 锚点强度 3 被改回 1 | 仅认 1/2，其他值重推断 | 03 已支持 ≥2 统一按强锚点(2)，并保留 anchor `note/suspect` |
| 加速视频速度 600km/h | 03 未折算倍速 | 03 新增 `--playback-speed`/读取 `meta.playback_speed` |
| `clean_dataset.py --check` 崩溃 | `issues_filter_err` 未定义 | 已修复；并对非 G92 版式走通用分支 |
| 通用数据集 `--check` 大量误报 | 门禁假定 `sec.hud` 为数值/`sec.top` 为面板 token | `is_panel_layout()` 版式自适应，非面板版式只查通用项 |
| `05 --clean` 后 HTML 与 GPX 不一致 | 04 读的是原始 dataset | 05 现写出 `*_cleaned.json` 并把该路径传给 04 |
