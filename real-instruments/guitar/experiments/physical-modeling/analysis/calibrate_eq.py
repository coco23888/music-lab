"""音色匹配: 让合成的长时平均频谱贴近原版录音。
用法: python calibrate_eq.py 原版.wav 输入.mid eq_profile.json
做法: 先用当前参数合成一遍(无EQ)，在 1/3 倍频程各频带比较原版与合成的能量，
      得到每个频带的修正量(dB)并存成 json。之后 synth_v2.py --eq eq_profile.json 即可套用。
注意: 这是"贴近这一段录音的音色"（含它的琴、话筒和房间），不代表通用的吉他音色。

**无效频带会自动跳过**：如果某个频带里合成信号几乎是零（或原版是零），
比值会是一个巨大的假数字——补它只会把噪声放大。
例：《人鱼湾》最低音是 G#2=104 Hz，63/79 Hz 两个频带里没有任何基频，
旧的实现会算出 +28 dB，而那 28 dB 只是"拿零去比"。跳过后这些频带按邻居线性插值。
"""
import sys, json, numpy as np
sys.path.insert(0, "../code")
from ana import load
import synth_v2 as S

wav, mid, out = sys.argv[1:4]
fs, ref = load(wav)
syn = S.render(S.read_notes(mid))               # 默认参数（含实测箱体模态），无 EQ

def third_octave(y, fs, centers):
    P = np.abs(np.fft.rfft(y)) ** 2
    f = np.fft.rfftfreq(len(y), 1 / fs)
    return np.array([P[(f >= c / 2 ** (1 / 6)) & (f < c * 2 ** (1 / 6))].sum() + 1e-18 for c in centers])

centers = 63 * 2 ** (np.arange(0, 22) / 3)         # 63Hz ~ 约 8kHz
centers = centers[centers < 10000]
# 两边先各自归一到相同总能量，只比较"形状"
a, b = third_octave(ref, fs, centers), third_octave(syn, S.FS, centers)
FLOOR = 1e-8                                        # 比本侧最强频带低 80 dB 视为"没信号"
ok = (a > FLOOR * a.max()) & (b > FLOOR * b.max())
g = np.full(len(centers), np.nan)
g[ok] = 10 * np.log10((a[ok] / a[ok].sum()) / (b[ok] / b[ok].sum()))
if (~ok).any():
    print("跳过无信号频带：" + "、".join(f"{c:.0f}Hz" for c in centers[~ok]))
    i = np.arange(len(g))
    g[~ok] = np.interp(i[~ok], i[ok], g[ok])         # 按邻居插值
g = np.clip(g, -45, 12)
g = np.convolve(np.pad(g, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")   # 轻微平滑
eq = {"f": [float(c) for c in centers], "g_db": [float(x) for x in g]}
json.dump(eq, open(out, "w"))
for c, x, k in zip(centers, g, ok):
    print(f"{c:7.0f} Hz  {x:+5.1f} dB{'' if k else '   (插值)'}")
