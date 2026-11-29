"""比较"干净单音"的基频衰减：原版录音 vs 我们的合成 vs SoundFont。
用法: python decay_compare.py 原版.wav 合成.wav [其他.wav ...]
原版音频可从视频提取: ffmpeg -i 视频.mp4 -vn -ac 1 -ar 44100 orig.wav
依赖: numpy scipy mido
"""
import sys, numpy as np
from ana import load, midi_notes, band_env, midi

paths = sys.argv[1:]
assert len(paths) >= 2, "至少给 原版 + 一个对比音频"
notes = midi_notes()
data = {p: load(p) for p in paths}

# 挑"干净"的音：时值>=0.45s，且1.6秒内附近没有相邻半音/同音名的其他音，避免互相干扰
cand = []
for s, d, n in notes:
    if d < 0.45:
        continue
    clash = [1 for s2, d2, n2 in notes if (s2, n2) != (s, n) and s - 0.05 <= s2 <= s + 1.6
             and (abs(n2 - n) <= 2 or (n2 - n) % 12 == 0)]
    if not clash:
        cand.append((s, d, n))

res = {p: [] for p in paths}
for s, d, n in cand:
    rows = {}
    for p, (fs, y) in data.items():
        e = band_env(y, fs, midi(n))
        i0 = int((s - 0.02) * fs)
        seg = e[i0 : i0 + int(1.7 * fs)]
        if len(seg) < int(1.7 * fs):
            rows = None          # 音频比这个音还短，跳过（demo.wav 只有 7 s）
            break
        pk = seg[: int(0.15 * fs)].max()
        if pk < 1e-4:
            rows = None
            break
        rows[p] = [seg[int(t * fs)] / pk for t in (0.3, 0.6, 1.0, 1.5)]
    if rows:
        for p in paths:
            res[p].append(rows[p])

print(f"{len(cand)} 个候选音；基频能量相对起音峰值(dB)，起音后 +0.3 / +0.6 / +1.0 / +1.5 秒（中位数）")
for p in paths:
    a = np.array(res[p])
    print(f"{p[-32:]:34s}", np.round(20 * np.log10(np.median(a, axis=0)), 1), f"n={len(a)}")
