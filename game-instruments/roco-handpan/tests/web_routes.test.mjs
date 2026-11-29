// 网页多页面（哈希路由）与信息架构的静态 / 逻辑测试。
// 注意：这些是结构和逻辑检查，不等于浏览器里的视觉验收。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', 'web');
const read = (f) => readFileSync(path.join(WEB, f), 'utf8');
const html = read('index.html');
const shell = read('shell.css');
const style = read('style.css');

function loadRouter() {
  const sandbox = {};
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(read('router.js'), sandbox, { filename: 'router.js' });
  return sandbox.HandpanRouter;
}

/* 极简假 DOM：够 router.apply / start 用 */
function fakeDoc() {
  const mk = (attrs) => ({
    attrs: { ...attrs }, hidden: false, textContent: '', focused: 0, listeners: {},
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    removeAttribute(k) { delete this.attrs[k]; },
    focus() { this.focused++; },
    addEventListener(t, f) { (this.listeners[t] ||= []).push(f); },
    click() { (this.listeners.click || []).forEach((f) => f()); }
  });
  const pages = [mk({ 'data-pages': 'play', id: 'stage' }), mk({ 'data-pages': 'play' }),
    mk({ 'data-pages': 'make' })];
  const links = ['play', 'make'].map((r) => mk({ 'data-route': r }));
  const byId = { 'page-title': mk({}), 'page-desc': mk({}), 'btn-lib': mk({}) };
  const openLib = mk({});
  const doc = {
    title: '', documentElement: mk({}), pages, links, byId, openLib,
    querySelectorAll(sel) {
      if (sel === '[data-pages]') return pages;
      if (sel === '.route-link') return links;
      if (sel === '[data-open-lib]') return [openLib];
      return [];
    },
    getElementById(id) { return byId[id] || null; }
  };
  return doc;
}

function fakeWin(doc, hash) {
  const win = {
    document: doc, location: { hash }, listeners: {}, resizes: 0,
    Event: function (t) { this.type = t; },
    addEventListener(t, f) { (this.listeners[t] ||= []).push(f); },
    dispatchEvent(e) { if (e.type === 'resize') this.resizes++; },
    navigate(h) { this.location.hash = h; (this.listeners.hashchange || []).forEach((f) => f()); }
  };
  return win;
}

test('路由解析：两个页面，旧的 #/practice 落到演奏，未知/空 hash 也回演奏', () => {
  const R = loadRouter();
  assert.equal(R.parse('#/play'), 'play');
  assert.equal(R.parse('#/practice'), 'play');   // 合并后旧地址仍然能开
  assert.equal(R.parse('#make'), 'make');
  assert.equal(R.parse(''), 'play');
  assert.equal(R.parse('#/nope'), 'play');
  assert.equal(R.parse('#/make?x=1'), 'make');
});

test('apply：按 data-pages 显隐，导航 aria-current 只在当前页', () => {
  const R = loadRouter();
  const doc = fakeDoc();
  R.apply(doc, 'play');
  assert.deepEqual(doc.pages.map((p) => p.hidden), [false, false, true]);
  assert.deepEqual(doc.links.map((a) => a.getAttribute('aria-current')), ['page', null]);
  assert.equal(doc.byId['page-title'].textContent, '演奏');
  assert.equal(doc.documentElement.getAttribute('data-route'), 'play');
  R.apply(doc, 'make');
  assert.deepEqual(doc.pages.map((p) => p.hidden), [true, true, false]);
  assert.deepEqual(doc.links.map((a) => a.getAttribute('aria-current')), [null, 'page']);
});

test('start：前进/后退走 hashchange；首次不抢焦点，切页聚焦标题；同页不重复处理；只挂一个监听', () => {
  const R = loadRouter();
  const doc = fakeDoc();
  const win = fakeWin(doc, '#/make');
  let opened = 0;
  const followOff = [];
  win.__player = {
    follow: false,
    setFollow(v) { this.follow = v; followOff.push(v); },
    openIO() { opened++; }
  };
  const inst = R.start(win);
  assert.equal(inst.current(), 'make');
  assert.equal(doc.byId['page-title'].focused, 0);
  assert.equal(opened, 1);
  assert.equal(win.listeners.hashchange.length, 1);
  win.navigate('#/practice');           // 旧地址：落到演奏页
  assert.equal(inst.current(), 'play');
  assert.equal(doc.byId['page-title'].focused, 1);
  win.navigate('#/practice');           // 同一页：不重复
  assert.equal(doc.byId['page-title'].focused, 1);
  win.navigate('#/make');               // 模拟「后退」回到制谱
  assert.equal(inst.current(), 'make');
  assert.equal(opened, 2);
  // 演奏页开着跟弹再进制谱：必须关掉，否则试听不发声
  win.navigate('#/play');
  win.__player.follow = true;
  win.navigate('#/make');
  assert.deepEqual(followOff, [false]);
  assert.ok(win.resizes >= 3, '切页后触发 resize 让谱面重算尺寸');
  // 演奏页的「选曲」按钮转给顶栏曲库按钮
  let libClicks = 0;
  doc.byId['btn-lib'].addEventListener('click', () => libClicks++);
  doc.openLib.click();
  assert.equal(libClicks, 1);
});

