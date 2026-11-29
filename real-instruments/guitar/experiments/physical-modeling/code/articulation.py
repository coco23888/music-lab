"""演奏技巧识别：连音(hammer-on/pull-off)、滑音(slide)、自然泛音。

**先说清楚这是推测，不是真值。** MIDI 格式不存技巧信息——H/P、sl.、harmonic
在 Guitar Pro / MusicXML 里才有，转成 MIDI 时全被压成"两个独立音"。所以这里
只能从**弦品分配 + 时间关系**反推最可能的演奏法，错了没人知道。因此：

  - 默认关闭，`--artic` 才启用，报告里给出"猜了多少个"
  - 每条规则都写清依据，方便你听完后说"这条猜错了"
  - 想准确，唯一的路是给 .gp5 / .gpx / MusicXML

三条规则（都要求"同一根弦上相邻"）：

| 技巧 | 条件 | 听感处理 |
|---|---|---|
| hammer-on / pull-off | 前一音的结束与当前音起点相隔 < 40 ms，音高差 1–4 半音，当前音时值不长于前一音 | 第二个音不重新拨：激励压到 0.3 倍、音头压暗 |
| slide | 相隔 < 80 ms，音高差 3–12 半音 | 轻激励 + 前 55 ms 音高从旧音滑到新音 |
| 自然泛音 | 无法可靠识别（见下），只在显式标注时用 | 激励改成反相半周期，消奇次谐波 |

泛音为什么识别不了：12 品泛音的音高等于空弦高八度，而这个音高用普通按法
（1 弦 12 品、2 弦 7 品…）一样能弹出来，MIDI 里两者完全同形。任何"猜"都是掷硬币。
要泛音就给我带技巧标记的谱面文件。
"""
from __future__ import annotations

TUNING = (40, 45, 50, 55, 59, 64)

HAMMER_GAP = 0.04      # 秒，连音允许的间隔
HAMMER_MAX_STEP = 4    # 半音，超过就不是锤/勾了（那是换把）
SLIDE_GAP = 0.08
SLIDE_MIN_STEP = 3
SLIDE_MAX_STEP = 12
HAMMER_VEL = 0.30      # 连音的激励幅度（相对原力度）
HAMMER_DARK = 0.22     # 连音没有拨片/指甲的锐利音头，压暗
SLIDE_TIME = 0.055     # 滑音过渡时长


def detect(out):
    """out: fingering.adapt() 的返回。逐音给出演奏方式。

    返回与 out 等长的列表，每项 dict：
      kind: "pluck" | "hammer" | "pull" | "slide" | "harmonic"
      ref:  滑音/连音的出发音高（MIDI），没有则 None
      glide: 滑音过渡时长（秒）
    """
    res = [{"kind": "pluck", "ref": None, "glide": 0.0} for _ in out]
    last = {}                       # 弦 -> (起点, 结束, 音高)
    n_ham = n_slide = 0

    for k, (s, d, n, v, st, fr, _sp, _ok) in enumerate(out):
        prev = last.get(st)
        if prev is not None:
            p_start, p_end, p_note = prev
            gap = s - p_end
            step = abs(n - p_note)
            # 装饰音形态：当前音不比前音长太多，且前音不是刚起的碎音
            if (0 <= gap < HAMMER_GAP and 1 <= step <= HAMMER_MAX_STEP
                    and d <= (s - p_start) * 0.95 and (s - p_start) >= 0.05):
                res[k] = {"kind": "hammer" if n > p_note else "pull",
                          "ref": p_note, "glide": 0.0}
                n_ham += 1
            elif (0 <= gap < SLIDE_GAP and SLIDE_MIN_STEP <= step <= SLIDE_MAX_STEP
                  and (s - p_start) >= 0.08 and d >= 0.08):
                res[k] = {"kind": "slide", "ref": p_note, "glide": SLIDE_TIME}
                n_slide += 1
        last[st] = (s, s + d, n)

    return res, {"hammer": n_ham, "slide": n_slide, "total": len(out)}


def is_harmonic_fret(fret):
    """自然泛音品位：12、7、19（相对变调夹）。只用于显式标注。"""
    return fret in (12, 7, 19)
