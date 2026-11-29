# lab —— 音频转 MIDI 的两个本地后端

两个开源项目的本地部署，用来把音频转成 MIDI，再交给 `tools/autofit.py` 出九音谱。
背景与选型理由见 `文档/05_音频转录.md`（§2 模型选型、§3 输入怎么配）。

```
lab/                    只有三个脚本进 git，模型与 venv 都不在这里
  run.py            一键驱动：音频 → MIDI → 九音谱（可只到 MIDI）
  batch.py          目录级批量
  muscriptor/       空占位（venv 在仓库外的 TRANSCRIBE_HOME）
  transkun/         空占位（后端一直没装成，见下）
```

**模型和 venv 在 `F:/Test/tools/transcribe/`**，由环境变量 `TRANSCRIBE_HOME` 指定，
不设就回落到 `lab/` 自身（老布局仍可跑）：

```
F:/Test/tools/transcribe/
├── _weights/muscriptor-small    393 MB
├── _weights/muscriptor-medium   1.2 GB
├── muscriptor/.venv             809 MB
└── transkun/                    预留
```

两条硬理由，不是洁癖：muscriptor 权重是 gated（CC BY-NC 4.0），**不能跟代码一起进仓库**；
`.venv` 里写死了绝对路径，拷到别的机器必坏，只能在新位置重建。

> 2026-11-29 记录：venv 从 `lab/muscriptor/.venv` 整体搬到 `tools/transcribe/` 后，
> `Scripts/python.exe` 和所有包（torch 2.15.0+cpu）都照常工作，**唯独 `Scripts/muscriptor.exe`
> 启动器失效**（内嵌绝对路径，直接 rc=1 无输出）。所以 `run.py` 已改成
> `python -m muscriptor transcribe …`，不再依赖那个 exe。要手工跑就这样：
> ```bash
> F:/Test/tools/transcribe/muscriptor/.venv/Scripts/python.exe -m muscriptor --help
> ```

## 各自能干什么

| 后端 | 输入 | 输出 | 本机可用性 |
|---|---|---|---|
| **transkun** 2.0.1 | **独奏原声钢琴**（混音里会严重漏音） | MIDI，带力度 + 延音踏板 | ✅ 装好即用，无需联网、无需授权 |
| **muscriptor** 0.4.0 | 整首混音，可指定乐器（35 组） | MIDI / JSON / 乐谱 | ✅ 已跑通（small 走本地权重） |

九音手碟只有 20 半音、7 个音级，**要的是一条旋律线**。所以「勾哪个乐器」比「用哪个模型」重要——
详情见 `文档/05` §3，一句话：有人唱就只勾 `voice`（不是 vocals），纯钢琴勾 `acoustic_piano`。

## 用法

```bash
# 35 个乐器组的中英对照（英文 id 进命令行，中文名只做显示）
py -3.13 lab/run.py --list-instruments

# 独奏钢琴，直接出 duet 档九音谱
py -3.13 lab/run.py "卡农 经典钢琴版 -dylanf.flac" --backend transkun --score duet

# 流行歌，只取人声，出 melody 档
py -3.13 lab/run.py 某首歌.mp3 --backend muscriptor --instruments voice --model small --score melody

# 只要 MIDI（不写 --instruments 就是原声钢琴；要自动检测必须显式写 auto）
py -3.13 lab/run.py 某首歌.mp3 --backend muscriptor --no-score

# 4G 卡跑 large：权重转半精度，显存从 5.2G 降到 ~2.6G
py -3.13 lab/run.py 某首歌.mp3 --backend muscriptor --model large --dtype float16 --no-score

# 整目录批量（断点续跑、失败不中断、最后出 batch_report.csv）
py -3.13 lab/batch.py ../音乐 --model medium --instruments acoustic_piano --out lab/out/batch --limit 3
```

