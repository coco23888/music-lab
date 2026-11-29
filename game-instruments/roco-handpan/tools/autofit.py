# -*- coding: utf-8 -*-
"""任意 MIDI → 手碟九音谱：自动挑调 + 和弦感知折叠 + 可选的声部简化。

三步
----
1. **挑调**：九音是 C 大调音阶的子集（无升降号）。把整曲移到 C 大调 / A 小调，
   变化音就归零——这才是「不跑调」的前提，折叠算法本身救不了黑键。
2. **分组**：同一时刻（30 ms 内）的音视为一个和弦，整组一起折叠。
3. **分配八度**：九音里只有 E（E3/E4）和 A（A2/A3）各有两个音位，其余 C D F G B
   只有一个。所以「折叠」本质是给 E 和 A 挑八度，逐组做 DP：
   组内罚撞音和二度，组间罚大跳。

顺带提供声部简化（`--simplify`），把和弦压薄到能两只手轻松按下：
    full    原样（3 音和弦照留）
    duet    只留每组的最高音 + 最低音（旋律 + 低音）
    melody  只留最高音（旋律骨架）

用法
----
    python tools/autofit.py in.mid -o out.score
    python tools/autofit.py in.mid --simplify melody --dry-run
    python tools/autofit.py in.mid --force-shift -2
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter, namedtuple
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from fit_check import HANDPAN  # noqa: E402
import score_format  # noqa: E402

Note = namedtuple("Note", "at midi dur vel")

PITCH_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
NATURAL_PCS = frozenset({0, 2, 4, 5, 7, 9, 11})     # C 大调音级
SAME_MOMENT = 0.03                                   # 同一和弦的时间容差（秒）


def _new_moment(at: float, anchor: float | None, tolerance: float = SAME_MOMENT) -> bool:
    """是否开新组。按微秒取整再比，避免 Python/JS 的浮点秒在恰好 30 ms 处一边进组一边不进。
    与 web/fit.js 的 newMoment 同一公式。"""
    return anchor is None or round_half_up((at - anchor) * 1e6) > round_half_up(tolerance * 1e6)


def round_half_up(x: float) -> int:
    import math
    return math.floor(x + 0.5)


def _q(x: float) -> float:
    """代价量化到 1e-9：两种语言浮点加法顺序不同会差 1 ulp，平手时会挑出不同排布。与 fit.js 的 q 一致。"""
    import math
    return math.floor(x * 1e9 + 0.5) / 1e9

COST_CLASH = 1000.0     # 两个音挤到同一个键
COST_MINOR_2ND = 80.0   # 小二度，最刺耳
COST_MAJOR_2ND = 40.0   # 大二度
LEAP_WEIGHT = 0.6       # 组间跳进的权重（越小越不在乎旋律起伏）
COST_OCTAVE_DEV = 20.0  # 擅自挪一个八度的代价
MAX_OPTIONS = 64        # 单个和弦最多保留多少种排布（与 web/fit.js 必须一致）

# 为什么要有 COST_OCTAVE_DEV：E 和 A 在九音里各有两个八度，单音永远「有得选」。
# 只按组间跳进做 DP，整体会被往中间音区拉平——本来好好的小星星 E4 会被挪成 E3，
# 旋律线整个塌下来。所以偏离原音高要收钱，但要比小二度（80）便宜一个量级：
# 「为躲半音而翻八度」仍然划算，单纯想减少跳进则不划算。


def pitch_name(midi: int) -> str:
    return f"{PITCH_NAMES[midi % 12]}{midi // 12 - 1}"


def is_natural(midi: int) -> bool:
    return midi % 12 in NATURAL_PCS


# ---------------------------------------------------------------- 读取 MIDI

def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    value = 0
    while True:
        byte = buf[pos]
        pos += 1
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, pos


DRUM_CHANNEL = 9   # GM 打击乐通道（MIDI 第 10 通道，0 起算为 9）


def read_midi(path: Path, skip_channels: frozenset[int] = frozenset({DRUM_CHANNEL})
              ) -> tuple[list[Note], float, int]:
    """返回 (音列表, 参考 BPM, 每拍 tick)。

    · 时间用**完整 tempo 图**换算成秒（所有轨的 set_tempo 合并，按 tick 分段累加）；
      参考 BPM = tick 0 处生效的速度（没有就 120），只用于把秒写成拍位。
    · 默认跳过打击乐通道（skip_channels，传空集合可保留）。
    · note-on/off 按 (通道, 音高) 配对；轨道结束仍未关的音在轨道末尾补关。
    · SMPTE 时间格式、format 2、division=0：明确报错，不做错误转换；tempo=0 的事件忽略。
    · 文件截断/越界统一报 `MidiError`（ValueError 子类，批处理可捕获，CLI 转成退出信息）。
    """
    try:
        return _read_midi(path, skip_channels)
    except MidiError:
        raise
    except (IndexError, ValueError, ZeroDivisionError) as exc:
        raise MidiError(f"{path.name} MIDI 结构损坏：{type(exc).__name__}") from exc


class MidiError(ValueError):
    """MIDI 无法可靠解析（截断、SMPTE、format 2 等）。"""


def _read_midi(path: Path, skip_channels) -> tuple[list[Note], float, int]:
    buf = path.read_bytes()
    if buf[:4] != b"MThd":
        raise MidiError(f"{path.name} 不是标准 MIDI")

    header_len = int.from_bytes(buf[4:8], "big")
    fmt = int.from_bytes(buf[8:10], "big")
    track_count = int.from_bytes(buf[10:12], "big")
    division = int.from_bytes(buf[12:14], "big")
    if division & 0x8000:
        raise MidiError(f"{path.name} 使用 SMPTE 时间格式，暂不支持")
    if fmt == 2:
        raise MidiError(f"{path.name} 是 format 2（各轨独立时间线），暂不支持")
    if division == 0:
        raise MidiError(f"{path.name} division 为 0，无法换算时间")
    ppq = division

    raw: list[tuple[int, int, int, int]] = []        # (起始 tick, midi, 时长 tick, 力度)
    tempos: list[tuple[int, int]] = []               # (tick, 每拍微秒)
    cursor = 8 + header_len

    for _ in range(track_count):
        if buf[cursor:cursor + 4] != b"MTrk":
            break
        track_len = int.from_bytes(buf[cursor + 4:cursor + 8], "big")
        pos = cursor + 8
        track_end = pos + track_len
        if track_end > len(buf):
            raise MidiError(f"{path.name} 轨道长度超出文件（文件被截断）")
        tick = 0
        status = 0
        pending: dict[tuple[int, int], list[tuple[int, int]]] = {}

        while pos < track_end:
            delta, pos = _read_varint(buf, pos)
            tick += delta
            if pos >= track_end:
                break
            byte = buf[pos]

            if byte == 0xFF:                          # meta
                pos += 1
                kind = buf[pos]
                pos += 1
                size, pos = _read_varint(buf, pos)
                if kind == 0x51 and size == 3:
                    us = int.from_bytes(buf[pos:pos + 3], "big")
                    if us > 0:                        # 0 µs 的 tempo 无意义，忽略
                        tempos.append((tick, us))
                pos += size
                continue

            if byte in (0xF0, 0xF7):                  # sysex
                pos += 1
                size, pos = _read_varint(buf, pos)
                pos += size
                continue

            if byte & 0x80:
                status = byte
                pos += 1
            if not status & 0x80:
                raise MidiError(f"{path.name} 缺少状态字节")

            kind = status & 0xF0
            channel = status & 0x0F
            note_no = buf[pos]
            velocity = buf[pos + 1] if kind not in (0xC0, 0xD0) else 0
            pos += 1 if kind in (0xC0, 0xD0) else 2
            if kind not in (0x80, 0x90) or channel in skip_channels:
                continue

            key = (channel, note_no)
            if kind == 0x90 and velocity > 0:
                pending.setdefault(key, []).append((tick, velocity))
            elif pending.get(key):                    # note-off 或 vel0；孤立的 off 直接忽略
                start, vel = pending[key].pop(0)
                raw.append((start, note_no, max(1, tick - start), vel))

        for (_, note_no), opened in pending.items():  # 轨道结束仍未关：补关
            for start, vel in opened:
                raw.append((start, note_no, max(1, tick - start), vel))
        cursor = track_end

    tempos.sort()
    if not tempos or tempos[0][0] > 0:
        tempos.insert(0, (0, 500_000))
    # 同 tick 多个 tempo 取最后一个
    dedup: dict[int, int] = {}
    for at, us in tempos:
        dedup[at] = us
    segments: list[tuple[int, float, int]] = []      # (起始 tick, 起始秒, µs/拍)
    seconds = 0.0
    prev_tick, prev_us = 0, None
    for at, us in sorted(dedup.items()):
        if prev_us is not None:
            seconds += (at - prev_tick) * prev_us / 1e6 / ppq
        segments.append((at, seconds, us))
        prev_tick, prev_us = at, us

    import bisect
    starts = [seg[0] for seg in segments]

    def to_seconds(t: int) -> float:
        at, base, us = segments[bisect.bisect_right(starts, t) - 1]
        return base + (t - at) * us / 1e6 / ppq

    bpm = 60_000_000 / segments[0][2]
    notes = [Note(to_seconds(at), midi, max(0.05, to_seconds(at + dur) - to_seconds(at)), vel / 127.0)
             for at, midi, dur, vel in raw]
    notes.sort()
    return notes, bpm, ppq


# ---------------------------------------------------------------- 挑调

def choose_transpose(pitches: list[int]) -> tuple[int, int]:
    """枚举移调量，选变化音最少的；平手时选移动更小的。"""
    best_shift, best_cost = 0, float("inf")
    for shift in range(-13, 4):
        off_key = sum(1 for m in pitches if not is_natural(m + shift))
        cost = off_key * 10 + abs(shift) * 0.05
        if cost < best_cost - 1e-9:
            best_shift, best_cost = shift, cost
    return best_shift, sum(1 for m in pitches if not is_natural(m + best_shift))


# ---------------------------------------------------------------- 分组

def cluster_notes(notes: list[Note], tolerance: float = SAME_MOMENT) -> list[list[Note]]:
    """与 cluster_onsets 同一分组口径，但保留原音符；组内同音高只留力度最大的一个（升序）。"""
    clusters: list[list[Note]] = []
    anchor = None
    for note in notes:
        if _new_moment(note.at, anchor, tolerance):
            clusters.append([])
            anchor = note.at
        clusters[-1].append(note)
    out = []
    for group in clusters:
        seen: dict[int, Note] = {}
        for note in group:
            # 同组同音高只留一个：力度最大的那个（平手留先出现的），与 web/fit.js 同一规则。
            # 以前留「排序后第一个」，两边排序键不同（Python 还比时值），会留下不同力度。
            if note.midi not in seen or note.vel > seen[note.midi].vel:
                seen[note.midi] = note
        out.append([seen[m] for m in sorted(seen)])
    return out


def thin_groups(groups: list[list[int]], mode: str) -> list[list[int]]:
    """在**折叠之前**按原音高压薄（melody 留原始最高音，duet 留原始最高+最低）。

    注意：这只是「最高声部」近似，不等于真正的旋律提取。
    """
    if mode == "full":
        return groups
    if mode == "melody":
        return [[max(g)] for g in groups]
    return [sorted({min(g), max(g)}) for g in groups]


def cluster_onsets(notes: list[Note], tolerance: float = SAME_MOMENT) -> list[list[int]]:
    """把同一时刻的音并成一组（组内音高升序，去重）。

    组内去重是**必须**的：手碟一个键一个音，同一个键在一个时刻只能敲一次。
    MIDI 里同一个音常常出现两三次（多轨叠同一旋律、导出器重复写入、
    30 ms 内的快速重击），那不是「撞音」，是同一个键被写了多遍。
    不去重的话后果很脏：
      · 撞音数虚高（822 首成品里 9035 组，全是这类重复）；
      · 重复音会让 `measure()` 的最小间距变成 0，把本来存在的二度**掩盖**掉，
        原始谱二度因此少算 9%（16111 → 17567）。
    """
    clusters: list[list[int]] = []
    anchor = None
    for note in notes:
        if _new_moment(note.at, anchor, tolerance):
            clusters.append([])
            anchor = note.at
        clusters[-1].append(note.midi)
    return [sorted(set(group)) for group in clusters]


# ---------------------------------------------------------------- 八度分配

def key_options(midi: int) -> list[int]:
    """一个音在九音上的可落键位。

    自然音级直接给出全部同名音位（只有 E、A 有两个）。
    变化音（移调后仍未归零，比如中途转调）给最近的 4 个键当退路，
    由 DP 按「整组合计最不刺耳」去挑——按最近半音硬落，F# 会撞 F 和 G 之间的二度。
    """
    same = [key for key in HANDPAN if (key - midi) % 12 == 0]
    if same:
        return same
    return sorted(HANDPAN, key=lambda key: abs(key - midi))[:4]


def voicing_cost(voicing: tuple[int, ...]) -> float:
    """一个和弦排布有多刺耳：撞音 > 小二度 > 大二度，三度以上不计。

    撞音只按「同一对相邻键」数一次，与 web/fit.js 的 voicingCost 对齐。
    （旧版在循环外还有一次 len(set) 检查，同一处撞音会被罚 2000，比 JS 重一倍。）
    """
    if len(voicing) < 2:
        return 0.0
    ordered = sorted(voicing)
    cost = 0.0
    for low, high in zip(ordered, ordered[1:]):
        gap = high - low
        if gap == 0:
            cost += COST_CLASH
        elif gap == 1:
            cost += COST_MINOR_2ND
        elif gap == 2:
            cost += COST_MAJOR_2ND
    return cost


def voicing_options(group: list[int], shift: int) -> list[tuple[int, ...]]:
    """一组音的全部可行排布；元组位置与 group 一一对应。

    自然音级每个音只有 1 个键位（E、A 两个），排布数是 2^n，很小。
    但变化音走「最近 4 个键」的退路，6 个变化音同时按下就是 4^6 = 4096 种。
    `fit_sequence` 是「本层 × 上一层」全比，4096 × 4096 × 上千层 = 上百亿次，
    跑一晚上也出不来——这就是 2026-11-06 全量分析卡死的原因。

    所以每加一个音就裁到 MAX_OPTIONS。排序键跟 web/fit.js 的 `layerCost` 保持一致
    （组内协和 + 偏离原音高的代价），否则同一首曲子在两边会裁出不同的候选集。
    """
    states: list[tuple[int, ...]] = [()]
    for midi in group:
        options = key_options(midi + shift)
        states = [state + (key,) for state in states for key in options]
        if len(states) > MAX_OPTIONS:
            states.sort(key=lambda v: _q(voicing_cost(v) + deviation_cost(v, group, shift)))
            del states[MAX_OPTIONS:]
    return states


def deviation_cost(voicing: tuple[int, ...], group: list[int], shift: int) -> float:
    """这组排布把音高挪走了多少（按八度折算）。"""
    return sum(abs(key - (m + shift)) / 12.0 * COST_OCTAVE_DEV
               for m, key in zip(group, voicing))


def drop_clashes(groups: list[list[int]], path: list[tuple[int, ...]], shift: int
                 ) -> tuple[list[tuple[int, ...]], int]:
    """同一组里两个音落到同一个键时只留一个：**离这个键最近**的优先，平手留靠前的。

    折叠是多对一的：62 半音的转录谱折进 20 半音，不同原音高必然抢同一个键。
    `COST_CLASH` 只是「很贵」，无解时 DP 照样让两个音同时触发同一个键。
    而播放器每个音带 ±1.5 音分随机微抖（web/audio.js），同键两次触发就是拍频 +
    梳状滤波，听感是沙沙的金属刮擦声——所以这里直接把「本来不属于这个键」的音丢掉。

    取舍为什么按八度偏离而不是力度：撞键的一方通常是被折进来的越界音（F1 撞 A2），
    另一方是本来的音（A2）。键离谁近谁就是「真」的那个，力度大小不改变这一点。

    与 web/fit.js 的 `clashSurvivors` 同一规则。返回 (新 path, 丢掉几个音)。
    """
    cleaned: list[tuple[int, ...]] = []
    dropped = 0
    for group, voicing in zip(groups, path):
        if len(set(voicing)) == len(voicing):
            cleaned.append(voicing)
            continue
        best: dict[int, int] = {}          # 键 → 组内下标
        for index, key in enumerate(voicing):
            keep = best.get(key)
            if keep is None:
                best[key] = index
                continue
            dropped += 1
            if abs(key - (group[index] + shift)) < abs(key - (group[keep] + shift)):
                best[key] = index
        cleaned.append(tuple(voicing[i] for i in sorted(best.values())))
    return cleaned, dropped


def fit_sequence(groups: list[list[int]], shift: int, contour: float = 0.0
                 ) -> tuple[list[tuple[int, ...]], dict]:
    """逐组挑排布：组内罚不协和 + 罚乱挪八度，组间罚大跳。返回 (排布列表, 统计)。

    contour>0（实验，默认 0 = 旧行为）：最高声部（每组原音最高的那个音所落的键）
    相邻两组的升降方向与原曲相反时加 contour，变平加 contour/2。只改八度取舍，
    不增删音、不造新音高。500 样本对照见 文档/06_批量转换复盘.md。"""
    layers = [voicing_options(group, shift) for group in groups]
    costs = [[_q(voicing_cost(v) + deviation_cost(v, g, shift)) for v in layer]
             for layer, g in zip(layers, groups)]
    rank = {voicing: cost for voicing, cost in zip(layers[0], costs[0])}
    came_from: list[dict] = []

    for level in range(1, len(layers)):
        scores: dict[tuple[int, ...], float] = {}
        parent: dict[tuple[int, ...], tuple[int, ...]] = {}
        want = (groups[level][-1] > groups[level - 1][-1]) - (groups[level][-1] < groups[level - 1][-1])
        for voicing, interior in zip(layers[level], costs[level]):
            best, best_prev = float("inf"), None
            for prev, prev_score in rank.items():
                if len(voicing) == len(prev):
                    leap = sum(abs(a - b) for a, b in zip(sorted(voicing), sorted(prev))) / len(voicing)
                else:
                    leap = min(abs(a - b) for a in voicing for b in prev)
                pen = 0.0
                if contour and want:
                    got = (voicing[-1] > prev[-1]) - (voicing[-1] < prev[-1])
                    if got == -want:
                        pen = contour
                    elif got == 0:
                        pen = contour / 2
                total = _q(prev_score + interior + leap * LEAP_WEIGHT + pen)
                if total < best:
                    best, best_prev = total, prev
            scores[voicing] = best
            parent[voicing] = best_prev
        rank, came_from = scores, came_from + [parent]

    tail = min(rank, key=lambda v: rank[v])
    path = [tail]
    for parent in reversed(came_from):
        tail = parent[tail]
        path.append(tail)
    path.reverse()

    stats = {
        # clash = 折叠无解的组数（诊断用，发生在这里的丢弃之前）；dropped = 实际丢掉的重复音
        "clash": sum(1 for v in path if len(set(v)) < len(v)),
        "off_key": sum(1 for group, v in zip(groups, path)
                       for m, key in zip(group, v) if not is_natural(m + shift)),
    }
    path, stats["dropped"] = drop_clashes(groups, path, shift)
    return path, stats


# ---------------------------------------------------------------- 简化声部

# ---------------------------------------------------------------- 体检

def measure(path: list[tuple[int, ...]]) -> dict:
    """统计口径与网页 fit.js 的 inspect() 完全一致：

    · `clash` 只认「两个音落到**同一个键**」，也就是 MIDI 号完全相同。
      九音里有 7 个数字 9 个键，E3/E4、A2/A3 是**两个键**，
      `3` 和 `上3` 同时按下是纯八度，不算撞——这里从来不按音名归并。
    · 二度按**去重后的音高**算最小间距。以前直接用原列表，重复音会让间距变 0，
      撞音的二度就被吞掉（同一组既算撞音又不算二度，两头都失真）。
    """
    chords = 0
    minor = major = 0
    for voicing in path:
        ordered = sorted(set(voicing))
        if len(ordered) < 2:
            continue
        chords += 1
        gap = min((b - a for a, b in zip(ordered, ordered[1:])), default=99)
        if gap == 1:
            minor += 1
        elif gap == 2:
            major += 1
    return {
        "onsets": len(path),
        "notes": sum(len(v) for v in path),
        "chords": chords,
        "minor": minor,
        "major": major,
        "sour": minor + major,
        "sour_pct": ((minor + major) / chords * 100) if chords else 0.0,
        "clash": sum(1 for v in path if len(set(v)) < len(v)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="任意 MIDI 一键转手碟九音谱")
    parser.add_argument("midi", type=Path)
    parser.add_argument("-o", "--out", type=Path)
    parser.add_argument("--title", default=None)
    parser.add_argument("--dry-run", action="store_true", help="只分析不写文件")
    parser.add_argument("--force-shift", type=int, default=None, help="跳过挑调，用指定移调量")
    parser.add_argument("--simplify", choices=("full", "duet", "melody"), default="full",
                        help="和弦压薄（折叠前按原音高）：full 原样 / duet 留最高+最低 / melody 只留最高音")
    parser.add_argument("--contour", type=float, default=0.0,
                        help="实验：最高声部方向代价（0 关闭，实验曲库用 15）")
    parser.add_argument("--keep-drums", action="store_true", help="保留打击乐通道（默认跳过通道 10）")
    args = parser.parse_args()

    skip = frozenset() if args.keep_drums else frozenset({DRUM_CHANNEL})
    try:
        notes, bpm, ppq = read_midi(args.midi, skip_channels=skip)
    except MidiError as exc:
        raise SystemExit(str(exc)) from exc
    if not notes:
        raise SystemExit("没有音符")

    pitches = [note.midi for note in notes]
    low, high = min(pitches), max(pitches)
    shift, off_key = choose_transpose(pitches)
    if args.force_shift is not None:
        shift = args.force_shift
        off_key = sum(1 for m in pitches if not is_natural(m + shift))

    print(f"文件      {args.midi.name}  {len(notes)} 音  {bpm:.0f} BPM  PPQ {ppq}")
    print(f"原始音域  {pitch_name(low)} .. {pitch_name(high)}  跨度 {high - low}")
    print(f"移调      {shift:+d} → {pitch_name(low + shift)} .. {pitch_name(high + shift)}"
          f"  残留变化音 {off_key}")
    if off_key:
        leftover = sorted({pitch_name(m + shift) for m in pitches if not is_natural(m + shift)})
        print(f"          无法归零: {' '.join(leftover)}")

    source_groups = cluster_notes(notes)
    full_groups = [[n.midi for n in g] for g in source_groups]
    before = measure([tuple(group) for group in full_groups])
    # 先按原音高压薄、再折叠：避免折叠后「最高音」变成伴奏
    groups = thin_groups(full_groups, args.simplify)
    voicings, stats = fit_sequence(groups, shift, args.contour)
    after = measure(voicings)

    print(f"分组      {after['onsets']} 个时刻，其中多音 {before['chords']} 组")
    print(f"排布      撞音 {stats['clash']} 组 · 变化音走键 {stats['off_key']} 个"
          + (f" · 已丢掉同键重复 {stats['dropped']} 个" if stats["dropped"] else ""))
    print(f"不协和    二度 {after['sour']}/{after['chords']}"
          f"（站点原样是 {before['sour']}，压薄后剩 {after['chords']} 组和弦）")
    if args.simplify != "full":
        print(f"简化      {args.simplify}：{before['notes']} 音 → {after['notes']} 音")

    if args.dry_run:
        return 0

    out = args.out or args.midi.with_suffix(".score")
    ref_bpm = round(bpm, 2)
    beats_per_second = ref_bpm / 60.0       # 秒 → 拍（变速已在 read_midi 里按 tempo 图折成秒）
    rows: list[score_format.Row] = []
    for group, source, voicing in zip(groups, source_groups, voicings):
        picked_src = [next(n for n in source if n.midi == m) for m in group]
        for note, key in zip(picked_src, _match_sources(picked_src, voicing, shift)):
            if key is not None:
                rows.append(score_format.Row(round(note.at * beats_per_second, 3), key, round(note.vel, 2)))
    score = score_format.Score(
        bpm=ref_bpm,
        title=f"{args.title or args.midi.stem}（autofit shift {shift:+d}"
              + (f" · {args.simplify}" if args.simplify != "full" else "") + "）",
        rows=rows,
        comments=["由 tools/autofit.py 生成；原曲变速已按 tempo 图折进拍位"])
    out.write_text(score_format.dump(score), encoding="utf-8")
    print(f"输出      {out}  ({len(rows)} 个音, bpm {ref_bpm:g})")
    return 0


def _match_sources(source: list[Note], voicing: tuple[int, ...], shift: int = 0) -> list[int]:
    """把排布里的键分回原音符：音级对得上的优先，剩下的就近补。

    比较的是**移调后**的音高（note.midi + shift），与 web/fit.js 的 assignKeys 一致。
    2026-11-08 之前这里用的是原音高，shift≠0 时同组的键会分错原音（时刻/力度对调）。"""
    remaining = list(voicing)
    picked: list[int | None] = [None] * len(source)
    for index, note in enumerate(source):
        for key in remaining:
            if (key - (note.midi + shift)) % 12 == 0:
                picked[index] = key
                remaining.remove(key)
                break
    for index, note in enumerate(source):
        if picked[index] is None and remaining:
            nearest = min(remaining, key=lambda key: abs(key - (note.midi + shift)))
            picked[index] = nearest
            remaining.remove(nearest)
    # 返回与 source 等长的列表，缺位留 None。压薄档位下 voicing 变短，
    # 过滤掉 None 会让后面的音整体前移（该组少了几个音，后面的音就错几个）。
    return picked


if __name__ == "__main__":
    raise SystemExit(main())
