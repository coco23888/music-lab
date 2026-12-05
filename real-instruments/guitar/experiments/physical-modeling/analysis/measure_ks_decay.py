"""量 KS 回路的基频衰减：名义 rate_db 与实际测得的 dB/秒差多少。

背景：回路低通是两点平均 (0.5+0.5z^-1)，在基频处幅度 cos(πf/fs)，**每圈**乘一次，
折算 dB/秒 ≈ 4.343·(πf/fs)²·f。所以名义 5.5 dB/秒在 880 Hz 上实际是 20 dB/秒以上。
`synth_v2 --kcomp` 就是把 1/cos 补进每圈增益，这个脚本验证补偿前后的实测值。

用法：py -3.13 measure_ks_decay.py            # 默认表
      py -3.13 measure_ks_decay.py --rate0 9
"""
import argparse
import pathlib
import sys

import numpy as np
from scipy.signal import butter, lfilter

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "code"))
import synth_v2 as S                       # noqa: E402  （先加路径再导入）

FR = [110, 165, 220, 330, 440, 523, 698, 880, 988]


def decay_db_per_s(f, kcomp, rate_db=5.5, dur=4.0, win=0.2, hop=0.05):
    """把基频附近滤出来，按窗算 RMS，对 dB 与时间做直线拟合。"""
    y = S.pluck(f, dur, rate_db=rate_db, vel=0.7, seed=7, kcomp=kcomp)
    b, a = butter(2, [f * 0.97, f * 1.03], btype="band", fs=S.FS)
    z = lfilter(b, a, y)
    n = int(win * S.FS)
    step = int(hop * S.FS)
    ts, dbs = [], []
    for i in range(0, len(z) - n, step):
        rms = float(np.sqrt(np.mean(z[i:i + n] ** 2)))
        if rms <= 1e-9:
            continue
        ts.append((i + n / 2) / S.FS)
        dbs.append(20 * np.log10(rms))
    ts, dbs = np.array(ts), np.array(dbs)
    m = (ts > 0.25) & (ts < dur - 0.4)          # 跳过音头与末端
    if m.sum() < 6:
        return float("nan")
    k = np.polyfit(ts[m], dbs[m], 1)[0]
    return -k                                    # 正值 = 每秒掉多少 dB


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rate0", type=float, default=5.5)
    args = ap.parse_args()
    print(f"名义 rate0={args.rate0} dB/秒（260 Hz）；两点平均的额外损耗理论值 = "
          f"4.343·(πf/44100)²·f")
    print(f"{'Hz':>5} {'理论额外':>9} {'实测(关)':>9} {'实测(开)':>9}")
    for f in FR:
        theo = 4.343 * (np.pi * f / S.FS) ** 2 * f
        off = decay_db_per_s(f, False, args.rate0)
        on = decay_db_per_s(f, True, args.rate0)
        print(f"{f:>5} {theo:>9.1f} {off:>9.1f} {on:>9.1f}")
    print("\n关 = --kcomp 未开（现状），开 = 补偿 1/cos。>=700 Hz 补不满是因为 g 上限 0.99995。")


if __name__ == "__main__":
    main()
