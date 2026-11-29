"""从 Mores 的 65 把吉他实测冲激响应里，量出琴体两个主模态并和我们的 body() 对比。

数据来源（CC BY 4.0，1.1 GB 里只需要这一个文件 32.7 MB）：
    curl -L "https://zenodo.org/records/4604577/files/qualified_selected_impulses.mat?download=1" -O
配套论文：Ducceschi, Russo & Webb, DAFx26 paper 40（Measurement-Informed Nonlinear Modal
Synthesis of 65 Classical Guitars）。通道定义见 Zenodo 里的 batch_extract_bridge_mobility_archive.m：
ch1 = 力锤、ch2/ch3 = 桥端加速度计、ch4-6 = 近场麦克风；本脚本按该脚本的标定常数算桥导纳。

用法（在 analysis/ 下）:
    python mores_body_modes.py [路径/qualified_selected_impulses.mat]
默认依次找：命令行参数 → 环境变量 MORES_MAT → ../../../data/mores/…（本仓库不放这个文件）

输出：空气腔（亥姆霍兹）与面板两个模态的 中位频率 / 相对中频的凸起 dB / 估计 Q，
      以及 synth_v2.body() 当前实现给出的对应数值，用来判断差多少。
"""
import os
import sys
from pathlib import Path

import numpy as np
from scipy.io import loadmat
from scipy.signal import iirpeak, freqz

FS = 48000          # 数据集采样率
L = 48000           # 每个脉冲截 1 s（与官方 MATLAB 脚本一致）
SENS_HAMMER = 92.90     # mV per Lb
SENS_ACC = 10.64        # mV per g
SENS_MIC = 50.0         # mV per Pa
MV_2_N = (10000 / SENS_HAMMER) * 4.4482
MV_2_M2S = (10000 / SENS_ACC) * 9.80665
MV_2_PA = 10000 / SENS_MIC

AIR = (60, 160)         # 空气腔模态搜索区间
TOP = (170, 300)        # 面板模态搜索区间
BAND = (60, 1200)       # 算"中位谱"的区间


def find_mat() -> Path:
    if len(sys.argv) > 1:
        return Path(sys.argv[1])
    if os.environ.get("MORES_MAT"):
        return Path(os.environ["MORES_MAT"])
    return Path(__file__).resolve().parents[3] / "data/mores/qualified_selected_impulses.mat"


def bridge_mobility(d: np.ndarray, win: np.ndarray):
    """桥导纳 |v/F| ≈ |a|/|dF/dt|，取 ch2/ch3 平均，与官方脚本的 H1 估计同构。"""
    force = np.diff(d[:, 0] * win * MV_2_N * FS)
    HAM = np.abs(np.fft.rfft(np.concatenate([force, np.zeros(1)])))
    ok = HAM > 1e-6 * np.median(HAM)                     # 锤击谱的零点会把比值打成 inf
    with np.errstate(invalid="ignore", divide="ignore"):
        H = np.nanmean([np.where(ok, np.abs(np.fft.rfft(d[:, ch] * win * MV_2_M2S))
                                 / np.where(ok, HAM, np.inf), np.nan) for ch in (1, 2)], axis=0)
    return H


def radiation(d: np.ndarray, win: np.ndarray):
    """力 → 声压（ch4/ch5/ch6 近场麦），这才是 body() 该对的目标，而不是桥导纳。"""
    HAM = np.abs(np.fft.rfft(d[:, 0] * win * MV_2_N))
    ok = HAM > 1e-6 * np.median(HAM)
    with np.errstate(invalid="ignore", divide="ignore"):
        H = np.nanmean([np.where(ok, np.abs(np.fft.rfft(d[:, ch] * win * MV_2_PA))
                                 / np.where(ok, HAM, np.inf), np.nan) for ch in (3, 4, 5)], axis=0)
    return H


