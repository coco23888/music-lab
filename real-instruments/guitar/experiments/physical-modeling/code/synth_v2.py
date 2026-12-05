"""吉他合成 v2（Karplus-Strong）
相对 v1 的改动：
  1. 衰减按"dB/秒"标定，并随音高变化: rate = rate0 * (f0/260)^alpha
  2. 音符结束后不再强制淡出，而是自然延音；release 控制多久后淡到 -60dB
  3. 同音高被再次拨响时，旧音快速截断
  4. 力度影响音头亮度(轻拨更暗)和音量
  5. 和弦展开：低音先响，依次向上（2 音: strum2 秒；3 音以上: strum3 秒/音）

用法: python synth_v2.py 输入.mid 输出.wav [--rate0 9 --alpha 0.5 --release 2 ...]
依赖: numpy scipy mido
"""
import argparse
import numpy as np
import mido
from scipy.signal import lfilter, iirpeak, freqz
from scipy.io import wavfile
from expression import time_vary

FS = 44100

# 连音（hammer-on / pull-off）：没有拨片或指甲的锐利音头，实测比拨弦低 6~9 dB
ART_HAMMER_VEL = 0.38
ART_HAMMER_DARK = 0.22

# 箱体两主模态 (Hz, Q, 相对 60–1200 Hz 中位的凸起 dB)
# 来自 Mores 65 把吉他实测冲激响应（CC BY 4.0），见 analysis/mores_body_modes.py
BODY_MODES = ((101.0, 20.0, 11.8), (201.0, 15.0, 16.8))

# 标准调弦 E2 A2 D3 G3 B3 E4
TUNING = (40, 45, 50, 55, 59, 64)
MAX_FRET = 19


def hz(n):
    return 440.0 * 2 ** ((n - 69) / 12)


def pluck(freq, dur, rate_db=9.0, vel=0.8, pick_pos=0.15, seed=None, dark=0.0, kcomp=False):
    """单个拨弦音。rate_db: 基频衰减速度(dB/秒)；vel: 0~1，越大音头越亮。
    dark: 额外的高频衰减(0~1)，拨弦位置靠琴桥、粗弦、指甲薄都会更亮/更暗，用它微调。
    kcomp: 补偿"两点平均"在基频处的额外损耗（默认关，见下）。

    回路的低通是两点平均 (0.5+0.5z^-1)，它在基频处的幅度是 cos(πf/fs)，**每圈**都要再乘一次，
    折算成 dB/秒 ≈ 4.343·(πf/fs)²·f：110 Hz 只有 0.03，523 Hz 是 3.2，880 Hz 到 15——
    所以名义 5.5 dB/秒的高音实际衰减 20.5 dB/秒。kcomp=True 把 1/cos 补进每圈增益。
    注意：标定的 rate0/alpha 是对着参考录音拟合的，拟合本身吸收了这个伪影，
    直接开补偿会让高音比参考录音更"长"；而且 g 有 0.99995 上限，≥700 Hz 补不满。
    要真修得重新拟合 rate0/alpha，所以这里只做成开关，默认关。
    """
    rng = np.random.default_rng(seed)
    D = FS / freq - 0.5                 # 总延迟 = N + 0.5(两点平均) + d(全通)
    N = int(D - 0.5)
    d = D - N
    C = (1 - d) / (1 + d)
    g = min(10 ** (-rate_db / (20 * freq)), 0.99995)   # 每圈增益 ← dB/秒
    if kcomp:
        g = min(g / np.cos(np.pi * freq / FS), 0.99995)

    exc = rng.uniform(-1, 1, N + 2)
    a_lp = np.clip(0.1 + 0.7 * (1 - vel) + dark, 0.0, 0.92)   # 轻拨/粗弦 → 低通更强 → 更暗
    exc = lfilter([1 - a_lp], [1, -a_lp], exc)
    p = max(1, int(pick_pos * N))
    exc = exc - np.concatenate([np.zeros(p), exc[:-p]])

    a = np.zeros(N + 3)
    a[0], a[1] = 1.0, C
    a[N : N + 3] -= 0.5 * g * np.array([C, 1 + C, 1.0])
    x = np.zeros(max(int(dur * FS), N + 3))
    x[: len(exc)] = exc
    y = lfilter([1.0, C], a, x)[: int(dur * FS)]
    return y / np.max(np.abs(y))