test('页面里只有一个播放器 / 谱面 / 音频入口，脚本各加载一次', () => {
  for (const id of ['ply-play', 'ply-stop', 'ply-track', 'sheet', 'pan', 'file-input']) {
    assert.equal((html.match(new RegExp(`id="${id}"`, 'g')) || []).length, 1, id);
  }
  for (const s of ['player.js', 'app.js', 'router.js', 'audio.js']) {
    const scripts = [...html.matchAll(/<script\b[^>]*\bsrc="([^"]+)"/g)]
      .map(m => m[1].split('?')[0]);
    assert.equal(scripts.filter(src => src === s).length, 1, s);
  }
  // 共享播放器不属于任何单页
  assert.ok(!/id="deck"[^>]*data-pages/.test(html));
});

test('JS 里按 id 取的元素都在页面上（可选元素除外）', () => {
  // 这三处代码里有空值保护：抓包内嵌版没有文件按钮与关闭键；顶栏副标题已随品牌区一起删了
  const optional = new Set(['btn-import', 'io-close', 'page-desc']);
  const ids = new Set();
  for (const f of ['app.js', 'player.js', 'library.js', 'router.js']) {
    for (const m of read(f).matchAll(/getElementById\('([\w-]+)'\)|\$\('([\w-]+)'\)/g)) ids.add(m[1] || m[2]);
  }
  for (const id of ids) {
    if (optional.has(id)) continue;
    assert.equal((html.match(new RegExp(`id="${id}"`, 'g')) || []).length, 1, `#${id}`);
  }
});

test('导航：两个真实链接，href 可直接打开；练习已并入演奏，不再有 nav-practice', () => {
  for (const r of ['play', 'make']) {
    assert.match(html, new RegExp(`<a class="route-link" id="nav-${r}" href="#/${r}" data-route="${r}">`));
  }
  assert.ok(!html.includes('id="nav-practice"'), '练习不再是独立页');
  assert.match(html, /<nav class="routes" aria-label="页面">/);
  // 顶栏不再摆 LOGO 与标题文字，h1 只用 .sr-only 留着给读屏和跳转锚点
  assert.ok(!html.includes('brand-logo'), '顶栏 LOGO 已移除');
  assert.ok(!html.includes('id="page-desc"'), '顶栏副标题已移除');
  assert.match(html, /<h1 id="page-title" class="sr-only" tabindex="-1">/);
  assert.match(shell, /\.sr-only\s*{[^}]*clip:\s*rect\(0 0 0 0\)/);
  // 品牌改为播放栏水印
  assert.match(shell, /\.deck::after\s*{[^}]*url\("assets\/brand\/logo\.webp"\)/);
});

test('高级区默认全部收起，且都有文字标题', () => {
  const details = [...html.matchAll(/<details([^>]*)>\s*<summary>([^<]+)/g)];
  assert.ok(details.length >= 3);
  for (const d of details) {
    assert.ok(!/\bopen\b/.test(d[1]), 'details 不应默认展开: ' + d[2]);
    assert.ok(d[2].trim().length >= 2);
  }
  assert.match(html, /id="btn-diag"[^>]*aria-expanded="false"/);
});

