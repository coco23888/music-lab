/* 制谱页 · 简谱入口
 *
 * 两件事：
 *   1) 从中文简谱曲库（chinese-jianpu-corpus 精简版）搜索并载入——曲库是服务端
 *      只读接口 /api/jianpu；没装曲库时这里要老老实实说「没装」，别让人对着空列表猜。
 *   2) 手贴一段简谱（`1 1 5 5 | 6 6 5 -`），解析交给 jptext.js。
 *
 * 载入后走 player.fromJianpu()，和 MIDI 是同一条编配/播放链路，只是没有声部要挑。
 */
(function (global) {
  'use strict';

  const API = 'api/jianpu';
  const BPM = 96;              // 曲库不带速度，给一个中速；页面上还能再调
  const STATUS = { ok: '人工校对', ocr: '图片转写', converted: '转写', 'bare-numbers': '只有音高' };

  function $(id) { return document.getElementById(id); }

  function JpLib(player) {
    this.player = player;
    this.box = $('jp-lib');
    if (!this.box) return;
    this.q = $('jp-q');
    this.hits = $('jp-hits');
    this.msg = $('jp-msg');
    this.chips = $('jp-chips');
    this.count = $('jp-count');
    this.text = $('jp-text');
    this.total = 0;
    this.seq = 0;
    this.timer = 0;
    this.featured = [];
    this.bind();
    this.probe();
  }

  JpLib.prototype.say = function (s) { if (this.msg) this.msg.textContent = s || ''; };

  JpLib.prototype.bind = function () {
    const self = this;
    if (this.q) {
      this.q.addEventListener('input', function () {
        clearTimeout(self.timer);
        const v = self.q.value.trim();
        if (!v) { self.showFeatured(); return; }      // 清空＝回到熟歌列表，别留一片空白
        self.timer = setTimeout(function () { self.search(v); }, 260);
      });
      this.q.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') { clearTimeout(self.timer); self.search(self.q.value.trim()); }
      });
    }
    if (this.chips) {
      this.chips.addEventListener('click', function (e) {
        const b = e.target.closest('[data-q]');
        if (!b) return;
        const q = b.getAttribute('data-q');
        if (self.q) self.q.value = q;
        self.search(q);
      });
    }
    const load = $('jp-load');
    if (load) load.addEventListener('click', function () { self.loadText(); });
    if (this.hits) {
      this.hits.addEventListener('click', function (e) {
        const btn = e.target.closest('[data-id]');
        if (btn) self.pick(Number(btn.getAttribute('data-id')));
      });
    }
  };

  /** 先问一句「曲库装了没」：接口在但没数据时不能装成搜索无结果。
   *  顺手把熟歌列表拉下来——打开就有东西点，比一个空搜索框好懂。
   *  只拉 8 条：这一块紧跟在「选择文件」下面，撑太高会把导入设置挤到看不见。 */
  JpLib.prototype.probe = function () {
    const self = this;
    fetch(API + '?limit=8', { headers: { Accept: 'application/json' } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d || !d.ready) { self.say((d && d.reason) || '曲库不可用，可以直接贴简谱。'); return; }
        self.total = d.total || 0;
        if (self.count) self.count.textContent = ' · 共 ' + self.total.toLocaleString('zh-CN') + ' 首';
        self.featured = d.items || [];
        self.showFeatured();
      })
      .catch(function () {
        self.say('连不上曲库（离线打开或服务没起）。手贴简谱仍然可用。');
      });
  };

  /** 熟歌列表：默认视图。点一首＝直接载入，不用先搜。 */
  JpLib.prototype.showFeatured = function () {
    if (!this.featured.length) { this.say('输入歌名搜索；也可以直接贴简谱。'); return; }
    this.render(this.featured, '');
    if (this.chips) {
      this.chips.innerHTML = this.featured.slice(0, 6).map(function (it) {
        return '<button class="jp-chip" type="button" data-q="' + String(it.title).replace(/"/g, '&quot;') + '">'
          + String(it.title).replace(/[<>&]/g, function (c) {
            return { '<': '&lt;', '>': '&gt;', '&': '&amp;' }[c];
          }) + '</button>';
      }).join('');
    }
    this.say('曲库里的熟歌，点一首载入；也可以在上面的框里搜别的。');
  };

  JpLib.prototype.search = function (q) {
    const self = this;
    if (!q) return;
    const mine = ++this.seq;
    fetch(API + '?limit=24&q=' + encodeURIComponent(q), { headers: { Accept: 'application/json' } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (mine !== self.seq) return;            // 打字快时只认最后一次
        if (!d || !d.ready) { self.say((d && d.reason) || '曲库不可用。'); return; }
        self.render(d.items || [], q);
      })
      .catch(function (err) { if (mine === self.seq) self.say('搜索失败：' + err.message); });
  };

  JpLib.prototype.render = function (items, q) {
    if (!this.hits) return;
    if (!items.length) {
      this.hits.innerHTML = '';
      if (q) this.say('没有「' + q + '」——曲库是旋律谱，冷门曲可能没收；换短一点的歌名试试。');
      return;
    }
    this.hits.innerHTML = items.map(function (it) {
      const tag = STATUS[it.status] || it.status || '';
      const sub = [tag, (it.n_notes || 0) + ' 音', it.source_host || ''].filter(Boolean).join(' · ');
      const title = String(it.title || '').replace(/[<>&]/g, function (c) {
        return { '<': '&lt;', '>': '&gt;', '&': '&amp;' }[c];
      });
      return '<button class="lib-item" type="button" role="option" data-id="' + it.id + '">'
        + '<span class="lib-main"><span class="lib-title">' + title + '</span>'
        + '<span class="lib-sub">' + sub + '</span></span></button>';
    }).join('');
    this.say(items.length + ' 条结果，点一首载入。' + (items[0].status === 'ocr' ? '（图片转写，可能有错音，听完再定）' : ''));
  };

  JpLib.prototype.pick = function (id) {
    const self = this;
    this.say('正在取谱…');
    fetch(API + '/' + id, { headers: { Accept: 'application/json' } })
      .then(function (r) { return r.json(); })
      .then(function (row) {
        if (!row || !row.score) throw new Error((row && row.error) || '这首没取到');
        const r = self.player.fromJianpu(row.score, row.title, { bpm: BPM });
        const desc = global.HandpanJpText ? global.HandpanJpText.describe(r) : (r.notes.length + ' 个音');
        const note = row.status === 'ocr' ? '（图片转写，个别音可能不准）' : '';
        self.say(row.title + '：' + desc + note);
        if (self.player.studio) self.player.studio.notice('已载入简谱《' + row.title + '》' + note);
      })
      .catch(function (err) { self.say('载入失败：' + err.message); });
  };

  JpLib.prototype.loadText = function () {
    const raw = this.text ? this.text.value.trim() : '';
    if (!raw) { this.say('先贴一段简谱，例如：1 1 5 5 | 6 6 5 -'); return; }
    try {
      const r = this.player.fromJianpu(raw, '粘贴的简谱', { bpm: BPM });
      const desc = global.HandpanJpText ? global.HandpanJpText.describe(r) : (r.notes.length + ' 个音');
      this.say('已载入：' + desc);
      if (this.player.studio) this.player.studio.notice('已载入粘贴的简谱：' + desc);
    } catch (err) {
      this.say('解析失败：' + err.message);
    }
  };

  global.HandpanJpLib = {
    bind: function (player) {
      if (!player || player.__jpLib) return player && player.__jpLib;
      player.__jpLib = new JpLib(player);
      return player.__jpLib;
    }
  };
})(typeof window !== 'undefined' ? window : globalThis);
