"""MIDI 演奏表情：弯音(pitchwheel) + 揉弦(vibrato)。

当前 synth_v2 的 pluck 是固定延迟、整段一次解差分方程，没法让音高随时间变。
这里换一条等价但便宜的路：**先把音按基准音高渲染好，再变速重采样**。

为什么这在物理上成立：
    推弦/揉弦改的是弦的张力 → 波速变化 → 所有谐波**等比**上移，不是只动基频。
    变速播放正好就是"所有频率等比缩放"，和真实弦的行为一致（差在环路衰减率，量级可忽略）。

用法：
    from expression import Expression
    ex = Expression("输入.mid", vibrato=True)
    y2 = ex.apply(y, start_sec, dur_sec, f0)
"""
import numpy as np
import mido

BEND_RANGE = 2.0        # 半音；MIDI 默认 ±2，改了 RPN 的谱需要手动传


# ---------------------------------------------------------------- MIDI 弯音
def parse_bend(path, speed=1.0, bend_range=BEND_RANGE):
    """[(秒, 半音)]，按时间升序，首项恒为 (0.0, 0.0)。"""
    ev, t = [(0.0, 0.0)], 0.0
    for msg in mido.MidiFile(path):
        t += msg.time / speed
        if msg.type == "pitchwheel":
            ev.append((t, msg.pitch / 8192.0 * bend_range))
    ev.sort()
    return ev


class Expression:
    """把 MIDI 里的弯音和"没有写在 MIDI 里"的揉弦，变成一条半音曲线。"""

    def __init__(self, midi_path=None, speed=1.0, vibrato=True,
                 vib_rate=5.5, vib_cents=15.0, vib_delay=0.18, vib_ramp=0.25,
                 vib_min_dur=0.35, bend_range=BEND_RANGE, seed=0):
        self.bend = parse_bend(midi_path, speed, bend_range) if midi_path else [(0.0, 0.0)]
        self.vibrato = vibrato
        self.vib_rate = vib_rate
        self.vib_cents = vib_cents
        self.vib_delay = vib_delay
        self.vib_ramp = vib_ramp
        self.vib_min_dur = vib_min_dur
        self.seed = seed

    def bend_curve(self, t):
        """t: 时间数组(秒) → 半音偏移，阶梯保持到下一个事件。线性插值会更好听，
        但 MIDI 的 pitchwheel 事件密度本来就高（常见 5~20 ms 一条），保持即可。"""
        if len(self.bend) == 1:
            return np.zeros_like(t)
        ts = np.array([e[0] for e in self.bend])
        vs = np.array([e[1] for e in self.bend])
        idx = np.searchsorted(ts, t, side="right") - 1
        return vs[np.clip(idx, 0, len(vs) - 1)]

    def vibrato_curve(self, t, f0, dur, key=0):
        """t 是相对音头的时间。返回音分偏移 / 100（半音）。

        三条真人习惯，缺一条就假：
          1. 短音不揉（< vib_min_dur 一律不加）
          2. 音头之后才起，且幅度渐入（不是整个音都在抖）
          3. 每个音的相位、频率、深度都不一样 —— 固定 LFO 一听就是机器
        """
        if not self.vibrato or dur < self.vib_min_dur:
            return np.zeros_like(t)
        # 高把位弦短，同样的手指位移对应更多音分；低音揉得深但难揉
        rng = np.random.default_rng((self.seed, int(key)))   # 每音独立且可复现
        depth = self.vib_cents * np.interp(f0, [80, 200, 600, 1500], [0.7, 1.0, 1.15, 1.25])
        depth *= rng.uniform(0.75, 1.25)
        rate = self.vib_rate * rng.uniform(0.85, 1.15)
        phase = rng.uniform(0, 2 * np.pi)

        late = t - self.vib_delay
        on = np.clip(late / self.vib_ramp, 0, 1)          # 0.25 s 渐入
        on = 0.5 - 0.5 * np.cos(np.pi * on)               # 平滑起振，无咔哒
        wobble = np.sin(2 * np.pi * rate * late + phase)
        slow = 1 + 0.15 * np.sin(2 * np.pi * 0.7 * late + phase * 0.5)   # 人手不匀
        return depth * on * wobble * slow / 100.0

    def curve(self, t, f0, dur, key=0):
        """半音偏移 = 弯音 + 揉弦。key 区分不同音符，保证每个音的揉弦不同但可复现。"""
        return self.bend_curve(t) + self.vibrato_curve(t, f0, dur, key)

    def apply(self, y, start, dur, f0, fs=44100, headroom=0.5):
        """把已渲染的单音 y 按曲线变速。start 是该音在整曲中的绝对起点。"""
        if not self.vibrato and len(self.bend) == 1:
            return y
        n = len(y)
        t = np.arange(n) / fs
        semis = self.curve(start + t, f0, dur, key=int(round(start * 1000)) * 128 + int(round(f0)))
        if not np.any(semis):
            return y
        return time_vary(y, semis, fs, headroom)


def time_vary(y, semis, fs=44100, headroom=0.5):
    """按逐样本的半音曲线变速。semis 与 y 等长。滑音、弯音、揉弦都走这里。"""
    n = len(y)
    semis = np.asarray(semis)
    if not np.any(semis):
        return y.copy()                       # 没有变化就别插值，少 0.5 样本的相位偏移
    r = 2.0 ** (semis / 12.0)     # 每个输出样本消耗多少个原样本
    tau = np.cumsum(r) + headroom             # 相位累积：这是"不重复采样"的关键
    m = tau < n - 3
    out = np.zeros(n)
    out[m] = _catmull(y, tau[m])
    return out


def _catmull(y, x):
    """向量化 Catmull-Rom 三次插值。线性插值在 44.1k 变速下会有可闻的高频损失。"""
    i = np.floor(x).astype(np.int64)
    i = np.clip(i, 1, len(y) - 3)
    f = x - i
    p0, p1, p2, p3 = y[i - 1], y[i], y[i + 1], y[i + 2]
    return 0.5 * ((2 * p1) + (-p0 + p2) * f
                  + (2 * p0 - 5 * p1 + 4 * p2 - p3) * f ** 2
                  + (-p0 + 3 * p1 - 3 * p2 + p3) * f ** 3)
