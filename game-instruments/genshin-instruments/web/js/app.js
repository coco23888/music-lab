// 页面逻辑：键位、发声、变调、调式、MIDI 导入
(function () {
  const DATA = window.GI_DATA;
  const A = window.GIAudio;
  const S = {
    inst: DATA.instruments[0],
    label: 'jianpu',
    mode: 'Ionian',
    transpose: 0,
    speed: 1,
    ready: false,
    song: null,
    playing: false,
    voices: {},            // "row,col" -> voice
  };
  const MODE_OFFSET = {
    Ionian: {},
    Dorian: { 1: -1, 6: -1 },
    Phrygian: { 1: -1, 2: -1, 5: -1, 6: -1 },
    Lydian: { 3: 1 },
    Mixolydian: { 6: -1 },
    Aeolian: { 2: -1, 5: -1, 6: -1 },
    Locrian: { 1: -1, 2: -1, 4: -1, 5: -1, 6: -1 },
  };

  const $ = (id) => document.getElementById(id);
  const elBoard = $('board'), elInsts = $('insts'), elHint = $('hint'), elStat = $('stat');
  const DEGREE = [0, 2, 4, 5, 7, 9, 11];

  const degreeOf = (midi) => DEGREE.indexOf(((midi % 12) + 12) % 12);
  const setStat = (t) => { elStat.textContent = t; };

  function dotText(n) {
    const d = Math.max(-2, Math.min(2, n.dot || 0));
    if (d > 0) return n.jianpu + '\u0307'.repeat(d);
    if (d < 0) return n.jianpu + '\u0323'.repeat(-d);
    return n.jianpu;
  }

  // ---------- 乐器条 ----------
  function buildInsts() {
    elInsts.innerHTML = '';
    DATA.instruments.forEach((inst) => {
      const b = document.createElement('button');
      b.className = 'inst' + (inst.id === S.inst.id ? ' on' : '');
      b.style.setProperty('--c', inst.color);
      b.innerHTML = '<i></i><span>' + inst.name + '</span>';
      b.title = inst.nameEn + (inst.note ? ' · ' + inst.note : '');
      b.onclick = () => selectInst(inst);
      elInsts.appendChild(b);
    });
  }

  async function selectInst(inst) {
    if (S.playing) stopPlay();
    A.stopAll();
    S.inst = inst;
    S.voices = {};
    document.documentElement.style.setProperty('--accent', inst.color);
    $('instTitle').textContent = inst.name;
    $('instSub').textContent = inst.nameEn + (inst.note ? ' · ' + inst.note : '');
    [...elInsts.children].forEach((b, i) => b.classList.toggle('on', DATA.instruments[i].id === inst.id));
    buildBoard();
    rebuildKeymap();
    S.ready = false;
    setStat('正在加载 ' + inst.name + ' 采样…');
    try {
      A.ensure();
      await A.load(inst, (d, n) => setStat('加载 ' + inst.name + ' ' + d + '/' + n));
      S.ready = true;
      setStat(inst.name + ' · ' + inst.count + ' 个音位 · 就绪');
    } catch (e) {
      setStat('采样加载失败：' + e.message + '（请用 web/serve.py 起本地服务）');
    }
  }

  // ---------- 琴键 ----------
  function buildBoard() {
    elBoard.innerHTML = '';
    S.inst.rows.forEach((row, ri) => {
      const line = document.createElement('div');
      line.className = 'rowline';
      row.notes.forEach((n, ci) => {
        const k = document.createElement('div');
        k.className = 'key';
        k.dataset.row = ri;
        k.dataset.col = ci;
        const main = S.label === 'jianpu' ? dotText(n) : n.name;
        const sub = S.label === 'both' ? dotText(n) : (S.label === 'jianpu' ? n.name : '');
        k.innerHTML = '<span class="kbd">' + (row.keys[ci] || '') + '</span>' +
          '<span class="lab">' + main + '</span>' +
          (sub ? '<span class="nm">' + sub + '</span>' : '');
        bindKey(k, ri, ci);
        line.appendChild(k);
      });
      elBoard.appendChild(line);
    });
    elHint.textContent = S.inst.sustain
      ? '持续音乐器：按住琴键会一直响，松开后自然收尾'
      : '按键盘或用鼠标 / 多指点击琴键；上排最高音（Q 排），下排最低音（Z 排）';
  }

  const keyEl = (row, col) => elBoard.querySelector('.key[data-row="' + row + '"][data-col="' + col + '"]');

  function semisFor(midi, useMode) {
    let s = S.transpose;
    if (useMode) {
      const deg = degreeOf(midi);
      if (deg >= 0) s += (MODE_OFFSET[S.mode] || {})[deg] || 0;
    }
    return s;
  }

  function press(row, col, opts) {
    if (!S.ready) return null;
    const note = S.inst.rows[row].notes[col];
    const extra = (opts && opts.semi) || 0;
    const voice = A.play(S.inst, row, col, semisFor(note.midi, !(opts && opts.noMode)) + extra, opts);
    const el = keyEl(row, col);
    if (el) {
      el.classList.add('on');
      if (opts && opts.ms) setTimeout(() => el.classList.remove('on'), opts.ms);
    }
    S.voices[row + ',' + col] = voice;
    return voice;
  }

  function release(row, col) {
    const k = row + ',' + col;
    const v = S.voices[k];
    delete S.voices[k];
    const el = keyEl(row, col);
    if (el) el.classList.remove('on');
    if (S.inst.sustain && v) A.release(v);
  }

  function bindKey(el, row, col) {
    let held = false;
    const down = (e) => {
      if (held) return;
      held = true;
      unlock();
      press(row, col);
      if (e.pointerId != null && el.setPointerCapture) {
        try { el.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      }
      e.preventDefault();
    };
    const up = () => {
      if (!held) return;
      held = false;
      release(row, col);
    };
    el.addEventListener('pointerdown', down);
    el.addEventListener('pointerup', up);
    el.addEventListener('pointercancel', up);
    el.addEventListener('pointerleave', (e) => { if (e.buttons) up(); });
  }

  function unlock() {
    const ctx = A.getCtx();
    A.ensure();
    const c = A.getCtx();
    if (c && c.state === 'suspended') c.resume();
  }

  // ---------- 物理键盘 ----------
  const KEYMAP = {};
  function rebuildKeymap() {
    Object.keys(KEYMAP).forEach((k) => delete KEYMAP[k]);
    S.inst.rows.forEach((row, ri) => {
      row.keys.toLowerCase().split('').forEach((ch, ci) => { KEYMAP[ch] = [ri, ci]; });
    });
  }

  window.addEventListener('keydown', (e) => {
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;
    const ch = e.key.toLowerCase();
    if (!KEYMAP[ch] || e.repeat) return;
    e.preventDefault();
    unlock();
    press(KEYMAP[ch][0], KEYMAP[ch][1]);
  });
  window.addEventListener('keyup', (e) => {
    const ch = e.key.toLowerCase();
    if (!KEYMAP[ch]) return;
    release(KEYMAP[ch][0], KEYMAP[ch][1]);
  });
  window.addEventListener('blur', () => { A.stopAll(); S.voices = {}; document.querySelectorAll('.key.on').forEach(k => k.classList.remove('on')); });

  // ---------- 谱面 ----------
  function mapNote(inst, midi) {
    if (inst.count <= 8) {                       // 鼓：按音高类别分到 8 个鼓位
      const idx = ((midi % 8) + 8) % 8;
      return { row: idx < 4 ? 0 : 1, col: idx % 4, semi: 0 };
    }
    const all = [];
    inst.rows.forEach((row, ri) => row.notes.forEach((n, ci) => all.push({ ri, ci, midi: n.midi })));
    const lo = Math.min(...all.map(a => a.midi)), hi = Math.max(...all.map(a => a.midi));
    let m = midi;
    while (m < lo - 6) m += 12;
    while (m > hi + 6) m -= 12;
    let best = all[0], bd = 99;
    all.forEach(a => { const d = Math.abs(a.midi - m); if (d < bd) { bd = d; best = a; } });
    return { row: best.ri, col: best.ci, semi: m - best.midi };
  }

  function loadSong(song, name) {
    S.song = song;
    $('now').textContent = name + ' · ' + song.notes.length + ' 个音 · ' + (song.duration / 1000).toFixed(1) + ' 秒';
    $('play').disabled = false;
    $('stop').disabled = false;
  }

  let rafId = 0;
  function stopPlay() {
    S.playing = false;
    cancelAnimationFrame(rafId);
    A.stopAll();
    S.voices = {};
    document.querySelectorAll('.key.on').forEach(k => k.classList.remove('on'));
    $('progress').style.width = '0%';
  }

  function playSong() {
    if (!S.song || !S.ready) return;
    stopPlay();
    S.playing = true;
    const evs = S.song.notes.map((n) => {
      const m = mapNote(S.inst, n.midi);
      return m ? { t: n.ms / S.speed, dur: n.dur / S.speed, row: m.row, col: m.col, semi: m.semi } : null;
    }).filter(Boolean);
    const total = (S.song.duration / S.speed) || 1;
    const t0 = performance.now();
    let i = 0;
    const tick = () => {
      if (!S.playing) return;
      const el = performance.now() - t0;
      while (i < evs.length && evs[i].t <= el) {
        const ev = evs[i++];
        press(ev.row, ev.col, { noMode: true, semi: ev.semi, ms: Math.max(90, ev.dur) });
      }
      $('progress').style.width = Math.min(100, el / total * 100) + '%';
      if (el <= total + 400) rafId = requestAnimationFrame(tick);
      else { S.playing = false; $('progress').style.width = '100%'; }
    };
    rafId = requestAnimationFrame(tick);
  }

  function demo() {
    const seq = [
      [60, 1], [60, 1], [67, 1], [67, 1], [69, 1], [69, 1], [67, 2],
      [65, 1], [65, 1], [64, 1], [64, 1], [62, 1], [62, 1], [60, 2],
      [67, 1], [67, 1], [65, 1], [65, 1], [64, 1], [64, 1], [62, 2],
      [67, 1], [67, 1], [65, 1], [65, 1], [64, 1], [64, 1], [62, 2],
      [60, 1], [60, 1], [67, 1], [67, 1], [69, 1], [69, 1], [67, 2],
      [65, 1], [65, 1], [64, 1], [64, 1], [62, 1], [62, 1], [60, 2],
    ];
    const beat = 430;
    let t = 0;
    const notes = seq.map(([m, b]) => {
      const n = { ms: t, dur: b * beat * 0.9, midi: m, vel: 90 };
      t += b * beat;
      return n;
    });
    loadSong({ notes, duration: t }, '小星星（示范）');
    playSong();
  }

  // ---------- 事件 ----------
  function initControls() {
    $('labelMode').onchange = (e) => { S.label = e.target.value; buildBoard(); };
    $('mode').onchange = (e) => { S.mode = e.target.value; };
    const tr = $('transpose');
    for (let i = -12; i <= 12; i++) {
      const o = document.createElement('option');
      o.value = i;
      o.textContent = i === 0 ? '原调' : (i > 0 ? '+' + i : '' + i);
      tr.appendChild(o);
    }
    tr.value = 0;
    tr.onchange = (e) => { S.transpose = +e.target.value; };
    $('volume').oninput = (e) => A.setVolume(e.target.value / 100 * 0.9);
    $('speed').oninput = (e) => { S.speed = e.target.value / 100; $('speedVal').textContent = e.target.value + '%'; };
    $('play').onclick = playSong;
    $('stop').onclick = stopPlay;
    $('demo').onclick = demo;
    $('panic').onclick = stopPlay;
    $('drop').onclick = () => $('file').click();
    const drawerBtn = $('drawerBtn'), side = document.querySelector('.side');
    drawerBtn.onclick = () => {
      const on = side.classList.toggle('open');
      drawerBtn.classList.toggle('on', on);
    };
    elBoard.addEventListener('pointerdown', () => {
      if (side.classList.contains('open')) { side.classList.remove('open'); drawerBtn.classList.remove('on'); }
    });
    $('file').onchange = (e) => { const f = e.target.files[0]; if (f) readFile(f); };
    const drop = $('drop');
    ['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
    ['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
    drop.addEventListener('drop', e => { const f = e.dataTransfer.files[0]; if (f) readFile(f); });
  }

  function readFile(f) {
    const r = new FileReader();
    r.onload = () => {
      try {
        const song = window.GIMidi.parse(r.result);
        loadSong(song, f.name);
      } catch (e) {
        $('now').textContent = '解析失败：' + e.message;
      }
    };
    r.readAsArrayBuffer(f);
  }

  buildInsts();
  initControls();
  selectInst(S.inst);
})();
