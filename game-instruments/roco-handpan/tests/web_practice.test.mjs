// 演奏器新功能的纯逻辑测试：practice.js（时间轴/循环/寻位）、fit.js trace、diagnose.js、midi.js ignored 计数、io.js 导出注释。
// 运行：node --test tests/web_practice.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', 'web');
const sb = { console };
sb.globalThis = sb;
vm.createContext(sb);
for (const f of ['midi.js', 'fit.js', 'io.js', 'practice.js', 'diagnose.js']) {
  vm.runInContext(readFileSync(path.join(WEB, f), 'utf8'), sb, { filename: f });
}
// vm 沙箱里的对象原型不同，深比较前先转成普通 JSON
const plain = (v) => (v == null ? v : JSON.parse(JSON.stringify(v)));
const same = (a, b) => assert.deepEqual(plain(a), b);
const { HandpanPractice: P, HandpanFit: Fit, HandpanDiagnose: Diag, HandpanMidi: Midi, HandpanIO: IO } = sb;

/* ---------- 合成 MIDI（与 tests/test_autofit_midi.py 同一写法） ---------- */
const vlq = (n) => { const o = [n & 0x7f]; n >>= 7; while (n) { o.unshift((n & 0x7f) | 0x80); n >>= 7; } return o; };
function trk(events) {
  const body = [];
  for (const [d, bytes] of events) body.push(...vlq(d), ...bytes);
  body.push(0, 0xff, 0x2f, 0);
  return [0x4d, 0x54, 0x72, 0x6b, (body.length >>> 24) & 255, (body.length >>> 16) & 255, (body.length >>> 8) & 255, body.length & 255, ...body];
}
function mid(tracks) {
  const head = [0x4d, 0x54, 0x68, 0x64, 0, 0, 0, 6, 0, 1, 0, tracks.length, 0x01, 0xe0];
  return new Uint8Array([...head, ...tracks.flat()]).buffer;
}
const on = (p, ch = 0, v = 80) => [0x90 | ch, p, v];
const off = (p, ch = 0) => [0x80 | ch, p, 0];

/* ---------- 时间轴 / 时长定义 ---------- */
test('谱面时长 = 最后一个音起音 + 时值；实际用时 = 谱面时长 / 倍速', () => {
  const notes = [{ time: 0, dur: 0.5 }, { time: 70, dur: 2.7 }, { time: 71, dur: 0.2 }];
  assert.equal(P.scoreDuration(notes), 72.7);
  assert.equal(P.realDuration(72.7, 0.5), 145.4);
  assert.equal(P.fmtClock(72.7), '1:13');
  assert.equal(P.fmtPrecise(72.7), '1:12.7');
});

test('A/B 规范化：交换、夹边、过短作废', () => {
  same(P.normalizeLoop(8, 3, 10), { a: 3, b: 8 });
  same(P.normalizeLoop(-2, 30, 10), { a: 0, b: 10 });
  assert.equal(P.normalizeLoop(5, 5.1, 10), null);
  assert.equal(P.normalizeLoop(5, null, 10), null);
  same(P.normalizeLoop(9.8, 10, 10), null);
});

test('循环边界：到 B 即跳回；起播点在段外时从 A 开始', () => {
  const loop = { a: 2, b: 4 };
  assert.equal(P.shouldWrap(3.999, loop), false);
  assert.equal(P.shouldWrap(4, loop), true);
  assert.equal(P.shouldWrap(100, null), false);
  assert.equal(P.startPoint(1, loop), 2);
  assert.equal(P.startPoint(3, loop), 3);
  assert.equal(P.startPoint(4, loop), 2);
  assert.equal(P.startPoint(7, null), 7);
});

test('逐音寻位与最近音', () => {
  const notes = [{ time: 0 }, { time: 0.5 }, { time: 0.5 }, { time: 2 }];
  assert.equal(P.stepOnset(notes, 0, 1), 0.5);
  assert.equal(P.stepOnset(notes, 0.5, 1), 2);
  assert.equal(P.stepOnset(notes, 2, 1), null);
  assert.equal(P.stepOnset(notes, 2, -1), 0.5);
  assert.equal(P.stepOnset(notes, 0, -1), null);
  assert.equal(P.nearestNote(notes, 1.3), 3);
  assert.equal(P.nearestNote(notes, 0.2), 0);
});

