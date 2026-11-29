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
LOW, HIGH = TUNING[0], TUNING[-1] + MAX_FRET     # 40 (E2) – 83 (B5)

GROUP_TOL = 0.05        # 起音相隔小于此视为同一个和弦/扫弦（按组首累加，不链式）
SPAN_MAX = 5            # 一只手能按的品数跨度
OPEN_BONUS = -2.0       # 空弦的代价减免（空弦更好听、更响、能持续振动）
SPAN_W = 10.0           # 跨度代价（主导项）
FRET_W = 0.4            # 越高把位越贵（越细、越难）
JUMP_W = 1.5            # 与上一个和弦的把位跳进


def _playable(n):
    """该音高在所有弦上能按出的 (弦, 品) 列表。"""
    return [(i, n - o) for i, o in enumerate(TUNING) if 0 <= n - o <= MAX_FRET]


def fold_range(note: int) -> tuple[int, int]:
    """把超出吉他音域的音按八度折回。返回 (新音高, 移动的八度数)。"""
    shift = 0
    while note + shift * 12 > HIGH:
        shift -= 1
    while note + shift * 12 < LOW:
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


def _best_shape(notes, idx, prev_frets):
    """一个组内的最优弦分配。返回 (cost, [(弦, 品), ...]) 或 None。"""
    cand = []
    for k in idx:
        opts = _playable(notes[k][2])
        if not opts:
            return None
        cand.append(opts)

    best = None
    # 逐音 DFS，天然去重（同一根弦不能给两个音），超过 6 音直接放弃
    def dfs(i, used, chosen, cost):
        nonlocal best
        if best is not None and cost >= best[0]:
            return
        if i == len(idx):
            frets = [c[1] for c in chosen]
            span = max(frets) - min(frets)
            total = cost + SPAN_W * max(0, span - 4) + (0 if span <= SPAN_MAX else 60)
            if best is None or total < best[0]:
                best = (total, list(chosen))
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


def adapt(notes, fold=True, max_poly=N_STRINGS, max_span=SPAN_MAX, simplify=True):
    """把任意 MIDI 音符表改造成"吉他弹得出来"的。

    notes: [(起始秒, 时长秒, 音高, 力度)]
    返回 (notes_out, info)，info 里每组带 string/fret/span/dropped，供渲染时改音色。
    """
    report = {"folded": 0, "dropped": 0, "groups": 0, "playable": 0, "span_hist": {}}
    src, groups = group_chords(notes)
    out = []
    prev_frets = [None] * N_STRINGS

    for idx in groups:
        grp = []
        for k in idx:
            s, d, n, v = src[k]
            if fold:
                n2, sh = fold_range(n)
                report["folded"] += 1 if sh else 0
                n = n2
            grp.append([s, d, n, v])

        # 先按力度取够数的，再按同一时刻的声部关系压薄
        keep = list(range(len(grp)))
        while True:
            if len(keep) > max_poly:
                worst = min(keep, key=lambda i: (grp[i][3], -abs(grp[i][2] - 60)))
                keep.remove(worst)
                report["dropped"] += 1
                continue
            best = _best_shape(grp, keep, prev_frets)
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
        best = _best_shape(grp, keep, prev_frets)
        shape = best[1] if best else None
        frets = [c[1] for c in shape] if shape else []
        span = (max(frets) - min(frets)) if frets else 0
        ok = shape is not None and span <= max_span
        report["groups"] += 1
        report["playable"] += 1 if ok else 0
        report["span_hist"][span] = report["span_hist"].get(span, 0) + 1
        if shape:
            for st, fr in shape:
                prev_frets[st] = fr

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
    a = ap.parse_args()

    notes, t = [], 0.0
    for msg in mido.MidiFile(a.midi_in):
        t += msg.time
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
                     max_span=a.max_span, simplify=not a.no_simplify)

    if a.report:
        ps = [n for *_, n, _v in notes]
        print(f"输入 {len(notes)} 个音，音域 {_fmt_midi(min(ps))}({min(ps)}) – {_fmt_midi(max(ps))}({max(ps)})")
        over = sum(1 for x in ps if x < LOW or x > HIGH)
        print(f"  超出吉他音域 {LOW}–{HIGH}：{over} 个（{over / len(ps):.1%}）")
        print(f"  折返 {rep['folded']} 个音")
        print(f"  和弦组 {rep['groups']}，把位可弹 {rep['playable']}（{rep['playable'] / max(rep['groups'], 1):.1%}）")
        print(f"  压薄丢掉 {rep['dropped']} 个音 → 输出 {len(out)} 个")
        print("  把位跨度分布：", dict(sorted(rep["span_hist"].items())))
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