def peak_stats(f, H, lo, hi, base):
    """在 [lo,hi] 里找峰：频率、相对中位谱的凸起(dB)、-3dB 带宽推的 Q。"""
    m = (f >= lo) & (f <= hi) & np.isfinite(H) & (H > 0)
    if m.sum() < 5:
        return None
    fb, hb = f[m], H[m]
    i = int(np.argmax(hb))
    f0, p0 = fb[i], hb[i]
    half = p0 / np.sqrt(2)                                # 幅度半功率
    l = i
    while l > 0 and hb[l] > half:
        l -= 1
    r = i
    while r < len(hb) - 1 and hb[r] > half:
        r += 1
    bw = max(fb[r] - fb[l], 1.0)
    return f0, 20 * np.log10(p0 / base), f0 / bw


def body_current(freqs):
    """synth_v2.body() 的幅度响应，返回同样两项（凸起 dB、Q）。"""
    H = np.ones(len(freqs), dtype=complex)
    for f0, q, g in [(100, 6, 0.35), (215, 8, 0.25)]:
        b, a = iirpeak(f0, q, fs=44100)
        _, h = freqz(b, a, worN=freqs, fs=44100)
        H = H + g * h
    mag = np.abs(H)
    m = (freqs >= BAND[0]) & (freqs <= BAND[1])
    base = np.median(mag[m])
    out = []
    for lo, hi in (AIR, TOP):
        k = (freqs >= lo) & (freqs <= hi)
        i = np.argmax(mag[k])
        out.append((freqs[k][i], 20 * np.log10(mag[k][i] / base)))
    return out


def main():
    p = find_mat()
    if not p.exists():
        sys.exit(f"缺数据文件：{p}\n下载：curl -L \"https://zenodo.org/records/4604577/files/"
                 f"qualified_selected_impulses.mat?download=1\" -O")
    D = loadmat(str(p), squeeze_me=True, struct_as_record=False)["qualified_selected_impulses"]
    print(f"数据 {D.shape[0]} 把琴 × {D.shape[1]} 采样 × {D.shape[2]} 通道（{D.shape[1]/FS:.0f} s @ {FS} Hz）")

    win = 0.5 * np.cos(np.arange(1, L + 1) * np.pi / L) + 0.5
    f = np.fft.rfftfreq(L + 1, 1 / FS)
    mob, rad = [], []
    for g in range(D.shape[0]):
        d = D[g][:L, :]
        for fn, out in ((bridge_mobility, mob), (radiation, rad)):
            H = fn(d, win)
            m = (f >= BAND[0]) & (f <= BAND[1]) & np.isfinite(H) & (H > 0)
            if m.sum() < 100:
                continue
            base = np.median(H[m])
            a = peak_stats(f, H, *AIR, base)
            b = peak_stats(f, H, *TOP, base)
            if a and b:
                out.append((*a, *b))

    q = lambda x: np.round(np.percentile(x, [10, 50, 90]), 1)
    for label, rows in (("桥导纳 |v/F|（ch2/3）", mob), ("力→声压（ch4-6 近场麦）", rad)):
        r = np.array(rows)
        print(f"\n【{label}】有效琴数 {len(r)}")
        for name, i in (("空气腔", 0), ("面板", 3)):
            print(f"  {name} 频率 Hz: {q(r[:, i])}")
        for name, i in (("空气腔", 1), ("面板", 4)):
            print(f"  {name} 凸起 dB（相对 60-1200 Hz 中位）: {q(r[:, i])}")
        for name, i in (("空气腔", 2), ("面板", 5)):
            print(f"  {name} 估计 Q: {q(r[:, i])}")

    cur = body_current(np.arange(20.0, 2000.0, 1.0))
    print("\n【synth_v2.body() 当前实现】")
    for name, (f0, g) in zip(("空气腔", "面板"), cur):
        print(f"  {name} {f0:.0f} Hz，凸起 {g:+.1f} dB（Q 固定 6 / 8）")
    print("\n注意：body() 作用在弦输出上，对应的应是“力→声压”那一栏；桥导纳只用来定位模态频率。")


if __name__ == "__main__":
    main()
