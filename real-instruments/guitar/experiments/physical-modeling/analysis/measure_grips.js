#!/usr/bin/env node
/* 和弦型 / 指位 / 品数上限 的可复现测量（不用浏览器，jsdom + 音频桩）
 *
 * 用法:  node measure_grips.js <web/guitar_synth.html> <a.mid> [b.mid ...] [--mf 19] [--nf 16] [--cap 10]
 *   --mf N   内部绝对品上限 MAX_FRET（2026-11-30 起默认 19；给 15 可复现改前的旧行为）
 *   --nf N   指板绘制列数 NF（只影响能画到哪，不影响分配；默认 16）
 *   --cap N  给"和弦型最高绝对品"加上限 N（产品里已有 GRIP_MAX_ABS=10，这里用于对比其它取值）
 * 依赖:  npm i jsdom
 *
 * 输出每首曲子:
 *   - 默认选轨下的拨弦数、自动变调夹
 *   - 和弦型命中率（窗口级）、未命中窗口按“性质”分类（<3 个音级 / sus4 / 7 / add9 …）
 *   - 按下去的音在各品区的占比、命名和弦型的最高指位
 *   - 变调夹 0 / 自动 / 5 下的 折返数、无法分配数
 * 口径说明:
 *   “窗口”= assignFingerings 里每次真正调用 matchShape 的次数（当前手型还能罩住时不会尝试），
 *   所以窗口数会随命中率变化；比较命中率时请同时看窗口数。
 */
const fs = require("fs");
const { JSDOM } = require("jsdom");

const args = process.argv.slice(2);
const opt = (k) => { const i = args.indexOf(k); if (i < 0) return null; const v = args[i + 1]; args.splice(i, 2); return v; };
const NF = opt("--nf"), MF = opt("--mf"), CAP = opt("--cap");
const [htmlPath, ...midis] = args;
if (!htmlPath || !midis.length) { console.log(fs.readFileSync(__filename, "utf8").split("*/")[0]); process.exit(1); }

let js = fs.readFileSync(htmlPath, "utf8").split("<script>")[1].split("</script>")[0];
// --nf 只改「绘制列数」NF；--mf 改「内部绝对品上限」MAX_FRET。2026-11-30 起两者已解耦。
if (NF) js = js.replace(/const NF=\d+,/, "const NF=" + NF + ",");
if (MF) js = js.replace(/MAX_FRET=\d+/, "MAX_FRET=" + MF);
const probe = "const hit=matchShape(win,capo,prevMax,canon,maxEx,ctxName,key);";
const instrumented = js.includes(probe);
if (instrumented) js = js.replace(probe, probe + "(window.__log=window.__log||[]).push({win:win.slice(),hit:!!hit,name:hit&&hit.name});");
else console.warn("！找不到 matchShape 调用点，命中率统计跳过（代码结构变了，请更新 probe）");
if (CAP) {
  const a = "let cost=0.45*maxAbs+";
  if (js.includes(a)) js = js.replace(a, `if(capo+maxAbs>${CAP})continue;` + a);
  else console.warn("！找不到 cost 行，--cap 未生效");
}

class Node { constructor() { this.gain = { value: 1, setTargetAtTime() {}, setValueAtTime() {}, linearRampToValueAtTime() {}, cancelScheduledValues() {} }; this.frequency = { value: 0 }; this.Q = { value: 0 }; this.threshold = { value: 0 }; this.ratio = { value: 0 }; } connect(n) { return n; } disconnect() {} start() {} stop() {} }
const w = new JSDOM(fs.readFileSync(htmlPath, "utf8"), { runScripts: "outside-only" }).window;
w.AudioContext = class { constructor() { this.sampleRate = 44100; this.currentTime = 0; this.destination = new Node(); } resume() {} createGain() { return new Node(); } createBiquadFilter() { return new Node(); } createDynamicsCompressor() { return new Node(); } createBufferSource() { return new Node(); } createBuffer() { return { copyToChannel() {}, getChannelData() { return new Float32Array(10); } }; } };
w.TextDecoder = TextDecoder;
w.eval(js);
const G = w.GuitarSynth;

/* 给“未命中窗口”起名用的小型和弦识别（只做统计，不进产品） */
const PCN = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const QU = [["", [0, 4, 7]], ["m", [0, 3, 7]], ["7", [0, 4, 7, 10]], ["maj7", [0, 4, 7, 11]], ["m7", [0, 3, 7, 10]], ["sus4", [0, 5, 7]], ["sus2", [0, 2, 7]], ["dim", [0, 3, 6]], ["add9", [0, 2, 4, 7]], ["6", [0, 4, 7, 9]]];
function chordOf(ps) {
  const wt = Array(12).fill(0); ps.forEach((n) => wt[n % 12]++);
  const bass = Math.min(...ps); let best = "", bs = 0.9;
  for (let r = 0; r < 12; r++) for (const [q, iv] of QU) {
    let sc = 0, hit = 0;
    for (let pc = 0; pc < 12; pc++) { const k = iv.indexOf((pc - r + 12) % 12); if (k >= 0) { sc += wt[pc]; if (wt[pc] > 0) hit++; } else sc -= 0.7 * wt[pc]; }
    sc -= 0.4 * (iv.length - hit); if (r === bass % 12) sc += 0.6; if (q !== "" && q !== "m") sc -= /^(sus|dim)/.test(q) ? 0.55 : 0.25;
    if (sc > bs) { bs = sc; best = PCN[r] + q; }
  }
  return best;
}
const pct = (arr, f) => (arr.length ? (100 * arr.filter(f).length / arr.length).toFixed(0) + "%" : "-");

