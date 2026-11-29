/* 手碟 · 九音 —— 跟弹判定
 *
 * 只判对错，不打分。手碟是打击乐，迟一点是正常演奏习惯，所以：
 *   · 窗口对称 ±120ms，宽到能容下「看着谱子反应一下」；
 *   · 判错不阻断播放，只在谱面上色 + 统计；
 *   · seek 之后跳过的音记 'skip'，不进准确率分母（不然中途开练永远不及格）。
 *
 * 判定结果直接写在音符对象上（note.judge = 'hit' | 'miss' | 'skip' | ''），
 * 这样 sheet.js 重绘时不用再查表。
 * 同一个键一个时刻只能敲一次，所以不需要「一对多」的匹配。
 */
(function (global) {
  'use strict';

  const WINDOW = 0.12;

  /**
   * @param {Array<{midi:number,time:number}>} notes 必须按 time 升序（fit.js 的输出就是）
   * @param {{window?:number}} opts
   */
  function HandpanJudge(notes, opts) {
    opts = opts || {};
    this.window = opts.window || WINDOW;
    this.notes = notes || [];
    this.hits = 0;
    this.misses = 0;
    this.extra = 0;
    this.skipped = 0;
    this.byMidi = new Map();

    for (let i = 0; i < this.notes.length; i++) {
      const note = this.notes[i];
      note.judge = '';
      let bucket = this.byMidi.get(note.midi);
      if (!bucket) {
        bucket = { list: [], ptr: 0 };
        this.byMidi.set(note.midi, bucket);
      }
      bucket.list.push(note);
    }
  }

  /** 指针推到第一个未判定的音，顺手把已经过窗的判成漏掉。 */
  HandpanJudge.prototype._advance = function (bucket, at) {
    const list = bucket.list;
    while (bucket.ptr < list.length && list[bucket.ptr].judge) bucket.ptr++;
    while (bucket.ptr < list.length && list[bucket.ptr].time < at - this.window) {
      list[bucket.ptr].judge = 'miss';
      this.misses++;
      bucket.ptr++;
    }
  };

  /** 每帧调一次：把该判漏的都判掉。 */
  HandpanJudge.prototype.tick = function (at) {
    this.byMidi.forEach(function (bucket) { this._advance(bucket, at); }, this);
  };

  /**
   * 玩家敲了一下。
   * @returns {'hit'|'wrong'} wrong = 这个键上此刻没有该敲的音（多敲）
   */
  HandpanJudge.prototype.strike = function (midi, at) {
    const bucket = this.byMidi.get(midi);
    if (!bucket) {
      this.extra++;
      return 'wrong';
    }
    this._advance(bucket, at);
    const ev = bucket.list[bucket.ptr];
    // +1e-9：正好卡在窗口边上的那一下不能被浮点误差判死（1.12-1.0 = 0.12000000000000001）
    if (ev && Math.abs(ev.time - at) <= this.window + 1e-9) {
      ev.judge = 'hit';
      this.hits++;
      bucket.ptr++;
      return 'hit';
    }
    this.extra++;
    return 'wrong';
  };

  /** 从 at 处开始练：之前的音不计。 */
  HandpanJudge.prototype.skipUntil = function (at) {
    this.byMidi.forEach(function (bucket) {
      const list = bucket.list;
      while (bucket.ptr < list.length && list[bucket.ptr].time < at - this.window) {
        if (!list[bucket.ptr].judge) {
          list[bucket.ptr].judge = 'skip';
          this.skipped++;
        }
        bucket.ptr++;
      }
      while (bucket.ptr < list.length && list[bucket.ptr].judge) bucket.ptr++;
    }, this);
  };

  HandpanJudge.prototype.result = function () {
    const total = Math.max(0, this.notes.length - this.skipped);
    return {
      hit: this.hits,
      miss: this.misses,
      extra: this.extra,
      skip: this.skipped,
      total: total,
      judged: this.hits + this.misses,
      accuracy: total ? this.hits / total : 0,
      percent: total ? Math.round((this.hits / total) * 100) : 0
    };
  };

  HandpanJudge.WINDOW = WINDOW;
  global.HandpanJudge = HandpanJudge;
})(window);
