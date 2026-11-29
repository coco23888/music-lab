# -*- coding: utf-8 -*-
"""判断旋律能不能用手碟的 9 个音弹出来 —— 支持逐句判定。

为什么需要它
------------
手碟只有 9 个音（A2 + E3..E4 一个完整八度）。但整首歌里往往有几句能弹、几句不能，
一刀切地判"这歌不能弹"会错过一堆可用片段（比如《青花瓷》主歌能弹、副歌上不去）。
所以默认按乐句切段，逐段判定，最后给一个可弹比例。

核心判据
--------
  1. 音级：是不是全在自然音阶里（手碟没有黑键）
  2. 音域：跨度装不装得进一个八度
  3. 折叠：超出范围的音就近挪八度后，不同音高会不会撞在一起

输入
----
  --jianpu   标准简谱（1=C4），`'` 升八度、`,` 降八度，换行或 `|` 分段
  --score    已有的 .score 谱文件
  --midi     MIDI 文件（自写解析，不依赖 mido）
  --notes    直接给 MIDI 号，空格分隔，`|` 分段
  --audio    音频文件（mp3/wav/flac），用 librosa 的 pYIN 扒音高

判定等级
--------
  A 原调直接能弹（一个音都不用改）
  B 折叠八度就能弹（不撞音）
  C 要改音 / 有半音 / 折叠撞音
  D 这段放弃

用法
----
  python tools/fit_check.py --jianpu "2 2 7 6 7 3" -n "6 7 2 7 6"
  python tools/fit_check.py --midi song.mid
  python tools/fit_check.py --audio 某首歌.mp3 --segment 2
  python tools/fit_check.py --score scores/birthday.score --segment off
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, namedtuple
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent

# 手碟 9 个音（和 data/handpan_notes.json 一致）
HANDPAN = [45, 52, 53, 55, 57, 59, 60, 62, 64]
NOTE_KEY = {45: "B", 52: "F", 53: "G", 55: "H", 57: "J", 59: "K", 60: "T", 62: "Y", 64: "U"}
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
MAJOR = {0, 2, 4, 5, 7, 9, 11}
AVAILABLE = sorted(HANDPAN)


def name_of(midi: int) -> str:
    return f"{NAMES[midi % 12]}{midi // 12 - 1}"


# 一次「按下」的判定窗口。单位跟输入走：
#   --midi / --score 是拍，MIDI 里同一和弦的 note-on 通常同 tick，1/32 拍足够；
#   --audio 是秒，30 ms 是扒谱能给的最细粒度。
# 别把 0.03 当成「秒」写死——拍制输入下它等于 1/33 拍，小得几乎不起作用。
MOMENT_BEAT = 1 / 32
MOMENT_SEC = 0.03

# 一个音符事件。t 是时间（拍或秒），简谱 / 手打音符没有时间信息，t 为 None。
Ev = namedtuple("Ev", "t midi")


# ---------------------------------------------------------------- 解析层
# 统一产出 [(时间, MIDI)]，时间单位由来源决定（拍 / 秒），仅用于切段。

def parse_jianpu_notes(text: str) -> list[int]:
    out: list[int] = []
    for tok in re.split(r"[\s|｜]+", text.strip()):
        if not tok or tok in ("-", "0", "."):
            continue
        m = re.match(r"^([1-7])(['’]*)([,，]*)$", tok)
        if not m:
            continue
        deg = int(m.group(1))
        octave = len(m.group(2)) - len(m.group(3))
        semis = [0, 2, 4, 5, 7, 9, 11][deg - 1]
        out.append(60 + semis + 12 * octave)
    return out


def parse_jianpu_lines(text: str) -> list[list[Ev]]:
    segs = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for part in re.split(r"[|｜]", line):
            notes = parse_jianpu_notes(part)
            if notes:
                segs.append([Ev(None, n) for n in notes])
    return segs


def parse_score(path: Path) -> list[tuple[float, int]]:
    """读 handpan-score 2 文本谱（旧版无版本行的谱会被拒绝）。"""
    import score_format

    return [(row.beat, row.midi) for row in score_format.load(path).rows]


def read_midi_events(path: Path, keep_drums: bool = False) -> tuple[list[tuple[float, int]], float]:
    """返回 (拍位, 音高) 和每拍 tick 数。

    解析统一走 autofit.read_midi（tempo 图、跳过打击乐通道、按通道配对、坏文件报 MidiError），
    拍位 = 真实秒 × 参考 BPM / 60，与 handpan-score 2 的「变速折进拍位」约定一致。
    """
    from autofit import DRUM_CHANNEL, read_midi   # 延迟导入：autofit 反过来依赖本模块的 HANDPAN

    skip = frozenset() if keep_drums else frozenset({DRUM_CHANNEL})
    notes, bpm, ppq = read_midi(path, skip_channels=skip)
    return [(n.at * bpm / 60.0, n.midi) for n in notes], ppq


def read_audio_events(path: Path, min_dur: float = 0.12) -> list[tuple[float, int]]:
    """音频 → 音符事件。

    三个处理缺一不可：
      1. 中值滤波：压掉音头的滑音（打击乐起音瞬间频率不稳，会扒出半音级的假音）；
      2. onset 切分：pYIN 认不出「同一个音连敲两下」，会用能量突变把它切开；
      3. 最短时长过滤：短于 min_dur 的当噪声丢掉。
    """
    try:
        import librosa
        import numpy as np
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("音频模式需要 librosa：py -3.13 -m pip install librosa") from exc

    y, sr = librosa.load(str(path), sr=22050, mono=True)
    hop = 512
    frame_t = hop / sr
    f0, vflag, _ = librosa.pyin(
        y,
        fmin=librosa.midi_to_hz(40),
        fmax=librosa.midi_to_hz(76),
        sr=sr,
        frame_length=2048,
    )
    midi = librosa.hz_to_midi(f0)
    vals = np.where(vflag & ~np.isnan(midi), midi, np.nan)

    smoothed = np.copy(vals)
    for i in range(len(vals)):
        w = vals[max(0, i - 2):i + 3]
        w = w[~np.isnan(w)]
        if len(w):
            smoothed[i] = np.median(w)

    onsets = set(
        librosa.onset.onset_detect(y=y, sr=sr, hop_length=hop, units="frames").tolist()
    )

    events: list[tuple[float, int]] = []
    cur: int | None = None
    start = 0
    count = 0
    for i, m in enumerate(smoothed):
        r = None if np.isnan(m) else int(round(m))
        if r != cur or (i in onsets and r is not None):
            if cur is not None and count * frame_t >= min_dur:
                events.append((start * frame_t, cur))
            cur, start, count = r, i, 1
        elif r is not None:
            count += 1
    if cur is not None and count * frame_t >= min_dur:
        events.append((start * frame_t, cur))
    return events


# ---------------------------------------------------------------- 切段

def seg_gap(arg: str, default: float) -> float:
    """把 --segment 的参数换算成切句间隔；off 用一个够大的值（即不切）。"""
    if arg == "off":
        return float("inf")
    return default if arg == "auto" else float(arg)


def split_by_gap(events: list[tuple[float, int]], gap: float) -> list[list[Ev]]:
    if not events:
        return []
    segs: list[list[Ev]] = []
    cur = [Ev(events[0][0], events[0][1])]
    for (t0, _), (t1, n) in zip(events, events[1:]):
        if t1 - t0 > gap:
            segs.append(cur)
            cur = [Ev(t1, n)]
        else:
            cur.append(Ev(t1, n))
    segs.append(cur)
    return segs


def cluster_by_moment(evs: list[Ev], moment: float | None) -> list[list[int]]:
    """把「同一时刻按下」的音归成一簇，返回每簇的音高列表。

    这是 A2 的核心：`read_midi_events` 给的是扁平的事件流，直接拿它算相邻音程，
    和弦内的纵向音程（E3+C4 = 8 半音）会被当成旋律跳进，每个三和弦都判成 C。
    归簇之后簇内不算跳进，只比簇与簇之间。

    moment 为 None（简谱 / 手打音符，压根没有时间）时一个音一簇，等价于旧行为。
    """
    if not evs:
        return []
    if moment is None or evs[0].t is None:
        return [[e.midi] for e in evs]
    clusters: list[list[int]] = []
    cur = [evs[0].midi]
    anchor = evs[0].t                      # 跟簇首比，别跟上一个音比，否则会一路漂
    for e in evs[1:]:
        if e.t is not None and e.t - anchor <= moment:
            cur.append(e.midi)
        else:
            clusters.append(cur)
            cur = [e.midi]
            anchor = e.t if e.t is not None else anchor
    clusters.append(cur)
    return clusters


def filter_noise(segs: list[list[Ev]], min_share: float) -> tuple[list[list[Ev]], list[int]]:
    """去掉占比过低的**变化音**（扒谱噪声、泛音误判）。

    只删半音级，不删自然音级：手碟 7 个自然音一个不缺，扒谱出错只会凭空
    冒出 C#、D# 这种假的半音；真实的 F3、B3 哪怕整段只出现一次也必须留着。
    """
    flat = [e.midi for s in segs for e in s]
    if not flat:
        return segs, []
    total = len(flat)
    counter = Counter(flat)
    dropped = [
        n for n, c in counter.items()
        if (n % 12) not in MAJOR and c / total < min_share
    ]
    if not dropped:
        return segs, []
    drop = set(dropped)
    cleaned = [[e for e in s if e.midi not in drop] for s in segs]
    return [s for s in cleaned if s], sorted(dropped)


# ---------------------------------------------------------------- 判定

def fold_to_handpan(n: int) -> int | None:
    cands = [a for a in AVAILABLE if (a - n) % 12 == 0]
    if not cands:
        return None
    return min(cands, key=lambda a: (abs(a - n), a))


def fold_or_keep(n: int) -> int:
    """折叠到九音；折叠不了（半音）就原样留着。

    别写成 `fold_to_handpan(n) or n`——那是靠真值判断，0 会被当成失败。
    这里的音高都 >= 21 碰不到 0，但这类隐式约定不该出现在判级代码里。
    """
    f = fold_to_handpan(n)
    return n if f is None else f


def cluster_span(cluster: list[int]) -> tuple[int, int]:
    """簇的（最高音, 最低音），用作这条「音线」在该时刻的代表。"""
    return max(cluster), min(cluster)


def max_leap(folded_clusters: list[list[int]]) -> int:
    """折叠后相邻两次「按下」之间的最大跳进（半音）。

    簇内不算：E3+C4 同时按下是纵向和声音程，不是旋律跳进。
    簇间取「最高音线」和「最低音线」里走得远的那个——这样和弦整体平移报的是
    真实距离（E3+C4 → G3+B3 算 3 半音，不是 8），低音单独走大跳也抓得住。
    单音旋律下每条簇只有一个音，退化成原来的算法。
    """
    best = 0
    prev: tuple[int, int] | None = None
    for cluster in folded_clusters:
        if not cluster:
            continue
        hi, lo = cluster_span(cluster)
        if prev is not None:
            best = max(best, abs(hi - prev[0]), abs(lo - prev[1]))
        prev = (hi, lo)
    return best


def melody_line(clusters: list[list[int]]) -> list[int]:
    """取每条簇的最高音，作为旋律线的代表（判断走势用）。"""
    return [max(c) for c in clusters if c]


def contour_agreement(notes: list[int], folded: list[int]) -> float:
    """折叠前后旋律走向的一致率，只作参考展示，不参与判级。"""
    def signs(seq: list[int]) -> list[int]:
        return [
            0 if b == a else (1 if b > a else -1)
            for a, b in zip(seq, seq[1:])
        ]
    a, b = signs(notes), signs(folded)
    if not a:
        return 1.0
    return sum(1 for x, y in zip(a, b) if x == y) / len(a)


def analyze(notes: list[int], clusters: list[list[int]] | None = None) -> dict:
    """判定一段旋律。

    clusters 是「同一时刻按下」的分组（见 `cluster_by_moment`）。不给就退化成
    一个音一簇——简谱、手打音符这类没时间信息的输入走这条，行为跟以前一致。
    """
    if not notes:
        return {}
    pcs = sorted({n % 12 for n in notes})
    natural_shift = None
    for t in range(12):
        if all((pc + t) % 12 in MAJOR for pc in pcs):
            natural_shift = t
            break

    failed: list[int] = []
    octave_moves: list[tuple[int, int]] = []
    for n in notes:
        f = fold_to_handpan(n)
        if f is None:
            failed.append(n)
        elif f != n:
            octave_moves.append((n, f))

    playable = len(notes) - len(failed)
    fold_ratio = playable / len(notes)
    folded_seq = [fold_to_handpan(n) for n in notes]
    folded_ok = [f if f is not None else n for n, f in zip(notes, folded_seq)]
    folded_set = {f for f in folded_seq if f is not None}
    collided = len(set(notes)) - len(folded_set)

    if clusters is None:
        clusters = [[n] for n in notes]
    folded_clusters = [[fold_or_keep(n) for n in c] for c in clusters]
    leap = max_leap(folded_clusters)
    contour = round(contour_agreement(melody_line(clusters),
                                      melody_line(folded_clusters)), 4)
    chord_groups = sum(1 for c in clusters if len(c) > 1)

    best_t, best_hit = 0, -1
    for t in range(-24, 25):
        hit = sum(1 for n in notes if n + t in HANDPAN)
        if hit > best_hit or (hit == best_hit and abs(t) < abs(best_t)):
            best_hit, best_t = hit, t
    transpose_ok = best_hit == len(notes)

    if not failed:
        if not octave_moves:
            grade, label = "A", "原调直接能弹"
            advice = "音符照抄"
        elif leap > 12:
            grade, label = "C", f"折叠后出现 {leap} 半音大跳"
            advice = (
                f"整体移调 {best_t:+d} 半音" if transpose_ok else "这段要改写或跳过"
            )
        elif leap > 7:
            grade, label = "C", f"折叠后有断点（{leap} 半音）"
            advice = (
                f"整体移调 {best_t:+d} 半音，或跳过这段" if transpose_ok else "跳过这段"
            )
        elif collided == 0:
            grade, label = "B", "折叠八度即可"
            advice = "越界音挪八度，旋律走向不变"
        elif collided <= max(1, len(set(notes)) // 4):
            grade, label = "B", f"折叠后 {collided} 个音高合并"
            advice = "折叠处换个八度避免同音黏连"
        else:
            grade, label = "C", "折叠后大量撞音"
            advice = f"整体移调 {best_t:+d} 半音更靠谱" if transpose_ok else "跨度太大，要删音"
    elif fold_ratio >= 0.90:
        grade, label = "C", "少数音要改"
        advice = "个别音省掉或换邻近音"
    elif fold_ratio >= 0.75:
        grade, label = "C", "要改写不少旋律"
        advice = "只留骨架音"
    else:
        grade, label = "D", "这段放弃"
        advice = "音级缺失太多"

    uniq = sorted(set(notes))
    return {
        "notes": len(notes),
        "chord_groups": chord_groups,
        "distinct": len(uniq),
        "lowest": name_of(uniq[0]),
        "highest": name_of(uniq[-1]),
        "span": uniq[-1] - uniq[0],
        "pitch_classes": [NAMES[p] for p in pcs],
        "in_scale": natural_shift is not None,
        "foldable": playable,
        "fold_ratio": round(fold_ratio, 4),
        "octave_moves": [[name_of(a), name_of(b)] for a, b in octave_moves],
        "collided": collided,
        "contour": contour,
        "max_leap": leap,
        "failed": [name_of(n) for n in failed],
        "transpose": best_t,
        "transpose_hit": best_hit,
        "transpose_ok": transpose_ok,
        "grade": grade,
        "label": label,
        "advice": advice,
    }


def analyze_song(segs: list[list[Ev]], dropped: list[int],
                 moment: float | None = None) -> dict:
    """逐段判定 + 全局最佳移调（让可弹段数最多，其次移调最小）。"""
    results = [
        analyze([e.midi for e in s], cluster_by_moment(s, moment))
        for s in segs
    ]
    best_t, best_score = 0, (-1, 0)
    for t in range(-12, 13):
        ok = sum(
            1 for s in segs
            if sum(1 for e in s if e.midi + t in HANDPAN) == len(s)
        )
        score = (ok, -abs(t))
        if score > best_score:
            best_score, best_t = score, t
    playable = sum(1 for r in results if r.get("grade") in ("A", "B"))
    return {
        "segments": results,
        "segment_count": len(segs),
        "playable_segments": playable,
        "playable_ratio": round(playable / max(1, len(segs)), 4),
        "global_transpose": best_t,
        "global_transpose_segments": best_score[0],
        "dropped_pitches": [name_of(n) for n in dropped],
    }


# ---------------------------------------------------------------- 输出

def render_song(res: dict, show_advice: bool) -> str:
    lines = []
    if res["dropped_pitches"]:
        lines.append(f"忽略疑似噪声音级：{' '.join(res['dropped_pitches'])}")
    lines.append(
        f"整首 {res['segment_count']} 句 ｜ 若整首移调，最佳 {res['global_transpose']:+d} 半音"
        f"（{res['global_transpose_segments']} 句可全弹，仅供参考，优先折叠）"
    )
    lines.append("")
    lines.append(" #  音数 和弦  音域           折八度  撞音  跳进  判定")
    for i, r in enumerate(res["segments"], 1):
        if not r:
            continue
        rng = f"{r['lowest']}–{r['highest']}"
        lines.append(
            f"{i:2d}  {r['notes']:4d} {r['chord_groups']:4d}  {rng:<14}"
            f"{len(r['octave_moves']):5d}"
            f"  {r['collided']:4d}  {r['max_leap']:3d}半  {r['grade']}  {r['label']}"
        )
        if show_advice:
            lines.append(f"     → {r['advice']}")
    lines.append("")
    lines.append("（「跳进」只算相邻两次按下之间的距离，和弦内部的同时发声不计）")
    lines.append(
        f"汇总：{res['playable_segments']}/{res['segment_count']} 句可弹"
        f"（{res['playable_ratio']*100:.0f}%）"
    )
    if res["playable_segments"] == 0:
        lines.append("建议：整首没有可弹段落，换歌")
    elif res["playable_segments"] < res["segment_count"]:
        bad = [
            str(i) for i, r in enumerate(res["segments"], 1)
            if r and r["grade"] not in ("A", "B")
        ]
        lines.append(f"建议：第 {'、'.join(bad)} 句跳过或只弹骨干，其余照扒")
    else:
        lines.append("建议：整首都能弹，直接扒")
    return "\n".join(lines)


def render_single(notes: list[int], res: dict, from_audio: bool = False) -> str:
    lines = [
        f"音符 {res['notes']} 个 / 不同音高 {res['distinct']} 个 / 和弦 {res['chord_groups']} 组",
        f"音域 {res['lowest']} – {res['highest']}，跨度 {res['span']} 半音",
        f"音级 {' '.join(res['pitch_classes'])}",
        f"调性 {'自然音阶内' if res['in_scale'] else '含变化音'}",
        "",
        f"折叠 {res['foldable']}/{res['notes']} 可弹，{len(res['octave_moves'])} 处改八度",
        f"整体移调 {res['transpose']:+d} 半音 命中 {res['transpose_hit']}/{res['notes']}"
        + ("（可全弹）" if res["transpose_ok"] else ""),
        "",
        f"判定 {res['grade']} — {res['label']}",
        f"建议 {res['advice']}",
    ]
    if from_audio and not res["in_scale"]:
        lines.insert(0, (
            f"注意：检出变化音 {' '.join(res['failed'])}。打击乐的音头容易让扒谱产生\n"
            "      假半音，这份结果是粗筛，建议用 MIDI 或简谱复核后再下结论。\n"
        ))
    return "\n".join(lines)


# ---------------------------------------------------------------- 入口

def main() -> int:
    ap = argparse.ArgumentParser(description="判断旋律能否用手碟 9 个音弹出")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--notes", "-n", action="append",
                     help="MIDI 号，空格分隔，| 分段")
    src.add_argument("--jianpu", action="append", help="简谱，1=C4，' 升 , 降，换行分段")
    src.add_argument("--score", type=Path, help=".score 谱文件")
    src.add_argument("--midi", type=Path, help="MIDI 文件")
    src.add_argument("--audio", type=Path, help="音频文件（需 librosa）")
    ap.add_argument("--segment", default="auto",
                    help="切句间隔：auto / off / 数字（拍或秒）")
    ap.add_argument("--min-share", type=float, default=0.06,
                    help="占比低于此值的音高按噪声忽略（仅分段模式）")
    ap.add_argument("--advice", action="store_true", help="每句附建议")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    segs: list[list[Ev]] = []
    unit = "beat"
    moment: float | None = MOMENT_BEAT      # 同刻判定窗口，单位随来源变

    if args.notes:
        for block in args.notes:
            for part in block.split("|"):
                ns = [int(x) for x in re.split(r"[\s,]+", part.strip()) if x]
                if ns:
                    segs.append([Ev(None, n) for n in ns])
        moment = None
    elif args.jianpu:
        for block in args.jianpu:
            segs.extend(parse_jianpu_lines(block))
        moment = None
    elif args.score:
        events = parse_score(args.score)
        gap = seg_gap(args.segment, 1.5)
        segs = split_by_gap(events, gap) if events else []
    elif args.midi:
        events, _ = read_midi_events(args.midi)
        gap = seg_gap(args.segment, 1.5)
        segs = split_by_gap(events, gap) if events else []
    else:
        events = read_audio_events(args.audio)
        unit = "sec"
        moment = MOMENT_SEC
        gap = seg_gap(args.segment, 0.7)
        segs = split_by_gap(events, gap) if events else []
        if args.segment == "auto":
            # 音频扒不出可靠的句边界，默认整首判定，别假装能分句
            args.segment = "off"

    if not segs:
        print("没解析到音符", file=sys.stderr)
        return 1

    if args.segment == "off":
        segs = [[e for s in segs for e in s]]

    if args.min_share > 0:
        segs, dropped = filter_noise(segs, args.min_share)
    else:
        dropped = []

    if not segs:
        print("过滤噪声后没有音符了，检查 --min-share", file=sys.stderr)
        return 1

    if args.segment == "off" and len(segs) == 1:
        notes = [e.midi for e in segs[0]]
        res = analyze(notes, cluster_by_moment(segs[0], moment))
        if args.json:
            print(json.dumps({**res, "dropped_pitches": [name_of(n) for n in dropped]},
                             ensure_ascii=False, indent=1))
        else:
            if dropped:
                print(f"忽略疑似噪声音级：{' '.join(name_of(n) for n in dropped)}\n")
            print(render_single(notes, res, from_audio=args.audio is not None))
        return 0

    song = analyze_song(segs, dropped, moment)
    if args.json:
        print(json.dumps(song, ensure_ascii=False, indent=1))
    else:
        print(render_song(song, args.advice))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
