/* 手碟 · 九音 —— 实验曲库（研究用，独立于 rocomusic 社区曲库）
 *
 * 主方案：自部署服务器（server/explib_server.py）上的只读 SQLite。
 *   · 打开面板只请求 /api/experimental/meta（小 JSON：首数、中文分类表）
 *   · 只有点「搜索」或在搜索框回车才请求 /api/experimental/search，一页 40 条
 *   · 点「加载更多」带游标请求下一页；新搜索会取消上一次未完成的请求
 *   · 点曲目才取 /api/experimental/score/<id>/<策略>
 *   浏览器里不下载、不缓存整个目录库。
 * 纯静态启动（serve.py / 无 API）时：只演示仓库自带的 22 首 experimental-samples/（小 JSON）。
 * 质量档 A/B/C 是工程筛选，不是听感；自动转换，未经试听。
 */
(function (global) {
  'use strict';

  const SAMPLES = 'experimental-samples/';
  const PAGE = 40;
  const MODE_NAME = {
    duetc: '两音+轮廓（默认）', duet: '两音（旧 DP）', full: '原样（不删音）', melody: '只留最高音'
  };
  // 样例 JSON 的字段下标（与 tools/corpus/build_explib_db.py FIELDS 一致；旧 13 列也能读）
  const F = { id: 0, title: 1, by: 2, lib: 3, lic: 4, url: 5, shift: 6, notes: 7, sec: 8, tier: 9, m: 10, modes: 11, dup: 12, genres: 13 };

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }
  const pct = (x) => (x == null ? '—' : Math.round(x * 100) + '%');

  function licTag(code) {
    if (!code) return '<span class="lib-tag is-raw">许可未知</span>';
    if (String(code).indexOf('冲突') >= 0) return '<span class="lib-tag is-raw">' + esc(code) + '</span>';
    return '<span class="lib-tag is-pick">' + esc(code) + '</span>';
  }

  function ExpLib(opts) {
    this.onLoad = (opts && opts.onLoad) || function () {};
    this.root = null;
    this.manifest = null;
    this.genreIndex = null;
    this.engine = null;          // 'server' | 'samples'
    this.cursor = null;          // 服务器 keyset 游标
    this.ctrl = null;            // 当前请求的 AbortController
    this.view = [];
    this.total = 0;
    this.shown = 0;
    this.lib = 'all';
    this.tier = 'A';
    this.genre = 'all';
    this.mode = 'duetc';
    this.q = '';
    this.build();
  }

  ExpLib.prototype.build = function () {
    const veil = document.createElement('div');
    veil.className = 'lib-veil exp-veil';
    veil.id = 'exp-panel';
    veil.hidden = true;
    veil.innerHTML =
      '<div class="lib-card" role="dialog" aria-modal="true" aria-labelledby="exp-title">'
      + '<header class="lib-head"><h2 id="exp-title">实验曲库 <small class="exp-badge">研究用 · 自动转换</small></h2>'
      + '<span class="lib-count" id="exp-count"></span>'
      + '<button id="exp-close" class="io-x" type="button" aria-label="关闭">&times;</button></header>'
      + '<div class="lib-tools">'
      + '<input id="exp-q" class="lib-q" type="search" placeholder="搜标题 / 作曲 / 分类（回车）" autocomplete="off" spellcheck="false" aria-label="搜索实验曲库">'
      + '<select id="exp-lib" class="lib-sort" aria-label="来源库"><option value="all">全部来源</option><option value="pdmx">PDMX</option><option value="giant">GiantMIDI</option></select>'
      + '<select id="exp-tier" class="lib-sort" aria-label="质量档"><option value="A">A 档</option><option value="B">B 档</option><option value="C">C 档</option><option value="all">全部档</option></select>'
      + '<select id="exp-genre" class="lib-sort" aria-label="分类"><option value="all">全部分类</option></select>'
      + '<select id="exp-mode" class="lib-sort" aria-label="简化方式"></select>'
      + '<button id="exp-go" class="lib-sort exp-btn" type="button">搜索</button>'
      + '</div>'
      + '<p class="exp-note" id="exp-note"></p>'
      + '<div class="lib-list" id="exp-list" role="listbox" aria-label="实验曲目列表"></div>'
      + '<footer class="lib-foot"><button id="exp-more" class="lib-sort exp-btn" type="button" hidden>加载更多</button>'
      + '<span class="lib-credit">PDMX / GiantMIDI 自动转换，与上方「社区曲库」不是同一批；未经试听。A/B/C 是工程筛选。分类来自 PDMX 元数据（中文）。</span></footer>'
      + '</div>';
    document.body.appendChild(veil);
    const $ = (id) => document.getElementById(id);
    this.el = { veil: veil, list: $('exp-list'), q: $('exp-q'), lib: $('exp-lib'), tier: $('exp-tier'),
      genre: $('exp-genre'), mode: $('exp-mode'), count: $('exp-count'), more: $('exp-more'), note: $('exp-note'), close: $('exp-close'), go: $('exp-go') };
    const self = this;
    this.el.close.addEventListener('click', function () { self.close(); });
    veil.addEventListener('click', function (e) { if (e.target === veil) self.close(); });
    // 筛选改动不自动查询：点「搜索」或回车统一生效
    this.el.mode.addEventListener('change', function () { self.mode = self.el.mode.value; });
    this.el.go.addEventListener('click', function () { self.search(); });
    this.el.q.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); self.search(); }
    });
    this.el.more.addEventListener('click', function () { self.more(); });
    this.el.list.addEventListener('click', function (e) {
      const item = e.target.closest('.lib-item');
      if (item) self.pick(item.dataset.id);
    });
  };

  ExpLib.prototype.setModes = function (modes) {
    modes = modes && modes.length ? modes : ['duetc'];
    this.el.mode.innerHTML = modes.map(function (m) {
      return '<option value="' + m + '">' + esc(MODE_NAME[m] || m) + '</option>';
    }).join('');
    this.mode = modes[0];
  };

  ExpLib.prototype.setGenres = function (order) {
    const opts = ['<option value="all">全部分类</option>'];
    (order || []).forEach(function (g) {
      opts.push('<option value="' + esc(g.key) + '">' + esc(g.zh) + (g.n != null ? '（' + g.n + '）' : '') + '</option>');
    });
    opts.push('<option value="none">无分类</option>');
    this.el.genre.innerHTML = opts.join('');
  };

  // 只取小元数据：服务器 meta，或样例 manifest。不查目录。
  ExpLib.prototype.load = async function () {
    if (this.engine) return this.manifest;
    try {
      const res = await fetch(new URL('api/experimental/meta', document.baseURI), { cache: 'no-store' });
      const type = res.headers.get('content-type') || '';
      if (res.ok && type.indexOf('json') >= 0) {
        this.manifest = await res.json();
        this.engine = 'server';
        this.setModes(this.manifest.modes);
        this.setGenres(this.manifest.genre_order);
        this.el.note.textContent = '服务器实验曲库 · ' + this.manifest.songs + ' 首 · 算法 ' + this.manifest.algo
          + ' · 点「搜索」才查询，每次一页 · 与社区曲库（rocomusic 分享）分开';
        return this.manifest;
      }
    } catch (e) { /* 没有 API：纯静态 */ }
    const res = await fetch(new URL(SAMPLES + 'manifest.json', document.baseURI));
    if (!res.ok) throw new Error('没有实验曲库服务（server/explib_server.py），也没找到样例（文档/06）');
    this.manifest = await res.json();
    this.engine = 'samples';
    this.setModes(this.manifest.modes);
    try {
      const g = await fetch(new URL(SAMPLES + (this.manifest.genre_index || 'genre_index.json'), document.baseURI));
      if (g.ok) { this.genreIndex = await g.json(); this.setGenres(this.genreIndex.order); }
    } catch (e) { /* */ }
    this.el.note.textContent = '纯静态演示：仓库样例 ' + this.manifest.songs + ' 首（完整 22 万首需在服务器上跑 server/explib_server.py，见 文档/06）';
    return this.manifest;
  };

  ExpLib.prototype.readForm = function () {
    this.q = this.el.q.value.trim();
    this.lib = this.el.lib.value;
    this.tier = this.el.tier.value;
    this.genre = this.el.genre.value;
  };

  // 新搜索：只在按钮/回车时调用
  ExpLib.prototype.search = async function () {
    this.readForm();
    if (this.ctrl) this.ctrl.abort();
    this.ctrl = new AbortController();
    this.cursor = null;
    this.shown = 0;
    this.byId = {};
    this.total = null;
    this.el.list.innerHTML = '<p class="lib-empty">查询中…</p>';
    this.el.more.hidden = true;
    try {
      await this.load();
      if (this.engine === 'server') await this.pageServer(true, this.ctrl.signal);
      else await this.searchSamples();
    } catch (err) {
      if (err && err.name === 'AbortError') return;
      this.el.list.innerHTML = '<p class="lib-empty">' + esc(err.message) + '</p>';
    }
  };

  ExpLib.prototype.pageServer = async function (reset, signal) {
    const p = new URLSearchParams();
    if (this.q) p.set('q', this.q);
    p.set('lib', this.lib); p.set('tier', this.tier); p.set('genre', this.genre);
    p.set('limit', String(PAGE));
    if (!reset && this.cursor) p.set('after', this.cursor);
    const res = await fetch(new URL('api/experimental/search?' + p.toString(), document.baseURI), { signal: signal });
    const d = await res.json().catch(function () { return {}; });
    if (!res.ok || d.error) throw new Error(d.error || ('查询失败 HTTP ' + res.status));
    if (reset) { this.el.list.innerHTML = ''; this.total = d.total; }
    this.appendRows(d.items || []);
    this.cursor = d.next || null;
    if (reset && !this.shown) this.el.list.innerHTML = '<p class="lib-empty">这个条件下没有曲目</p>';
    this.el.count.textContent = (this.total == null ? '较多' : this.total) + ' 首' + (this.q || this.genre !== 'all' ? '（已筛选）' : '') + ' · 已显示 ' + this.shown;
    this.el.more.hidden = !this.cursor;
  };

  ExpLib.prototype.more = function () {
    if (this.loadingMore) return;
    const self = this;
    if (this.engine === 'server') {
      if (!this.cursor) return;
      this.loadingMore = true;
      const signal = this.ctrl ? this.ctrl.signal : undefined;
      this.pageServer(false, signal).catch(function (err) {
        if (err && err.name !== 'AbortError') self.el.count.textContent = err.message;
      }).finally(function () { self.loadingMore = false; });
    } else {
      this.renderSamples(false);
    }
  };

  ExpLib.prototype.appendRows = function (rows) {
    let buf = '';
    for (let i = 0; i < rows.length; i++) {
      const r = rows[i];
      this.byId[r.id] = r;
      buf += this.itemHtml(r);
    }
    if (buf) this.el.list.insertAdjacentHTML('beforeend', buf);
    this.shown += rows.length;
  };

  ExpLib.prototype.itemHtml = function (r) {
    const m = r.m || {};
    const sub = [];
    if (r.by) sub.push(r.by);
    sub.push(r.lib === 'giant' ? 'GiantMIDI' : 'PDMX');
    if (r.genres) sub.push(r.genres);
    sub.push('移调 ' + (r.shift > 0 ? '+' : '') + r.shift);
    sub.push('保留 ' + pct(m.k) + ' · 音级改 ' + pct(m.pc) + ' · 只差八度 ' + pct(m.o)
      + ' · 方向反 ' + pct(m.r) + ' · ' + (m.nps || 0) + ' 键/秒');
    return '<button class="lib-item" type="button" role="option" data-id="' + esc(r.id) + '">'
      + '<span class="lib-main"><span class="lib-title">' + esc(r.title || r.id) + '</span>'
      + '<span class="lib-sub">' + esc(sub.join(' · ')) + '</span></span>'
      + '<span class="lib-tag is-' + (r.tier === 'A' ? 'done' : 'raw') + '">' + esc(r.tier) + ' 档</span>'
      + (r.genres ? '<span class="lib-tag is-pick">' + esc(String(r.genres).split('、')[0]) + '</span>' : '')
      + licTag(r.lic) + '</button>';
  };

  /* ---------- 纯静态：仓库 22 首样例（小 JSON，全部读进来没问题） ---------- */

  ExpLib.prototype.searchSamples = async function () {
    if (!this.sampleRows) {
      const all = [];
      for (const s of (this.manifest.shards || [])) {
        const res = await fetch(new URL(SAMPLES + 'catalog/' + s.file, document.baseURI));
        if (!res.ok) throw new Error('样例目录 ' + s.file + ' HTTP ' + res.status);
        (await res.json()).forEach(function (r) {
          all.push({ id: r[F.id], title: r[F.title], by: r[F.by], lib: r[F.lib], lic: r[F.lic], url: r[F.url],
            shift: r[F.shift], notes: r[F.notes], sec: r[F.sec], tier: r[F.tier], m: r[F.m] || {},
            modes: Array.isArray(r[F.modes]) ? r[F.modes] : String(r[F.modes] || 'duetc').split(','),
            genres: r[F.genres] || '' });
        });
      }
      this.sampleRows = all;
    }
    const terms = this.q.toLowerCase().split(/\s+/).filter(Boolean);
    const zh = this.genreIndex && (this.genreIndex.order || []).filter((g) => g.key === this.genre)[0];
    this.view = this.sampleRows.filter((r) => {
      if (this.lib !== 'all' && r.lib !== this.lib) return false;
      if (this.tier !== 'all' && r.tier !== this.tier) return false;
      if (this.genre === 'none' && r.genres) return false;
      if (this.genre !== 'all' && this.genre !== 'none' && !(zh && r.genres.indexOf(zh.zh) >= 0)) return false;
      const h = (r.title + ' ' + (r.by || '') + ' ' + r.genres).toLowerCase();
      return terms.every(function (t) { return h.indexOf(t) >= 0; });
    });
    this.total = this.view.length;
    this.renderSamples(true);
  };

  ExpLib.prototype.renderSamples = function (reset) {
    if (reset) { this.el.list.innerHTML = ''; this.shown = 0; this.byId = {}; }
    this.appendRows(this.view.slice(this.shown, this.shown + PAGE));
    if (reset && !this.view.length) this.el.list.innerHTML = '<p class="lib-empty">这个条件下没有曲目</p>';
    this.el.count.textContent = this.total + ' 首（样例）';
    this.el.more.hidden = this.shown >= this.view.length;
  };

  ExpLib.prototype.scoreUrl = function (id, mode) {
    if (this.engine === 'server') return new URL('api/experimental/score/' + id + '/' + mode, document.baseURI);
    return new URL(SAMPLES + 'scores/' + id.slice(0, 2) + '/' + id + '.' + mode + '.score', document.baseURI);
  };

  ExpLib.prototype.pick = async function (id) {
    const r = this.byId[id];
    if (!r) return;
    const mode = (r.modes || []).indexOf(this.mode) >= 0 ? this.mode : (r.modes || ['duetc'])[0];
    try {
      let used = mode;
      let res = await fetch(this.scoreUrl(id, mode));
      if (!res.ok && mode !== 'duetc') {
        res = await fetch(this.scoreUrl(id, 'duetc'));
        used = 'duetc';
      }
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const text = await res.text();
      this.close();
      this.onLoad({
        text: text, entry: r, mode: used,
        modeName: (MODE_NAME[used] || used) + (used !== mode ? '（未下载「' + (MODE_NAME[mode] || mode) + '」分包，已退回默认）' : ''),
        url: r.url
      });
    } catch (err) {
      this.el.count.textContent = '这首载入失败：' + err.message;
    }
  };

  ExpLib.prototype.open = function () {
    const self = this;
    this.el.veil.hidden = false;
    this.load().then(function () {
      if (!self.shown) self.el.list.innerHTML = '<p class="lib-empty">选好条件后点「搜索」（不填关键词＝按标题浏览第一页）</p>';
    }).catch(function (err) {
      self.el.list.innerHTML = '<p class="lib-empty">' + esc(err.message) + '</p>';
    });
  };

  ExpLib.prototype.close = function () { this.el.veil.hidden = true; };

  global.HandpanExpLib = ExpLib;
  // 兼容旧代码：FIELDS 仍导出（loadExperimental 用 entry 对象字段，不再依赖数组下标）
  global.HandpanExpLib.FIELDS = F;
})(window);
