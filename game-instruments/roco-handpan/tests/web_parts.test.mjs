import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
const box = { console }; box.globalThis = box; vm.createContext(box);
vm.runInContext(readFileSync(new URL('../web/parts.js', import.meta.url), 'utf8'), box);
const P = box.HandpanParts;
const clean = v => JSON.parse(JSON.stringify(v));
const n = (midi, time, o = {}) => ({ midi, time, dur: .3, vel: .8, ...o });

/* 一首「乐队版」：电吉他 16 分扫弦（同刻叠音、短音、占九成音数）+ 贝斯 + 稀薄人声 */
const band = [];
for (let i = 0; i < 96; i++) {
  band.push(n(40 + (i % 7) * 6, i * .125, { track: 2, channel: 0, program: 29 }));
  band.push(n(52 + (i % 4) * 4, i * .125, { track: 2, channel: 0, program: 29 }));   // 同刻第二音 = 扫弦
}
for (let i = 0; i < 24; i++) band.push(n(28 + (i % 3) * 2, i * .5, { track: 3, channel: 1, program: 33, dur: .45 }));
for (let i = 0; i < 12; i++) band.push(n(52 + (i % 5) * 3, i * 1.2, { track: 4, channel: 2, program: 52, dur: .6 }));

test('分组：按轨分开，并算出音数、音域、重叠率', () => {
  const parts = clean(P.group(band));
  assert.equal(parts.length, 3);
  const guitar = parts.filter(p => p.key === 'trk2')[0];
  assert.equal(guitar.n, 192);
  assert.equal(guitar.lo, 40);
  assert.ok(guitar.poly > .9);                 // 每个时刻都有两个音
  const voice = parts.filter(p => p.key === 'trk4')[0];
  assert.equal(voice.poly, 0);                 // 单声部
  assert.equal(voice.range, 'E3–E4');   // 52..64，五声音形
});

test('自动挑选避开扫弦和贝斯，选稀薄单声部的那条', () => {
  assert.equal(P.auto(P.group(band)), 'trk4');
});

test('只有一个声部时 auto 就是它自己', () => {
  const solo = [n(60, 0, { track: 0 }), n(62, 1, { track: 0 })];
  assert.equal(P.auto(P.group(solo)), 'trk0');
});

test('pick：all 原样、auto 取旋律、指定键取那条', () => {
  assert.equal(P.pick(band, 'all').length, band.length);
  assert.ok(P.pick(band, 'auto').every(x => x.track === 4));
  assert.ok(P.pick(band, 'trk3').every(x => x.track === 3));
});

test('pick 选空时退回原样，不给人一份空谱', () => {
  assert.equal(P.pick(band, 'trk99').length, band.length);
  assert.equal(P.pick(band, '').length, band.length);
});

test('没有 track 字段的音符（老工程 / .score）算一个整体声部', () => {
  const parts = clean(P.group([n(60, 0), n(64, 1)]));
  assert.equal(parts.length, 1);
  assert.equal(parts[0].key, 'one');
  assert.equal(parts[0].label.slice(0, 3), '单声部');
});
