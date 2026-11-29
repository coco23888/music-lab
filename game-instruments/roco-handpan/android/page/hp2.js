/* 手碟演奏 APP —— 只解开洛克工具箱给出的 ROCOBOX-HP2 文本。
 *
 * 挑调、折叠、压薄都在工具箱 handpan_core.py 里做完了。
 * 这里不移调、不改音高，只把差分音符还原成 {time, midi, dur}。
 * 口径与 洛克工具箱/文档/手碟谱解析说明.md §4 一致。
 */
(function (root) {
  'use strict';

  var PREFIX = 'ROCOBOX-HP2:';
  var PREFIX_RAW = 'ROCOBOX-HP2J:';
  var BASE_MIDI = 60;
  var MAX_UNZIPPED = 512 * 1024 * 8;
  var MAX_NOTES = 20000;
  var KEYS = { 45: 1, 52: 1, 53: 1, 55: 1, 57: 1, 59: 1, 60: 1, 62: 1, 64: 1 };

  function fail(message) {
    var err = new Error(message);
    err.hp2 = true;
    throw err;
  }

  function b64(body) {
    if (!/^[A-Za-z0-9+/]+={0,2}$/.test(body) || body.length % 4 !== 0) {
      fail('base64 解不开，复制时可能断了');
    }
    var bin;
    try { bin = atob(body); } catch (e) { fail('base64 解不开，复制时可能断了'); }
    var out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i) & 255;
    return out;
  }

  function gunzip(bytes) {
    if (typeof DecompressionStream !== 'function') {
      return Promise.reject(new Error('这个环境解不了压缩文本，请更新系统 WebView'));
    }
    var stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    return new Response(stream).arrayBuffer().then(function (buf) {
      return new Uint8Array(buf);
    }).catch(function () {
      fail('解压失败，串可能被截断');
    });
  }

  function notesOf(payload) {
    var bpm = payload.bpm > 0 ? payload.bpm : 120;
    var ppq = payload.ppq || 480;
    var beat = 60 / bpm;
    var rows = payload.notes;
    if (!Array.isArray(rows) || !rows.length) fail('这段谱里没有音符');
    if (rows.length > MAX_NOTES) fail('音符太多');
    var tick = 0;
    var prev = BASE_MIDI;
    var out = [];
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      if (!row || row.length < 3) fail('音符格式不对');
      var dt = row[0];
      var dm = row[1];
      var durTick = row[2];
      if (!Number.isInteger(dt) || !Number.isInteger(dm) || !Number.isInteger(durTick)) {
        fail('音符格式不对');
      }
      tick += dt;
      var midi = prev + dm;
      prev = midi;
      if (!KEYS[midi]) fail('谱里有九音之外的音（' + midi + '），这里不会再折一次');
      out.push({
        time: tick * beat / ppq,
        midi: midi,
        dur: Math.max(0.05, durTick * beat / ppq)
      });
    }
    return out;
  }

  function decodeHp2(text) {
    var raw = String(text || '').trim();
    if (raw.indexOf('ROCOM-HP1') === 0) {
      return Promise.reject(new Error('这是另一套串。请用洛克工具箱「手碟谱解析」复制出来的 ROCOBOX-HP2'));
    }
    var zipped = false;
    var body = '';
    if (raw.indexOf(PREFIX) === 0) {
      zipped = true;
      body = raw.slice(PREFIX.length);
    } else if (raw.indexOf(PREFIX_RAW) === 0) {
      body = raw.slice(PREFIX_RAW.length);
    } else {
      return Promise.reject(new Error('前缀不是 ROCOBOX-HP2'));
    }
    body = body.replace(/\s+/g, '');
    if (!body) return Promise.reject(new Error('串是空的'));

    var packed;
    try { packed = b64(body); } catch (err) { return Promise.reject(err); }

    var unzipped = zipped ? gunzip(packed) : Promise.resolve(packed);
    return unzipped.then(function (data) {
      if (!data || data.length > MAX_UNZIPPED) fail('内容超长');
      var payload;
      try { payload = JSON.parse(new TextDecoder('utf-8').decode(data)); }
      catch (e) { fail('内容不是 JSON'); }
      if (!payload || payload.schema !== 2 || payload.kind !== 'handpan-score') {
        fail('不是 ROCOBOX-HP2 手碟谱');
      }
      var verdict = payload.fit && payload.fit.verdict;
      return {
        title: payload.title || '未命名',
        bpm: payload.bpm > 0 ? payload.bpm : 120,
        ppq: payload.ppq || 480,
        notes: notesOf(payload),
        verdict: verdict && verdict.text ? String(verdict.text) : '',
        level: verdict && verdict.level ? String(verdict.level) : ''
      };
    });
  }

  var api = { decode: decodeHp2, KEYS: KEYS };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.HandpanHp2 = api;
})(typeof window !== 'undefined' ? window : globalThis);
