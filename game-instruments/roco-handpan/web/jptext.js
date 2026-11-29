/* 简谱文本 → 音符。
   认的是 chinese-jianpu-corpus（Caesium-132）那套记法，也是中文简谱最常见的写法：

     1–7      音级（1=do，按大调音阶取半音）
     ,  '     低 / 高八度，可叠加（,,1 是低两个八度）
     前缀     无 = 四分，q = 八分，s = 十六分，d = 三十二分，h = 六十四分，c = 一百二十八分
               （q=quaver、s=semiquaver，是英式命名，不是「快/慢」的缩写）
     .        附点：时值 × 1.5
     -        延长一拍（休止符后面同理，延的是静音）
     ~        连音线：把下一个同音并进前一个，不另起一下
     0        休止
     x        念白（占时间，不出音）
     |        小节线
     1=D      调号（可写 1=#F / 1=bB）；没写就按 1=C4=60

   为什么单独一个文件：网页上「从曲库载入」和「粘贴简谱」都走它，
   解析口径必须和测试里那份一致；渲染（jianpu.js）和播放（player.js）都不掺和。 */
(function (g) {
  'use strict';

  const DEGREE = [0, 2, 4, 5, 7, 9, 11];      // 大调音阶
  const NOTE_RE = /^([qsdhc]*)([,']*)([#b]?)([1-7])([,']*)(\.?)$/;
  const REST_RE = /^([qsdhc]*)(0)(\.?)$/;
  const SPOKEN_RE = /^([qsdhc]*)([,']*)([xX])([,']*)(\.?)$/;
  const KEY_RE = /^1\s*=\s*([#b]?)([A-Ga-g])([#b]?)$/;
  const LETTER = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
  const BASE = { '': 1, q: .5, s: .25, d: .125, h: .0625, c: .03125 };
  const MAX_NOTES = 20000;

  function unitOf(prefix, dotted) {
    const u = BASE[prefix] == null ? 1 : BASE[prefix];
    return dotted ? u * 1.5 : u;
  }

  /** 1=D → 62（D4）。简谱的「1」是调的主音，落在哪个八度由写法决定，这里统一放 4 组。 */
  function tonicOf(letter, accidental) {
    const semi = LETTER[letter.toUpperCase()];
    const acc = accidental === '#' ? 1 : accidental === 'b' ? -1 : 0;
    return 60 + semi + acc;
  }

  function parse(text, opts) {
    opts = opts || {};
    const bpm = opts.bpm > 0 ? opts.bpm : 96;
    const beat = 60 / bpm;
    let tonic = opts.tonic != null ? opts.tonic : 60;

    const raw = String(text == null ? '' : text);
    // 换行拼成一行：曲库是「分段用 | 连接」，手写的多半一行一句
    const body = raw.replace(/\r/g, '').replace(/\n+/g, ' ');

    const notes = [];
    let cursor = 0;          // 拍
    let bars = 0;
    let rests = 0;
    let spoken = 0;
    let ties = 0;
    let skipped = 0;
    let last = null;         // 上一个能「延长」的东西：{note} 或 {rest:true}
    let tiePending = false;
    const unknown = [];

    const tokens = body.split(/\s+/).filter(Boolean);
    for (let i = 0; i < tokens.length; i++) {
      let t = tokens[i];

      // 记谱里偶尔把小节线粘在音符上（"1|"），拆开当两个 token
      if (t !== '|' && t.indexOf('|') >= 0) {
        const parts = t.split(/(\|)/).filter(function (x) { return x !== ''; });
        tokens.splice.apply(tokens, [i, 1].concat(parts));
        t = tokens[i];
      }

      if (t.charAt(0) === '#' && !/[0-9]/.test(t.charAt(1) || '')) continue;   // 注释（#4 是升四度，不是注释）
      const key = KEY_RE.exec(t);
      if (key) { tonic = tonicOf(key[2], key[1] || key[3]); continue; }

      if (t === '|') { bars++; last = null; continue; }
      if (t === '-' || t === '—') {                      // 延长一拍
        if (last && last.note) { last.note.dur += beat; cursor += 1; }   // 「-」是延长一拍，不是一秒；时间轴也要跟着走
        else if (last) cursor += 1;
        continue;
      }
      if (t === '~' || t === '～') { tiePending = true; continue; }
      if (t === '[' || t === ']' || t === '(' || t === ')') continue;   // 三连音括号：语料里没有，见到就忽略

      const note = NOTE_RE.exec(t);
      if (note) {
        const prefix = note[1], acc = note[3], deg = Number(note[4]), dot = note[6] === '.';
        const marks = note[2] + note[5];          // 八度记号可写在数字前后（,6 与 6, 都算低八度）
        const dur = unitOf(prefix, dot);
        const oct = (marks.split("'").length - 1) - (marks.split(',').length - 1);
        const midi = tonic + DEGREE[deg - 1] + 12 * oct + (acc === '#' ? 1 : acc === 'b' ? -1 : 0);
        if (tiePending && last && last.note && last.note.midi === midi) {
          // 连音线：同一个音的两段合成一段，播放上只有一下
          last.note.dur += dur * beat;   // 音符时值按秒记
          cursor += dur;                 // cursor 按拍记
          ties++;
          tiePending = false;
          continue;
        }
        tiePending = false;
        const n = { midi: midi, time: cursor * beat, dur: dur * beat, vel: .8 };
        notes.push(n);
        cursor += dur;
        last = { note: n };
        if (notes.length > MAX_NOTES) throw new Error('音符超过 ' + MAX_NOTES + ' 个，请分段载入');
        continue;
      }

      const rest = REST_RE.exec(t);
      if (rest) {
        const dur = unitOf(rest[1], rest[3] === '.');
        cursor += dur;
        rests++;
        tiePending = false;
        last = { rest: true };
        continue;
      }

      const sp = SPOKEN_RE.exec(t);
      if (sp) {
        const dur = unitOf(sp[1], sp[5] === '.');
        cursor += dur;
        spoken++;
        tiePending = false;
        last = { rest: true };
        continue;
      }

      skipped++;
      if (unknown.length < 8) unknown.push(t);
    }

    /* 曲库里不少谱开头带一段「起拍 / 念白」占位（青花瓷就是 `1 - - x x x 0 x`，
       能空出 4 秒），直接播会以为没声音。只在这种情况下把前面那段掐掉：
       第 1 个音和第 2 个音隔 ≥2.5 拍，而第 2 个音之后是连续的音。 */
    let trimmed = 0;
    if (opts.trimLead !== false && notes.length >= 6) {
      const gap = notes[1].time - notes[0].time;
      let dense = 0;
      for (let i = 1; i < Math.min(notes.length, 8); i++) {
        if (notes[i].time - notes[i - 1].time <= 1.5 * beat) dense++;
      }
      if (gap >= 2.5 * beat && dense >= 4) {
        // 不删那个起拍音，只把中间那段长空压到 1 拍：起拍多半是歌词第一句的第一个字
        const shift = gap - beat;
        for (let i = 1; i < notes.length; i++) notes[i].time -= shift;
        cursor -= shift / beat;
        trimmed = 1;
      }
    }

    let end = 0;
    for (let i = 0; i < notes.length; i++) end = Math.max(end, notes[i].time + notes[i].dur);

    return {
      notes: notes,
      bpm: bpm,
      tonic: tonic,
      beats: cursor,
      trimmed: trimmed,
      duration: Math.max(end, 0),
      bars: bars,
      rests: rests,
      spoken: spoken,
      ties: ties,
      skipped: skipped,
      unknown: unknown
    };
  }

  /** 把解析结果压成一句人话，界面上直接显示，不用再解释一堆参数 */
  function describe(r) {
    const bits = [r.notes.length + ' 个音', (r.duration).toFixed(1) + ' 秒'];
    if (r.bars) bits.push(r.bars + ' 小节');       // 曲库里的转写谱大多没有 `|`，别硬报「0 小节」
    if (r.rests) bits.push(r.rests + ' 个休止');
    if (r.ties) bits.push(r.ties + ' 处连音');
    if (r.spoken) bits.push(r.spoken + ' 处念白');
    if (r.skipped) bits.push('跳过 ' + r.skipped + ' 个认不出的词');
    return bits.join(' · ');
  }

  g.HandpanJpText = { parse: parse, describe: describe, DEGREE: DEGREE, MAX_NOTES: MAX_NOTES };
})(typeof window !== 'undefined' ? window : globalThis);