def read_notes(path, speed=1.0, channels=None, drums=False):
    """[(起始秒, 时长秒, 音高, 力度0~127)]，自动处理 tempo 变化。

    drums=False（默认）：跳过 MIDI 第 10 通道(通道号 9，GM 鼓)——鼓位不是音高，
        当拨弦渲染就是"一堆低音噗噗声"；channels: 只保留这些通道号(0 起)，None=全部(鼓除外)。
    音符配对按 (通道, 音高)，避免不同声部同音高互相抢 note_off。
    """
    notes, act, t = [], {}, 0.0
    for msg in mido.MidiFile(path):
        t += msg.time / speed
        if msg.type not in ("note_on", "note_off"):
            continue
        if msg.channel == 9 and not drums:
            continue
        if channels is not None and msg.channel not in channels:
            continue
        key = (msg.channel, msg.note)
        if msg.type == "note_on" and msg.velocity > 0:
            act.setdefault(key, []).append((t, msg.velocity))
        elif act.get(key):
            s, v = act[key].pop(0)
            notes.append((s, t - s, msg.note, v))
    return sorted(notes)


def read_drums(path, speed=1.0):
    """[(秒, GM 鼓位, 力度)]：第 10 通道的所有敲击。"""
    ev, t = [], 0.0
    for msg in mido.MidiFile(path):
        t += msg.time / speed
        if msg.type == "note_on" and msg.velocity > 0 and msg.channel == 9:
            ev.append((t, msg.note, msg.velocity))
    return ev


def channel_summary(path):
    """{通道: (音数, 最低音, 最高音)}，用来提示"这不是单件乐器的谱"。"""
    d = {}
    for msg in mido.MidiFile(path):
        if msg.type == "note_on" and msg.velocity > 0:
            c, lo, hi = d.get(msg.channel, (0, 127, 0))
            d[msg.channel] = (c + 1, min(lo, msg.note), max(hi, msg.note))
    return d


def dedupe_notes(notes, tol=0.008):
    """同一时刻(<tol)同一音高的重复音合并成一个(取最长时值、最大力度)。
    合奏 MIDI 里吉他/贝斯/人声常同时弹同一个音；重复音用同一个随机种子渲染，会完全同相相加，
    振幅翻倍甚至三倍，听起来就是破音。"""
    out = []
    for s_, d, n, v in sorted(notes):
        hit = False
        for i in range(len(out) - 1, -1, -1):
            if s_ - out[i][0] > tol:
                break
            if out[i][2] == n:
                o = out[i]
                out[i] = (o[0], max(o[1], d), n, max(o[3], v))
                hit = True
                break
        if not hit:
            out.append((s_, d, n, v))
    return out


def strum_offsets(notes, step2=0.025, step3=0.030, tol=0.008):
    """同时起音(<tol)的音按音高从低到高错开。返回与 notes 同序的偏移(秒)。"""
    order = sorted(range(len(notes)), key=lambda i: (notes[i][0], notes[i][2]))
    off = [0.0] * len(notes)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and notes[order[j + 1]][0] - notes[order[i]][0] < tol:
            j += 1
        size = j - i + 1
        step = step3 if size >= 3 else step2
        if size >= 2:
            for r, k in enumerate(order[i : j + 1]):
                off[k] = r * step
        i = j + 1
    return off


def body(y, modes=BODY_MODES):
    """箱体共鸣。

    modes = ((Hz, Q, 凸起dB), ...)，凸起是相对 60–1200 Hz 中位谱的高度。
    默认值来自 Mores 在 Zenodo 公开的 65 把古典/弗拉门戈吉他实测冲激响应
    （力→声压，近场麦三通道平均，取 10–90 分位的中位；见 analysis/mores_body_modes.py）：
        空气腔（亥姆霍兹） 101 Hz / Q 20 / +11.8 dB
        面板主模态         201 Hz / Q 15 / +16.8 dB
    modes=None → 旧的硬编码版（100/215 Hz，+2.6/+2.0 dB，Q 6/8）。
    那版是 v2 历史产物的一部分，`analysis/verify_reference.py` 靠它复现旧录音，别删。
    """
    if modes is None:                                   # 旧版：只叠一点峰，增益靠手调
        out = y.copy()
        for f0, q, g in [(100, 6, 0.35), (215, 8, 0.25)]:
            b, a = iirpeak(f0, q, fs=FS)
            out += g * lfilter(b, a, y)
        return out

    out = y.copy()
    for f0, q, gdb in modes:
        b, a = iirpeak(f0, q, fs=FS)
        out += (10 ** (gdb / 20) - 1) * lfilter(b, a, y)  # 峰值抬到 +gdb
    return out / _body_median_gain(modes)                # 模态是"凸起"，不该整段变响


