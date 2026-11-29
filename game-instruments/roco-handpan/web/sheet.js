/* 手碟 · 九音 —— 滚动谱面
 *
 * 横向卷帘：右侧是「还没到的音」，向左流向判定线；纵轴是 9 个音位（高在上、低在下）。
 * 同一时刻的多个音（和弦）会连一条竖线，一眼能看出是「一起弹」。
 * 只负责画，播放调度在 player.js。
 */
(function (global) {
  'use strict';

  const JIANPU = [1, 0, 2, 0, 3, 4, 0, 5, 0, 6, 0, 7];

  /* 音块最长画多久（秒）。
   * 手碟是敲击乐器，发声靠采样自己衰减，谱面上的块长只是「这个音占视觉多长时间」。
   * 转录谱的音长直接来自模型（p99 到 2~3.6 秒），原样画会出现几秒长的条横穿半屏、
   * 同一音位上好几根互相压住 —— 内置曲谱是人工整理的 0.2~0.5 秒，所以看上去整齐。
   * 这里统一压到 0.62 秒：仍然能看出长音比短音长，又不至于糊成一片。 */
  const MAX_BLOCK = 0.62;
  /* 同一音位上前一个音被后一个音截断时留的缝隙（秒），否则两块会连成一条 */
  const BLOCK_GAP = 0.03;
  const MIN_BLOCK = 0.05;

  function jianpu(midi) {
    return JIANPU[((midi % 12) + 12) % 12];
  }

  /** 相对「中音 3」（E3 / F3 / G3… 那排）的八度偏移：+1 上点，-1 下点 */
  function octaveMark(midi) {
    const oct = Math.floor(midi / 12) - 1;
    if (oct > 3) return 1;
    if (oct < 3) return -1;
    return 0;
  }

  function hueFor(midi) {
    return window.HandpanColors.hue(midi);
  }

  function roundRect(ctx, x, y, w, h, r) {
    const rr = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rr, y);
    ctx.lineTo(x + w - rr, y);
    ctx.arcTo(x + w, y, x + w, y + rr, rr);
    ctx.lineTo(x + w, y + h - rr);
    ctx.arcTo(x + w, y + h, x + w - rr, y + h, rr);
    ctx.lineTo(x + rr, y + h);
    ctx.arcTo(x, y + h, x, y + h - rr, rr);
    ctx.lineTo(x, y + rr);
    ctx.arcTo(x, y, x + rr, y, rr);
    ctx.closePath();
  }

  function lowerBound(values, target, valueOf) {
    let lo = 0, hi = values.length;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (valueOf(values[mid]) < target) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }
  const onsetOf = note => note.time;
  const identity = value => value;

  /**
   * @param {HTMLCanvasElement} canvas
   * @param {number[]} rows 从上到下的 midi 列表
   */
  function HandpanSheet(canvas, rows) {
    this.cv = canvas;
    this.ctx = canvas.getContext('2d');
    this.rows = rows.slice();
    this.notes = [];          // { midi, time, dur, row }
    this.endPrefix = [];
    this.noteOrder = new WeakMap();
    this.window = 5;          // 判定线右侧可见多少秒
    this.judgeRatio = 0.26;   // 判定线在宽度上的位置
    this.beatSec = 0.5;
    this.beatsPerBar = 4;
    this.t = 0;
    this.w = 0;
    this.h = 0;
    this.dpr = 1;
    this.loop = null;          // { a, b } A/B 循环段（谱面秒）
    this.selectedNote = null;  // 诊断定位高亮的音
    this.resize();
  }

  HandpanSheet.prototype.resize = function () {
    const rect = this.cv.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2.5);
    const w = Math.max(1, Math.round(rect.width));
    const h = Math.max(1, Math.round(rect.height));
    this.w = w;
    this.h = h;
    this.dpr = dpr;
    this.cv.width = Math.round(w * dpr);
    this.cv.height = Math.round(h * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  };

  /**
   * 直接复用传进来的音符对象，不再拷贝一份。
   * 跟弹判定把结果写在 note.judge 上，用同一批对象重绘时才看得到；
   * 折叠之后每个音一定落在音位上，本来也不需要过滤。
   * @param {Array<{midi:number,time:number,dur:number,judge?:string}>} notes
   */
  HandpanSheet.prototype.setNotes = function (notes) {
    const rowOf = new Map();
    this.rows.forEach(function (m, i) { rowOf.set(m, i); });
    this.notes = [];
    this.noteOrder = new WeakMap();
    for (let i = 0; i < notes.length; i++) {
      const note = notes[i];
      if (!rowOf.has(note.midi)) continue;
      note.row = rowOf.get(note.midi);
      this.noteOrder.set(note, i);
      this.notes.push(note);
    }
    this.notes.sort((a, b) => a.time - b.time);
    /* 每个音的可视块长 note.blockDur：从后往前扫，同一音位上不会越过下一个音的起点。
     * 这两个限制都只影响绘制，不改 note.dur（播放和导出仍按原时值）。 */
    const nextOnset = new Map();
    for (let i = this.notes.length - 1; i >= 0; i--) {
      const note = this.notes[i];
      const dur = Math.max(0, note.dur || 0);
      const next = nextOnset.get(note.midi);
      let block = Math.min(dur, MAX_BLOCK);
      if (next !== undefined) block = Math.min(block, Math.max(MIN_BLOCK, next - note.time - BLOCK_GAP));
      note.blockDur = Math.max(MIN_BLOCK, block);
      /* 下一个同音起点（秒）：绘制时用它做像素级裁断，覆盖 14px 最小宽度造成的那点重叠 */
      note.nextSame = next;
      nextOnset.set(note.midi, note.time);
    }
    let end = -Infinity;
    this.endPrefix = this.notes.map(function (note) {
      end = Math.max(end, note.time + Math.max(0, note.dur || 0));
      return end;
    });
  };

  /** 谱面用的块长（秒）：受 MAX_BLOCK 与「下一同音起点」双重限制，不改原 note.dur */
  HandpanSheet.blockDur = function (note) {
    return note.blockDur === undefined ? Math.min(note.dur || 0, MAX_BLOCK) : note.blockDur;
  };

  /** 几何：判定线横坐标 / 每秒像素 / 每行高度。编辑的命中测试与拖拽都用这一份。 */
  HandpanSheet.prototype.geometry = function () {
    const judgeX = this.w * this.judgeRatio;
    return {
      judgeX: judgeX,
      pxPerSec: (this.w - judgeX) / this.window,
      rowH: this.h / this.rows.length,
      rows: this.rows,
      t: this.t,
      w: this.w,
      h: this.h
    };
  };

  /**
   * 命中测试：屏幕坐标（CSS 像素，相对画布左上角）→ 音符对象。
   * 时间基准用最近一次 draw 的 t，所以暂停时点哪儿就是哪儿。
   */
  HandpanSheet.prototype.noteAt = function (x, y) {
    const g = this.geometry();
    const row = Math.floor(y / g.rowH);
    if (row < 0 || row >= this.rows.length) return null;
    const midi = this.rows[row];
    const time = g.t + (x - g.judgeX) / g.pxPerSec;
    let best = null;
    let bestD = Infinity;
    for (let i = 0; i < this.notes.length; i++) {
      const note = this.notes[i];
      if (note.midi !== midi) continue;
      // 与 draw() 里一致：块宽至少 14 px，短音的点击区域才够
      const w = Math.max(14, HandpanSheet.blockDur(note) * g.pxPerSec * 0.82) / g.pxPerSec;
      if (time < note.time - 0.04 || time > note.time + w + 0.04) continue;
      const d = Math.abs(note.time - time);
      if (d < bestD) { bestD = d; best = note; }
    }
    return best;
  };

  HandpanSheet.prototype.setTempo = function (bpm, beatsPerBar) {
    this.beatSec = 60 / Math.max(30, bpm || 120);
    this.beatsPerBar = beatsPerBar || 4;
  };

  HandpanSheet.prototype.draw = function (t) {
    this.t = t;
    const ctx = this.ctx;
    const W = this.w;
    const H = this.h;
    const n = this.rows.length;
    const rowH = H / n;
    const judgeX = W * this.judgeRatio;
    const pxPerSec = (W - judgeX) / this.window;

    ctx.clearRect(0, 0, W, H);

    /* --- 谱线背景：横向 9 条 + 交替行底色 --- */
    for (let i = 0; i < n; i++) {
      const y = i * rowH;
      if (i % 2 === 0) {
        ctx.fillStyle = 'rgba(140, 175, 215, .035)';
        ctx.fillRect(0, y, W, rowH);
      }
      ctx.strokeStyle = 'rgba(150, 186, 228, .075)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, Math.round(y) + 0.5);
      ctx.lineTo(W, Math.round(y) + 0.5);
      ctx.stroke();
    }
    ctx.strokeStyle = 'rgba(150, 186, 228, .075)';
    ctx.beginPath();
    ctx.moveTo(0, H - 0.5);
    ctx.lineTo(W, H - 0.5);
    ctx.stroke();

    /* --- 拍线 / 小节线 --- */
    const beat = this.beatSec;
    const bar = beat * this.beatsPerBar;
    const tMin = t - judgeX / pxPerSec;
    const tMax = t + (W - judgeX) / pxPerSec;

    const firstBar = Math.floor(tMin / bar) - 1;
    const lastBar = Math.ceil(tMax / bar) + 1;
    for (let b = firstBar; b <= lastBar; b++) {
      const tb = b * bar;
      for (let k = 0; k < this.beatsPerBar; k++) {
        const tk = tb + k * beat;
        const x = judgeX + (tk - t) * pxPerSec;
        if (x < -2 || x > W + 2) continue;
        ctx.strokeStyle = k === 0 ? 'rgba(160, 196, 240, .16)' : 'rgba(150, 186, 228, .06)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(Math.round(x) + 0.5, 0);
        ctx.lineTo(Math.round(x) + 0.5, H);
        ctx.stroke();
      }
    }

    /* --- A/B 循环段：整段铺一层底色，两端画竖线（A 青、B 橙，不只靠颜色：线上标字母） --- */
    if (this.loop) {
      const xa = judgeX + (this.loop.a - t) * pxPerSec;
      const xb = judgeX + (this.loop.b - t) * pxPerSec;
      ctx.fillStyle = 'rgba(120, 220, 255, .06)';
      ctx.fillRect(Math.max(0, xa), 0, Math.max(0, Math.min(W, xb) - Math.max(0, xa)), H);
      ctx.font = '600 11px system-ui, sans-serif';
      ctx.textBaseline = 'top';
      [[xa, 'A', 'rgba(120, 220, 255, .85)'], [xb, 'B', 'rgba(255, 190, 120, .85)']].forEach(function (m) {
        if (m[0] < -2 || m[0] > W + 2) return;
        ctx.strokeStyle = m[2];
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(Math.round(m[0]) + 0.5, 0);
        ctx.lineTo(Math.round(m[0]) + 0.5, H);
        ctx.stroke();
        ctx.fillStyle = m[2];
        ctx.textAlign = 'left';
        ctx.fillText(m[1], m[0] + 3, 2);
      });
    }

    /* --- 和弦连线：同一时刻的多个音用一条细竖线串起来 --- */
    const groups = new Map();
    const notes = this.notes;
    const visibleEnd = lowerBound(notes, tMax + 1 + 1e-9, onsetOf);
    const chordStart = lowerBound(notes, tMin - 1, onsetOf);
    const order = this.noteOrder;
    const chordNotes = notes.slice(chordStart, visibleEnd).sort((a, b) => order.get(a) - order.get(b));
    for (let i = 0; i < chordNotes.length; i++) {
      const note = chordNotes[i];
      if (note.time < tMin - 1 || note.time > tMax + 1) continue;
      const key = Math.round(note.time * 100);
      let g = groups.get(key);
      if (!g) { g = []; groups.set(key, g); }
      g.push(note);
    }
    ctx.strokeStyle = 'rgba(255, 255, 255, .16)';
    ctx.lineWidth = 2;
    groups.forEach(function (g) {
      if (g.length < 2) return;
      const x = judgeX + (g[0].time - t) * pxPerSec + 3;
      let top = Infinity;
      let bot = -Infinity;
      for (let i = 0; i < g.length; i++) {
        const cy = g[i].row * rowH + rowH / 2;
        top = Math.min(top, cy);
        bot = Math.max(bot, cy);
      }
      ctx.beginPath();
      ctx.moveTo(x, top);
      ctx.lineTo(x, bot);
      ctx.stroke();
    });

    /* --- 音符 --- */
    // 前缀最大结束时间保留从左侧延伸进窗口的长音；最短 14px 音块也留余量。
    const visibleStart = lowerBound(this.endPrefix, tMin - 34 / pxPerSec, identity);
    const visibleNotes = notes.slice(visibleStart, visibleEnd).sort((a, b) => order.get(a) - order.get(b));
    for (let i = 0; i < visibleNotes.length; i++) {
      const note = visibleNotes[i];
      if (note.time > tMax + 1) continue;
      const x = judgeX + (note.time - t) * pxPerSec;
      // 时值决定块长（见 setNotes 的 blockDur），但留 18% 缝隙——否则每拍一个音会首尾相接连成色带
      let w = Math.max(14, HandpanSheet.blockDur(note) * pxPerSec * 0.82);
      // 同一音位上后一个音已经进屏时，前一块让出位置（最短 3px，只剩一道音头）
      if (note.nextSame !== undefined) w = Math.min(w, Math.max(3, (note.nextSame - note.time) * pxPerSec - 3));
      if (x + w < -20) continue;

      const cy = note.row * rowH + rowH / 2;
      const bh = rowH * 0.68;
      const past = x + w < judgeX;
      const jd = note.judge;
      let alpha = past ? 0.2 : Math.min(1, 0.4 + ((x + judgeX) / (2 * judgeX)));
      // 跟弹的颜色：命中留一点绿（复盘能看出哪几下对了），漏掉压成灰
      if (jd === 'hit') alpha = Math.max(alpha, 0.46);
      else if (jd === 'miss') alpha = Math.min(alpha, 0.26);
      // 被屏蔽的音仍然画出来（否则点不回来），压到很淡并加红色虚框
      if (note.muted) alpha = Math.min(alpha, 0.16);

      let hue = hueFor(note.midi);
      let sat = 38;
      let satIn = 32;
      if (jd === 'hit') { sat = 48; satIn = 38; }
      else if (jd === 'miss') { hue = 220; sat = 10; satIn = 10; }
      if (note.muted) { hue = 0; sat = 14; satIn = 12; }

      ctx.globalAlpha = alpha;

      // 块体
      const grad = ctx.createLinearGradient(0, cy - bh / 2, 0, cy + bh / 2);
      grad.addColorStop(0, 'hsl(' + hue + ' ' + sat + '% 29% / .96)');
      grad.addColorStop(1, 'hsl(' + hue + ' ' + satIn + '% 17% / .96)');
      roundRect(ctx, x, cy - bh / 2, w, bh, Math.min(6, bh * 0.26));
      ctx.fillStyle = grad;
      ctx.fill();

      ctx.strokeStyle = 'hsl(' + hue + ' 62% 70% / .58)';
      ctx.lineWidth = 1;
      ctx.stroke();

      // 屏蔽标记：红色虚框 + 一道斜杠，和「淡」一起构成不只靠颜色的信号
      if (note.muted) {
        ctx.save();
        ctx.globalAlpha = 0.9;
        ctx.setLineDash([3, 2]);
        ctx.strokeStyle = 'rgba(238, 122, 122, .9)';
        ctx.lineWidth = 1.2;
        roundRect(ctx, x + 0.5, cy - bh / 2 + 0.5, Math.max(3, w - 1), bh - 1, Math.min(6, bh * 0.26));
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.beginPath();
        ctx.moveTo(x + 2, cy + bh / 2 - 2);
        ctx.lineTo(x + Math.max(3, w) - 2, cy - bh / 2 + 2);
        ctx.strokeStyle = 'rgba(238, 122, 122, .55)';
        ctx.stroke();
        ctx.restore();
      }

      // 音头用游戏数字的颜色；尾部保持暗色，密集段落也能分清起点。
      ctx.fillStyle = 'hsl(' + hue + ' 64% 72%)';
      roundRect(ctx, x + 1.5, cy - bh / 2 + 2, 2.5, Math.max(2, bh - 4), 1.2);
      ctx.fill();
      if (jd === 'hit') {
        ctx.fillStyle = '#bdebd0';
        ctx.font = '9px system-ui';
        ctx.textAlign = 'right';
        ctx.fillText('✓', x + w - 3, cy + 3);
      }

      // 简谱数字 + 八度点：短块居中，长块靠左（音游习惯，起点才是音头）
      const num = jianpu(note.midi);
      if (num) {
        const fs = Math.max(9, Math.min(bh * 0.57, w * 0.95));
        const tx = x + Math.min(w / 2, bh * 1.05);
        ctx.font = '600 ' + fs.toFixed(1) + 'px "DIN Alternate", Bahnschrift, "Segoe UI", system-ui, sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        // 屏蔽的音块体压得很淡，数字单独提亮，才看得出「屏蔽的是哪一个」
        if (note.muted) ctx.globalAlpha = 0.66;
        ctx.fillStyle = 'hsl(' + hue + ' 66% 82%)';
        ctx.fillText(String(num), tx, cy + fs * 0.04);

        const mark = octaveMark(note.midi);
        if (mark) {
          ctx.beginPath();
          ctx.arc(tx, cy + (mark > 0 ? -fs * 0.66 : fs * 0.66), Math.max(1.5, fs * 0.085), 0, Math.PI * 2);
          ctx.fill();
        }
      }

      ctx.globalAlpha = 1;

      // 诊断里选中的音：加一圈虚线框，与跟弹的颜色区分开
      if (note === this.selectedNote) {
        ctx.save();
        ctx.setLineDash([4, 3]);
        ctx.strokeStyle = 'rgba(255, 236, 160, .95)';
        ctx.lineWidth = 2;
        roundRect(ctx, x - 3, cy - bh / 2 - 3, w + 6, bh + 6, 7);
        ctx.stroke();
        ctx.restore();
      }
    }

    /* --- 判定线 --- */
    const jg = ctx.createLinearGradient(judgeX - 26, 0, judgeX + 6, 0);
    jg.addColorStop(0, 'rgba(120, 220, 255, 0)');
    jg.addColorStop(0.85, 'rgba(120, 220, 255, .10)');
    jg.addColorStop(1, 'rgba(150, 235, 255, .26)');
    ctx.fillStyle = jg;
    ctx.fillRect(judgeX - 26, 0, 32, H);

    ctx.strokeStyle = 'rgba(170, 240, 255, .8)';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(judgeX + 0.5, 0);
    ctx.lineTo(judgeX + 0.5, H);
    ctx.stroke();

    // 左侧渐隐（已敲过的音淡出）
    const fade = ctx.createLinearGradient(0, 0, judgeX, 0);
    fade.addColorStop(0, 'rgba(11, 15, 21, .92)');
    fade.addColorStop(1, 'rgba(11, 15, 21, 0)');
    ctx.fillStyle = fade;
    ctx.fillRect(0, 0, judgeX, H);
  };

  /** 空谱时画一句提示 */
  HandpanSheet.prototype.drawIdle = function (text) {
    const ctx = this.ctx;
    const W = this.w;
    const H = this.h;
    ctx.clearRect(0, 0, W, H);
    const n = this.rows.length;
    const rowH = H / n;
    for (let i = 0; i < n; i++) {
      ctx.strokeStyle = 'rgba(150, 186, 228, .06)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, Math.round(i * rowH) + 0.5);
      ctx.lineTo(W, Math.round(i * rowH) + 0.5);
      ctx.stroke();
    }
    ctx.font = '500 13px system-ui, "Segoe UI", sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = 'rgba(170, 190, 214, .5)';
    ctx.fillText(text || '点「导入导出」：选文件 / 粘贴文本 / 导出曲谱', W / 2, H / 2);
  };

  HandpanSheet.jianpu = jianpu;
  HandpanSheet.octaveMark = octaveMark;
  global.HandpanSheet = HandpanSheet;
})(window);
