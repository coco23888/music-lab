/* 曲库面板：构建时随 APK 注入到 guitar_synth.html。
 * 依赖页面已有的 parseMidi() / setSong()，以及 songs/index.json、songs/<id>.mid。
 * 场景：本地试听 POP909（临时打包，不入库）。
 */
(function () {
  'use strict';

  var PAGE_SIZE = 50;
  var st = { list: [], view: [], q: '', key: 'all', tempo: 'all', sort: 'id', idx: -1, page: 0 };

  function el(tag, cls, text) {
    var d = document.createElement(tag);
    if (cls) d.className = cls;
    if (text != null) d.textContent = text;
    return d;
  }

  var css = [
    '#pkgSec .pk-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:8px}',
    '#pkgSec input[type=search]{flex:1 1 160px;min-width:0;font:inherit;color:var(--fg);background:var(--bg);',
    '  border:1px solid var(--ln);border-radius:10px;padding:9px 12px;min-height:40px}',
    '#pkgSec select{max-width:46%;min-width:0}',
    '#pkgSec .pk-meta{font-size:12px;color:var(--mut);margin-top:8px}',
    '#pkgSec .pk-list{margin-top:8px;max-height:40vh;overflow:auto;border:1px solid var(--ln);border-radius:10px;',
    '  background:var(--bg);-webkit-overflow-scrolling:touch}',
    '#pkgSec .pk-item{display:flex;gap:8px;align-items:baseline;width:100%;text-align:left;background:none;',
    '  border:0;border-bottom:1px solid var(--ln);border-radius:0;padding:10px 12px;min-height:44px;cursor:pointer}',
    '#pkgSec .pk-item:last-child{border-bottom:0}',
    '#pkgSec .pk-item:active{background:color-mix(in srgb,var(--acc) 12%,transparent)}',
    '#pkgSec .pk-item.on{background:color-mix(in srgb,var(--acc) 16%,transparent)}',
    '#pkgSec .pk-item .n{flex:none;width:38px;font-size:11px;color:var(--mut)}',
    '#pkgSec .pk-item .t{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '#pkgSec .pk-item .a{flex:none;max-width:38%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;',
    '  font-size:12px;color:var(--mut)}',
    '#pkgSec .pk-item .m{flex:none;font-size:11px;color:var(--mut)}',
    '#pkgSec .pk-item .v{flex:none;width:26px;text-align:right;font-size:11px;color:var(--mut);',
    '  font-variant-numeric:tabular-nums}',
    '#pkgSec .pk-more{width:100%;border:0;border-top:1px solid var(--ln);border-radius:0;background:none;',
    '  color:var(--mut);font-size:13px;padding:10px}',
    '#pkgSec .pk-pager{display:flex;gap:8px;align-items:center;justify-content:center;margin-top:8px}',
    '#pkgSec .pk-pager button{flex:0 0 auto;width:auto;min-width:0;padding:8px 14px}',
    '#pkgSec .pk-pager button[disabled]{opacity:.35}',
    '#pkgSec .pk-pinfo{font-size:12px;color:var(--mut);min-width:92px;text-align:center}',
    '#pkgSec .pk-st{font-size:12px;color:var(--mut);margin-left:auto;align-self:center}'
  ].join('\n');
  var styleEl = el('style');
  styleEl.textContent = css;
  document.head.appendChild(styleEl);

  var sec = el('section');
  sec.id = 'pkgSec';
  var h2 = el('h2', null, '④ 曲库（载入中…）');
  sec.appendChild(h2);

  var row1 = el('div', 'pk-row');
  var q = document.createElement('input');
  q.type = 'search';
  q.id = 'pkQ';
  q.placeholder = '搜歌名 / 歌手 / 编号';
  q.autocomplete = 'off';
  row1.appendChild(q);
  sec.appendChild(row1);

  var row2 = el('div', 'pk-row');
  var selKey = el('select'); selKey.id = 'pkKey';
  var selTempo = el('select'); selTempo.id = 'pkTempo';
  var selSort = el('select'); selSort.id = 'pkSort';
  row2.appendChild(selKey); row2.appendChild(selTempo); row2.appendChild(selSort);
  sec.appendChild(row2);

  var meta = el('div', 'pk-meta', '');
  sec.appendChild(meta);

  var list = el('div', 'pk-list');
  sec.appendChild(list);

  var pager = el('div', 'pk-pager');
  var pPrev = el('button', null, '◀ 上页');
  var pInfo = el('span', 'pk-pinfo', '');
  var pNext = el('button', null, '下页 ▶');
  pager.appendChild(pPrev); pager.appendChild(pInfo); pager.appendChild(pNext);
  sec.appendChild(pager);

  var row3 = el('div', 'pk-row');
  var prevBtn = el('button', null, '◀ 上一首');
  var nextBtn = el('button', null, '下一首 ▶');
  var randBtn = el('button', null, '随机');
  var stEl = el('span', 'pk-st', '');
  row3.appendChild(prevBtn); row3.appendChild(nextBtn); row3.appendChild(randBtn); row3.appendChild(stEl);
  sec.appendChild(row3);

  function mount() {
    var playBtn = document.getElementById('play');
    var host = playBtn ? playBtn.closest('section') : null;
    if (host && host.parentNode) host.parentNode.insertBefore(sec, host.nextSibling);
    else (document.querySelector('main') || document.body).appendChild(sec);
  }
  mount();

  function keyLabel(k) {
    if (!k) return '';
    var p = k.split(':');
    return p[0] + (p[1] === 'min' ? ' 小调' : ' 大调');
  }
  function tempoLabel(b) {
    if (!b) return '';
    return b + ' BPM';
  }

  function fillTempo() {
    var opt = function (v, t) { var o = document.createElement('option'); o.value = v; o.textContent = t; return o; };
    selTempo.innerHTML = '';
    selTempo.appendChild(opt('all', '全部速度'));
    selTempo.appendChild(opt('slow', '慢 <70'));
    selTempo.appendChild(opt('mid', '中 70–100'));
    selTempo.appendChild(opt('fast', '快 >100'));
  }
  function fillKey() {
    var keys = {}, arr = [];
    st.list.forEach(function (s) { if (s.k && !keys[s.k]) { keys[s.k] = 1; arr.push(s.k); } });
    arr.sort(function (a, b) { return keyLabel(a).localeCompare(keyLabel(b), 'zh'); });
    var opt = function (v, t) { var o = document.createElement('option'); o.value = v; o.textContent = t; return o; };
    selKey.innerHTML = '';
    selKey.appendChild(opt('all', '全部调性'));
    selKey.appendChild(opt('maj', '大调'));
    selKey.appendChild(opt('min', '小调'));
    arr.forEach(function (k) { selKey.appendChild(opt(k, keyLabel(k))); });
  }
  function fillSort() {
    var opt = function (v, t) { var o = document.createElement('option'); o.value = v; o.textContent = t; return o; };
    selSort.innerHTML = '';
    selSort.appendChild(opt('id', '按编号'));
    selSort.appendChild(opt('title', '按歌名'));
    selSort.appendChild(opt('bpm', '按速度'));
    selSort.appendChild(opt('vel', '按力度'));
    selSort.appendChild(opt('artist', '按歌手'));
  }

  function apply() {
    var qq = st.q.trim().toLowerCase();
    var curSong = st.idx >= 0 ? st.view[st.idx] : null;
    var out = st.list.filter(function (s) {
      if (qq && (s.t + ' ' + s.a + ' ' + s.i).toLowerCase().indexOf(qq) < 0) return false;
      if (st.key !== 'all') {
        if (st.key === 'maj' && !/:maj$/.test(s.k || '')) return false;
        if (st.key === 'min' && !/:min$/.test(s.k || '')) return false;
        if (st.key !== 'maj' && st.key !== 'min' && s.k !== st.key) return false;
      }
      if (st.tempo !== 'all') {
        var b = s.b || 0;
        if (st.tempo === 'slow' && !(b && b < 70)) return false;
        if (st.tempo === 'mid' && !(b >= 70 && b <= 100)) return false;
        if (st.tempo === 'fast' && !(b > 100)) return false;
      }
      return true;
    });
    if (st.sort === 'title') out.sort(function (a, b) { return a.t.localeCompare(b.t, 'zh'); });
    else if (st.sort === 'bpm') out.sort(function (a, b) { return (a.b || 0) - (b.b || 0); });
    else if (st.sort === 'vel') out.sort(function (a, b) { return (a.v || 0) - (b.v || 0); });
    else if (st.sort === 'artist') out.sort(function (a, b) { return a.a.localeCompare(b.a, 'zh') || (a.i < b.i ? -1 : 1); });
    else out.sort(function (a, b) { return a.i < b.i ? -1 : 1; });
    st.view = out;
    /* 当前选中的曲子若还在筛选结果里就跟着走，否则清空，避免「下一首」从旧位置乱跳 */
    var ni = curSong ? out.indexOf(curSong) : -1;
    st.idx = ni;
    st.page = ni >= 0 ? Math.floor(ni / PAGE_SIZE) : 0;
    render();
  }

  function pageCount() {
    return Math.max(1, Math.ceil(st.view.length / PAGE_SIZE));
  }

  function render() {
    list.innerHTML = '';
    var items = st.view, total = items.length;
    if (!total) {
      list.appendChild(el('div', 'pk-more', st.list.length ? '没有匹配的曲子，换个关键词或放宽筛选' : '曲库为空'));
      pager.style.display = 'none';
      meta.textContent = st.list.length ? '筛出 0 / ' + st.list.length + ' 首' : '共 0 首';
      return;
    }
    var pc = pageCount();
    if (st.page > pc - 1) st.page = pc - 1;
    if (st.page < 0) st.page = 0;
    var start = st.page * PAGE_SIZE, end = Math.min(start + PAGE_SIZE, total);
    for (var i = start; i < end; i++) {
      var s = items[i];
      var b = el('button', 'pk-item');
      b.dataset.idx = String(i);
      b.appendChild(el('span', 'n', '#' + s.i));
      b.appendChild(el('span', 't', s.t));
      if (s.a) b.appendChild(el('span', 'a', s.a));
      b.appendChild(el('span', 'm', [keyLabel(s.k), tempoLabel(s.b)].filter(Boolean).join(' · ')));
      /* 末列 = 平均力度（1–127）：挑曲子时能一眼看出这首是轻轻的还是砸的 */
      if (s.v) {
        var vEl = el('span', 'v', String(s.v));
        vEl.title = '平均力度 ' + s.v;
        b.appendChild(vEl);
      }
      if (st.idx >= 0 && items[st.idx] === s) b.classList.add('on');
      b.addEventListener('click', function () {
        var k = Number(this.dataset.idx);
        st.idx = k;
        markOn();
        load(st.view[k]);
      });
      list.appendChild(b);
    }
    pager.style.display = '';
    pInfo.textContent = '第 ' + (st.page + 1) + ' / ' + pc + ' 页';
    pPrev.disabled = st.page === 0;
    pNext.disabled = st.page >= pc - 1;
    meta.textContent = (total === st.list.length
      ? '共 ' + st.list.length + ' 首'
      : '筛出 ' + total + ' / ' + st.list.length + ' 首') + ' · ' + (start + 1) + '–' + end + ' · 末列=力度';
    list.scrollTop = 0;
  }

  function markOn() {
    var nodes = list.querySelectorAll('.pk-item');
    for (var i = 0; i < nodes.length; i++) {
      nodes[i].classList.toggle('on', Number(nodes[i].dataset.idx) === st.idx);
    }
    var cur = list.querySelector('.pk-item.on');
    if (cur && cur.scrollIntoView) cur.scrollIntoView({ block: 'nearest' });
  }

  function load(s) {
    if (!s) return;
    if (typeof parseMidi !== 'function' || typeof setSong !== 'function') {
      stEl.textContent = '页面未就绪';
      return;
    }
    stEl.textContent = '载入中…';
    fetch('songs/' + s.f).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.arrayBuffer();
    }).then(function (buf) {
      setSong(parseMidi(buf), '#' + s.i + ' ' + s.t + (s.a ? ' — ' + s.a : ''));
      stEl.textContent = '已载入 #' + s.i;
    }).catch(function (e) {
      stEl.textContent = '载入失败：' + e.message;
    });
  }

  var timer = 0;
  q.addEventListener('input', function () {
    clearTimeout(timer);
    var v = q.value;
    timer = setTimeout(function () { st.q = v; apply(); }, 120);
  });
  selKey.addEventListener('change', function () { st.key = selKey.value; apply(); });
  selTempo.addEventListener('change', function () { st.tempo = selTempo.value; apply(); });
  selSort.addEventListener('change', function () { st.sort = selSort.value; apply(); });
  /* 跳到某一首：跨页时自动翻到它所在页，保证列表里能看到高亮 */
  function gotoIdx(k) {
    if (!st.view.length) return;
    if (k < 0) k = 0;
    if (k > st.view.length - 1) k = st.view.length - 1;
    st.idx = k;
    var p = Math.floor(k / PAGE_SIZE);
    if (p !== st.page) { st.page = p; render(); }
    markOn();
    load(st.view[k]);
  }

  prevBtn.addEventListener('click', function () {
    gotoIdx(st.idx < 0 ? 0 : st.idx - 1);
  });
  nextBtn.addEventListener('click', function () {
    gotoIdx(st.idx < 0 ? 0 : st.idx + 1);
  });
  randBtn.addEventListener('click', function () {
    if (!st.view.length) return;
    gotoIdx(Math.floor(Math.random() * st.view.length));   /* 全量随机，不受当前页限制 */
  });
  pPrev.addEventListener('click', function () {
    if (st.page > 0) { st.page--; render(); }
  });
  pNext.addEventListener('click', function () {
    if (st.page < pageCount() - 1) { st.page++; render(); }
  });

  fillTempo(); fillSort();

  fetch('songs/index.json').then(function (r) {
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.json();
  }).then(function (data) {
    st.list = Array.isArray(data) ? data : [];
    h2.textContent = '④ 曲库（POP909 中文流行 · ' + st.list.length + ' 首）';
    fillKey();
    apply();
  }).catch(function (e) {
    h2.textContent = '④ 曲库（未打包）';
    meta.textContent = '没有读到 songs/index.json：' + e.message;
  });
})();