def _body_median_gain(modes, lo=60.0, hi=1200.0):
    """复合响应的 60–1200 Hz 中位增益（线性）。用于把 body() 归一成"平中带峰"。"""
    f = np.geomspace(lo, hi, 512)
    H = np.ones(len(f), dtype=complex)
    for f0, q, gdb in modes:
        b, a = iirpeak(f0, q, fs=FS)
        _, h = freqz(b, a, worN=f, fs=FS)
        H += (10 ** (gdb / 20) - 1) * h
    return float(np.median(np.abs(H)))


def body_response(freqs):
    """body() 的幅度响应（dB，已归一），用来核对"写进去的参数"和"实际出来的曲线"一致。"""
    H = np.ones(len(freqs), dtype=complex)
    for f0, q, gdb in BODY_MODES:
        b, a = iirpeak(f0, q, fs=FS)
        _, h = freqz(b, a, worN=freqs, fs=FS)
        H += (10 ** (gdb / 20) - 1) * h
    mag = np.abs(H) / _body_median_gain(BODY_MODES)
    return 20 * np.log10(np.maximum(mag, 1e-12))


def apply_eq(y, eq):
    """零相位频域 EQ。eq = {"f": [Hz...], "g_db": [dB...]}，在对数频率上插值。"""
    Y = np.fft.rfft(y)
    f = np.fft.rfftfreq(len(y), 1 / FS)
    g = np.interp(np.log(np.maximum(f, 1.0)), np.log(eq["f"]), eq["g_db"])
    return np.fft.irfft(Y * 10 ** (g / 20), len(y))


def finger_tweak(st, fr):
    """弦/品 → (衰减倍率, 变暗量)。三条粗略但方向明确的物理事实：
    - 空弦靠琴枕，能量从琴枕漏得少，延音长；
    - 越往高把位弦越短、按得越实，衰得越快；
    - 粗弦（6/5/4 弦）本身高频少，听感更暗。
    """
    thick = (5 - st) / 5.0                    # 0 = 6 弦（粗），1 = 1 弦（细）
    rate = 1.0 + 0.008 * fr
    if fr == 0:
        rate *= 0.88
    return rate, 0.05 * (1 - thick)