for (const p of midis) {
  const b = fs.readFileSync(p);
  const doc = G.parseMidi(b.buffer.slice(b.byteOffset, b.byteOffset + b.length));
  const { plucks, slaps } = G.collectPlayLists(doc.tracks, doc.tracks.map(G.defaultOpt));
  const capo = G.chooseCapo(plucks), th = G.thinMode(plucks, "play");
  w.__log = [];
  const a = G.assignFingerings(th, capo, true, true);
  const L = w.__log || [], hit = L.filter((x) => x.hit), miss = L.filter((x) => !x.hit);
  const mq = {};
  miss.forEach((x) => {
    const pcs = new Set(x.win.map((m) => m % 12)).size;
    const nm = pcs < 3 ? "不足3个音级" : (chordOf(x.win) || "无法命名");
    const q = nm.replace(/^[A-G]#?/, "") || "大三和弦"; mq[q] = (mq[q] || 0) + 1;
  });
  const fr = a.place.filter(Boolean).map((x) => x.f).filter((f) => f > 0);          // 按下去的音（相对变调夹的品）
  // 音高校验：落位的实际发声 vs 折回后的谱面音高。差八度 = 降八度选项造成的；差半音 = 假命中
  let tot = 0, octShift = 0, pcBad = 0;
  for (let k = 0; k < th.length; k++) {
    const p = a.place[k]; if (!p) continue; tot++;
    const want = G.foldMidi(th[k].n, capo), d = p.n - want;
    if (d === 0) continue;
    if (Math.abs(d) % 12 === 0) octShift++; else pcBad++;
  }
  // 超出指板可见窗口的音：窗口覆盖相对 0..NF-1（绝对 capo..capo+NF-1）
  const beyond = a.place.filter(Boolean).filter((x) => x.f > G.NF - 1).length;
  // 只算和弦型本身的按法；fingers 里 mel=1 的是容错落位的旋律音，不属于型
  const named = a.grips.filter((g) => g.name);
  const nabs = named.map((g) => {
    const own = g.fingers.filter((f) => !f.mel).map((f) => f.f);
    return own.length ? capo + Math.max(...own) : null;
  }).filter((x) => x != null);
  // 手位大跳：相邻有按品的组，中心相差 >5 品
  let jumps = 0, prev = null;
  for (let i = 0; i < th.length;) {
    let j = i; while (j + 1 < th.length && th[j + 1].s - th[i].s < 0.03) j++;
    const ff = []; for (let k = i; k <= j; k++) if (a.place[k] && a.place[k].f > 0) ff.push(a.place[k].f);
    if (ff.length) { const c = (Math.min(...ff) + Math.max(...ff)) / 2; if (prev !== null && Math.abs(c - prev) > 5) jumps++; prev = c; }
    i = j + 1;
  }
  const rows = [0, capo, 5].filter((c, i, arr) => arr.indexOf(c) === i).map((c) => { const r = G.assignFingerings(th, c, true, false); return `capo${c}: 折返${r.folded} 无法分配${r.skipped}`; });

  console.log(`\n== ${p.split(/[\\/]/).pop()}  [NF=${G.NF} MAX_FRET=${G.MAX_FRET}${CAP ? " 指位上限" + CAP : ""}]`);
  console.log(`   默认选轨: 拨弦 ${plucks.length}，拍击 ${slaps.length}；自动变调夹 = ${capo}`);
  if (instrumented) {
    console.log(`   和弦型命中: ${hit.length}/${L.length} 个窗口 = ${L.length ? (100 * hit.length / L.length).toFixed(0) : 0}%；命中的和弦名 ${new Set(hit.map((x) => x.name)).size} 种`);
    console.log(`   未命中窗口性质: ${Object.entries(mq).sort((x, y) => y[1] - x[1]).map(([q, c]) => q + "×" + c).join("  ") || "无"}`);
  }
  console.log(`   按下的音 ${fr.length} 个: 1–5品 ${pct(fr, (f) => f <= 5)}｜6–7品 ${pct(fr, (f) => f >= 6 && f <= 7)}｜8–9品 ${pct(fr, (f) => f >= 8 && f <= 9)}｜≥10品 ${pct(fr, (f) => f >= 10)}｜最高 ${fr.length ? Math.max(...fr) : "-"} 品`);
  console.log(`   命名和弦型 ${named.length} 个: 最高指位 ${nabs.length ? Math.max(...nabs) : "-"} 品，≥8品占 ${pct(nabs, (x) => x >= 8)}`);
  console.log(`   逐音指法(不用和弦型): ${rows.join(" | ")}；手位大跳(>5品) ${jumps} 次；当前无法分配 ${a.skipped}`);
  console.log(`   超出可见窗口(相对 >${G.NF - 1} 品，指板画不到): ${beyond} 个音`);
  console.log(`   音高校验(${tot} 个落位): 与折回后谱面一致 ${tot - octShift - pcBad}，差八度 ${octShift}，差半音 ${pcBad}${pcBad ? "  ← 假命中！" : ""}`);
}
