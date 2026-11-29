# MusicResearch · 音乐研究

一个乐器一个目录，分两条线：**真实乐器**和**游戏内乐器**。后续换游戏（原神等）只加同级目录，不往 `F:/Test` 根上堆。

## 结构

```
F:/Test/MusicResearch/
├── real-instruments/          真实乐器（声学/演奏/录音）
│   └── guitar/                notes.md + references/ + experiments/physical-modeling/
└── game-instruments/          游戏内乐器（带解包导出链路）
    ├── _toolchain/            音频素材工具：bnk → 事件/分组 → wem → wav/mp3
    └── roco-handpan/          洛克王国：世界 手碟（本仓内，自带 README 与文档/）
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

**本目录就是一个 git 仓库**（2026-11-29 建立，私有），两条线全在里面。

- 手碟（`game-instruments/roco-handpan/`）**已并入**，作为普通文件进来，历史从 2026-11-29 重新开始。
  旧的独立仓库 `coco23888/rocom-handpan` 已 **archived**（只读），要查 2026-11-29 之前的 69 条提交
  就去那里查：https://github.com/coco23888/rocom-handpan
- 手碟自己的 `.gitignore` 继续生效：`dist/`、`var/`、`android/app/build/`、`lab/_weights/` 等产物不入库。
  `web/experimental-samples/`（100 个样例，892 K）是入库的。
- 转录模型与 venv **不在仓库里**，在 `F:/Test/tools/transcribe/`（`_weights` 1.6 G + `.venv` 809 M），
  由 `TRANSCRIBE_HOME` 指向。权重是 gated（CC BY-NC 4.0），本来就不能跟代码一起分发。
- 不跟踪：`*.zip`、`__pycache__`、`audio/` 下的**生成** wav——只留 `renyuwan_orig.wav`（从原视频抽的录音，不可再生；原视频本身在 `inputs/人鱼湾原视频.mp4`）。

## 许可

本项目自己的代码、文档与合成结果采用 **AGPL-3.0**（GNU Affero General Public License v3.0，全文见 `LICENSE`）。

为什么选它，而不是 MIT / Apache / GPL：

- **传染性**：改过的版本再分发，必须同样以 AGPL 公开源码，不能闭源拿走。
- **覆盖网络使用**：GPL 只管"分发二进制"，把网页版挂到服务器上跑、只给链接，GPL 是管不住的；
  AGPL 第 13 条明确要求**通过网络提供服务时也要提供源码**。本仓的 `web/guitar_synth.html`
  正是这种形态，所以这一条是必须的。
- 比 GPL 更严的只有 SSPL 一类"非 OSI 认证"的协议，会造成"开源"名不副实，不采用。

### 不在许可范围的东西

| 内容 | 权利状态 |
|---|---|
| `game-instruments/_toolchain/_tools/vgmstream-win64/` | 第三方，**ISC 许可**（含 ffmpeg 派生的 `av*.dll`，LGPL 2.1+）。原文见该目录 `COPYING`，仍按各自许可分发，不被 AGPL 覆盖 |
| 游戏原始素材（洛克王国 PAK/Wwise bank/解出的音乐） | 版权归原权利人，仅作研究用途，**不随本许可授权** |
| 第三方数据集（GuitarSet、Mores 等） | 各自许可（CC BY 4.0 / CC BY-NC 4.0 等），不在本仓内或按原许可使用 |
| 转录模型权重（`F:/Test/tools/transcribe/`） | gated，CC BY-NC 4.0，本就不入库 |

要引用或再分发时：代码部分按 AGPL-3.0 走，素材部分请自行确认原权利人许可。

## 待办

- [ ] `quickbms/音乐/`（乐谱数据集流水线：`scan_all_music_events.py`、`build_music_dataset.py`）是否也收编
- [ ] 吉他合成器的参数用 GuitarSet 做独立验证（现在只在《人鱼湾》一首曲子上拟合过）
- [ ] 真实乐器线：先定吉他的取向（声学物理 vs DSP/合成）