def render(notes, rate0=5.5, alpha=0.3, release=10.0, max_ring=8.0,
           strum=True, step2=0.025, step3=0.030, restrike_fade=0.04, body_on=True, eq=None,
           body_modes=BODY_MODES, fingers=None, expr=None, artic=None, drum_events=None, perc_gain=0.5,
           kcomp=False):
    """notes: [(起始, 时值, 音高, 力度)]，fingers: 与 notes 同序的 (弦, 品, 跨度) 或 None。"""
    notes = sorted(notes)
    if fingers is not None and len(fingers) != len(notes):
        raise ValueError(f"fingers 有 {len(fingers)} 条，notes 有 {len(notes)} 条，必须一一对应"
                         "（调用方要按与 sorted(notes) 相同的键排序）")
    off = strum_offsets(notes, step2, step3) if strum else [0.0] * len(notes)
    starts = [n[0] + o for n, o in zip(notes, off)]
    total = max(s + d for s, (_, d, _, _) in zip(starts, notes)) + release + 1.5
    out = np.zeros(int(min(total, max(starts) + max_ring + 1.0) * FS))
    for k, ((_, d, n, v), s) in enumerate(zip(notes, starts)):
        f0 = hz(n)
        L = min(d + release, max_ring)
        cut = None
        for k2 in range(k + 1, len(notes)):          # 同音高再次拨响 → 截断
            if notes[k2][2] == n and starts[k2] > s:
                cut = starts[k2] - s
                break
        if cut is not None and cut < L:
            L = cut + restrike_fade
        L = max(L, 0.2)
        vel = v / 127.0
        rate = rate0 * (f0 / 260.0) ** alpha
        dark = 0.0
        if fingers is not None:
            st, fr, _span = fingers[k]
            scale, dark = finger_tweak(st, fr)
            rate *= scale
        art = artic[k] if artic is not None else None
        if art is not None:
            if art["kind"] in ("hammer", "pull"):
                vel *= ART_HAMMER_VEL              # 不是拨出来的，音头软
                dark += ART_HAMMER_DARK
            elif art["kind"] == "slide":
                vel *= 0.6
                dark += 0.12
        y = pluck(f0, L, rate_db=rate, vel=vel, seed=n * 7 + int(s * 100), dark=dark, kcomp=kcomp)
        if art is not None and art["kind"] == "slide" and art["ref"]:
            tt = np.arange(len(y)) / FS
            delta = 12 * np.log2(hz(art["ref"]) / f0)          # 起点音高相对目标的半音差
            glide = max(art["glide"], 0.02)
            y = time_vary(y, delta * np.clip(1 - tt / glide, 0, 1), FS)
        if expr is not None:
            y = expr.apply(y, s, d, f0, FS)      # 弯音/揉弦：渲染后再变速
        t = np.arange(len(y)) / FS
        env = np.ones(len(y))
        late = t > d                                  # 音符结束后按 release 淡出(-60dB)
        env[late] = 10 ** (-3.0 * (t[late] - d) / release)
        if cut is not None and cut < L:
            m = t > cut
            env[m] *= np.clip(1 - (t[m] - cut) / restrike_fade, 0, 1)
        y = y * env * vel
        i = int(s * FS)
        out[i : i + len(y)] += y[: len(out) - i]
    if body_on:
        out = body(out, body_modes)
    if eq is not None:
        out = apply_eq(out, eq)
    if drum_events:
        import percussion as PC
        out = out + PC.render_drums(drum_events, len(out), FS, gain=perc_gain)
    return out / np.max(np.abs(out)) * 0.9


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("midi_in")
    ap.add_argument("wav_out")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--rate0", type=float, default=5.5, help="260Hz 基频衰减(dB/秒)，由原版标定")
    ap.add_argument("--alpha", type=float, default=0.3, help="衰减随音高变化的指数")
    ap.add_argument("--release", type=float, default=10.0, help="音符结束后淡到-60dB的秒数")
    ap.add_argument("--strum2", type=float, default=0.025)
    ap.add_argument("--strum3", type=float, default=0.030)
    ap.add_argument("--no-strum", action="store_true")
    ap.add_argument("--eq", help="音色匹配 EQ 的 json（由 analysis/calibrate_eq.py 生成）")
    ap.add_argument("--body", choices=("modal", "legacy", "off"), default="modal",
                    help="箱体：modal=实测模态(默认) / legacy=旧硬编码 / off=不叠加")
    ap.add_argument("--drums", choices=("skip", "slap", "pluck"), default="skip",
                    help="鼓通道怎么处理：skip=不渲染(默认)，slap=渲染成拍击琴箱，pluck=当音高拨弦(旧行为，会产生大量杂音)")
    ap.add_argument("--channels", help="只渲染这些 MIDI 通道(0 起，逗号分隔)，如 0,2 = 吉他+人声")
    ap.add_argument("--no-dedupe", action="store_true", help="不合并同时刻同音高的重复音（旧行为）")
    ap.add_argument("--perc-gain", type=float, default=0.5, help="拍击音量(--drums slap 时)；与视频对比显示默认值可能偏大")
    ap.add_argument("--capo", type=int, default=0, help="变调夹品位（全曲固定），影响指法分配")
    ap.add_argument("--fold", action="store_true", help="把超出吉他音域的音按八度折回")
    ap.add_argument("--fingering", action="store_true",
                    help="折返 + 弦/品分配 + 不可弹和弦压薄，并按弦/品微调音色")
    ap.add_argument("--expr", action="store_true",
                    help="读 pitchwheel 弯音，并给长音自动加揉弦")
    ap.add_argument("--artic", action="store_true",
                    help="推测并渲染连音/滑音（自动启用 --fingering；MIDI 无此信息，属猜测）")
    ap.add_argument("--vib-cents", type=float, default=15.0, help="揉弦幅度(音分)")
    ap.add_argument("--vib-rate", type=float, default=5.5, help="揉弦频率(Hz)")
    ap.add_argument("--kcomp", action="store_true",
                    help="补偿两点平均在基频处的额外损耗（>=700Hz 受 g 上限补不满）；"
                         "会改变已标定的 rate0/alpha 语义，默认关，见 analysis/measure_ks_decay.py")
    a = ap.parse_args()

    import json
    import fingering as FG
    eq = json.load(open(a.eq)) if a.eq else None
    chans = {int(x) for x in a.channels.split(",")} if a.channels else None
    notes = read_notes(a.midi_in, a.speed, chans, drums=(a.drums == "pluck"))
    if not a.no_dedupe:
        n0 = len(notes)
        notes = dedupe_notes(notes)
        if len(notes) != n0:
            print(f"合并同时刻同音高的重复音：{n0 - len(notes)} 个")
    drum_events = read_drums(a.midi_in, a.speed) if a.drums == "slap" else None
    cs = channel_summary(a.midi_in)
    if len(cs) > 1:
        desc = "，".join(f"通道{c}{'(鼓)' if c == 9 else ''}:{n}音" for c, (n, lo, hi) in sorted(cs.items()))
        print(f"提示：这个 MIDI 含 {len(cs)} 个通道（{desc}），不是单件乐器的谱；"
              f"鼓处理方式={a.drums}，实际渲染 {len(notes)} 个音。可用 --channels 只选需要的声部。")

    fingers, out = None, None
    if a.fingering or a.artic:
        out, rep = FG.adapt(notes, fold=True, capo=a.capo)
        out.sort(key=lambda x: (x[0], x[1], x[2], x[3]))   # 必须与 sorted(notes) 同键，否则手指对不上
        if not a.no_dedupe:                                # 折返可能让两个音落到同一音高
            seen, keep_ = set(), []
            for x in out:
                key = (round(x[0], 3), x[2])
                if key in seen:
                    continue
                seen.add(key)
                keep_.append(x)
            if len(keep_) != len(out):
                print(f"折返后又出现 {len(out) - len(keep_)} 个同时刻同音高重复，已合并")
            out = keep_
        notes = [(s, d, n, v) for s, d, n, v, *_ in out]
        fingers = [(st, fr, sp) for *_, st, fr, sp, _ok in out]
        print(f"指法：{rep['groups']} 个和弦组，可弹 {rep['playable']}，"
              f"折返 {rep['folded']} 个音，压薄丢掉 {rep['dropped']} 个"
              + (f"，换把来不及 {rep['rushed']} 组" if rep["rushed"] else ""))
    elif a.fold:
        folded = 0
        new = []
        for s, d, n, v in notes:
            n2, sh = FG.fold_range(n)
            folded += 1 if sh else 0
            new.append((s, d, n2, v))
        notes = new if a.no_dedupe else dedupe_notes(new)
        print(f"音域折返：{folded} 个音")

    artic = None
    if a.artic:
        import articulation as AR
        artic, astat = AR.detect(out)
        print(f"技巧推测：连音 {astat['hammer']} 个、滑音 {astat['slide']} 个"
              f"（共 {astat['total']} 音；MIDI 不含此信息，是按弦品与时间反推的）")

    expr = None
    if a.expr:
        import expression as EX
        expr = EX.Expression(a.midi_in, a.speed, True, a.vib_rate, a.vib_cents)
        nb = len(expr.bend) - 1
        print(f"表情：弯音事件 {nb} 条，揉弦 {a.vib_rate} Hz / ±{a.vib_cents} 音分")

    body_modes = {"modal": BODY_MODES, "legacy": None, "off": None}[a.body]
    audio = render(notes, a.rate0, a.alpha, a.release,
                   strum=not a.no_strum, step2=a.strum2, step3=a.strum3, eq=eq,
                   body_modes=body_modes, body_on=a.body != "off", fingers=fingers,
                   expr=expr, artic=artic, drum_events=drum_events, perc_gain=a.perc_gain,
                   kcomp=a.kcomp)
    wavfile.write(a.wav_out, FS, (audio * 32767).astype(np.int16))
    print(f"→ {a.wav_out} ({len(audio) / FS:.1f} 秒)")
