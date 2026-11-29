/* 手碟 · 九音 —— 曲库面板
 *
 * 曲谱按需加载：首屏只拿清单（完整 songs/index.json 约 260 KB；精简
 * 部署用 songs/picks.json），点哪首才 fetch songs/mid/<id>.mid，不预载音频也不预载谱面。
 *
 * 这里只管「挑」，不管「放」：挑完把曲目对象交给 onPick，载入播放归 app.js。
 * 内置的 4 首 `.score` 也放在这个面板里（顶部「精选」），入口只留一个。
 */
(function (global) {
  'use strict';

  const INDEX_URL = 'songs/index.json';
  const PAGE = 40;          // 一次渲染多少条：再多手机就会卡在滚动上

  /* 搜索：空格分词、全部命中才算。字段先拼成一个小写串，
     1019 条每次查询扫一遍也就 1~2 ms，不值得建倒排索引。 */
  function prepare(list) {
    list.forEach(function (s) {
      s._h = [s.title, s.up || '', s.au || '', s.game || '', (s.tags || []).join(' ')]
        .join(' ').toLowerCase();
    });
    return list;
  }

  function matches(song, terms) {
    for (let i = 0; i < terms.length; i++) {
      if (song._h.indexOf(terms[i]) < 0) return false;
    }
    return true;
  }

  function sortList(list, sort) {
    if (sort === 'notes') {
      return list.slice().sort(function (a, b) { return b.notes - a.notes; });
    }
    if (sort === 'title') {
      return list.slice().sort(function (a, b) { return a.title.localeCompare(b.title, 'zh-Hans-CN'); });
    }
    return list;  // hot：索引里已经排好了（成品优先 + 热度）
  }

  function query(list, text, filter, sort) {
    const terms = (text || '').trim().toLowerCase().split(/\s+/).filter(Boolean);
    let out = list;
    if (filter === 'done') out = out.filter(function (s) { return s.done === 1; });
    else if (filter === 'raw') out = out.filter(function (s) { return s.done !== 1; });
    if (terms.length) out = out.filter(function (s) { return matches(s, terms); });
    return sortList(out, sort);
  }

  function fmtTime(sec) {
    sec = Math.max(0, Math.round(sec || 0));
    const m = Math.floor(sec / 60);
    const r = sec % 60;
    return m + ':' + (r < 10 ? '0' : '') + r;
  }

  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }

  /* 精简模式（服务器上只放几首时用）：
     清单换成 picks.json，搜索 / 筛选 / 排序 / 实验曲库入口全部收起来，
     面板只剩「精选 + 转录对照」两段。见 app.js 的 initLibrary。 */
  function Library(opts) {
    opts = opts || {};
    this.onPick = opts.onPick || function () {};
    this.builtin = opts.builtin || [];
    this.indexUrl = opts.indexUrl || INDEX_URL;
    this.shortlist = !!opts.shortlist;

    this.all = [];
    this.view = [];
    this.shown = 0;
    this.fetching = null;
    this.text = '';
    this.filter = 'all';
    this.sort = 'hot';

    const $ = function (id) { return document.getElementById(id); };
    this.el = {
      veil: $('lib-panel'),
      list: $('lib-list'),
      q: $('lib-q'),
      count: $('lib-count'),
      sort: $('lib-sort'),
      filter: $('lib-filter'),
      more: $('lib-more'),
      close: $('lib-close')
    };
    if (this.shortlist) this.applyShortChrome();
    this.bind();
  }

  /** 精简模式的面板外观：藏工具条、改标题，露出来的只剩列表本身 */
  Library.prototype.applyShortChrome = function () {
    const card = document.querySelector('#lib-panel .lib-card');
    if (card) card.classList.add('is-short');
    const title = document.getElementById('lib-title');
    if (title) title.textContent = '曲库 · 精简';
    const btn = document.getElementById('btn-lib');
    if (btn) btn.title = '曲库：内置谱与两版转录对照';
  };

  /** 曲库清单只拉一次。失败了下次打开还能重试，不用刷新页面。 */
  Library.prototype.load = function () {
    if (this.all.length) return Promise.resolve(this.all);
    if (this.fetching) return this.fetching;
    const self = this;
    this.fetching = fetch(new URL(this.indexUrl, document.baseURI))
      .then(function (res) {
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json();
      })
      .then(function (data) {
        self.all = prepare(data.songs || []);
        return self.all;
      })
      .catch(function (err) {
        self.fetching = null;
        throw err;
      });
    return this.fetching;
  };

  Library.prototype.bind = function () {
    const self = this;
    const el = this.el;

    el.close.addEventListener('click', function () { self.close(); });
    el.veil.addEventListener('click', function (e) {
      if (e.target === el.veil) self.close();
    });

    // 输入 200 ms 防抖：手机键盘每敲一下就重排 1019 条会顿
    let timer = 0;
    el.q.addEventListener('input', function () {
      clearTimeout(timer);
      timer = setTimeout(function () { self.apply(el.q.value); }, 200);
    });
    el.q.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') {
        e.preventDefault();
        clearTimeout(timer);
        self.apply(el.q.value);
        const first = el.list.querySelector('.lib-item:not(.is-builtin)');
        if (first) first.click();
      } else if (e.key === 'Escape' && el.q.value) {
        e.preventDefault();      // 有内容时 Esc 先清空，别直接关面板
        el.q.value = '';
        self.apply('');
      }
    });

    el.filter.addEventListener('click', function (e) {
      const btn = e.target.closest('button[data-f]');
      if (!btn) return;
      self.filter = btn.dataset.f;
      el.filter.querySelectorAll('button').forEach(function (b) {
        b.classList.toggle('is-on', b === btn);
      });
      self.apply(el.q.value);
    });

    el.sort.addEventListener('change', function () {
      self.sort = el.sort.value;
      self.apply(el.q.value);
    });

    el.list.addEventListener('click', function (e) {
      const item = e.target.closest('.lib-item');
      if (!item) return;
      if (item.dataset.builtin != null) {
        self.onPick({ builtin: item.dataset.builtin });
        return;
      }
      const song = self.byId[item.dataset.id];
      if (song) self.onPick({ song: song });
    });

    // 只在列表区域监听：整个面板滚到底不该继续灌数据
    el.list.addEventListener('scroll', function () {
      if (el.list.scrollTop + el.list.clientHeight > el.list.scrollHeight - 160) self.more();
    }, { passive: true });

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !el.veil.hidden && document.activeElement !== el.q) self.close();
    });
  };

  Library.prototype.open = function () {
    const self = this;
    this.el.veil.hidden = false;
    // 精简模式没有搜索框，别去 focus 一个藏起来的输入（会让页面往左上跳）
    if (!this.shortlist) this.el.q.focus({ preventScroll: true });
    if (this.all.length) {
      this.apply(this.el.q.value);
      return;
    }
    this.el.list.innerHTML = '<p class="lib-empty">曲目载入中…</p>';
    this.load().then(function () {
      self.apply(self.el.q.value);
    }).catch(function (err) {
      console.error('曲库清单载入失败', err);
      self.el.list.innerHTML = '<p class="lib-empty">曲库载入失败：' + esc(err.message) + '</p>';
    });
  };

  Library.prototype.close = function () {
    this.el.veil.hidden = true;
  };

  Library.prototype.apply = function (text) {
    this.text = this.shortlist ? '' : (text || '');
    this.view = this.shortlist ? this.all.slice() : query(this.all, this.text, this.filter, this.sort);
    if (!this.byId) {
      const byId = {};
      this.all.forEach(function (s) { byId[s.id] = s; });
      this.byId = byId;
    }
    this.shown = 0;
    this.el.list.scrollTop = 0;
    this.render(true);
  };

  Library.prototype.itemHtml = function (s) {
    const sub = [];
    if (s.up) sub.push(s.up);
    if (s.game) sub.push(s.game);
    const bits = [];
    if (s.notes) bits.push(s.notes + ' 音');
    if (s.chords) bits.push(s.chords + ' 组和弦');
    if (s.sec) bits.push(fmtTime(s.sec));
    if (bits.length) sub.push(bits.join(' / '));

    // 自带 tag 的（转录对照那几首）按 tag 显示，其余沿用「已适配 / 原始谱」
    const tag = s.tag
      ? '<span class="lib-tag is-done">' + esc(s.tag) + '</span>'
      : s.done
        ? '<span class="lib-tag is-done">已适配</span>'
        : '<span class="lib-tag is-raw">原始谱</span>';

    return '<button class="lib-item" type="button" role="option" data-id="' + s.id + '">'
      + '<span class="lib-main">'
      + '<span class="lib-title">' + esc(s.title) + '</span>'
      + '<span class="lib-sub">' + esc(sub.join(' · ')) + '</span>'
      + '</span>' + tag + '</button>';
  };

  Library.prototype.render = function (reset) {
    const el = this.el;
    let html = '';

    // 精选只在「没搜索词 + 没筛档」时出现，不然会挡住搜索结果
    if (reset && !this.text.trim() && this.filter === 'all' && this.builtin.length) {
      html += '<div class="lib-group">精选</div>';
      this.builtin.forEach(function (s) {
        html += '<button class="lib-item is-builtin" type="button" role="option" data-builtin="' + s.id + '">'
          + '<span class="lib-main">'
          + '<span class="lib-title">' + esc(s.title) + '</span>'
          + '<span class="lib-sub">' + esc(s.note || '内置曲目') + '</span>'
          + '</span><span class="lib-tag is-pick">内置</span></button>';
      });
      html += '<div class="lib-group">' + (this.shortlist ? '转录对照' : '曲库 <b>' + this.all.length + '</b> 首') + '</div>';
    }
    if (reset) el.list.innerHTML = html;

    const total = this.view.length;
    if (!total && reset) {
      el.list.insertAdjacentHTML('beforeend', '<p class="lib-empty">'
        + (this.shortlist ? '这份清单里没有曲目' : '没有匹配的曲目，换个关键词试试') + '</p>');
    }

    const next = Math.min(total, this.shown + PAGE);
    let buf = '';
    for (let i = this.shown; i < next; i++) buf += this.itemHtml(this.view[i]);
    if (buf) el.list.insertAdjacentHTML('beforeend', buf);
    this.shown = next;

    el.count.textContent = this.shortlist
      ? (this.builtin.length + total) + ' 首'      // 精选 + 转录对照 一起算，别只报清单条数
      : this.text.trim() || this.filter !== 'all'
        ? total + ' / ' + this.all.length
        : total + ' 首';
    el.more.textContent = this.shown < total ? '还有 ' + (total - this.shown) + ' 首，往下滚' : '';
  };

  Library.prototype.more = function () {
    if (this.shown < this.view.length) this.render(false);
  };

  global.HandpanLibrary = Library;
  global.HandpanLibrary.query = query;
  global.HandpanLibrary.prepare = prepare;
})(window);
