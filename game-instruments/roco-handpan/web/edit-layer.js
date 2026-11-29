/* WEB 逐音编辑层：屏蔽 / 移动 / 同键去重。
 *
 * 只做纯数据变换，不碰 DOM，方便在 Node 里直接测（tests/web_edit.test.mjs）。
 * 编辑不改原稿：所有修改都记在 edits（Map<sourceId, {mute?, dt?, midi?}>）里，
 * 每次重算谱面时把折叠结果过一遍 apply()。这样切档位、撤销、另存都能回溯。
 */
(function (global) {
  'use strict';

  const TIME_STEP = 0.01;   // 拖动吸附到 10 ms

  function clampTime(t) {
    return Math.max(0, Math.round(Math.round(t / TIME_STEP) * TIME_STEP * 1000) / 1000);
  }

  /**
   * 把编辑应用到折叠结果上。
   * 屏蔽的音**留在列表里**（带 muted 标记）：谱面要显示它，才能再点回来。
   * @param {Array} notes 折叠后的音（每个带 sourceId）
   * @param {Map} edits sourceId → { mute, dt, midi }
   */
  function apply(notes, edits) {
    if (!edits || !edits.size) return notes;
    const out = new Array(notes.length);
    for (let i = 0; i < notes.length; i++) {
      const note = notes[i];
      const e = note && note.sourceId != null ? edits.get(note.sourceId) : null;
      if (!e) { out[i] = note; continue; }
      const copy = Object.assign({}, note);
      if (e.mute) copy.muted = true;
      if (e.dt) copy.time = clampTime(copy.time + e.dt);
      if (e.midi != null) copy.midi = e.midi;
      out[i] = copy;
    }
    out.sort((a, b) => a.time - b.time || a.midi - b.midi);
    return out;
  }

  /**
   * 同键连击成簇：同一个键上，相邻两下的间隔 <= limit 就归到同一簇（链式，会滚成一长串）。
   * 簇的意义是「这一段手指来不及回到原位」，多长都算一处，而不是两两成对。
   * @returns {Array<{midi:number, notes:Array}>} 只返回长度 >= 2 的簇，按起始时间排序
   */
  function clusters(notes, ms) {
    const limit = Math.max(0, Number(ms) || 0) / 1000;
    if (!limit) return [];
    const byKey = new Map();
    for (const n of notes) {
      if (!n || n.muted || n.sourceId == null || !Number.isFinite(n.time)) continue;
      const arr = byKey.get(n.midi);
      if (arr) arr.push(n); else byKey.set(n.midi, [n]);
    }
    const out = [];
    byKey.forEach((arr, midi) => {
      arr.sort((a, b) => a.time - b.time);
      let cur = [arr[0]];
      for (let i = 1; i < arr.length; i++) {
        if (arr[i].time - arr[i - 1].time <= limit) cur.push(arr[i]);
        else { if (cur.length > 1) out.push({ midi, notes: cur }); cur = [arr[i]]; }
      }
      if (cur.length > 1) out.push({ midi, notes: cur });
    });
    return out.sort((a, b) => a.notes[0].time - b.notes[0].time);
  }

  /** 簇内按「间隔 >= limit」贪心保留：8 连击（间隔 130ms）会留 4 下（0/260/520/780ms）。 */
  function thin(cluster, limit) {
    const ids = [];
    let base = cluster[0];
    for (let i = 1; i < cluster.length; i++) {
      const n = cluster[i];
      if (n.time - base.time <= limit) {
        // 力度更弱的那个让位；力度相同时**保留最早的一下**（音头在拍点上更像谱）
        if ((n.vel || 0) > (base.vel || 0) + 0.001) {
          ids.push(base.sourceId);
          base = n;
        } else {
          ids.push(n.sourceId);
        }
      } else base = n;
    }
    return ids;
  }

  /** 簇内只留一下：力度最大的那个（并列取最早），其余全屏蔽。 */
  function first(cluster) {
    let keep = cluster[0];
    for (const n of cluster) if ((n.vel || 0) > (keep.vel || 0) + 0.001) keep = n;
    const ids = [];
    for (const n of cluster) if (n !== keep) ids.push(n.sourceId);
    return ids;
  }

  /**
   * 每组连击会怎么处理：留着几个、屏蔽哪几个。给界面在**点之前**报数用。
   * @returns {Array<{midi:number, time:number, count:number, keep:number, gone:Array<number>}>}
   */
  function plan(notes, ms, opts) {
    const limit = Math.max(0, Number(ms) || 0) / 1000;
    if (!limit) return [];
    const mode = opts && opts.mode === 'first' ? 'first' : 'thin';
    return clusters(notes, ms).map(c => {
      const gone = mode === 'first' ? first(c.notes) : thin(c.notes, limit);
      const head = c.notes[0], tail = c.notes[c.notes.length - 1];
      return {
        midi: c.midi, time: head.time, end: tail.time,
        span: Math.round((tail.time - head.time) * 1000) / 1000,
        count: c.notes.length, keep: c.notes.length - gone.length, gone: gone,
      };
    });
  }

  /**
   * 同键连击去重。
   * @param {Array} notes 当前可闻的音（带 sourceId）
   * @param {number} ms 窗口：手指回不到同一格的时长
   * @param {{mode?: 'thin'|'first'}} [opts]
   *   thin（默认）＝ 簇内按窗口隔开留下，密度近似「每 limit 一下」，8 连击留 4 下；
   *   first ＝ 每处连击只留一下，8 连击留 1 下。
   * @returns {Array<number>} 要屏蔽的 sourceId（按时间顺序），不直接改数据
   */
  function dedupeSameKey(notes, ms, opts) {
    const ids = [];
    for (const p of plan(notes, ms, opts)) for (const id of p.gone) ids.push(id);
    return ids;
  }

  /**
   * 最密的同键间隔：用来回答「为什么这个窗口一个连击都没找到」。
   * 钢琴 MIDI 里同键重复常常是 180ms（八分音符），150ms 窗口下两两都不相邻，
   * 于是 report 返回 0 簇、按钮看起来「点了没反应」。有这个数就能自动放宽并说明原因。
   * @returns {{gap:number, ms:number, midi:number, at:number}|null} gap 秒，ms 取整毫秒，at 较晚那个音的时间
   */
  function tightest(notes) {
    const byKey = new Map();
    let best = null;
    for (const n of notes) {
      if (!n || n.muted || !Number.isFinite(n.time) || !Number.isFinite(n.midi)) continue;
      const arr = byKey.get(n.midi);
      if (arr) arr.push(n); else byKey.set(n.midi, [n]);
    }
    byKey.forEach((arr, midi) => {
      arr.sort((a, b) => a.time - b.time);
      for (let i = 1; i < arr.length; i++) {
        const gap = arr[i].time - arr[i - 1].time;
        // 浮点误差会让等间隔的一串里「最后一个」看起来最小；带容差比较，留住最早那一处
        if (gap > 1e-4 && (!best || gap < best.gap - 1e-6)) best = { gap: gap, midi: midi, at: arr[i].time };
      }
    });
    return best ? { gap: best.gap, ms: Math.round(best.gap * 1000), midi: best.midi, at: Math.round(best.at * 100) / 100 } : null;
  }

  const AUTO_MAX = 350;      // 自动放宽的上限，和下拉里的「慎用」档齐平：超过它就不再自作主张
  const AUTO_MARGIN = 20;    // 在实测间隔上多给 20ms，刚好把那一串链起来，不牵连更疏的音

  /** 当前窗口太小、需要放宽时返回建议窗口（毫秒）；不需要放宽返回 0。 */
  function nextWindow(notes, ms) {
    const t = tightest(notes);
    if (!t) return 0;
    const next = Math.ceil((t.ms + AUTO_MARGIN) / 10) * 10;
    return next > ms && next <= AUTO_MAX ? next : 0;
  }

  /**
   * 连击去重（带自动放宽窗口）。
   * 先按用户选的窗口做；一个都没找到、而放宽到「最密间隔 + 一档」仍在上限内，就按放宽后的窗口再做一次。
   * @returns {{ms:number, from:number, relaxed:boolean, ids:Array<number>, report:object}}
   */
  function dedupeAuto(notes, ms, opts) {
    const from = Math.max(1, Math.round(Number(ms) || 150));
    let use = from, ids = [], r = null;
    for (let step = 0; step < 4; step++) {
      ids = dedupeSameKey(notes, use, opts);
      r = report(notes, use, opts);
      if (ids.length) break;
      const next = nextWindow(notes, use);
      if (!next) break;
      use = next;
    }
    return { ms: use, from: from, relaxed: use !== from, ids: ids, report: r };
  }

  function summary(edits) {
    let muted = 0, moved = 0;
    if (edits) edits.forEach(e => { if (e.mute) muted++; if (e.dt || e.midi != null) moved++; });
    return { muted, moved, total: muted + moved };
  }

  /** 连击概况：簇数、最长几连、涉及多少音、最长那处多长/按当前策略留几个 */
  function report(notes, ms, opts) {
    const items = plan(notes, ms, opts);
    let longest = null, involved = 0, gone = 0;
    for (const p of items) {
      involved += p.count; gone += p.gone.length;
      if (!longest || p.count > longest.count) longest = p;
    }
    return {
      clusters: items.length, involved, gone,
      longest: longest ? longest.count : 0,
      longestKeep: longest ? longest.keep : 0,
      longestMidi: longest ? longest.midi : null,
      longestSpan: longest ? longest.span : 0,
      longestAt: longest ? longest.time : null,
    };
  }

  global.HandpanEditLayer = { apply, dedupeSameKey, dedupeAuto, nextWindow, tightest, clusters, plan, report, summary, TIME_STEP, AUTO_MAX };
})(typeof window !== 'undefined' ? window : globalThis);
