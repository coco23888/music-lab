#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""转录 MIDI 清洗：把 NeuralNote / 网页版转出来的 MIDI 修成「适合九音折叠」的输入。

为什么要单独一步
----------------
音频转录出来的 MIDI 有三个 autofit 处理不了、也不该在折叠阶段处理的问题：

  1. 同音高时值重叠 —— 踏板/延音让同一个音被写成「前一个还没停、后一个又起」。
     折叠到九音后会变成同一个键连着敲两下，听感就是毛刺/沙沙。
  2. 同时音数过多 —— 钢琴转录常见 4–6 个音同时响。九音只有 9 个键，塞不进去时
     autofit 只能让两个音挤同一个键（撞音），播放器会把同一个采样叠着触发两次。
  3. 音域过宽 —— 转录出来常有 5 个八度，远超九音 20 半音。这个 autofit 会折叠，
     不用在这里处理，但先看一眼越界比例有助于判断能救到什么程度。

本工具只改输入，不改 autofit / fit.js 的任何一行 —— 两边算法必须保持一致那条规矩不受影响。

用法
----
  python tools/midi_clean.py in.mid -o clean.mid --max-poly 2 --report
  python tools/midi_clean.py in.mid --score duet      # 清洗后直接调 autofit 出 .score

选项
----
  --max-poly N   每个时刻最多保留 N 个音（按力度取强的）。0 = 不限。默认 2
  --no-fix-overlap  关闭「同音高重叠截断」
  --min-dur MS   丢弃短于该毫秒数的音（默认 0 = 不过滤）
  --range LO-HI  只保留该音高范围（MIDI 号，例如 45-72）；不支持音名
  --score MODE   清洗后调 tools/autofit.py，MODE ∈ full/duet/melody
  --contour F    配合 --score，透传 autofit 的轮廓代价
