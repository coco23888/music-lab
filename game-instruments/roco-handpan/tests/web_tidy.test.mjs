import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
const box = { console }; box.globalThis = box; vm.createContext(box);
vm.runInContext(readFileSync(new URL('../web/tidy.js', import.meta.url), 'utf8'), box);
const T = box.HandpanTidy;
const note = (midi, time, dur = .35, vel = .8) => ({ midi, time, dur, vel });
const clean = v => JSON.parse(JSON.stringify(v));   // 跨 realm 的数组原型不同，绕开深比较

test('对齐 1/16 拍：118 BPM 下一格 127.1 ms，±90 ms 内的抖动被吸收', () => {
  const bpm = 118, step = 15 / bpm;
  const r = T.tidy([note(60, step * 4 + 0.05), note(62, step * 5 - 0.04)], { bpm });
  assert.equal(r.notes.length, 2);
  assert.ok(Math.abs(r.notes[0].time - step * 4) < 1e-6);
  assert.ok(Math.abs(r.notes[1].time - step * 5) < 1e-6);
  assert.equal(r.moved, 2);
});

test('本来就在网格上的音不动，moved 不计数', () => {
  const bpm = 120, step = 15 / bpm;
  const r = T.tidy([note(60, step * 2), note(64, step * 3)], { bpm });
  assert.deepEqual(clean(r.notes.map(n => n.time)), [step * 2, step * 3]);
  assert.equal(r.moved, 0);
});

test('离网格超过 90 ms 的音保持原样（装饰音 / rubato 不该被拉直）', () => {
  // 120 BPM 的半格只有 62.5 ms，永远在阈值内；用 60 BPM（半格 125 ms）才触发保护
  const bpm = 60, step = 15 / bpm;            // 0.25 s
  const odd = step + 0.1;                     // 0.35，离两边各 100 / 150 ms
  const r = T.tidy([note(60, odd)], { bpm });
  assert.equal(r.notes[0].time, odd);
  assert.equal(r.moved, 0);
});

test('低于 A2（45）的音整颗丢掉，45 本身保留', () => {
  // 44.6 round 成 45，算「够得着」，所以用 44.4 和 43 当前两个被丢的
  const r = T.tidy([note(33, 0), note(44.4, .5), note(45, 1), note(52, 1.5)], { bpm: 120 });
  assert.deepEqual(clean(r.notes.map(n => n.midi)), [45, 52]);
  assert.equal(r.dropped, 2);
});

test('量化后同键碎音并到一起，交回编配时只留一个', () => {
  const bpm = 120, step = 15 / bpm;
  const near = [0, 0.02, 0.045].map((d, i) => note(60, step * 4 + d, .3, .8 - i * .1));
  const r = T.tidy(near, { bpm });
  assert.equal(r.notes.length, 3);
  assert.equal(new Set(r.notes.map(n => n.time)).size, 1);   // 同一时刻 → 由 fit 的撞键规则去重
});

test('幂等：整理过的谱再整理一次完全不变', () => {
  const bpm = 118;
  const src = [note(60, 1.037), note(52, 1.062), note(64, 2.441), note(33, 3.0)];
  const once = T.tidy(src, { bpm });
  const twice = T.tidy(once.notes, { bpm });
  assert.deepEqual(twice.notes, once.notes);
  assert.equal(twice.dropped, 0);
  assert.equal(twice.moved, 0);
});

test('quantize:false 只做音域裁剪；eighth 用半拍网格', () => {
  const off = T.tidy([note(60, 0.333), note(33, 1)], { bpm: 120, quantize: false });
  assert.equal(off.notes.length, 1);
  assert.equal(off.notes[0].time, 0.333);
  const eighth = T.tidy([note(60, 0.28)], { bpm: 120, quantize: 'eighth' });
  assert.ok(Math.abs(eighth.notes[0].time - 0.25) < 1e-6);
});

test('不改传入的对象，sourceId 跟着搬过去', () => {
  const src = [note(60, 1.03), note(33, 2)];
  src[0].sourceId = 7;
  const r = T.tidy(src, { bpm: 120 });
  assert.equal(src[0].time, 1.03);          // 原数组原对象不动
  assert.equal(src.length, 2);
  assert.equal(r.notes[0].time, 1.0);       // 副本被对齐
  assert.equal(r.notes[0].sourceId, 7);
});

test('BPM 缺失或离谱时回落到 120，不会算出零网格', () => {
  for (const bpm of [0, null, undefined, NaN, 900]) {
    const r = T.tidy([note(60, 0.13)], { bpm });
    assert.equal(r.bpm, 120);
    assert.ok(r.step > 0);
  }
});

test('负时间被夹到 0（量化可能把 0.03 推到 -0.02 以外）', () => {
  const r = T.tidy([note(60, 0.01)], { bpm: 120 });
  assert.ok(r.notes[0].time >= 0);
});

test('整理不吞轨道信息：arrange 靠 track 认旋律，丢了就只剩音高一条线索', () => {
  const r = T.tidy([{ midi: 60, time: 0.13, dur: .3, vel: .8, track: 2, channel: 1, program: 33 }], { bpm: 120 });
  assert.equal(r.notes[0].track, 2);
  assert.equal(r.notes[0].channel, 1);
  assert.equal(r.notes[0].program, 33);
});
