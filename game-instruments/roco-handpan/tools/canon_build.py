# -*- coding: utf-8 -*-
"""从标准 MIDI 生成手碟九音谱，并可加上卡农的固定低音 + 内声部。

为什么需要这个工具
------------------
卡农原曲是 D 大调（有 F# C#），手碟九音是 C 大调的 7 个音级
（A2 E3 F3 G3 A3 B3 C4 D4 E4），**必须先移调**。
实测：138 个音里只有移 -2 半音（D→C）时，全部音才都落进九音；
其余移调量的超范围音一个都折叠不了。

第二个问题是音域。卡农旋律跨 E3–E5（两个八度），手碟只有
E3–E4 一个八度 + A2。所以必然折叠，而「就近折叠」会让旋律
在第 6 个音上翻高八度再掉回来（最大跳进 11 半音），听起来断掉。
这里用动态规划在「跳进」和「轮廓偏差」之间找总代价最小的走法
（最大跳进降到 10、>7 半音的跳从 14 处降到 8 处）。

第三个问题是「只有单旋律就不像卡农」。卡农的效果来自固定低音
（basso ostinato）持续 + 三声部叠加，加 `--harmony` 就按
I–V–vi–iii–IV–I–IV–V 每 2 拍补一个低音和一个内声部。

用法
----
    # 单旋律，自动移调 + DP 折叠
    python tools/canon_build.py ../_temp/canon/canon_mutopia.mid -o scores/canon_melody.score

    # 带卡农和声（推荐）
    python tools/canon_build.py ../_temp/canon/canon_mutopia.mid --harmony \
        -o scores/canon.score --title "卡农（三声部）"

    # 只看分析不出文件
    python tools/canon_build.py xxx.mid --dry-run
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from fit_check import HANDPAN, read_midi_events, fold_to_handpan  # noqa: E402
import score_format  # noqa: E402

NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def name_of(midi: int) -> str:
    return NAMES[midi % 12] + str(midi // 12 - 1)


def parse_name(txt: str) -> int:
    """'C4' -> 60。只认工具自己输出的格式。"""
    i = len(txt) - 1
    while i > 0 and (txt[i].isdigit() or txt[i] == "-"):
        i -= 1
    pitch, octave = txt[: i + 1], int(txt[i + 1:])
    return NAMES.index(pitch) + (octave + 1) * 12


# 卡农的固定和声进行，每 2 拍一个（I-V-vi-iii-IV-I-IV-V，C 大调）
CANON_KEYS = ["C", "G", "Am", "Em", "F", "C", "F", "G"]

# 和弦 = 根音 + 三音/五音（按「补音优先级」排，三音在前）。
# 不用写死音位——九音里哪些音位属于这个和弦由 chord_pool() 现算，
# 避免「候选只有两个、挑完才发现撞旋律」。
CHORD_TONES = {
    "C": ("C", ["E", "G"]),
    "G": ("G", ["B", "D"]),
    "Am": ("A", ["C", "E"]),
    "Em": ("E", ["G", "B"]),
    "F": ("F", ["A", "C"]),
}
PITCH_CLASS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

# 两个音同时响时，半音数越小越糊。>=3（三度以上）才算干净。
CLEAN_GAP = 3


def best_shift(notes: list[int]) -> tuple[int, int]:
    """枚举移调量，选超范围音最少的那个。"""
    best = (0, 10 ** 9)
    for k in range(-13, 4):
        bad = sum(1 for m in notes if fold_to_handpan(m + k) is None)
        if bad < best[1]:
            best = (k, bad)
            if bad == 0:
                break
    return best


def fold_dp(notes: list[int], contour_weight: float = 0.6) -> list[int]:
    """动态规划折叠：总跳进 + 轮廓偏差最小。

    手碟九音里只有 E（E3/E4）和 A（A2/A3）有两个八度可选，
    其余 C D F G B 都只有一个音位。所以这件事本质是「给 E 和 A
    挑八度」，暴力 DP 足够。
    """
    cands = []
    for m in notes:
        c = [a for a in HANDPAN if (a - m) % 12 == 0]
        cands.append(c or [fold_to_handpan(m) or HANDPAN[0]])

    INF = float("inf")
    prev = {c: 0.0 for c in cands[0]}
    layers = []

    for i in range(1, len(notes)):
        want = notes[i] - notes[i - 1]
        cur, back = {}, {}
        for c in cands[i]:
            best_v, best_p = INF, None
            for p, pv in prev.items():
                v = pv + abs(c - p) + contour_weight * abs((c - p) - want)
                if v < best_v:
                    best_v, best_p = v, p
            cur[c] = best_v
            back[c] = best_p
        layers.append(back)
        prev = cur

    last = min(prev, key=lambda c: prev[c])
    path = [last]
    for back in reversed(layers):
        last = back[last]
        path.append(last)
    path.reverse()
    return path


def chord_pool(chord: str) -> tuple[int, list[int], dict[int, int]]:
    """(根音音高类, 九音里落在该和弦上的音位, 补音优先级)。

    不写死音位表，是因为写死之后「候选只剩两个」会让选声部变成碰运气：
    挑完第一个才发现第二个和旋律差半音，已经没得换了。
    补音优先级按 CHORD_TONES 的顺序：三音先于五音，缺三音的和弦听起来就不像了。
    """
    root, tones = CHORD_TONES[chord]
    pcs = [PITCH_CLASS[t] for t in tones]
    rank = {pc: i for i, pc in enumerate(pcs)}
    pool = [m for m in sorted(HANDPAN) if m % 12 in rank or m % 12 == PITCH_CLASS[root]]
    return PITCH_CLASS[root], pool, rank


def min_gap(m: int, taken) -> int:
    """与同一时刻已确定的音之间的最小半音距离。"""
    return min((abs(m - t) for t in taken), default=99)


def voice_chord(chord: str, melody) -> list[int]:
    """按和弦给这一拍配 0–2 个和声音。

    三条规则，优先级从高到低：

    1. 低音尽量是根音、且在低音区。九音里 `C` 只有 C4 一个音位（没有 C3），
       所以 C 和弦的根音低音天生就在中音区，这是乐器限制，不是选择。
    2. 低音和旋律差半音/同度时**不硬敲**：先换同和弦的转位低音，
       实在没有才放弃这一拍的低音。`C 和弦 + 旋律 B3`（导音）那点半音摩擦
       在钢琴上是 Cmaj7 的味道，但手碟是两个金属盘子一起震，出来是一层嗡。
    3. 内声部只在和已有音隔开三度以上时才加，且优先补三音。宁缺勿撞——
       内声部本来只是填空，听不出它存在的理由，撞了就只剩脏。
    """
    root_pc, pool, rank = chord_pool(chord)
    roots = [m for m in pool if m % 12 == root_pc]
    taken = set(melody)
    out: list[int] = []

    # 低音区优先。E4 也是 Em 的根音，但拿它当低音等于把低音线整体抬一个八度，
    # 左手就没在弹了。
    low_roots = [m for m in roots if m <= 57] or roots
    bass = next((m for m in low_roots if min_gap(m, taken) >= 2), None)
    if bass is None:
        # 根音贴住旋律 → 换同和弦的低音区音位（转位），低音线别就这么断掉
        alt = [m for m in pool if m <= 57 and min_gap(m, taken) >= 2]
        bass = min(alt) if alt else None
    if bass is None:
        bass = next((m for m in roots if min_gap(m, taken) >= 2), None)
    if bass is not None:
        out.append(bass)
        taken.add(bass)

    # 低音占了根音，内声部就别重复根音；低音缺席或已是转位，内声部把根音补回来
    want_root = bass is None or bass % 12 != root_pc
    cands = [
        m for m in pool
        if m not in taken and (m % 12 == root_pc) == want_root
        and min_gap(m, taken) >= CLEAN_GAP
    ]
    if cands:
        out.append(min(cands, key=lambda m: (rank.get(m % 12, -1), -min_gap(m, taken), abs(m - 59))))

    return out


def build(notes: list[int], times: list[float], harmony: bool,
          beat_span: float = 2.0) -> list[tuple[float, int, float]]:
    """返回 [(拍位, 音高, 力度)]。"""
    out: list[tuple[float, int, float]] = []

    for t, m in zip(times, notes):
        out.append((t, m, 0.85))

    if not harmony:
        return out

    # 按 beat_span 切段，每段一个和弦。段网格铺满整条时间轴，而不是只铺
    # 「有旋律音的段」——原谱第 15–16 小节是 `d4 r r2 / r r`，旋律要停 8 拍，
    # 如果低音也跟着停，页面和音频里就出现一段长长的空白。固定低音本来就该
    # 独自走下去，那是卡农最好听的地方之一。
    n_slots = int(max(times, default=0.0) // beat_span) + 1
    slots: dict[int, list[int]] = {s: [] for s in range(n_slots)}
    for t, m in zip(times, notes):
        slots[int(t // beat_span)].append(m)

    for s in range(n_slots):
        start = s * beat_span
        chord = CANON_KEYS[s % len(CANON_KEYS)]
        voices = voice_chord(chord, slots[s])
        for i, m in enumerate(voices):
            out.append((start, m, 0.52 if i == 0 else 0.40))

    out.sort(key=lambda x: (x[0], -x[2]))
    return out


def stats(folded: list[int]) -> dict:
    leaps = [abs(b - a) for a, b in zip(folded, folded[1:])]
    return {
        "max_leap": max(leaps, default=0),
        "avg_leap": round(sum(leaps) / len(leaps), 2) if leaps else 0,
        "big_leaps": sum(1 for x in leaps if x > 7),
        "low": name_of(min(folded)),
        "high": name_of(max(folded)),
    }


def sourness(rows: list[tuple[float, int, float]]) -> dict:
    """数同一下击点里的二度摩擦。半音和大二度分开记——两者差一个数量级。"""
    groups: dict[float, list[int]] = {}
    for t, m, _v in rows:
        groups.setdefault(t, []).append(m)
    minor = major = chords = 0
    for pitches in groups.values():
        if len(pitches) < 2:
            continue
        chords += 1
        p = sorted(pitches)
        gap = min(b - a for a, b in zip(p, p[1:]))
        if gap == 1:
            minor += 1
        elif gap == 2:
            major += 1
    return {"chords": chords, "minor": minor, "major": major}


def main() -> int:
    ap = argparse.ArgumentParser(description="MIDI → 手碟九音谱（可加卡农和声）")
    ap.add_argument("midi", type=Path)
    ap.add_argument("-o", "--out", type=Path, default=None)
    ap.add_argument("--harmony", action="store_true", help="加固定低音 + 内声部")
    ap.add_argument("--shift", type=int, default=None, help="手动指定移调，省略则自动选")
    ap.add_argument("--beat-span", type=float, default=2.0, help="和声换和弦的拍数")
    ap.add_argument("--title", default=None)
    ap.add_argument("--bpm", type=float, default=68.0, help="写进 # bpm 的播放速度（拍位沿用 MIDI 的拍，变速已折进拍位）")
    ap.add_argument("--json", type=Path, default=None,
                    help="同时导出 toolbox 的 {title,beat,end,events} 格式")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    events, ppq = read_midi_events(args.midi)
    raw = [m for _, m in events]
    times = [t for t, _ in events]

    shift, bad = best_shift(raw)
    if args.shift is not None:
        shift = args.shift
    print(f"MIDI       : {args.midi.name}")
    print(f"音符       : {len(raw)} 个，原始音域 {name_of(min(raw))} – {name_of(max(raw))}")
    print(f"移调       : {shift:+d} 半音（超范围 {bad} 个）")

    moved = [m + shift for m in raw]
    direct = [fold_to_handpan(m) for m in moved]
    naive = [x if x else HANDPAN[0] for x in direct]
    folded = fold_dp(moved)

    s1, s2 = stats(naive), stats(folded)
    print(f"就近折叠   : 最大跳进 {s1['max_leap']}，>7 半音 {s1['big_leaps']} 处，{s1['low']}–{s1['high']}")
    print(f"DP 折叠    : 最大跳进 {s2['max_leap']}，>7 半音 {s2['big_leaps']} 处，{s2['low']}–{s2['high']}")

    rows = build(folded, times, args.harmony, args.beat_span)

    if args.harmony:
        onsets: dict[float, int] = {}
        for t, _, _ in rows:
            onsets[t] = onsets.get(t, 0) + 1
        chords = sum(1 for v in onsets.values() if v > 1)
        s = sourness(rows)
        print(f"和声       : {len(rows)} 个音，{len(onsets)} 个击打点，"
              f"其中 {chords} 组和弦（最多 {max(onsets.values())} 音）")
        print(f"同击点摩擦 : 小二度 {s['minor']} 组、大二度 {s['major']} 组"
              f"（共 {s['chords']} 组和弦）")

    if args.dry_run:
        print("\n前 24 个音 :", [name_of(m) for m in folded[:24]])
        return 0

    out = args.out or (HERE.parent / "scores" / (args.midi.stem + ".score"))
    title = args.title or args.midi.stem

    lines = [
        score_format.MAGIC,
        f"# bpm: {args.bpm:g}",
        f"# {title}",
        f"# 由 tools/canon_build.py 从 {args.midi.name} 生成",
        f"# 原曲 {name_of(min(raw))}–{name_of(max(raw))}，移 {shift:+d} 半音到手碟九音",
        f"# 折叠：DP（最大跳进 {s2['max_leap']}）" + ("；含固定低音 + 内声部" if args.harmony else "；单旋律"),
        "# 格式：<拍位> <音> [力度]",
        "",
    ]
    for t, m, v in rows:
        lines.append(f"{t:<6.2f} {name_of(m):<5} {v:.2f}")

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n已写入     : {out}  （{len(rows)} 行）")

    if args.json:
        # toolbox 的 handpan 页面用 {title, beat, end, events}，时间单位是秒，
        # beat 是「一拍几秒」= 60/bpm；谱里的拍位乘它就是秒。
        import json

        beat_sec = 60.0 / args.bpm
        events = [[round(t * beat_sec, 3), name_of(m), round(v, 2)] for t, m, v in rows]
        payload = {
            "title": title,
            "beat": round(beat_sec, 4),
            "end": round(max(e[0] for e in events) + 3.0, 2),
            "events": events,
        }
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"工具箱格式 : {args.json}  （{len(events)} 个事件，{args.bpm:g} BPM）")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