`--instruments` **默认 `acoustic_piano`**：留空（自动检测）会把钢琴曲拆成 `drums + electric_bass`，
实测 small 和 medium 都会，medium 拆得更狠。要自动检测写 `--instruments auto` 或 `--auto-instruments`。

`run.py` 转完会自动打印**密度自检**：单旋律 2–3 音/秒，钢琴独奏 4–6，整首混音 8+
（`文档/05` §3）。密度超了就是乐器勾错了，不用听回放也能发现。

## muscriptor 的权重授权（必需）

权重是 gated（CC BY-NC 4.0），没有 token 会停在 `Loading model…` 然后报
`the MuScriptor model weights are gated`。三步：

1. 登录 https://huggingface.co ，打开 https://huggingface.co/MuScriptor/muscriptor-small
   点同意许可（**自动通过**，不用等审核）。medium / large 同理，各点一次。
2. 建只读 token：https://huggingface.co/settings/tokens → New token → 类型 `Read`
3. 两种用法任选：
   - 写进文件：`mkdir -p ~/.cache/huggingface && echo hf_xxx > ~/.cache/huggingface/token`
   - 或每次带环境变量：`HF_TOKEN=hf_xxx py -3.13 lab/run.py ...`

授权后权重会在首次使用时下载到 `~/.cache/huggingface/hub/`（约 393MB / 1.17GB / 5.21GB，都是 **fp32**）。

**前提：账号要先验证邮箱。** 没验证的话 `/settings/tokens` 会停在
`Verify Your Email` 页面，既建不了 token，点「同意许可」也不会生效——
先去邮箱点验证链接，再回来做上面三步。

本机已经做完：token 在 `~/.cache/huggingface/token`（Read 权限，名字 `handpan-lab2`）。

### HF 下载在本机会 502，所以权重是 curl 下来的

`hf_hub_download()` 走 httpx/Xet，经过本机代理会 `ProxyError: 502 Bad Gateway`，
但同一条 URL 用 curl 走同一个代理能跑到 5.8MB/s。所以 small 的权重是用 curl 拉下来的：

```bash
T=$(cat ~/.cache/huggingface/token)
mkdir -p "$TRANSCRIBE_HOME/_weights/muscriptor-small"
curl -L -x http://127.0.0.1:7890 -H "Authorization: Bearer $T" \
  "https://huggingface.co/MuScriptor/muscriptor-small/resolve/main/model.safetensors" \
  -o "$TRANSCRIBE_HOME/_weights/muscriptor-small/muscriptor-small.safetensors"
curl -sL -x http://127.0.0.1:7890 -H "Authorization: Bearer $T" \
  "https://huggingface.co/MuScriptor/muscriptor-small/resolve/main/config.json" \
  -o "$TRANSCRIBE_HOME/_weights/muscriptor-small/config.json"
```

`run.py --model small` 会**优先用 `$TRANSCRIBE_HOME/_weights/` 下的本地权重**，找不到才回落到 HF
（`local_weights()`）。文件必须叫 `muscriptor-small.safetensors`——muscriptor 会从文件名
或同目录 `config.json` 推架构（默认 `TRANSCRIBE_HOME=F:/Test/tools/transcribe`）。

授权后权重正常会进 `~/.cache/huggingface/hub/`（393MB / 1.17GB / 5.21GB，都是 **fp32**）。

### 模型尺寸怎么选（本机实测边界）

| 项 | 实测值 |
|---|---|
| GPU | GTX 960 / 2048 MiB / sm_52 / 驱动 582.66 |
| torch | 两个 venv 里都是 **CPU 版**（CUDA 轮子要另装 ~3GB） |
| 内存 | 16 GB 物理，部署时可用 6.6 GB |

