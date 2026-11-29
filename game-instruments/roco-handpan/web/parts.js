/* 声部（音轨）挑选：多轨 MIDI 里 90% 的音可能都是伴奏。
 *
 * 一首乐队版流行曲导进来，鼓（已跳过）+ 电吉他扫弦 + 贝斯 + 人声，音符数大概
 * 900 : 250 : 100——按「音数」抽稀永远在削伴奏，旋律反而越削越少。手碟只有九音，
 * 折叠之后本来就会把整个伴奏压成「同几个键反复敲」，听感是糊的，不是密的。
 *
 * 这里只做一件事：按 (轨道, 通道) 分组，给每个声部算几个能分辨「旋律/伴奏」的指标，
 * 然后猜一个最像旋律的。猜错没关系——界面上可以手动换，猜中省一次点击。
 *
 * 纯函数，不改输入；不依赖 DOM，Node 里可直接测。
 */
(function (g) {
  'use strict';
  // GM 家族：program 除以 8 得到的段。只用来给下拉加个看得懂的前缀，不必精确到音色名
  const FAMILY = ['钢琴', '色彩打击', '风琴', '吉他', '贝斯', '弦乐', '合奏',
    '铜管', '簧管', '管乐', '合成主音', '合成铺底', '合成效果', '民族', '打击', '音效'];
  const NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const name = m => NAMES[((m % 12) + 12) % 12] + (Math.floor(m / 12) - 1);

  function median(a) {
    if (!a.length) return 0;
    const s = a.slice().sort((x, y) => x - y);
    return s[Math.floor((s.length - 1) / 2)];
  }

  /** 把音符按轨道分组。track 缺失的（老工程、.score 转来的）整体算一个声部。
   *  names 是 MIDI 里的轨名（可选）：比 GM 家族名准，但可能是别的编码的乱码，
   *  只认纯 ASCII 可打印的——乱码宁可退回「轨 3 · 吉他」。 */
  function group(notes, names) {
    const map = new Map();
    for (const n of notes) {
      const key = n.track == null ? 'one' : 'trk' + n.track;
      if (!map.has(key)) map.set(key, { key: key, track: n.track == null ? null : n.track, notes: [] });
      map.get(key).notes.push(n);
    }
    const out = [];
    for (const part of map.values()) {
      const list = part.notes;
      const pitches = list.map(n => n.midi);
      const lo = Math.min.apply(null, pitches);
      const hi = Math.max.apply(null, pitches);
      const t0 = Math.min.apply(null, list.map(n => n.time));
      const t1 = Math.max.apply(null, list.map(n => n.time));
      // 同刻多音 = 和弦。旋律声部几乎全单音，伴奏/扫弦大批同刻叠音
      let stacked = 0;
      const byTime = new Map();
      for (const n of list) {
        const k = Math.round(n.time * 20);   // 50ms 一格，容得下演奏微差
        if (!byTime.has(k)) byTime.set(k, 0);
        byTime.set(k, byTime.get(k) + 1);
      }
      byTime.forEach(c => { if (c > 1) stacked += c; });
      const programs = list.map(n => n.program).filter(p => p != null);
      const program = programs.length ? median(programs) : null;
      out.push({
        key: part.key, track: part.track, channel: list[0].channel, program: program,
        n: list.length, lo: lo, hi: hi, from: t0, to: t1,
        durMed: median(list.map(n => n.dur)),
        poly: stacked / list.length
      });
    }
    out.sort((a, b) => a.from - b.from || (a.track || 0) - (b.track || 0));
    for (const p of out) {
      const family = p.program == null ? null : FAMILY[clamp(Math.floor(p.program / 8), 0, 15)];
      const named = (names && p.track != null) ? String(names[p.track] || '').trim() : '';
      const tag = p.track == null ? '单声部'
        : /^[\x20-\x7e]{2,30}$/.test(named) ? '轨 ' + (p.track + 1) + ' · ' + named
          : '轨 ' + (p.track + 1) + (family ? ' · ' + family : '');
      p.range = name(p.lo) + '–' + name(p.hi);
      p.label = tag + '（' + p.n + ' 音，' + p.range + '）';
    }
    return out;
  }

  /** 越像「单声部旋律」分越高。别追求精确：只要能把扫弦/贝斯压下去就够。 */
  function rate(p, total) {
    let s = (1 - p.poly) * 2.2;                    // 单声部是第一判据
    s += clamp(p.durMed / 0.45, 0, 1) * 1.1;       // 时值长（扫弦/鼓点都是短音）
    s -= clamp((p.hi - p.lo) / 36, 0, 1) * 0.9;    // 跨几个八度的大多是伴奏织体
    if (p.hi < 57) s -= 1.4;                       // 整段都在 A3 以下的，是低音不是旋律
    s += clamp((p.hi - 50) / 24, 0, 1) * 0.35;
    if (p.n > total * 0.5) s -= 0.9;               // 占大半音数的通常是伴奏主体
    if (p.n < 12) s -= 1.2;                        // 十来个音的碎片，多半是和声垫/装饰
    return s;
  }

  /** auto：挑一条最像旋律的；只有一个声部就原样返回 */
  function auto(parts) {
    if (!parts.length) return null;
    if (parts.length === 1) return parts[0].key;
    const total = parts.reduce((s, p) => s + p.n, 0);
    let best = parts[0], bestScore = -Infinity;
    for (const p of parts) {
      const s = rate(p, total);
      if (s > bestScore) { bestScore = s; best = p; }
    }
    return best.key;
  }

  /** 按选择过滤：'all' / 'auto' / 'trk2' / 'trk2,trk4' */
  function pick(notes, choice) {
    if (!choice || choice === 'all') return notes.slice();
    const parts = group(notes);
    let keys;
    if (choice === 'auto') keys = [auto(parts)];
    else keys = String(choice).split(',').map(s => s.trim()).filter(Boolean);
    const want = new Set(keys);
    const keep = notes.filter(n => want.has(n.track == null ? 'one' : 'trk' + n.track));
    // 全部选空了就退回原样，别让人以为文件坏了
    return keep.length ? keep : notes.slice();
  }

  g.HandpanParts = { group: group, rate: rate, auto: auto, pick: pick, FAMILY: FAMILY };
})(typeof window !== 'undefined' ? window : globalThis);
