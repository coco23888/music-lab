"""用原版录音标定 synth_v2 的衰减参数 (rate0, alpha, release)。
用法: python calibrate_decay.py 原版.wav
做法: 对"干净单音"各自单独合成，测量与原版相同的指标
      (基频能量相对起音峰值, 起音后 +0.3/+0.6/+1.0/+1.5 秒, 中位数)，网格搜索最接近原版的参数。
"""
import sys, itertools, numpy as np
sys.path.insert(0, "../code")
from ana import load, midi_notes, band_env, midi
import synth_v2 as S

TS = (0.3, 0.6, 1.0, 1.5)

def metric(fs, y, picks, t0=0.0):
    rows = []
    for s, d, n in picks:
        e = band_env(y, fs, midi(n))
        i0 = int((s + t0 - 0.02) * fs)
        seg = e[i0 : i0 + int(1.7 * fs)]
        pk = seg[: int(0.15 * fs)].max()
        rows.append([seg[int(t * fs)] / pk for t in TS])
    return 20 * np.log10(np.median(np.array(rows), axis=0))

if __name__ == "__main__":
    notes = midi_notes()
    picks = []
    for s, d, n in notes:
        if d < 0.45: continue
        clash = [1 for s2, d2, n2 in notes if (s2, n2) != (s, n) and s - 0.05 <= s2 <= s + 1.6
                 and (abs(n2 - n) <= 2 or (n2 - n) % 12 == 0)]
        if not clash: picks.append((s, d, n))
    fs, y = load(sys.argv[1])
    target = metric(fs, y, picks)
    print("原版目标(dB):", np.round(target, 1), f"({len(picks)} 个音)")

    results = []
    for r0, al, rel in itertools.product([3.5, 4.5, 5.5, 6.5], [-0.3, 0.0, 0.3], [3.0, 5.0, 10.0]):
        rows = []
        for s, d, n in picks:
            audio = S.render([(0.5, d, n, 100)], rate0=r0, alpha=al, release=rel, strum=False)
            e = band_env(audio, S.FS, midi(n))
            seg = e[int(0.48 * S.FS) : int(0.48 * S.FS) + int(1.7 * S.FS)]
            pk = seg[: int(0.15 * S.FS)].max()
            rows.append([seg[int(t * S.FS)] / pk for t in TS])
        m = 20 * np.log10(np.median(np.array(rows), axis=0))
        results.append((float(np.sum((m - target) ** 2)), r0, al, rel, m))
    results.sort(key=lambda x: x[0])
    print("loss   rate0 alpha release  合成指标(dB)")
    for loss, r0, al, rel, m in results[:6]:
        print(f"{loss:6.1f} {r0:5} {al:5} {rel:6}  {np.round(m, 1)}")
