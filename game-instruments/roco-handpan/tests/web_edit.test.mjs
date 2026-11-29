// 逐音编辑层（屏蔽 / 移动 / 同键去重）的纯逻辑测试。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const box = { console };
box.globalThis = box;
vm.createContext(box);
vm.runInContext(readFileSync(new URL('../web/edit-layer.js', import.meta.url), 'utf8'), box, { filename: 'edit-layer.js' });
const L = box.HandpanEditLayer;
const clean = v => JSON.parse(JSON.stringify(v));

const note = (sourceId, midi, time, dur = 0.3, vel = 0.8) => ({ sourceId, midi, time, dur, vel });
const base = () => [note(0, 60, 0.5), note(1, 62, 1.0), note(2, 60, 1.5)];

test('没有编辑时原样返回，不改对象', () => {
  const notes = base();
  assert.equal(L.apply(notes, new Map()), notes);
});

test('屏蔽的音仍留在列表里，只是带上 muted 标记', () => {
  const out = L.apply(base(), new Map([[1, { mute: true }]]));
  assert.equal(out.length, 3);
  assert.equal(out.filter(n => n.muted).length, 1);
  assert.equal(out.filter(n => n.muted)[0].sourceId, 1);
});

test('移动只改时间、吸附到 10ms，负值夹到 0，并按时间重排', () => {
  const out = L.apply(base(), new Map([[0, { dt: 0.638 }], [1, { dt: -5 }]]));
  const byId = new Map(out.map(n => [n.sourceId, n]));
  assert.equal(byId.get(0).time, 1.14);          // 0.5 + 0.638 → 1.14
  assert.equal(byId.get(1).time, 0);             // 不会挪到负数
  assert.deepEqual(clean(out.map(n => n.sourceId)), [1, 0, 2]);   // 按时间排序
});

test('换键只改 midi，不动 time/dur', () => {
  const out = L.apply(base(), new Map([[2, { midi: 64 }]]));
  const n = out.filter(x => x.sourceId === 2)[0];
  assert.equal(n.midi, 64);
  assert.equal(n.time, 1.5);
});

test('同键去重：150ms 内的第二下被屏蔽，和保留下来的那一下隔开就放行', () => {
  const notes = [note(0, 60, 1.0), note(1, 60, 1.13), note(2, 60, 1.26), note(3, 62, 1.2)];
  // 1.13 与保留下来的 1.00 差 130ms → 屏蔽；1.26 与 1.00 差 260ms → 保留（等于把密度减半）
  assert.deepEqual(clean(L.dedupeSameKey(notes, 150)).sort(), [1]);
});

test('同键去重：全都挤在阈值内时只留最早一下', () => {
  const notes = [note(0, 60, 1.0), note(1, 60, 1.08), note(2, 60, 1.14)];
  assert.deepEqual(clean(L.dedupeSameKey(notes, 150)).sort(), [1, 2]);
});

test('同键去重：间隔超过阈值不动，不同键更不动', () => {
  const notes = [note(0, 60, 1.0), note(1, 60, 1.4), note(2, 62, 1.02)];
  assert.deepEqual(clean(L.dedupeSameKey(notes, 150)), []);
});

test('同键去重：留下力度更大的那一下，且已屏蔽的音不参与比较', () => {
  const strongFirst = [note(0, 60, 1.0, 0.3, 0.9), note(1, 60, 1.1, 0.3, 0.4)];
  assert.deepEqual(clean(L.dedupeSameKey(strongFirst, 150)), [1]);
  const strongSecond = [note(0, 60, 1.0, 0.3, 0.3), note(1, 60, 1.1, 0.3, 0.9)];
  assert.deepEqual(clean(L.dedupeSameKey(strongSecond, 150)), [0]);
  const muted = [note(0, 60, 1.0), { ...note(1, 60, 1.1), muted: true }];
  assert.deepEqual(clean(L.dedupeSameKey(muted, 150)), []);
});

test('阈值 0 表示不处理', () => {
  assert.deepEqual(clean(L.dedupeSameKey([note(0, 60, 1), note(1, 60, 1.01)], 0)), []);
});

// 同轨八连击（间隔 130ms）：旧实现是「隔开留下」，会留 4 下；「只留一下」才是 1 下。
const roll = () => Array.from({ length: 8 }, (_, i) => note(i, 60, 1 + i * 0.13));

test('连击成簇：八连击（间隔 130ms）算一处，而不是四对', () => {
  const cs = L.clusters(roll(), 150);
  assert.equal(cs.length, 1);
  assert.equal(cs[0].notes.length, 8);
  assert.equal(cs[0].midi, 60);
});

