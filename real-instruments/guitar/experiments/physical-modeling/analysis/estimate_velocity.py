"""从原版录音估计每个音的相对力度，写回一个新的 MIDI。
用法: python estimate_velocity.py 原版.wav 输入.mid 输出.mid [--gain 0.6]
做法: 取每个音基频+2倍频带的起音峰值(dB) → 去掉随音高的整体趋势 → 偏差按 gain 缩放成力度。
注意: 相邻音泛音重叠会带来误差，所以 gain 默认只取 0.6，避免过度夸张。
"""
import sys, numpy as np, mido
from ana import load, band_env, midi

wav, src, dst = sys.argv[1:4]
gain = float(sys.argv[sys.argv.index("--gain") + 1]) if "--gain" in sys.argv else 0.6
fs, y = load(wav)
mid = mido.MidiFile(src)

# 先收集每个 note_on 的绝对时间
abs_t, events = 0.0, []
for ti, tr in enumerate(mid.tracks):
    tick = 0
    for mi, msg in enumerate(tr):
        tick += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            events.append((ti, mi, tick, msg.note))
tempo = 1_000_000
for tr in mid.tracks:
    for msg in tr:
        if msg.type == "set_tempo": tempo = msg.tempo; break
sec = lambda tick: tick * tempo / 1e6 / mid.ticks_per_beat

cache, peaks = {}, []
for ti, mi, tick, n in events:
    s = sec(tick)
    db = 0.0
    for k in (1, 2):
        key = (n, k)
        if key not in cache: cache[key] = band_env(y, fs, midi(n) * k, rel=0.03)
        e = cache[key]
        pk = e[int((s - 0.02) * fs): int((s + 0.15) * fs)].max()
        db += pk
    peaks.append(20 * np.log10(db + 1e-9))
peaks = np.array(peaks); pitch = np.array([e[3] for e in events])
trend = np.polyval(np.polyfit(pitch, peaks, 1), pitch)
dev = peaks - trend
print(f"{len(dev)} 个音，力度偏差标准差 {dev.std():.1f} dB，范围 {dev.min():.1f} ~ {dev.max():.1f} dB")
vel = np.clip(np.round(100 * 10 ** (gain * dev / 20)), 45, 127).astype(int)
for (ti, mi, tick, n), v in zip(events, vel):
    mid.tracks[ti][mi].velocity = int(v)
mid.save(dst)
print("力度分布:", np.percentile(vel, [0, 25, 50, 75, 100]).astype(int).tolist(), "→", dst)
