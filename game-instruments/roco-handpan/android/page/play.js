/* 手碟演奏 APP —— 只负责把已经落在九音上的音符按时间敲出来。
 * 不读 MIDI，不挑调，不折叠。谱面从 hp2.js 来。
 */
(function (global) {
  'use strict';

  var ROWS = [64, 62, 60, 59, 57, 55, 53, 52, 45];
  var FOLLOW_STORE = 'handpan.follow';

  function fmtTime(sec) {
    sec = Math.max(0, Math.round(sec || 0));
    var m = Math.floor(sec / 60);
    var r = sec % 60;
    return m + ':' + (r < 10 ? '0' : '') + r;
  }

  function Play(opts) {
    this.audio = opts.audio;
    this.sheet = opts.sheet;
    this.onFlash = opts.onFlash || function () {};
    this.sheet.rows = ROWS.slice();
    this.notes = [];
    this.title = '';
    this.bpm = 120;
    this.duration = 0;
    this.rate = 1;
    this.follow = false;
    this.judge = null;
    this.followResult = null;
    this.playing = false;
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
      follow: document.getElementById('btn-follow'),
      followStats: document.getElementById('deck-follow'),
      title: document.getElementById('deck-title'),
      stats: document.getElementById('deck-stats'),
      warn: document.getElementById('deck-warn'),
      panel: document.getElementById('io-panel'),
      text: document.getElementById('io-text'),
      builtin: document.getElementById('io-builtin'),
      msg: document.getElementById('io-msg')
    };
    try { this.follow = localStorage.getItem(FOLLOW_STORE) === '1'; } catch (e) { /* 隐私模式 */ }
    this.paintFollowButton();
    this.bind();
    this.syncUI(0);
  }

  Play.prototype.load = function (decoded) {
    this.stop();
    this.notes = decoded.notes.map(function (n) {
      return { time: n.time, midi: n.midi, dur: n.dur, vel: 0.85, judge: '' };
    });
    this.notes.sort(function (a, b) { return a.time - b.time; });
    this.title = decoded.title || '未命名';
    this.bpm = decoded.bpm > 0 ? decoded.bpm : 120;
    this.duration = 0;
    for (var i = 0; i < this.notes.length; i++) {
      this.duration = Math.max(this.duration, this.notes[i].time + this.notes[i].dur);
    }
    this.sheet.setTempo(this.bpm, 4);
    this.sheet.setNotes(this.notes);
    this.sheet.draw(0);
    this.judge = null;
    this.followResult = null;
    this.startScore = 0;
    this.uiT = 0;
    this.dom.title.textContent = this.title;
    var chords = 0;
    var seen = new Map();
    this.notes.forEach(function (n) {
      var k = Math.round(n.time * 1000);
      seen.set(k, (seen.get(k) || 0) + 1);
    });
    seen.forEach(function (n) { if (n >= 2) chords++; });
    var bits = [this.notes.length + ' 个音'];
    if (chords) bits.push(chords + ' 处同时按');
    bits.push(fmtTime(this.duration));
    bits.push(Math.round(this.bpm) + ' BPM');
    this.dom.stats.textContent = bits.join(' · ');
    var warn = this.dom.warn;
    warn.textContent = decoded.verdict || '';
    warn.dataset.level = decoded.level || '';
    warn.classList.toggle('is-on', !!decoded.verdict);
    this.syncUI(0);
    this.syncFollow();
    this.publish();
  };

  Play.prototype.publish = function () {
    var host = global.HandpanHost;
    if (!host || !host.setScore) return;
    var notes = [];
    for (var i = 0; i < this.notes.length; i++) {
      notes.push({ t: this.notes[i].time, m: this.notes[i].midi });
    }
    try {
      host.setScore(JSON.stringify({ title: this.title, rate: this.rate, notes: notes }));
    } catch (e) { /* 桌面浏览器没有这个接口 */ }
  };

  Play.prototype.scoreTime = function () {
    if (!this.playing) return this.startScore || 0;
    return Math.max(0, (this.audio.ctx.currentTime - this.origin) * this.rate + this.startScore);
  };

  Play.prototype.loop = function () {
    var self = this;
    if (!this.playing) return;
    var scoreT = this.scoreTime();
    this.sheet.draw(Math.max(0, scoreT));
    while (this.cueIdx < this.notes.length && this.notes[this.cueIdx].time <= scoreT) {
      this.onFlash(this.notes[this.cueIdx].midi);
      this.cueIdx++;
    }
    if (this.follow && this.judge) this.judge.tick(scoreT);
    if (this.audio.ctx.currentTime - this.uiT > 0.06) {
      this.uiT = this.audio.ctx.currentTime;
      this.syncUI(scoreT);
    }
    if (scoreT > this.duration + 1.4) {
      this.stop();
      return;
    }
    this.raf = requestAnimationFrame(function () { self.loop(); });
  };

  Play.prototype.play = function (from) {
    var self = this;
    if (!this.notes.length) return;
    var start = Math.max(0, from == null ? this.startScore : from);
    if (start < 0.01) this.clearJudgeMarks();
    this.audio.resume().then(function () {
      self.audio.stopAll();
      var ctx = self.audio.ctx;
      self.origin = ctx.currentTime + 0.16;
      self.startScore = start;
      self.playing = true;
      self.cueIdx = 0;
      while (self.cueIdx < self.notes.length && self.notes[self.cueIdx].time < start - 0.01) self.cueIdx++;
      if (self.follow) {
        if (!self.judge && global.HandpanJudge) self.judge = new global.HandpanJudge(self.notes);
        if (self.judge && start > 0.01) self.judge.skipUntil(start);
      } else {
        self.audio.scheduleScore(self.notes, {from: start, origin: self.origin, rate: self.rate});
      }
      self.dom.play.classList.add('is-playing');
      self.dom.play.setAttribute('aria-label', '暂停');
      self.syncFollow();
      cancelAnimationFrame(self.raf);
      self.loop();
    });
  };

  Play.prototype.pause = function () {
    if (!this.playing) return;
    var scoreT = this.scoreTime();
    this.playing = false;
    cancelAnimationFrame(this.raf);
    this.audio.stopAll();
    this.startScore = scoreT;
    this.sheet.draw(scoreT);
    this.syncUI(scoreT);
    this.dom.play.classList.remove('is-playing');
    this.dom.play.setAttribute('aria-label', '播放');
  };

  Play.prototype.stop = function () {
    this.playing = false;
    cancelAnimationFrame(this.raf);
    if (this.audio.ctx) this.audio.stopAll();
    // 成绩留着，但谱面上的命中/漏掉颜色擦掉：停止就是回到开头，颜色留着像没复位
    if (this.judge) this.followResult = this.judge.result();
    this.judge = null;
    for (var i = 0; i < this.notes.length; i++) this.notes[i].judge = '';
    this.startScore = 0;
    this.cueIdx = 0;
    if (this.notes.length) this.sheet.draw(0);
    else this.sheet.drawIdle();
    this.syncUI(0);
    this.dom.play.classList.remove('is-playing');
    this.dom.play.setAttribute('aria-label', '播放');
  };

  Play.prototype.clearJudgeMarks = function () {
    for (var i = 0; i < this.notes.length; i++) this.notes[i].judge = '';
    this.followResult = null;
  };

  Play.prototype.paintFollowButton = function () {
    var btn = this.dom.follow;
    if (!btn) return;
    btn.classList.toggle('is-on', this.follow);
    btn.setAttribute('aria-pressed', String(this.follow));
  };

  Play.prototype.setFollow = function (on) {
    var next = !!on;
    if (next === this.follow) return;
    var at = this.playing ? this.scoreTime() : this.startScore;
    this.follow = next;
    this.judge = null;
    this.followResult = null;
    this.clearJudgeMarks();
    this.paintFollowButton();
    try { localStorage.setItem(FOLLOW_STORE, next ? '1' : '0'); } catch (e) { /* 隐私模式 */ }
    if (this.playing) this.play(at);
    else if (this.notes.length) this.sheet.draw(at);
    this.syncFollow();
  };

  Play.prototype.noteStruck = function (midi) {
    if (!this.follow || !this.playing || !this.judge) return '';
    var res = this.judge.strike(midi, this.scoreTime());
    this.syncFollow();
    return res;
  };

  Play.prototype.syncFollow = function () {
    var el = this.dom.followStats;
    if (!el) return;
    if (!this.follow) { el.hidden = true; return; }
    var r = this.judge ? this.judge.result() : this.followResult;
    if (!r) { el.hidden = true; return; }
    el.hidden = false;
    var bits = ['命中 ' + r.hit + ' / ' + r.total];
    if (r.miss) bits.push('漏 ' + r.miss);
    if (r.extra) bits.push('多敲 ' + r.extra);
    bits.push(r.percent + '%');
    el.textContent = bits.join(' · ');
    el.classList.toggle('is-bad', r.judged >= 8 && r.percent < 70);
  };

  Play.prototype.toggle = function () {
    if (this.playing) this.pause();
    else this.play(this.startScore);
  };

  Play.prototype.seek = function (t) {
    var to = Math.max(0, Math.min(this.duration, t));
    this.judge = null;
    this.clearJudgeMarks();
    if (this.playing) this.play(to);
    else {
      this.startScore = to;
      if (this.notes.length) this.sheet.draw(to);
      this.syncUI(to);
    }
  };

  Play.prototype.syncUI = function (scoreT) {
    var dur = this.duration || 1;
    var pct = Math.max(0, Math.min(100, (scoreT / dur) * 100));
    this.dom.fill.style.width = pct.toFixed(2) + '%';
    this.dom.track.setAttribute('aria-valuenow', Math.round(pct));
    this.dom.time.textContent = fmtTime(scoreT) + ' / ' + fmtTime(this.duration);
    this.syncFollow();
  };

  Play.prototype.setMsg = function (text, bad) {
    var el = this.dom.msg;
    if (!el) return;
    el.textContent = text || '';
    el.classList.toggle('is-bad', !!bad);
  };

  Play.prototype.openPaste = function () {
    this.dom.panel.hidden = false;
    this.dom.text.focus();
  };

  Play.prototype.closePaste = function () {
    this.dom.panel.hidden = true;
  };

  /* 内置曲目：assets/scores/builtin.js（py web/tools/build_builtin.py 生成）。
     跟网页内置的卡农 / 城南花已开是同一份数据，网页改了谱重跑脚本再打包即可。 */
  Play.prototype.fillBuiltin = function () {
    var self = this;
    var host = this.dom.builtin;
    var list = global.HANDPAN_BUILTIN;
    if (!host) return;
    if (!list || !list.length) {
      host.textContent = '没有内置曲目（assets/scores/builtin.js 缺失）';
      return;
    }
    host.textContent = '';
    list.forEach(function (item) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'io-btn io-btn-wide';
      btn.textContent = item.title + ' · ' + item.notes.length + ' 音 · ' + fmtTime(item.seconds);
      btn.addEventListener('click', function () { self.loadBuiltin(item); });
      host.appendChild(btn);
    });
  };

  Play.prototype.loadBuiltin = function (item) {
    this.load({
      title: item.title,
      bpm: item.bpm,
      notes: item.notes.map(function (n) {
        return { time: n[0], midi: n[1], dur: n[2], vel: n[3] };
      })
    });
    this.closePaste();
  };

  Play.prototype.loadText = function () {
    var self = this;
    var text = this.dom.text.value;
    this.setMsg('正在读取…', false);
    global.HandpanHp2.decode(text).then(function (decoded) {
      self.load(decoded);
      self.setMsg('已载入 ' + decoded.notes.length + ' 个音', false);
      self.closePaste();
    }).catch(function (err) {
      self.setMsg(err && err.message ? err.message : '载入失败', true);
    });
  };

  Play.prototype.bind = function () {
    var self = this;
    var d = this.dom;
    d.play.addEventListener('click', function () { self.toggle(); });
    d.stop.addEventListener('click', function () { self.stop(); });
    d.speed.addEventListener('change', function () {
      var keep = self.playing ? self.scoreTime() : self.startScore;
      self.rate = parseFloat(d.speed.value) || 1;
      self.publish();
      if (self.playing) self.play(keep);
      else self.seek(keep);
    });
    if (d.follow) d.follow.addEventListener('click', function () { self.setFollow(!self.follow); });

    var dragging = false;
    var seekAt = function (e) {
      var r = d.track.getBoundingClientRect();
      var p = Math.max(0, Math.min(1, (e.clientX - r.left) / Math.max(1, r.width)));
      self.seek(p * self.duration);
    };
    d.track.addEventListener('pointerdown', function (e) {
      dragging = true;
      try { d.track.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      seekAt(e);
      e.preventDefault();
    });
    d.track.addEventListener('pointermove', function (e) { if (dragging) seekAt(e); });
    d.track.addEventListener('pointerup', function () { dragging = false; });

    var aim = document.getElementById('btn-aim');
    if (aim) aim.addEventListener('click', function () {
      self.publish();
      var host = global.HandpanHost;
      if (host && host.armGame) host.armGame();
      else {
        var hint = document.getElementById('hint');
        if (hint) hint.textContent = '对准只在手碟 APP 里可用';
      }
    });

    self.fillBuiltin();
    document.getElementById('btn-paste').addEventListener('click', function () { self.openPaste(); });
    document.getElementById('io-close').addEventListener('click', function () { self.closePaste(); });
    d.panel.addEventListener('click', function (e) { if (e.target === d.panel) self.closePaste(); });
    document.getElementById('io-load').addEventListener('click', function () { self.loadText(); });

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !d.panel.hidden) self.closePaste();
      if (e.key !== ' ' || e.repeat) return;
      var tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'select' || tag === 'textarea') return;
      e.preventDefault();
      self.toggle();
    });

    window.addEventListener('resize', function () {
      self.sheet.resize();
      self.sheet.draw(self.scoreTime());
    });
  };

  global.HandpanPlay = Play;
})(window);
