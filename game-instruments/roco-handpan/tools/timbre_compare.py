# -*- coding: utf-8 -*-
"""比较手碟 9 音与音库里 13 条 10 秒长音的音色，判断能不能拿来扩音域。

背景：S5 版 Interactive_Toy_Instrument.bnk 比 S4 多 13 条采样，全部 10.0 秒、
不在 9 个 RanSeq 随机组里。音高是 F4 G4 A4 B4 C5 D5 E5 F5 G5 + G3 C4 D4 E4。
其中 G3/C4/D4/E4 与手碟已有音位**同音高**，正好可以做「同音高不同来源」的音色对照：
  - 谐波比接近  → 同一个音源（长按/延音版），可以直接拿来扩音
  - 谐波比差很远 → 另一件乐器，混用会露馅

用法：
  python tools/timbre_compare.py                # 全量，按音高分组
  python tools/timbre_compare.py --only-long    # 只看 13 条长音
"""
from __future__ import annotations

import argparse
import glob
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from pitch_hps import estimate, nm, read  # noqa: E402

WAV = HERE.parent / "out/wav"


def seg_steady(x: np.ndarray, sr: int, t0: float = 0.12, t1: float = 0.62) -> np.ndarray:
    """取起音稳定段：音头 120ms 之后、包络还高的那段。"""
    a, b = int(sr * t0), int(sr * t1)
    if b > len(x):
        b = len(x)
    return x[a:b]


def harmonics_db(x: np.ndarray, sr: int, f0: float, n: int = 10) -> np.ndarray:
    """前 n 个谐波的幅度（dB，以基频为 0 dB 参考）。"""
    s = seg_steady(x, sr) * np.hanning(max(2, len(seg_steady(x, sr))))
    N = 1 << 15
    spec = np.abs(np.fft.rfft(s, N))
    df = sr / N

    def peak(f: float) -> float:
        i = int(round(f / df))
        half = max(1, int(0.012 * f / df))  # ±1.2% 容差，容忍轻微失谐
        lo, hi = max(1, i - half), min(len(spec), i + half + 1)
        return float(spec[lo:hi].max()) if hi > lo else 1e-12

    h = np.array([peak(f0 * k) for k in range(1, n + 1)])
    h = np.maximum(h, 1e-12)
    return 20 * np.log10(h / h[0])


def centroid(x: np.ndarray, sr: int) -> float:
    s = seg_steady(x, sr) * np.hanning(max(2, len(seg_steady(x, sr))))
    spec = np.abs(np.fft.rfft(s))
    fr = np.fft.rfftfreq(len(s), 1 / sr)
    e = spec ** 2
    tot = e.sum()
    return float((fr * e).sum() / tot) if tot > 0 else 0.0


def decay_seconds(x: np.ndarray, sr: int, drop_db: float = 30.0) -> float:
    """从包络峰值衰减 drop_db 用了多久（秒）。打击乐用它判断余音长短。"""
    win = max(1, int(sr * 0.02))
    e = np.sqrt(np.convolve(x ** 2, np.ones(win) / win, mode="same"))
    peak = float(e.max())
    if peak <= 0:
        return 0.0
    th = peak * 10 ** (-drop_db / 20)
    i_peak = int(np.argmax(e))
    below = np.where(e[i_peak:] < th)[0]
    if len(below) == 0:
        return (len(e) - i_peak) / sr
    return below[0] / sr


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", type=Path, default=WAV)
    ap.add_argument("--only-long", action="store_true")
    args = ap.parse_args()

    rows = []
    for p in sorted(glob.glob(str(args.wav / "*.wav"))):
        x, sr = read(p)
        dur = len(x) / sr
        f0, _ = estimate(x, sr, lo=80.0, hi=1200.0)
        name, midi = nm(f0)
        h = harmonics_db(x, sr, f0, 10)
        rows.append(dict(id=Path(p).stem, dur=dur, f0=f0, midi=midi, name=name,
                         cent=centroid(x, sr), dec=decay_seconds(x, sr), h=h))

    long_ = [r for r in rows if r["dur"] > 8.0]
    short = [r for r in rows if r["dur"] < 6.0]
    print(f"短采样 {len(short)} 条 / 长采样 {len(long_)} 条\n")

    if not args.only_long:
        print("== 长采样（10 秒）==")
        for r in sorted(long_, key=lambda r: r["midi"]):
            near = [s for s in short if abs(s["midi"] - r["midi"]) < 0.4]
            tag = ""
            if near:
                # 同音高的短采样做音色对照：前 8 谐波平均绝对差
                ref = np.mean([s["h"][:8] for s in near], axis=0)
                diff = float(np.mean(np.abs(r["h"][:8] - ref)))
                tag = f"  同音高短采样 {len(near)} 条 → 谐波差 {diff:5.1f} dB"
            print(f"{r['id']:>11} {r['name']:<4} MIDI{r['midi']:6.2f} "
                  f"质心{r['cent']:7.0f}Hz 衰减-30dB {r['dec']:5.2f}s{tag}")

    print("\n== 手碟 9 音（短采样均值）==")
    for midi in sorted({round(s["midi"]) for s in short}):
        grp = [s for s in short if round(s["midi"]) == midi]
        hs = np.mean([g["h"][:8] for g in grp], axis=0)
        r = grp[0]
        print(f"{r['name']:<4} MIDI{midi:3d} 变体{len(grp)} 质心{r['cent']:7.0f}Hz "
              f"衰减-30dB {r['dec']:5.2f}s  谐波(dB, 以基频0): "
              + " ".join(f"{v:+.1f}" for v in hs))
        print(f"{'':>10}H1..H8 线性幅度比: "
              + " ".join(f"{10 ** (v / 20):.3f}" for v in hs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