三档的真实体积（HF API 查的 `model.safetensors`）：**393MB / 1.17GB / 5.21GB，都是 fp32**。
`cuda` 上默认就是 fp32 加载权重、只有计算走 fp16 autocast（`transcription_model.py:307`），
所以 1.4B 的 large 默认要吃 5.2GB 显存，加运行时约 6.5–8GB。
「2.8GB」是 `1.4B × 2 字节` 折成 **fp16** 之后的数字，得显式加 `--dtype float16` 才是那个量级
（此时整卡约 4GB，4G 卡短音频能试、长音频会 OOM）。

结论：**small(103M) 当主力验证，medium(307M) 是上限，large(1.4B) 在本机不现实**
（fp32 约 5.2GB，会换页）。要跑 large 就租 GPU（默认 fp32 需 ≥8GB 显存，`--dtype float16` 约 4GB）。

**Pascal 老卡（GTX 960/1050 Ti/1060/1080 Ti，sm_52/sm_61）不能用新版 torch 的 GPU 加速**：
PyTorch 2.8 起的 cu128/cu129 轮子删了 Maxwell/Pascal kernel，跑了只会报
`CUDA error: no kernel image is available`。要用 GPU 得压到
`torch==2.7.1 --index-url https://download.pytorch.org/whl/cu126`。
Turing 及以上（GTX 1650/1660、RTX 20 系以后）没有这个问题。

### 2026-11-09 追加：GGUF 路线与「内存换显存」的真实答案

上一节的结论只针对 **PyTorch + fp32 + 显存**。换成 `muscriptor.cpp`（C++/ggml 移植）后
账要重算，因为它的 F16 GGUF 权重**不是 gated**（`DamRsn/muscriptor-gguf`，API `gated:false`），
而 Python 版的 safetensors 是 gated，medium/large 必须先点许可。

三档在 ggml 下的真实占用（`docs/PERFORMANCE.md`，权重 F16 + KV cache F32）：

| 档位 | 权重 | KV cache | 合计常驻 | 2 GB 卡（剩 ~1 GB） |
|---|---:|---:|---:|---|
| small | 209 MB | 218 MB | ~0.43 GB | ✅ 轻松 |
| medium | 618 MB | 499 MB | ~1.1 GB | ⚠️ 清桌面能塞，紧 |
| large | 2.74 GB | 1.5 GB | ~4.3 GB | ❌ 放不下 |

速度（实时系数，>1 比实时快；M1 Pro 8P+2E / i7-10710U 6 核实测）：

| 档位 | CPU | Metal | 折算到本机（E5-2666 v3 10 核） |
|---|---|---|---|
| small | 1.94x | 3.48x | 约 1.5–2x，4:28 的歌 2–3 分钟 |
| medium | 0.69x | 1.56x | 约 0.2–0.3x，4:28 的歌 **15–20 分钟** |
| large | —（未测） | 0.48x | 理论上 0.05x 量级，**一首歌 1 小时以上** |

i7-10710U 上 medium 的 CPU 变体差异极大：`x86-64-v2`（无 AVX2）只有 0.09x，
`x86-64-v3`（AVX2+FMA+F16C）0.21x —— 差 2.3 倍。E5-2666 v3 是 Haswell，属 v3 档。

**「内存换显存」三层说清楚：**

1. **PyTorch 版现在就是纯内存跑**（两个 venv 都是 CPU 轮子），所谓「用内存代替显存」已经发生了，
   代价是没有 GPU 加速。medium 在内存里只要 1.17 GB 权重 + 运行时，16 GB 机器完全够。
2. **Windows 的「共享 GPU 内存」不是免费的**：WDDM 会自动把超出的显存放到系统内存，
   但走 PCIe 3.0 x16（~12 GB/s vs 显存 112 GB/s）。推理每层权重反复读，实测是**比纯 CPU 更慢**，
   所以别指望 `cudaMallocManaged` 那套在这种场景救场。PyTorch 的 `device_map` 逐层 offload
   在 muscriptor 里没有暴露，不能手动配。
