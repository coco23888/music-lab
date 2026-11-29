import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const box = { console };
box.globalThis = box;
vm.createContext(box);
vm.runInContext(readFileSync(new URL('../web/jptext.js', import.meta.url), 'utf8'), box, { filename: 'jptext.js' });
const J = box.HandpanJpText;

// 96 BPM → 一拍 0.625 秒
const BEAT = 60 / 96;

test('裸数字是四分音符，1=C4', () => {
  const r = J.parse('1 2 3', { bpm: 96 });
  assert.equal(r.notes.length, 3);
  assert.deepEqual(Array.from(r.notes, n => n.midi), [60, 62, 64]);   // 跨 realm 的数组要重造
  assert.deepEqual(Array.from(r.notes, n => +n.time.toFixed(3)), [0, 0.625, 1.25]);
  assert.equal(+r.notes[0].dur.toFixed(3), 0.625);
});

test('时值前缀：q=八分、s=十六分、d=三十二分、h=六十四分', () => {
  const d = t => +J.parse(t, { bpm: 96 }).notes[0].dur.toFixed(4);
  assert.equal(d('q1'), 0.3125);
  assert.equal(d('s1'), 0.1563);
  assert.equal(d('d1'), 0.0781);
  assert.equal(d('h1'), 0.0391);
});

test('八度记号写在数字前或后都算', () => {
  const m = t => J.parse(t, { bpm: 96 }).notes[0].midi;
  assert.equal(m(',6'), 57);
  assert.equal(m('6,'), 57);
  assert.equal(m("1'"), 72);
  assert.equal(m(",6'"), 69);      // 一低一高，抵消
});

test('附点 ×1.5，升号 / 降号各移半音', () => {
  const n = J.parse('1. #4 b7', { bpm: 96 }).notes;
  assert.equal(+n[0].dur.toFixed(3), 0.938);   // 0.625 × 1.5
  assert.equal(n[1].midi, 66);                 // #4 = F#
  assert.equal(n[2].midi, 70);                 // b7 = Bb
});

test('「-」每次延长一拍，休止后面延的是静音', () => {
  const r = J.parse('1 - - 0 - 5', { bpm: 96 });
  assert.equal(+r.notes[0].dur.toFixed(3), 1.875);   // 3 拍
  assert.equal(+r.notes[1].time.toFixed(3), 3.125);   // 3 拍 + 休止 2 拍 = 5 拍 × 0.625
  assert.equal(r.notes.length, 2);
});

test('连音线把同音并成一下，不同音则照常分开', () => {
  const same = J.parse('1 ~ 1 2', { bpm: 96 });
  assert.equal(same.notes.length, 2);
  assert.equal(+same.notes[0].dur.toFixed(3), 1.25);
  assert.equal(+same.notes[1].time.toFixed(3), 1.25);   // 第二段也占了时间
  assert.equal(same.ties, 1);

  const diff = J.parse('1 ~ 2', { bpm: 96 });
  assert.equal(diff.notes.length, 2);
});

test('休止 / 念白占时间但不出音', () => {
  const r = J.parse('0 q1 x s2', { bpm: 96 });
  assert.equal(r.notes.length, 2);
  assert.equal(r.rests, 1);
  assert.equal(r.spoken, 1);
  assert.equal(+r.notes[0].time.toFixed(3), 0.625);     // 0 占一拍
  assert.equal(+r.notes[1].time.toFixed(3), 1.563);     // 0(1拍) + q1(半拍) + x(1拍)
});

test('调号 1=D 把主音搬到 D4;没写就是 C4', () => {
  assert.equal(J.parse('1', { bpm: 96 }).notes[0].midi, 60);
  assert.equal(J.parse('1=D 1', { bpm: 96 }).notes[0].midi, 62);
  assert.equal(J.parse('1=#F 1', { bpm: 96 }).notes[0].midi, 66);
  assert.equal(J.parse('1=bB 1', { bpm: 96 }).notes[0].midi, 70);   // 1 是 Bb4
});

test('开头「起拍音 + 长空」压到一拍，不删那个音', () => {
  // 青花瓷那种写法：1 - - 后面隔了 4 拍才是旋律
  const r = J.parse('1 - - 0 0 0 0 5 5 3 2 3 2 1', { bpm: 96 });
  assert.equal(r.notes.length, 8);
  assert.equal(r.trimmed, 1);
  assert.equal(+r.notes[0].time.toFixed(3), 0);
  assert.equal(+r.notes[1].time.toFixed(3), 0.625);     // 原来隔 4 拍，压到 1 拍
});

test('正常开头不动：第二个音在一拍之内就照原样', () => {
  const r = J.parse('1 5 5 3 2 3 2 1', { bpm: 96 });
  assert.equal(r.trimmed, 0);
  assert.equal(+r.notes[1].time.toFixed(3), 0.625);
});

test('认不出的词只计数，不打断整首', () => {
  const r = J.parse('1 c- 2 5,', { bpm: 96 });
  assert.ok(r.notes.length >= 2);
  assert.ok(r.skipped >= 1);
  assert.ok(r.unknown.length >= 1);
});

test('小节线只计数，不占时间', () => {
  const r = J.parse('1 2 | 3 4 |', { bpm: 96 });
  assert.equal(r.bars, 2);
  assert.equal(r.notes.length, 4);
  assert.equal(+r.notes[2].time.toFixed(3), 1.25);
});

test('空文本不抛错，返回空谱', () => {
  const r = J.parse('   ');
  assert.equal(r.notes.length, 0);
  assert.equal(r.duration, 0);
});

test('describe 把统计写成一句人话', () => {
  const s = J.describe(J.parse('1 - 0 2', { bpm: 96 }));
  assert.match(s, /2 个音/);
  assert.match(s, /休止/);
});

test('没有小节线就不报「0 小节」', () => {
  // 曲库里的转写谱九成没有 `|`，写个 0 出来只会让人以为解析失败了
  assert.doesNotMatch(J.describe(J.parse('1 2 3 5', { bpm: 96 })), /小节/);
  assert.match(J.describe(J.parse('1 2 | 3 5', { bpm: 96 })), /1 小节/);
});

test('时长按最后一个音的结束算，不被尾部休止拉长', () => {
  const r = J.parse('1 2 0 0 0 0', { bpm: 96 });
  assert.equal(+r.duration.toFixed(3), 1.25);          // 两个音各一拍
  assert.ok(r.beats > 4);                             // 但总拍数含尾部休止
});
