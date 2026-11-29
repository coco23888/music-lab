/* 哈希路由：#/play 演奏（含跟弹练习）、#/make 制谱。
   两页共用同一个播放器、谱面和音频，路由只切换哪些区块可见：
   不重建 DOM、不重复绑定事件、不停播。纯静态部署可用，浏览器前进 / 后退可用。

   2026-11-12 起「练习」不再是独立一页：跟弹、A/B、视野都压在播放栏下面，
   原来那页只是换个盘面高度、多几块卡片。旧的 /#/practice 地址仍然收，
   解析成 play，收藏夹里的链接不会变成空白。 */
(function (global) {
  'use strict';

  const ROUTES = {
    play: { title: '演奏', desc: '选曲、播放、跟弹练习，跟着键位看谱', doc: '演奏 · 手碟 九音' },
    make: { title: '制谱', desc: '音频 / MIDI → 自动编配 → 局部试听修改 → 导出', doc: '制谱 · 手碟 九音' }
  };
  const LEGACY = { practice: 'play' };
  const DEFAULT = 'play';

  function parse(hash) {
    const m = /^#\/?([a-z]+)/.exec(String(hash || ''));
    if (!m) return DEFAULT;
    if (LEGACY[m[1]]) return LEGACY[m[1]];
    return ROUTES[m[1]] ? m[1] : DEFAULT;
  }

  /* 只依赖 querySelectorAll / setAttribute / hidden，方便在 Node 里用假 DOM 测。 */
  function apply(doc, route) {
    const r = ROUTES[route] ? route : DEFAULT;
    doc.documentElement.setAttribute('data-route', r);
    doc.querySelectorAll('[data-pages]').forEach(function (el) {
      const pages = String(el.getAttribute('data-pages')).split(/\s+/);
      el.hidden = pages.indexOf(r) < 0;
    });
    doc.querySelectorAll('.route-link').forEach(function (a) {
      if (a.getAttribute('data-route') === r) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
    });
    const t = doc.getElementById('page-title');
    if (t) t.textContent = ROUTES[r].title;
    const d = doc.getElementById('page-desc');
    if (d) d.textContent = ROUTES[r].desc;
    doc.title = ROUTES[r].doc;
    return r;
  }

  function start(win) {
    const doc = win.document;
    let current = null;
    function go(focus) {
      const r = parse(win.location.hash);
      if (r === current) return;
      current = apply(doc, r);
      // 切页时把焦点放到页标题，读屏和键盘用户知道到了哪；首次载入不抢焦点。
      if (focus) {
        const t = doc.getElementById('page-title');
        if (t && t.focus) t.focus({ preventScroll: false });
      }
      const pl = win.__player;
      if (r === 'make' && pl) {
        // 制谱页要听见试听：跟弹模式下音不自动响，一进制谱就关掉
        if (pl.follow && pl.setFollow) pl.setFollow(false);
        if (pl.openIO) pl.openIO();
      }
      // 谱面画布在隐藏时尺寸为 0，切回来要重算
      win.dispatchEvent(new win.Event('resize'));
    }
    win.addEventListener('hashchange', function () { go(true); });
    doc.querySelectorAll('[data-open-lib]').forEach(function (b) {
      b.addEventListener('click', function () {
        const lib = doc.getElementById('btn-lib');
        if (lib) lib.click();
      });
    });
    go(false);
    return { current: function () { return current; } };
  }

  global.HandpanRouter = { ROUTES: ROUTES, parse: parse, apply: apply, start: start };
  if (global.document && global.location) global.HandpanRouter.instance = start(global);
})(typeof window !== 'undefined' ? window : globalThis);
