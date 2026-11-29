/* 手碟 · 九音 —— 音频引擎
 *
 * 预解码全部采样到 AudioBuffer，点击时零延迟播放。
 * 结构：  buffer → gain(力度) → 声像 → master → 压缩 → 输出
 *                                        ↘ 混响发送 → 卷积 → 低通 → master
 */
(function (global) {
  'use strict';

  /* 响度：采样本身没归一化。36 个 mp3 的峰值实测在 -4.6 ~ -12.4 dBFS 之间
     （见 tools/check_loudness.py），平均 -8 dB。原来一路 0.66×力度 × 音量 0.8
     下来，单音峰值只剩 -14 dBFS，压缩器又正好把阈值设在 -14 dB —— 等于每一击
     都被压掉一截，听感就是「有声音但很小」。
     所以解码时量一次峰值，播放时按峰值归一到统一目标：既把整体抬到该有的响度，
     也顺手抹平同一个音四个变体之间 7 dB 的差（否则同样力度敲同一个音会忽大忽小）。 */
  const PEAK_TARGET = 0.95;
  const MIN_PEAK = 0.02;   // 近乎静音的坏文件不放大成噪声
  const MAX_TRIM = 4.5;    // 最安静的那个（-12.4 dB ≈ 0.24）也就 4 倍

  function peakOf(buf) {
    let peak = 0;
    for (let ch = 0; ch < buf.numberOfChannels; ch++) {
      const data = buf.getChannelData(ch);
      for (let i = 0; i < data.length; i++) {
        const v = data[i] < 0 ? -data[i] : data[i];
        if (v > peak) peak = v;
      }
    }
    return peak;
  }

  function trimOf(peak) {
    if (!(peak > MIN_PEAK)) return 1;
    return Math.min(MAX_TRIM, PEAK_TARGET / peak);
  }

  /** 找采样真正的起点：mp3 编码延迟 + 素材自带的前置静音都在这儿剪掉 */
  function firstSound(buf, threshold) {
    const data = buf.getChannelData(0);
    const limit = Math.min(data.length, Math.floor(buf.sampleRate * 0.08));
    for (let i = 0; i < limit; i++) {
      if (Math.abs(data[i]) > (threshold || 0.006)) {
        return Math.max(0, (i - 16) / buf.sampleRate);
      }
    }
    return 0;
  }

  /** 程序生成混响脉冲：噪声 × 指数衰减，前 12ms 做淡入当预延迟 */
  /* 卷积脉冲不是直接播放的噪声。可选混响让尾部逐渐变暗，默认使用原声。 */
  function makeIR(ctx, seconds, decay) {
    const rate = ctx.sampleRate;
    const len = Math.floor(rate * seconds);
    const ir = ctx.createBuffer(2, len, rate);
    const pre = Math.floor(rate * 0.012);
    for (let ch = 0; ch < 2; ch++) {
      const d = ir.getChannelData(ch);
      let prev = 0;
      for (let i = 0; i < len; i++) {
        const t = i / len;
        const k = 0.26 * Math.pow(0.18, t); // 系数越小，低通越强；旧版方向反了
        prev += (Math.random() * 2 - 1 - prev) * k;
        d[i] = prev * 2.6 * Math.pow(1 - t, decay);   // 2.6 补低通损失的能量
      }
      for (let i = 0; i < pre; i++) d[i] *= i / pre;
    }
    return ir;
  }

  /* 默认游戏原声；?verb=0.12 可加少量空间感，?verb=0 始终完全干声。 */
  function readVerb() {
    const search = global.location ? global.location.search : '';
    const q = new URLSearchParams(search).get('verb');
    if (q === null) return 0;
    const v = parseFloat(q);
    return isFinite(v) ? Math.max(0, Math.min(1, v)) : 0;
  }

  function readLatency() {
    const value = new URLSearchParams(global.location ? global.location.search : '').get('latency');
    return ['interactive', 'balanced', 'playback'].includes(value) ? value : 'balanced';
  }

  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  function nameOf(midi) {
    return NOTE_NAMES[((midi % 12) + 12) % 12] + (Math.floor(midi / 12) - 1);
  }

  function HandpanAudio() {
    this.ctx = null;
    this.master = null;
    this.dry = null;
    this.reverbIn = null;
    this.wet = null;
    this.reverbNodes = null;
    this.reverbTimer = null;
    this.panBuses = new Map(); // 固定音位复用声像节点，避免逐音创建和销毁
    this.latencyHint = readLatency();
    this.buffers = new Map();   // midi → [{ buf, offset }]
    this.pans = new Map();      // midi → -1..1
    this.active = new Set();    // 已创建的 source（包括预排程），seek / 停止时取消
    this.voices = new Map();    // midi → Set<{src,gain,start,end,level}>, including scheduled notes
    this.generation = 0;
    this.scoreTimer = null;
    this.scheduleStats = { scheduled: 0, late: 0, skipped: 0, maxPumpGap: 0 };
    this.muted = false;
    this.volume = 0.8;          // 与 #ply-volume 的默认值一致（用户拖过就用存下来的）
    this.reverbAmount = readVerb();
    /* 「点了没声」的现场记录：手机上报没声音时，光看页面分不清是浏览器拦住、
       采样没载进来、还是音量被拖到 0。这里把每次没出声的原因记下来，
       由 status() 交给诊断条显示。 */
    this.diag = {
      loaded: 0, failed: 0, plays: 0, misses: 0,
      lastReason: '', lastMidi: 0, lastPeak: 0, lastTrim: 0
    };
  }

  HandpanAudio.prototype.init = function () {
    if (this.ctx) return this.ctx;

    const Ctx = global.AudioContext || global.webkitAudioContext;
    // 给实时输出留出缓冲余量；仍实时合成 MIDI，不预渲染曲目。
    const ctx = new Ctx({ latencyHint: this.latencyHint });
    this.ctx = ctx;

    const master = ctx.createGain();
    master.gain.value = this.muted ? 0 : this.volume;
    this.master = master;

    const comp = ctx.createDynamicsCompressor();
    /* 阈值 -6 dB、4:1：单音峰值本来就在 0.5 上下，基本不碰它；
       三四个音齐鸣才压，用来接住叠加峰值，而不是把每一击的瞬态削平。 */
    comp.threshold.value = -6;
    comp.knee.value = 12;
    comp.ratio.value = 4;
    comp.attack.value = 0.003;
    comp.release.value = 0.18;

    master.connect(comp);
    comp.connect(ctx.destination);

    // 干声总线
    this.dry = ctx.createGain();
    this.dry.gain.value = 1;
    this.dry.connect(master);

    // 默认干声不创建卷积节点；把湿声增益设为零不等于移除了处理链。
    if (this.reverbAmount > 0) this.setReverb(this.reverbAmount);

    return ctx;
  };

  /** 浏览器策略：必须在用户手势里恢复 */
  HandpanAudio.prototype.resume = function () {
    if (this.ctx && this.ctx.state === 'suspended') return this.ctx.resume();
    return Promise.resolve();
  };

  /** 记一次「该响却没响」，只给诊断条看，不影响播放。 */
  HandpanAudio.prototype.miss = function (midi, why) {
    this.diag.misses++;
    this.diag.lastMidi = midi || 0;
    this.diag.lastReason = why;
  };

  /** 现场快照：手机报「没声音」时，先看这一条再猜。 */
  HandpanAudio.prototype.status = function () {
    const ctx = this.ctx;
    const gain = this.master ? Number(this.master.gain.value) : -1;
    return {
      ctx: ctx ? ctx.state : '未创建',
      rate: ctx ? ctx.sampleRate : 0,
      loaded: this.diag.loaded,
      failed: this.diag.failed,
      notes: this.buffers.size,
      muted: this.muted,
      volume: Number(this.volume.toFixed(2)),
      gain: Number(gain.toFixed(3)),
      plays: this.diag.plays,
      misses: this.diag.misses,
      peak: this.diag.lastPeak,
      trim: this.diag.lastTrim,
      lastReason: this.diag.lastReason
    };
  };

  /**
   * @param manifest assets/notes.json 的内容
   * @param onProgress (done, total) => void
   * @param baseUrl notes.json 的绝对地址，音频路径按它解析（站点放子目录也不怕）
   */
  HandpanAudio.prototype.load = async function (manifest, onProgress, baseUrl) {
    this.init();
    const ctx = this.ctx;
    const noteList = manifest.notes;
    const total = noteList.reduce((n, x) => n + x.files.length, 0);
    let done = 0;
    let failed = 0;
    // 阶段一的进度分母先按「每个音一个变体」算，进度条跑满就撤 loader，不会停在 25%
    let stageTotal = noteList.length;

    /* 整个函数体包在 Promise 里：`new URL()` / `fetch()` 在少数情况下会**同步抛**
       （例如 baseURI 带 credentials、混合内容拦截），同步抛会绕过下面的 .catch，
       直接把 `load()` 的 await 打挂 —— 表现就是 loader 永远不收，页面点不动。 */
    /* 注意必须用箭头函数：内层 `this.buffers` 依赖 load() 的 this（实例），
       换成 function 会让 this 变成 undefined/window，采样全部静默失败。 */
    const one = (note, file) => Promise.resolve().then(() => {
      const src = baseUrl ? new URL(file, baseUrl).href : file;
      return fetch(src, { cache: 'force-cache' })
        .then(function (r) {
          if (!r.ok) throw new Error(src + ' → HTTP ' + r.status);
          return r.arrayBuffer();
        })
        .then(function (ab) { return ctx.decodeAudioData(ab); })
        .then((buf) => {
          if (!this.buffers.has(note.midi)) this.buffers.set(note.midi, []);
          const peak = peakOf(buf);
          this.buffers.get(note.midi).push({ buf: buf, offset: firstSound(buf), peak: peak });
          this.diag.loaded++;
        })
        .catch((err) => {
          failed++;
          this.diag.failed++;
          this.diag.lastReason = '采样 ' + file + ' 载入失败';
          console.warn('[handpan] 采样载入失败', err);
        })
        .then(() => {
          done++;
          if (onProgress) onProgress(done, stageTotal);
        });
    });

    /* 两个阶段：先每音拿一个变体（9 个 / 约 600 KB）就够出声，
       其余 27 个后台补齐。全量 2.2 MB 在 4 Mbps 出口要 5 秒，
       这段时间点播放毫无反应，用户会当成坏了。 */
    await Promise.all(noteList.map((note) => one(note, note.files[0])));
    /* 一个都没载进来 = 页面注定没有声音。这种情况以前只留一条 console.warn，
       用户看到的是「一切正常但静音」，会去怀疑音量条。显式抛出去让界面报错。 */
    if (failed >= noteList.length) {
      throw new Error('9 个音的采样全部载入失败（看 assets/audio/ 是否 404）');
    }
    stageTotal = total;
    // 并发 3：36 个文件一起抢 4 Mbps 会把 assets/scores/index.json 那种 1 KB 的
    // 小文件饿到 5 秒才回来，首屏反而更慢。留出连接给清单和 MIDI。
    const rest = [];
    noteList.forEach(function (note) {
      note.files.slice(1).forEach(function (file) { rest.push(() => one(note, file)); });
    });
    const POOL = 3;
    let ri = 0;
    const next = () => (ri >= rest.length ? Promise.resolve() : rest[ri++]().then(next));
    this.restReady = Promise.all(
      Array.from({ length: Math.min(POOL, rest.length) }, next)
    ).then(() => {
      this.restReady = true;
      return done;
    });
    return done;
  };

  HandpanAudio.prototype.setPanMap = function (map) {
    this.pans = map;
  };

  HandpanAudio.prototype.setMuted = function (muted) {
    this.muted = muted;
    if (this.master && this.ctx) {
      this.master.gain.setTargetAtTime(
        muted ? 0 : this.volume, this.ctx.currentTime, 0.02
      );
    }
  };

  HandpanAudio.prototype.setVolume = function (v) {
    this.volume = Math.max(0, Math.min(1, Number(v) || 0));
    if (!this.muted && this.master && this.ctx) {
      this.master.gain.setTargetAtTime(this.volume, this.ctx.currentTime, 0.02);
    }
  };

  /**
   * 敲一下。
   * @param {number} midi
   * @param {{velocity?:number, at?:number}} opts
   *        velocity 力度 0~1；at 是 AudioContext 的绝对时间（演示曲精确调度用）
   */
  HandpanAudio.prototype.play = function (midi, opts) {
    if (!this.ctx) { this.miss(midi, 'AudioContext 没建起来'); return; }
    const list = this.buffers.get(midi);
    if (!list || !list.length) { this.miss(midi, '没有 ' + nameOf(midi) + ' 的采样'); return; }

    const ctx = this.ctx;
    const self = this;
    const pick = list[(Math.random() * list.length) | 0];
    const generation = this.generation;

    const fire = function (when) {
      if (generation !== self.generation) return; // stop/seek while resume was pending
      const src = ctx.createBufferSource();
      src.buffer = pick.buf;
      src.playbackRate.value = 1; // 保留原采样音高，重复敲击不再叠加人工失谐

      const vel = opts && opts.velocity != null ? opts.velocity : 0.88;
      const gain = ctx.createGain();
      const v = Math.max(0, Math.min(1, Number(vel) || 0));
      // 按采样实测峰值归一，单音峰值约 0.66×0.88×0.95 ≈ 0.55（-5 dBFS）
      const trim = trimOf(pick.peak);
      const level = 0.66 * v * trim;
      gain.gain.setValueAtTime(level, when);
      self.diag.lastPeak = Number((pick.peak || 0).toFixed(3));
      self.diag.lastTrim = Number(trim.toFixed(2));

      let voices = self.voices.get(midi);
      if (!voices) { voices = new Set(); self.voices.set(midi, voices); }
      const voice = { src: src, gain: gain, start: when,
        end: when + pick.buf.duration - pick.offset, level: level };
      // 恢复采样自然衰减。重击时不截断旧尾音，避免改变声部平衡和音色。
      voices.add(voice);

      src.connect(gain);
      const panValue = self.pans.get(midi) || 0;
      const busKey = midi + ':' + panValue + ':' + (pick.buf.numberOfChannels || 2);
      let bus = self.panBuses.get(busKey);
      if (!bus) {
        bus = ctx.createStereoPanner ? ctx.createStereoPanner() : ctx.createGain();
        if (bus.pan) bus.pan.value = panValue;
        bus.connect(self.dry);
        self.panBuses.set(busKey, bus);
      }
      gain.connect(bus);

      src.start(when, pick.offset);
      self.diag.plays++;
      self.diag.lastMidi = midi;
      // ctx 不是 running 时 start 会被排进暂停的时间轴，听起来就是没声音
      self.diag.lastReason = ctx.state === 'running' ? 'ok' : 'ctx 是 ' + ctx.state + '，音被排进暂停的时间轴';
      self.active.add(src);
      src.onended = function () {
        self.active.delete(src);
        voices.delete(voice);
        if (!voices.size && self.voices.get(midi) === voices) self.voices.delete(midi);
        try {
          src.disconnect();
          gain.disconnect();
        } catch (e) { /* 已断开 */ }
      };
    };

    // 首次点击时上下文还是 suspended，直接 start 会被丢掉，等解锁后再发
    if (ctx.state === 'running') {
      fire(opts && opts.at != null ? Math.max(opts.at, ctx.currentTime) : ctx.currentTime);
    } else {
      ctx.resume().then(function () {
        fire(opts && opts.at != null ? Math.max(opts.at, ctx.currentTime) : ctx.currentTime);
      });
    }
  };

  function releaseVoice(voice, when, seconds) {
    // Preserve the instantaneous envelope if a second release occurs during its fade.
    let level = voice.level;
    if (voice.releaseAt != null && when >= voice.releaseAt) {
      level = voice.releaseLevel * Math.max(0, (voice.end - when) / (voice.end - voice.releaseAt));
    }
    const end = Math.min(voice.end, when + seconds);
    voice.gain.gain.cancelScheduledValues(when);
    voice.gain.gain.setValueAtTime(level, when);
    voice.gain.gain.linearRampToValueAtTime(0, end);
    voice.releaseAt = when;
    voice.releaseLevel = level;
    voice.end = end;
    voice.src.stop(end);
  }

  /** 原播放器力度曲线；不能用全局改动态来替代转录清理。 */
  HandpanAudio.scoreVelocity = function (velocity) {
    const v = velocity == null ? 0.8 : Math.max(0, Math.min(1, Number(velocity) || 0));
    return 0.4 + 0.52 * v;
  };

  /** 只建立未来 1.5 秒的声源。音符按原始绝对时间排程，不用定时器直接敲音。
   * from/origin/rate 与播放器时间轴一致；播放/跳转之前由调用方 stopAll。
   * 后台卡顿超过窗口时跳过已错过的音，避免过去的音全部挤在当前瞬间触发。
   */
  HandpanAudio.prototype.scheduleScore = function (notes, options) {
    this.cancelScore();
    const self = this;
    const from = options.from;
    const origin = options.origin;
    const rate = options.rate;
    if (!Number.isFinite(rate) || rate <= 0) throw new Error('Invalid score rate');
    const ordered = notes.filter(function (n) { return n.time >= from - 0.005; })
      .slice().sort(function (a, b) { return a.time - b.time; });
    let index = 0;
    const stats = this.scheduleStats = { scheduled: 0, late: 0, skipped: 0, maxPumpGap: 0 };
    let lastPump = this.ctx.currentTime;
    const generation = this.generation;
    function pump() {
      if (generation !== self.generation) return;
      const now = self.ctx.currentTime;
      stats.maxPumpGap = Math.max(stats.maxPumpGap, now - lastPump);
      lastPump = now;
      while (index < ordered.length) {
        const note = ordered[index];
        const at = origin + (note.time - from) / rate;
        if (at > now + 1.5) break;
        index++;
        if (at < now - 0.05) { stats.skipped++; continue; }
        if (at < now) stats.late++;
        stats.scheduled++;
        self.play(note.midi, {velocity: HandpanAudio.scoreVelocity(note.vel), at: at});
      }
      if (index < ordered.length) self.scoreTimer = global.setTimeout(pump, 100);
      else self.scoreTimer = null;
    }
    pump();
  };

  HandpanAudio.prototype.cancelScore = function () {
    if (this.scoreTimer != null) global.clearTimeout(this.scoreTimer);
    this.scoreTimer = null;
  };

  HandpanAudio.prototype.setReverb = function (amount) {
    amount = Math.max(0, Math.min(1, Number(amount) || 0));
    this.reverbAmount = amount;
    if (!this.ctx) return;
    if (this.reverbTimer != null) global.clearTimeout(this.reverbTimer);
    this.reverbTimer = null;
    const ctx = this.ctx;
    if (amount > 0 && !this.reverbNodes) {
      const conv = ctx.createConvolver();
      conv.buffer = makeIR(ctx, 2.1, 3.0);
      const lp = ctx.createBiquadFilter();
      lp.type = 'lowpass'; lp.frequency.value = 3600;
      const wet = ctx.createGain(); wet.gain.value = 0;
      this.reverbIn = conv;
      this.wet = wet;
      this.reverbNodes = [conv, lp, wet];
      this.dry.connect(conv); conv.connect(lp); lp.connect(wet); wet.connect(this.master);
    }
    if (!this.wet) return;
    this.wet.gain.setTargetAtTime(amount, ctx.currentTime, 0.05);
    if (amount === 0) {
      const self = this;
      this.reverbTimer = global.setTimeout(function () {
        self.reverbTimer = null;
        if (self.reverbAmount !== 0 || !self.reverbNodes) return;
        self.dry.disconnect(self.reverbNodes[0]);
        self.reverbNodes.forEach(function (node) { node.disconnect(); });
        self.reverbNodes = null; self.reverbIn = null; self.wet = null;
      }, 400);
    }
  };

  HandpanAudio.prototype.diagnostics = function () {
    const ctx = this.ctx;
    return { latencyHint: this.latencyHint, sampleRate: ctx && ctx.sampleRate,
      baseLatency: ctx && ctx.baseLatency, outputLatency: ctx && ctx.outputLatency,
      state: ctx && ctx.state, voices: this.active.size, panBuses: this.panBuses.size,
      reverbConnected: !!this.reverbNodes, schedule: Object.assign({}, this.scheduleStats) };
  };

  /**
   * 平滑释放正在响的采样并取消未来排程。
   * WebAudio 的 source 一旦 start 就没法取消，只能逐个 stop；
   * 混响尾巴还留在 convolver 里，约 2 秒自然衰掉，不影响下一次。
   * 播放器 seek / 停止时用。
   */
  HandpanAudio.prototype.stopAll = function () {
    this.cancelScore();
    this.generation++;
    const now = this.ctx ? this.ctx.currentTime : 0;
    this.voices.forEach(function (voices) {
      voices.forEach(function (voice) {
        if (voice.end <= now) return;
        try {
          if (voice.start > now) voice.src.stop(now);
          else releaseVoice(voice, now, 0.008);
        } catch (e) { /* 已结束 */ }
      });
    });
    this.active.clear();
    this.voices.clear();
  };

  global.HandpanAudio = HandpanAudio;
})(window);
