/* 手碟 · 九音 —— 文本谱 IO
 *
 * 一个模块管三件事：把文本读成音符、把音符写回文本、分享串的编解码。
 *
 * 为什么合在一处：手碟页面和工具箱（没有内置曲目、全靠用户导入）都要
 * 「粘贴就能弹」。解析器只能有一份，否则两边对同一段文本的行为会慢慢分叉。
 * 所以它取代了原来的 score.js —— 那个只服务内置曲目。
 *
 * 分享串对外只有一种：ROCOBOX-HP2（网页 / 工具箱 / 抓包工具箱 / APP 全收它）。
 * 旧串 ROCOM-HP1 仍然解（历史消息、别人手机里存的），但不再产出。
 *
 * 简谱文本（.score）格式，一行一个音：
 *   <拍位> <音> [力度] [时值(拍)]
 * 音可以写：音名 C4 / F#3 / Bb4、MIDI 数字 60、键位字母 T Y U F G H J K B
 * 同一拍位写多行就是和弦。规范为 handpan-score 2：首行 `# handpan-score 2`，
 * 必须有 `# bpm: N`；拍位按这个恒定 bpm 算（变速已折进拍位）。旧版谱直接拒绝。
 */
(function (global) {
  'use strict';

  const KEYS = [45, 52, 53, 55, 57, 59, 60, 62, 64];   // A2 E3 F3 G3 A3 B3 C4 D4 E4
  const KEY_SET = new Set(KEYS);
  const NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const PC = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
  const NAME_RE = /^([A-Ga-g])([#b♯♭]?)(-?\d+)$/;
  // 游戏内九个键位字母
  const KEY_LETTER = { t: 60, y: 62, u: 64, f: 52, g: 53, h: 55, j: 57, k: 59, b: 45 };

  const PREFIX = 'ROCOM-HP1:';        // 旧格式，只读不再产出
  const PREFIX_RAW = 'ROCOM-HP1J:';   // 浏览器没有 CompressionStream 时的降级
  // 唯一对外格式。结构和 HP1 一模一样，只是 schema=2 且必须带 kind。
  // APP 只认 HP2，所以产出端全部走 toHp2；HP1 保留在读取端（fromHp1），
  // 历史消息和旧文件还得能打开。
  const HP2_PREFIX = 'ROCOBOX-HP2:';
  const HP2_PREFIX_RAW = 'ROCOBOX-HP2J:';
  const HP2_KIND = 'handpan-score';
  const PPQ = 480;
  const BASE_MIDI = 60;               // 第一个音的 dp 相对 C4
  const MAX_BYTES = 64 * 1024;
  const MAX_HP2_BYTES = 8 * MAX_BYTES;   // HP2 可能带 meta/fit，放宽但仍要有上限

  const DEFAULT_BPM = 100;
  const DEFAULT_VEL = 0.85;
  const DEFAULT_DUR_BEATS = 0.9;

  function nameOf(midi) {
    return NAMES[((midi % 12) + 12) % 12] + (Math.floor(midi / 12) - 1);
  }

  /* ---------- 文本 → 音符 ---------- */

  function toMidi(token) {
    const m = NAME_RE.exec(token);
    if (m) {
      let pc = PC[m[1].toUpperCase()];
      if (m[2] === '#' || m[2] === '♯') pc += 1;
      if (m[2] === 'b' || m[2] === '♭') pc -= 1;
      return (parseInt(m[3], 10) + 1) * 12 + pc;
    }
    if (/^\d+$/.test(token)) return parseInt(token, 10);
    const key = KEY_LETTER[token.toLowerCase()];
    return key === undefined ? null : key;
  }

  const BPM_RE = /^#\s*bpm\s*[:：=]\s*([\d.]+)\s*$/i;
  const MAGIC = '# handpan-score 2';

  function fail(message) {
    const err = new Error(message);
    err.score = true;
    throw err;
  }

  /* handpan-score 2（与 tools/score_format.py 同一规范）：
       第一处非空行必须是 `# handpan-score 2`；`# bpm: N` 必须出现且只出现一次；
       拍位以该 bpm 为恒定速度（原曲变速已折进拍位）；第一条普通注释当标题；
       音符行 <拍位> <音> [力度] [时值(拍)]，任何一行认不出就整段拒绝（不跳过、不猜）。
     opts.bpm 只用于**显式覆盖**播放速度。返回 { notes, bpm, title } */
  function parseScore(text, opts) {
    const lines = String(text == null ? '' : text).split(/\r?\n/);
    const first = lines.map(function (l) { return l.trim(); }).filter(Boolean)[0];
    if (first !== MAGIC) fail('不是 handpan-score 2 文本谱（第一行应为「' + MAGIC + '」，旧版谱不再支持）');

    let bpm = null;
    let title = '';
    const rows = [];
    lines.forEach(function (raw, index) {
      const line = raw.trim();
      const at = '第 ' + (index + 1) + ' 行';
      if (!line || line === MAGIC) return;
      if (line.charAt(0) === '#') {
        const bm = BPM_RE.exec(line);
        if (bm) {
          if (bpm !== null) fail(at + '：bpm 重复');
          bpm = parseFloat(bm[1]);
          if (!(bpm > 0)) fail(at + '：bpm 必须为正数');
          return;
        }
        if (!title) title = line.replace(/^#+\s*/, '').split(/[（(]/)[0].trim();
        return;
      }
      const parts = line.split('#')[0].trim().split(/\s+/);
      if (parts.length < 2 || parts.length > 4) fail(at + '：应为 <拍位> <音> [力度] [时值]');
      const beatPos = Number(parts[0]);
      const midi = toMidi(parts[1]);
      const vel = parts[2] === undefined ? 1 : Number(parts[2]);
      const dur = parts[3] === undefined ? null : Number(parts[3]);
      if (!isFinite(beatPos) || !isFinite(vel) || (dur !== null && !(dur > 0))) fail(at + '：数字解析失败');
      if (midi === null) fail(at + '：认不出这个音 ' + parts[1]);
      rows.push({ at: beatPos, midi: midi, vel: vel, dur: dur });
    });
    if (bpm === null) fail('缺少「# bpm: 数字」');
    if (opts && opts.bpm > 0) bpm = opts.bpm;

    const beat = 60 / bpm;
    const notes = rows.map(function (r) {
      return {
        midi: r.midi,
        time: r.at * beat,
        dur: (r.dur !== null ? r.dur : DEFAULT_DUR_BEATS) * beat,
        vel: Math.min(1, Math.max(0.05, r.vel))
      };
    });
    notes.sort(function (a, b) { return a.time - b.time || a.midi - b.midi; });
    return { notes: notes, bpm: bpm, title: title };
  }

  /* ---------- 音符 → 文本 ---------- */

  function formatScore(notes, meta) {
    meta = meta || {};
    const bpm = meta.bpm > 0 ? meta.bpm : DEFAULT_BPM;
    const beat = 60 / bpm;
    const rows = notes.map(function (n) {
      return {
        at: n.time / beat,
        name: nameOf(Math.round(n.midi)),
        vel: n.vel == null ? DEFAULT_VEL : n.vel,
        dur: (n.dur > 0 ? n.dur : DEFAULT_DUR_BEATS * beat) / beat
      };
    });
    rows.sort(function (a, b) { return a.at - b.at; });

    const head = [
      MAGIC,
      '# bpm: ' + bpm,
      '# ' + (meta.title || '未命名'),
      '# 手碟 · 九音 导出 · ' + notes.length + ' 音'
        + ' · 格式 <拍位> <音> [力度] [时值(拍)]'
    ];
    if (meta.credit) head.splice(3, 0, '# ' + meta.credit);
    // 来源 / 处理参数 / 用户填写的作者与许可：原样逐行写成注释（空的不写；不推断版权）
    (meta.lines || []).forEach(function (line) {
      const text = String(line == null ? '' : line).replace(/[\r\n]+/g, ' ').trim();
      if (text) head.push('# ' + text);
    });

    const body = rows.map(function (r) {
      return r.at.toFixed(3).padStart(7) + '  ' + r.name.padEnd(4)
        + '  ' + r.vel.toFixed(2) + '  ' + r.dur.toFixed(2);
    });
    return head.join('\n') + '\n\n' + body.join('\n') + '\n';
  }

  /* ---------- ROCOM-HP1 ---------- */

  function canZip() {
    return typeof CompressionStream === 'function' && typeof DecompressionStream === 'function';
  }

  function b64Of(u8) {
    let bin = '';
    const CH = 0x8000;
    for (let i = 0; i < u8.length; i += CH) {
      bin += String.fromCharCode.apply(null, Array.prototype.slice.call(u8, i, i + CH));
    }
    return btoa(bin);
  }

  function bytesOf(b64) {
    const bin = atob(b64);
    const u8 = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
    return u8;
  }

  function pipe(bytes, stream) {
    return new Response(new Blob([bytes]).stream().pipeThrough(stream)).arrayBuffer();
  }

  function gzipBytes(u8) {
    return pipe(u8, new CompressionStream('gzip')).then(function (b) { return new Uint8Array(b); });
  }

  function concatBytes(chunks, total) {
    const out = new Uint8Array(total);
    let offset = 0;
    for (let i = 0; i < chunks.length; i++) {
      out.set(chunks[i], offset);
      offset += chunks[i].byteLength;
    }
    return out;
  }

  function settle(p) {
    return p.then(function () {}, function () {});
  }

  /* 流式解压，边读边计数：超过 maxBytes 立刻 abort —— 否则一段几十 KB 的
     压缩炸弹能把手机标签页直接撑爆。以前这里是一次性 pipeThrough 再检查长度，
     等拿到 arrayBuffer 时内存已经吃进去了。 */
  function gunzipBytes(u8, maxBytes) {
    const stream = new DecompressionStream('gzip');
    const writer = stream.writable.getWriter();
    const reader = stream.readable.getReader();
    const writeP = writer.write(u8).then(function () { return writer.close(); });
    settle(writeP);

    function shutDown() {
      return Promise.all([settle(writer.abort()), settle(reader.cancel())]);
    }

    function stopOversize() {
      const err = new Error('谱子超过上限（解压后 ' + Math.round(maxBytes / 1024) + ' KB）');
      err.oversize = true;
      return shutDown().then(function () { throw err; });
    }

    function readAll(chunks, total) {
      return reader.read().then(function (part) {
        if (part.done) {
          return writeP.then(function () { return concatBytes(chunks, total); },
            function () { return concatBytes(chunks, total); });
        }
        const chunk = part.value;
        const next = total + chunk.byteLength;
        if (next > maxBytes) return stopOversize();
        chunks.push(chunk);
        return readAll(chunks, next);
      });
    }

    return readAll([], 0).then(function (plain) {
      return plain;
    }, function (err) {
      return shutDown().then(function () { throw err; });
    });
  }

  function unzipOrFail(bytes, maxBytes, rawHint) {
    if (!canZip()) return Promise.reject(new Error(rawHint));
    return gunzipBytes(bytes, maxBytes).catch(function (e) {
      if (e && e.oversize) throw e;
      throw new Error('解压失败，串可能被截断了');
    });
  }

  /* 编码：与 tools/score_codec.py 的 encode() 逐字段对齐（差分时间 / 差分音高） */
  function rowsOf(notes, bpm) {    const beat = 60 / bpm;
    let prevT = 0;
    let prevM = 0;
    return notes.map(function (n, i) {
      const t = Math.round(n.time / beat * PPQ);
      const m = Math.round(n.midi);
      const dur = Math.max(1, Math.round((n.dur > 0 ? n.dur : beat) / beat * PPQ));
      const row = [t - prevT, m - (i ? prevM : BASE_MIDI), dur];
      prevT = t;
      prevM = m;
      return row;
    });
  }

  function pack(payload, prefix, prefixRaw) {
    const bytes = new TextEncoder().encode(JSON.stringify(payload));
    if (!canZip()) return Promise.resolve(prefixRaw + b64Of(bytes));
    return gzipBytes(bytes).then(function (gz) { return prefix + b64Of(gz); });
  }

  /** 旧格式，**页面不再产出**。留着是因为 tests/web_hp2.test.mjs 要拿一串真 HP1
   *  验证「APP 拒收旧串」，以及要给老版本页面留一条回退路。新代码一律 toHp2。 */
  function toHp1(notes, meta) {
    meta = meta || {};
    const bpm = meta.bpm > 0 ? meta.bpm : DEFAULT_BPM;
    return pack({
      schema: 1,
      title: meta.title || '未命名',
      credit: meta.credit || '',
      bpm: Math.round(bpm),
      ppq: PPQ,
      notes: rowsOf(notes, bpm)
    }, PREFIX, PREFIX_RAW);
  }

  /* HP2 = 唯一对外格式。解码端（android/page/hp2.js）会硬校验 schema=2 和
     kind，并且**不会再折一次九音**：音不在九音上就直接报错。所以调用方必须
     传已经折好的音（player.audible()），别拿原始 MIDI 直接导。 */
  function toHp2(notes, meta) {
    meta = meta || {};
    const bpm = meta.bpm > 0 ? meta.bpm : DEFAULT_BPM;
    return pack({
      schema: 2,
      kind: HP2_KIND,
      title: meta.title || '未命名',
      credit: meta.credit || '',
      bpm: Math.round(bpm),
      ppq: PPQ,
      notes: rowsOf(notes, bpm)
    }, HP2_PREFIX, HP2_PREFIX_RAW);
  }

  /* 解码：校验比编码严格。超出九音就报错停下，不静默折叠 —— 静默改音
     会让人以为谱子是对的，实际弹出来是另一首。 */
  function unpack(text, prefix, prefixRaw, label, check, maxBytes) {
    const cap = maxBytes || MAX_BYTES;
    const raw = String(text || '').trim();
    let body = '';
    let zipped = true;
    if (raw.indexOf(prefix) === 0) body = raw.slice(prefix.length);
    else if (raw.indexOf(prefixRaw) === 0) { body = raw.slice(prefixRaw.length); zipped = false; }
    else return Promise.reject(new Error('前缀不是 ' + label));

    const b64 = body.replace(/\s+/g, '');
    if (!b64) return Promise.reject(new Error('串是空的'));
    if (!/^[A-Za-z0-9+/=]+$/.test(b64)) return Promise.reject(new Error('这段不是 base64，复制时可能断了'));
    if (b64.length > 4 * cap) return Promise.reject(new Error('串太长，不像一份手碟谱'));

    let bytes;
    try { bytes = bytesOf(b64); } catch (e) { return Promise.reject(new Error('base64 解不开')); }

    const head = zipped
      ? unzipOrFail(bytes, cap, '这个浏览器不支持解压，让对方用 ' + prefixRaw + ' 不压缩格式')
      : Promise.resolve(bytes);

    return head.then(function (plain) {
      if (plain.length > cap) throw new Error('谱子超过上限');
      let payload;
      try { payload = JSON.parse(new TextDecoder().decode(plain)); }
      catch (e) { throw new Error('内容不是 JSON'); }

      check(payload);
      if (!Array.isArray(payload.notes) || !payload.notes.length) throw new Error('这份谱里没有音符');

      const bpm = Number(payload.bpm) > 0 ? Number(payload.bpm) : DEFAULT_BPM;
      const ppq = Number(payload.ppq) > 0 ? Number(payload.ppq) : PPQ;
      const beat = 60 / bpm;

      let t = 0;
      let m = BASE_MIDI;
      const notes = payload.notes.map(function (row, i) {
        const dt = Number(row[0]) || 0;
        const dp = Number(row[1]) || 0;
        if (dt < 0) throw new Error('时间乱序：第 ' + (i + 1) + ' 个音');
        t += dt;
        m += dp;
        if (!KEY_SET.has(m)) {
          throw new Error('第 ' + (i + 1) + ' 个音 ' + nameOf(m) + ' 不在九音上');
        }
        const dur = Number(row[2]) > 0 ? Number(row[2]) : ppq;
        return { midi: m, time: t / ppq * beat, dur: dur / ppq * beat, vel: DEFAULT_VEL };
      });

      return {
        notes: notes,
        bpm: bpm,
        title: payload.title || '',
        credit: payload.credit || '',
        ppq: ppq
      };
    });
  }

  function fromHp1(text) {
    return unpack(text, PREFIX, PREFIX_RAW, 'ROCOM-HP1', function (p) {
      if (p.schema !== 1) throw new Error('版本不支持（schema=' + p.schema + '）');
    });
  }

  /** HP2 是唯一对外格式，网页自己产出也读它（别人发回来要能打开）。 */
  function fromHp2(text) {
    return unpack(text, HP2_PREFIX, HP2_PREFIX_RAW, 'ROCOBOX-HP2', function (p) {
      if (p.schema !== 2 || p.kind !== HP2_KIND) throw new Error('不是 ROCOBOX-HP2 手碟谱');
    }, MAX_HP2_BYTES);
  }

  function detect(text) {
    const s = String(text || '').trim();
    if (!s) return null;
    if (s.indexOf(PREFIX) === 0 || s.indexOf(PREFIX_RAW) === 0) return 'hp1';
    if (s.indexOf(HP2_PREFIX) === 0 || s.indexOf(HP2_PREFIX_RAW) === 0) return 'hp2';
    return 'score';
  }

  global.HandpanIO = {
    KEYS: KEYS,
    PPQ: PPQ,
    prefix: PREFIX,
    prefixRaw: PREFIX_RAW,
    hp2Prefix: HP2_PREFIX,
    hp2PrefixRaw: HP2_PREFIX_RAW,
    nameOf: nameOf,
    toMidi: toMidi,
    detect: detect,
    SCORE_MAGIC: MAGIC,
    parseScore: parseScore,
    formatScore: formatScore,
    toHp1: toHp1,
    fromHp1: fromHp1,
    toHp2: toHp2,
    fromHp2: fromHp2,
    canZip: canZip
  };
})(typeof window !== 'undefined' ? window : globalThis);
