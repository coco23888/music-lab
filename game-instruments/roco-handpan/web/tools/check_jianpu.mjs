/* 简谱排版 / 跟弹判定自检（纯逻辑，不需要浏览器）
 *
 *   node tools/check_jianpu.mjs
 *
 * 覆盖：时值档位、休止补齐、和弦竖排、八度点、分行分页、SVG 可生成，
 * 以及判定的窗口边界、漏判、多敲、seek 跳过。
 * 排版是纯函数，画之前就能验——不用起服务、不用截图。
 */
import { readFileSync } from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const WEB = path.resolve(HERE, '..');
const ROOT = path.resolve(WEB, '..');

const sandbox = {
  window: {}, console, Math, Date, JSON, TextDecoder, TextEncoder,
  Uint8Array, ArrayBuffer, Blob
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);

for (const file of ['io.js', 'jianpu.js', 'judge.js']) {
  vm.runInContext(readFileSync(path.join(WEB, file), 'utf8'), sandbox, { filename: file });
}

const J = sandbox.HandpanJianpu;
const Judge = sandbox.HandpanJudge;

let pass = 0;
const failures = [];
function ok(cond, name) {
  if (cond) pass++;
  else failures.push(name);
}
function near(a, b, tol) {
  return Math.abs(a - b) <= (tol == null ? 1e-6 : tol);
}

/* ---------- 1. 小星星：真实 .score，八分音符应有 1 条下划线 ---------- */

const tw = sandbox.HandpanIO.parseScore(readFileSync(path.join(ROOT, 'scores', 'twinkle.score'), 'utf8'));
const s = J.build(tw.notes, { bpm: tw.bpm });

ok(s.totalNotes === tw.notes.length, '小星星：音数与谱面一致');
ok(s.bpm === 96, '小星星：bpm 96');
ok(s.barsPerLine === 4 && s.perLine === 64, '每行 4 小节 = 64 格（16 分音符格）');

const firstNote = s.lines[0].cells.find((c) => !c.rest);
ok(firstNote && firstNote.dur.under === 1, '0.5 拍的音 = 八分音符，1 条下划线');
ok(firstNote && firstNote.dur.dots === 0, '八分音符不带附点');

// 列不重叠、按时间递增
let overlap = 0;
let outOfLine = 0;
for (const line of s.lines) {
  let prevEnd = line.startU;
  for (const c of line.cells) {
    if (c.u < prevEnd) overlap++;
    if (c.u < line.startU || c.u >= line.startU + s.perLine) outOfLine++;
    prevEnd = c.u + c.len;
  }
}
ok(overlap === 0, '列不重叠');
ok(outOfLine === 0, '列不跨行');

// 每个音都落在某一列里
let placed = 0;
for (const line of s.lines) for (const c of line.cells) placed += c.midis.length;
ok(placed === s.totalNotes, '所有音都排进了格子');

/* ---------- 2. 休止补齐：长间隔不能被画成一个超长音 ---------- */

// 120 BPM：1 拍 = 0.5s，1 格 = 0.125s。0s 一个和弦（0.5s 长），1s 再来一个。
const chordNotes = [
  { midi: 52, time: 0, dur: 0.5 },
  { midi: 57, time: 0, dur: 0.5 },
  { midi: 64, time: 0, dur: 0.5 },
  { midi: 60, time: 1.0, dur: 0.5 }
];
const c = J.build(chordNotes, { bpm: 120 });
const line0 = c.lines[0];
const chordCell = line0.cells[0];
ok(chordCell.midis.length === 3, '同一时刻的 3 个音挤在一列');
ok(chordCell.midis.join(',') === '52,57,64', '和弦内按音高升序');
ok(chordCell.len === 4, '0.5s @120BPM = 四分音符（4 格）');
ok(line0.cells[1] && line0.cells[1].rest && line0.cells[1].len === 4, '空隙补出四分休止');

/* ---------- 3. 十六分音符 2 条下划线；附带附点八分 ---------- */

const six = [];
for (let i = 0; i < 4; i++) six.push({ midi: 55, time: i * 0.125, dur: 0.125 });
const sx = J.build(six, { bpm: 120 });
ok(sx.lines[0].cells[0].dur.under === 2, '十六分音符 2 条下划线');
ok(sx.lines[0].cells[0].len === 1, '十六分音符占 1 格');

const dotted = J.build([
  { midi: 55, time: 0, dur: 0.375 },
  { midi: 57, time: 1.0, dur: 0.125 }
], { bpm: 120 });
ok(dotted.lines[0].cells[0].dur.dots === 1, '3 格 = 附点八分');
ok(dotted.lines[0].cells[0].dur.under === 1, '附点八分仍带 1 条下划线');

