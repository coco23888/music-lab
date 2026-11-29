# _toolchain · 游戏音频素材工具

游戏内乐器的**音频侧**工具链：`.bnk` → 事件/分组 → `.wem` → `.wav` / `.mp3`。
换游戏（原神、其他）只换输入的 bnk 和 bank 目录，脚本不用改。

## 谁负责什么（重要）

| 环节 | 归谁 | 为什么 |
|---|---|---|
| PAK 解包 → 原始资产（含 `WwiseAudio/Android/*.bnk`） | `F:/Test/roco-lua/RocoClientToolkit/tools/pak/s4` | 含密钥与 CUE4Parse 依赖，跟着游戏版本换代（quickbms→cue4parse→s4），是**全客户端通用**能力，不该塞进音乐项目 |
| `.bnk` → 事件 / RanSeq 分组 → `.wem` | **本目录 `bank_extract.py`** | 只依赖 Wwise 格式，跟客户端版本无关 |
| `.wem` → `.wav`/`.mp3` | **本目录 `decode.py`** + 自带 vgmstream | 同上 |
| 音高/音名索引、出谱、播放、网页、APP | `roco-handpan/`（各乐器仓库自己） | 属于"怎么用这些采样"，各乐器不同 |

精灵叫声（`Sound` 直连、按宠物名拼事件）**不属于本目录**，留在
`quickbms/精灵声音/` 与 `模型加载测试/exporter`（C# 版 `AudioExport.cs`）。

## 目录

```
_toolchain/
├── paths.py            路径常量：解包产物根、vgmstream 位置（都可用环境变量覆盖）
├── wwise_bank.py       Wwise SoundBank 读取（v135 实测偏移；MusicSegment/Playlist/Track 都能走）
├── bank_extract.py     CLI：概览 / 事件链路 / RanSeq 分组 / 导出 wem / 事件名哈希反查
├── decode.py           CLI：wem → wav|mp3|flac（vgmstream + ffmpeg）
└── _tools/vgmstream-win64/   自带解码器（11 MB，随仓库走，不依赖 PATH）
```

## 依赖

- Python 3.13，无第三方包
- `ffmpeg`：只在出 mp3/flac 时需要，按 PATH → `C:\ffmpeg\bin\ffmpeg.exe` 找
- 解包产物：默认 `F:\roco\UE4\quickbms\AndroidExports\zhengshi\261101\...`，
  换版本时设环境变量：

```powershell
$env:ROCO_EXPORT_ROOT = 'F:\roco\UE4\quickbms\AndroidExports'
```

## 三步跑通

```powershell
cd F:\Test\MusicResearch\game-instruments\_toolchain

py -3.13 bank_extract.py --groups              # 9 组 × 4 变体（手碟音符分组）
py -3.13 bank_extract.py --dump-wem out/wem   # 49 个 wem 落地
py -3.13 decode.py --src out/wem --dest out/wav --format wav
```

实测：`Interactive_Toy_Instrument.bnk` v135，177 个对象 / 49 内嵌 wem → 49 个 wav 全成功。

## 两类 bank 的差别（踩过的坑）

- **器乐 bank**（`Interactive_Furniture` / `Music_WeilianOrgan` / `Interactive_S5_WanJu`）
  事件能一路走到 wem，用 `--events`；有的 bank 媒体是散装 `.wem` 而不是内嵌，脚本两种都认。
- **玩具乐器 bank**（`Interactive_Toy_Instrument`，手碟在里面）
  `Event → Switch` 的 body 里只有它自己的父混音器 id，没有静态子节点 id（全 body 扫过），
  子节点由游戏内 switch 参数选，**bank 里查不出静态映射**。所以这个 bank 只能认 `--groups`。
- `ACTOR_MIXER` 绝不能当子节点跟：它是整个 bank 共用的父混音器，跟着走会把所有 Sound 都捞进来
  （修复前 37 个事件全解析成同一组 49 个 wem）。`wwise_bank.py` 里已注释说明。

## 与旧实现的关系

- `F:/roco/UE4/quickbms/音乐/wwise_bank.py`：本目录这份的出处，**旧版**（含 ACTOR_MIXER 跟随的坑）。
  现在以本目录为唯一权威，那边只作历史。
- `roco-handpan/tools/bank_probe.py`、`bank_groups.py`：已删，能力并入 `bank_extract.py`
  （`--events` / `--groups`），历史看 git。
- `quickbms/精灵声音/scripts/wwise_bank.py`：叫声那条线还在用，不在本项目范围。

## 已知限制

- 事件名反查只能穷举：bank 只存 FNV-1 哈希，`--hash 名字…` 用来试候选名。
- `--groups` 输出的是 bank 内部顺序，**不保证等于游戏里 9 个音的高低位顺序**；
  手碟那份已按实测音高对齐过（`roco-handpan/data/s4_bank_wems.json`），换游戏要重新对齐。
- 未收编：`quickbms/音乐/` 里的 `scan_all_music_events.py`、`build_music_dataset.py`
  （乐谱数据集流水线），要的话再搬。
