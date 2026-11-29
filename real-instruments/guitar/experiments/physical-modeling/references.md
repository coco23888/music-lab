# 参考资料

> **2026-11-29 联网逐条核对**：卷期页、DOI、作者、可下载入口都查过了。
> 标记含义：✅ 题录已确认 ｜ 🔗 有直链 PDF ｜ ⚠️ 原链接失效/需登录，已给替代入口。
> 上一版 A 节只记了检索结果链接（未核内容），C 节是凭记忆列的（未核题录）——本版把这些全部落定。

## A. 弦模型与合成器（本项目直接依据）

| 文献 | 题录（已核对） | 入口 |
|---|---|---|
| Karplus & Strong 1983 | Digital Synthesis of Plucked-String and Drum Timbres, *Computer Music Journal* **7(2): 43–55**, Summer 1983 ✅ | 🔗 [作者主页 PDF](https://users.soe.ucsc.edu/~karplus/papers/digitar.pdf) ｜ JSTOR 3680062 |
| Jaffe & Smith 1983 | Extensions of the Karplus-Strong Plucked-String Algorithm, *CMJ* **7(2): 56–69** ✅ | 与上一篇同期，常一起引 |
| Karjalainen, Välimäki & Tolonen 1998 | Plucked-String Models: From the Karplus-Strong Algorithm to Digital Waveguides and Beyond, *CMJ* **22(3): 17–32**, Fall 1998 ✅ | 🔗 [Aalto 版 PDF](http://users.spa.aalto.fi/vpv/publications/cmj98.pdf) |
| Smith 1992 | Physical Modeling Using Digital Waveguides, *CMJ* **16(4): 74–91**, Winter 1992 ✅ | 🔗 [CCRMA PDF](https://ccrma.stanford.edu/~jos/pmudw/pmudw.pdf) |
| Välimäki, Pakarinen, Erkut & Karjalainen 2006 | Discrete-time modelling of musical instruments, *Rep. Prog. Phys.* **69(1): 1–78** ✅ DOI 10.1088/0034-4885/69/1/R01 | 综述，环路滤波/激励/失谐都覆盖 |
| Välimäki & Tolonen 1998 | Development and Calibration of a Guitar Synthesizer, *JAES* **46(9): 766–778**, Sept 1998 ✅ | ⚠️ `secure.aes.org/...elib=12131` 返回 **401**，改用 [aes.org/publications/elibrary-page?id=12131](https://aes.org/publications/elibrary-page?id=12131) |
| Erkut, Välimäki, Karjalainen & Laurson 2000 | Extraction of Physical and Expressive Parameters for Model-Based Sound Synthesis of the Classical Guitar, *AES Conv. 108*, Paper 5114, pp. 5114:1–18, Feb 2000 ✅ | ⚠️ `elib=9224` 同样 401，用 [id=9224](https://aes.org/publications/elibrary-page?id=9224) |
| Laurson, Erkut, Välimäki & Kuuskankare 2001 | Methods for Modeling Realistic Playing in Acoustic Guitar Synthesis, *CMJ* **25(3): 38–49** ✅ DOI 10.1162/014892601753189529 | ⚠️ `muse.jhu.edu/article/7837/pdf` 返回 **503**，改用 DOI 或 [Aalto 记录](https://research.aalto.fi/fi/publications/methods-for-modeling-realistic-playing-in-acoustic-guitar-synthes/) |
| Tablas de Paula, Marttila & Reiss 2025 | Differentiable Karplus-Strong, **DMRN+20 工作坊论文**（King's College London, 2025-12-16）✅ | 🔗 [PDF](https://joshreiss.github.io/documents/2025/TablasdePaula2025Differentiable.pdf) ｜ [项目页](https://ptablasdpaula.github.io/DiffKarplusStrong_DMRN20) |
| Tablas de Paula, Marttila, Díaz, Román, Benetos & Reiss 2026 | Sound Matching with a Differentiable Karplus-Strong Algorithm, *Proc. DAFx26*（Cambridge, MA）**pp. 306–313**, 2026 ✅ | 🔗 [DAFx PDF](https://www.dafx.de/paper-archive/2026/papers/DAFx26_paper_38.pdf) ｜ [arXiv:2610.28043](https://arxiv.org/abs/2610.28043) |

**上一版的三处错误，已改：**
1. DAFx26 那篇的标题不是"可微扩展 Karplus-Strong 的参数估计"，而是 **Sound Matching with a Differentiable Karplus-Strong Algorithm**；页码 306–313，arXiv 2610.28043。
2. "Tablas de Paula & Reiss (2025)" 漏了第二作者 **David Marttila**，而且它不是期刊论文，是 **DMRN+20 工作坊**摘要。
3. Erkut 2000 漏了第四作者 **Mikael Laurson**；它是 AES 108 届大会 Paper 5114，不是期刊。

## B. 声学物理（面板、琴体、弦损耗）

| 文献 | 题录（已核对） | 说明 |
|---|---|---|
| Fletcher & Rossing 1998 | *The Physics of Musical Instruments*, 2nd ed., Springer, ISBN 0-387-98374-0，xix+756 pp ✅ | **第 9 章 "Guitars and Lutes" 从 p.239 起**——亥姆霍兹（琴腔内空气）共振、面板模态、弦振动都在这章，是补 3/4 层最直接的一本 |
| Chaigne & Askenfelt 1994 (I) | Numerical simulations of piano strings. I. A physical model for a struck string using finite difference methods, *JASA* **95(2): 1112–1118** ✅ DOI 10.1121/1.408459 | 弦的黏弹损耗 + 刚度建模 |
| Chaigne & Askenfelt 1994 (II) | …II. Comparison with measurements…, *JASA* **95(3): 1631–1640** ✅ DOI 10.1121/1.408549 | 与实测对照 |
| Chabassier, Chaigne & Joly 2013 | Modeling and simulation of a grand piano, *JASA* **134(1): 648–665** ✅ DOI 10.1121/1.4809649 | 弦—音板—声场全耦合；🔗 [ENSTA PDF](https://perso.ensta-paris.fr/~touze/PDF/Batwoman/chabassier-jasa.pdf) |
| Bilbao 2009 | *Numerical Sound Synthesis: Finite Difference Schemes and Simulation in Musical Acoustics*, Wiley, ISBN 978-0-470-51046-9，456 pp ✅ | 时域有限差分；第 7 章含 stiff string 与频率相关损耗 |
| Engel, Hantrakul, Gu & Roberts 2020 | DDSP: Differentiable Digital Signal Processing, *ICLR 2020*，arXiv:2001.04643 ✅ | 可微合成的范式来源 |

## C. 数据集与音源

- **NSynth**（16 kHz 单音，Magenta）✅ 仍在：<https://www.tensorflow.org/datasets/catalog/nsynth> ｜ HF 卡片 <https://huggingface.co/datasets/jg583/NSynth>
- **GuitarSet**（六弦拾音器分弦、带弦/品标注）✅ 记录页可用：<https://zenodo.org/records/1492449>，论文 <https://ismir2018.ismir.net/doc/pdfs/188_Paper.pdf>
  - 这正是"换一把琴做独立验证"最省事的入口：它自带 hex pickup 分弦信号，可以直接比"同一根弦、不同拨弦位置"的频谱
- WASPA A19「快速估计弦/品/拨弦位置」✅ <https://vbn.aau.dk/ws/portalfiles/portal/307980405/WASPAA19_paper.pdf>
- FluidSynth / SoundFont、GeneralUser GS：本次渲染实际用的是 **FluidR3_GM.sf2**，商用前自行确认许可

## D. 这些论文能对上我们哪条结论

不是"读过"，是"哪一条结论有外部依据支撑"：

| 我们的观察 | 文献里的对应 |
|---|---|
| 拨弦点决定哪些谐波被削（`pick_pos` 0.15 最像原版） | Karplus-Strong 原始论文就用平均滤波的梳状特性解释这一点；Fletcher & Rossing 第 9 章给了节点判据（拨在 1/n 处，第 n 次谐波缺失） |
| 衰减随音高变快（`rate0=5.5 dB/s, alpha=0.3`） | 弦的黏弹损耗 + 桥端声辐射都随频率上升，Välimäki 2006 与 Chaigne I 的损耗模型都是这个形状；我们拟合出的 alpha=0.3 属同一量级，不算异常 |
| "点按感"来自高频过多（质心 2975 → 383 Hz，原版 307） | 与 Karjalainen 1998 关于环路滤波（loop filter）决定亮度一致；EQ 匹配本质是逆滤波，CCRMA 虚拟吉他教程里有同一套做法 |
| 扫弦不是同时起音（原版 60–130 ms 展开） | Laurson 2001 把 strumming/plucking style 作为演奏层参数建模，正是这一项 |
| 我们缺面板/音孔，"合成比原版干净" | DAFx26 那篇的结论同向：可微 KS 在 **E2–E3 低音区和高力度下明显变差**，作者归因于**未建模的非谐性与非线性**，并明确说"我们没建琴体，而 100/200 Hz 正是亥姆霍兹与面板模态所在" |

最后一条值得单独说：DAFx26 论文自己承认 **H+N（谐波加噪声）基线的重建保真度多数指标优于可微 KS**。也就是说"纯 KS + EQ 拟合"这类做法的天花板是已知的，不是我们没调好——要再往上走，得加非谐性（环路里串全通）和琴体（warped 平行滤波器或实测 IR），这跟我们 notes 里"3、4 层还没做"的判断一致。

## E. 2026-11-29 新查到的资料（都能直接用）

### E1. 65 把古典吉他的**实测琴体** —— 最值得先动的一项

| 项 | 内容 |
|---|---|
| 数据 | Robert Mores, *Archive for the acoustical documentation of classical Spanish guitars, flamenco guitars and romantic guitars*, Zenodo **[4604577](https://zenodo.org/records/4604577)**，CC BY 4.0，1.10 GB / 342 文件 |
| 只需一个文件 | `qualified_selected_impulses.mat`（**32.7 MB**）= 桥端敲击的原始冲激响应矩阵（MATLAB，scipy 可读）；其余 300 多个是琴的照片与桥导纳曲线图 |
| 覆盖 | 65 把琴、1803–2018，Torres / Pagés / Romanillos / Fleta / Conde / Bellido 等；7 个测量点（含汉堡消声室、巴塞罗那音乐博物馆） |
| 方法+代码 | Ducceschi, Russo & Webb, *Measurement-Informed Nonlinear Modal Synthesis of 65 Classical Guitars*, **DAFx26 paper 40** ｜ 试听仓库 [Nemus-Project/65_modelled_guitars](https://github.com/Nemus-Project/65_modelled_guitars) |
| ⚠️ 代码现状 | 该 GitHub 仓库**只有音频样本**（9 把琴 × 6 个空弦，其中 49 号还带 5 个力度）+ 乐曲片段，**没有**合成代码与逐琴模态参数。项目博客写"会开放参数与代码"，但截至今天没放。真正能直接用的是 Zenodo 里的 `qualified_selected_impulses.mat` + 两个 MATLAB 脚本（`batch_extract_bridge_mobility_archive.m`、`create_fig_archive.m`）。 |

做法（可照抄的一串）：H1 频响 → 拾峰（按突出度与最小间隔）→ −3 dB 带宽估阻尼 → 正则化最小二乘拟合实数留数 →
桥柔量 `H_b(ω)=Σβ_j/((ω_j^b)²−ω²+2iσ_j^bω)`，辐射路径另拟极点留数模型（低音/高音侧分开，好出立体声）→
与非线性弦在桥点**双向**耦合；没拨的 5 根弦当同情共振谐振器组。

**对我们的意义**：直接替换 `synth_v2.py` 里 `body()` 那两个硬编码的 100 / 215 Hz——这是 v2 在 63–125 Hz 仍差 −5.7 dB 的唯一原因。
**注意**：数据全是古典/弗拉门戈吉他（尼龙、扇梁），不是钢弦民谣；我们那段录音属于哪种还没确认。

### E2. 可微 / 神经路线（2025–2026）

| 文献 | 一句话 | 入口 |
|---|---|---|
| Fu, Yeh & Yang 2026（投 ICASSP 2027） | **Expressive Guitar Synthesis via Controllable Latent Flow Matching**：先把 MIDI 变成**可编辑的分弦 f0 / 幅度轨迹**，再用 latent flow matching 渲染；GuitarSet 主观分 3.04 高于单阶段 2.54、DDSP-Guitar 2.62 | [arXiv 2610.36786](https://arxiv.org/abs/2610.36786) ｜ [代码+试听](https://weifu3024.github.io/ctrl-lfm-guitar-synth/) |
| Wang, Cooper, Juvela, Sturm & Yamagishi 2023 | **DDSP-Guitar**：分弦 MIDI → DDSP 波形合成，带预训练统一模型、pitch/legato 控制 | [erl-j/ddsp-guitar](https://github.com/erl-j/ddsp-guitar) ｜ [arXiv 2309.07658](https://arxiv.org/abs/2309.07658) |
| Wiggins 等 2023（WASPAA） | **A Differentiable Acoustic Guitar Model for String-Specific Polyphonic Synthesis**：可微的弦+琴体，不是纯黑盒 | [andywiggins/ddsp-guitar-synth](https://github.com/andywiggins/ddsp-guitar-synth) |
| Luan, Okada, Tabata & Scavone 2026（McGill/Yamaha） | **PINN 解有刚度的吉他弦**，含拨弦的不连续初值；与激光测振、FDTD 三条对照 | [arXiv 2609.21795](https://arxiv.org/abs/2609.21795) |

**结论**：2026 年的前沿已经不在"KS + 全局 EQ"，而是两条——「分弦演奏轨迹 + 可微/神经渲染」和「实测琴体 + 非线性弦」。
我们现在正好卡在交叉口：KS 是 E1 那条路的简化版（缺实测琴体），也是 E2 那条路的低保真替身。

### E3. 数据集（换琴/换曲做独立验证用）

| 数据集 | 规模 | 有分弦标注 | 许可 |
|---|---|---|---|
| **GuitarSet** 2018 | 360 段 / 3 h / 6 位演奏者，六路拾音 | ✅ 弦+品+和弦+拍 | CC BY 4.0 |
| **EGDB** 2022 | 电吉他 DI + 3 种音箱渲染，2 h | ✅ 分弦 MIDI | 开放（Drive） |
| **SynthTab** 2024 | 从 Guitar Pro 合成，**6 万首 / 约 2 TB**（只要标注约 1 GB） | ✅ | 见仓库 |
| **Guitar-TECHS / GAPS / GOAT** | 技巧标注 / 无弦信息 / 扩充 | 部分 | 各自页面 |

一份 2026-09 的横向对比（规模、许可、踩坑点都写了）：<https://github.com/chessfromthefuture/autotabv2/blob/master/docs/datasets.md>

## F. 还没核的

- 篇目里凡标 ✅ 的都已确认；没有"凭记忆"的条目了。
- 尚未核对的是**内容**：上表 D 的对应关系是按摘要与领域常识判断的，具体公式/参数以原文为准（尤其 Fletcher & Rossing 第 9 章的数值）。
