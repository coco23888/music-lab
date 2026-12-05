// 极简 MIDI(SMF) 解析：只取音符与时值，够演奏用
(function () {
  function varint(d, p) {
    let v = 0, b;
    do { b = d[p++]; v = (v << 7) | (b & 0x7f); } while (b & 0x80);
    return [v, p];
  }

  function parse(buf) {
    const d = new Uint8Array(buf);
    let p = 0;
    const rd = (n) => { let v = 0; for (let i = 0; i < n; i++) v = (v << 8) | d[p + i]; p += n; return v; };
    if (String.fromCharCode(...d.slice(0, 4)) !== 'MThd') throw new Error('不是 MIDI 文件');
    p = 4;
    const hlen = rd(4);
    const fmt = rd(2), ntrk = rd(2), div = rd(2);
    p = 8 + hlen;
    if (div & 0x8000) throw new Error('不支持 SMPTE 时基');

    const notes = [], tempos = [{ tick: 0, us: 500000 }];
    let maxTick = 0;

    for (let t = 0; t < ntrk && p + 8 <= d.length; t++) {
      const id = String.fromCharCode(...d.slice(p, p + 4));
      const len = (d[p + 4] << 24) | (d[p + 5] << 16) | (d[p + 6] << 8) | d[p + 7];
      p += 8;
      const end = p + len;
      if (id !== 'MTrk') { p = end; continue; }

      let tick = 0, run = 0;
      const open = {};
      while (p < end) {
        let dt; [dt, p] = varint(d, p); tick += dt;
        let st = d[p];
        if (st & 0x80) { p++; if (st < 0xf0) run = st; }
        else { st = run; }
        if (st === 0xff) {
          const type = d[p++];
          let l; [l, p] = varint(d, p);
          if (type === 0x51 && l === 3) {
            tempos.push({ tick, us: (d[p] << 16) | (d[p + 1] << 8) | d[p + 2] });
          }
          p += l;
          continue;
        }
        if (st === 0xf0 || st === 0xf7) { let l; [l, p] = varint(d, p); p += l; continue; }

        const hi = st & 0xf0;
        const n1 = d[p++];
        const n2 = (hi === 0xc0 || hi === 0xd0) ? 0 : d[p++];
        if (hi === 0x90 && n2 > 0) {
          open[n1] = open[n1] || [];
          open[n1].push({ tick, vel: n2 });
        } else if (hi === 0x80 || (hi === 0x90 && n2 === 0)) {
          const st2 = open[n1];
          if (st2 && st2.length) {
            const o = st2.shift();
            notes.push({ midi: n1, tick: o.tick, durTick: tick - o.tick, vel: o.vel });
          }
        }
      }
      maxTick = Math.max(maxTick, tick);
      p = end;
    }

    // tick -> ms（按速度表分段积分）
    tempos.sort((a, b) => a.tick - b.tick);
    const seg = [];
    for (let i = 0; i < tempos.length; i++) {
      const cur = tempos[i];
      const prev = seg[seg.length - 1];
      const ms0 = prev ? prev.ms : 0;
      if (prev && prev.tick === cur.tick) { prev.us = cur.us; continue; }
      seg.push({ tick: cur.tick, us: cur.us, ms: prev ? prev.ms + (cur.tick - prev.tick) * prev.us / div / 1000 : 0 });
    }
    const toMs = (tick) => {
      let s = seg[0];
      for (const x of seg) { if (x.tick <= tick) s = x; else break; }
      return s.ms + (tick - s.tick) * s.us / div / 1000;
    };

    const out = notes.map(n => ({ ms: toMs(n.tick), dur: Math.max(60, toMs(n.tick + n.durTick) - toMs(n.tick)), midi: n.midi, vel: n.vel }));
    out.sort((a, b) => a.ms - b.ms);
    return { notes: out, duration: toMs(maxTick), tempo: 60000000 / tempos[0].us };
  }

  window.GIMidi = { parse };
})();
