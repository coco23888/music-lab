"""吉他指法适配：音域折返 + 弦/品分配 + 不可弹和弦压薄。

为什么需要
----------
合成本身不挑谱，钢琴 MIDI 丢进去照样出声，但会得到"吉他弹不出来"的结果：

  1. 音域 —— 标准调弦 E2–E6（MIDI 40–88），并且 E6 只在 1 弦 19 品才到。
     钢琴谱常有 C1 或 C7，直接合成是"不存在的音"。
  2. 复音 —— 6 根弦上限 6 个音，实际左手 4 个音就要跨品了；
     乐队谱钢琴轨常见 8–10 个音同时响。
  3. 把位 —— 就算音数够，一个和弦也得在"同一只手按得到"的品数跨度内（约 5 品）。

与手碟的 autofit 不同，吉他**不需要挑调、不需要折叠到 9 个键**：
6 弦 × 20 品覆盖 40–88 的全部半音，"没有黑键"这个问题在这里不存在。
硬套手碟那套只会把好好的音白挪八度，把旋律线搬塌。这里只做三件吉他专属的事。

用法
----
    python fingering.py 输入.mid --report          # 只诊断，不写文件
    python fingering.py 输入.mid -o fixed.mid      # 折返 + 压薄后写出，再交给 synth_v2.py
    python fingering.py 输入.mid --report --no-fold --max-span 5

被 synth_v2.py 作为库调用：`adapt(notes)` → (新 notes, 每个音的弦/品/trace)。
"""
from __future__ import annotations

import argparse
import itertools
import math

TUNING = (40, 45, 50, 55, 59, 64)        # E2 A2 D3 G3 B3 E4
MAX_FRET = 19
N_STRINGS = 6

GROUP_TOL = 0.05        # 起音相隔小于此视为同一个和弦/扫弦（按组首累加，不链式）
SPAN_MAX = 5            # 一只手能按的品数跨度
MAX_FINGERS = 4         # 左手按弦手指数（拇指不参与）
OPEN_BONUS = -2.0       # 空弦的代价减免（空弦更好听、更响、能持续振动）
SPAN_W = 10.0           # 跨度代价（主导项）
FRET_W = 0.4            # 越高把位越贵（越细、越难）
JUMP_W = 1.5            # 与上一个和弦的把位跳进

# 左手移动的时间模型（秒）——这是"合不合理"的硬约束。
# 校准依据：120 BPM 的 16 分音符是 125 ms，职业吉他手在这个时值内可换 3–5 品；
# 同把位换手型 30–60 ms 就够。所以取 0.06 s 起步、每品 12 ms：
#   2 品 → 84 ms，5 品 → 120 ms（刚好一个 16 分），12 品 → 204 ms。
# 有了它才能判"30 ms 内从 2 品跳到 12 品"这种事。
MOVE_BASE = 0.06
MOVE_PER_FRET = 0.012
RUSH_W = 40.0           # 时间不够的惩罚（远大于跨度代价，宁可换手型也别抢拍）
MUTE_W = 8.0            # 同一根弦上前后音重叠，得闷弦
MUTE_OVERLAP = 0.03     # 重叠超过此才认为需要处理


def tuning(capo=0):
    """变调夹夹在第 capo 品 → 每根空弦的实际音高整体上移。"""
    return tuple(t + capo for t in TUNING)


def note_range(capo=0):
    """可发声的音域。上限**不随 capo 上移**：指板最高音始终是 1 弦 MAX_FRET 品（绝对品），
    夹到第 N 品只是把下限抬高 N 个半音、把能用的品数减掉 N。
    写成 t[-1]+MAX_FRET 会让 capo 越高越"凭空多出高音"（capo 5 就能按出绝对 24 品）。"""
    return TUNING[0] + capo, TUNING[-1] + MAX_FRET


def _playable(n, tun=None, capo=None):
    """该音高在所有弦上能按出的 (弦, 品) 列表。品号是"相对变调夹"的。

    约束是**绝对品** capo+f <= MAX_FRET —— 相对 19 品在 capo 5 时是绝对 24 品，琴上没有这一格。
    capo 缺省从 tun 反推（tun 已经是抬过的空弦音），所以老调用点不用改。"""
    tun = tun or TUNING
    if capo is None:
        capo = tun[0] - TUNING[0]
    return [(i, n - o) for i, o in enumerate(tun) if 0 <= n - o <= MAX_FRET - capo]