"""
from __future__ import annotations

import argparse
import struct
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import autofit as af  # noqa: E402  复用读 MIDI（含 tempo 图、跳鼓轨）与分组
Note = af.Note


# ---------- 写 MIDI ----------

def _varint(n: int) -> bytes:
    out = bytearray([n & 0x7F])
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def write_midi(path: Path, notes: list[Note], bpm: float, ppq: int = 480) -> None:
    """把「秒」为单位的音符写成 format 1 的 MIDI（track0 只放 tempo）。"""
    tps = ppq * bpm / 60.0            # tick per second
    events = []
    for n in notes:
        on = int(round(n.at * tps))
        dur = max(1, int(round(n.dur * tps)))
        vel = max(1, min(127, int(round(n.vel * 127))))
        events.append((on, 1, 0x90, n.midi, vel))          # 同 tick 先 off 后 on
        events.append((on + dur, 0, 0x80, n.midi, 64))
    events.sort(key=lambda e: (e[0], e[1]))

    body = bytearray()
    last = 0
    for tick, _order, status, midi, vel in events:
        body += _varint(tick - last)
        last = tick
        body += bytes((status, midi, vel))
    body += _varint(0) + b"\xff\x2f\x00"
    track1 = b"MTrk" + struct.pack(">I", len(body)) + bytes(body)

    us_per_beat = max(1, min(0xFFFFFF, int(round(60_000_000 / bpm))))
    meta = b"\x00\xff\x51\x03" + us_per_beat.to_bytes(3, "big") + b"\x00\xff\x2f\x00"
    track0 = b"MTrk" + struct.pack(">I", len(meta)) + meta

    path.write_bytes(b"MThd" + struct.pack(">IHHH", 6, 1, 2, ppq) + track0 + track1)


# ---------- 清洗 ----------

def fix_overlaps(notes: list[Note]) -> tuple[list[Note], int]:
    """同音高：前一个音的后沿不许越过后一个音的音头（否则就是重复触发）。"""
    by_pitch: dict[int, list[Note]] = defaultdict(list)
    for n in sorted(notes, key=lambda x: x.at):
        by_pitch[n.midi].append(n)
    out: list[Note] = []
    fixed = 0
    for midi, seq in by_pitch.items():
        for i, n in enumerate(seq):
            if i + 1 < len(seq):
                gap = seq[i + 1].at - n.at
                if gap < n.dur - 1e-6:
                    n = Note(n.at, n.midi, max(0.03, gap), n.vel)
                    fixed += 1
            out.append(n)
    out.sort(key=lambda x: (x.at, x.midi))
    return out, fixed


def limit_polyphony(notes: list[Note], max_poly: int) -> tuple[list[Note], int]:
    """每个时刻组只留力度最强的 max_poly 个音。"""
    if max_poly <= 0:
        return notes, 0
    kept: list[Note] = []
    dropped = 0
    for group in af.cluster_notes(notes):
        if len(group) <= max_poly:
            kept.extend(group)
        else:
            kept.extend(sorted(group, key=lambda n: -n.vel)[:max_poly])
            dropped += len(group) - max_poly
    kept.sort(key=lambda x: (x.at, x.midi))
    return kept, dropped


def filter_notes(notes: list[Note], lo: int | None, hi: int | None,
                 min_dur: float) -> tuple[list[Note], int]:
    out = [n for n in notes
           if n.dur >= min_dur
           and (lo is None or n.midi >= lo)
           and (hi is None or n.midi <= hi)]
    return out, len(notes) - len(out)


def describe(tag: str, notes: list[Note]) -> str:
    if not notes:
        return f"{tag}: 没有音符"
    lo, hi = min(n.midi for n in notes), max(n.midi for n in notes)
    span = max(n.at + n.dur for n in notes)
    groups = af.cluster_notes(notes)
    over = sum(1 for n in notes if not (45 <= n.midi <= 64))
    return (f"{tag}: {len(notes)} 音 · 音域 {af.pitch_name(lo)}..{af.pitch_name(hi)}（跨度 {hi - lo}）"
            f" · 时长 {span:.1f}s · 时刻 {len(groups)} 组 / 最大同时 {max(len(g) for g in groups)} 音"
            f" · 越界 A2–E4 {100 * over / len(notes):.0f}%")


def main() -> int:
    ap = argparse.ArgumentParser(description="把转录 MIDI 清洗成适合九音折叠的输入")
    ap.add_argument("midi", type=Path)
    ap.add_argument("-o", "--out", type=Path, help="输出 .mid（默认 xxx.clean.mid）")
    ap.add_argument("--max-poly", type=int, default=2, help="每时刻最多保留几个音，0=不限（默认 2）")
    ap.add_argument("--no-fix-overlap", action="store_true", help="不截断同音高重叠")
    ap.add_argument("--min-dur", type=float, default=0.0, help="丢弃短于该秒数的音（默认 0）")
    ap.add_argument("--range", default=None, help="只保留 MIDI 范围，如 45-72")
    ap.add_argument("--report", action="store_true", help="打印清洗前后对比")
    ap.add_argument("--score", choices=("full", "duet", "melody"), default=None,
                    help="清洗后直接调 autofit 出 .score")
    ap.add_argument("--contour", type=float, default=0.0, help="透传 autofit --contour")
    args = ap.parse_args()

    try:
        notes, bpm, ppq = af.read_midi(args.midi)
    except af.MidiError as exc:
        raise SystemExit(str(exc)) from exc
    if not notes:
        raise SystemExit("没有音符")

    lo = hi = None
    if args.range:
        lo_s, _, hi_s = args.range.partition("-")
        lo, hi = int(lo_s), int(hi_s or lo_s)

    if args.report:
        print(describe("原始", notes))

    work = notes
    n_overlap = 0
    if not args.no_fix_overlap:
        work, n_overlap = fix_overlaps(work)
    work, n_dur = filter_notes(work, lo, hi, args.min_dur)
    work, n_poly = limit_polyphony(work, args.max_poly)

    if args.report:
        print(f"处理      重叠截断 {n_overlap} 处 · 范围/时长过滤 {n_dur} 个"
              f" · 降复调丢弃 {n_poly} 个")
        print(describe("清洗后", work))

    out = args.out or args.midi.with_suffix(".clean.mid")
    write_midi(out, work, bpm, ppq)
    print(f"输出      {out}（{len(work)} 音，bpm {bpm:.2f}，ppq {ppq}）")

    if args.score:
        cmd = [sys.executable, str(HERE / "autofit.py"), str(out),
               "--simplify", args.score, "-o", str(out.with_suffix(".score"))]
        if args.contour:
            cmd += ["--contour", str(args.contour)]
        print(f"调用      autofit --simplify {args.score}")
        return subprocess.call(cmd)
    print(f"下一步    python tools/autofit.py \"{out}\" --simplify duet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
