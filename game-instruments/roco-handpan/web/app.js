/* 手碟 · 九音 —— 盘面交互 */
(function () {
  'use strict';

  const NS = 'http://www.w3.org/2000/svg';
  const CX = 400;
  const CY = 400;
  const RING_R = [0, 134, 258];   // 中央 / 内环 / 外环 的半径
  const PAD_R = [66, 52, 56];     // 音位圆的大小

  /* ---------- 两种排列 ----------
     ring  ：手碟俯视，中心 Ding + 内环 3 + 外环 5
     stage ：游戏内截图那套 3 / 5 / 1 三排，上排与中排第 2~4 个对齐，下排与中排第 3 个对齐。
             坐标按截图比例量出来（原图 603×331），画布收到 636×452 让音位占满宽度。 */
  const STAGE_POS = {
    60: { x: 268, y: 84 },    // T  C4
    62: { x: 390, y: 84 },    // Y  D4
    64: { x: 512, y: 84 },    // U  E4
    52: { x: 146, y: 220 },   // F  E3
    53: { x: 268, y: 220 },   // G  F3
    55: { x: 390, y: 220 },   // H  G3
    57: { x: 512, y: 220 },   // J  A3
    59: { x: 634, y: 220 },   // K  B3
    45: { x: 390, y: 356 }    // B  A2
  };
  const STAGE_PAD_R = 54;

  const LAYOUTS = {
    ring:  { viewBox: '0 0 800 800', ico: '\u25C9', txt: '盘面', panSpan: 340 },
    stage: { viewBox: '72 0 636 452', ico: '\u25A4', txt: '三排', panSpan: 300 }
  };
  // 旧键 handpan.layout 记住的是圆鼓。横板改成默认后换一把钥匙，避免还打开圆鼓。
  const LAYOUT_STORE = 'handpan.board';
  let layout = 'stage';
  let allNotes = [];

  const audio = new window.HandpanAudio();
  const noteMap = new Map();      // midi → 音符元数据（含坐标）
  const keyMap = new Map();       // 键位字母 → midi
  const holds = new Map();        // pointerId → 长按连击定时器

  /* 音位标记两种模式。数字用游戏图集原图，音名是原来的排版；
     键位字母的位置/字号两套不一样，按下标分别生效。 */
  const LABEL_MODES = {
    digit: { keyY: 0.76, keySize: 0.19, num: true, note: false, ico: '\u2461', txt: '简谱' },
    note:  { keyY: 0.31, keySize: 0.30, num: false, note: true, ico: 'A', txt: '音名' }
  };
  const LABEL_STORE = 'handpan.labels';

  /* 图集里的数字不是等比居中的：num1 的内容中心在 x=41.5/128（整体偏左 22.5），
     num2 偏左 11.5，num6 偏左 2，其余基本对齐中心。游戏里这些数字是居中打在键上的，
     所以按内容中心补一个位移（单位是 128 见方素材里的像素）。 */
  const NUM_SHIFT = { 1: 22.5, 2: 11.5, 6: 2 };

  /* ---------- 小工具 ---------- */

  function svgEl(tag, attrs) {
    const el = document.createElementNS(NS, tag);
    if (attrs) {
      for (const k in attrs) el.setAttribute(k, attrs[k]);
    }
    return el;
  }

  /** 与游戏简谱数字共用七色，同音级的高低八度保持同色 */
  function hueFor(midi) {
    return window.HandpanColors.hue(midi);
  }

  /* 简谱音级：C=1 D=2 E=3 F=4 G=5 A=6 B=7，黑键位留 0。
     中音以 C3 为 1。数字上方的点是高八度，下方的点是低八度。
     九个采样就是：高音 1 2 3（C4 D4 E4）、中音 3 4 5 6 7（E3 到 B3）、低音 6（A2）。 */
  const JIANPU = [1, 0, 2, 0, 3, 4, 0, 5, 0, 6, 0, 7];
  function jianpuFor(midi) {
    return JIANPU[((midi % 12) + 12) % 12];
  }
  function octaveMark(midi) {
    const oct = Math.floor(midi / 12) - 1;
    if (oct > 3) return 1;
    if (oct < 3) return -1;
    return 0;
  }

  /** 资源地址统一按文档 base 解析，部署到子目录也不会 404 */
  function assetUrl(rel) {
    return new URL(rel, document.baseURI).href;
  }

  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }

  /* ---------- 盘面锤打纹 ---------- */

  function buildHammer() {
    const g = document.getElementById('hammer');
    let r = 78;
    while (r < 358) {
      g.appendChild(svgEl('circle', {
        cx: CX,
        cy: CY,
        r: r.toFixed(1),
        fill: 'none',
        stroke: '#ffffff',
        'stroke-opacity': (0.011 + Math.random() * 0.016).toFixed(3),
        'stroke-width': 1
      }));
      r += 6 + Math.random() * 5.5;
    }
  }

  /* ---------- 生成盘面 ---------- */

  function buildPads(notes) {
    const layer = document.getElementById('pads');
    const svg = document.getElementById('pan');
    const fx = document.getElementById('fx');
    const lay = LAYOUTS[layout];

    layer.textContent = '';
    // 切布局时把还在扩散的波纹清掉：它是按旧 viewBox 画的，留着会错位放大
    fx.textContent = '';
    noteMap.clear();
    keyMap.clear();

    svg.setAttribute('viewBox', lay.viewBox);
    // 盘面布局的波纹被盘沿裁一刀才自然；三排布局没有盘，放开裁切
    fx.setAttribute('clip-path', layout === 'ring' ? 'url(#dishClip)' : 'none');

    notes.forEach(function (note) {
      let x, y, r;
      if (layout === 'stage') {
        const p = STAGE_POS[note.midi];
        x = p ? p.x : CX;
        y = p ? p.y : CY;
        r = STAGE_PAD_R;
      } else {
        const ringR = RING_R[note.ring] || 0;
        const rad = (note.angle * Math.PI) / 180;
        x = CX + ringR * Math.cos(rad);
        y = CY + ringR * Math.sin(rad);
        r = PAD_R[note.ring] || PAD_R[2];
      }
      const hue = hueFor(note.midi);

      note.x = x;
      note.y = y;
      note.r = r;
      note.hue = hue;
      noteMap.set(note.midi, note);
      keyMap.set(note.key.toLowerCase(), note.midi);

      const g = svgEl('g', {
        class: 'pad' + (layout === 'ring' && note.ring === 0 ? ' is-ding' : ''),
        transform: 'translate(' + x.toFixed(2) + ' ' + y.toFixed(2) + ')',
        'data-midi': note.midi,
        role: 'button',
        'aria-label': (octaveMark(note.midi) > 0 ? '高音' : octaveMark(note.midi) < 0 ? '低音' : '')
          + (jianpuFor(note.midi) || note.name) + '，键 ' + note.key
      });
      g.style.setProperty('--hue', hue);

      const inner = svgEl('g', { class: 'pad-inner' });
      inner.appendChild(svgEl('circle', { class: 'pad-halo', r: (r * 1.26).toFixed(1) }));
      inner.appendChild(svgEl('circle', { class: 'pad-base', r: r }));
      inner.appendChild(svgEl('circle', { class: 'pad-face', r: r }));
      inner.appendChild(svgEl('circle', { class: 'pad-ring', r: (r * 0.82).toFixed(1) }));

      // 游戏内键上的简谱数字（图集原图，1~7 各一张）
      const num = jianpuFor(note.midi);
      if (num) {
        const S = r * 1.48;
        // 盘面模式圆内下方还要放键位字母，数字整体上抬给它让位；
        // 三排布局的字母在圆外（见 keyGeom），数字保持视觉居中。
        const cy = layout === 'stage' ? -r * 0.04 : -r * 0.22;
        const shift = ((NUM_SHIFT[num] || 0) / 128) * S;
        const img = svgEl('image', {
          class: 'pad-num',
          href: assetUrl('assets/icons/num' + num + '.png'),
          x: (-S / 2 + shift).toFixed(1),
          y: (cy - S / 2).toFixed(1),
          width: S.toFixed(1),
          height: S.toFixed(1),
          preserveAspectRatio: 'xMidYMid meet'
        });
        inner.appendChild(img);
        note.numEl = img;
        // 图集里的数字没有八度点。点贴在**字形**上下边缘外侧（素材字形约占 y 14..114），
        // 原来按图底 122/128 画，低音点会正好压在键位字母上（盘面模式 A2 最明显）。
        const mark = octaveMark(note.midi);
        if (mark) {
          const glyphTop = cy - S / 2 + (14 / 128) * S;
          const glyphBot = cy - S / 2 + (114 / 128) * S;
          const dot = svgEl('circle', {
            class: 'pad-octave',
            cx: '0',
            cy: (mark > 0 ? glyphTop - r * 0.045 : glyphBot + r * 0.05).toFixed(1),
            r: Math.max(2.2, r * 0.058).toFixed(1)
          });
          inner.appendChild(dot);
          note.octEl = dot;
        }
      }

      // 音名（C4 / A2 …），和数字二选一显示
      const noteText = svgEl('text', {
        class: 'pad-note',
        x: 0,
        y: (-r * 0.054).toFixed(1),
        'font-size': (r * 0.47).toFixed(1)
      });
      noteText.textContent = note.name;
      inner.appendChild(noteText);
      note.noteEl = noteText;

      const kGeom = keyGeom(note, labelMode);
      const keyText = svgEl('text', {
        class: 'pad-key',
        x: 0,
        y: kGeom.y.toFixed(1),
        'font-size': kGeom.size.toFixed(1)
      });
      keyText.textContent = note.key;

      inner.appendChild(keyText);
      note.keyEl = keyText;
      g.appendChild(inner);
      layer.appendChild(g);
      note.el = g;

      // 立体声声像：音位的左右位置 → -0.55 .. 0.55
      const pan = clamp(((x - CX) / lay.panSpan) * 0.62, -0.55, 0.55);
      audio.pans.set(note.midi, pan);
    });
  }

  /* ---------- 音位标记：简谱数字 / 音名 ---------- */

  let labelMode = 'digit';

  /* 键位字母的位置两套布局不一样：
     盘面布局字母压在圆内下沿；三排布局照游戏截图放到了圆外下方（音名模式仍在圆内）。 */
  function keyGeom(note, mode) {
    const cfg = LABEL_MODES[mode];
    if (layout === 'stage' && mode === 'digit') {
      return { y: note.r * 1.42, size: note.r * 0.36 };
    }
    return { y: note.r * cfg.keyY, size: note.r * cfg.keySize };
  }

  function applyLabelMode(mode, persist) {
    const m = LABEL_MODES[mode] ? mode : 'digit';
    const cfg = LABEL_MODES[m];
    labelMode = m;

    noteMap.forEach(function (note) {
      if (note.numEl) note.numEl.style.display = cfg.num ? '' : 'none';
      if (note.octEl) note.octEl.style.display = cfg.num ? '' : 'none';
      if (note.noteEl) note.noteEl.style.display = cfg.note ? '' : 'none';
      if (note.keyEl) {
        const k = keyGeom(note, m);
        note.keyEl.setAttribute('y', k.y.toFixed(1));
        note.keyEl.setAttribute('font-size', k.size.toFixed(1));
      }
    });

    document.documentElement.setAttribute('data-labels', m);

    const btn = document.getElementById('btn-labels');
    if (btn) {
      btn.setAttribute('aria-pressed', String(m === 'note'));
      btn.setAttribute('aria-label', '当前显示' + cfg.txt + '，点击切换');
      document.getElementById('label-ico').textContent = cfg.ico;
      document.getElementById('label-txt').textContent = cfg.txt;
    }
    if (persist) {
      try { localStorage.setItem(LABEL_STORE, m); } catch (e) { /* 隐私模式下忽略 */ }
    }
  }

  function bindLabelToggle() {
    const btn = document.getElementById('btn-labels');
    btn.addEventListener('click', function () {
      applyLabelMode(labelMode === 'digit' ? 'note' : 'digit', true);
    });
  }

  /* ---------- 排列：盘面 / 游戏三排 ---------- */

  function applyLayout(mode, persist) {
    const m = LAYOUTS[mode] ? mode : 'ring';
    layout = m;
    document.documentElement.setAttribute('data-layout', m);

    if (allNotes.length) {
      buildPads(allNotes);
      applyLabelMode(labelMode, false);
    }

    const btn = document.getElementById('btn-layout');
    if (btn) {
      btn.setAttribute('aria-pressed', String(m === 'stage'));
      btn.setAttribute('aria-label', '当前' + LAYOUTS[m].txt + '排列，点击切换');
      document.getElementById('layout-ico').textContent = LAYOUTS[m].ico;
      document.getElementById('layout-txt').textContent = LAYOUTS[m].txt;
    }
    if (persist) {
      try { localStorage.setItem(LAYOUT_STORE, m); } catch (e) { /* 隐私模式下忽略 */ }
    }

    // 提示文案跟着布局走；触屏设备没有键盘，就不提键位
    const hint = document.getElementById('hint');
    if (hint) {
      const touch = window.matchMedia('(hover: none)').matches;
      hint.textContent = (m === 'stage' ? '轻点音符' : '轻点盘面') + ' · 多指可同时按出和弦'
        + (touch ? ' · 按住连击' : ' · 按住连击 · 键盘 T Y U F G H J K B');
    }
  }

  function bindLayoutToggle() {
    const btn = document.getElementById('btn-layout');
    btn.addEventListener('click', function () {
      applyLayout(layout === 'ring' ? 'stage' : 'ring', true);
    });
  }

  /* ---------- 敲击 ---------- */

  function flash(midi, wrong) {
    const note = noteMap.get(midi);
    if (!note) return;
    const pad = note.el;
    if (pad) {
      pad.classList.add(wrong ? 'is-wrong' : 'is-on');
      setTimeout(function () { pad.classList.remove('is-on', 'is-wrong'); }, 190);
    }
    if (!wrong) ripple(note);
  }

  /** @returns {'hit'|'wrong'|''} 跟弹开着时返回判定结果，没开就是空串 */
  function strike(midi, velocity) {
    audio.resume();
    audio.play(midi, { velocity: velocity == null ? 0.88 : velocity });
    const player = window.__player;
    const res = player && player.noteStruck ? player.noteStruck(midi) : '';
    flash(midi, res === 'wrong');
    return res;
  }

  /** 从音位中心扩散的水波（形状取自游戏图集的黄色弹波，按音高着色） */
  function ripple(note) {
    const layer = document.getElementById('fx');
    const waveUrl = assetUrl('assets/icons/wave_h' + note.hue + '.png');

    for (let i = 0; i < 2; i++) {
      const S = note.r * 2.05;
      const img = svgEl('image', {
        class: 'fx-wave',
        href: waveUrl,
        x: (note.x - S / 2).toFixed(1),
        y: (note.y - S / 2).toFixed(1),
        width: S.toFixed(1),
        height: S.toFixed(1),
        preserveAspectRatio: 'xMidYMid meet'
      });
      img.style.animationDelay = i * 110 + 'ms';
      img.addEventListener('animationend', function () { img.remove(); });
      layer.appendChild(img);
    }

    const ring = svgEl('circle', {
      class: 'fx-ring',
      cx: note.x.toFixed(1),
      cy: note.y.toFixed(1),
      r: (note.r * 0.9).toFixed(1)
    });
    ring.style.setProperty('--hue', note.hue);
    ring.addEventListener('animationend', function () { ring.remove(); });
    layer.appendChild(ring);
  }

  /* ---------- 指针：点击 + 长按连击 ---------- */

  function padFromEvent(e) {
    const el = e.target;
    if (!el || !el.closest) return null;
    const pad = el.closest('.pad');
    if (!pad) return null;
    return noteMap.get(Number(pad.dataset.midi)) || null;
  }

  function onDown(e) {
    const note = padFromEvent(e);
    if (!note) return;
    // 先解锁音频，再做别的（preventDefault 会影响后续事件，越早越好）
    audio.resume();
    if (e.pointerType !== 'touch') e.preventDefault();

    strike(note.midi, 0.78 + Math.random() * 0.16);

    // 按住不放 → 按手碟的节奏连击（每根手指各管一个定时器）。
    // 跟弹时不连击：那会把「按住」判成一串多敲的音。
    const following = window.__player && window.__player.follow;
    if (e.pointerId != null && !following) {
      const timer = setInterval(function () {
        strike(note.midi, 0.6 + Math.random() * 0.22);
      }, 240);
      holds.set(e.pointerId, timer);
      if (e.pointerType !== 'touch' && e.target.setPointerCapture) {
        try { e.target.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      }
    }
  }

  function onUp(e) {
    const timer = holds.get(e.pointerId);
    if (timer) {
      clearInterval(timer);
      holds.delete(e.pointerId);
    }
  }

  const wrap = document.getElementById('pan-wrap');
  wrap.addEventListener('pointerdown', onDown);
  wrap.addEventListener('pointerup', onUp);
  wrap.addEventListener('pointercancel', onUp);
  wrap.addEventListener('contextmenu', function (e) { e.preventDefault(); });
  window.addEventListener('blur', function () {
    holds.forEach(function (t) { clearInterval(t); });
    holds.clear();
  });

  /* ---------- 键盘 ---------- */

  document.addEventListener('keydown', function (e) {
    if (e.repeat || e.isComposing || e.metaKey || e.ctrlKey || e.altKey) return;
    // 在输入框 / 文本框 / 下拉里打字时不敲音（以前会吞掉曲库搜索和粘贴框里的 t y u f g h j k b）
    const t = e.target || {};
    const tag = (t.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select' || t.isContentEditable) return;
    const midi = keyMap.get(e.key.toLowerCase());
    if (midi == null) return;
    e.preventDefault();
    strike(midi, 0.9);
  });

  /* ---------- 曲目 / 谱面播放器 ---------- */

  const SONG_DIR = 'assets/scores/';
  const MID_DIR = 'songs/mid/';
  let player = null;
  let songs = [];        // 内置谱（assets/scores/index.json），作为曲库面板顶部的「精选」
  let library = null;

  /* 取 assets/scores/<file>，解析成音符交给播放器。
     .score 是纯文本，改一个数字就等于改一个音，不用转二进制。 */
  async function loadSong(id, autoplay) {
    if (!player) return;
    const song = songs.filter(function (s) { return s.id === id; })[0];
    if (!song) return;

    const warn = document.getElementById('deck-warn');
    try {
      const res = await fetch(new URL(SONG_DIR + song.file, document.baseURI));
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const parsed = window.HandpanIO.parseScore(await res.text());
      if (!parsed.notes.length) throw new Error('谱面里没有可用的音');

      // 内置谱是手写压过的，别沿用上一首（曲库原始谱）留下的「减到两个音」
      if (player.fitMode !== 'full') {
        player.fitMode = 'full';
        player.syncFitSelect('full');
      }

      player.loadNotes(parsed.notes, {
        title: song.title,
        bpm: parsed.bpm,
        source: '内置'
      });
      if (autoplay) player.play(0);
    } catch (err) {
      console.error('曲目载入失败', song.file, err);
      if (warn) {
        warn.textContent = '曲目载入失败：' + song.file;
        warn.classList.add('is-on');
      }
    }
  }

  /* 曲库里的 MIDI：取二进制 → midi.js 解析 → 播放器折叠。
     站点上有 19% 是没转过的原始钢琴谱（index.json 里 done=0），
     硬折二度会涨 84%，所以这类默认落到「减到两个音」；成品保持原样。 */
  async function loadMidiSong(song, autoplay) {
    if (!player) return;
    const warn = document.getElementById('deck-warn');
    if (warn) {
      warn.textContent = '正在载入《' + song.title + '》…';
      warn.dataset.level = 'ok';
      warn.classList.add('is-on');
    }
    try {
      const res = await fetch(new URL(MID_DIR + song.id + '.mid', document.baseURI));
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const buf = await res.arrayBuffer();

      // fit 交给 fromMidi：它要在 loadNotes 之前定下档位，否则谱面按旧档算完再改就白算了。
      const fit = song.fit || 'full';
      player.fromMidi(buf, song.title, {
        title: song.title,
        fit: fit,
        source: song.up ? '曲库 · ' + song.up : '曲库'
      });
      if (autoplay) player.play(0);
    } catch (err) {
      console.error('曲库曲目载入失败', song.id, err);
      if (warn) {
        warn.textContent = '这首载入失败：' + (err.message || song.title);
        warn.dataset.level = 'bad';
        warn.classList.add('is-on');
      }
    }
  }

  /* 实验曲库的一首：已是九音 .score，按内置谱同样方式原样载入（不再压薄）。 */
  function loadExperimental(pick) {
    if (!player) return;
    const warn = document.getElementById('deck-warn');
    try {
      const parsed = window.HandpanIO.parseScore(pick.text);
      if (!parsed.notes.length) throw new Error('谱面里没有可用的音');
      if (player.fitMode !== 'full') {
        player.fitMode = 'full';
        player.syncFitSelect('full');
      }
      const e = pick.entry || {};
      const title = e.title || e[window.HandpanExpLib.FIELDS.title] || parsed.title;
      const lic = e.lic || e[window.HandpanExpLib.FIELDS.lic];
      player.loadNotes(parsed.notes, {
        title: title,
        bpm: parsed.bpm,
        source: '实验曲库 · ' + pick.modeName
      });
      if (warn) {
        warn.textContent = '实验曲库（自动转换，未试听）· ' + pick.modeName + ' · ' + (lic || '许可未知')
          + (pick.url ? ' · 来源 ' + pick.url : '');
        warn.dataset.level = 'ok';
        warn.classList.add('is-on');
      }
      player.play(0);
    } catch (err) {
      console.error('实验曲目载入失败', err);
      if (warn) {
        warn.textContent = '实验曲目载入失败：' + err.message;
        warn.dataset.level = 'bad';
        warn.classList.add('is-on');
      }
    }
  }

  /* 曲库面板 + 默认打开第一首（卡农）。
     清单读不到也不影响导入 MIDI，只是没有精选和曲库可选。 */
  async function initLibrary() {
    try {
      const res = await fetch(new URL(SONG_DIR + 'index.json', document.baseURI));
      if (!res.ok) throw new Error('HTTP ' + res.status);
      songs = (await res.json()).scores || [];
    } catch (err) {
      console.warn('内置曲目清单载入失败', err);
    }

    /* songs/picks.json 存在 = 精简部署：只放几首，面板不要搜索/筛选/实验曲库。
       文件不在（404）就照旧用 1019 首的完整清单，本地开发什么都不用改。 */
    let indexUrl = null;
    let shortlist = false;
    try {
      const probe = await fetch(new URL('songs/picks.json', document.baseURI), { cache: 'no-store' });
      if (probe.ok) {
        indexUrl = 'songs/picks.json';
        shortlist = true;
      }
    } catch (err) {
      console.warn('精简清单探测失败，回落到完整曲库', err);
    }

    library = new window.HandpanLibrary({
      builtin: songs,
      indexUrl: indexUrl || undefined,
      shortlist: shortlist,
      onPick: function (pick) {
        library.close();
        if (pick.builtin) loadSong(pick.builtin, true);
        else loadMidiSong(pick.song, true);
      }
    });

    const btn = document.getElementById('btn-lib');
    if (btn) btn.addEventListener('click', function () { library.open(); });

    // 实验曲库：独立面板，不混进上面的 1019 首；只有点了才去取 manifest
    const expBtnWrap = document.getElementById('btn-exp');
    if (shortlist) {
      // 精简部署连入口一起收掉：22 万首跟「只剩几首」是冲突的
      if (expBtnWrap) expBtnWrap.hidden = true;
    } else if (window.HandpanExpLib) {
      let exp = null;
      if (expBtnWrap) expBtnWrap.addEventListener('click', function () {
        if (!exp) exp = new window.HandpanExpLib({ onLoad: loadExperimental });
        library.close();
        exp.open();
      });
    }

    if (songs.length) await loadSong(songs[0].id, false);
  }

  function initPlayer() {
    const sheet = new window.HandpanSheet(
      document.getElementById('sheet'),
      window.HandpanPlayer.ROWS
    );
    player = new window.HandpanPlayer({
      audio: audio,
      sheet: sheet,
      onFlash: flash
    });
    window.__player = player;
    if (window.HandpanStudio) player.studio = new window.HandpanStudio(player);
    // 制谱页的「简谱曲库」：搜索走服务端 /api/jianpu，载入走 player.fromJianpu
    if (window.HandpanJpLib) window.HandpanJpLib.bind(player);
  }

  /* ---------- 静音 ---------- */

  function bindSoundToggle() {
    const vol = document.getElementById('ply-volume');
    if (vol) {
      let saved = null;
      try { saved = localStorage.getItem('handpan.volume'); } catch (e) { /* 隐私模式 */ }
      if (saved != null && saved !== '') vol.value = saved;
      audio.setVolume(vol.value / 100);
      vol.addEventListener('input', function () {
        audio.setVolume(vol.value / 100);
        try { localStorage.setItem('handpan.volume', vol.value); } catch (e) { /* 隐私模式 */ }
      });
    }
    const btn = document.getElementById('btn-sound');
    btn.addEventListener('click', function () {
      const nowMuted = btn.getAttribute('aria-pressed') !== 'false';
      btn.setAttribute('aria-pressed', String(!nowMuted));
      btn.setAttribute('aria-label', nowMuted ? '声音：关（点击取消静音）' : '声音：开（点击静音）');
      audio.setMuted(nowMuted);
    });
  }

  /* ---------- 启动 ---------- */

  async function boot() {
    const loader = document.getElementById('loader');
    const bar = document.getElementById('load-bar');
    const sub = document.getElementById('load-sub');

    let manifest;
    const manifestUrl = new URL('assets/notes.json', document.baseURI);
    try {
      const res = await fetch(manifestUrl);
      if (!res.ok) throw new Error('HTTP ' + res.status);
      manifest = await res.json();
    } catch (err) {
      /* 没有清单就没有音位，这是致命状态，loader 故意不撤。
         但要把「file:// 打开」和「部署缺文件」分开说，否则 404 的用户会去翻 README 找服务器。 */
      const isFile = location.protocol === 'file:';
      document.querySelector('.loader-title').textContent = isFile
        ? '请用本地服务器打开（见 README）'
        : '音符清单载入失败';
      sub.textContent = isFile
        ? 'file:// 下浏览器不允许读音频'
        : (err && err.message ? String(err.message).slice(0, 90) : 'assets/notes.json');
      console.error(err);
      return;
    }

    audio.init();
    buildHammer();

    allNotes = manifest.notes;
    let savedLayout = 'stage';
    try { savedLayout = localStorage.getItem(LAYOUT_STORE) || 'stage'; } catch (e) { /* ignore */ }
    // 先立布局（内部会建音位），再套标记模式——字母位置依赖音位半径
    applyLayout(savedLayout, false);

    let saved = 'digit';
    try { saved = localStorage.getItem(LABEL_STORE) || 'digit'; } catch (e) { /* ignore */ }
    applyLabelMode(saved, false);

    // 方便在控制台试听 / 排查：__pan.play(60)
    window.__pan = audio;

    /* 采样载入失败也要撤掉 loader：卡在加载页比「没有声音」更糟——
       用户会以为整个页面坏了，连导入按钮都点不动。 */
    try {
      await audio.load(manifest, function (done, total) {
        const pct = Math.round((done / total) * 100);
        bar.style.width = pct + '%';
        sub.textContent = done + ' / ' + total;
      }, manifestUrl);
    } catch (err) {
      console.error('采样载入中断', err);
      const why = err && err.message ? String(err.message).slice(0, 60) : '';
      sub.textContent = why ? '音色载入失败：' + why : '音色载入异常（页面仍可用）';
    }

    bar.style.width = '100%';
    setTimeout(function () {
      loader.classList.add('is-done');
      const ding = noteMap.get(45);
      if (ding && ding.el) {
        ding.el.classList.add('is-hint');
        setTimeout(function () { ding.el.classList.remove('is-hint'); }, 3800);
      }
    }, 260);

    bindLabelToggle();
    bindLayoutToggle();
    bindSoundToggle();

    initPlayer();
    initLibrary();

    // 任何一次交互都顺手解锁音频（幂等，没解锁时才会真的调 resume）
    const unlock = function () { audio.resume(); };
    document.addEventListener('pointerdown', unlock, true);
    document.addEventListener('keydown', unlock, true);
    document.addEventListener('touchstart', unlock, { capture: true, passive: true });

    initAudioDiag();
  }

  /* ---------- 音频诊断 ---------- */

  /* 手机上报「没声音」时，页面本身完全正常，光看界面分不清是浏览器拦住、
     采样没载进来、还是音量被拖到 0。地址加 ?audio=1 就在右下角常显一条快照：
     点两下琴键，看「出声 / 未响」和最后一条原因就知道卡在哪。 */
  function initAudioDiag() {
    if (!new URLSearchParams(location.search).has('audio')) return;
    const box = document.createElement('div');
    box.className = 'audio-diag';
    box.setAttribute('role', 'status');
    document.body.appendChild(box);
    const tick = function () {
      const s = audio.status();
      const bits = [
        '声音 ' + s.ctx,
        '采样 ' + s.loaded + (s.failed ? '(失败 ' + s.failed + ')' : ''),
        '音量 ' + s.volume + (s.muted ? ' 已静音' : ''),
        '出声 ' + s.plays + ' / 未响 ' + s.misses
      ];
      if (s.plays) bits.push('电平 ' + s.peak + ' (×' + s.trim + ')');
      if (s.lastReason) bits.push(s.lastReason);
      box.textContent = bits.join(' · ');
      box.classList.toggle('is-bad', s.ctx !== 'running' || s.muted || s.gain === 0);
    };
    tick();
    setInterval(tick, 600);
  }

  boot();
})();
