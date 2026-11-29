/* 跟弹 + 简谱面板的接线自检（假 DOM，不需要浏览器）
 *
 *   node tools/check_follow.mjs
 *
 * 纯排版在 check_jianpu.mjs 里验；这里验的是「点下去之后发生什么」：
 *   跟弹开着时 play() 一个音都不能预先排进 WebAudio、
 *   按钮状态与本地记忆、敲击回传的判定结果、简谱面板真的生成了 canvas。
 *
 * 这套假 DOM 只实现被用到的那几个方法，不追求通用——真出问题会直接抛错，
 * 比「跑通了但没测到」强。
 */
import { readFileSync } from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const WEB = path.resolve(HERE, '..');

/* ---------- 假 DOM ---------- */

const texts = {};

function makeCtx(bucket) {
  return {
    setTransform() {}, clearRect() {}, fillRect() {}, beginPath() {}, closePath() {},
    moveTo() {}, lineTo() {}, arc() {}, arcTo() {}, stroke() {}, fill() {},
    createLinearGradient() { return { addColorStop() {} }; },
    fillText(t, x, y) { if (bucket) bucket.push({ t, x, y }); },
    measureText(t) { return { width: String(t).length * 8 }; },
    font: '', fillStyle: '', strokeStyle: '', lineWidth: 1, globalAlpha: 1,
    textAlign: 'start', textBaseline: 'alphabetic', lineCap: 'butt'
  };
}

function makeCanvas(id) {
  const bucket = [];
  texts[id] = bucket;
  const ctx = makeCtx(bucket);
  return {
    id, tagName: 'CANVAS', width: 0, height: 0, style: {},
    getContext() { return ctx; },
    getBoundingClientRect() { return { width: 900, height: 220, left: 0, top: 0 }; },
    toBlob(cb) { cb(null); },
    appendChild() {}, addEventListener() {}, classList: makeClassList()
  };
}

function makeClassList() {
  const set = new Set();
  return {
    add(...c) { c.forEach((x) => set.add(x)); },
    remove(...c) { c.forEach((x) => set.delete(x)); },
    toggle(c, on) { if (on === undefined) { set.has(c) ? set.delete(c) : set.add(c); } else if (on) set.add(c); else set.delete(c); },
    contains(c) { return set.has(c); },
    _set: set
  };
}

function makeEl(id) {
  if (id === 'sheet') return makeCanvas(id);
  const el = {
    // 真实页面里面板都带 hidden 属性，默认就是收起的；假 DOM 也照这个来
    id, tagName: 'DIV', hidden: true, value: '',
    disabled: false, scrollTop: 0, style: {}, dataset: {}, children: [],
    classList: makeClassList(),
    _handlers: {},
    addEventListener(type, fn) { (this._handlers[type] = this._handlers[type] || []).push(fn); },
    removeEventListener() {},
    fire(type, ev) { (this._handlers[type] || []).forEach((fn) => fn(ev || { target: this, preventDefault() {} })); },
    appendChild(child) { this.children.push(child); return child; },
    removeChild() {},
    setAttribute() {}, getAttribute() { return null; }, removeAttribute() {},
    querySelector() { return null; }, querySelectorAll() { return []; },
    closest() { return null; }, focus() {}, click() {}, remove() {},
    getBoundingClientRect() { return { width: 300, height: 10, left: 0, top: 0 }; },
    setPointerCapture() {}, releasePointerCapture() {}
  };
  // 真实 DOM 里给容器赋 textContent 会清掉子节点，简谱面板靠这个换页
  Object.defineProperty(el, 'textContent', {
    get() { return this._text || ''; },
    set(v) { this._text = String(v); this.children.length = 0; }
  });
  Object.defineProperty(el, 'innerHTML', {
    get() { return this._html || ''; },
    set(v) { this._html = v; this.children.length = 0; }
  });
  return el;
}

const els = new Map();
function byId(id) {
  if (!els.has(id)) els.set(id, makeEl(id));
  return els.get(id);
}

const storage = new Map();
const listeners = {};

