# 参考资料

## A. 本次对话中联网检索到的来源（链接来自检索结果；内容未逐篇精读，使用前请打开核对）
- Välimäki & Tolonen，《Development and calibration of a guitar synthesizer》(JAES, 1998)
  - https://secure.aes.org/forum/pubs/journal/?elib=12131
  - 会议版/相关条目：https://secure.aes.org/forum/pubs/conventions/?elib=7185
- Erkut 等，吉他合成器模型校准与表现力参数提取（AES, 2000）
  - https://secure.aes.org/forum/pubs/conventions/?elib=9224
- Laurson, Erkut, Välimäki, Kuuskankare，《Methods for modeling realistic playing in acoustic guitar synthesis》(Computer Music Journal, 2001)
  - https://muse.jhu.edu/article/7837/pdf
  - https://vbn.aau.dk/en/publications/methods-for-modeling-realistic-playing-in-plucked-string-synthesi
- Välimäki 等，《Discrete-time modelling of musical instruments》(Rep. Prog. Phys., 2006)
  - https://www.ece.uvic.ca/~bctill/papers/numacoust/V%c3%a4lim%c3%a4ki_etal_2006.pdf
- Stanford CCRMA（Julius O. Smith）虚拟吉他教程（环路滤波校准、逆滤波估计激励）
  - https://ccrma.stanford.edu/~jos/vguitar/Conclusions.html
- Tablas de Paula & Reiss，可微分 Karplus-Strong（2025）
  - https://joshreiss.github.io/documents/2025/TablasdePaula2025Differentiable.pdf
- DAFx 2026 论文 38（可微扩展 Karplus-Strong 的参数估计）
  - https://www.dafx.de/paper-archive/2026/papers/DAFx26_paper_38.pdf
- 吉他弦/品/拨弦位置估计
  - https://vbn.aau.dk/da/publications/physical-models-for-fast-estimation-of-guitar-string-fret-and-plu
  - https://vbn.aau.dk/ws/portalfiles/portal/307980405/WASPAA19_paper.pdf

## B. 数据集与音源
- NSynth（Google Magenta；16kHz 单音；Hugging Face 卡片标注 CC BY 4.0）
  - https://huggingface.co/datasets/jg583/NSynth
  - https://www.tensorflow.org/datasets/catalog/nsynth
- GuitarSet（原声吉他，六弦拾音器分弦录音，含弦/品标注）
  - https://zenodo.org/records/1492449
  - https://ismir2018.ismir.net/doc/pdfs/188_Paper.pdf
- FluidSynth 与 SoundFont：https://www.github.com/FluidSynth/fluidsynth/wiki/SoundFont
- GeneralUser GS：https://www.github.com/ad-si/GeneralUser
- 本次渲染实际使用：FluidR3_GM.sf2（Ubuntu 包 fluid-soundfont-gm）。商用前请自行确认各音源许可证。

## C. 凭记忆列出的经典文献（本次未联网核对，引用前请核对题录）
- Karplus & Strong (1983), Digital synthesis of plucked-string and drum timbres, Computer Music Journal
- Karjalainen, Välimäki, Tolonen (1998), Plucked-string models: from the Karplus-Strong algorithm to digital waveguides and beyond, Computer Music Journal
- J. O. Smith III (1992), Physical modeling using digital waveguides, Computer Music Journal；及 commuted synthesis 相关工作
- Chaigne & Askenfelt (1994), Numerical simulations of piano strings, JASA
- Chabassier, Chaigne, Joly (2013), Modeling and simulation of a grand piano, JASA
- S. Bilbao (2009), Numerical Sound Synthesis, Wiley
- Engel 等 (2020), DDSP: Differentiable Digital Signal Processing, ICLR
- Fletcher & Rossing, The Physics of Musical Instruments
