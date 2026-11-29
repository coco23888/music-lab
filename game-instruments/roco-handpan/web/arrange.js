/* 声部整理：在原音域跟踪连续旋律，再加入稀疏伴奏；不改原始事件。 */
(function (global) {
  'use strict';
  const MODES = ['auto', 'clear', 'rich'];
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  function select(notes, options) {
    options = options || {};
    const ordered = notes.map((n, i) => ({ ...n, i })).sort((a, b) => a.time - b.time || a.midi - b.midi);
    const roles = notes.map(() => 'omitted');
    if (!ordered.length) return { keep: new Set(), roles };
    // 顺序单声部输入保持不动，包括轻奏和装饰音。
    let end = -Infinity, monophonic = true;
    for (const n of ordered) {
      if (n.time < end - .035) monophonic = false;
      end = Math.max(end, n.time + Math.max(.03, n.dur));
    }
    if (monophonic) return { keep: new Set(ordered.map(n => n.i)), roles: notes.map(() => 'melody'), monophonic: true };

    // 乐句之间允许休止；按局部音区而不是整首最高音寻找候选。
    const phrases = [];
    ordered.forEach(n => {
      const p = phrases[phrases.length - 1];
      if (!p || n.time - p[p.length - 1].time > 2.5) phrases.push([n]);
      else p.push(n);
    });
    const melody = [];
    for (const phrase of phrases) {
      const bins = new Map();
      for (const n of phrase) {
        const bin = Math.floor(n.time / 4);
        if (!bins.has(bin)) bins.set(bin, []);
        bins.get(bin).push(n.midi);
      }
      const upper = new Map([...bins].map(([b, ps]) => [b, ps.sort((a, c) => a - c)[Math.floor((ps.length - 1) * .75)]]));
      const score = [], parent = [];
      for (let j = 0; j < phrase.length; j++) {
        const n = phrase[j];
        const register = upper.get(Math.floor(n.time / 4));
        const reward = 2.2 - Math.max(0, register - n.midi - 3) * .22
          + clamp(n.dur, 0, .4) * .8 + clamp(n.vel || .8, 0, 1) * .25;
        score[j] = reward; parent[j] = -1;
        for (let k = j - 1; k >= Math.max(0, j - 120); k--) {
          const prev = phrase[k], gap = n.time - prev.time;
          if (gap > 5) break;
          if (gap < .065) continue;
          const leap = Math.abs(n.midi - prev.midi);
          const overlap = Math.max(0, Math.min(prev.dur, .7) - gap);
          const voice = n.track != null && prev.track === n.track && prev.channel === n.channel ? .18 : 0;
          const value = score[k] + reward - leap * .14 - Math.max(0, leap - 7) * .12
            - overlap * 5 - Math.max(0, gap - .8) * .8 + voice;
          if (value > score[j]) { score[j] = value; parent[j] = k; }
        }
      }
      const last = phrase[phrase.length - 1].time;
      let tail = 0;
      for (let j = 1; j < phrase.length; j++) {
        if (score[j] - (last - phrase[j].time) * .8 > score[tail] - (last - phrase[tail].time) * .8) tail = j;
      }
      for (let j = tail; j >= 0; j = parent[j]) { melody.push(phrase[j]); roles[phrase[j].i] = 'melody'; }
    }
    melody.sort((a, b) => a.time - b.time);
    const keep = new Set(melody.map(n => n.i));
    const regions = options.regions || [];
    const modeAt = t => {
      for (let i = regions.length - 1; i >= 0; i--) if (t >= regions[i].a && t < regions[i].b) return regions[i].mode;
      return options.simplify || 'auto';
    };
    let lastBass = -Infinity, mi = 0;
    for (const n of ordered) {
      const mode = modeAt(n.time);
      if (mode === 'original') { keep.add(n.i); if (roles[n.i] !== 'melody') roles[n.i] = 'accompaniment'; continue; }
      if (keep.has(n.i) || mode === 'clear') continue;
      while (mi + 1 < melody.length && melody[mi + 1].time <= n.time) mi++;
      const candidates = melody.slice(Math.max(0, mi - 1), mi + 3);
      const nearest = candidates.reduce((best, m) => !best || Math.abs(m.time - n.time) < Math.abs(best.time - n.time) ? m : best, null);
      const spacing = mode === 'rich' ? .38 : .75;
      if (n.time - lastBass < spacing || n.dur < .09 || !nearest || n.midi > nearest.midi - 5) continue;
      // 同音级和邻近二度折到九音后易遮住旋律，伴奏退让。
      const interval = ((nearest.midi - n.midi) % 12 + 12) % 12;
      if ([0, 1, 2, 10, 11].includes(interval)) continue;
      if (candidates.some(m => Math.abs(m.time - n.time) < .12 && Math.abs(m.time - n.time) > .03)) continue;
      keep.add(n.i); roles[n.i] = 'accompaniment'; lastBass = n.time;
    }
    return { keep, roles, monophonic: false };
  }
  global.HandpanArrange = { select, modes: MODES, version: 1 };
})(typeof window !== 'undefined' ? window : globalThis);
