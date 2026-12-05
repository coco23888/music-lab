# -*- coding: utf-8 -*-
"""校验采样：逐条测基频/时长，检查是否排成预期音阶。

用法:
  python tools/verify_samples.py            # 全部乐器，输出报告
  python tools/verify_samples.py Lyre       # 单个
依赖: ffmpeg（解码 mp3，Windows 默认 C:/ffmpeg/bin/ffmpeg.exe）
"""
import json
import os
import subprocess
import sys
import tempfile
import wave

import numpy as np

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(BASE, "data", "instruments.json")
SAMPLES = os.path.join(BASE, "data", "samples")
FFMPEG = os.environ.get("FFMPEG", r"C:/ffmpeg/bin/ffmpeg.exe")
OUT = os.path.join(BASE, "data", "verify_report.json")


def load_mp3(path):
    tmp = os.path.join(tempfile.gettempdir(), "gi_verify.wav")
    subprocess.run([FFMPEG, "-v", "error", "-y", "-i", path, "-ac", "1", "-ar", "44100", tmp],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    w = wave.open(tmp, "rb")
    d = np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype(np.float32) / 32768.0
    w.close()
    return d, 44100


def f0_median(x, sr, lo=40.0, hi=2000.0):
    """多窗自相关 + 抛物线插值，取中位数（比单窗稳）"""
    win = int(0.25 * sr)
    hop = int(0.1 * sr)
    est = []
    for start in range(0, max(1, len(x) - win), hop):
        seg = x[start:start + win]
        if len(seg) < win or np.sqrt((seg ** 2).mean()) < 0.01:
            continue
        seg = seg - seg.mean()
        n = 1 << 16
        sp = np.fft.rfft(seg, n)
        ac = np.fft.irfft(sp * np.conj(sp), n)[:len(seg)]
        a, b = int(sr / hi), min(int(sr / lo), len(ac) - 2)
        if b <= a:
            continue
        k = int(np.argmax(ac[a:b])) + a
        if ac[k] <= 0:
            continue
        p, c, nx = ac[k - 1], ac[k], ac[k + 1]
        den = p - 2 * c + nx
        kk = k + (0.5 * (p - nx) / den if den else 0)
        f = sr / kk
        if lo <= f <= hi:
            est.append(f)
    if not est:
        return None
    return float(np.median(est))


def effective_len(x, sr, thresh=0.02):
    hop = int(0.05 * sr)
    env = np.array([np.sqrt((x[i:i + hop] ** 2).mean()) for i in range(0, len(x) - hop, hop)])
    if not len(env):
        return 0.0
    idx = np.where(env > env.max() * thresh)[0]
    return float((idx[-1] + 1) * 0.05) if len(idx) else 0.0


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else None
    doc = json.load(open(DATA, encoding="utf-8"))
    report = {}
    for inst in doc["instruments"]:
        if only and inst["id"] != only:
            continue
        rows = []
        for row in inst["rows"]:
            for n in row["notes"]:
                p = os.path.join(SAMPLES, inst["id"], n["file"])
                x, sr = load_mp3(p)
                f0 = f0_median(x, sr)
                midi = 69 + 12 * np.log2(f0 / 440) if f0 else None
                rows.append({
                    "file": n["file"], "nominal": n["midi"], "name": n["name"],
                    "f0": round(f0, 2) if f0 else None,
                    "midi_measured": round(midi, 2) if midi else None,
                    "cents": round((midi - n["midi"]) * 100, 1) if midi else None,
                    "len": round(effective_len(x, sr), 2),
                })
        cents = [r["cents"] for r in rows if r["cents"] is not None]
        # 每个音各自折到最近的八度：乐器实录音区不必等于标称音区，这里只查「音级」准不准
        for r in rows:
            if r["cents"] is None:
                continue
            k = round(r["cents"] / 1200.0)
            r["octave_shift"] = int(k)
            r["cents_folded"] = round(r["cents"] - 1200 * k, 1)
        folded = [r["cents_folded"] for r in rows if "cents_folded" in r]
        shift = [r["octave_shift"] for r in rows if "octave_shift" in r]
        report[inst["id"]] = {
            "rows": rows, "n": len(rows),
            "octave_shift_med": int(np.median(shift)) if shift else 0,
            "cents_med": round(float(np.median(folded)), 1) if folded else None,
            "cents_absmax": round(float(np.max(np.abs(folded))), 1) if folded else None,
        }
        bad = [r["file"] for r in rows if "cents_folded" in r and abs(r["cents_folded"]) > 30]
        print("%-22s %2d 音  八度 %+d  音级偏差中位 %+6.1f  最大 %6.1f  >30音分 %2d 个  %.1f-%.1f s" % (
            inst["id"], len(rows), report[inst["id"]]["octave_shift_med"],
            report[inst["id"]]["cents_med"] or 0, report[inst["id"]]["cents_absmax"] or 0,
            len(bad), min(r["len"] for r in rows), max(r["len"] for r in rows)))
        if bad:
            print("     ", ", ".join(bad))
        if only:
            for r in rows:
                print("  %-8s %-4s 标称%3d 实测 %6.2f (%+6.1f 音分) %.2fs" % (
                    r["file"], r["name"], r["nominal"], r["midi_measured"] or 0, r["cents"] or 0, r["len"]))
    json.dump(report, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("->", OUT)


if __name__ == "__main__":
    main()
