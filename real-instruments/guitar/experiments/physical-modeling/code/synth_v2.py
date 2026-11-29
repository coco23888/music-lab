"""吉他合成 v2（Karplus-Strong）
相对 v1 的改动：
  1. 衰减按"dB/秒"标定，并随音高变化: rate = rate0 * (f0/260)^alpha
  2. 音符结束后不再强制淡出，而是自然延音；release 控制多久后淡到 -60dB
  3. 同音高被再次拨响时，旧音快速截断
  4. 力度影响音头亮度(轻拨更暗)和音量
  5. 和弦展开：低音先响，依次向上（2 音: strum2 秒；3 音以上: strum3 秒/音）

用法: python synth_v2.py 输入.mid 输出.wav [--rate0 9 --alpha 0.5 --release 2 ...]
依赖: numpy scipy mido
"""
import argparse
import numpy as np
import mido
from scipy.signal import lfilter, iirpeak
from scipy.io import wavfile

FS = 44100


def hz(n):
    return 440.0 * 2 ** ((n - 69) / 12)


def pluck(freq, dur, rate_db=9.0, vel=0.8, pick_pos=0.15, seed=None):
    """单个拨弦音。rate_db: 基频衰减速度(dB/秒)；vel: 0~1，越大音头越亮。"""
    rng = np.random.default_rng(seed)
    D = FS / freq - 0.5                 # 总延迟 = N + 0.5(两点平均) + d(全通)
    N = int(D - 0.5)
    d = D - N
    C = (1 - d) / (1 + d)
    g = min(10 ** (-rate_db / (20 * freq)), 0.99995)   # 每圈增益 ← dB/秒

    exc = rng.uniform(-1, 1, N + 2)
    a_lp = 0.1 + 0.7 * (1 - vel)                        # 轻拨 → 低通更强 → 更暗
    exc = lfilter([1 - a_lp], [1, -a_lp], exc)
    p = max(1, int(pick_pos * N))
    exc = exc - np.concatenate([np.zeros(p), exc[:-p]])

    a = np.zeros(N + 3)
    a[0], a[1] = 1.0, C
    a[N : N + 3] -= 0.5 * g * np.array([C, 1 + C, 1.0])
    x = np.zeros(max(int(dur * FS), N + 3))
    x[: len(exc)] = exc
    y = lfilter([1.0, C], a, x)[: int(dur * FS)]
    return y / np.max(np.abs(y))


def read_notes(path, speed=1.0):
    """[(起始秒, 时长秒, 音高, 力度0~127)]，自动处理 tempo 变化。"""
    notes, act, t = [], {}, 0.0
    for msg in mido.MidiFile(path):
        t += msg.time / speed
        if msg.type == "note_on" and msg.velocity > 0:
            act.setdefault(msg.note, []).append((t, msg.velocity))
        elif msg.type in ("note_off", "note_on") and act.get(msg.note):
            s, v = act[msg.note].pop(0)
            notes.append((s, t - s, msg.note, v))
    return sorted(notes)


def strum_offsets(notes, step2=0.025, step3=0.030, tol=0.008):
    """同时起音(<tol)的音按音高从低到高错开。返回与 notes 同序的偏移(秒)。"""
    order = sorted(range(len(notes)), key=lambda i: (notes[i][0], notes[i][2]))
    off = [0.0] * len(notes)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and notes[order[j + 1]][0] - notes[order[i]][0] < tol:
            j += 1
        size = j - i + 1
        step = step3 if size >= 3 else step2
        if size >= 2:
            for r, k in enumerate(order[i : j + 1]):
                off[k] = r * step
        i = j + 1
    return off


def body(y):
    """简易箱体共鸣: ~100Hz(空气腔) + ~215Hz(面板)。"""
    out = y.copy()
    for f0, q, g in [(100, 6, 0.35), (215, 8, 0.25)]:
        b, a = iirpeak(f0, q, fs=FS)
        out += g * lfilter(b, a, y)
    return out


def apply_eq(y, eq):
    """零相位频域 EQ。eq = {"f": [Hz...], "g_db": [dB...]}，在对数频率上插值。"""
    Y = np.fft.rfft(y)
    f = np.fft.rfftfreq(len(y), 1 / FS)
    g = np.interp(np.log(np.maximum(f, 1.0)), np.log(eq["f"]), eq["g_db"])
    return np.fft.irfft(Y * 10 ** (g / 20), len(y))


def render(notes, rate0=5.5, alpha=0.3, release=10.0, max_ring=8.0,
           strum=True, step2=0.025, step3=0.030, restrike_fade=0.04, body_on=True, eq=None):
    notes = sorted(notes)
    off = strum_offsets(notes, step2, step3) if strum else [0.0] * len(notes)
    starts = [n[0] + o for n, o in zip(notes, off)]
    total = max(s + d for s, (_, d, _, _) in zip(starts, notes)) + release + 1.5
    out = np.zeros(int(min(total, max(starts) + max_ring + 1.0) * FS))
    for k, ((_, d, n, v), s) in enumerate(zip(notes, starts)):
        f0 = hz(n)
        L = min(d + release, max_ring)
        cut = None
        for k2 in range(k + 1, len(notes)):          # 同音高再次拨响 → 截断
            if notes[k2][2] == n and starts[k2] > s:
                cut = starts[k2] - s
                break
        if cut is not None and cut < L:
            L = cut + restrike_fade
        L = max(L, 0.2)
        vel = v / 127.0
        y = pluck(f0, L, rate_db=rate0 * (f0 / 260.0) ** alpha, vel=vel,
                  seed=n * 7 + int(s * 100))
        t = np.arange(len(y)) / FS
        env = np.ones(len(y))
        late = t > d                                  # 音符结束后按 release 淡出(-60dB)
        env[late] = 10 ** (-3.0 * (t[late] - d) / release)
        if cut is not None and cut < L:
            m = t > cut
            env[m] *= np.clip(1 - (t[m] - cut) / restrike_fade, 0, 1)
        y = y * env * vel
        i = int(s * FS)
        out[i : i + len(y)] += y[: len(out) - i]
    if body_on:
        out = body(out)
    if eq is not None:
        out = apply_eq(out, eq)
    return out / np.max(np.abs(out)) * 0.9


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("midi_in")
    ap.add_argument("wav_out")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--rate0", type=float, default=5.5, help="260Hz 基频衰减(dB/秒)，由原版标定")
    ap.add_argument("--alpha", type=float, default=0.3, help="衰减随音高变化的指数")
    ap.add_argument("--release", type=float, default=10.0, help="音符结束后淡到-60dB的秒数")
    ap.add_argument("--strum2", type=float, default=0.025)
    ap.add_argument("--strum3", type=float, default=0.030)
    ap.add_argument("--no-strum", action="store_true")
    ap.add_argument("--eq", help="音色匹配 EQ 的 json（由 analysis/calibrate_eq.py 生成）")
    a = ap.parse_args()
    import json
    eq = json.load(open(a.eq)) if a.eq else None
    audio = render(read_notes(a.midi_in, a.speed), a.rate0, a.alpha, a.release,
                   strum=not a.no_strum, step2=a.strum2, step3=a.strum3, eq=eq)
    wavfile.write(a.wav_out, FS, (audio * 32767).astype(np.int16))
    print(f"→ {a.wav_out} ({len(audio) / FS:.1f} 秒)")