test('演奏页：跟弹与循环压在播放栏下面，制谱控件不越界', () => {
  const page = (name) => {
    // 从 page-panel 起算：<main class="stage"> 也带 data-pages="play"，但那里只有盘面
    const i = html.indexOf(`<section class="page-panel" data-pages="${name}"`);
    assert.ok(i > 0, name);
    const j = html.indexOf('<!-- =====', i + 1);
    return html.slice(i, j < 0 ? undefined : j);
  };
  const play = page('play');
  // 原来独立成「练习页」的那几件，现在都在演奏页里
  for (const id of ['btn-follow', 'ab-a', 'ab-b', 'ab-clear', 'ply-zoom']) {
    assert.ok(play.includes(`id="${id}"`), `演奏页应有 ${id}`);
  }
  for (const id of ['btn-diag', 'io-out-score', 'ply-fit-make', 'io-file']) {
    assert.ok(!play.includes(`id="${id}"`), `演奏页不应有 ${id}`);
  }
  // 练习页的整个 section 已经删掉，别留下空壳
  assert.ok(!html.includes('data-pages="practice"'), '练习页区块已移除');
  assert.ok(!html.includes('id="nav-practice"'), '练习导航已移除');

  const make = html.slice(html.indexOf('data-pages="make"'));
  const order = ['>1</span>导入', '>2</span>自动编配与局部微调', '>3</span>检查', '>4</span>导出'].map((t) => make.indexOf(t));
  assert.ok(order.every((i) => i > 0), '制谱四步都在');
  assert.deepEqual([...order].sort((a, b) => a - b), order, '顺序：导入→转换→检查→导出');
  for (const id of ['io-file', 'io-text', 'ply-fit-make', 'btn-diag', 'diag-panel', 'io-out-score', 'io-out-hp2', 'btn-jianpu', 'io-author', 'io-license']) {
    assert.ok(make.includes(`id="${id}"`), id);
  }
  // 导出只有一种分享串（HP2）：多摆一个 HP1 按钮，用户就得二选一，选错 APP 读不了
  assert.ok(!make.includes('io-out-hp1'), 'HP1 导出口已下线');
  for (const id of ['edit-before', 'edit-after', 'edit-accept', 'edit-undo', 'edit-project', 'edit-midi']) assert.ok(make.includes(`id="${id}"`), id);
  // 播放器条上有速度、和弦简化、音量
  const deck = html.slice(html.indexOf('id="deck"'), html.indexOf('<!-- ===== 演奏页'));
  assert.ok(deck.includes('id="ply-speed"') && deck.includes('id="ply-volume"'));
  // 和弦简化是演奏/练习时常用的开关，挂在共享播放条上；制谱页另有一份，两份靠 data-fit 同步
  assert.match(deck, /id="ply-fit"[^>]*data-fit/);
  assert.match(html, /id="ply-fit-make"[^>]*data-fit/);
});

