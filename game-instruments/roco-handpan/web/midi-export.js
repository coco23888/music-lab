/* 标准 MIDI 导出：固定 tempo，秒时间轴往返误差不超过半 tick。 */
(function (g) {
  'use strict';
  function encode(notes) {
    const events = [];
    for (const n of notes) {
      if (!Number.isFinite(n.time) || !Number.isFinite(n.dur) || !Number.isFinite(n.midi)) throw new Error('音符数据无效');
      const at = Math.max(0, Math.round(n.time * 960));
      const pitch = Math.max(0, Math.min(127, Math.round(n.midi)));
      const velocity = Math.max(1, Math.min(127, Math.round((n.vel == null ? .8 : n.vel) * 127)));
      events.push({ at, data: [0x90, pitch, velocity] }, { at: at + Math.max(1, Math.round(n.dur * 960)), data: [0x80, pitch, 0] });
    }
    events.sort((a, b) => a.at - b.at || a.data[0] - b.data[0] || a.data[1] - b.data[1]);
    const track = [0, 255, 81, 3, 7, 161, 32];
    let prev = 0;
    const vlq = value => { const bytes = [value & 127]; while ((value = Math.floor(value / 128))) bytes.unshift((value & 127) | 128); return bytes; };
    for (const e of events) { track.push(...vlq(e.at - prev), ...e.data); prev = e.at; }
    track.push(0, 255, 47, 0);
    const size = track.length;
    return new Uint8Array([77,84,104,100,0,0,0,6,0,0,0,1,1,224,77,84,114,107,
      size >>> 24, (size >>> 16) & 255, (size >>> 8) & 255, size & 255, ...track]);
  }
  g.HandpanMidiExport = { encode };
})(typeof window !== 'undefined' ? window : globalThis);
