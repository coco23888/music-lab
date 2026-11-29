/* 手碟 · 九音 —— 转换诊断（纯逻辑，无 DOM，Node 可测）
 *
 * 输入：HandpanFit.adapt 的 trace（每个输入音一条真实记录）+ HandpanMidi.parse 的 ignored 计数。
 * 输出：可定位的问题列表 + 口径明确的统计。只报告 trace 里真实发生的事，不推测。
 *
 * 分类（kind）——分「输入侧事实」和「目标残留问题」两类，界面分开标：
 *   目标残留（听感会受影响）
 *     approx   移调后仍是变化音，九音没有，只能就近落键（会跑调）
 *     clash    同一组里两个音落到同一个键（只能敲出一个）
 *   转换改写（有意的处理，不是错误）
 *     octave   落键与移调后音高差了 n 个八度（含超出 A2–E4 被折回、以及为躲二度翻八度）
 *     thinned  被「减到两个音 / 只留旋律」在折叠前删去
 *     merged   与同一时刻同音高的音合并（一个键一刻只能敲一次）
 *   被忽略的事件（只计数，不进列表，也不算丢音错误）
 *     drumNoteOn / orphanOff / closedAtTrackEnd —— 见 midi.js
 */
(function (global) {
  'use strict';

  const NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const nameOf = (m) => NAMES[((m % 12) + 12) % 12] + (Math.floor(m / 12) - 1);

  const KINDS = {
    approx: { label: '变化音近似', side: 'target' },
    clash: { label: '同键冲突', side: 'target' },
    octave: { label: '八度改写', side: 'rewrite' },
    thinned: { label: '简化删去', side: 'rewrite' },
    merged: { label: '同刻合并', side: 'rewrite' }
  };

  function issuesOf(t) {
    const out = [];
    if (t.status === 'merged') out.push('merged');
    else if (t.status === 'thinned') out.push('thinned');
    else if (t.status === 'clash') out.push('clash');
    else {
      if (t.approx) out.push('approx');
      if (t.clash) out.push('clash');
      if (t.octave) out.push('octave');
    }
    return out;
  }

  function detailOf(kind, t, shift) {
    const from = nameOf(t.src) + (shift ? '（移调后 ' + nameOf(t.shifted) + '）' : '');
    switch (kind) {
      case 'approx': return from + ' → ' + nameOf(t.target) + '：九音没有这个音级，就近落键';
      case 'clash': return from + '：与同组另一个音争同一个键，已丢弃这个音（同一个键敲两次会发沙）';
      case 'octave': return from + ' → ' + nameOf(t.target) + '：' + (t.octave > 0 ? '升' : '降') + ' ' + Math.abs(t.octave) + ' 个八度'
        + (t.outRange ? '（原音在 A2–E4 之外）' : '（在范围内，为避开二度/大跳而翻八度）');
      case 'thinned': return from + '：按简化档位在折叠前删去';
      case 'merged': return from + '：与同一时刻同音高的音合并为一次敲击';
      default: return from;
    }
  }

  /**
   * @param {{trace:Array, report:Object}} fit  HandpanFit.adapt 的返回
   * @param {Object|null} ignored               HandpanMidi.parse(...).ignored；非 MIDI 来源传 null
   */
  function build(fit, ignored) {
    const trace = (fit && fit.trace) || [];
    const shift = (fit && fit.report && fit.report.shift) || 0;
    const issues = [];
    const counts = { approx: 0, clash: 0, octave: 0, thinned: 0, merged: 0 };
    let outRange = 0;
    let kept = 0;
    trace.forEach(function (t) {
      if (t.outRange) outRange++;
      if (t.status === 'kept') kept++;
      issuesOf(t).forEach(function (kind) {
        counts[kind]++;
        issues.push({
          kind: kind,
          label: KINDS[kind].label,
          side: KINDS[kind].side,
          time: t.time,
          group: t.group,
          traceIndex: t.index,
          out: t.out,
          src: t.src,
          target: t.target,
          detail: detailOf(kind, t, shift)
        });
      });
    });
    issues.sort(function (a, b) { return a.time - b.time || a.traceIndex - b.traceIndex; });
    return {
      shift: shift,
      inputNotes: trace.length,          // 进入转换的音（已排除被忽略事件）
      keptNotes: kept,                   // 实际输出的音
      outRangeInput: outRange,           // 移调后落在 A2–E4 之外的输入音（输入侧事实）
      counts: counts,
      ignored: ignored ? Object.assign({}, ignored) : null,
      issues: issues
    };
  }

  global.HandpanDiagnose = { build: build, KINDS: KINDS, nameOf: nameOf };
})(typeof window !== 'undefined' ? window : globalThis);