3. **真正省显存的只有降精度**：`--dtype float16`（PyTorch 版，权重减半）或 GGUF F16/Q 量化
   （ggml 版）。ggml 还多一个 **Vulkan** 后端 —— GTX 960 能跑，不依赖被删掉的 Pascal CUDA kernel。

结论（2026-11-09）：**本机最划算的是 ggml 版 medium 走 CPU**（1.1 GB 内存、15–20 分钟/首、
效果≈官方 demo 档），GPU 只能加速 small/medium 且要清桌面抢那 1 GB。
large 在本机只能租卡（fp32 ≥8 GB 显存；f16 ≥4.3 GB）。
装 ggml 版要先有 VS Build Tools + CMake + Ninja（本机现在**都没有**），
权重 `uv run msl-fetch --size medium` 或直接 curl `DamRsn/muscriptor-gguf` 的 `v1/*.gguf`。

### 2026-11-09 实测：medium 跑通了，而且就是网页 demo 那个档

用户在 `muscriptor.kyutai.org` 上转的《城南花已开》效果明显好，怀疑是模型大。
点了 medium/large 的 gated 许可后（`config.json` 才从 403 变 200），本机实跑三组：

| 组合 | 耗时 | 音数 | 起音 | 同刻≥2 | distinct | 音域 |
|---|---:|---:|---:|---:|---:|---|
| small + 只勾 piano | 5m41s | 1405 | 865 | 351 | 31 | 35–88 |
| medium + 只勾 piano | 14m48s | 1305 | 860 | 288 | 30 | 33–88 |
| medium + 自动检测 | 17m47s | 1387 | 854 | 290 | 33 | 29–88 |
| **网页版**（用户导出） | — | **1303** | **791** | **334** | **30** | **33–88** |

**结论一：网页版就是 medium。** 同参数下 ±100 ms 音符重合 **99.2% / 99.3%**，音高集合完全相同，
同刻最多键都是 7。时间差中位数 −49 ms、p10~p90 −65~−21 ms，是整体平移（网页上传时重编码裁了开头几十毫秒），
不是漏音。网页导出还做了时间量化：起音 791 比 medium 的 860 少、同刻≥2 反而多（334 vs 288），
所以 ±20 ms 容差下重合只有 3.8%——比差异别用 20 ms 尺。

**结论二：「勾乐器」比「换大模型」重要得多。** 不传 `--instruments` 时，small 和 medium **都**会把这首
钢琴曲拆成 `acoustic piano + drums + electric bass` 三条轨（medium 拆得更狠：鼓 241 音 vs small 167），
音域一路掉到 MIDI 29。用户觉得网页版"整整齐齐"，主因是网页上勾了只转钢琴。
**跑 muscriptor 一定要带 `--instruments`**，别信 auto。

**结论三：medium 比 small 干净，但没到"必须"的程度。** 折到九音后的手碟指标
（`tools/cmp_transcripts.py`）：small 4.63 次/秒、同键 <0.35 s 连击 203；medium 4.48 / 178；
网页 4.46 / 174。medium 少 14% 连击、密度低 3%，代价是 3 倍时间。

耗时与内存：medium fp32 在这台机（Xeon E5-2666 v3 / 16 GB）是 **0.30× 实时**，峰值内存占掉约 2 GB，
当时可用只剩 3.1 GB，能跑但没余量。


## 两个部署时踩到的坑（重装时会再遇到）

1. **transkun 必须用 Python 3.10。** 它依赖 `ncls`（C 扩展），PyPI 上 Windows 预编译轮子
   只有 `cp310`（0.0.68 及更早）。本机没有 Windows SDK，源码编译会死在
   `pyconfig.h: 无法打开包括文件 "io.h"`。做法：
   ```bash
   uv python install 3.10
   uv venv --python 3.10 .venv
   uv pip install --python .venv/Scripts/python.exe "ncls==0.0.68"
   uv pip install --python .venv/Scripts/python.exe transkun
   uv pip install --python .venv/Scripts/python.exe "setuptools<80"   # pkg_resources
   ```
   最后一步是必需的：`transkun/transcribe.py` 里 `import pkg_resources`，
   而 setuptools ≥ 81 已经删掉了它。