def fold_range(note: int, capo=0) -> tuple[int, int]:
    """把超出吉他音域的音按八度折回。返回 (新音高, 移动的八度数)。"""
    lo, hi = note_range(capo)
    shift = 0
    while note + shift * 12 > hi:
        shift -= 1
    while note + shift * 12 < lo:
        shift += 1
    return note + shift * 12, shift


def group_chords(notes):
    """按起音时间分组：一个和弦 = 一次扫弦/同时拨响的一组音。

    不用"时值重叠"分组——吉他音会自然延音，两个音相差两秒也可能重叠，
    那样整首曲子会并成一组。判"同一只手按的"看的是起音是否几乎同时。
    """
    ns = sorted(notes, key=lambda x: (x[0], x[2]))
    groups, cur, anchor = [], [], None
    for k, (s, _d, _n, _v) in enumerate(ns):
        if cur and s - anchor > GROUP_TOL:
            groups.append(cur)
            cur, anchor = [], None
        if anchor is None:
            anchor = s
        cur.append(k)
    if cur:
        groups.append(cur)
    return ns, groups


def _n_fingers(frets):
    """按这个和弦需要几根手指。空弦不占手指，同一品上的多根弦可由一指横按。"""
    return len({f for f in frets if f > 0})


def _move_need(center_a, center_b):
    """左手从 a 把位挪到 b 把位至少需要多少秒。"""
    if center_a is None or center_b is None:
        return 0.0
    return MOVE_BASE + MOVE_PER_FRET * abs(center_a - center_b)


