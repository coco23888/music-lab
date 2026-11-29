/* 手碟 · 九音 —— 简谱分页
 *
 * 卷帘只能自己盯着看，简谱能打印、能贴群里、能照着弹。这个文件只管排版，
 * 画到 canvas 还是导成 SVG 由调用方决定——两边吃同一串绘图指令（ops），
 * 所以屏幕、PNG、SVG、打印永远不会长得不一样。
 *
 * 三个必须知道的约定：
 *  1. **时值用「到下一个音的间隔」，不是 dur。** 手碟的 dur 是余音（A2 2.39s），
 *     跟节奏没关系；拿它排谱会把整首画成一堆全音符。这一点和 MIDI 记谱习惯相反。
 *  2. 格子宽 1/4 拍（16 分音符）。三连音会被就近对齐，因为简谱本来没有三分时值。
 *  3. 列的位置严格按「第几格」算，不是按时值符号居中。所以即使某个时值只能
 *     近似（5 格 = 1.25 拍这种），节奏比例看着仍然是对的。
 */
(function (global) {
  'use strict';

  const JIANPU = [1, 0, 2, 0, 3, 4, 0, 5, 0, 6, 0, 7];
  const NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];

  /* 时值档位。units 的单位是「16 分格」（1 格 = 1/4 拍）。
     under = 下划线条数，dots = 附点数。 */
  const DUR_TABLE = [
    { units: 16, under: 0, dots: 0 },   // 全音符    4 拍
    { units: 12, under: 0, dots: 1 },   // 附点二分  3 拍
    { units: 8, under: 0, dots: 0 },    // 二分      2 拍
    { units: 6, under: 0, dots: 1 },    // 附点四分  1.5 拍
    { units: 4, under: 0, dots: 0 },    // 四分      1 拍
    { units: 3, under: 1, dots: 1 },    // 附点八分  0.75 拍
    { units: 2, under: 1, dots: 0 },    // 八分      0.5 拍
    { units: 1, under: 2, dots: 0 }     // 十六分    0.25 拍
  ];

  const PAPER = {
    bg: '#f7f4ec',
    ink: '#22221e',
    dim: '#6f6a5e',
    faint: '#b3ac9d',
    rule: '#3a382f'
  };

  const HEAD_H = 66;
  const FOOT_H = 26;
  const BASE_H = 66;      // 单音行的行高（含八度点与下划线的位置）
  const STEP = 24;        // 和弦每多一层往上加多少（留够八度点，别和上一层粘连）

  function durationOf(units) {
    let best = DUR_TABLE[DUR_TABLE.length - 1];
    let bestGap = Infinity;
    for (let i = 0; i < DUR_TABLE.length; i++) {
      const gap = Math.abs(DUR_TABLE[i].units - units);
      if (gap < bestGap) { bestGap = gap; best = DUR_TABLE[i]; }
    }
    return best;
  }

  /** 休止怎么拆：取能整除的最大档，剩下的继续拆（4 格 → 一个四分 0）。 */
  function restPiece(units) {
    for (let i = 0; i < DUR_TABLE.length; i++) {
      if (DUR_TABLE[i].units <= units) return DUR_TABLE[i].units;
    }
    return 1;
  }

  function numberFor(midi) {
    const base = JIANPU[((midi % 12) + 12) % 12];
    if (!base) return { text: NAMES[((midi % 12) + 12) % 12], note: true };
    return { text: String(base), note: false };
  }

  /** 相对中音区（E3~B3，八度 3）：+1 上点，-1 下点 */
  function octaveFor(midi) {
    const oct = Math.floor(midi / 12) - 1;
    if (oct > 3) return 1;
    if (oct < 3) return -1;
    return 0;
  }

  /**
   * 排成「行 → 列」。
   * @param {Array<{midi:number,time:number,dur?:number}>} notes 已折到九音（fit.js 的输出）
   * @param {{bpm?:number, beatsPerBar?:number, barsPerLine?:number}} opts
   */
  function build(notes, opts) {
    opts = opts || {};
    const bpm = Math.max(30, Math.min(300, opts.bpm || 100));
    const beatsPerBar = opts.beatsPerBar || 4;
    const barsPerLine = opts.barsPerLine || 4;
    const unitSec = 60 / bpm / 4;
    const perBar = beatsPerBar * 4;
    const perLine = perBar * barsPerLine;

    const cols = [];
    const seen = new Map();
    let lastU = 0;

    for (let i = 0; i < notes.length; i++) {
      const n = notes[i];
      if (n.time == null || n.midi == null) continue;
      const u = Math.max(0, Math.round(n.time / unitSec));
      let col = seen.get(u);
      if (!col) {
        col = { u: u, set: new Set(), dur: 0 };
        seen.set(u, col);
        cols.push(col);
      }
      col.set.add(Math.round(n.midi));
      if (n.dur > col.dur) col.dur = n.dur;
      if (u > lastU) lastU = u;
    }

    if (!cols.length) {
      return {
        bpm: bpm, beatsPerBar: beatsPerBar, barsPerLine: barsPerLine,
        perBar: perBar, perLine: perLine, unitSec: unitSec,
        lines: [], totalNotes: 0, bars: 0, empty: true
      };
    }

    cols.sort(function (a, b) { return a.u - b.u; });
    // 收尾到整小节：最后一行的右端不能悬空
    const totalU = Math.max(perBar, Math.ceil((lastU + 1) / perBar) * perBar);

    /* 列宽 = 到下一列的间隔，但不超过音自己的时值——超出的部分补休止。
       MIDI 只有 onset，光看间隔会把「四分音 + 四分休止」画成一个二分音。
       反过来，手碟成品的 dur 是余音（能到 2.4 秒），所以只能取两者小的那个。
       留 25% 容差：轻微断奏（dur 是间隔的八九成）还是连着一整格，免得满页碎休止。 */
    const cells = [];
    let cursor = 0;
    for (let i = 0; i < cols.length; i++) {
      const col = cols[i];
      while (cursor < col.u) {
        const piece = restPiece(col.u - cursor);
        cells.push({ u: cursor, len: piece, rest: true, midis: [] });
        cursor += piece;
      }
      const nextU = i + 1 < cols.length ? cols[i + 1].u : totalU;
      const gap = Math.max(1, Math.min(nextU - col.u, perLine));
      const durU = Math.round(col.dur / unitSec);
      const len = durU > 0 && durU < gap * 0.75 ? Math.max(1, durU) : gap;
      cells.push({ u: col.u, len: len, rest: false, midis: Array.from(col.set).sort(function (a, b) { return a - b; }) });
      cursor = col.u + len;
    }
    while (cursor < totalU) {
      const piece = restPiece(totalU - cursor);
      cells.push({ u: cursor, len: piece, rest: true, midis: [] });
      cursor += piece;
    }

    const lines = [];
    const lineCount = Math.ceil(totalU / perLine);
    for (let i = 0; i < lineCount; i++) {
      const startU = i * perLine;
      const stopU = startU + perLine;
      const lineCells = [];
      for (let k = 0; k < cells.length; k++) {
        const c = cells[k];
        if (c.u < startU || c.u >= stopU) continue;
        const len = Math.min(c.len, stopU - c.u);
        lineCells.push({
          u: c.u, len: len, rest: c.rest, midis: c.midis,
          dur: durationOf(len)
        });
      }
      let maxPoly = 1;
      let hasUnder = false;
      for (let k = 0; k < lineCells.length; k++) {
        if (lineCells[k].midis.length > maxPoly) maxPoly = lineCells[k].midis.length;
        if (lineCells[k].dur.under > 0) hasUnder = true;
      }
      // 行高：最低音下面要留下划线和附点的位置，多一个和弦音往上加一层
      lines.push({
        startU: startU,
        bar: startU / perBar + 1,
        cells: lineCells,
        maxPoly: maxPoly,
        height: BASE_H + (maxPoly - 1) * STEP + (hasUnder ? 9 : 0)
      });
    }

    return {
      bpm: bpm, beatsPerBar: beatsPerBar, barsPerLine: barsPerLine,
      perBar: perBar, perLine: perLine, unitSec: unitSec,
      lines: lines, totalNotes: notes.length,
      bars: totalU / perBar, empty: false
    };
  }

  /** 按高度切成页：每页一画布，打印时正好一页一张。 */
  function paginate(score, budget) {
    if (!score.lines.length) return [];
    const pages = [];
    let cur = [];
    let used = 0;
    for (let i = 0; i < score.lines.length; i++) {
      const line = score.lines[i];
      if (cur.length && used + line.height > budget) {
        pages.push(cur);
        cur = [];
        used = 0;
      }
      cur.push(line);
      used += line.height;
    }
    if (cur.length) pages.push(cur);
    return pages;
  }

  function esc(text) {
    return String(text).replace(/[&<>"]/g, function (ch) {
      return ch === '&' ? '&amp;' : ch === '<' ? '&lt;' : ch === '>' ? '&gt;' : '&quot;';
    });
  }

  function pushText(ops, x, y, text, size, color, opts) {
    ops.push({
      k: 'text', x: x, y: y, s: text, size: size, color: color,
      weight: (opts && opts.weight) || 400,
      anchor: (opts && opts.anchor) || 'middle',
      family: (opts && opts.family) || 'num'
    });
  }

  /**
   * 一页的绘图指令。
   * @returns {{width:number, height:number, ops:Array, theme:Object}}
   */
  function pageOps(score, pageLines, pageIndex, pageCount, opts) {
    opts = opts || {};
    const W = opts.width || 1120;
    const M = opts.margin || 44;
    const theme = opts.theme || PAPER;
    const colW = (W - M * 2 - 34) / score.perLine;
    const x0 = M + 34;
    const x1 = W - M;
    // 16 分音符连续出现时，列距只有 colW；字号再大就粘成一坨
    const size = Math.min(19.5, colW * 1.18);
    const step = STEP;

    const ops = [];
    let y = M;

    // 页眉
    pushText(ops, M, y + 20, opts.title || '手碟简谱', 25, theme.ink,
      { weight: 600, anchor: 'start', family: 'ui' });
    const sub = [score.bpm + ' BPM', score.beatsPerBar + '/4', '共 ' + score.bars + ' 小节',
      '九音手碟'].join('  ·  ');
    pushText(ops, M, y + 43, sub, 12, theme.dim, { anchor: 'start', family: 'ui' });
    pushText(ops, x1, y + 43, '第 ' + (pageIndex + 1) + ' / ' + pageCount + ' 页', 12, theme.dim,
      { anchor: 'end', family: 'ui' });
    ops.push({ k: 'line', x1: M, y1: y + 56, x2: x1, y2: y + 56, w: 1, color: theme.rule, dash: 0 });

    y += HEAD_H;

    for (let li = 0; li < pageLines.length; li++) {
      const line = pageLines[li];
      const h = line.height;
      const baseY = y + h - 24;      // 最低音的基线：下面还要站下划线和附点

      // 行首小节号，和最低一层数字对齐
      pushText(ops, M + 22, baseY, String(line.bar), 11, theme.faint, { anchor: 'end', family: 'ui' });

      // 小节线
      for (let b = 0; b <= score.barsPerLine; b++) {
        const bx = x0 + b * score.perBar * colW;
        const first = b === 0;
        const last = b === score.barsPerLine;
        ops.push({
          k: 'line', x1: bx, y1: y + 5, x2: bx, y2: y + h - 5,
          w: first || last ? 1.6 : 1, color: first || last ? theme.rule : theme.faint, dash: 0
        });
      }

      for (let ci = 0; ci < line.cells.length; ci++) {
        const cell = line.cells[ci];
        const cx0 = x0 + (cell.u - line.startU) * colW;
        const dur = cell.dur;

        if (cell.rest) {
          const rx = cx0 + 4 + size * 0.28;
          pushText(ops, rx, baseY, '0', size, theme.dim, {});
          drawMarks(ops, rx, baseY, size, dur, theme);
          continue;
        }

        // 和弦：最低音落在基线上，往上叠；简谱的垂直位置只表示和弦内部的高低
        for (let k = 0; k < cell.midis.length; k++) {
          const midi = cell.midis[k];
          const cy = baseY - k * step;
          const lab = numberFor(midi);
          const tx = cx0 + 4 + size * 0.28;
          pushText(ops, tx, cy, lab.text, lab.note ? size * 0.8 : size, theme.ink,
            { weight: lab.note ? 500 : 600, family: lab.note ? 'ui' : 'num' });

          const mark = octaveFor(midi);
          if (mark) {
            ops.push({
              k: 'circle', cx: tx, cy: cy + (mark > 0 ? -size * 0.62 : size * 0.62),
              r: Math.max(1.4, size * 0.075), color: theme.ink
            });
          }
          if (k === 0) drawMarks(ops, tx, cy, size, dur, theme);
        }
      }

      y += h;
    }

    // 页脚
    ops.push({ k: 'line', x1: M, y1: y + 8, x2: x1, y2: y + 8, w: 1, color: theme.faint, dash: 0 });
    pushText(ops, M, y + 20, opts.footer || '', 10.5, theme.faint, { anchor: 'start', family: 'ui' });
    pushText(ops, x1, y + 20, '九音手碟 · 洛克王国 S4 大厅原声', 10.5, theme.faint,
      { anchor: 'end', family: 'ui' });

    return { width: W, height: y + FOOT_H, ops: ops, theme: theme };
  }

  /** 下划线 + 附点，都挂在数字中心 tx 上。和弦共用一条，所以只按最低音那一层画一次。 */
  function drawMarks(ops, tx, cy, size, dur, theme) {
    if (dur.dots) {
      ops.push({
        k: 'circle', cx: tx + size * 0.44, cy: cy, r: Math.max(1.5, size * 0.082),
        color: theme.ink
      });
    }
    if (!dur.under) return;
    const span = size * 0.94;
    for (let i = 0; i < dur.under; i++) {
      const uy = cy + size * 0.58 + i * 4.1;
      ops.push({
        k: 'line', x1: tx - span / 2, y1: uy, x2: tx + span / 2, y2: uy,
        w: 1.3, color: theme.ink, dash: 0
      });
    }
  }

  /* ---------- 画到 canvas ---------- */

  const FONT_NUM = '"Helvetica Neue", Helvetica, Arial, "DIN Alternate", sans-serif';
  const FONT_UI = '-apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif';

  function paint(canvas, page, scale) {
    const s = scale || 2;
    canvas.width = Math.round(page.width * s);
    canvas.height = Math.round(page.height * s);
    const ctx = canvas.getContext('2d');
    ctx.setTransform(s, 0, 0, s, 0, 0);
    ctx.fillStyle = page.theme.bg;
    ctx.fillRect(0, 0, page.width, page.height);
    ctx.textBaseline = 'middle';
    ctx.lineCap = 'round';

    for (let i = 0; i < page.ops.length; i++) {
      const op = page.ops[i];
      if (op.k === 'text') {
        ctx.font = op.weight + ' ' + op.size.toFixed(1) + 'px '
          + (op.family === 'ui' ? FONT_UI : FONT_NUM);
        ctx.fillStyle = op.color;
        // canvas 的 textAlign 没有 middle（那是 SVG 的 text-anchor 值），居中要写 center
        ctx.textAlign = op.anchor === 'middle' ? 'center' : op.anchor;
        ctx.fillText(op.s, op.x, op.y);
      } else if (op.k === 'line') {
        ctx.strokeStyle = op.color;
        ctx.lineWidth = op.w;
        ctx.beginPath();
        ctx.moveTo(op.x1, op.y1);
        ctx.lineTo(op.x2, op.y2);
        ctx.stroke();
      } else if (op.k === 'circle') {
        ctx.fillStyle = op.color;
        ctx.beginPath();
        ctx.arc(op.cx, op.cy, op.r, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    return canvas;
  }

  /* ---------- 导成 SVG ---------- */

  function toSVG(page) {
    const parts = [
      '<svg xmlns="http://www.w3.org/2000/svg" width="' + page.width + '" height="' + page.height
        + '" viewBox="0 0 ' + page.width + ' ' + page.height + '">',
      '<rect width="' + page.width + '" height="' + page.height + '" fill="' + page.theme.bg + '"/>'
    ];
    for (let i = 0; i < page.ops.length; i++) {
      const op = page.ops[i];
      if (op.k === 'text') {
        parts.push('<text x="' + op.x.toFixed(1) + '" y="' + op.y.toFixed(1) + '"'
          + ' font-family="' + (op.family === 'ui'
            ? "PingFang SC, Microsoft YaHei, Segoe UI, sans-serif"
            : "Helvetica Neue, Helvetica, Arial, sans-serif") + '"'
          + ' font-size="' + op.size.toFixed(1) + '" font-weight="' + op.weight + '"'
          + ' fill="' + op.color + '"'
          + ' text-anchor="' + (op.anchor === 'start' ? 'start' : op.anchor === 'end' ? 'end' : 'middle') + '"'
          + ' dominant-baseline="central">' + esc(op.s) + '</text>');
      } else if (op.k === 'line') {
        parts.push('<line x1="' + op.x1.toFixed(1) + '" y1="' + op.y1.toFixed(1)
          + '" x2="' + op.x2.toFixed(1) + '" y2="' + op.y2.toFixed(1)
          + '" stroke="' + op.color + '" stroke-width="' + op.w + '" stroke-linecap="round"/>');
      } else if (op.k === 'circle') {
        parts.push('<circle cx="' + op.cx.toFixed(1) + '" cy="' + op.cy.toFixed(1)
          + '" r="' + op.r.toFixed(2) + '" fill="' + op.color + '"/>');
      }
    }
    parts.push('</svg>');
    return parts.join('\n');
  }

  global.HandpanJianpu = {
    build: build,
    paginate: paginate,
    pageOps: pageOps,
    paint: paint,
    toSVG: toSVG,
    durationOf: durationOf,
    numberFor: numberFor,
    octaveFor: octaveFor,
    PAPER: PAPER,
    HEAD_H: HEAD_H,
    FOOT_H: FOOT_H,
    PAGE_W: 1120,
    PAGE_H: 794
  };
})(window);