test('每个下拉 / 输入都有可读标签（label 包裹或 aria-label）', () => {
  for (const m of html.matchAll(/<(select|textarea|input)\b[^>]*>/g)) {
    const tag = m[0];
    if (/type="file"/.test(tag)) continue;
    const before = html.slice(Math.max(0, m.index - 300), m.index);
    const wrapped = before.lastIndexOf('<label') > before.lastIndexOf('</label>');
    assert.ok(wrapped || /aria-label="/.test(tag), '缺标签: ' + tag.slice(0, 60));
  }
});

test('按钮不是纯图标猜意思：可见文字或 aria-label', () => {
  for (const m of html.matchAll(/<button\b([^>]*)>([\s\S]*?)<\/button>/g)) {
    const text = m[2].replace(/<svg[\s\S]*?<\/svg>/g, '').replace(/<[^>]+>/g, '').replace(/&[a-z#0-9]+;/g, '').trim();
    assert.ok(text.length >= 1 || /aria-label="/.test(m[1]), '按钮无文字: ' + m[1].slice(0, 60));
  }
});

test('下拉对比：select 与 option 都有明确前景 / 背景，暗色 color-scheme，禁用和占位符有颜色', () => {
  assert.match(html, /<meta name="color-scheme" content="dark">/);
  assert.match(shell, /:root\s*{[^}]*color-scheme:\s*dark/);
  const block = (sel) => {
    const i = shell.indexOf(sel + ' {');
    assert.ok(i >= 0, sel);
    return shell.slice(i, shell.indexOf('}', i));
  };
  for (const sel of ['select', 'select option, select optgroup', 'select:disabled']) {
    const b = block(sel);
    assert.match(b, /background-color:\s*(#|var)/, sel);
    assert.match(b, /\bcolor:\s*(#|var)/, sel);
  }
  assert.match(shell, /select option:checked\s*{[^}]*background-color/);
  assert.match(shell, /::placeholder\s*{[^}]*color:\s*#/);
  assert.match(shell, /select:focus-visible/);
  // 静态对比度：option 文字 #e9eef6 对背景 #161d28
  const lum = (hex) => {
    const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  // 从 shell.css 实际取值算（只是数值对比度，不代表浏览器里实际渲染可读）
  const vars = Object.fromEntries([...shell.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})/g)].map((m) => [m[1], m[2]]));
  const val = (b, prop) => {
    const m = new RegExp('(?:^|[;{\\s])' + prop + ':\\s*([^;]+);').exec(b);
    const v = m[1].trim();
    return v.startsWith('var(') ? vars[v.slice(6, -1)] : v;
  };
  const opt = block('select option, select optgroup');
  const dis = block('select:disabled');
  const sel = block('select');
  assert.ok(ratio(val(opt, 'color'), val(opt, 'background-color')) >= 7, 'option 对比度');
  assert.ok(ratio(val(sel, 'color'), val(sel, 'background-color')) >= 7, 'select 对比度');
  assert.ok(ratio(val(dis, 'color'), val(dis, 'background-color')) >= 4.5, 'disabled 对比度');
  const ph = /::placeholder\s*{[^}]*color:\s*(#[0-9a-f]{6})/.exec(shell)[1];
  assert.ok(ratio(ph, vars['field-bg']) >= 4.5, 'placeholder 对比度');
});

test('网页专用全局样式不放进 style.css（安卓内嵌页会同步 style.css）', () => {
  assert.ok(!/color-scheme:\s*dark/.test(style));
  assert.ok(!/\.route-link/.test(style));
  assert.match(html, /href="shell\.css(?:\?v=[0-9a-f]+)?"/);
});

test('手机：导航回到顶栏一行，触控目标仍 ≥44px', () => {
  const i = shell.indexOf('@media (max-width: 720px)');
  assert.ok(i > 0);
  const m = shell.slice(i);
  // 只剩两页，底部固定 tab 栏取消：省下的 72px 用来让整页一屏装下
  assert.ok(!/\.routes\s*{[^}]*position:\s*fixed/.test(m), '不再固定底部');
  assert.match(m, /\.topbar\s*{[^}]*padding/, '顶栏收紧');
  assert.match(shell, /--tap:\s*44px/);
  assert.match(m, /min-height:\s*var\(--tap\)/);
  assert.ok(!/padding-bottom:\s*calc\(7[0-9]px/.test(shell), '底部不再预留导航高度');
});

test('首屏防闪：<head> 先按 hash 定 data-route，CSS 按它隐藏别页区块', () => {
  const head = html.slice(0, html.indexOf('</head>'));
  const m = /<script>([\s\S]*?)<\/script>/.exec(head);
  assert.ok(m && head.indexOf('<script>') < head.indexOf('style.css'));
  for (const [hash, want] of [['#/make', 'make'], ['', 'play'], ['#/x', 'play'], ['#practice', 'play']]) {
    const attrs = {};
    vm.runInNewContext(m[1], { location: { hash }, document: { documentElement: { setAttribute: (k, v) => { attrs[k] = v; } } } });
    assert.equal(attrs['data-route'], want, hash);
  }
  for (const r of ['play', 'make']) {
    assert.ok(shell.includes(`html[data-route="${r}"] [data-pages]:not([data-pages~="${r}"])`), r);
  }
  assert.match(shell, /\[hidden\]\s*{\s*display:\s*none\s*!important/);
});

test('在输入框/文本框/下拉里打字不触发九音键（曲库搜索、粘贴框）', () => {
  const app = read('app.js');
  const i = app.indexOf('/* ---------- 键盘 ---------- */');
  const seg = app.slice(i, app.indexOf('});', i));
  const guard = seg.indexOf("tag === 'textarea'");
  assert.ok(guard > 0 && guard < seg.indexOf('keyMap.get'), '先判断输入目标再取键位');
  // 用真实 handler 跑一遍：在 textarea 里按 t 不 preventDefault
  const handlerSrc = seg.slice(seg.indexOf('function (e)'));
  let struck = 0;
  const fn = vm.runInNewContext('(' + handlerSrc + '})', { keyMap: new Map([['t', 60]]), strike: () => { struck++; } });
  let prevented = 0;
  const ev = (tagName) => ({ key: 't', target: { tagName }, preventDefault: () => { prevented++; } });
  fn(ev('TEXTAREA')); fn(ev('INPUT')); fn(ev('SELECT'));
  assert.equal(struck, 0); assert.equal(prevented, 0);
  fn(ev('BODY'));
  assert.equal(struck, 1);
});
