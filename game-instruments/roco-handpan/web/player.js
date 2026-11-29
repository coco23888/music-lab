/* 手碟 · 九音 —— 谱面播放器
 *
 * 职责：把 MIDI（或内置谱）折叠进 9 个音位 → 排程发声 → 驱动滚动谱面 + 音位闪烁。
 *
 * 速度用「重排程」而不是 playbackRate：只拉长间隔、不改采样速率，
 * 所以放慢练习时音高不变（手碟慢放变调会很难听）。
 */
(function (global) {
  'use strict';

  const KEY_MIDI = [45, 52, 53, 55, 57, 59, 60, 62, 64];
  const ROWS = [64, 62, 60, 59, 57, 55, 53, 52, 45];   // 谱面从上到下：高 → 低

  const JIANPU = [1, 0, 2, 0, 3, 4, 0, 5, 0, 6, 0, 7];
  const NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];

  function nameOf(m) {
    return NAMES[((m % 12) + 12) % 12] + (Math.floor(m / 12) - 1);
  }

  function jianpuLabel(m) {
    const base = JIANPU[((m % 12) + 12) % 12];
    if (!base) return nameOf(m);
    const oct = Math.floor(m / 12) - 1;
    if (oct > 3) return base + '\u0307';        // 上点：高八度
    if (oct < 3) return base + '\u0323';        // 下点：低八度
    return String(base);
  }

  function fmtTime(sec) {
    const s = Math.max(0, Math.round(sec));
    return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
  }

  /* ---------- 折叠 ---------- */

  /**
   * 把手任意音高折到 9 个音位上。
   * 先按「同名音级」找最近八度（这种折叠不改和声性质，只是换八度）；
   * 变化音（C#/D#/F#/G#/A#）没有同名音位，只能就近落键，会跑调，单独计数。
   */
  function foldNotes(notes, keys) {
    const set = new Set(keys);
    const byPc = new Map();
    keys.forEach(function (k) {
      const pc = ((k % 12) + 12) % 12;
      if (!byPc.has(pc)) byPc.set(pc, []);
      byPc.get(pc).push(k);
    });

    let outside = 0;
    let accidental = 0;

    const out = notes.map(function (n) {
      const src = Math.round(n.midi);
      const base = {
        midi: src,
        time: n.time,
        dur: n.dur,
        vel: n.vel == null ? 0.8 : n.vel,
        src: src,
        folded: 0
      };
      if (set.has(src)) return base;

      outside++;

      const same = byPc.get(((src % 12) + 12) % 12);
      if (same && same.length) {
        let best = same[0];
        same.forEach(function (k) {
          if (Math.abs(k - src) < Math.abs(best - src)) best = k;
        });
        base.midi = best;
        base.folded = best - src;
        return base;
      }

      accidental++;
      let best = keys[0];
      keys.forEach(function (k) {
        if (Math.abs(k - src) < Math.abs(best - src)) best = k;
      });
      base.midi = best;
      base.folded = best - src;
      base.offKey = true;
      return base;
    });

    return { notes: out, outside: outside, accidental: accidental };
  }

  /* ---------- 统计 ---------- */

  function analyze(notes) {
    const grid = new Map();
    notes.forEach(function (n) {
      const k = Math.round(n.time * 20);      // 50ms 网格算「同一时刻」
      if (!grid.has(k)) grid.set(k, new Set());
      grid.get(k).add(n.midi);
    });

    let chords = 0;
    let maxPoly = 1;
    grid.forEach(function (s) {
      if (s.size >= 2) chords++;
      if (s.size > maxPoly) maxPoly = s.size;
    });

    let duration = 0;
    notes.forEach(function (n) { duration = Math.max(duration, n.time + n.dur); });

    return { total: notes.length, groups: grid.size, chords: chords, maxPoly: maxPoly, duration: duration };
  }

  /* ---------- 播放器 ---------- */

  const DEFAULT_BPM = 100;
  const FOLLOW_STORE = 'handpan.follow';

  function HandpanPlayer(opts) {
    this.audio = opts.audio;
    this.sheet = opts.sheet;
    this.onFlash = opts.onFlash || function () {};
    this.onState = opts.onState || function () {};

    this.sheet.rows = ROWS.slice();

    this.notes = [];
    this.raw = [];
    this.meta = {};
    this.title = '';
    this.bpm = DEFAULT_BPM;
    this.beatSec = 60 / DEFAULT_BPM;
    this.duration = 0;
    this.rate = 1;

    this.autoFit = true;        // 导入时是否自动挑调 + 整组折叠
    this.fitMode = 'full';      // 和弦压薄：full / duet / melody

    /* 跟弹：到点的音不自动发声，等玩家敲。judge 与 notes 共用对象，
       判定结果写在 note.judge 上，sheet.js 下次重绘直接按状态上色。 */
    this.follow = false;
    this.judge = null;
    this.followResult = null;

    this.playing = false;
    this.playToken = 0;         // 每次 play/pause/stop 递增：迟到的异步起播（等音频解锁）直接作废，防止两路同时排程
    this.abA = null;            // A/B 段（谱面秒），abLoop 为规范化后的有效段
    this.abB = null;
    this.abLoop = null;
    this.diag = null;           // 转换诊断（仅 MIDI 来源）
    this.selected = -1;         // 诊断里选中的输出音下标（谱面高亮）
    this.startScore = 0;
    this.origin = 0;
    this.cueIdx = 0;
    this.raf = 0;
    this.uiT = 0;

    this.dom = {
      play: document.getElementById('ply-play'),
      stop: document.getElementById('ply-stop'),
      track: document.getElementById('ply-track'),
      fill: document.getElementById('ply-fill'),
      time: document.getElementById('ply-time'),
      speed: document.getElementById('ply-speed'),
      fit: document.getElementById('ply-fit'),
      follow: document.getElementById('btn-follow'),
      followStats: document.getElementById('deck-follow'),
      file: document.getElementById('file-input'),
      importBtn: document.getElementById('btn-import'),
      title: document.getElementById('deck-title'),
      stats: document.getElementById('deck-stats'),
      warn: document.getElementById('deck-warn'),
      zoom: document.getElementById('ply-zoom'),
      abA: document.getElementById('ab-a'),
      abB: document.getElementById('ab-b'),
      abClear: document.getElementById('ab-clear'),
      abInfo: document.getElementById('ab-info'),
      diagBtn: document.getElementById('btn-diag'),
      diagPanel: document.getElementById('diag-panel'),
      diagSummary: document.getElementById('diag-summary'),
      diagFilter: document.getElementById('diag-filter'),
      diagList: document.getElementById('diag-list'),
      diagDetail: document.getElementById('diag-detail')
    };

    /* 和弦简化有两处入口：播放条（哪个页面都能改）和制谱页的转换参数。
       同一批 select 同步值，别让两处显示不一样。 */
    this.fitSelects = Array.prototype.slice.call(document.querySelectorAll('select[data-fit]'));

    this.bind();
  }

  /** 把和弦简化的当前档位写回所有下拉。 */
  HandpanPlayer.prototype.syncFitSelect = function (mode) {
    for (let i = 0; i < this.fitSelects.length; i++) {
      if (this.fitSelects[i].value !== mode) this.fitSelects[i].value = mode;
    }
  };

  /* --- 载入 --- */

  HandpanPlayer.prototype.loadNotes = function (rawNotes, meta, preserve) {
    meta = meta || {};
    if (!preserve) {
      this.loadGeneration = (this.loadGeneration || 0) + 1;
      if (this.studio) this.studio.reset();
      // 换成 .score / 粘贴 / 内置曲目时，上一份 MIDI 的声部表不能留着——
      // 否则下拉还在，选一下就会去重建那份 MIDI，把当前谱子顶掉。
      if (meta.source !== 'MIDI') { this.parts = []; this.partChoice = null; this.source = null; }
    }
    this.stop();
    this.raw = rawNotes.slice();
    this.meta = meta;
    this.syncFitSelect(this.fitMode || 'full');

    // 有适配器就走「挑调 + 整组折叠」，没有就退回逐音就近（老行为）
    const fitter = global.HandpanFit;
    const folded = fitter
      ? (this.studio ? this.studio.fold.bind(this.studio) : fitter.adapt)(rawNotes, { simplify: this.fitMode || 'full', active: this.autoFit !== false && !meta.preset,
          regions: this.studio ? this.studio.currentRegions() : [], bpm: meta.bpm })
      : foldNotes(rawNotes, KEY_MIDI);

    this.fitReport = folded.report || null;
    this.notes = folded.notes;
    /* 逐音编辑（屏蔽 / 拖动 / 同键去重）只改展示与播放，不动 raw 与原稿 */
    if (this.studio && this.studio.applyEdits) this.notes = this.studio.applyEdits(this.notes);
    // 只有 MIDI 导入才有「原始事件」可对照；内置/粘贴的 .score 没有源，不造数据
    this.diag = meta.ignored && global.HandpanDiagnose ? global.HandpanDiagnose.build(folded, meta.ignored) : null;
    this.selected = -1;
    this.sheet.selectedNote = null;

    const st = analyze(this.notes);
    this.duration = Math.max(st.duration, analyze(rawNotes).duration);
    this.bpm = meta.bpm || DEFAULT_BPM;
    this.beatSec = 60 / this.bpm;

    this.sheet.setTempo(this.bpm, meta.beatsPerBar || 4);
    this.sheet.setNotes(this.notes);
    this.sheet.draw(0);

    this.title = meta.title || '未命名';
    this.render(st, folded, meta);

    this.judge = null;
    this.followResult = null;
    this.jianpuCache = null;

    this.startScore = 0;
    this.uiT = 0;
    // 换曲子：A/B 段属于上一首，清掉（setFitMode 走同一路径时也清——段落位置可能已不对应）
    this.setLoop(null, null);
    this.syncUI(0);
    this.renderDiag();
    // 简谱面板开着时换了档位（双音/单音）：重排一遍，别让面板里还留着上一版的谱
    if (this.jp && !this.jp.panel.hidden) this.renderJianpu();
    this.onState('loaded');
    if (this.studio) this.studio.refresh();
  };

  /** 换简化档位（full / duet / melody）不重新解析 MIDI，只重排现有音符。 */
  HandpanPlayer.prototype.setFitMode = function (mode) {
    if (this.studio) return this.studio.changeMode(mode);
    // 切档位只重排音符，别把播放位置丢了——练到一半想换个厚度，不该从头再来
    const wasPlaying = this.playing;
    const at = this.scoreTime();
    this.fitMode = mode;
    this.syncFitSelect(mode);
    if (!this.raw || !this.raw.length) return;
    this.loadNotes(this.raw, this.meta);
    const to = Math.min(at, Math.max(0, this.duration - 0.05));
    if (to > 0.05) this.seek(to);
    if (wasPlaying) this.play(to);
  };

  /* 结论行的措辞。独立成纯函数：一是能直接喂假数据测，二是别让 render 变成文案垃圾场。
     规矩：先一句话说能不能弹，再最多两条「会听到什么 + 该怎么办」。
       · 变化音 → 真的会走音，必须说，且没法自动修
       · 小二度 → 只是发闷，给一条可执行建议（切双音）
       · 大二度 / 撞音 → 不显示：前者不算错，后者九音内恒为 0
       · 移调 / 音数 → 属于事实，放上面统计行，不吓人 */
  function judgeFit(report, st, folded) {
    const tips = [];
    let level = 'ok';
    if (report) {
      const total = Math.max(1, report.notes || st.total || 1);
      const offPct = (report.offKey || 0) / total;
      const sourPct = report.chords ? report.minor / report.chords : 0;

      if (offPct >= 0.05 || sourPct >= 0.3) level = 'bad';
      else if (offPct > 0 || sourPct >= 0.1 || st.maxPoly >= 4) level = 'warn';

      if (report.offKey) {
        tips.push(report.offKey + ' 个音九音里没有（带 ♯/♭），只能就近敲，那几处会听着跑调');
      }
      if (report.minor) {
        tips.push('有 ' + report.minor + ' 处两个音同时敲、只差半个音，听着发闷，切成「减到两个音」能去掉大半');
      }
      if (report.clash) {
        tips.push(report.clash + ' 处两个音抢同一个键，已自动丢掉 ' + (report.dropped || 0)
          + ' 个重复触发，减少叠音');
      }
      if (!tips.length && st.maxPoly >= 4) {
        tips.push('最多 ' + st.maxPoly + ' 个音一起按，两只手按不过来，切成「减到两个音」更顺手');
      }
    } else {
      if (folded.outside || folded.accidental) level = 'warn';
      if (folded.outside) tips.push(folded.outside + ' 个音超出九音域，已折到最近的八度');
      if (folded.accidental) tips.push(folded.accidental + ' 个音九音里没有（带 ♯/♭），只能就近敲，会听着跑调');
    }

    const verdict = level === 'ok' ? '这首能弹'
      : level === 'warn' ? '能弹，有点勉强' : '这首不太适合';
    return { level: level, text: tips.length ? verdict + '：' + tips.join('；') : verdict };
  }

  HandpanPlayer.prototype.render = function (st, folded, meta) {
    const d = this.dom;
    d.title.textContent = this.title;

    const report = folded.report;
    const bits = [st.total + ' 个音'];
    if (st.chords) bits.push(st.chords + ' 处同时按' + (st.maxPoly > 2 ? '（最多 ' + st.maxPoly + ' 个音）' : ''));
    bits.push(fmtTime(this.duration));
    bits.push(this.bpm + ' BPM');
    if (report && report.shift) {
      const s = report.shift;
      bits.push('整曲' + (s > 0 ? '升' : '降') + ' ' + Math.abs(s) + ' 个半音');
    }
    if (meta.source) bits.push(meta.source);
    d.stats.textContent = bits.join(' · ');

    /* 底下这行是「给玩家的结论」，不是调试信息。措辞见 judgeFit。 */
    const judged = judgeFit(report, st, folded);
    d.warn.textContent = judged.text;
    d.warn.dataset.level = judged.level;
    d.warn.classList.toggle('is-on', !!report || judged.text !== '这首能弹');
  };

  /* --- 播放 --- */

  /** 真正会发声 / 参与判定的音：屏蔽掉的只留在谱面上，不排进音频。 */
  HandpanPlayer.prototype.audible = function () {
    const out = [];
    for (let i = 0; i < this.notes.length; i++) if (!this.notes[i].muted) out.push(this.notes[i]);
    return out;
  };

  /** 当前播到谱面的第几秒（未播放时就是上次停下的位置）。 */
  HandpanPlayer.prototype.scoreTime = function () {
    if (!this.playing) return this.startScore || 0;
    const ctx = this.audio.ctx;
    return Math.max(0, (ctx.currentTime - this.origin) * this.rate + this.startScore);
  };

  HandpanPlayer.prototype.loop = function () {
    const self = this;
    if (!this.playing) return;

    const ctx = this.audio.ctx;
    const scoreT = this.scoreTime();

    this.sheet.draw(Math.max(0, scoreT));

    // 视觉：谱面判定线到达时才闪（音频早就排好了）。
    // 跟弹时这里只剩「该敲这个键」的提示作用——声音要等玩家自己敲。
    while (this.cueIdx < this.notes.length && this.notes[this.cueIdx].time <= scoreT) {
      const cue = this.notes[this.cueIdx++];
      if (!cue.muted) this.onFlash(cue.midi);   // 屏蔽的音不闪，免得和实际听到的对不上
    }

    if (this.follow && this.judge) this.judge.tick(scoreT);

    if (ctx.currentTime - this.uiT > 0.06) {
      this.uiT = ctx.currentTime;
      this.syncUI(scoreT);
    }

    if (global.HandpanPractice && global.HandpanPractice.shouldWrap(scoreT, this.abLoop)) {
      this.play(this.abLoop.a);
      return;
    }

    if (scoreT > this.duration + 1.4) {
      this.stop();
      return;
    }
    this.raf = requestAnimationFrame(function () { self.loop(); });
  };

  /* 谱面为空时点播放原本是静默 return，首屏还在载入的那几秒会被当成「坏了」。
     借 deck-warn 闪一条提示，2.6 秒后恢复原来的评级文案。 */
  HandpanPlayer.prototype.flashWarn = function (text) {
    const w = this.dom.warn;
    if (!w) return;
    if (!this._warnBackup) {
      this._warnBackup = { text: w.textContent, on: w.classList.contains('is-on'), lv: w.dataset.level || '' };
    }
    w.textContent = text;
    w.dataset.level = 'warn';
    w.classList.add('is-on');
    const self = this;
    clearTimeout(this._warnTimer);
    this._warnTimer = setTimeout(function () {
      const b = self._warnBackup;
      self._warnBackup = null;
      if (!b) return;
      w.textContent = b.text;
      w.dataset.level = b.lv;
      w.classList.toggle('is-on', b.on);
    }, 2600);
  };

  HandpanPlayer.prototype.play = function (from) {
    const self = this;
    if (!this.notes.length) {
      this.flashWarn('曲目还没载入完，稍等一下再点');
      return;
    }
    let start = Math.max(0, from == null ? this.startScore : from);
    // 只有「按播放」（from 省略）才把起点拉回循环段；拖进度/诊断定位尊重用户选的位置
    if (from == null && global.HandpanPractice) start = global.HandpanPractice.startPoint(start, this.abLoop);
    if (start < 0.01) this.clearJudgeMarks();
    const token = ++this.playToken;

    this.audio.resume().then(function () {
      if (token !== self.playToken) return;   // 期间又点了暂停/停止/再次播放
      self.audio.stopAll();
      const ctx = self.audio.ctx;
      self.origin = ctx.currentTime + 0.16;
      self.startScore = start;
      self.playing = true;

      // 找第一个还没过的音，视觉 cue 从这儿开始
      self.cueIdx = 0;
      while (self.cueIdx < self.notes.length && self.notes[self.cueIdx].time < start - 0.01) self.cueIdx++;

      if (self.follow) {
        if (!self.judge && global.HandpanJudge) self.judge = new global.HandpanJudge(self.audible());
        if (self.judge && start > 0.01) self.judge.skipUntil(start);
      } else {
        self.audio.scheduleScore(self.audible(), {from: start, origin: self.origin, rate: self.rate});
      }

      self.dom.play.classList.add('is-playing');
      self.dom.play.setAttribute('aria-label', '暂停');
      self.onState('playing');
      self.syncFollow();
      cancelAnimationFrame(self.raf);
      self.loop();
    });
  };

  HandpanPlayer.prototype.pause = function () {
    this.playToken++;
    if (!this.playing) return;
    const scoreT = this.scoreTime();
    this.playing = false;
    cancelAnimationFrame(this.raf);
    this.audio.stopAll();
    this.startScore = scoreT;
    this.sheet.draw(scoreT);
    this.syncUI(scoreT);
    this.dom.play.classList.remove('is-playing');
    this.dom.play.setAttribute('aria-label', '播放');
    this.onState('paused');
  };

  HandpanPlayer.prototype.stop = function () {
    const wasPlaying = this.playing;
    this.playToken++;
    this.playing = false;
    cancelAnimationFrame(this.raf);
    if (this.audio.ctx) this.audio.stopAll();
    // 成绩留着（练到一半按停，也该能看到刚才做得怎么样），
    // 但谱面上的命中/漏掉颜色要擦掉：停止就是回到开头，颜色留着像没复位。
    // 想复盘哪几处漏了，就别按停止，直接暂停——pause 不动颜色。
    if (this.judge) this.followResult = this.judge.result();
    this.judge = null;
    for (let i = 0; i < this.notes.length; i++) this.notes[i].judge = '';
    this.startScore = 0;
    this.cueIdx = 0;
    if (this.notes.length) this.sheet.draw(0);
    else this.sheet.drawIdle();
    this.syncUI(0);
    this.dom.play.classList.remove('is-playing');
    this.dom.play.setAttribute('aria-label', '播放');
    if (wasPlaying) this.onState('stopped');
  };

  /** 擦掉谱面上的判定颜色（note.judge 由 judge.js 写入） */
  HandpanPlayer.prototype.clearJudgeMarks = function () {
    for (let i = 0; i < this.notes.length; i++) this.notes[i].judge = '';
    this.followResult = null;
  };

  /* --- 跟弹 --- */

  HandpanPlayer.prototype.setFollow = function (on) {
    const next = !!on;
    if (next === this.follow) return;
    const at = this.playing ? this.scoreTime() : this.startScore;
    this.follow = next;
    this.judge = null;
    this.followResult = null;
    this.clearJudgeMarks();

    const btn = this.dom.follow;
    if (btn) {
      btn.classList.toggle('is-on', next);
      btn.setAttribute('aria-pressed', String(next));
    }
    try { localStorage.setItem(FOLLOW_STORE, next ? '1' : '0'); } catch (e) { /* 隐私模式 */ }

    // 换开关必须重排程：开着跟弹时，音一个都不能预先塞进 WebAudio
    if (this.playing) this.play(at);
    else if (this.notes.length) this.sheet.draw(at);
    // play() 里面还要等音频解锁（微任务），统计条先按开关状态收/放，别等下一帧
    this.syncFollow();
  };

  /**
   * 玩家敲了一下（不管是从盘面、键盘还是触摸）。返回 'hit' / 'wrong' / ''。
   * 判定用「谱面时间」，不是 AudioContext 时间——两者相差一个 0.16s 的起播余量。
   */
  HandpanPlayer.prototype.noteStruck = function (midi) {
    if (!this.follow || !this.playing || !this.judge) return '';
    const res = this.judge.strike(midi, this.scoreTime());
    this.syncFollow();
    return res;
  };

  HandpanPlayer.prototype.syncFollow = function () {
    const el = this.dom.followStats;
    if (!el) return;
    if (!this.follow) { el.hidden = true; return; }

    const r = this.judge ? this.judge.result() : this.followResult;
    if (!r) { el.hidden = true; return; }

    el.hidden = false;
    const bits = ['命中 ' + r.hit + ' / ' + r.total];
    if (r.miss) bits.push('漏 ' + r.miss);
    if (r.extra) bits.push('多敲 ' + r.extra);
    bits.push(r.percent + '%');
    el.textContent = bits.join(' · ');
    // 只提示不惩罚：颜色浅一点，别像考试不及格
    el.classList.toggle('is-bad', r.judged >= 8 && r.percent < 70);
  };

  HandpanPlayer.prototype.toggle = function () {
    if (this.playing) this.pause();
    else this.play();
  };

  HandpanPlayer.prototype.seek = function (t) {
    const to = Math.max(0, Math.min(this.duration, t));
    // 跳转之后，跳过去的那一段不该算「漏」：judge 重建，play 里会 skipUntil
    this.judge = null;
    this.clearJudgeMarks();
    if (this.playing) this.play(to);
    else {
      this.startScore = to;
      this.sheet.draw(to);
      this.syncUI(to);
    }
  };

  HandpanPlayer.prototype.syncUI = function (scoreT) {
    const d = this.dom;
    const dur = this.duration || 1;
    const pct = Math.max(0, Math.min(100, (scoreT / dur) * 100));
    d.fill.style.width = pct.toFixed(2) + '%';
    d.track.setAttribute('aria-valuenow', Math.round(pct));
    let label = fmtTime(scoreT) + ' / ' + fmtTime(this.duration);
    if (this.rate !== 1) label += '（' + this.rate + '× 约 ' + fmtTime(this.duration / this.rate) + '）';
    d.time.textContent = label;
    d.time.title = '谱面时长 = 最后一个音的起音 + 时值（按 1× 计，不含余响）；倍速只改变实际用时';
    d.track.setAttribute('aria-valuetext', fmtTime(scoreT) + ' / ' + fmtTime(this.duration));
    this.syncFollow();
  };

  /* --- 导入 --- */

  /* meta 可选：曲库里的曲目要带上传者当来源，导入的文件没有 */
  HandpanPlayer.prototype.fromMidi = function (buffer, filename, meta) {
    const m = global.HandpanMidi.parse(buffer);
    if (!m.notes.length) throw new Error('这个 MIDI 里没有音符');
    if (m.notes.length > 20000) throw new Error('音符超过 20000 个，请分段导入');
    /* 多轨 MIDI 先认清声部：乐队版流行曲里伴奏常占九成音数，
       整份折到九音就是「同几个键反复敲」，抽稀只会把伴奏变稀而不是变清楚。
       挑一条最像旋律的默认用，界面上还能换（见 parts.js）。 */
    this.parts = global.HandpanParts ? global.HandpanParts.group(m.notes, m.trackNames) : [];
    this.partChoice = this.parts.length > 1 ? 'auto' : 'all';
    this.source = { m: m, filename: filename, meta: meta };
    this.renderSource();
    return m;
  };

  /** 这份 MIDI 是不是「已经编配好的九音成品」。
   *  rocomusic 那类站点的下载件就是这种：音高全落在九音上（本来就是人挑过的键位），
   *  时值只有两种（八分 / 十六分，纯粹给播放器一个点击长度），力度整份一个值。
   *  这种再跑一遍编配只会把人家挑好的音又抽掉。三个条件同时满足才认，避免把
   *  「恰好只用一个八度 C 大调」的真人演奏误判（演奏的时值/力度不会这么整齐）。 */
  function looksPreset(notes) {
    if (!notes.length) return false;
    const durs = new Set(), vels = new Set();
    let inKey = 0;
    for (let i = 0; i < notes.length; i++) {
      const n = notes[i];
      if (KEY_MIDI.indexOf(Math.round(n.midi)) >= 0) inKey++;
      durs.add(Math.round(n.dur * 50));
      vels.add(Math.round((n.vel == null ? .8 : n.vel) * 20));
    }
    return inKey >= notes.length * 0.995 && durs.size <= 3 && vels.size <= 3;
  }

  /** 用当前 source + 声部选择重建谱面（换声部、重勾「导入时整理」都走这里） */
  HandpanPlayer.prototype.renderSource = function () {
    const src = this.source;
    if (!src) return;
    const m = src.m;
    const meta = src.meta || {};
    const title = (src.filename || '导入的 MIDI').replace(/\.(mid|midi)$/i, '');
    // 曲库条目可以在 picks.json 里自带 fit（每首的默认编配档）；没写才落到智能编配。
    // 这里必须放在 loadNotes 之前——loadNotes 会用当前 fitMode 算谱面。
    if (meta.fit) this.fitMode = meta.fit;
    else if (global.HandpanArrange) this.fitMode = 'auto';

    let base = m.notes;
    const chosenKey = this.partChoice === 'auto'
      ? (global.HandpanParts ? global.HandpanParts.auto(this.parts) : null) : this.partChoice;
    const part = (chosenKey && chosenKey !== 'all')
      ? this.parts.filter(p => p.key === chosenKey)[0] || null : null;
    if (global.HandpanParts && this.parts.length > 1 && this.partChoice) {
      base = global.HandpanParts.pick(m.notes, this.partChoice);
    }

    /* 转录谱先整理再编配（见 tidy.js）：对齐 1/16 拍、去掉低于 A2 的音。
       转录出来的起音带 ±50ms 抖动，对齐后同键碎音会并成一个，听感明显更齐；
       钢琴左手写到 C2/G2 的那些音折叠后只会在 A2 上反复「嗡嗡」，直接丢掉。
       开关是 player.tidyOn（页面上的「导入时整理」勾选框），默认开。 */
    let notes = base, tidy = null;
    if (global.HandpanTidy && this.tidyOn !== false) {
      const t = global.HandpanTidy.tidy(base, { bpm: m.bpm, quantize: this.tidyQuantize || 'sixteenth' });
      if (t.notes.length) { notes = t.notes; tidy = { from: t.from, to: t.to, dropped: t.dropped, moved: t.moved, step: t.step }; }
    }
    this.loadNotes(notes, Object.assign({ title: title, bpm: m.bpm, source: 'MIDI', ignored: m.ignored, drumsSkipped: true },
      tidy ? { tidy: tidy } : null,
      looksPreset(notes) ? { preset: true } : null,
      part ? { part: { key: part.key, label: part.label, n: part.n } } : null,
      meta || {}));
  };

  /** 简谱文本（中性记法）→ 音符。曲库和手贴都走这里。
   *  和 MIDI 的区别：简谱天生是单声部旋律，没有伴奏要挑，也就不需要 parts/tidy；
   *  时值本来就落在拍上，直接交给编配折叠成九音。 */
  HandpanPlayer.prototype.fromJianpu = function (text, title, meta) {
    const P = global.HandpanJpText;
    if (!P) throw new Error('缺少 jptext.js');
    meta = meta || {};
    const r = P.parse(text, { bpm: meta.bpm, tonic: meta.tonic });
    if (!r.notes.length) throw new Error('这段简谱里没有能用的音符');
    if (r.notes.length > P.MAX_NOTES) throw new Error('音符超过 ' + P.MAX_NOTES + ' 个，请分段载入');
    this.loadNotes(r.notes, {
      title: title || meta.title || '导入的简谱',
      bpm: r.bpm,
      source: '简谱',
      credit: meta.credit || '',
      jianpu: { bars: r.bars, ties: r.ties, spoken: r.spoken, skipped: r.skipped, tonic: r.tonic, trimLead: r.trimmed }
    });
    return r;
  };

  /** 换声部：整份重排（逐音编辑是按 sourceId 记的，换声部后对不上，必须清掉） */
  HandpanPlayer.prototype.setPart = function (choice) {
    this.partChoice = choice || 'all';
    this.renderSource();
  };


  HandpanPlayer.prototype.fromFile = function (file) {
    const self = this;
    if (this.studio) return this.studio.importFile(file);
    const isJson = /\.json$/i.test(file.name);
    file.arrayBuffer().then(function (buf) {
      if (isJson) {
        const txt = new TextDecoder('utf-8').decode(buf);
        const data = JSON.parse(txt);
        const list = Array.isArray(data) ? data : (data.notes || []);
        self.loadNotes(list, { title: (data.title || file.name.replace(/\.json$/i, '')), bpm: data.bpm || DEFAULT_BPM, source: 'JSON' });
      } else {
        self.fromMidi(buf, file.name);
      }
    }).catch(function (err) {
      console.error(err);
      self.dom.warn.textContent = '导入失败：' + err.message;
      self.dom.warn.classList.add('is-on');
    });
  };

  /* --- 文本：粘贴导入 / 导出 ---
     手机 WebView 里 <input type="file"> 不一定弹选择器，粘贴是唯一稳的路。
     三种都认：HP2 分享串（现在的格式）、HP1 串（别人发来的旧串）、简谱文本。 */

  HandpanPlayer.prototype.loadText = function (text) {
    const io = global.HandpanIO;
    if (!io) return Promise.reject(new Error('缺少 io.js'));

    const kind = io.detect(text);
    if (!kind) return Promise.reject(new Error('粘贴框是空的'));

    if (kind === 'hp1' || kind === 'hp2') {
      const read = kind === 'hp1' ? io.fromHp1(text) : io.fromHp2(text);
      return read.then(function (got) {
        if (!got.notes.length) throw new Error('这段串里没有音符');
        this.loadNotes(got.notes, {
          title: got.title || '粘贴的谱',
          bpm: got.bpm,
          credit: got.credit,
          source: kind === 'hp1' ? 'HP1' : 'HP2'
        });
        return { kind: kind, count: got.notes.length, title: got.title, bpm: got.bpm };
      }.bind(this));
    }

    let parsed;
    try {
      parsed = io.parseScore(text);
    } catch (err) {
      return Promise.reject(err);
    }
    if (!parsed.notes.length) return Promise.reject(new Error('没找到能用的音符行'));
    this.loadNotes(parsed.notes, {
      title: parsed.title || '粘贴的谱',
      bpm: parsed.bpm,
      source: '文本'
    });
    return Promise.resolve({
      kind: kind, count: parsed.notes.length, title: parsed.title,
      bpm: parsed.bpm
    });
  };

  /** 导出当前**折好之后**的音符——那才是这九个键弹得出来的谱。
   *  kind: 'score' → 简谱文本；'hp2' → 分享串（唯一对外格式）。
   *  不再产出 HP1：网页、工具箱、抓包工具箱、手碟 APP 统一收 HP2，
   *  HP1 只在读取端留着（别人发来的旧串要能打开）。 */
  /** 导出时附带的注释行：来源、处理参数、用户填写的作者/许可（只写事实，不推断版权）。 */
  HandpanPlayer.prototype.exportLines = function () {
    const lines = [];
    const r = this.fitReport;
    lines.push('来源: ' + (this.meta.source || '未知'));
    if (r) {
      const simp = { full: '原样', duet: '减到两个音', melody: '只留旋律' }[r.simplified] || r.simplified;
      lines.push('处理: 移调 ' + (r.shift > 0 ? '+' : '') + r.shift + ' 半音 · 简化 ' + simp
        + (this.meta.drumsSkipped ? ' · 已跳过鼓通道' : ''));
    }
    const get = function (id) {
      const el = document.getElementById(id);
      return el ? el.value.trim() : '';
    };
    const author = get('io-author');
    const license = get('io-license');
    if (author) lines.push('制谱/作者（用户填写）: ' + author);
    if (license) lines.push('许可（用户填写）: ' + license);
    return lines;
  };

  HandpanPlayer.prototype.exportText = function (kind) {
    const io = global.HandpanIO;
    if (!io) return Promise.reject(new Error('缺少 io.js'));
    if (!this.notes.length) return Promise.reject(new Error('还没有载入曲谱'));

    const meta = { title: this.title, bpm: this.bpm, credit: this.meta.credit || '', lines: this.exportLines() };
    // 导出的是「真正会响的音」：被屏蔽的音不写进 .score / HP2，否则等于没屏蔽
    const notes = this.audible();
    if (kind === 'hp2') return Promise.resolve(io.toHp2(notes, meta));
    return Promise.resolve(io.formatScore(notes, meta));
  };

  /* --- 导入 / 导出面板 --- */

  HandpanPlayer.prototype.bindIO = function () {
    const self = this;
    const panel = document.getElementById('io-panel');
    if (!panel) return;

    const io = {
      panel: panel,
      file: document.getElementById('io-file'),
      text: document.getElementById('io-text'),
      load: document.getElementById('io-load'),
      msg: document.getElementById('io-msg'),
      cur: document.getElementById('io-cur'),
      outScore: document.getElementById('io-out-score'),
      outHp2: document.getElementById('io-out-hp2'),
      out: document.getElementById('io-out'),
      acts: document.getElementById('io-acts'),
      copy: document.getElementById('io-copy'),
      save: document.getElementById('io-save'),
      len: document.getElementById('io-len'),
      close: document.getElementById('io-close')
    };
    this.io = io;
    this.ioKind = 'score';

    // 制谱页里导入/导出是常驻区块（data-inline），不是弹窗：没有关闭按钮，Esc 也不收起它。
    io.inline = panel.dataset.inline === '1';
    io.file.addEventListener('click', function () { self.dom.file.click(); });
    if (io.close) io.close.addEventListener('click', function () { self.closeIO(); });
    panel.addEventListener('click', function (e) {
      if (e.target === panel) self.closeIO();   // 点遮罩关闭
    });

    io.load.addEventListener('click', function () { self.submitText(); });
    io.outScore.addEventListener('click', function () { self.doExport('score'); });
    if (io.outHp2) io.outHp2.addEventListener('click', function () { self.doExport('hp2'); });
    io.copy.addEventListener('click', function () { self.copyOut(); });
    io.save.addEventListener('click', function () { self.saveOut(); });

    document.addEventListener('keydown', function (e) {
      if (panel.hidden) return;
      if (io.inline && !panel.contains(e.target)) return;
      if (e.key === 'Escape') { if (!io.inline) self.closeIO(); return; }
      // Ctrl / Cmd + Enter 直接载入，手上还拿着手机时不用去够按钮
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
        e.preventDefault();
        self.submitText();
      }
    });
  };

  HandpanPlayer.prototype.openIO = function () {
    const io = this.io;
    if (!io) return;
    this.setIOMsg('', false);
    io.cur.textContent = this.notes.length
      ? ' · ' + this.title + ' · ' + this.notes.length + ' 音'
      : '';
    if (!this.notes.length) { io.out.hidden = true; io.acts.hidden = true; }
    io.panel.hidden = false;
    if (io.inline) return;   // 常驻区块：只刷新「当前曲」信息，不加遮罩
    document.documentElement.classList.add('io-open');
  };

  HandpanPlayer.prototype.closeIO = function () {
    if (!this.io || this.io.inline) return;
    this.io.panel.hidden = true;
    document.documentElement.classList.remove('io-open');
  };

  HandpanPlayer.prototype.setIOMsg = function (text, bad) {
    const m = this.io && this.io.msg;
    if (!m) return;
    m.textContent = text || '';
    m.classList.toggle('is-bad', !!bad);
  };

  HandpanPlayer.prototype.submitText = function () {
    const self = this;
    const io = this.io;
    if (!io.text.value.trim()) { this.setIOMsg('先把谱子粘进来', true); return; }

    this.setIOMsg('解析中…', false);
    this.loadText(io.text.value).then(function (r) {
      const bits = [r.count + ' 音', r.bpm + ' BPM'];
      if (r.kind === 'hp1' || r.kind === 'hp2') bits.unshift(r.kind.toUpperCase() + ' 压缩串');
      self.setIOMsg(bits.join(' · '), false);
      io.text.value = '';
      io.cur.textContent = ' · ' + self.title + ' · ' + self.notes.length + ' 音';
      setTimeout(function () { self.closeIO(); }, 520);
    }).catch(function (err) {
      self.setIOMsg(err.message, true);
    });
  };

  HandpanPlayer.prototype.doExport = function (kind) {
    const self = this;
    this.exportText(kind).then(function (text) {
      const io = self.io;
      io.out.hidden = false;
      io.acts.hidden = false;
      io.out.value = text;
      io.len.textContent = text.length + ' 字符';
      self.ioKind = kind;
      self.setIOMsg('', false);
      io.out.scrollTop = 0;
    }).catch(function (err) {
      self.setIOMsg(err.message, true);
    });
  };

  /** WebView 里 navigator.clipboard 时好时坏，所以留 execCommand 兜底。 */
  HandpanPlayer.prototype.copyOut = function () {
    const self = this;
    const io = this.io;
    const text = io.out.value;
    if (!text) return;

    const legacy = function () {
      let ok = false;
      try {
        io.out.removeAttribute('readonly');
        io.out.select();
        io.out.setSelectionRange(0, text.length);
        ok = document.execCommand('copy');
      } catch (e) { ok = false; }
      io.out.setAttribute('readonly', '');
      return ok;
    };
    const done = function (ok) {
      self.setIOMsg(ok ? '已复制' : '复制不了，长按框里全选再复制', !ok);
    };

    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { done(true); },
        function () { done(legacy()); });
    } else {
      done(legacy());
    }
  };

  HandpanPlayer.prototype.saveOut = function () {
    const text = this.io.out.value;
    if (!text) return;
    const base = (this.title || 'handpan').replace(/[\\/:*?"<>|\s]+/g, '_').slice(0, 60);
    const ext = this.ioKind === 'hp2' ? '.hp2.txt' : '.score';
    const name = base + ext;
    const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 5000);
    this.setIOMsg('已存成 ' + name, false);
  };

  /* --- 简谱面板 ---
     排版在 jianpu.js，导出在 export.js，这里只负责「什么时候画、画几页」。
     一页一张 canvas：屏幕上一列排开，打印时正好一张一页（@media print 里分页）。 */

  HandpanPlayer.prototype.bindJianpu = function () {
    const self = this;
    const panel = document.getElementById('jp-panel');
    if (!panel) return;

    const el = {
      panel: panel,
      body: document.getElementById('jp-body'),
      info: document.getElementById('jp-info'),
      png: document.getElementById('jp-png'),
      svg: document.getElementById('jp-svg'),
      print: document.getElementById('jp-print'),
      close: document.getElementById('jp-close')
    };
    this.jp = el;
    this.jpPages = [];

    el.close.addEventListener('click', function () { self.closeJianpu(); });
    panel.addEventListener('click', function (e) {
      if (e.target === panel) self.closeJianpu();
    });
    el.png.addEventListener('click', function () { self.exportJianpu('png'); });
    el.svg.addEventListener('click', function () { self.exportJianpu('svg'); });
    el.print.addEventListener('click', function () {
      if (!self.jpPages.length) return;
      // 打印前把面板滚到顶，否则 Chrome 只打可视区
      el.body.scrollTop = 0;
      window.print();
    });

    document.addEventListener('keydown', function (e) {
      if (panel.hidden) return;
      if (e.key === 'Escape') self.closeJianpu();
    });

    const btn = document.getElementById('btn-jianpu');
    if (btn) btn.addEventListener('click', function () { self.openJianpu(); });
  };

  HandpanPlayer.prototype.openJianpu = function () {
    const el = this.jp;
    if (!el) return;
    el.panel.hidden = false;
    if (!this.notes.length) {
      el.body.textContent = '';
      const tip = document.createElement('p');
      tip.className = 'jp-empty';
      tip.textContent = '还没有曲谱。先用「导入导出」选一个 MIDI，或者从曲库挑一首。';
      el.body.appendChild(tip);
      el.info.textContent = '';
      return;
    }
    this.renderJianpu();
  };

  HandpanPlayer.prototype.closeJianpu = function () {
    if (!this.jp) return;
    this.jp.panel.hidden = true;
  };

  HandpanPlayer.prototype.renderJianpu = function () {
    const J = global.HandpanJianpu;
    const el = this.jp;
    const self = this;
    if (!J || !el) return;

    /* 时值按「到下一个音的间隔」算，所以同一份 notes 只排一次；
       换档位（双音/单音）会重新 loadNotes，缓存跟着 this.notes 一起换。 */
    if (!this.jianpuCache) {
      this.jianpuCache = J.build(this.notes, {
        bpm: this.bpm,
        beatsPerBar: this.meta.beatsPerBar || 4
      });
    }
    const score = this.jianpuCache;
    const budget = J.PAGE_H - 44 * 2 - J.HEAD_H - J.FOOT_H;
    const pages = J.paginate(score, budget);

    el.body.textContent = '';
    this.jpPages = [];

    // 页数多的时候屏幕用 1 倍（内存），少的时候 2 倍（清晰）
    const screenScale = pages.length > 4 ? 1 : 2;
    const X = global.HandpanExport;

    pages.forEach(function (lines, i) {
      const page = J.pageOps(score, lines, i, pages.length, {
        title: self.title,
        footer: '生成于 ' + (X ? X.stamp() : '')
      });
      const canvas = document.createElement('canvas');
      J.paint(canvas, page, screenScale);
      el.body.appendChild(canvas);
      self.jpPages.push({ page: page, canvas: canvas, svg: J.toSVG(page) });
    });

    el.info.textContent = [
      score.totalNotes + ' 个音',
      score.bars + ' 小节',
      score.lines.length + ' 行',
      pages.length + ' 页',
      score.beatsPerBar + ' 拍/小节 · ' + score.barsPerLine + ' 小节/行'
    ].join(' · ');
  };

  HandpanPlayer.prototype.exportJianpu = function (kind) {
    const X = global.HandpanExport;
    const J = global.HandpanJianpu;
    const el = this.jp;
    if (!X || !J || !el || !this.jpPages.length) return;

    const self = this;
    const pages = this.jpPages.map(function (p) { return p.page; });

    if (kind === 'png') {
      el.info.textContent = '正在导出 PNG…';
      X.exportPNG(pages, this.title, { render: J.paint, scale: 2 }).then(function (r) {
        el.info.textContent = '已存 ' + r.name + ' · ' + Math.round(r.size / 1024) + ' KB · '
          + r.pages + ' 页 · ' + r.scale + ' 倍';
      }).catch(function (err) {
        el.info.textContent = '导出失败：' + err.message;
      });
      return;
    }

    const r = X.exportSVG(this.jpPages.map(function (p) {
      return { svg: p.svg, width: p.page.width, height: p.page.height };
    }), self.title);
    el.info.textContent = '已存 ' + r.name + ' · ' + Math.round(r.size / 1024) + ' KB · ' + r.pages + ' 页';
  };

  /* --- 事件 --- */

  /* --- A/B 段 --- */

  HandpanPlayer.prototype.setLoop = function (a, b) {
    this.abA = a;
    this.abB = b;
    const P = global.HandpanPractice;
    this.abLoop = P ? P.normalizeLoop(a, b, this.duration) : null;
    this.sheet.loop = this.abLoop;
    const d = this.dom;
    if (d.abInfo) {
      if (this.abLoop) d.abInfo.textContent = '循环 ' + P.fmtPrecise(this.abLoop.a) + '–' + P.fmtPrecise(this.abLoop.b);
      else if (a != null && b == null) d.abInfo.textContent = 'A ' + P.fmtPrecise(a) + '，再设 B';
      else if (a != null && b != null) d.abInfo.textContent = '段太短（至少 ' + P.MIN_LOOP + ' 秒）';
      else d.abInfo.textContent = '';
    }
    if (d.abA) d.abA.setAttribute('aria-pressed', String(a != null));
    if (d.abB) d.abB.setAttribute('aria-pressed', String(!!this.abLoop));
    if (this.notes.length && !this.playing) this.sheet.draw(this.startScore);
  };

  HandpanPlayer.prototype.markA = function () {
    const t = this.scoreTime();
    // 先设 B 再设 A 也行：保留已有 B
    this.setLoop(t, this.abB != null && this.abB > t ? this.abB : null);
  };

  HandpanPlayer.prototype.markB = function () {
    const t = this.scoreTime();
    if (this.abA == null) this.setLoop(0, t);
    else this.setLoop(this.abA, t);
  };

  HandpanPlayer.prototype.setZoom = function (sec) {
    this.sheet.window = sec;
    this.sheet.draw(this.playing ? this.scoreTime() : this.startScore);
  };

  /* --- 转换诊断 --- */

  HandpanPlayer.prototype.renderDiag = function () {
    const d = this.dom;
    if (!d.diagPanel) return;
    const diag = this.diag;
    d.diagList.textContent = '';
    d.diagDetail.textContent = '';
    if (!diag) {
      d.diagSummary.textContent = this.notes.length
        ? '当前曲谱来源是「' + (this.meta.source || '文本谱') + '」，没有导入 MIDI 的原始事件，无法做源对照。导入一个 MIDI 文件后这里会列出每个音的转换情况。'
        : '还没有载入曲谱。';
      d.diagFilter.disabled = true;
      return;
    }
    d.diagFilter.disabled = false;
    const c = diag.counts;
    const ig = diag.ignored || {};
    const lines = [
      '输入 ' + diag.inputNotes + ' 个音 → 输出 ' + diag.keptNotes + ' 个；整曲' + (diag.shift ? (diag.shift > 0 ? '升 ' : '降 ') + Math.abs(diag.shift) + ' 个半音' : '未移调'),
      '目标残留：变化音近似 ' + c.approx + '，同键冲突 ' + c.clash,
      '转换改写：八度改写 ' + c.octave + '（其中原音在 A2–E4 之外的输入音共 ' + diag.outRangeInput + '），简化删去 ' + c.thinned + '，同刻合并 ' + c.merged,
      '已忽略（不算丢音）：鼓通道音 ' + (ig.drumNoteOn || 0) + '，无对应开头的松开 ' + (ig.orphanOff || 0) + '；另有 ' + (ig.closedAtTrackEnd || 0) + ' 个音到轨尾未松开，已在轨尾收尾（仍保留）'
    ];
    d.diagSummary.textContent = lines.join('\n');
    const want = d.diagFilter.value || 'target';
    const P = global.HandpanPractice;
    const list = diag.issues.filter(function (it) {
      return want === 'all' || it.side === want || it.kind === want;
    });
    const MAX = 400;
    const frag = document.createDocumentFragment();
    list.slice(0, MAX).forEach(function (it) {
      const li = document.createElement('li');
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'diag-item diag-' + it.side;
      btn.dataset.time = String(it.time);
      btn.dataset.out = String(it.out);
      btn.dataset.detail = it.label + ' · ' + P.fmtPrecise(it.time) + ' · 第 ' + (it.group + 1) + ' 组 · ' + it.detail;
      btn.textContent = P.fmtPrecise(it.time) + '  ' + it.label + '  ' + it.detail;
      li.appendChild(btn);
      frag.appendChild(li);
    });
    d.diagList.appendChild(frag);
    if (list.length > MAX) {
      const li = document.createElement('li');
      li.className = 'diag-more';
      li.textContent = '还有 ' + (list.length - MAX) + ' 条未列出（筛选可缩小范围）';
      d.diagList.appendChild(li);
    }
    if (!list.length) d.diagDetail.textContent = '这一类没有条目。';
  };

  /** 定位到某个时刻（谱面时间），可选高亮一个输出音。 */
  HandpanPlayer.prototype.locate = function (t, outIndex) {
    this.selected = outIndex == null ? -1 : outIndex;
    this.sheet.selectedNote = this.selected >= 0 ? this.notes[this.selected] || null : null;
    // 留 0.4 s 提前量，听得到它前面一点
    this.seek(Math.max(0, t - 0.4));
  };

  HandpanPlayer.prototype.bindPractice = function () {
    const self = this;
    const d = this.dom;
    const P = global.HandpanPractice;
    if (d.zoom) {
      d.zoom.addEventListener('change', function () { self.setZoom(parseFloat(d.zoom.value) || 5); });
    }
    if (d.abA) d.abA.addEventListener('click', function () { self.markA(); });
    if (d.abB) d.abB.addEventListener('click', function () { self.markB(); });
    if (d.abClear) d.abClear.addEventListener('click', function () { self.setLoop(null, null); });

    if (d.diagBtn && d.diagPanel) {
      d.diagBtn.addEventListener('click', function () {
        const open = d.diagPanel.hidden;
        d.diagPanel.hidden = !open;
        d.diagBtn.setAttribute('aria-expanded', String(open));
        if (open) self.renderDiag();
      });
      d.diagFilter.addEventListener('change', function () { self.renderDiag(); });
      d.diagList.addEventListener('click', function (e) {
        const btn = e.target.closest && e.target.closest('.diag-item');
        if (!btn) return;
        const prev = d.diagList.querySelector('.is-sel');
        if (prev) prev.classList.remove('is-sel');
        btn.classList.add('is-sel');
        d.diagDetail.textContent = btn.dataset.detail;
        const out = parseInt(btn.dataset.out, 10);
        self.locate(parseFloat(btn.dataset.time), out >= 0 ? out : null);
      });
    }

    // 练习快捷键（输入框/下拉框里不触发；九个击打键 T Y U F G H J K B 不占用）
    document.addEventListener('keydown', function (e) {
      if (e.defaultPrevented || e.isComposing || e.metaKey || e.ctrlKey || e.altKey) return;
      const tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'select' || tag === 'textarea') return;
      if (!self.notes.length) return;
      const now = self.playing ? self.scoreTime() : self.startScore;
      let handled = true;
      switch (e.key) {
        case 'ArrowRight': {
          const to = e.shiftKey ? now + 5 : P.stepOnset(self.notes, now, 1);
          if (to != null) self.seek(to);
          break;
        }
        case 'ArrowLeft': {
          const to = e.shiftKey ? now - 5 : P.stepOnset(self.notes, now, -1);
          self.seek(to == null ? 0 : to);
          break;
        }
        case 'Home': self.seek(self.abLoop ? self.abLoop.a : 0); break;
        case 'End': self.seek(self.duration); break;
        case '[': self.markA(); break;
        case ']': self.markB(); break;
        case '\\': self.setLoop(null, null); break;
        default: handled = false;
      }
      if (handled) e.preventDefault();
    });
  };

  HandpanPlayer.prototype.bind = function () {
    const self = this;
    const d = this.dom;

    d.play.addEventListener('click', function () { self.toggle(); });
    d.stop.addEventListener('click', function () { self.stop(); });

    d.speed.addEventListener('change', function () {
      const v = parseFloat(d.speed.value) || 1;
      const keep = self.playing
        ? (self.audio.ctx.currentTime - self.origin) * self.rate + self.startScore
        : self.startScore;
      self.rate = v;
      if (self.playing) self.play(keep);
      else self.seek(keep);
    });

    if (d.fit) {
      this.fitSelects.forEach(function (sel) {
        sel.addEventListener('change', function () { self.setFitMode(sel.value); });
      });
    }

    if (d.follow) {
      d.follow.addEventListener('click', function () { self.setFollow(!self.follow); });
    }

    if (d.importBtn) d.importBtn.addEventListener('click', function () { self.openIO(); });
    // 工具箱那份页面没有文件选择器（只收粘贴文本），这里必须判空
    if (d.file) {
      d.file.addEventListener('change', function () {
        if (d.file.files && d.file.files[0]) self.fromFile(d.file.files[0]);
        d.file.value = '';
        self.closeIO();
      });
    }

    // 进度条：点击 / 拖动
    let dragging = false;
    const seekAt = function (e) {
      const r = d.track.getBoundingClientRect();
      const p = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
      self.seek(p * self.duration);
    };
    d.track.addEventListener('pointerdown', function (e) {
      dragging = true;
      d.track.setPointerCapture(e.pointerId);
      seekAt(e);
      if (e.pointerType !== 'touch') e.preventDefault();
    });
    d.track.addEventListener('pointermove', function (e) { if (dragging) seekAt(e); });
    d.track.addEventListener('pointerup', function (e) {
      dragging = false;
      try { d.track.releasePointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    });
    d.track.addEventListener('pointercancel', function () { dragging = false; });
    d.track.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowLeft') { self.seek(self.startScore - 3); e.preventDefault(); }
      if (e.key === 'ArrowRight') { self.seek(self.startScore + 3); e.preventDefault(); }
      if (e.key === ' ') { self.toggle(); e.preventDefault(); }
    });

    // 拖拽导入：整个页面都能接
    const overlay = document.getElementById('drop-veil');
    let dragDepth = 0;
    window.addEventListener('dragenter', function (e) {
      if (!e.dataTransfer || Array.prototype.indexOf.call(e.dataTransfer.types || [], 'Files') < 0) return;
      dragDepth++;
      if (overlay) overlay.classList.add('is-on');
    });
    window.addEventListener('dragover', function (e) {
      if (e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], 'Files') >= 0) e.preventDefault();
    });
    window.addEventListener('dragleave', function () {
      dragDepth = Math.max(0, dragDepth - 1);
      if (!dragDepth && overlay) overlay.classList.remove('is-on');
    });
    window.addEventListener('drop', function (e) {
      if (!e.dataTransfer || !e.dataTransfer.files || !e.dataTransfer.files.length) return;
      e.preventDefault();
      dragDepth = 0;
      if (overlay) overlay.classList.remove('is-on');
      self.fromFile(e.dataTransfer.files[0]);
    });

    // 空格键播放 / 暂停（输入框里不算）
    document.addEventListener('keydown', function (e) {
      if (e.key !== ' ' || e.repeat) return;
      const tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'select' || tag === 'textarea') return;
      if (e.target.classList && e.target.classList.contains('ply-track')) return;
      e.preventDefault();
      self.toggle();
    });

    // 窗口尺寸变化：谱面重算像素密度
    const ro = new ResizeObserver(function () {
      self.sheet.resize();
      self.sheet.draw(self.startScore);
    });
    ro.observe(document.getElementById('sheet'));

    this.bindIO();
    this.bindJianpu();
    this.bindPractice();

    // 跟弹开关记在本地：练到一半刷新页面，不用每次重新打开
    let savedFollow = false;
    try { savedFollow = localStorage.getItem(FOLLOW_STORE) === '1'; } catch (e) { /* 隐私模式 */ }
    this.setFollow(savedFollow);
  };

  HandpanPlayer.jianpuLabel = jianpuLabel;
  HandpanPlayer.nameOf = nameOf;
  HandpanPlayer.foldNotes = foldNotes;
  HandpanPlayer.judgeFit = judgeFit;
  HandpanPlayer.KEY_MIDI = KEY_MIDI;
  HandpanPlayer.ROWS = ROWS;
  global.HandpanPlayer = HandpanPlayer;
})(window);
