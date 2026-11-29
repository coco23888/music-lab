/* 手碟演奏 APP —— 盘面。只敲九个音，不装曲库。 */
(function () {
  'use strict';

  var NS = 'http://www.w3.org/2000/svg';
  var CX = 400;
  var CY = 400;
  var RING_R = [0, 134, 258];
  var PAD_R = [66, 52, 56];
  var STAGE_POS = {
    60: { x: 268, y: 84 },
    62: { x: 390, y: 84 },
    64: { x: 512, y: 84 },
    52: { x: 146, y: 220 },
    53: { x: 268, y: 220 },
    55: { x: 390, y: 220 },
    57: { x: 512, y: 220 },
    59: { x: 634, y: 220 },
    45: { x: 390, y: 356 }
  };
  var STAGE_PAD_R = 54;
  var LAYOUTS = {
    ring: { viewBox: '0 0 800 800', ico: '\u25C9', txt: '盘面', panSpan: 340 },
    stage: { viewBox: '72 0 636 452', ico: '\u25A4', txt: '排列', panSpan: 300 }
  };
  var LAYOUT_STORE = 'handpan.board';
  var LABEL_MODES = {
    digit: { keyY: 0.76, keySize: 0.19, num: true, note: false, ico: '\u2461', txt: '简谱' },
    note: { keyY: 0.31, keySize: 0.30, num: false, note: true, ico: 'A', txt: '音名' }
  };
  var LABEL_STORE = 'handpan.labels';
  var JIANPU = [1, 0, 2, 0, 3, 4, 0, 5, 0, 6, 0, 7];

  /* 图集里的数字不是等比居中的：num1 的内容中心在 x=41.5/128（偏左 22.5），
     num2 偏左 11.5，num6 偏左 2，其余基本对齐。游戏里数字是居中打在键上的，
     这里按内容中心补位移（单位：128 见方素材里的像素）。网页版 app.js 同一张表。 */
  var NUM_SHIFT = { 1: 22.5, 2: 11.5, 6: 2 };

  var layout = 'stage';
  var labelMode = 'digit';
  var allNotes = [];
  var audio = new window.HandpanAudio();
  var noteMap = new Map();
  var keyMap = new Map();
  var holds = new Map();

  function svgEl(tag, attrs) {
    var el = document.createElementNS(NS, tag);
    if (attrs) {
      for (var k in attrs) el.setAttribute(k, attrs[k]);
    }
    return el;
  }

  function hueFor(midi) {
    return window.HandpanColors.hue(midi);
  }

  function jianpuFor(midi) {
    return JIANPU[((midi % 12) + 12) % 12];
  }

  function octaveMark(midi) {
    var oct = Math.floor(midi / 12) - 1;
    if (oct > 3) return 1;
    if (oct < 3) return -1;
    return 0;
  }

  function assetUrl(rel) {
    return new URL(rel, document.baseURI).href;
  }

  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }

  function buildHammer() {
    var g = document.getElementById('hammer');
    var r = 78;
    while (r < 358) {
      g.appendChild(svgEl('circle', {
        cx: CX, cy: CY, r: r.toFixed(1), fill: 'none', stroke: '#ffffff',
        'stroke-opacity': (0.011 + Math.random() * 0.016).toFixed(3),
        'stroke-width': 1
      }));
      r += 6 + Math.random() * 5.5;
    }
  }

  function buildPads(notes) {
    var layer = document.getElementById('pads');
    var svg = document.getElementById('pan');
    var fx = document.getElementById('fx');
    var lay = LAYOUTS[layout];
    layer.textContent = '';
    fx.textContent = '';
    noteMap.clear();
    keyMap.clear();
    svg.setAttribute('viewBox', lay.viewBox);
    fx.setAttribute('clip-path', layout === 'ring' ? 'url(#dishClip)' : 'none');

    notes.forEach(function (note) {
      var x, y, r;
      if (layout === 'stage') {
        var p = STAGE_POS[note.midi];
        x = p ? p.x : CX;
        y = p ? p.y : CY;
        r = STAGE_PAD_R;
      } else {
        var ringR = RING_R[note.ring] || 0;
        var rad = (note.angle * Math.PI) / 180;
        x = CX + ringR * Math.cos(rad);
        y = CY + ringR * Math.sin(rad);
        r = PAD_R[note.ring] || PAD_R[2];
      }
      var hue = hueFor(note.midi);
      note.x = x;
      note.y = y;
      note.r = r;
      note.hue = hue;
      noteMap.set(note.midi, note);
      keyMap.set(String(note.key || '').toLowerCase(), note.midi);

      var g = svgEl('g', {
        class: 'pad' + (layout === 'ring' && note.ring === 0 ? ' is-ding' : ''),
        transform: 'translate(' + x.toFixed(2) + ' ' + y.toFixed(2) + ')',
        'data-midi': note.midi,
        role: 'button',
        'aria-label': note.name + '，键 ' + note.key
      });
      g.style.setProperty('--hue', hue);
      var inner = svgEl('g', { class: 'pad-inner' });
      inner.appendChild(svgEl('circle', { class: 'pad-halo', r: (r * 1.26).toFixed(1) }));
      inner.appendChild(svgEl('circle', { class: 'pad-base', r: r }));
      inner.appendChild(svgEl('circle', { class: 'pad-face', r: r }));
      inner.appendChild(svgEl('circle', { class: 'pad-ring', r: (r * 0.82).toFixed(1) }));

      var num = jianpuFor(note.midi);
      if (num) {
        var S = r * 1.48;
        // 盘面模式圆内下方还要放键位字母，数字整体上抬给它让位
        var cy = layout === 'stage' ? -r * 0.04 : -r * 0.22;
        var shift = ((NUM_SHIFT[num] || 0) / 128) * S;
        var img = svgEl('image', {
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
        // 点贴在字形上下边缘外侧（素材字形约占 y 14..114）。原来按图底 122/128 画，
        // 低音点会压在键位字母上（盘面模式 A2 最明显）。
        var mark = octaveMark(note.midi);
        if (mark) {
          var glyphTop = cy - S / 2 + (14 / 128) * S;
          var glyphBot = cy - S / 2 + (114 / 128) * S;
          var dot = svgEl('circle', {
            class: 'pad-octave',
            cx: '0',
            cy: (mark > 0 ? glyphTop - r * 0.045 : glyphBot + r * 0.05).toFixed(1),
            r: Math.max(2.2, r * 0.058).toFixed(1)
          });
          inner.appendChild(dot);
          note.octEl = dot;
        }
      }

      var noteText = svgEl('text', {
        class: 'pad-note', x: 0, y: (-r * 0.054).toFixed(1), 'font-size': (r * 0.47).toFixed(1)
      });
      noteText.textContent = note.name;
      inner.appendChild(noteText);
      note.noteEl = noteText;

      var kGeom = keyGeom(note, labelMode);
      var keyText = svgEl('text', {
        class: 'pad-key', x: 0, y: kGeom.y.toFixed(1), 'font-size': kGeom.size.toFixed(1)
      });
      keyText.textContent = note.key;
      inner.appendChild(keyText);
      note.keyEl = keyText;
      g.appendChild(inner);
      layer.appendChild(g);
      note.el = g;
      audio.pans.set(note.midi, clamp(((x - CX) / lay.panSpan) * 0.62, -0.55, 0.55));
    });
  }

  function keyGeom(note, mode) {
    var cfg = LABEL_MODES[mode];
    if (layout === 'stage' && mode === 'digit') return { y: note.r * 1.42, size: note.r * 0.36 };
    return { y: note.r * cfg.keyY, size: note.r * cfg.keySize };
  }

  function applyLabelMode(mode, persist) {
    var m = LABEL_MODES[mode] ? mode : 'digit';
    var cfg = LABEL_MODES[m];
    labelMode = m;
    noteMap.forEach(function (note) {
      if (note.numEl) note.numEl.style.display = cfg.num ? '' : 'none';
      if (note.octEl) note.octEl.style.display = cfg.num ? '' : 'none';
      if (note.noteEl) note.noteEl.style.display = cfg.note ? '' : 'none';
      if (note.keyEl) {
        var k = keyGeom(note, m);
        note.keyEl.setAttribute('y', k.y.toFixed(1));
        note.keyEl.setAttribute('font-size', k.size.toFixed(1));
      }
    });
    document.documentElement.setAttribute('data-labels', m);
    var btn = document.getElementById('btn-labels');
    if (btn) {
      btn.setAttribute('aria-pressed', String(m === 'note'));
      document.getElementById('label-ico').textContent = cfg.ico;
      document.getElementById('label-txt').textContent = cfg.txt;
    }
    if (persist) {
      try { localStorage.setItem(LABEL_STORE, m); } catch (e) { /* ignore */ }
    }
  }

  function applyLayout(mode, persist) {
    var m = LAYOUTS[mode] ? mode : 'stage';
    layout = m;
    document.documentElement.setAttribute('data-layout', m);
    if (allNotes.length) {
      buildPads(allNotes);
      applyLabelMode(labelMode, false);
    }
    var btn = document.getElementById('btn-layout');
    if (btn) {
      btn.setAttribute('aria-pressed', String(m === 'stage'));
      document.getElementById('layout-ico').textContent = LAYOUTS[m].ico;
      document.getElementById('layout-txt').textContent = LAYOUTS[m].txt;
    }
    if (persist) {
      try { localStorage.setItem(LAYOUT_STORE, m); } catch (e) { /* ignore */ }
    }
    var hint = document.getElementById('hint');
    if (hint) {
      var touch = window.matchMedia('(hover: none)').matches;
      hint.textContent = (m === 'stage' ? '轻点音符' : '轻点盘面')
        + ' · 多指可同时按'
        + (touch ? ' · 按住连击' : ' · 按住连击 · 键盘 T Y U F G H J K B')
        + ' · 曲子从工具箱复制文本贴进来';
    }
  }

  function flash(midi, wrong) {
    var note = noteMap.get(midi);
    if (!note) return;
    var pad = note.el;
    if (pad) {
      pad.classList.add(wrong ? 'is-wrong' : 'is-on');
      setTimeout(function () { pad.classList.remove('is-on', 'is-wrong'); }, 190);
    }
    if (!wrong) ripple(note);
  }

  function strike(midi, velocity) {
    audio.resume();
    audio.play(midi, { velocity: velocity == null ? 0.88 : velocity });
    var player = window.__player;
    var res = player && player.noteStruck ? player.noteStruck(midi) : '';
    flash(midi, res === 'wrong');
  }

  function ripple(note) {
    var layer = document.getElementById('fx');
    var waveUrl = assetUrl('assets/icons/wave_h' + note.hue + '.png');
    for (var i = 0; i < 2; i++) {
      var S = note.r * 2.05;
      var img = svgEl('image', {
        class: 'fx-wave', href: waveUrl,
        x: (note.x - S / 2).toFixed(1), y: (note.y - S / 2).toFixed(1),
        width: S.toFixed(1), height: S.toFixed(1),
        preserveAspectRatio: 'xMidYMid meet'
      });
      img.style.animationDelay = i * 110 + 'ms';
      img.addEventListener('animationend', function () { img.remove(); });
      layer.appendChild(img);
    }
    var ring = svgEl('circle', {
      class: 'fx-ring',
      cx: note.x.toFixed(1), cy: note.y.toFixed(1), r: (note.r * 0.9).toFixed(1)
    });
    ring.style.setProperty('--hue', note.hue);
    ring.addEventListener('animationend', function () { ring.remove(); });
    layer.appendChild(ring);
  }

  function padFromEvent(e) {
    var el = e.target;
    if (!el || !el.closest) return null;
    var pad = el.closest('.pad');
    if (!pad) return null;
    return noteMap.get(Number(pad.dataset.midi)) || null;
  }

  function onDown(e) {
    var note = padFromEvent(e);
    if (!note) return;
    audio.resume();
    e.preventDefault();
    strike(note.midi, 0.78 + Math.random() * 0.16);
    var following = window.__player && window.__player.follow;
    if (e.pointerId != null && !following) {
      var timer = setInterval(function () {
        strike(note.midi, 0.6 + Math.random() * 0.22);
      }, 240);
      holds.set(e.pointerId, timer);
      if (e.target.setPointerCapture) {
        try { e.target.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      }
    }
  }

  function onUp(e) {
    var timer = holds.get(e.pointerId);
    if (timer) {
      clearInterval(timer);
      holds.delete(e.pointerId);
    }
  }

  async function boot() {
    var loader = document.getElementById('loader');
    var bar = document.getElementById('load-bar');
    var sub = document.getElementById('load-sub');
    var manifestUrl = new URL('assets/notes.json', document.baseURI);
    var manifest;
    try {
      var res = await fetch(manifestUrl);
      if (!res.ok) throw new Error('HTTP ' + res.status);
      manifest = await res.json();
    } catch (err) {
      sub.textContent = '音符清单载入失败';
      console.error(err);
      return;
    }

    audio.init();
    buildHammer();
    allNotes = manifest.notes;
    var savedLayout = 'stage';
    try { savedLayout = localStorage.getItem(LAYOUT_STORE) || 'stage'; } catch (e) { /* ignore */ }
    applyLayout(savedLayout, false);
    var saved = 'digit';
    try { saved = localStorage.getItem(LABEL_STORE) || 'digit'; } catch (e) { /* ignore */ }
    applyLabelMode(saved, false);

    await audio.load(manifest, function (done, total) {
      bar.style.width = Math.round((done / total) * 100) + '%';
      sub.textContent = done + ' / ' + total;
    }, manifestUrl);

    var sheet = new window.HandpanSheet(document.getElementById('sheet'), [64, 62, 60, 59, 57, 55, 53, 52, 45]);
    window.__player = new window.HandpanPlay({ audio: audio, sheet: sheet, onFlash: function (midi) { flash(midi, false); } });

    document.getElementById('btn-labels').addEventListener('click', function () {
      applyLabelMode(labelMode === 'digit' ? 'note' : 'digit', true);
    });
    document.getElementById('btn-layout').addEventListener('click', function () {
      applyLayout(layout === 'ring' ? 'stage' : 'ring', true);
    });
    document.getElementById('btn-sound').addEventListener('click', function () {
      var btn = document.getElementById('btn-sound');
      var nowMuted = btn.getAttribute('aria-pressed') !== 'false';
      btn.setAttribute('aria-pressed', String(!nowMuted));
      audio.setMuted(nowMuted);
    });

    var wrap = document.getElementById('pan-wrap');
    wrap.addEventListener('pointerdown', onDown);
    wrap.addEventListener('pointerup', onUp);
    wrap.addEventListener('pointercancel', onUp);
    wrap.addEventListener('contextmenu', function (e) { e.preventDefault(); });
    document.addEventListener('keydown', function (e) {
      if (e.repeat || e.isComposing || e.metaKey || e.ctrlKey || e.altKey) return;
      var tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'textarea' || tag === 'input') return;
      var midi = keyMap.get(String(e.key || '').toLowerCase());
      if (midi == null) return;
      e.preventDefault();
      strike(midi, 0.9);
    });
    document.addEventListener('pointerdown', function () { audio.resume(); }, true);

    bar.style.width = '100%';
    setTimeout(function () { loader.classList.add('is-done'); }, 200);
  }

  boot();
})();
