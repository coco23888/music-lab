#!/usr/bin/env node
/* 校验 P1 补的 14 个和弦型：音级集合是否等于目标和弦，低音是否根音 */
const fs = require("fs");
const { JSDOM } = require("jsdom");
const html = fs.readFileSync(process.argv[2], "utf8");
const js = html.split("<script>")[1].split("</script>")[0];
const w = new JSDOM(html, { runScripts: "outside-only" }).window;
w.eval(js);
const { SHAPES, OPEN } = w.GuitarSynth;

const N = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const ROOT_PC = { E: 4, A: 9 };
// 目标音级（半音，相对 C）
const EXPECT = {
  E7: [4, 8, 11, 2], Em7: [4, 7, 11, 2], Emaj7: [4, 8, 11, 3],
  Esus4: [4, 9, 11], Esus2: [4, 6, 11], Eadd9: [4, 8, 11, 6], E6: [4, 8, 11, 1],
  A7: [9, 1, 4, 7], Am7: [9, 0, 4, 7], Amaj7: [9, 1, 4, 8],
  Asus4: [9, 2, 4], Asus2: [9, 11, 4], Aadd9: [9, 1, 4, 11], A6: [9, 1, 4, 6],
};

let fail = 0;
const ok = (c, m) => { if (!c) { console.log("  FAIL  " + m); fail++; } else console.log("  PASS  " + m); };

for (const [name, want] of Object.entries(EXPECT)) {
  const f = SHAPES[name];
  if (!f) { console.log("  FAIL  " + name + " 不存在"); fail++; continue; }
  ok(f.length === 6 && f.every(x => Number.isInteger(x)), name + " 是 6 个整数");

  const pcs = [], notes = [];
  for (let s = 0; s < 6; s++) {
    if (f[s] < 0) continue;
    const midi = OPEN[s] + f[s];
    pcs.push(midi % 12); notes.push(N[midi % 12] + (Math.floor(midi / 12) - 1));
  }
  const uniq = [...new Set(pcs)].sort((a, b) => a - b);
  const wantU = [...new Set(want)].sort((a, b) => a - b);
  ok(uniq.join(",") === wantU.join(","),
    name + " 音级 = " + uniq.map(p => N[p]).join("/") + "（期望 " + wantU.map(p => N[p]).join("/") + "）");

  // 低音必须是根音
  const bass = Math.min(...notes.map((_, i) => { const s = [...Array(6).keys()].filter(x => f[x] >= 0)[i]; return OPEN[s] + f[s]; }));
  ok(bass % 12 === ROOT_PC[name[0]], name + " 低音 = " + N[bass % 12] + "（应为根音 " + name[0] + "）");

  // 转位型：含 0 / -1 的型不能整体上移（slide 判定靠这个）
  const canSlide = f.every(x => x > 0);
  console.log("        " + name.padEnd(6) + " 指位 " + f.join(" ") + "   " + notes.join(" ") + "   " + (canSlide ? "可整体上移" : "只按原位"));
}

console.log(fail ? "\n有 " + fail + " 项失败" : "\n14 个型全部通过");
process.exit(fail ? 1 : 0);
