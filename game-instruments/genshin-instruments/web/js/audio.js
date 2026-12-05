// 音频引擎：加载采样、变调播放、声部管理
(function () {
  const cache = new Map();   // instId -> AudioBuffer[]
  let ctx = null, master = null, comp = null;
  const voices = [];
  const MAX_VOICES = 48;

  function ensure() {
    if (ctx) return ctx;
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    comp = ctx.createDynamicsCompressor();
    comp.threshold.value = -14;
    comp.knee.value = 22;
    comp.ratio.value = 3;
    comp.attack.value = 0.004;
    comp.release.value = 0.22;
    master = ctx.createGain();
    master.gain.value = 0.7;
    comp.connect(master).connect(ctx.destination);
    return ctx;
  }

  function setVolume(v) {
    ensure();
    master.gain.setTargetAtTime(v, ctx.currentTime, 0.02);
  }

  async function load(inst, onProgress) {
    ensure();
    if (cache.has(inst.id)) return cache.get(inst.id);
    const files = [];
    inst.rows.forEach(r => r.notes.forEach(n => files.push(n.file)));
    const bufs = new Array(files.length);
    let done = 0;
    await Promise.all(files.map(async (f, i) => {
      const url = 'assets_samples/' + inst.id + '/' + f;
      const res = await fetch(url);
      if (!res.ok) throw new Error('加载失败 ' + url);
      const ab = await res.arrayBuffer();
      bufs[i] = await ctx.decodeAudioData(ab);
      done++;
      if (onProgress) onProgress(done, files.length);
    }));
    cache.set(inst.id, bufs);
    return bufs;
  }

  function indexOfNote(inst, row, col) {
    let i = 0;
    for (let r = 0; r < row; r++) i += inst.rows[r].notes.length;
    return i + col;
  }

  /**
   * 播放一个音位
   * @param inst 乐器对象
   * @param row/col 键位坐标
   * @param semitones 变调（半音，可含调式偏移）
   * @param opts {gain, fadeOut}
   */
  function play(inst, row, col, semitones, opts) {
    ensure();
    const bufs = cache.get(inst.id);
    if (!bufs) return null;
    const idx = indexOfNote(inst, row, col);
    const buf = bufs[idx];
    if (!buf) return null;

    const src = ctx.createBufferSource();
    src.buffer = buf;
    src.playbackRate.value = Math.pow(2, (semitones || 0) / 12);

    const g = ctx.createGain();
    g.gain.value = (opts && opts.gain != null) ? opts.gain : 1;
    src.connect(g).connect(comp);

    const t0 = ctx.currentTime;
    const sustain = inst.sustain;
    const voice = { src, g, t0, inst, release: sustain ? (sustain.release || 0.3) : 0.12, minLength: (sustain && sustain.minLength) || 0 };
    src.onended = () => {
      const k = voices.indexOf(voice);
      if (k >= 0) voices.splice(k, 1);
    };
    src.start(t0);
    voices.push(voice);

    // 声部上限：掐掉最早的
    if (voices.length > MAX_VOICES) {
      const old = voices.shift();
      try {
        old.g.gain.cancelScheduledValues(ctx.currentTime);
        old.g.gain.setTargetAtTime(0, ctx.currentTime, 0.04);
        old.src.stop(ctx.currentTime + 0.2);
      } catch (e) { /* ignore */ }
    }
    return voice;
  }

  function release(voice) {
    if (!voice || !ctx) return;
    const t = ctx.currentTime;
    const elapsed = t - voice.t0;
    if (elapsed < voice.minLength) return;      // 太短会听不见起音
    const r = Math.max(0.04, voice.release);
    voice.g.gain.cancelScheduledValues(t);
    voice.g.gain.setValueAtTime(voice.g.gain.value, t);
    voice.g.gain.linearRampToValueAtTime(0, t + r);
    try { voice.src.stop(t + r + 0.02); } catch (e) { /* ignore */ }
  }

  function stopAll() {
    if (!ctx) return;
    const t = ctx.currentTime;
    voices.forEach(v => {
      try {
        v.g.gain.cancelScheduledValues(t);
        v.g.gain.setTargetAtTime(0, t, 0.03);
        v.src.stop(t + 0.12);
      } catch (e) { /* ignore */ }
    });
    voices.length = 0;
  }

  function getCtx() { return ctx; }

  window.GIAudio = { ensure, getCtx, load, play, release, stopAll, setVolume, has: id => cache.has(id) };
})();
