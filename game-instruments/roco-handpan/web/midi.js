/* 手碟 · 九音 —— 最小 MIDI 解析
 *
 * 只做网页播放需要的事：把 .mid 变成 [{ midi, time, dur, vel }]（秒）。
 * 支持 format 0 / 1、running status、多段 tempo、note-on 力度 0 当 note-off。
 * 与 tools/autofit.read_midi 同一规范：按 (通道, 音高) 配对，默认跳过第 10 通道（鼓），
 * tempo=0 忽略，轨尾补关未关的音；SMPTE 时基、format 2、division=0、截断/缺状态字节一律报错。
 */
(function (global) {
  'use strict';

  const META = 0xFF;
  const SYSEX = 0xF0;
  const SYSEX_ESC = 0xF7;

  function str(d, p, n) {
    let s = '';
    for (let i = 0; i < n; i++) s += String.fromCharCode(d[p + i]);
    return s;
  }

  function u32(d, p) {
    return ((d[p] << 24) | (d[p + 1] << 16) | (d[p + 2] << 8) | d[p + 3]) >>> 0;
  }

  function u16(d, p) {
    return (d[p] << 8) | d[p + 1];
  }

  /** 变长整数：每字节低 7 位，最高位是「还有下一字节」 */
  function vlq(d, st) {
    let v = 0;
    let b;
    do {
      if (st.i >= d.length) throw new Error('MIDI 数据在变长整数处截断');
      b = d[st.i++];
      v = (v << 7) | (b & 0x7f);
    } while (b & 0x80);
    return v;
  }

  /** tempo 图 → tick 转秒。多段变速时逐段累加，查询用线性扫（音符少，够用） */
  function makeTimeMap(div, tempos) {
    const list = tempos.slice().sort(function (a, b) { return a.tick - b.tick; });
    const segs = [];
    let tick = 0;
    let sec = 0;
    let us = list.length ? list[0].us : 500000;

    for (let i = 0; i < list.length; i++) {
      const t = list[i];
      if (t.tick > tick) {
        sec += ((t.tick - tick) / div) * (us / 1e6);
        tick = t.tick;
      }
      us = t.us;
      segs.push({ tick: tick, sec: sec, us: us });
    }
    if (!segs.length) segs.push({ tick: 0, sec: 0, us: 500000 });

    return function (tk) {
      let last = segs[0];
      for (let i = 1; i < segs.length; i++) {
        if (segs[i].tick <= tk) last = segs[i];
        else break;
      }
      return last.sec + ((tk - last.tick) / div) * (last.us / 1e6);
    };
  }

  /**
   * @param {ArrayBuffer} buffer
   * @returns {{notes:Array, division:number, format:number, bpm:number,
   *            duration:number, trackNames:string[], tempoCount:number}}
   */
  const DRUM_CHANNEL = 9;   // GM 打击乐通道（第 10 通道）；默认跳过，opts.keepDrums 保留

  function parse(buffer, opts) {
    const keepDrums = !!(opts && opts.keepDrums);
    const d = new Uint8Array(buffer);
    if (d.length < 14 || str(d, 0, 4) !== 'MThd') throw new Error('不是 MIDI 文件（缺 MThd 头）');

    const hlen = u32(d, 4);
    const fmt = u16(d, 8);
    const ntrk = u16(d, 10);
    const div = u16(d, 12);

    if (div & 0x8000) throw new Error('SMPTE 时基的 MIDI 暂不支持');
    if (div === 0) throw new Error('MIDI division 为 0，无法换算时间');
    if (fmt === 2) throw new Error('format 2（各轨独立时间线）的 MIDI 暂不支持');

    let p = 8 + hlen;
    const tempos = [];
    const trackNames = [];
    const raw = [];   // { tick, midi, vel, durTick }
    // 被**有意忽略**的事件计数（不是错误）：给转换诊断面板用，口径见 文档/04_网页与APP.md §6
    const ignored = { drumNoteOn: 0, orphanOff: 0, closedAtTrackEnd: 0 };
    let tracks = 0;

    while (tracks < ntrk && p + 8 <= d.length) {
      // 有些文件中间夹着非 MTrk 块，往后找
      if (str(d, p, 4) !== 'MTrk') {
        p += 4;
        continue;
      }
      const len = u32(d, p + 4);
      const end = p + 8 + len;
      if (end > d.length) throw new Error('MIDI 轨道长度超出文件（文件被截断）');
      const st = { i: p + 8 };
      let tick = 0;
      let status = 0;
      const pending = new Map();   // 通道*128+音高 → [{tick, vel}] 先进先出
      const programs = new Array(16).fill(0);

      while (st.i < end) {
        tick += vlq(d, st);
        if (st.i >= end) break;

        let b = d[st.i];

        if (b === META) {
          st.i++;
          const type = d[st.i++];
          const mlen = vlq(d, st);
          if (type === 0x51 && mlen === 3) {
            const us = (d[st.i] << 16) | (d[st.i + 1] << 8) | d[st.i + 2];
            if (us > 0) tempos.push({ tick: tick, us: us });
          } else if (type === 0x03 && mlen > 0) {
            const name = str(d, st.i, Math.min(mlen, 48)).trim();
            // 按轨号存，不是 push：某轨没写名字时 push 会错位，把贝斯的「finger bass」
            // 挂到人声轨上。稀疏数组，取不到就是 undefined。
            if (name) trackNames[tracks] = name;
          } else if (type === 0x2F) {
            st.i += mlen;
            break;
          }
          st.i += mlen;
          continue;
        }

        if (b === SYSEX || b === SYSEX_ESC) {
          st.i++;
          st.i += vlq(d, st);
          continue;
        }

        // running status：数据字节沿用上一个 status
        if (b & 0x80) {
          status = b;
          st.i++;
        } else if (!status) {
          throw new Error('MIDI 缺少状态字节（文件损坏）');
        }

        const hi = status & 0xF0;
        const n1 = d[st.i];
        if (hi === 0xC0 || hi === 0xD0) {
          if (hi === 0xC0) programs[status & 0x0F] = n1;
          st.i += 1;
          continue;
        }
        const n2 = d[st.i + 1];
        st.i += 2;
        if (st.i > end) throw new Error('MIDI 事件越过轨道末尾（文件损坏）');
        const ch = status & 0x0F;
        if (hi !== 0x80 && hi !== 0x90) continue;
        if (ch === DRUM_CHANNEL && !keepDrums) {
          if (hi === 0x90 && n2 > 0) ignored.drumNoteOn++;
          continue;
        }
        const slot = ch * 128 + n1;

        if (hi === 0x90 && n2 > 0) {
          if (!pending.has(slot)) pending.set(slot, []);
          pending.get(slot).push({ tick: tick, vel: n2, program: programs[ch] });
        } else {
          const q = pending.get(slot);
          if (q && q.length) {
            const on = q.shift();
            raw.push({ tick: on.tick, midi: n1, vel: on.vel, durTick: tick - on.tick, track: tracks, channel: ch, program: on.program });
          } else {
            ignored.orphanOff++;
          }
        }
      }

      // 没收到 note-off 的音，按轨尾收掉
      pending.forEach(function (q, slot) {
        const midi = slot % 128;
        q.forEach(function (on) {
          ignored.closedAtTrackEnd++;
          raw.push({ tick: on.tick, midi: midi, vel: on.vel, durTick: Math.max(1, tick - on.tick), track: tracks, channel: Math.floor(slot / 128), program: on.program });
        });
      });

      tracks++;
      p = end;
    }

    // 与 tools/autofit.read_midi 同一口径：按 tick 排序、同 tick 取后写的、tick 0 没有就补 120 BPM
    tempos.sort(function (a, b) { return a.tick - b.tick; });
    if (!tempos.length || tempos[0].tick > 0) tempos.unshift({ tick: 0, us: 500000 });
    const toSec = makeTimeMap(div, tempos);

    const notes = raw
      .map(function (n, index) {
        const t = toSec(n.tick);
        const dur = toSec(n.tick + n.durTick) - t;
        return {
          midi: n.midi,
          sourceId: index, track: n.track, channel: n.channel, program: n.program,
          time: Math.max(0, t),
          dur: Math.max(0.03, dur),
          vel: Math.min(1, n.vel / 127)
        };
      })
      .sort(function (a, b) { return a.time - b.time || a.midi - b.midi; });

    let duration = 0;
    notes.forEach(function (n) { duration = Math.max(duration, n.time + n.dur); });

    return {
      notes: notes,
      division: div,
      format: fmt,
      // 参考 BPM = tick 0 处生效的速度（同 tick 多个取最后一个）；变速已体现在 time 里
      bpm: Math.round(60000000 / tempos.filter(function (t) { return t.tick === 0; }).pop().us * 100) / 100,
      duration: duration,
      trackNames: trackNames,
      tempoCount: tempos.length,
      ignored: ignored
    };
  }

  global.HandpanMidi = { parse: parse, DRUM_CHANNEL: DRUM_CHANNEL };
})(typeof window !== 'undefined' ? window : globalThis);
