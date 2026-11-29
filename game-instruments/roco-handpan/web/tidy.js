/* 导入整理：转录出来的 MIDI 不是「给人弹的谱」，先做两件低风险的事。
 *
 * 1. **对齐节拍网格**：转录的起音带 ±50ms 抖动（连奏、踩踏板、模型时间分辨率）。
 *    对齐到 1/16 拍后，同键碎音会自然并成一个（八连击变四下），节奏也听得出来更齐。
 *    只动离网格 90ms 以内的音——本来就不在网格上的（装饰音、rubato）保持原样，
 *    免得把自由速度的段落拉成机器人。
 * 2. **去掉低于手碟最低音的音**：钢琴左手常写到 C2/G2，折叠时全挤到 A2/E3，
 *    听感就是「嗡嗡的低音反复敲」。删掉比折上去干净，手碟本来也发不出那个音。
 *
 * 幂等：整理过的谱再整理一次结果不变（对齐后的时间仍在网格上，低于 A2 的已经没了），
 * 所以 studio 每次 reprocess 重跑 loadNotes 也不会越整越少。
 *
 * 不进 APK：APP 只吃 ROCOBOX-HP2 文本和内置 .score，没有 MIDI 导入路径。
 */
(function (g) {
  'use strict';
  const MIN_MIDI = 45;        // A2，手碟最低音（九音表里的 45）
  const MAX_SHIFT = 0.09;     // 只移动离网格 90ms 以内的音
  const STEP_DIV = { sixteenth: 15, eighth: 30 };   // 秒 → step = DIV / bpm

  /** 对齐网格 + 去掉过低的音。返回新数组，不改传入的 notes。 */
  function tidy(notes, opts) {
    const o = opts || {};
    const bpm = Number(o.bpm) > 20 && Number(o.bpm) < 400 ? Number(o.bpm) : 120;
    const div = o.quantize === false ? 0 : (STEP_DIV[o.quantize] || STEP_DIV.sixteenth);
    const step = div ? div / bpm : 0;
    const out = [];
    let dropped = 0, moved = 0;
    for (let i = 0; i < notes.length; i++) {
      const n = notes[i];
      if (Math.round(n.midi) < MIN_MIDI) { dropped++; continue; }
      const copy = { midi: n.midi, time: n.time, dur: n.dur, vel: n.vel };
      if (n.sourceId != null) copy.sourceId = n.sourceId;
      // 轨/通道/音色必须带过去：arrange 的「同轨加分」靠它认旋律，
      // 按轨挑选也靠它；丢了就只剩音高一条线索，多轨伴奏会把旋律顶掉。
      if (n.track != null) copy.track = n.track;
      if (n.channel != null) copy.channel = n.channel;
      if (n.program != null) copy.program = n.program;
      if (step > 0) {
        const t = Math.round(n.time / step) * step;
        if (Math.abs(t - n.time) > 1e-6 && Math.abs(t - n.time) <= MAX_SHIFT) {
          copy.time = Math.max(0, Math.round(t * 1e6) / 1e6);
          moved++;
        }
      }
      out.push(copy);
    }
    out.sort((a, b) => a.time - b.time || a.midi - b.midi);
    return { notes: out, dropped: dropped, moved: moved, step: step, bpm: bpm, from: notes.length, to: out.length };
  }

  g.HandpanTidy = { tidy: tidy, MIN_MIDI: MIN_MIDI, MAX_SHIFT: MAX_SHIFT };
})(typeof window !== 'undefined' ? window : globalThis);
