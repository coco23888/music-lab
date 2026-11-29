# MusicResearch · 音乐研究

一个乐器一个目录，分两条线：**真实乐器**和**游戏内乐器**。后续换游戏（原神等）只加同级目录，不往 `F:/Test` 根上堆。

## 结构

```
F:/Test/MusicResearch/
├── real-instruments/          真实乐器（声学/演奏/录音）
│   └── guitar/                notes.md + references/ + experiments/physical-modeling/
└── game-instruments/          游戏内乐器（带解包导出链路）
    ├── _toolchain/            音频素材工具：bnk → 事件/分组 → wem → wav/mp3
    └── roco-handpan/          洛克王国：世界 手碟（独立仓库，待并入）
```

新增乐器：`real-instruments/<name>/` 或 `game-instruments/<game>-<instrument>/`，各自带 `README.md` 说明研究问题，不要共用一层放散文件。

## 游戏音频工具链（2026-11-29 已收编）

一份实现，各管一段，互不越界。细节见 `game-instruments/_toolchain/README.md`。

| 环节 | 在哪 | 说明 |
|---|---|---|
| PAK 解包 → 原始资产（含 `WwiseAudio/Android/*.bnk`） | `F:/Test/roco-lua/RocoClientToolkit/tools/pak/s4` | 当前主力路线（quickbms → cue4parse → s4 三代并存）。含密钥与 CUE4Parse，跟客户端版本换代，**是全客户端通用能力，留在工具箱** |
| `.bnk` → 事件 / RanSeq 分组 → `.wem` | `game-instruments/_toolchain/bank_extract.py` | 只依赖 Wwise 格式。手碟仓库原来的 `bank_probe.py`、`bank_groups.py` 已并入并删除 |
| `.wem` → `.wav` / `.mp3` | `game-instruments/_toolchain/decode.py` + 自带 vgmstream | 11 MB 解码器随目录走，不再靠 PATH；ffmpeg 仍走系统 |
| 音高索引 / 出谱 / 播放 / 网页 / APP | `game-instruments/roco-handpan/` | 各乐器自己的下游，不进 toolchain |

判定原则：**跟游戏版本一起变的东西（解包、密钥）留在工具箱；只跟格式有关的东西（Wwise 解析、解码）放项目里。**

精灵叫声不属于这条线，仍留在 `quickbms/精灵声音/` 与 `模型加载测试/exporter` 的 C# 版。

## 仓库

**本目录就是一个 git 仓库**（2026-11-29 建立，私有用，暂只在本机）。

- 跟踪：`real-instruments/`（笔记 + 实验代码 + 原版录音）、`game-instruments/_toolchain/`、
  各 `README.md`。合计 39 个文件 / 13.9 MB，其中 11 MB 是 vgmstream 二进制。
- 不跟踪：`*.zip`（解压原件）、`__pycache__`、以及 `audio/` 下的**生成** wav——只保留
  `renyuwan_guitar.wav`（从原视频抽的原版录音，不可再生）。
- `game-instruments/roco-handpan/` 目前**排除在外**：它还是独立仓库 `rocom-handpan`，
  历史 65 MB、本地工作区 2.5 GB（多数是 `lab/_weights` 的转录权重，本来就不跟踪）。
  并入方式待定，见下面待办。

## 待办

- [ ] **手碟并入总仓**：先定"要不要保留那 69 条提交历史"（保留 = `git read-tree --prefix` graft，
      历史 +65 MB；不要 = 只把 275 KB 跟踪文件搬进来），再定 `rocom-handpan` 私库是归档还是继续双推
- [ ] **手碟本地清场**（只影响磁盘，不影响进仓体积）：`lab/_weights` 1.6 G + `lab/muscriptor` 809 M
      是转录后端，`var/jianpu` 55 M 是旧转换产物，`dist/` 19 M 是三个旧 APK——留哪些、挪哪些
- [ ] `quickbms/音乐/`（乐谱数据集流水线：`scan_all_music_events.py`、`build_music_dataset.py`）是否也收编
- [ ] 吉他合成器的参数用 GuitarSet 做独立验证（现在只在《人鱼湾》一首曲子上拟合过）
- [ ] 修手碟里 5 处 `parents[1]` 硬依赖（迁移后已失效）
- [ ] 真实乐器线：先定吉他的取向（声学物理 vs DSP/合成）