2. **代理环境变量有毒。** 这个 shell 里 `HTTPS_PROXY=127.0.0.1:10816` 是死的，
   会让 HF 下载报 `ProxyError: 502 Bad Gateway`；系统代理（注册表）是 `7890`，是通的。
   `run.py` 已经把 `ALL_PROXY/HTTP(S)_PROXY` 全部剥掉，只按 `--proxy`（默认 7890）显式注入。
   手敲命令时要自己带上：
   ```bash
   HTTPS_PROXY=http://127.0.0.1:7890 HTTP_PROXY=http://127.0.0.1:7890 muscriptor transcribe ...
   ```
   注意别写 `ALL_PROXY=`（空值），httpx 会把它当成一个空 URL，报
   `UnsupportedProtocol`。

3. 中文路径不影响 pip/wheel 安装，但**一旦要编译 C 扩展就会崩**：cl.exe 拿到的 include
   路径被 GBK/UTF-8 搅成乱码。这也是坚持用预编译轮子的原因之一。

## 测速参考（CPU，纯本机）

| 后端 | 20 秒音频 | 折算 |
|---|---|---|
| transkun | 67 秒 | 约 3.3 倍实时；5 分钟的歌 ≈ 17 分钟 |
| muscriptor small | **13.3 秒**（20s 片段）；全曲 300.9s 约 3.3 分钟 | 约 **1.5 倍实时**，长音频更快 |

muscriptor 在 CPU 上其实不比 transkun 慢（同一首卡农：transkun 3m38s、muscriptor 约 3m20s），
而且它给的是**实测 BPM**（60.41），transkun 写死 120。

要批量处理就租 GPU，别在本机堆。链路本身是「转录 → autofit」，autofit 那步单核 1 秒级，
不是瓶颈。

## 2026-11-09 追加：`batch.py` 与 Linux（租卡）

`lab/batch.py` 是目录级批量驱动，两端通用：

```bash
python lab/batch.py 音频目录 --model medium --instruments acoustic_piano \
       --out 输出目录 --limit 3      # 先试水三首量真实倍率，再跑全量
```

- 已有同名 `.mid` 就跳过（`--force` 重跑），一首失败不中断，每首日志单独存 `<out>/<名字>.log`；
- 最后写 `batch_report.csv`：文件 / 状态 / 耗时 / 音数 / **实时倍率**；
- 默认**不递归**：`音乐/` 下面挂着整棵 rocomusic 快照，`--recursive` 才进子目录；
- `--proxy` 默认 `none`（租的机器上没有本地 7890 代理，留着会每次等超时）。

搬到 Linux 卡上只要三件事：

1. **别拷 `.venv`**（Windows 的 `.exe`/DLL 不通用），`python3 -m venv muscriptor/.venv && pip install muscriptor`；
2. **权重可以拷**：`_weights/muscriptor-medium/{config.json,*.safetensors}` scp 过去即可，
   顺带绕开 gated 授权与 1.17 GB 重下；
3. **装 ffmpeg/ffprobe**（转 wav 与时长探测都要）。

`run.py` 的 `VENV` 已按 `os.name` 选 `Scripts/*.exe` 或 `bin/*`，没有别的 Windows 硬编码。
显存与成本估算见 `文档/05_音频转录.md` §6。

**租到卡之后照着做**：`文档/05` §6 是逐步清单（选镜像 → scp → venv 加
`--system-site-packages` 复用镜像的 CUDA torch → `--device cuda --dtype float16` 试跑 →
`--limit 3` 标定倍率 → 全量 → 只拉回 `.mid` 与 `batch_report.csv`），
附 6 条「只在租卡时才会咬人」的对照表（代理超时、装了 CPU 版 torch、OOM、缺 ffmpeg 等）。
