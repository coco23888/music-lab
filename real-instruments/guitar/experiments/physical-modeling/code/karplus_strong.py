"""Karplus-Strong 拨弦合成示例（带分数延迟调音）

原理：一段噪声（模拟拨弦瞬间）进入"延迟线 + 低通滤波"的反馈回路。
- 延迟线长度  ≈ 采样率 / 频率  → 决定音高
- 低通滤波(两点平均) → 高频衰减比低频快，和真实琴弦一致
- 全通滤波器 → 微调延迟的小数部分，让音高准确

依赖: pip install numpy scipy
运行: python karplus_strong.py  → 生成 demo.wav
"""
import numpy as np
from scipy.signal import lfilter
from scipy.io import wavfile

FS = 44100


def pluck(freq, dur=2.5, decay=0.996, pick_pos=0.2, seed=None):
    """合成一个拨弦音。
    decay    : 每圈回路增益，越接近 1 余音越长
    pick_pos : 拨弦位置(0~0.5)，越靠近琴桥音色越亮越"尖"
    """
    rng = np.random.default_rng(seed)

    # 总延迟 = N(整数) + 0.5(两点平均带来) + d(全通补足小数部分)
    D = FS / freq - 0.5
    N = int(D - 0.5)
    d = D - N                       # d 落在 [0.5, 1.5)，全通稳定
    C = (1 - d) / (1 + d)           # 全通系数

    # 激励：噪声 + 拨弦位置梳状滤波（模拟拨在弦的哪个位置）
    exc = rng.uniform(-1, 1, N + 2)
    p = max(1, int(pick_pos * N))
    exc = exc - np.concatenate([np.zeros(p), exc[:-p]])

    # 把整个反馈回路写成一个 IIR 滤波器，一次 lfilter 搞定
    # 回路: g * 0.5(1+z^-1) * z^-N * (C+z^-1)/(1+C z^-1)
    a = np.zeros(N + 3)
    a[0], a[1] = 1.0, C
    loop = 0.5 * decay * np.array([C, 1 + C, 1.0])
    a[N : N + 3] -= loop
    b = np.array([1.0, C])

    x = np.zeros(int(dur * FS))
    x[: len(exc)] = exc
    y = lfilter(b, a, x)
    return y / np.max(np.abs(y))


def mix(events, total_dur):
    """events: [(起始秒, 频率, 音量, 时长)]"""
    out = np.zeros(int(total_dur * FS))
    for t, f, vol, dur in events:
        s = pluck(f, dur=dur, seed=int(f * 10))
        i = int(t * FS)
        out[i : i + len(s)] += vol * s[: len(out) - i]
    return out


def midi(n):
    return 440.0 * 2 ** ((n - 69) / 12)


if __name__ == "__main__":
    # 吉他六根空弦 E2 A2 D3 G3 B3 E4，扫弦（每根间隔 45ms）
    strum = [(0.045 * i, midi(m), 0.4, 3.0)
             for i, m in enumerate([40, 45, 50, 55, 59, 64])]
    # 随后一段简单旋律 (C大调)
    melody = [(3.5 + 0.4 * i, midi(m), 0.6, 1.5)
              for i, m in enumerate([60, 64, 67, 72, 67, 64, 60])]

    audio = mix(strum + melody, 7.0)
    audio = audio / np.max(np.abs(audio)) * 0.9
    wavfile.write("demo.wav", FS, (audio * 32767).astype(np.int16))
    print("已生成 demo.wav")
