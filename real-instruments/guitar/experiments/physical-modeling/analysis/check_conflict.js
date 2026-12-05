#!/usr/bin/env node
/* 同弦冲突体检：同一时刻（GROUP_TOL 内）同一根弦被分到两个不同的品 =
   真手按不出来（1 弦不可能同时按 7 品和 12 品）。
   用法：node check_conflict.js [页面] [POP909目录] [最小MIDI号] [最大MIDI号]
   退出码 1 = 发现冲突。 */
const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");

const page = process.argv[2] || path.join(__dirname, "../web/guitar_synth.html");
const songsDir = process.argv[3] || "F:/Test/_datasets/POP909";
const lo = +(process.argv[4] || 1), hi = +(process.argv[5] || 909);

const html = fs.readFileSync(page, "utf8");
const js = html.split("<script>")[1].split("</script>")[0];
class Node {
  constructor() {
    this.gain = { value: 1, setTargetAtTime() {}, setValueAtTime() {}, linearRampToValueAtTime() {}, cancelScheduledValues() {} };
    this.frequency = { value: 0 }; this.Q = { value: 0 }; this.threshold = { value: 0 }; this.ratio = { value: 0 };
  }
  connect(n) { return n; } disconnect() {} start() {} stop() {}
}
const w = new JSDOM(html, { runScripts: "outside-only" }).window;
w.AudioContext = class {
  constructor() { this.sampleRate = 44100; this.currentTime = 0; this.destination = new Node(); }
  resume() {} createGain() { return new Node(); } createBiquadFilter() { return new Node(); }
  createDynamicsCompressor() { return new Node(); } createBufferSource() { return new Node(); }
  createBuffer() { return { copyToChannel() {}, getChannelData() { return new Float32Array(10); } }; }
};
w.TextDecoder = TextDecoder;
w.eval(js);
const G = w.GuitarSynth;
const GROUP_TOL = 0.05;

const songs = JSON.parse(fs.readFileSync(path.join(songsDir, "songs_cn.json"), "utf8"));
let groups = 0, bad = 0, badSongs = 0, notes = 0, placed = 0, gripAll = 0, gripNamed = 0, skipped = 0;
const samples = [];

for (const s of songs) {
  const id = +s.id;
  if (id < lo || id > hi) continue;
  const file = path.join(songsDir, s.midi);
  if (!fs.existsSync(file)) continue;
  let doc;
  try {
    const b = fs.readFileSync(file);
    const ab = b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);
    doc = G.parseMidi(ab);
  } catch (e) { console.log("  ! 解析失败 " + s.id + " " + e.message); continue; }
  const opts = doc.tracks.map(G.defaultOpt);
  const lists = G.collectPlayLists(doc.tracks, opts);
  const plucks = lists.plucks;
  if (!plucks.length) continue;
  const capo = G.chooseCapo(plucks);
  const th = G.thinMode(plucks, "play");
  const fing = G.assignFingerings(th, capo, true, true, null, doc.beats);
  notes += th.length;
  placed += fing.place.filter(Boolean).length;
  skipped += fing.skipped;
  gripAll += fing.grips.length;
  gripNamed += fing.grips.filter(g => g.name).length;

  let songBad = 0;
  let i = 0;
  while (i < th.length) {
    const t0 = th[i].s; let j = i;
    while (j + 1 < th.length && th[j + 1].s - t0 < GROUP_TOL) j++;
    const byStr = new Map();
    for (let k = i; k <= j; k++) {
      const p = fing.place[k]; if (!p) continue;
      if (!byStr.has(p.s)) byStr.set(p.s, []);
      byStr.get(p.s).push({ f: p.f, n: p.n });
    }
    groups++;
    let hit = false;
    for (const [str, arr] of byStr) {
      const frets = [...new Set(arr.map(x => x.f))];
      if (frets.length > 1 || arr.length > 1) {
        hit = true;
        if (samples.length < 12)
          samples.push(`${s.id} ${s.title}  t=${t0.toFixed(3)}  弦${6 - str}=${arr.map(x => "品" + x.f + "/" + x.n).join(" ")}`);
      }
    }
    if (hit) { bad++; songBad++; }
    i = j + 1;
  }
  if (songBad) { badSongs++; }
}

console.log(`\n扫描 ${lo}–${hi}：${groups} 组，${notes} 音，冲突组 ${bad}（${(100 * bad / Math.max(1, groups)).toFixed(2)}%），涉及 ${badSongs} 首`);
console.log(`落位覆盖 ${placed}/${notes} = ${(100 * placed / Math.max(1, notes)).toFixed(2)}%；命名手型 ${gripNamed}/${gripAll} = ${(100 * gripNamed / Math.max(1, gripAll)).toFixed(1)}%；被丢的音 ${skipped}`);
for (const s of samples) console.log("  " + s);
process.exit(bad ? 1 : 0);
