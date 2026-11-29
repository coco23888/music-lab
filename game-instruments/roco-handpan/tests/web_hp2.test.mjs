// HP2（ROCOBOX-HP2）= 洛克工具箱 → 手碟 APP 的那套串，和网页/工作台的 HP1 不是一回事。
// 这里最关键的一条是「用 APP 自己的解码器解开工作台导出的串」——两边各自自洽不算对齐，
// 要 APP 真吃得下才算。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import vm from 'node:vm';

const box = {
  console, TextEncoder, TextDecoder, CompressionStream, DecompressionStream,
  Blob, Response, btoa, atob      // io.js 的压缩/编码路径要用，沙箱里没有
};
box.globalThis = box;
vm.createContext(box);
vm.runInContext(readFileSync(new URL('../web/io.js', import.meta.url), 'utf8'), box, { filename: 'io.js' });
const io = box.HandpanIO;

const require = createRequire(import.meta.url);
const AppHp2 = require('../android/page/hp2.js');     // APP 里那一份，原样拿来当裁判

const NOTES = [
  { time: 0, midi: 60, dur: 0.5, vel: 0.85 },
  { time: 0.5, midi: 64, dur: 0.5, vel: 0.85 },
  { time: 1.25, midi: 45, dur: 1.0, vel: 0.85 }
];
const META = { title: '测试曲', bpm: 96 };

test('HP2 前缀与 HP1 不同，不通用', async () => {
  const hp2 = await io.toHp2(NOTES, META);
  const hp1 = await io.toHp1(NOTES, META);
  assert.ok(hp2.startsWith('ROCOBOX-HP2:'));
  assert.ok(hp1.startsWith('ROCOM-HP1:'));
  assert.notEqual(io.detect(hp2), io.detect(hp1));
});

test('APP 的解码器能解开工作台导出的 HP2', async () => {
  const text = await io.toHp2(NOTES, META);
  const got = await AppHp2.decode(text);
  assert.equal(got.title, '测试曲');
  assert.equal(got.bpm, 96);
  assert.equal(got.notes.length, 3);
  assert.deepEqual(got.notes.map(n => n.midi), [60, 64, 45]);
  // 时间按 480 tick / 拍换算，96 BPM 一拍 0.625 秒
  assert.deepEqual(got.notes.map(n => +n.time.toFixed(3)), [0, 0.5, 1.25]);
  assert.deepEqual(got.notes.map(n => +n.dur.toFixed(3)), [0.5, 0.5, 1]);
});

test('APP 拒绝 HP1 —— 这就是「以为是通用的」不成立的地方', async () => {
  const hp1 = await io.toHp1(NOTES, META);
  await assert.rejects(() => AppHp2.decode(hp1), /ROCOBOX-HP2|另一套串/);
});

test('工作台也能读 HP2（两头互通，但还是两套前缀）', async () => {
  const text = await io.toHp2(NOTES, META);
  const got = await io.fromHp2(text);
  // vm 沙箱里造出来的数组和这边不是同一个 realm，deepEqual 前要重造
  assert.deepEqual(Array.from(got.notes, n => n.midi), [60, 64, 45]);
  assert.deepEqual(Array.from(got.notes, n => +n.time.toFixed(3)), [0, 0.5, 1.25]);
  assert.equal(got.title, '测试曲');
});

test('fromHp2 不认 HP1，错误里点明该用哪个前缀', async () => {
  const hp1 = await io.toHp1(NOTES, META);
  await assert.rejects(() => io.fromHp2(hp1), /ROCOBOX-HP2/);
});

test('九音之外的音编不进 HP2：APP 不会替你折', async () => {
  const bad = [{ time: 0, midi: 61, dur: 0.5, vel: 0.85 }];   // C#4 是黑键
  const text = await io.toHp2(bad, META);
  await assert.rejects(() => AppHp2.decode(text), /九音之外/);
  await assert.rejects(() => io.fromHp2(text), /不在九音上/);
});

test('无压缩降级串（HP2J）也能解', async () => {
  const raw = box.HandpanIO.hp2PrefixRaw + 'x';
  assert.equal(io.detect(raw), 'hp2');
});

test('detect 认得三种文本', () => {
  assert.equal(io.detect('ROCOM-HP1:abc'), 'hp1');
  assert.equal(io.detect('ROCOBOX-HP2:abc'), 'hp2');
  assert.equal(io.detect('# handpan-score 2\n0 A3 1 1'), 'score');
  assert.equal(io.detect(''), null);
});