test('隔开留下：八连击按 150ms 隔开，留 4 下、屏蔽 4 下', () => {
  const gone = clean(L.dedupeSameKey(roll(), 150));
  assert.deepEqual(gone.sort((a, b) => a - b), [1, 3, 5, 7]);
  const kept = roll().filter(n => !gone.includes(n.sourceId)).map(n => +n.time.toFixed(2));
  assert.deepEqual(kept, [1, 1.26, 1.52, 1.78]);
});

test('只留一下：八连击整段合并成 1 下（力度最大或最早的那下）', () => {
  const gone = clean(L.dedupeSameKey(roll(), 150, { mode: 'first' }));
  assert.deepEqual(gone.sort((a, b) => a - b), [1, 2, 3, 4, 5, 6, 7]);
  const loud = roll(); loud[5].vel = 0.95;
  assert.deepEqual(clean(L.dedupeSameKey(loud, 150, { mode: 'first' })).sort((a, b) => a - b), [0, 1, 2, 3, 4, 6, 7]);
});

test('窗口要跨过连击间隔的整数倍才会少留一下：350ms 时八连击留 3 下', () => {
  // 间隔 130ms：150/250ms 的窗口都只跨得过「两下」，留 4 下；350ms 才跨三下
  assert.equal(L.dedupeSameKey(roll(), 250).length, 4);
  const gone = clean(L.dedupeSameKey(roll(), 350));
  assert.equal(gone.length, 5);
  assert.deepEqual(roll().filter(n => !gone.includes(n.sourceId)).map(n => +n.time.toFixed(2)), [1, 1.39, 1.78]);
});

test('report 报出簇数、最长几连、会屏蔽几个', () => {
  const notes = [...roll(), note(8, 62, 1.0), note(9, 62, 1.1)];
  const r = clean(L.report(notes, 150));
  assert.equal(r.clusters, 2);
  assert.equal(r.longest, 8);
  assert.equal(r.involved, 10);
  assert.equal(r.gone, 4 + 1);
  assert.equal(r.longestSpan, 0.91);        // 八连击跨 7 × 130ms
  const f = clean(L.report(notes, 150, { mode: 'first' }));
  assert.equal(f.longestKeep, 1);
  assert.equal(f.gone, 7 + 1);
});

test('summary 分开统计屏蔽与移动', () => {
  const edits = new Map([[0, { mute: true }], [1, { dt: 0.2 }], [2, { mute: true, dt: 0.1 }]]);
  assert.deepEqual(clean(L.summary(edits)), { muted: 2, moved: 2, total: 4 });
});

/* --- 自动放宽窗口：150ms 圈不住 180ms 的重复音，不能让人以为按钮坏了 --- */

const eighths = (gap) => Array.from({ length: 8 }, (_, i) => note(i, 60, 1 + i * gap));

test('tightest 报出最密的同键间隔（毫秒与位置）', () => {
  const t = clean(L.tightest(eighths(0.18)));
  assert.equal(t.ms, 180);
  assert.equal(t.midi, 60);
  assert.equal(t.at, 1.18);                 // 较晚那个音
  assert.equal(L.tightest([note(0, 60, 1), note(1, 62, 2)]), null);   // 没有同键重复
});

test('nextWindow 只在「放宽后仍在上限内」时给建议', () => {
  assert.equal(L.nextWindow(eighths(0.18), 150), 200);   // 180 + 20
  assert.equal(L.nextWindow(eighths(0.18), 250), 0);     // 已经够宽，不用再放
  assert.equal(L.nextWindow(eighths(0.6), 150), 0);      // 620 > 350 上限，不再自动放宽
});

test('dedupeAuto：150ms 找不到就按最密间隔放宽，并如实回报用了多少', () => {
  const r = clean(L.dedupeAuto(eighths(0.18), 150, { mode: 'thin' }));
  assert.equal(r.from, 150);
  assert.equal(r.ms, 200);
  assert.equal(r.relaxed, true);
  assert.equal(r.ids.length, 4);            // 与 130ms 八连击同逻辑：留 4 下
  assert.ok(r.report.clusters >= 1);
});

test('dedupeAuto：本来就够用时不动窗口', () => {
  const r = clean(L.dedupeAuto(roll(), 150, { mode: 'thin' }));
  assert.equal(r.relaxed, false);
  assert.equal(r.ms, 150);
  assert.equal(r.ids.length, 4);
});

test('dedupeAuto：间隔太大时不做任何事，交回空结果让人解释原因', () => {
  const r = clean(L.dedupeAuto(eighths(0.6), 150, { mode: 'thin' }));
  assert.equal(r.ids.length, 0);
  assert.equal(r.relaxed, false);
  assert.equal(r.report.clusters, 0);
});
