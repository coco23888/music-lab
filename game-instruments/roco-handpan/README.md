# 手碟

洛克王国「手碟」玩具的完整研究 + 一个能弹的网页版演奏器。两块内容在同一个目录里，
研究产出直接喂给网页，不用再跨目录翻。

**一句话结论**：手碟不是「一个音效随机变调」，而是 **9 个音各有一套独立采样（每音 4 个敲击变体）**，
按键 → 音高由 `ROLEPLAY_MUSIC_CONF[1001]` 定义，一个音正好对上一组采样。
想演奏什么曲子，只需要把谱子翻译成这 9 个音的按键序列。

数据源：`AndroidExports/zhengshi/261101`（S5 正式服解包，S4 内容仍在包里），
配置表在 `decoded_bin/BinDataCompressed/`。所有结论都是从解包数据里跑出来的，没有外部资料。

---

## 目录分工

| 路径 | 是什么 |
|---|---|
| `文档/` | **8 篇**主题分册 + [`INDEX.md`](文档/INDEX.md)，从配置表一路查到转录、播放与部署 |
| `data/` `scores/` `tools/` | 采样索引、测试谱、研究侧脚本（`fit_check` / `play_score` / `autofit` / `score_codec` …） |
| **`web/`** | 网页演奏器，自成一体（自带 `serve.py`、`assets/`、`songs/`、`tools/`）。说明见 [`web/README.md`](web/README.md) |
| **`server/`** | 部署与运维：`serve_auth.py`（线上主程序）、`explib_server.py`（实验曲库查询 API）、`deploy/`、`_private/`。见 [`文档/07`](文档/07_部署运维.md) |
| **`tests/`** | 15 个自动化测试：node 单测 + Python 对拍 + Playwright 集成 |
| **`lab/`** | 本地音频转录后端（muscriptor + transkun，含权重）。见 [`文档/05`](文档/05_音频转录.md) |
| **`android/`** | 演奏 APP。见 [`文档/04`](文档/04_网页与APP.md) §8 |

网页的构建脚本直接读上一层的 `data/handpan_notes.json`，
素材 mp3 与图标产物已在 `web/assets/` 里，改采样后重跑 `web/tools/build_assets.py` 同步。

## 仓库与多机开发

这个目录 2026-11-29 已并入上层研究仓 `MusicResearch`（`https://github.com/coco23888/music-lab`，私有），
与同级 `../_toolchain/`（bank 解析 + wem 解码）配套使用：

- **历史**：2026-11-29 之前那 69 条提交在已归档的旧库 `https://github.com/coco23888/rocom-handpan`（只读）。
  审计脚本要拿老提交当基线（`tools/audit_playback.py --engine-ref`、`tests/check_realtime_audio.py --baseline-ref`）时，
  先把归档库的提交取到本地：`git fetch https://github.com/coco23888/rocom-handpan.git main:refs/remotes/archive/main`
- 换机器：`git clone` 整个 `MusicResearch` 后 `cd game-instruments/roco-handpan/web && py -3.13 serve.py` 就能跑，网页**不依赖任何 npm 包**
- 依赖：Python 3.13（只有 `librosa` 扒音频要装依赖）；Node 18+ 仅用于 `web/tools/check_*.mjs` 自检
- 转录模型与 venv 在仓库外：`F:/Test/tools/transcribe/`，由 `TRANSCRIBE_HOME` 指向（见 `lab/README.md`）
- **不进库**（可重生成或涉及版权）：
  `dist/`（APK 走 Release）、`android/app/build/`、`web/tools/_shots/`、
  `lab/_weights/` 与 `lab/*/.venv/`、`server/_private/`、`web/experimental/`（完整曲库包）
- `web/assets/audio/*.mp3`（36 段，约 0.4 MB）**进库**：它是网页直接加载的东西，
  重生成要走 `web/tools/build_assets.py`，需要 `data/handpan_notes.json`

## 网页演奏器

```bash
cd web
py -3.13 serve.py          # 或双击 web/启动.cmd
```

- **9 个音位 + 36 条游戏原声采样**，点一下出声 + 水波纹，多指和弦、按住连击、键盘 `T Y U F G H J K B`
- **两套排列**：游戏内 3/5/1 三排（默认）/ 手碟盘面
- **两种标记**：简谱数字（带八度点）/ 绝对音名
- **拖入 `.mid` 直接播放**，自动折叠到九音，底部出滚动谱面，支持变速与拖动进度

## 文档导航

完整索引在 **[`文档/INDEX.md`](文档/INDEX.md)**。`文档/` 只留 8 篇，按主题而不是按时间排：

| 篇 | 什么时候看 |
|---|---|
| [`01_乐器本体`](文档/01_乐器本体.md) | 想改道具 / 质疑音从哪来 / 想加音 |
| [`02_出谱与九音编配`](文档/02_出谱与九音编配.md) | 手上一首歌，想知道能不能弹 / 想出一份谱 |
| [`03_格式与播放`](文档/03_格式与播放.md) | 改导入导出 / 怀疑有杂音 / 改判定 |
| [`04_网页与APP`](文档/04_网页与APP.md) | 改界面 / 转录曲听着乱 / 手机端 |
| [`05_音频转录`](文档/05_音频转录.md) | 要把音频转成 MIDI / 要部署转录服务 |
| [`06_批量转换复盘`](文档/06_批量转换复盘.md) | 想知道站点那 1019 首谱靠不靠谱 |
| [`07_部署运维`](文档/07_部署运维.md) | 上线、缓存、备份回退 |
| [`08_结构与路线`](文档/08_结构与路线.md) | 第一次进这个目录 / 引用旧结论前 / 待办 |

