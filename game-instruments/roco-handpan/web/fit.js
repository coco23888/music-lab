/* 手碟 · 九音适配器
 *
 * 把任意 MIDI 折进 9 个音位，比「就近挑八度」多做三件事：
 *
 *   1. 先挑调      —— 整曲移到 C 大调 / A 小调，黑键就没了（跑调的根源是调号，不是折叠）
 *   2. 整组折叠    —— 同一时刻的几个音当一个和弦一起算，不让它们撞到同一个键
 *   3. 罚二度      —— 二度听起来发糊，能给一个音挪八度就挪（A3+B3 → A2+B3）
 *
 * 另外可以「压薄」和弦：duet 留最低+最高，melody 只留最高音——在折叠**之前**按原音高挑，
 * 避免折叠后的「最高音」变成伴奏（与 tools/autofit.py 同一规则）。
 * 手碟一个人两只手，实测三音和弦只占 2.6%，压薄主要是为了让复杂曲子能弹下来。
 *
 * 对外只有 HandpanFit.adapt(notes, opts)。
 */
(function (global) {
  'use strict';

  const KEYS = [45, 52, 53, 55, 57, 59, 60, 62, 64];
  const NATURAL_PCS = new Set([0, 2, 4, 5, 7, 9, 11]);       // C 大调音级
  const SAME_MOMENT = 0.03;                                   // 同一次击打的容差（秒）
  /* 与 autofit._new_moment / _q 同一公式：秒差按微秒取整、代价量化到 1e-9，
     消掉两种语言浮点加法顺序带来的 1 ulp 差（恰好 30 ms 的边界、平手的排布）。 */
  const newMoment = (at, anchor) => anchor === null ||
    Math.floor((at - anchor) * 1e6 + 0.5) > Math.floor(SAME_MOMENT * 1e6 + 0.5);
  const q = (x) => Math.floor(x * 1e9 + 0.5) / 1e9;

  const CLASH = 1000;        // 两个音抢同一个键
  const MINOR_2ND = 80;
  const MAJOR_2ND = 40;
  const LEAP_WEIGHT = 0.6;   // 组间跳进权重
  const OCTAVE_DEV = 20;     // 擅自挪一个八度的代价（见下）
  const MAX_OPTIONS = 64;    // 单组候选上限，防止变化音多的和弦把 DP 撑爆

  /* 为什么要有 OCTAVE_DEV：
     E 和 A 在九音里各有两个八度，单音永远「有得选」。如果只按组间跳进做 DP，
     整体会被往中间音区拉平——本来好好的小星星 E4 会被挪成 E3，旋律线整个塌下来。
     所以偏离原音高要收钱，但要比小二度（80）便宜一个量级，
     这样「为躲半音而翻八度」仍然划算，单纯想减少跳进则不划算。 */

  const pcOf = (midi) => ((midi % 12) + 12) % 12;
  const isNatural = (midi) => NATURAL_PCS.has(pcOf(midi));

  /* ---------- 1. 挑调 ---------- */

  function pickTranspose(pitches) {
    let bestShift = 0;
    let bestCost = Infinity;
    for (let shift = -13; shift <= 3; shift++) {
      let offKey = 0;
      for (const midi of pitches) if (!isNatural(midi + shift)) offKey++;
      const cost = offKey * 10 + Math.abs(shift) * 0.05;
      if (cost < bestCost - 1e-9) {
        bestCost = cost;
        bestShift = shift;
      }
    }
    return bestShift;
  }

  /* ---------- 2. 分组 ---------- */

  /** 把音按「同一时刻」聚成簇，回的是每簇在 notes 里的下标。 */
  const clusterMerged = new WeakMap();

  function clusterOnsets(notes) {
    const order = notes.map((_, i) => i).sort((a, b) => notes[a].time - notes[b].time);
    const clusters = [];
    let anchor = null;
    for (const i of order) {
      const at = notes[i].time;
      if (newMoment(at, anchor)) {
        clusters.push([]);
        anchor = at;
      }
      clusters[clusters.length - 1].push(i);
    }
    for (const cluster of clusters) {
      cluster.sort((a, b) => notes[a].midi - notes[b].midi);
      // 一个键在一个时刻只能敲一次：同音高的重复（多轨叠同一旋律、导出器重复写入、
      // 30 ms 内的快速重击）并成一次。不去重会同时污染两处：撞音虚高，
      // 而且重复音让间距变 0，把本来存在的二度掩盖掉。与 autofit.cluster_onsets 一致。
      let keep = 0;
      const merged = [];      // [被合并的下标, 留下的下标]——给 adapt 的 trace 用，不影响折叠
      for (let i = 0; i < cluster.length; i++) {
        if (keep === 0 || notes[cluster[i]].midi !== notes[cluster[keep - 1]].midi) {
          cluster[keep++] = cluster[i];
        } else {
          // 留力度最大的那个（平手留先出现的），与 autofit.cluster_notes 同一规则
          const kept = cluster[keep - 1];
          const cur = cluster[i];
          if (notes[cur].vel > notes[kept].vel) {
            cluster[keep - 1] = cur;
            merged.forEach((pair) => { if (pair[1] === kept) pair[1] = cur; });
            merged.push([kept, cur]);
          } else {
            merged.push([cur, kept]);
          }
        }
      }
      clusterMerged.set(cluster, merged);
      cluster.length = keep;
    }
    return clusters;
  }

  /* ---------- 3. 八度分配 ---------- */

  /** 一个音能落在哪些键上。自然音级给全部同名音位；变化音给最近的 4 个当退路。 */
  function optionsFor(midi) {
    const same = KEYS.filter((key) => (key - midi) % 12 === 0);
    if (same.length) return same;
    return KEYS.slice()
      .sort((a, b) => Math.abs(a - midi) - Math.abs(b - midi))
      .slice(0, 4);
  }

  /** 这组键有多难听：抢键最严重，小二度次之，大二度再次，三度以上不管。 */
  function voicingCost(voicing) {
    if (voicing.length < 2) return 0;
    const ordered = voicing.slice().sort((a, b) => a - b);
    let cost = 0;
    for (let i = 1; i < ordered.length; i++) {
      if (ordered[i] === ordered[i - 1]) cost += CLASH;
    }
    for (let i = 1; i < ordered.length; i++) {
      const gap = ordered[i] - ordered[i - 1];
      if (gap === 1) cost += MINOR_2ND;
      else if (gap === 2) cost += MAJOR_2ND;
    }
    return cost;
  }

  /** 整组的代价：组内协和 + 每个音偏离原音高多少。
   *  voicing 的位置与 cluster 一一对应（cluster 里已按音高排过序）。 */
  function layerCost(voicing, cluster, notes, shift) {
    let cost = voicingCost(voicing);
    for (let p = 0; p < voicing.length; p++) {
      cost += Math.abs(voicing[p] - (notes[cluster[p]].midi + shift)) / 12 * OCTAVE_DEV;
    }
    return q(cost);
  }

  /** 一组的全部排布（位置与簇内音符一一对应）。
   *  每加一个音就裁到 MAX_OPTIONS：变化音的音有 4 个候选键位，6 音和弦就是
   *  4^6 = 4096 种，留到最后裁，DP 的层间比较会变成 4096×4096×层数。
   *  排序键必须与 Python 侧 autofit.voicing_options 一致（协和 + 偏离）。 */
  function voicingsFor(cluster, notes, shift) {
    let states = [[]];
    for (const i of cluster) {
      const options = optionsFor(notes[i].midi + shift);
      const next = [];
      for (const state of states) for (const key of options) next.push(state.concat(key));
      states = next.length > MAX_OPTIONS
        ? next.sort((a, b) => layerCost(a, cluster, notes, shift) - layerCost(b, cluster, notes, shift))
          .slice(0, MAX_OPTIONS)
        : next;
    }
    return states;
  }

  /** 沿时间轴做 DP：每层挑一个排布，层内看协和、层间看旋律跳进。
   *
   *  性能：一首 6000 音、500 个变化音的原始谱，朴素写法要 3 秒以上，
   *  在浏览器里点一下就是三秒白屏。三处改动把它压到十分之一：
   *    1. `ordered` 预排序 —— 原来每比较一对就 sort 两遍；
   *    2. 平行数组代替 Map —— 千万次 `for (const [k, v] of map)` 每次都要分一个数组；
   *    3. 下界跳过 —— 跳进恒为正，(前分数 + 本层代价) 已经不低于当前最优的组合
   *       不可能更优。判据只做「跳过」不做「截断」，遍历顺序与旧版完全相同，
   *       所以平手时选中的历史也不变，Python 那边的对拍结果不受影响。
   */
  function fitAcross(clusters, notes, shift, contour) {
    contour = contour || 0;
    const keyOf = (voicing) => voicing.join(',');
    const layers = clusters.map((cluster) => voicingsFor(cluster, notes, shift));
    const costs = layers.map((layer, level) =>
      layer.map((voicing) => layerCost(voicing, clusters[level], notes, shift)));
    /* key 仍用**原始** voicing 生成：两组排序后相同，可能把同一个键分给了
       不同的原音，偏离代价不同，不能合并。 */
    const ordered = layers.map((layer) => layer.map((v) => v.slice().sort((a, b) => a - b)));

    let keys = [];
    let vs = [];
    let raws = [];
    let sc = [];
    for (let k = 0; k < layers[0].length; k++) {
      keys.push(keyOf(layers[0][k]));
      vs.push(ordered[0][k]);
      raws.push(layers[0][k]);
      sc.push(costs[0][k]);
    }

    const parents = [];
    for (let level = 1; level < layers.length; level++) {
      const layer = layers[level];
      const ord = ordered[level];
      const cost = costs[level];
      const nKeys = [];
      const nVs = [];
      const nRaws = [];
      const nSc = [];
      const parent = new Map();
      // 实验：最高声部方向代价（与 autofit.fit_sequence 的 contour 同一规则）
      const top = (c) => notes[c[c.length - 1]].midi;
      const want = Math.sign(top(clusters[level]) - top(clusters[level - 1]));

      for (let k = 0; k < layer.length; k++) {
        const mine = ord[k];
        const mineCost = cost[k];
        let best = Infinity;
        let bestKey = null;

        for (let j = 0; j < sc.length; j++) {
          if (sc[j] + mineCost >= best) continue;   // 见上面第 3 条
          const prev = vs[j];
          let leap;
          if (prev.length === mine.length) {
            let sum = 0;
            for (let i = 0; i < mine.length; i++) sum += Math.abs(mine[i] - prev[i]);
            leap = sum / mine.length;
          } else {
            let closest = Infinity;
            for (let p = 0; p < mine.length; p++) {
              for (let q = 0; q < prev.length; q++) {
                const d = Math.abs(mine[p] - prev[q]);
                if (d < closest) closest = d;
              }
            }
            leap = closest;
          }
          let pen = 0;
          if (contour && want) {
            const got = Math.sign(layer[k][layer[k].length - 1] - raws[j][raws[j].length - 1]);
            if (got === -want) pen = contour;
            else if (got === 0) pen = contour / 2;
          }
          const total = q(sc[j] + mineCost + leap * LEAP_WEIGHT + pen);
          if (total < best) {
            best = total;
            bestKey = keys[j];
          }
        }

        const key = keyOf(layer[k]);
        nKeys.push(key);
        nVs.push(mine);
        nRaws.push(layer[k]);
        nSc.push(best);
        parent.set(key, bestKey);
      }

      keys = nKeys;
      vs = nVs;
      raws = nRaws;
      sc = nSc;
      parents.push(parent);
    }

    let tail = null;
    let tailScore = Infinity;
    for (let j = 0; j < sc.length; j++) {
      if (sc[j] < tailScore) {
        tailScore = sc[j];
        tail = keys[j];
      }
    }

    const path = [tail.split(',').map(Number)];
    for (let level = parents.length - 1; level >= 0; level--) {
      tail = parents[level].get(tail);
      path.push(tail.split(',').map(Number));
    }
    return path.reverse();
  }


  /* ---------- 4. 压薄 ---------- */

  /** 折叠**之前**按原音高压薄（簇内下标已按音高升序）：melody 留原始最高音，duet 留最低+最高。
   *  与 tools/autofit.thin_groups 一致。这只是「最高声部」近似，不是旋律提取。 */
  function thinCluster(cluster, mode) {
    if (mode === 'melody') return [cluster[cluster.length - 1]];
    if (mode === 'duet' && cluster.length > 1) return [cluster[0], cluster[cluster.length - 1]];
    return cluster;
  }

  /* ---------- 3.5 同键去重 ---------- */

  /** 一组里两个音抢同一个键时只留一个：离键最近的优先（八度偏离小），平手留靠前的。
   *  返回保留下来的**组内下标**，顺序升序。
   *  与 tools/autofit.drop_clashes 同一规则：折叠是多对一的，无解时 DP 会硬塞两个音进同一个键，
   *  播放时同键两次触发（每音带 ±1.5 音分微抖）就是拍频/梳状滤波 = 沙沙声。 */
  function clashSurvivors(group, voicing, shift) {
    const best = new Map();          // 键 → {pos, dev}
    voicing.forEach((key, pos) => {
      const dev = Math.abs(key - (group[pos] + shift));
      const cur = best.get(key);
      if (cur === undefined || dev < cur.dev) best.set(key, { pos: pos, dev: dev });
    });
    return Array.from(best.values()).sort((a, b) => a.pos - b.pos).map((x) => x.pos);
  }

  /* ---------- 体检 ---------- */

  function inspect(voicings) {
    let notes = 0;
    let chords = 0;
    let minor = 0;
    let major = 0;
    let clash = 0;
    for (const voicing of voicings) {
      notes += voicing.length;
      // 二度按去重后的音高算：重复音会让间距变 0，把真二度吃掉。
      const ordered = Array.from(new Set(voicing)).sort((a, b) => a - b);
      if (ordered.length >= 2) {
        chords++;
        // 半音和大二度差一个量级：前者是金属盘子互相打拍子，后者只是厚
        let gap = Infinity;
        for (let i = 1; i < ordered.length; i++) gap = Math.min(gap, ordered[i] - ordered[i - 1]);
        if (gap === 1) minor++;
        else if (gap === 2) major++;
      }
      if (new Set(voicing).size < voicing.length) clash++;
    }
    return { onsets: voicings.length, notes, chords, minor, major, sour: minor + major, clash };
  }

  /* ---------- 对外 ---------- */

  /**
   * @param {Array<{midi:number,time:number,dur:number,vel?:number}>} rawNotes
   * @param {{simplify?: 'full'|'duet'|'melody', transpose?: number|null, active?: boolean}} opts
   * @returns {{notes: Array, report: Object}}
   */
  function adapt(rawNotes, opts) {
    const options = opts || {};
    // 局部修改只替换区间内起音，防止全曲 DP 的连锁变化改到区间外。
    if (options.regions && options.regions.length && !options.regionPass) {
      const result = options.baseFolded || adapt(rawNotes, { ...options, regions: [] });
      for (const region of options.regions) {
        const local = adapt(rawNotes, { ...options, regions: [region], regionPass: true, transpose: result.report.shift });
        const inside = n => n.time >= region.a && n.time < region.b;
        result.notes = result.notes.filter(n => !inside(n)).concat(local.notes.filter(inside));
        result.trace = result.trace.map((t, i) => inside(t) ? local.trace[i] : t);
      }
      result.notes.sort((a, b) => a.time - b.time || a.midi - b.midi);
      result.trace.forEach(t => { t.out = -1; });
      result.notes.forEach((n, i) => { result.trace[n.traceIndex].out = i; });
      const groups = clusterOnsets(result.notes);
      Object.assign(result.report, inspect(groups.map(group => group.map(i => result.notes[i].midi))));
      result.report.offKey = result.trace.filter(t => t.status === 'kept' && t.approx).length;
      result.report.dropped = result.trace.filter(t => t.status === 'clash').length;
      result.report.sourPct = result.report.chords ? Math.round(result.report.minor / result.report.chords * 100) : 0;
      return result;
    }
    const simplify = options.simplify || 'full';
    const active = options.active !== false;
    const source = rawNotes.map((note, index) => ({
      ...note,
      sourceId: note.sourceId == null ? index : note.sourceId,
      midi: Math.round(note.midi),
      time: note.time,
      dur: note.dur || 0.25,
      vel: note.vel == null ? 0.8 : note.vel,
      src: Math.round(note.midi)
    }));

    if (!source.length) {
      return { notes: [], trace: [], report: { shift: 0, offKey: 0, onsets: 0, notes: 0, chords: 0, sour: 0, clash: 0, dropped: 0 } };
    }

    const pitches = source.map((note) => note.midi);
    const shift = active
      ? (options.transpose == null ? pickTranspose(pitches) : options.transpose)
      : 0;
    const offKey = active ? pitches.filter((midi) => !isNatural(midi + shift)).length : 0;

    const fullClusters = clusterOnsets(source);
    const raw = inspect(fullClusters.map((cluster) => cluster.map((i) => source[i].midi)));
    const arrangement = active && global.HandpanArrange && global.HandpanArrange.modes.includes(simplify)
      ? global.HandpanArrange.select(source, options) : null;
    const clusters = active ? fullClusters.map(cluster => arrangement
      ? cluster.filter(i => arrangement.keep.has(i)) : thinCluster(cluster, simplify)) : fullClusters;
    const nonempty = clusters.filter(cluster => cluster.length);
    const fittedNonempty = active && nonempty.length ? fitAcross(nonempty, source, shift, options.contour || 0) : [];
    let layer = 0;
    const fitted = clusters.map(cluster => !active ? cluster.map(i => source[i].midi)
      : cluster.length ? fittedNonempty[layer++] : []);
    /* 同键去重：折叠无解时 DP 会把两个音塞进同一个键，这里只留离键近的那个 */
    const survivors = fitted.map((voicing, index) =>
      clashSurvivors(clusters[index].map((i) => source[i].midi), voicing, shift));
    const voicings = fitted.map((voicing, index) => survivors[index].map((pos) => voicing[pos]));
    let clashGroups = 0;
    let droppedNotes = 0;
    fitted.forEach((voicing, index) => {
      if (new Set(voicing).size < voicing.length) clashGroups++;
      droppedNotes += voicing.length - survivors[index].length;
    });
    const after = inspect(voicings);

    /* trace：输入的**每一个**音各一条，记录它在转换里真实发生了什么（只记能追踪到的事实）：
         status  kept    → 输出了，target 是落下的键
                 merged  → 与同一时刻（30 ms 内）同音高的音合并，只敲一次
                 thinned → 被「减到两个音 / 只留旋律」在折叠前删去
         shifted = 原音高 + 整曲移调；approx = 移调后仍是变化音、只能就近落键；
         octave  = 落键与移调后音高相差的八度数（只对非近似音有意义）；
         outRange = 移调后音高不在 A2–E4（九音输入范围）之外——这是输入侧事实，不是错误。 */
    const trace = source.map((note, i) => ({
      index: i, group: -1, status: 'merged', src: note.src, time: note.time,
      shifted: note.src + shift, target: null, out: -1,
      approx: active && !isNatural(note.src + shift),
      outRange: note.src + shift < KEYS[0] || note.src + shift > KEYS[KEYS.length - 1]
    }));
    fullClusters.forEach((cluster, index) => {
      const kept = new Set(clusters[index]);
      cluster.forEach((i) => {
        trace[i].group = index;
        if (!kept.has(i)) trace[i].status = 'thinned';
      });
    });
    // clusterOnsets 去掉的同刻同音高重复：精确记录在 clusterMerged 里
    fullClusters.forEach((cluster, index) => {
      (clusterMerged.get(cluster) || []).forEach((pair) => {
        trace[pair[0]].group = index;
        trace[pair[0]].mergedInto = pair[1];
      });
    });

    const out = [];
    clusters.forEach((cluster, index) => {
      const voicing = voicings[index];
      const keys = assignKeys(cluster.map((i) => source[i]), voicing, shift);
      cluster.forEach((i, position) => {
        const note = source[i];
        const key = keys[position];
        if (key == null) {
          // 同键去重丢掉的那一个：键被同组另一个更贴近的音占了
          trace[i].status = 'clash';
          trace[i].clash = true;
          return;
        }
        trace[i].status = 'kept';
        trace[i].target = key;
        trace[i].octave = trace[i].approx ? 0 : Math.round((key - trace[i].shifted) / 12);
        trace[i].out = out.length;
        out.push({
          midi: key,
          time: note.time,
          dur: note.dur,
          vel: note.vel,
          src: note.src,
          transposed: key - note.src,
          traceIndex: i,
          sourceId: note.sourceId,
          role: arrangement ? arrangement.roles[i] : null,
          track: note.track, channel: note.channel, program: note.program
        });
      });
    });

    return {
      notes: out,
      trace: trace,
      report: {
        shift: shift,
        offKey: offKey,
        onsets: after.onsets,
        notes: after.notes,
        chords: after.chords,
        minor: after.minor,
        major: after.major,
        sour: after.sour,
        sourPct: after.chords ? Math.round((after.minor / after.chords) * 100) : 0,
        // clash = 折叠无解的组数（去重前，诊断用）；dropped = 实际丢掉的重复触发数
        clash: clashGroups,
        dropped: droppedNotes,
        rawChords: raw.chords,
        rawSour: raw.sour,
        simplified: simplify
      }
    };
  }

  /** 把排布里的键分回原音符：音级对得上的先配对，剩下的就近补，压薄后被丢掉的位置给 null。 */
  function assignKeys(notes, voicing, shift) {
    const pool = voicing.slice();
    const picked = notes.map(() => null);
    notes.forEach((note, index) => {
      const wanted = note.midi + shift;
      const hit = pool.findIndex((key) => (key - wanted) % 12 === 0);
      if (hit >= 0) {
        picked[index] = pool[hit];
        pool.splice(hit, 1);
      }
    });
    notes.forEach((note, index) => {
      if (picked[index] != null || !pool.length) return;
      const wanted = note.midi + shift;
      let best = 0;
      for (let i = 1; i < pool.length; i++) {
        if (Math.abs(pool[i] - wanted) < Math.abs(pool[best] - wanted)) best = i;
      }
      picked[index] = pool[best];
      pool.splice(best, 1);
    });
    return picked;
  }

  global.HandpanFit = {
    adapt: adapt,
    pickTranspose: pickTranspose,
    clusterOnsets: clusterOnsets,
    voicingCost: voicingCost,
    KEYS: KEYS,
    // 内部步骤，给 tools 里的对拍脚本用（Python autofit.fit_sequence 的对照物）
    _fitAcross: fitAcross
  };
})(typeof window !== 'undefined' ? window : globalThis);