const sandbox = {
  console, Math, Date, JSON, Number, String, Array, Object, Boolean, Set, Map,
  TextDecoder, TextEncoder, Uint8Array, ArrayBuffer, Blob, Promise,
  setTimeout, clearTimeout,
  requestAnimationFrame() { return 1; },
  cancelAnimationFrame() {},
  ResizeObserver: class { observe() {} disconnect() {} },
  localStorage: {
    getItem(k) { return storage.has(k) ? storage.get(k) : null; },
    setItem(k, v) { storage.set(k, String(v)); },
    removeItem(k) { storage.delete(k); }
  },
  document: {
    getElementById: byId,
    // player.js 构造时会扫一遍 select[data-fit] 和拖拽区；假 DOM 里它们都不存在
    querySelectorAll() { return []; },
    querySelector() { return null; },
    createElement(tag) { return tag === 'canvas' ? makeCanvas('new-' + Math.random()) : makeEl(tag); },
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    documentElement: { classList: makeClassList(), setAttribute() {}, getAttribute() { return null; } },
    body: { appendChild() {}, removeChild() {} },
    baseURI: 'http://local/'
  },
  URL: globalThis.URL,
  navigator: { clipboard: null }
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
sandbox.devicePixelRatio = 2;
// player.js 在 window 上挂拖拽导入；sandbox 自己就是 window
sandbox.addEventListener = function (type, fn) { (listeners[type] = listeners[type] || []).push(fn); };
sandbox.removeEventListener = function () {};
vm.createContext(sandbox);

// 与 index.html 的加载顺序一致：player.js 会用到前面这些模块
for (const file of ['note-colors.js', 'midi.js', 'io.js', 'fit.js', 'arrange.js', 'tidy.js',
  'jptext.js', 'parts.js', 'midi-export.js', 'judge.js', 'sheet.js', 'jianpu.js',
  'export.js', 'practice.js', 'diagnose.js', 'player.js']) {
  vm.runInContext(readFileSync(path.join(WEB, file), 'utf8'), sandbox, { filename: file });
}

/* ---------- 假音频 ---------- */

class FakeAudio {
  constructor() {
    this.pans = new Map();
    this.calls = [];
    this.ctx = {
      currentTime: 0, state: 'running',
      resume() { return Promise.resolve(); }
    };
    this.volume = 1;
    this.muted = false;
  }
  init() {}
  resume() { return Promise.resolve(); }
  load() { return Promise.resolve(0); }
  play(midi, opts) { this.calls.push({ midi, at: opts && opts.at }); }
  // 整首现在由 scheduleScore 一次排程（audio.js），按音计数
  scheduleScore(notes, opts) {
    const from = (opts && opts.from) || 0;
    for (const n of notes) if (!n.muted && n.time >= from - 1e-6) this.calls.push({ midi: n.midi, at: n.time });
  }
  stopAll() { this.calls.length = 0; }
  setMuted(v) { this.muted = v; }
  setPanMap() {}
}

/* ---------- 用例 ---------- */

let pass = 0;
const failures = [];
function ok(cond, name) {
  if (cond) pass++;
  else failures.push(name);
}

const audio = new FakeAudio();
const sheet = new sandbox.HandpanSheet(byId('sheet'), sandbox.HandpanPlayer.ROWS);
const player = new sandbox.HandpanPlayer({ audio, sheet });

const score = [
  { midi: 57, time: 0.0, dur: 0.4 },
  { midi: 57, time: 0.5, dur: 0.4 },
  { midi: 60, time: 1.0, dur: 0.4 },
  { midi: 52, time: 1.5, dur: 0.4 },
  { midi: 55, time: 2.0, dur: 0.4 }
];

player.loadNotes(score, { title: '自检', bpm: 120 });
ok(player.notes.length === 5, '载入 5 个音');
ok(byId('deck-title').textContent === '自检', '标题写进 DOM');

/* 1. 跟弹关闭时：play() 会把音排进 WebAudio */
await player.play(0);
ok(audio.calls.length === 5, '不跟弹时 5 个音全部预先排程');
player.stop();
audio.calls.length = 0;

/* 2. 打开跟弹：play() 一个音都不许排 */
player.setFollow(true);
ok(player.follow === true, '跟弹已开');
ok(byId('btn-follow').classList.contains('is-on'), '按钮亮起');
ok(storage.get('handpan.follow') === '1', '开关记进 localStorage');

await player.play(0);
ok(audio.calls.length === 0, '跟弹时 play() 不排任何音（等玩家敲）');
ok(player.judge !== null, '跟弹时建了判定器');

/* 3. 敲击回传 */
player.scoreTime = () => 0.05;
ok(player.noteStruck(57) === 'hit', '±120ms 命中返回 hit');
player.scoreTime = () => 0.9;
ok(player.noteStruck(57) === 'wrong', '没到点的音返回 wrong');
ok(byId('deck-follow').hidden === false, '统计条显示出来');

player.scoreTime = () => 1.0;
ok(player.noteStruck(60) === 'hit', '第二个音命中');

const statText = byId('deck-follow').textContent;
ok(/命中 2/.test(statText), '统计条写了命中数：' + statText);

/* 4. 关掉跟弹：恢复自动发声，统计条收起 */
player.setFollow(false);
ok(byId('deck-follow').hidden === true, '关掉后统计条隐藏');
ok(storage.get('handpan.follow') === '0', '本地记成关闭');
audio.calls.length = 0;
await player.play(0);
ok(audio.calls.length === 5, '关掉跟弹后恢复自动发声');

/* 5. 简谱面板 */
player.openJianpu();
const canvasCount = byId('jp-body').children.filter((c) => c.tagName === 'CANVAS').length;
ok(canvasCount >= 1, '简谱面板生成了 canvas：' + canvasCount);
ok(byId('jp-panel').hidden === false, '面板打开');
ok(/个音/.test(byId('jp-info').textContent), '面板信息栏：' + byId('jp-info').textContent);
ok(player.jpPages.length === canvasCount, '页数与 canvas 数一致');

const svg = player.jpPages[0].svg;
ok(svg.startsWith('<svg') && svg.includes('</svg>'), '每页都有对应 SVG');
ok(svg.includes('>5<') || svg.includes('>1<'), 'SVG 里有简谱数字');

/* 画到 canvas 的调用：确认真的画了字，而不是空页 */
const drawn = Object.values(texts).filter((b) => b.length > 0);
ok(drawn.some((b) => b.some((t) => t.t === '5')), 'canvas 上真的落笔了数字');

player.closeJianpu();
ok(byId('jp-panel').hidden === true, '面板关闭');

/* 6. 空谱：面板给提示，不炸 */
const emptyPlayer = new sandbox.HandpanPlayer({ audio: new FakeAudio(), sheet });
emptyPlayer.setFollow(true);
emptyPlayer.openJianpu();
ok(byId('jp-body').children.length > 0, '空谱时给了一行提示');
emptyPlayer.setFollow(false);

/* ---------- 结果 ---------- */

if (failures.length) {
  console.log('失败 ' + failures.length + ' 条：');
  for (const f of failures) console.log('  ✗ ' + f);
}
console.log(pass + ' 通过 / ' + (pass + failures.length) + ' 条');
process.exit(failures.length ? 1 : 0);