/* ---------- 4. 八度点 ---------- */

ok(J.octaveFor(45) === -1, 'A2 是低八度（下点）');
ok(J.octaveFor(52) === 0, 'E3 是中音区（无点）');
ok(J.octaveFor(64) === 1, 'E4 是高八度（上点）');
ok(J.numberFor(45).text === '6', 'A2 记作 6');
ok(J.numberFor(60).text === '1', 'C4 记作 1');

/* ---------- 5. 分页与绘制指令 ---------- */

const budget = J.PAGE_H - 44 * 2 - J.HEAD_H - J.FOOT_H;
const pages = J.paginate(s, budget);
ok(pages.length >= 1, '小星星至少 1 页');
let lineTotal = 0;
for (const p of pages) lineTotal += p.length;
ok(lineTotal === s.lines.length, '分页没有丢行');

const page = J.pageOps(s, pages[0], 0, pages.length, { title: '小星星', footer: '自检' });
ok(page.width === 1120, '页宽 1120');
ok(page.height <= J.PAGE_H && page.height > J.HEAD_H, '页高落在 A4 横向范围内');
ok(page.ops.filter((o) => o.k === 'text').length > 20, '绘制指令里有足够的文字');
ok(page.ops.filter((o) => o.k === 'line').length > 4, '有行线 / 小节线');

const svg = J.toSVG(page);
ok(svg.startsWith('<svg') && svg.trimEnd().endsWith('</svg>'), 'SVG 输出完整');
ok(!/[<>]&/.test(svg.replace(/&[a-z#0-9]+;/g, '')), 'SVG 里没有未转义的尖括号');

// 和弦竖排：3 个音的文字纵向递增（越高越靠上 → y 越小）
const chordPage = J.pageOps(c, J.paginate(c, budget)[0], 0, 1, { title: '和弦' });
const nums = chordPage.ops.filter((o) => o.k === 'text' && ['3', '5', '1'].includes(o.s));
ok(nums.length >= 3, '和弦的三层数字都画出来了');

/* ---------- 6. 空谱 ---------- */

const empty = J.build([], { bpm: 100 });
ok(empty.empty === true && empty.lines.length === 0, '空谱不报错');
ok(J.paginate(empty, budget).length === 0, '空谱没有页');

/* ---------- 7. 判定 ---------- */

const jn = [
  { midi: 45, time: 0 },
  { midi: 52, time: 1 },
  { midi: 53, time: 2 },
  { midi: 55, time: 3 }
];
const j = new Judge(jn);
ok(j.strike(45, 0.05) === 'hit', '±120ms 内命中');
ok(jn[0].judge === 'hit', '命中结果写回音符对象');
ok(j.strike(52, 0.5) === 'wrong', '离窗口 0.5s 算多敲');
ok(jn[1].judge === '', '判多敲不会把目标音吃掉');
j.tick(1.5);
ok(jn[1].judge === 'miss', '过窗自动判漏');
ok(j.strike(53, 2.1) === 'hit', '晚 100ms 仍算命中');
ok(j.strike(64, 2.2) === 'wrong', '九音里没排的键 = 多敲');
j.tick(3.2);
let r = j.result();
ok(r.hit === 2 && r.miss === 2 && r.extra === 2, '统计：命中 2 / 漏 2 / 多敲 2');
ok(r.total === 4 && r.percent === 50, '准确率 50%');

// 边界：正好 120ms 命中，121ms 不命中
const jb = new Judge([{ midi: 60, time: 1 }]);
ok(jb.strike(60, 1.12) === 'hit', '正好 +120ms 算命中');
const jb2 = new Judge([{ midi: 60, time: 1 }]);
ok(jb2.strike(60, 1.121) === 'wrong', '+121ms 不算命中');

// seek 跳过去的不进分母
const js = new Judge([{ midi: 45, time: 0 }, { midi: 52, time: 1 }]);
js.skipUntil(0.95);
ok(js.notes[0].judge === 'skip', 'seek 之前的音记 skip');
ok(js.strike(52, 1.0) === 'hit', 'seek 之后的音照常判');
r = js.result();
ok(r.total === 1 && r.percent === 100 && r.miss === 0, 'skip 不计入漏、不进分母');

/* ---------- 结果 ---------- */

if (failures.length) {
  console.log('失败 ' + failures.length + ' 条：');
  for (const f of failures) console.log('  ✗ ' + f);
}
console.log(pass + ' 通过 / ' + (pass + failures.length) + ' 条');
process.exit(failures.length ? 1 : 0);
