/* 手碟 · 九音 —— 练习用的纯逻辑（无 DOM，Node 可测）
 *
 * 一条权威时间轴：「谱面时间」= 1× 下从谱面开头算起的秒数。
 * 进度条、A/B 段、寻位、诊断定位全部用它；倍速只影响「实际要听多久」。
 *
 * 总时长的定义（界面上写清楚，避免「元数据 1:07 / 播放器 1:13」那种对不上）：
 *   谱面时长 = 最后一个音的起音 + 它的时值（1×），不含播放结束后的余响。
 *   实际用时 = 谱面时长 ÷ 倍速。
 */
(function (global) {
  'use strict';

  const MIN_LOOP = 0.25;            // A/B 段最短 0.25 s，太短会抖成连击
  const ZOOMS = [3, 5, 8, 12];      // 谱面视野（判定线右侧可见秒数）

  function scoreDuration(notes) {
    let end = 0;
    for (let i = 0; i < notes.length; i++) end = Math.max(end, notes[i].time + (notes[i].dur || 0));
    return end;
  }

  function realDuration(scoreSec, rate) {
    return scoreSec / (rate > 0 ? rate : 1);
  }

  function clamp(t, duration) {
    return Math.max(0, Math.min(duration, t));
  }

  /** 规范化 A/B：夹到 [0, duration]、A>B 时交换、短于 MIN_LOOP 视为无效（返回 null）。 */
  function normalizeLoop(a, b, duration) {
    if (a == null || b == null || !isFinite(a) || !isFinite(b)) return null;
    let lo = clamp(Math.min(a, b), duration);
    let hi = clamp(Math.max(a, b), duration);
    if (hi - lo < MIN_LOOP) return null;
    return { a: lo, b: hi };
  }

  /** 播到 t 时是否该跳回 A（到达 B 即跳；B 恰在谱尾也照样循环）。 */
  function shouldWrap(t, loop) {
    return !!loop && t >= loop.b;
  }

  /** 起播位置：有循环段且起点不在段内时，从 A 开始。 */
  function startPoint(t, loop) {
    if (!loop) return t;
    return t < loop.a || t >= loop.b ? loop.a : t;
  }

  /** 按时间找最近的音（诊断/寻位用）；notes 须已按 time 升序。返回下标或 -1。 */
  function nearestNote(notes, t) {
    if (!notes.length) return -1;
    let lo = 0;
    let hi = notes.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (notes[mid].time < t) lo = mid + 1;
      else hi = mid;
    }
    if (lo > 0 && Math.abs(notes[lo - 1].time - t) <= Math.abs(notes[lo].time - t)) return lo - 1;
    return lo;
  }

  /** 下一个/上一个起音时刻（方向键逐音寻位用）。dir = +1 / -1。 */
  function stepOnset(notes, t, dir) {
    const eps = 0.005;
    if (dir > 0) {
      for (let i = 0; i < notes.length; i++) if (notes[i].time > t + eps) return notes[i].time;
      return null;
    }
    for (let i = notes.length - 1; i >= 0; i--) if (notes[i].time < t - eps) return notes[i].time;
    return null;
  }

  function fmtClock(sec) {
    const s = Math.max(0, Math.round(sec));
    return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
  }

  function fmtPrecise(sec) {
    const v = Math.max(0, sec);
    const m = Math.floor(v / 60);
    return m + ':' + (v - m * 60).toFixed(1).padStart(4, '0');
  }

  global.HandpanPractice = {
    MIN_LOOP: MIN_LOOP,
    ZOOMS: ZOOMS,
    scoreDuration: scoreDuration,
    realDuration: realDuration,
    normalizeLoop: normalizeLoop,
    shouldWrap: shouldWrap,
    startPoint: startPoint,
    nearestNote: nearestNote,
    stepOnset: stepOnset,
    fmtClock: fmtClock,
    fmtPrecise: fmtPrecise
  };
})(typeof window !== 'undefined' ? window : globalThis);