## 30 秒速查

**9 个音（A 小调 9 音手碟 = Ding + 低音弧 5 + 高音弧 3）**

| 键 | B | F | G | H | J | K | T | Y | U |
|---|---|---|---|---|---|---|---|---|---|
| 音 | A2 | E3 | F3 | G3 | A3 | B3 | C4 | D4 | E4 |
| 段 | 中央 | 左手 5 ← | | | | | → 右手 3 | | |
| 简谱 | 低音6 | 3 | 4 | 5 | 6 | 7 | 高音1 | 高音2 | 高音3 |

键位在键盘上的左右顺序 = 手碟上的左右顺序，左手按低音弧、右手按高音弧，和真手碟一样。

简谱以中音 1 = C3。数字上方一点是高八度，下方一点是低八度。图集只有 1–7 七张数字，点要另画。没画点时，上排的 3 和中排的 3、中排的 6 和下排的 6 会看成同一个字。九个采样并没有认错。

**音级全齐（A B C D E F G），缺的是八度**（只有 E3–E4 + 一个 A2）。
所以判断能不能弹，看的是「折叠会不会撞音 / 会不会大跳」，不是「音够不够」。

## 常用命令

```bash
# —— 研究侧（在本目录）——
py -3.13 tools/fit_check.py --jianpu "2 2 7 6 7 3 | 6 7 2 7 6"   # 判断能不能弹
py -3.13 tools/fit_check.py --midi song.mid --advice              # 逐句 A/B/C/D
py -3.13 tools/play_score.py scores/twinkle.score --bpm 120       # 出 mp3 + 按键序列
py -3.13 tools/autofit.py song.mid -o scores/out.score            # 任意 MIDI 一键出谱
py -3.13 tools/timbre_compare.py                                  # 9 音音色一致性

# —— 网页侧（在 web/）——
py -3.13 serve.py                    # 起本地服务（双击 启动.cmd 同效）
py -3.13 tools/build_assets.py       # 采样 → mp3 + notes.json
py -3.13 tools/check_page.py         # 布局/标记/排列自检 + 截图
py -3.13 tools/check_player.py       # 播放/导入/和弦/手机端自检
```

## 现状

| 环节 | 状态 |
|---|---|
| 配置链 / 资源 / 音频链路 | ✅ 查清，9 音 ↔ 9 组采样已用音高自证 |
| 出谱（谱 → mp3 + 按键） | ✅ 通，验证曲在 `scores/`（含三声部卡农） |
| 判「哪句能弹」（简谱/MIDI） | ✅ 已修：和弦内不算跳进，且逐条音线比对（见 `文档/02`、自检 `tools/check_fit.py`） |
| 判「哪句能弹」（音频） | ⚠ 粗筛，音符 27/28，会给假半音；转录走 `lab/` 更准 |
| 和弦（同时发声） | ✅ 已查清：九音按得下三度叠置；网页支持导入 + 多指同按 |
| 网页演奏器（两页 + 排列 + 标记 + 谱面） | ✅ `#/play`（含跟弹练习）`#/make`，可导入 MIDI、可逐音编辑 |
| 简谱分页 + 导出 | ✅ `web/jianpu.js` + `export.js`：每行 4 小节、PNG/SVG/A4 打印 |
| 曲谱粘贴 / 导出 | ✅ 粘分享串（HP2，旧 HP1 也认）或简谱文本、导出 `.score` / HP2 串，见 `文档/03` |
| 跟弹判定 | ✅ `web/judge.js`：±120 ms 逐音判对错、只提示不打分 |
| 逐音编辑 / 连击处理 | ✅ `web/edit-layer.js`：屏蔽 / 拖动 / 同键成簇去重，见 `文档/04` §5 |
| 同键重叠「检查」 | ❌ 已否：40 首成品重叠率 87%、每首 80% 以上，指标无区分度；改成可执行的动作（连击处理） |
| MIDI → `.score`（带节奏） | ✅ `tools/canon_build.py`：自动移调 + DP 折叠 + 可选加和声 |
| 任意 MIDI 一键出谱（和弦感知） | ✅ `tools/autofit.py`：自动挑调 + onset 分组 + 二度惩罚折叠 |
| 网页导入自适应 + 和弦压薄 | ✅ `web/fit.js`：同一套算法跑在浏览器里，播放条可选「原样 / 减到两个音 / 只留旋律」 |
| 音频 → MIDI（本地） | ✅ `lab/run.py`：muscriptor（混音）/ transkun（独奏钢琴），见 `文档/05` |
| 扩音（补 5 个变化音） | ❌ **已否**：目标定为与游戏完全一致；方案与重启步骤留在 `文档/01` §5 |

下一步看 [`文档/08_结构与路线.md`](文档/08_结构与路线.md) §8——那里有优先级、明确不做什么，以及每句结论的可信度分级。
