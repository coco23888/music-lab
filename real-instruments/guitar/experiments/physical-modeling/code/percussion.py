"""把 MIDI 鼓轨（第 10 通道，GM 鼓位）渲染成"拍击吉他"的声音，而不是当成音高去拨弦。

动机：带鼓的合奏 MIDI（如青花瓷）若把鼓轨当普通音符，会变成几百个低音拨弦的"噗噗"声（杂音的主因）。
这里把鼓件对应到指弹里常见的拍击：底鼓→拍琴箱的低沉“咚”，军鼓/边击→拍面板的“啪”，
踩镲→闷弦“chk”。**以下参数是凭经验设的，没有用你视频里的拍击做过校准**。
"""
import numpy as np
from scipy.signal import butter, lfilter

KICK, SNARE = {35, 36}, {37, 38, 39, 40}
HAT_C, HAT_O = {42, 44}, {46}
TOM = {41: 110, 43: 125, 45: 140, 47: 160, 48: 180, 50: 200}


def _band(rng, n, lo, hi, fs):
    b, a = butter(2, [lo / (fs / 2), min(hi, fs / 2 - 100) / (fs / 2)], btype="band")
    x = lfilter(b, a, rng.standard_normal(n))
    return x / (np.max(np.abs(x)) + 1e-9)


def _thump(n, f0, f1, tau, fs):
    t = np.arange(n) / fs
    f = f1 + (f0 - f1) * np.exp(-t / 0.03)
    return np.sin(2 * np.pi * np.cumsum(f) / fs) * np.exp(-t / tau)


def hit(note, fs, rng):
    """返回一次敲击的波形（峰值约 1），不认识的鼓件返回 None（如镲片、牛铃）。"""
    n = int(0.4 * fs)
    t = np.arange(n) / fs
    if note in KICK:      # 琴箱低沉的"咚"
        return _thump(n, 110, 62, 0.07, fs) + 0.35 * _band(rng, n, 150, 500, fs) * np.exp(-t / 0.012)
    if note in SNARE:     # 拍面板的"啪"
        return 0.7 * _band(rng, n, 700, 3500, fs) * np.exp(-t / 0.025) + 0.5 * _thump(n, 210, 170, 0.035, fs)
    if note in HAT_C:     # 闷弦/指甲的"chk"
        return 0.35 * _band(rng, n, 3000, 9000, fs) * np.exp(-t / 0.008)
    if note in HAT_O:
        return 0.35 * _band(rng, n, 3000, 9000, fs) * np.exp(-t / 0.05)
    if note in TOM:
        return 0.9 * _thump(n, TOM[note] * 1.4, TOM[note], 0.10, fs)
    return None


def render_drums(events, length, fs, gain=0.5, seed=1):
    """events: [(秒, GM 鼓位, 力度0~127)]；返回长度为 length 的数组（未归一化）。"""
    rng = np.random.default_rng(seed)
    out = np.zeros(length)
    for t, note, vel in events:
        h = hit(note, fs, rng)
        if h is None:
            continue
        i = int(t * fs)
        if i >= length:
            continue
        seg = h[: length - i] * (vel / 127.0) * gain
        out[i : i + len(seg)] += seg
    return out
