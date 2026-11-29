"""复现"参考音频到底是谁"的三项检查。

用法（在本目录下）: python verify_reference.py

背景：2026-11-29 曾把 audio/renyuwan_guitar.wav（其实是 v1 渲染）误当原版录音，
标定结果一度无法复现。原视频找回后做了这组检查，三条同时成立才算"参考音频干净"：

  1. v1 复现  —— 用 midi_to_wav.py 重渲染，与 audio/renyuwan_v1.wav 比样本级相关
                 ≈ 1.0000 说明那条是渲染，不是录音（录音不可能逐样本复现）
  2. 原版目标  —— 用 audio/renyuwan_orig.wav（从 inputs/人鱼湾原视频.mp4 抽出）
                 量 18 个干净单音的衰减，应回到 −2.2/−4.2/−7.8/−13.5 dB
  3. EQ 复现   —— 同一份原版重算 1/3 倍频程匹配曲线，与
                 code/eq_profile_renyuwan.json 逐带比较，应 0 dB 差

依赖: numpy scipy mido
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, "../code")
import midi_to_wav as V1                     # noqa: E402  (v1 渲染器)
import synth_v2 as S                         # noqa: E402
from ana import load, midi_notes             # noqa: E402
from calibrate_decay import metric, TS       # noqa: E402

HERE = Path(__file__).resolve().parent
AD = HERE.parent / "audio"
MID = HERE.parent / "inputs" / "人鱼湾吉他谱.mid"
EQ_JSON = HERE.parent / "code" / "eq_profile_renyuwan.json"
EXPECT_DECAY = np.array([-2.2, -4.2, -7.8, -13.5])
EXPECT_EQ = 0.01                             # 允许的最大逐带差(dB)


def check_v1() -> bool:
    """v1 渲染能否逐样本复现 audio/renyuwan_v1.wav。"""
    audio = V1.render(V1.read_notes(str(MID)))
    fs, ref = load(str(AD / "renyuwan_v1.wav"))
    n = min(len(audio), len(ref))
    a, b = audio[:n], ref[:n]
    r = float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))
    ok = r > 0.999
    print(f"[1] v1 重渲染 vs renyuwan_v1.wav：相关 {r:+.4f}"
          f"（长度 {len(audio)/V1.FS:.2f}s vs {len(ref)/fs:.2f}s）→ {'渲染' if ok else '不是同一段'}")
    return ok


def clean_picks(notes):
    """与 calibrate_decay 相同的"干净单音"筛选：时值≥0.45s，前 1.6s 内无相邻半音/同音名。"""
    picks = []
    for s, d, n in notes:
        if d < 0.45:
            continue
        clash = [1 for s2, d2, n2 in notes
                 if (s2, n2) != (s, n) and s - 0.05 <= s2 <= s + 1.6
                 and (abs(n2 - n) <= 2 or (n2 - n) % 12 == 0)]
        if not clash:
            picks.append((s, d, n))
    return picks


def check_decay() -> bool:
    """原版的 18 个干净单音衰减是否回到标称目标。"""
    notes = midi_notes(str(MID))
    picks = clean_picks(notes)
    fs, y = load(str(AD / "renyuwan_orig.wav"))
    got = metric(fs, y, picks)
    err = np.abs(got - EXPECT_DECAY)
    ok = bool(err.max() <= 0.5)
    print(f"[2] 原版衰减目标：{np.round(got,1)}（标称 {EXPECT_DECAY}，{len(picks)} 个音，"
          f"最大差 {err.max():.1f} dB）→ {'一致' if ok else '不一致'}")
    return ok


def third_octave(y, fs, centers):
    P = np.abs(np.fft.rfft(y)) ** 2
    f = np.fft.rfftfreq(len(y), 1 / fs)
    return np.array([P[(f >= c / 2 ** (1 / 6)) & (f < c * 2 ** (1 / 6))].sum() + 1e-18
                     for c in centers])


def check_eq() -> bool:
    """用原版重算 EQ 曲线，与仓库里存的那份比。

    注意 body_modes=None：存下来的 eq_profile_renyuwan.json 是**旧硬编码箱体**时代的产物，
    要复现它必须用同一版 body。换成实测模态后的新曲线在 eq_profile_renyuwan_v3.json。
    """
    centers = 63 * 2 ** (np.arange(0, 22) / 3)
    centers = centers[centers < 10000]
    fs, ref = load(str(AD / "renyuwan_orig.wav"))
    syn = S.render(S.read_notes(str(MID)), body_modes=None)
    a = third_octave(ref, fs, centers)
    b = third_octave(syn, S.FS, centers)
    g = 10 * np.log10((a / a.sum()) / (b / b.sum()))
    g = np.convolve(np.pad(np.clip(g, -45, 12), 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")
    stored = np.array(json.loads(EQ_JSON.read_text())["g_db"])
    d = float(np.abs(g - stored).max()) if len(stored) == len(g) else float("inf")
    ok = d <= EXPECT_EQ
    print(f"[3] 重算 EQ vs eq_profile_renyuwan.json：{len(g)} 个频带，最大差 {d:.2f} dB"
          f" → {'一致' if ok else '不一致'}")
    return ok


if __name__ == "__main__":
    # 注意：v1 渲染是确定性的（seed 由音高与起点时间算），所以 [1] 每次都能复现
    results = [check_v1(), check_decay(), check_eq()]
    print("\n结论：" + ("参考音频与标定全部可复现。" if all(results)
                      else "有项目不通过，见上——先确认 audio/ 里的文件没被换成渲染。"))
    sys.exit(0 if all(results) else 1)