def _best_shape(notes, idx, prev_frets, tun=None, dt=None, prev_center=None):
    """一个组内的最优弦分配。返回 (cost, [(弦, 品), ...]) 或 None。

    代价里除了"按得舒不舒服"，还加了三条**物理上做不到就重罚**的项：
      - 手指数超过 4（不同品位各要一根手指）
      - 跨度超过 5 品
      - 离上一个和弦的时间 dt 不够走到位（换把要时间）
    """
    tun = tun or TUNING
    cand = []
    for k in idx:
        opts = _playable(notes[k][2], tun)
        if not opts:
            return None
        cand.append(opts)

    best = None

    def dfs(i, used, chosen, cost):
        nonlocal best
        if best is not None and cost >= best[0]:
            return
        if i == len(idx):
            frets = [c[1] for c in chosen]
            span = max(frets) - min(frets)
            if _n_fingers(frets) > MAX_FINGERS:
                return                      # 手指不够，直接不可能
            center = float(sorted(frets)[len(frets) // 2])
            rush = 0.0
            if dt is not None:
                rush = max(0.0, _move_need(prev_center, center) - dt)
            total = (cost + SPAN_W * max(0, span - 4)
                     + (0 if span <= SPAN_MAX else 60) + RUSH_W * rush)
            if best is None or total < best[0]:
                best = (total, list(chosen), rush)
            return
        for st, fr in cand[i]:
            if st in used:
                continue
            c = cost + FRET_W * fr + (OPEN_BONUS if fr == 0 else 0.0)
            if prev_frets[st] is not None:
                c += JUMP_W * abs(fr - prev_frets[st]) / 12.0
            used.add(st)
            chosen.append((st, fr))
            dfs(i + 1, used, chosen, c)
            chosen.pop()
            used.discard(st)

    dfs(0, set(), [], 0.0)
    return best


def _drop_one(grp, keep):
    """压薄：去掉一个音。先保最低音（贝斯）与最高音（旋律），中间声部里力度最小的先走。"""
    by_pitch = sorted(keep, key=lambda i: grp[i][2])
    hi, lo = by_pitch[-1], by_pitch[0]
    cand = [k for k in keep if k not in (lo, hi)] or keep
    return min(cand, key=lambda k: (grp[k][3], -abs(grp[k][2] - 60)))


def adapt(notes, fold=True, max_poly=N_STRINGS, max_span=SPAN_MAX, simplify=True, capo=0):
    """把任意 MIDI 音符表改造成"吉他弹得出来"的。

    notes: [(起始秒, 时长秒, 音高, 力度)]
    返回 (notes_out, info)，info 里每组带 string/fret/span/dropped，供渲染时改音色。

    capo: 变调夹品位。0 = 标准调弦。它同时抬高音域下限与所有空弦音，
          品号仍是"相对变调夹"的（谱上写 0 就是变调夹那一格）。
    """
    tun = tuning(capo)
    report = {"folded": 0, "dropped": 0, "groups": 0, "playable": 0, "span_hist": {},
              "rushed": 0, "muted": 0, "finger_hist": {}, "rushed_detail": [],
              "capo": capo, "fastest": None}
    src, groups = group_chords(notes)
    out = []
    prev_frets = [None] * N_STRINGS
    prev_center, prev_t = None, None
    last_end = [-1e9] * N_STRINGS

    for idx in groups:
        grp = []
        for k in idx:
            s, d, n, v = src[k]
            if fold:
                n2, sh = fold_range(n, capo)
                report["folded"] += 1 if sh else 0
                n = n2
            grp.append([s, d, n, v])

        t0 = min(g[0] for g in grp)
        dt = None if prev_t is None else max(0.0, t0 - prev_t)
        keep = list(range(len(grp)))
        while True:
            if len(keep) > max_poly:
                # 压薄与"跨度收窄"走同一个规则：保最低音与最高音，中间声部里力度小的先走。
                # 旧写法是 min(keep, key=(力度, -abs(音高-60)))，等力度时先丢离中央 C 最远的，
                # 也就是贝斯和旋律——8 音和弦压到 6 音，被丢的恰好是这两头。
                keep.remove(_drop_one(grp, keep))
                report["dropped"] += 1
                continue
            best = _best_shape(grp, keep, prev_frets, tun, dt, prev_center)
            if best is None:
                break
            frets = [c[1] for c in best[1]]
            span = max(frets) - min(frets)
            if span <= max_span or not simplify or len(keep) <= 2:
                break
            keep.remove(_drop_one(grp, keep))
            report["dropped"] += 1

        if not keep:
            continue
        best = _best_shape(grp, keep, prev_frets, tun, dt, prev_center)
        shape = best[1] if best else None
        frets = [c[1] for c in shape] if shape else []
        span = (max(frets) - min(frets)) if frets else 0
        ok = shape is not None and span <= max_span
        report["groups"] += 1
        report["playable"] += 1 if ok else 0
        report["span_hist"][span] = report["span_hist"].get(span, 0) + 1

        if shape:
            nf = _n_fingers(frets)
            report["finger_hist"][nf] = report["finger_hist"].get(nf, 0) + 1
            center = float(sorted(frets)[len(frets) // 2])
            need = _move_need(prev_center, center)
            if dt is not None and need > dt:
                report["rushed"] += 1
                if len(report["rushed_detail"]) < 5:
                    report["rushed_detail"].append(
                        (round(t0, 2), round(dt, 3), round(need, 3),
                         None if prev_center is None else round(prev_center, 1), center))
            if dt and report["fastest"] is None:
                report["fastest"] = (round(dt, 3), round(need, 3))
            for j, (st, fr) in enumerate(shape):
                s, d, n, v = grp[keep[j]]
                if last_end[st] > s + MUTE_OVERLAP:
                    report["muted"] += 1
                last_end[st] = max(last_end[st], s + d)
            for st, fr in shape:
                prev_frets[st] = fr
            prev_center = center
        prev_t = t0

        for j, i in enumerate(keep):
            s, d, n, v = grp[i]
            st, fr = (shape[j] if shape else (0, 0))
            out.append((s, d, n, v, st, fr, span, ok))

    return out, report


def _fmt_midi(n):
    names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    return f"{names[n % 12]}{n // 12 - 1}"


def main():
    import mido

    ap = argparse.ArgumentParser(description="吉他指法适配：音域折返 + 弦/品分配 + 压薄")
    ap.add_argument("midi_in")
    ap.add_argument("-o", "--out", help="输出 MIDI（折返+压薄后的音符，音色/时值不变）")
    ap.add_argument("--report", action="store_true", help="打印诊断")
    ap.add_argument("--no-fold", action="store_true", help="不做音域折返，只诊断")
    ap.add_argument("--no-simplify", action="store_true", help="不压薄，超范围也照留")
    ap.add_argument("--max-poly", type=int, default=N_STRINGS)
    ap.add_argument("--max-span", type=int, default=SPAN_MAX)
    ap.add_argument("--capo", type=int, default=0, help="变调夹品位（谱上写 Capo 3 就传 3）")
    a = ap.parse_args()

    notes, t = [], 0.0
    for msg in mido.MidiFile(a.midi_in):
        t += msg.time
        if msg.type in ("note_on", "note_off") and msg.channel == 9:
            continue                      # 第 10 通道是鼓位，不是音高（否则鼓会被当作超出音域的音）
        if msg.type == "note_on" and msg.velocity > 0:
            notes.append((t, 0.0, msg.note, msg.velocity))
        elif msg.type in ("note_off", "note_on") and notes:
            # 按"最近的未闭合同音高"配对
            for i in range(len(notes) - 1, -1, -1):
                s, d, n, v = notes[i]
                if n == msg.note and d == 0.0:
                    notes[i] = (s, t - s, n, v)
                    break
    notes.sort()
    out, rep = adapt(notes, fold=not a.no_fold, max_poly=a.max_poly,
                     max_span=a.max_span, simplify=not a.no_simplify, capo=a.capo)

    if a.report:
        ps = [n for *_, n, _v in notes]
        print(f"输入 {len(notes)} 个音，音域 {_fmt_midi(min(ps))}({min(ps)}) – {_fmt_midi(max(ps))}({max(ps)})")
        lo, hi = note_range(a.capo)
        over = sum(1 for x in ps if x < lo or x > hi)
        print(f"  超出吉他音域 {_fmt_midi(lo)}–{_fmt_midi(hi)}"
              f"（变调夹 {a.capo} 品）：{over} 个（{over / len(ps):.1%}）")
        print(f"  折返 {rep['folded']} 个音")
        print(f"  和弦组 {rep['groups']}，把位可弹 {rep['playable']}（{rep['playable'] / max(rep['groups'], 1):.1%}）")
        print(f"  压薄丢掉 {rep['dropped']} 个音 → 输出 {len(out)} 个")
        print("  把位跨度分布：", dict(sorted(rep["span_hist"].items())))
        print("  手指数分布（4 指为上限）：", dict(sorted(rep["finger_hist"].items())))
        r = rep["rushed"]
        print(f"  换把来不及 {r} 组（{r / max(rep['groups'], 1):.1%}）："
              f"上一个和弦到这个和弦的时间 < 左手移动时间")
        for t0, dt, need, c0, c1 in rep["rushed_detail"]:
            print(f"    {t0:6.2f}s 只有 {dt * 1000:4.0f} ms，需要 {need * 1000:4.0f} ms"
                  f"（把位 {c0} → {c1}）")
        if rep["fastest"]:
            print(f"  最紧的一处：{rep['fastest'][0] * 1000:.0f} ms / 需要 {rep['fastest'][1] * 1000:.0f} ms")
        print(f"  同弦上前后音重叠、需要闷弦：{rep['muted']} 处")
        bad = [(n, fr, sp) for *_x, st, fr, sp, ok in out for n in [_x[2]] if not ok]
        if bad:
            print(f"  仍有 {len(bad)} 个音在不理想把位（跨度 {max(b[2] for b in bad)}）")

    if a.out:
        # 写出：只改音高（折返）与删掉被压薄的音，保留原时值/力度
        kept = {}
        for s, d, n, v, st, fr, sp, ok in out:
            kept.setdefault((round(s, 6), round(d, 6)), []).append(n)
        tpb, bpm = 480, 120
        ev = []
        tsec = 0.0
        for (s, d), ns in sorted(kept.items()):
            for n in ns:
                ev.append((s, True, n))
                ev.append((s + d, False, n))
        ev.sort(key=lambda e: (e[0], e[1]))
        bytes_ = bytearray()
        last = 0.0
        tempo = 500000
        us = lambda x: max(0, int(round(x * tpb * 1_000_000 / tempo)))
        for t0, on, n in ev:
            tick = us(t0)
            dtb = tick - last
            last = tick
            vlq = bytearray([dtb & 0x7F])
            dtb >>= 7
            while dtb:
                vlq.insert(0, 0x80 | (dtb & 0x7F))
                dtb >>= 7
            bytes_ += vlq + bytes([0x90 if on else 0x80, n, 100 if on else 0])
        open(a.out, "wb").write(
            b"MThd" + (6).to_bytes(4, "big") + (0).to_bytes(2, "big")
            + (1).to_bytes(2, "big") + tpb.to_bytes(2, "big")
            + b"MTrk" + len(bytes_).to_bytes(4, "big") + bytes_
        )
        print(f"→ {a.out}（{len(out)} 个音）")


if __name__ == "__main__":
    main()
