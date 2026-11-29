/* WEB 制谱会话：原稿不变，局部策略可试听、采用、撤销、保存。 */
(function (g) {
  'use strict';
  const modes = ['auto', 'clear', 'rich', 'full', 'duet', 'melody'];
  const clone = x => JSON.parse(JSON.stringify(x));
  function validateNotes(notes) {
    if (!Array.isArray(notes) || !notes.length || notes.length > 20000) throw new Error('需要 1–20000 个音符');
    return notes.map((n, i) => {
      if (!Number.isFinite(n.midi) || n.midi < 0 || n.midi > 127 || !Number.isFinite(n.time) || n.time < 0 || n.time > 3600
        || !Number.isFinite(n.dur) || n.dur <= 0 || n.dur > 120 || (n.vel != null && (!Number.isFinite(n.vel) || n.vel < 0 || n.vel > 1))) throw new Error('音符的音高、时间或力度无效');
      return { ...n, sourceId: Number.isInteger(n.sourceId) ? n.sourceId : i, vel: n.vel == null ? .8 : n.vel };
    });
  }
  function Studio(player) {
    this.player = player;
    this.reset();
    this.request = 0;
    const click = (id, fn) => document.getElementById(id).addEventListener('click', () => {
      try { fn(); } catch (e) { this.message(e.message); }
    });
    click('edit-here', () => this.region(player.scoreTime(), player.scoreTime() + 8));
    click('edit-clear', () => this.preview('clear'));
    click('edit-rich', () => this.preview('rich'));
    click('edit-original', () => this.preview('original'));
    click('edit-before', () => this.compare(true));
    click('edit-after', () => this.compare(false));
    click('edit-accept', () => this.accept());
    click('edit-discard', () => { this.pending = null; this.reprocess(); });
    click('edit-undo', () => this.undo(false));
    click('edit-redo', () => this.undo(true));
    click('edit-mode', () => this.setEditMode(document.getElementById('edit-mode').getAttribute('aria-pressed') !== 'true'));
    click('edit-mute', () => this.toggleMute(this.selected));
    click('edit-dedupe', () => this.dedupe());
    click('edit-reset', () => this.clearEdits());
    for (const id of ['edit-dedupe-ms', 'edit-dedupe-mode']) {
      const el = document.getElementById(id);
      if (el) el.addEventListener('change', () => this.describeDedupe());
    }
    this.bindSheet();
    // 「导入时整理」勾选框 → player.tidyOn（fromMidi 读它决定要不要对齐网格 / 丢掉低于 A2 的音）
    const tidyBox = document.getElementById('tidy-on');
    if (tidyBox) {
      const sync = () => { player.tidyOn = tidyBox.checked; };
      tidyBox.addEventListener('change', sync);
      sync();
    }
    click('edit-loop', () => { const r = this.range(); player.setLoop(r.a, r.b); player.play(r.a); });
    click('edit-unloop', () => player.setLoop(null, null));
    // 多轨 MIDI 的声部切换：换声部等于换一份谱，逐音编辑按 sourceId 记，清掉才不串音
    const partSel = document.getElementById('part-select');
    if (partSel) partSel.addEventListener('change', () => {
      try {
        const before = player.notes.length;
        player.setPart(partSel.value);
        this.region(0, Math.min(8, player.duration));
        player.setLoop(null, null);
        this.fillParts();
        this.refresh();
        const meta = (player.meta && player.meta.part) || null;
        this.notice('已切到' + (meta ? meta.label : '全部声部') + '：' + before + ' → ' + player.notes.length
          + ' 个演奏音符' + (meta ? '' : '（全部声部混在一起，容易糊）'));
      } catch (e) { this.notice('换声部失败：' + e.message); }
    });
    click('edit-project', () => this.downloadProject());
    click('edit-midi', () => this.download(g.HandpanMidiExport.encode(player.audible()), '.mid', 'audio/midi'));
    click('transcribe-cancel', () => this.cancelJob());
    document.getElementById('edit-suggestions').addEventListener('change', e => {
      if (e.target.value !== '') this.region(Number(e.target.value), Number(e.target.value) + 8);
    });
  }
  Studio.prototype.reset = function () {
    this.regions = []; this.pending = null; this.before = false; this.history = []; this.future = []; this.cache = new Map();
    this.edits = new Map();     // sourceId → { mute, dt, midi }：逐音编辑，独立于编配区间
    this.selected = null; this.selectedId = null;
    this.editMode = false; this._hinted = null;
  };
  Studio.prototype.fold = function (raw, options) {
    const keyOf = opts => JSON.stringify([opts.simplify, opts.active, opts.regions]);
    const key = keyOf(options);
    if (this.cache.has(key)) return clone(this.cache.get(key));
    const regions = options.regions || [];
    const parent = regions.length && this.cache.get(keyOf({ ...options, regions: regions.slice(0, -1) }));
    const result = g.HandpanFit.adapt(raw, parent
      ? { ...options, regions: regions.slice(-1), baseFolded: clone(parent) } : options);
    this.cache.set(key, clone(result));
    while (this.cache.size > 6) this.cache.delete(this.cache.keys().next().value);
    return result;
  };
  Studio.prototype.message = function (text) {
    document.getElementById('edit-status').textContent = text;
  };
  /** 动作结果要落在眼前：状态行在长页面上常常已经滚出屏幕，光写它就会「点了没反应」 */
  Studio.prototype.notice = function (text) {
    this.message(text);
    const el = document.getElementById('toast');
    if (!el) return;
    el.textContent = text;
    el.classList.add('on');
    clearTimeout(this.toastTimer);
    this.toastTimer = setTimeout(() => el.classList.remove('on'), 4000);
  };
  Studio.prototype.snapshot = function () { return { mode: this.player.fitMode, regions: clone(this.regions), edits: [...this.edits].map(([k, v]) => [k, clone(v)]) }; };
  Studio.prototype.restore = function (state) {
    this.regions = clone(state.regions); this.player.fitMode = state.mode;
    this.edits = new Map((state.edits || []).map(([k, v]) => [k, clone(v)]));
  };
  Studio.prototype.currentRegions = function () { return this.pending && !this.before ? [...this.regions, this.pending] : this.regions; };
  Studio.prototype.remember = function () { this.history.push(this.snapshot()); if (this.history.length > 50) this.history.shift(); this.future = []; };
  Studio.prototype.reprocess = function (audition, from) {
    const p = this.player, at = from == null ? p.scoreTime() : from, playing = p.playing, a = p.abA, b = p.abB;
    p.loadNotes(p.raw, p.meta, true);
    this.reapplySelection();
    p.setLoop(a, b);
    const to = audition && p.abLoop ? p.abLoop.a : Math.min(at, p.duration);
    p.seek(to);
    if (playing || audition) p.play(to);
  };

  /* --- 逐音编辑 -------------------------------------------------------- */

  /** player.loadNotes 折叠完之后过一遍编辑层（屏蔽 / 位移 / 换键） */
  Studio.prototype.applyEdits = function (notes) {
    if (!g.HandpanEditLayer || !this.edits.size) return notes;
    return g.HandpanEditLayer.apply(notes, this.edits);
  };
  Studio.prototype.entry = function (sourceId) {
    let e = this.edits.get(sourceId);
    if (!e) { e = {}; this.edits.set(sourceId, e); }
    return e;
  };
  Studio.prototype.drop = function (sourceId, e) {
    if (!e.mute && !e.dt && e.midi == null) this.edits.delete(sourceId);
  };
  Studio.prototype.counts = function () { return g.HandpanEditLayer ? g.HandpanEditLayer.summary(this.edits) : { muted: 0, moved: 0, total: 0 } };

  Studio.prototype.setEditMode = function (on) {
    this.editMode = !!on;
    const btn = document.getElementById('edit-mode');
    btn.setAttribute('aria-pressed', String(this.editMode));
    btn.classList.toggle('btn-main', this.editMode);
    document.getElementById('edit-hint').hidden = !this.editMode;
    if (!this.editMode) this.select(null);
    this.refresh();
  };

  /** 选中一个音（点空白处传 null）。选中环画在谱面上，和「诊断定位」共用同一个高亮。 */
  Studio.prototype.select = function (note) {
    this.selected = note || null;
    this.selectedId = note ? note.sourceId : null;
    this.player.sheet.selectedNote = this.selected;
    this.player.sheet.draw(this.player.scoreTime());
    this.refresh();
  };
  Studio.prototype.reapplySelection = function () {
    const id = this.selectedId;
    this.selected = id == null ? null : (this.player.notes.filter(n => n.sourceId === id)[0] || null);
    if (this.selectedId != null && !this.selected) this.selectedId = null;
    this.player.sheet.selectedNote = this.selected;
  };

  /** 屏蔽 / 恢复一个音：屏蔽后仍留在谱面上（红色虚框），可以再点回来 */
  Studio.prototype.toggleMute = function (note) {
    if (!note || note.sourceId == null) throw new Error('先在谱面上点选一个音');
    this.remember();
    const e = this.entry(note.sourceId);
    const now = !e.mute;
    if (now) e.mute = true; else delete e.mute;
    this.drop(note.sourceId, e);
    this.reprocess();
    this.notice((now ? '已屏蔽 ' : '已恢复 ') + '该音（' + this.describe() + '）');
    return now;
  };

  /** 拖动提交：dt 是相对当前显示位置的增量，midi 为换键后的键位（不换传 null） */
  Studio.prototype.commitMove = function (note, deltaDt, midi) {
    if (!note || note.sourceId == null) return;
    this.remember();
    const e = this.entry(note.sourceId);
    const dt = Math.round(((e.dt || 0) + deltaDt) * 1000) / 1000;
    if (dt) e.dt = dt; else delete e.dt;
    if (midi != null && midi !== note.midi) e.midi = midi;
    this.drop(note.sourceId, e);
    this.reprocess();
    this.notice('已移动该音（' + this.describe() + '）');
  };

  /** 连击处理的两个旋钮：窗口多长算「手指回不去」、一处连击留几下 */
  Studio.prototype.dedupeOptions = function () {
    const msEl = document.getElementById('edit-dedupe-ms');
    const modeEl = document.getElementById('edit-dedupe-mode');
    const ms = msEl ? Number(msEl.value) : 150;
    return { ms: Number.isFinite(ms) && ms > 0 ? ms : 150, mode: modeEl && modeEl.value === 'first' ? 'first' : 'thin' };
  };

  /** 点之前先报数：几处连击、最长几连、按当前设置那处会留几下 */
  Studio.prototype.describeDedupe = function (quiet) {
    if (!g.HandpanEditLayer || !this.player.notes.length) { this.showDedupe(''); return null; }
    const o = this.dedupeOptions();
    const r = g.HandpanEditLayer.report(this.player.notes.filter(n => !n.muted), o.ms, { mode: o.mode });
    this.dedupeInfo = r;
    this.showDedupe(this.dedupeLine(r, o));
    if (quiet) return r;
    if (!r.clusters) { this.notice('同键 ' + o.ms + 'ms 内没有连击。' + this.dedupeWhy(o)); return r; }
    this.notice('同键 ' + o.ms + 'ms：' + r.clusters + ' 处连击（' + r.involved + ' 个音），最长 '
      + r.longest + ' 连 → 按当前设置留 ' + r.longestKeep + ' 下，共屏蔽 ' + r.gone + ' 个。' + riskNote(r));
    return r;
  };

  /** 按钮下方那一行：不用滚到别处就能看到「能屏蔽多少」 */
  Studio.prototype.showDedupe = function (text) {
    const el = document.getElementById('dedupe-note');
    if (el) el.textContent = text;
  };
  Studio.prototype.dedupeLine = function (r, o) {
    if (!r || !r.clusters) return '同键 ' + o.ms + 'ms 内没有连击。' + this.dedupeWhy(o);
    return '同键 ' + o.ms + 'ms：' + r.clusters + ' 处连击（' + r.involved + ' 个音），最长 ' + r.longest
      + ' 连 → 留 ' + r.longestKeep + ' 下，共屏蔽 ' + r.gone + ' 个。';
  };
  /** 窗口一个都没圈住时，说清是「窗口太紧」还是「根本不是连击」 */
  Studio.prototype.dedupeWhy = function (o) {
    const L = g.HandpanEditLayer;
    if (!L || !L.tightest) return '';
    const audible = this.player.notes.filter(n => !n.muted);
    const t = L.tightest(audible);
    if (!t) return '谱面里没有同键重复音。';
    const next = L.nextWindow(audible, o.ms);
    return '最密的同键间隔 ' + t.ms + 'ms（第 ' + t.at.toFixed(1) + ' 秒）'
      + (next ? '—— 点按钮会自动放宽到 ' + next + 'ms 处理，不用手动改下拉。'
        : t.ms <= 350 ? '—— 差一点就够得着自动放宽的上限；想按这个密度抽稀，把「连击窗口」手动调到 350ms 再点（慎用档，同一串旋律也会被隔开留）。'
          : '，属于同键重复旋律而不是连击；想减音请换「更清晰」档，或在编辑模式里手动屏蔽。');
  };

  /** 窗口太宽时最长那处往往已经不是连击，而是旋律本身。
      自动放宽窗口时不劝「降到 150ms」（那正是刚才没圈住的值），改成提示可以退回去。 */
  function riskNote(r, relaxed) {
    if (!(r.longest >= 8 && r.longestSpan > 1.5)) return '';
    return relaxed
      ? ' 注意：最长那处跨 ' + r.longestSpan.toFixed(1) + ' 秒，若听上去像旋律而不是连击，按「还原逐音编辑」退回去。'
      : ' 注意：最长那处跨 ' + r.longestSpan.toFixed(1) + ' 秒，更像旋律，建议降到 150ms。';
  }

  /** 同键去重：按当前窗口 / 处理方式屏蔽多余的敲击，可撤销。
      这是整曲批处理，不依赖编辑模式——导入完就能点，点完直接放给人听。 */
  Studio.prototype.dedupe = function (opts) {
    const o = opts || this.dedupeOptions();
    const audible = this.player.notes.filter(n => !n.muted);
    // 180ms 的重复音在 150ms 窗口里两两都不相邻，直接报「没有连击」会让人以为按钮坏了；
    // dedupeAuto 会按「最密同键间隔 + 一档」自动放宽（上限 300ms），并回报实际用的窗口。
    const res = g.HandpanEditLayer.dedupeAuto(audible, o.ms, { mode: o.mode });
    const r = res.report;
    if (!res.ids.length) {
      this.dedupeInfo = r;
      this.showDedupe(this.dedupeLine(r, o));
      this.notice('屏蔽 0 个：同键 ' + o.ms + 'ms 内没有连击。' + this.dedupeWhy(o));
      return;
    }
    const wasPlaying = this.player.playing;
    this.remember();
    res.ids.forEach(id => { this.entry(id).mute = true; });
    // 暂停时从那处连击稍前一点开始放，立刻听到差别；正在放就原地继续，别打断听感
    const first = audible.filter(n => res.ids.indexOf(n.sourceId) >= 0).sort((a, b) => a.time - b.time)[0];
    const at = wasPlaying ? this.player.scoreTime() : Math.max(0, (first ? first.time : 0) - 0.8);
    this.reprocess(!wasPlaying, at);
    const head = res.relaxed ? o.ms + 'ms 没找到，已自动放宽到 ' + res.ms + 'ms：' : '同键 ' + o.ms + 'ms、';
    const msg = head + (o.mode === 'first' ? '每处只留一下' : '隔开留')
      + '：' + r.clusters + ' 处连击（最长 ' + r.longest + ' 连留 ' + r.longestKeep + ' 下）→ 屏蔽 '
      + res.ids.length + ' 个（' + this.describe() + '，可撤销）'
      + (wasPlaying ? '' : '，已从 ' + at.toFixed(1) + ' 秒开始播放') + riskNote(r, res.relaxed);
    this.notice(msg);
    // reprocess 里的 refresh 已经按「屏蔽后」重算过这一行，这里换成「刚做了什么」，免得看起来像没生效
    this.showDedupe('本次屏蔽 ' + res.ids.length + ' 个（总共 ' + this.describe() + '）。'
      + '再点一次会处理剩下的；不满意按「还原逐音编辑」。');
  };

  Studio.prototype.clearEdits = function () {
    if (!this.edits.size) { this.notice('还没有逐音编辑。'); return; }
    this.remember();
    const n = this.edits.size;
    this.edits = new Map();
    this.selected = null; this.selectedId = null;
    this.reprocess();
    this.showDedupe('');
    this.notice('已还原 ' + n + ' 个音的编辑。');
  };
  Studio.prototype.describe = function () {
    const c = this.counts();
    return '屏蔽 ' + c.muted + ' / 移动 ' + c.moved;
  };

  /** 谱面上的直接操作：点选 / 再点一下屏蔽 / 左右上下拖动 */
  Studio.prototype.bindSheet = function () {
    const cv = document.getElementById('sheet');
    if (!cv) return;
    const self = this;
    let drag = null;

    const point = e => {
      const r = cv.getBoundingClientRect();
      return { x: e.clientX - r.left, y: e.clientY - r.top };
    };

    cv.addEventListener('pointerdown', function (e) {
      if (!self.editMode) return;
      const p = point(e);
      const note = self.player.sheet.noteAt(p.x, p.y);
      if (!note) { self.select(null); return; }
      // 已经选中的音：这一下如果没拖动，就当「屏蔽 / 恢复」；拖动仍然有效
      const wasSelected = self.selectedId != null && self.selectedId === note.sourceId;
      self.select(note);
      drag = { note: note, x0: p.x, y0: p.y, t0: note.time, midi0: note.midi, moved: false, wasSelected: wasSelected };
      if (cv.setPointerCapture) { try { cv.setPointerCapture(e.pointerId); } catch (_) {} }
      e.preventDefault();
    });

    cv.addEventListener('pointermove', function (e) {
      if (!drag) return;
      const p = point(e);
      const dx = p.x - drag.x0, dy = p.y - drag.y0;
      if (!drag.moved && Math.abs(dx) < 3 && Math.abs(dy) < 3) return;
      drag.moved = true;
      const g = self.player.sheet.geometry();
      const step = (g.HandpanEditLayer && g.HandpanEditLayer.TIME_STEP) || 0.01;
      const dt = Math.round(dx / g.pxPerSec / step) * step;
      drag.note.time = Math.max(0, drag.t0 + dt);
      const rowOf = g.rows.indexOf(drag.midi0);
      const row = Math.max(0, Math.min(g.rows.length - 1, rowOf + Math.round(dy / g.rowH)));
      drag.note.midi = g.rows[row];
      drag.note.row = row;
      drag.note.blockDur = Math.max(0.05, Math.min(0.62, drag.note.dur || 0.12));
      self.player.sheet.draw(self.player.scoreTime());
    });

    const finish = function (e) {
      if (!drag) return;
      const d = drag; drag = null;
      if (e && e.pointerId != null && cv.releasePointerCapture) {
        try { cv.releasePointerCapture(e.pointerId); } catch (_) {}
      }
      if (!d.moved) {
        // 没拖动：已选中的音在这里才屏蔽 / 恢复，避免「想拖却先被屏蔽」
        if (d.wasSelected) { try { self.toggleMute(d.note); } catch (err) { self.message(err.message); } }
        return;
      }
      self.commitMove(d.note, d.note.time - d.t0, d.note.midi === d.midi0 ? null : d.note.midi);
    };
    cv.addEventListener('pointerup', finish);
    cv.addEventListener('pointercancel', function (e) {
      if (!drag) return;
      drag = null;
      self.reprocess();
      void e;
    });

    document.addEventListener('keydown', function (e) {
      if (!self.editMode) return;
      const t = e.target || {};
      const tag = (t.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || t.isContentEditable) return;
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 'z') {
        e.preventDefault();
        self.undo(e.shiftKey);
        return;
      }
      if (e.key === 'Escape') { self.select(null); return; }
      if ((e.key === 'Delete' || e.key === 'Backspace') && self.selected) {
        e.preventDefault();
        try { self.toggleMute(self.selected); } catch (err) { self.message(err.message); }
      }
    });
  };
  Studio.prototype.changeMode = function (mode) {
    if (!modes.includes(mode)) return;
    this.remember(); this.pending = null;
    this.player.fitMode = mode;
    if (!g.HandpanArrange.modes.includes(mode)) this.regions = [];
    this.reprocess();
  };
  Studio.prototype.range = function () {
    const a = Number(document.getElementById('edit-a').value), b = Number(document.getElementById('edit-b').value);
    if (!Number.isFinite(a) || !Number.isFinite(b) || a < 0 || b - a < .25 || b > this.player.duration + .01) throw new Error('片段需在曲内，且至少 0.25 秒');
    return { a, b };
  };
  Studio.prototype.region = function (a, b) {
    const end = this.player.duration;
    a = Math.max(0, Math.min(a, Math.max(0, end - .25))); b = Math.min(end, b);
    document.getElementById('edit-a').value = a.toFixed(2);
    document.getElementById('edit-b').value = b.toFixed(2);
    this.player.setLoop(a, b); this.player.seek(a);
  };
  Studio.prototype.preview = function (mode) {
    if (!g.HandpanArrange.modes.includes(this.player.fitMode)) throw new Error('请先选择智能编配、更清晰或更丰富，再做局部调整');
    this.pending = { ...this.range(), mode }; this.before = false;
    this.player.setLoop(this.pending.a, this.pending.b);
    this.reprocess(true);
  };
  Studio.prototype.compare = function (before) { if (!this.pending) return; this.before = before; this.reprocess(true); };
  Studio.prototype.accept = function () {
    if (!this.pending) return;
    this.remember(); this.regions.push(this.pending); this.pending = null; this.before = false; this.reprocess();
  };
  Studio.prototype.undo = function (redo) {
    if (this.pending) { this.pending = null; this.reprocess(); return; }
    const from = redo ? this.future : this.history, to = redo ? this.history : this.future;
    if (!from.length) return;
    to.push(this.snapshot()); const state = from.pop();
    this.restore(state); this.reprocess();
  };
  /** 多轨 MIDI 才有这东西：一条是旋律，其余是伴奏。默认已经替你挑了，这一行只是让你能换 */
  Studio.prototype.fillParts = function () {
    const p = this.player;
    const field = document.getElementById('part-field');
    const sel = document.getElementById('part-select');
    const hint = document.getElementById('part-hint');
    if (!field || !sel) return;
    const parts = p.parts || [];
    if (parts.length < 2) { field.hidden = true; return; }
    field.hidden = false;
    const total = parts.reduce((s, x) => s + x.n, 0);
    const autoKey = g.HandpanParts ? g.HandpanParts.auto(parts) : parts[0].key;
    const autoPart = parts.filter(x => x.key === autoKey)[0] || parts[0];
    const sig = parts.map(x => x.key + ':' + x.n).join('|');
    if (sel.dataset.sig !== sig) {
      sel.dataset.sig = sig;
      const items = [new Option('全部声部（' + total + ' 音，混在一起）', 'all'),
        new Option('自动 · ' + autoPart.label, 'auto')];
      parts.forEach(x => items.push(new Option(x.label, x.key)));
      sel.replaceChildren.apply(sel, items);
    }
    sel.value = p.partChoice || 'auto';
    if (hint) {
      const used = p.meta && p.meta.part;
      hint.textContent = used
        ? '当前只用「' + used.label + '」。伴奏的音数常是旋律的十倍，全混进来折叠之后只会变成同几个键反复敲。'
        : '当前把 ' + parts.length + ' 个声部混在一起 —— 只有单轨、或纯钢琴独奏才建议这样。';
    }
  };
  Studio.prototype.refresh = function () {
    const p = this.player, pending = !!this.pending, c = this.counts();
    this.fillParts();
    const editable = !!p.notes.length;
    const tidy = p.meta && p.meta.tidy;
    const preset = !!(p.meta && p.meta.preset);
    this.message((preset ? '这份 MIDI 已经是九音成品（音高全在九个键上、时值只有一两种），按原样播放，不再重新编配。' : '')
      + (tidy
      ? `${tidy.from} 个原始音符（导入整理：对齐 1/16 拍、去掉 ${tidy.dropped} 个低于 A2 的音）→ ${p.notes.length} 个演奏音符。`
      : `${p.raw.length} 个原始音符 → ${p.notes.length} 个演奏音符。`)
      + (c.total ? `逐音编辑：${this.describe()}（可撤销）。` : '')
      + (pending ? (this.before ? '正在试听修改前；尚未采用。' : '正在试听修改后；可采用或放弃。') : '原稿已保留，修改可撤销。'));
    for (const id of ['edit-before', 'edit-after', 'edit-accept', 'edit-discard']) document.getElementById(id).disabled = !pending;
    for (const id of ['edit-project', 'edit-midi']) document.getElementById(id).disabled = pending || !p.notes.length;
    document.getElementById('edit-undo').disabled = !pending && !this.history.length;
    document.getElementById('edit-redo').disabled = pending || !this.future.length;
    document.getElementById('edit-before').setAttribute('aria-pressed', String(pending && this.before));
    document.getElementById('edit-after').setAttribute('aria-pressed', String(pending && !this.before));
    const modeBtn = document.getElementById('edit-mode');
    modeBtn.disabled = !editable;
    modeBtn.setAttribute('aria-pressed', String(this.editMode));
    modeBtn.classList.toggle('btn-main', this.editMode);
    document.getElementById('edit-hint').hidden = !this.editMode;
    document.getElementById('edit-mute').disabled = !(this.editMode && this.selected);
    // 连击处理与还原都是整曲动作，只要导入过就能用；缺的只是「有没有音符」
    document.getElementById('edit-dedupe').disabled = !(editable && !pending);
    document.getElementById('edit-reset').disabled = !(c.total > 0 && !pending);
    const list = document.getElementById('edit-suggestions'), selected = list.value;
    list.replaceChildren(new Option('选择伴奏较密的片段', ''));
    const counts = new Map();
    for (const n of p.raw) { const k = Math.floor(n.time / 8) * 8; counts.set(k, (counts.get(k) || 0) + 1); }
    for (const n of p.notes) { const k = Math.floor(n.time / 8) * 8; counts.set(k, (counts.get(k) || 0) - 1); }
    [...counts].filter(([, count]) => count >= 4).sort((a, b) => b[1] - a[1]).slice(0, 12).forEach(([time, count]) => {
      list.add(new Option(`${time}–${Math.min(time + 8, p.duration).toFixed(1)} 秒 · 已精简 ${count} 音`, time));
    });
    list.value = selected;
    // 导入 / 换檔后先把「能屏蔽多少」写进按钮下方：点了才发现没东西可处理，最容易被当成按钮坏了
    if (this._hinted !== p.notes) { this._hinted = p.notes; this.describeDedupe(true); }
  };
  Studio.prototype.download = function (data, extension, type) {
    const url = URL.createObjectURL(new Blob([data], { type })), link = document.createElement('a');
    link.href = url; link.download = (this.player.title || '手碟').replace(/[\\/:*?"<>|]/g, '_') + extension;
    link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  Studio.prototype.downloadProject = function () {
    this.download(JSON.stringify({ kind: 'handpan-project', version: 1, notes: this.player.raw, meta: this.player.meta, state: this.snapshot() }, null, 2), '.handpan.json', 'application/json');
  };
  Studio.prototype.importFile = async function (file) {
    if (this.job) await this.cancelJob();
    const request = ++this.request;
    try {
      if (/\.(wav|mp3|flac|ogg|m4a|aac)$/i.test(file.name)) return await this.transcribe(file, request);
      if (file.size > 8 * 1024 * 1024) throw new Error('MIDI 或工程文件不能超过 8 MB');
      const buffer = await file.arrayBuffer();
      if (request !== this.request) return;
      if (/\.json$/i.test(file.name)) {
        const data = JSON.parse(new TextDecoder().decode(buffer));
        const notes = validateNotes(Array.isArray(data) ? data : data.notes);
        const state = data.kind === 'handpan-project' ? data.state : null;
        if (state && (data.version !== 1 || !modes.includes(state.mode) || !Array.isArray(state.regions) || state.regions.length > 1000
          || state.regions.some(r => !Number.isFinite(r.a) || !Number.isFinite(r.b) || r.a < 0 || r.b <= r.a || r.b > 3720 || !['clear', 'rich', 'original'].includes(r.mode)))) throw new Error('工程版本或编辑记录无效');
        this.player.fitMode = state ? state.mode : 'auto';
        this.player.loadNotes(notes, { ...(data.meta || {}), title: data.meta?.title || data.title || file.name, bpm: Math.max(20, Math.min(400, Number(data.meta?.bpm || data.bpm) || 100)) });
        if (state) { this.regions = clone(state.regions); this.reprocess(); }
      } else {
        this.player.fromMidi(buffer, file.name);
        // 解析成功才留档：坏文件不占服务器空间，也不留下「导入失败却有记录」的错觉
        this.archiveScore(file.name, buffer);
      }
      this.region(0, Math.min(8, this.player.duration)); this.player.setLoop(null, null);
    } catch (e) { this.notice('导入失败：' + e.message); }
  };

  /** 服务器留档一份原始 MIDI：事后要对照分析转录 / 编配效果，靠的就是这份原件。
      双击本地文件、或服务端没这个接口时静默跳过——留档是附带动作，不能挡住导入。 */
  Studio.prototype.archiveScore = function (name, buffer) {
    if (typeof fetch !== 'function' || typeof location === 'undefined' || !/^https?:$/.test(location.protocol)) return;
    fetch('/api/scores?name=' + encodeURIComponent(name), {
      method: 'POST', headers: { 'Content-Type': 'audio/midi' }, body: buffer,
    }).then(r => (r.ok ? r.json() : null)).then(d => {
      if (!d || !d.name) return;
      const status = document.getElementById('transcribe-status');
      if (status) status.textContent = '已导入。服务器留档：' + d.name + '（' + Math.max(1, Math.round(d.size / 1024)) + ' KB），事后可取回分析。';
    }).catch(() => {});
  };
  Studio.prototype.cancelJob = async function () {
    ++this.request;
    if (this.uploadController) this.uploadController.abort();
    if (this.job) { try { await fetch('/api/transcription/jobs/' + this.job, { method: 'DELETE' }); } catch (_) {} }
    this.job = null; document.getElementById('transcribe-cancel').hidden = true;
    document.getElementById('transcribe-status').textContent = '已取消本次转换。';
  };
  Studio.prototype.transcribe = async function (file, request) {
    const status = document.getElementById('transcribe-status'), cancel = document.getElementById('transcribe-cancel');
    const generation = this.player.loadGeneration;
    const json = async response => { if (!response.ok) { let d; try { d = await response.json(); } catch (_) {} throw new Error(d?.error || '此服务未启用音频转录，请使用项目的 WEB 启动服务'); } return response.json(); };
    try {
      if (file.size > 128 * 1024 * 1024) throw new Error('音频不能超过 128 MB');
      status.textContent = '检查转录服务…';
      const caps = await json(await fetch('/api/transcription/capabilities'));
      if (!caps.available) throw new Error(caps.reason || '服务未安装转录模型');
      const select = document.getElementById('transcribe-target');
      // 服务端只认自己后端支持的声部（transkun 只有 auto/钢琴）：按它回的表重建 35 项下拉，
      // 免得用户选了一个服务端根本不收的乐器。
      if (g.HandpanInstruments) g.HandpanInstruments.fill(select, caps.targets);
      const target = select.value;
      if (caps.targets && !caps.targets.includes(target)) throw new Error('此服务的转录模型不支持该声部，请换一个或改用原声钢琴');
      if (request !== this.request) return;
      status.textContent = '正在上传音频…'; cancel.hidden = false;
      this.uploadController = new AbortController();
      const job = await json(await fetch('/api/transcription/jobs?name=' + encodeURIComponent(file.name) + '&target=' + encodeURIComponent(target), { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file, signal: this.uploadController.signal }));
      if (request !== this.request) { await fetch('/api/transcription/jobs/' + job.id, { method: 'DELETE' }); return; }
      this.job = job.id;
      while (request === this.request && generation === this.player.loadGeneration) {
        const result = await json(await fetch('/api/transcription/jobs/' + job.id));
        status.textContent = result.message;
        if (result.status === 'failed' || result.status === 'cancelled') throw new Error(result.message);
        if (result.status === 'done') {
          const midi = await fetch('/api/transcription/jobs/' + job.id + '/midi');
          if (!midi.ok) throw new Error('转录完成，但 MIDI 下载失败');
          const buffer = await midi.arrayBuffer();
          if (request !== this.request || generation !== this.player.loadGeneration) return;
          this.player.fromMidi(buffer, file.name.replace(/\.[^.]+$/, '.mid'), { source: '音频转录', transcription: { backend: caps.backend, target } });
          this.region(0, Math.min(8, this.player.duration)); this.player.setLoop(null, null);
          status.textContent = '已完成转录和智能编配，可试听或进入局部修改。';
          this.player.play(0); return;
        }
        await new Promise(resolve => setTimeout(resolve, 1200));
      }
    } catch (e) { if (request === this.request) status.textContent = '转换失败：' + e.message + '。可重新选择文件重试。'; }
    finally {
      if (request === this.request) {
        if (generation !== this.player.loadGeneration && this.job) {
          try { await fetch('/api/transcription/jobs/' + this.job, { method: 'DELETE' }); } catch (_) {}
        }
        cancel.hidden = true; this.job = null; this.uploadController = null;
      }
    }
  };
  g.HandpanStudio = Studio;
  g.HandpanStudio.validateNotes = validateNotes;
})(typeof window !== 'undefined' ? window : globalThis);