/* ---------- 转换 trace 与诊断 ---------- */
test('trace 覆盖每个输入音：合并 / 删去 / 近似 / 八度 / 输出下标', () => {
  const notes = [
    { midi: 72, time: 0 }, { midi: 64, time: 0 }, { midi: 64, time: 0.01 },  // C5 旋律 + E4 伴奏 + 重复 E4
    { midi: 61, time: 1 },                                                      // C# → 近似
    { midi: 40, time: 2 }                                                       // E2 → 超出范围，升八度
  ];
  const fit = Fit.adapt(notes, { simplify: 'melody', transpose: 0 });
  const t = fit.trace;
  assert.equal(t.length, 5);
  assert.equal(t[0].status, 'kept'); assert.equal(t[0].target, 60); assert.equal(t[0].octave, -1);
  assert.equal(t[1].status, 'thinned');
  assert.equal(t[2].status, 'merged'); assert.equal(t[2].mergedInto, 1);
  assert.equal(t[3].approx, true); assert.equal(t[3].status, 'kept');
  assert.equal(t[4].outRange, true); assert.equal(t[4].target, 52); assert.equal(t[4].octave, 1);
  // 输出音 ↔ trace 双向一致
  fit.notes.forEach((n, k) => assert.equal(t[n.traceIndex].out, k));
});

test('诊断：目标残留与转换改写分开计数；忽略事件只计数', () => {
  const fit = Fit.adapt([{ midi: 61, time: 0 }, { midi: 40, time: 1 }, { midi: 60, time: 2 }, { midi: 60, time: 2 }], { transpose: 0 });
  const d = Diag.build(fit, { drumNoteOn: 3, orphanOff: 1, closedAtTrackEnd: 0 });
  assert.equal(d.inputNotes, 4);
  assert.equal(d.keptNotes, 3);
  same(d.counts, { approx: 1, clash: 0, octave: 1, thinned: 0, merged: 1 });
  assert.equal(d.ignored.drumNoteOn, 3);
  same(d.issues.map((i) => i.kind), ['approx', 'octave', 'merged']);
  same(d.issues.map((i) => i.side), ['target', 'rewrite', 'rewrite']);
  assert.match(d.issues[0].detail, /C#3 → C4|C#4 → C4/);
});

test('非 MIDI 来源不造源数据：ignored 为 null', () => {
  const fit = Fit.adapt([{ midi: 60, time: 0 }], {});
  assert.equal(Diag.build(fit, null).ignored, null);
});

test('midi.js ignored：鼓音 / 孤立松开 / 轨尾收尾 分别计数', () => {
  const buf = mid([
    trk([[0, on(60)], [480, off(60)], [0, off(62)], [0, on(64)]]),     // 孤立 off(62)，on(64) 不关
    trk([[0, on(36, 9)], [240, off(36, 9)], [0, on(38, 9)], [240, off(38, 9)]])
  ]);
  const m = Midi.parse(buf);
  same(m.ignored, { drumNoteOn: 2, orphanOff: 1, closedAtTrackEnd: 1 });
  assert.equal(m.notes.length, 2);
  const kept = Midi.parse(buf, { keepDrums: true });
  assert.equal(kept.ignored.drumNoteOn, 0);
  assert.equal(kept.notes.length, 4);
});

test('MIDI → 适配 → 诊断 全链路（合成曲）', () => {
  const buf = mid([trk([[0, on(72)], [0, on(64)], [480, off(72)], [0, off(64)], [0, on(66)], [480, off(66)]])]);
  const m = Midi.parse(buf);
  const fit = Fit.adapt(m.notes, { simplify: 'full' });
  const d = Diag.build(fit, m.ignored);
  assert.equal(d.inputNotes, 3);
  assert.equal(d.keptNotes, 3);
  assert.ok(d.issues.every((i) => i.time >= 0 && i.out >= 0 || i.kind === 'merged' || i.kind === 'thinned'));
});

/* ---------- 导出注释 ---------- */
test('导出 .score 附带来源/参数/用户填写行，空行不写，能再被解析', () => {
  const text = IO.formatScore([{ midi: 60, time: 0, dur: 0.5, vel: 0.8 }], {
    title: 'T', bpm: 90, lines: ['来源: MIDI', '', '许可（用户填写）: CC0\n第二行']
  });
  const lines = text.split('\n');
  assert.equal(lines[0], '# handpan-score 2');
  assert.ok(lines.includes('# 来源: MIDI'));
  assert.ok(lines.includes('# 许可（用户填写）: CC0 第二行'));
  assert.equal(lines.filter((l) => l === '# ').length, 0);
  const back = IO.parseScore(text);
  assert.equal(back.notes.length, 1);
  assert.equal(back.bpm, 90);
});
