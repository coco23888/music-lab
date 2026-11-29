# -*- coding: utf-8 -*-
"""对比任意多份转录 MIDI 或手碟谱（.score）：结构、折叠后敲击密度、同键连击、逐轨拆解。

用来回答「两个后端/两个工具转出来的谱，差在哪、哪一份更像手碟能弹的」。

用法
----
    py -3.13 tools/cmp_transcripts.py a.mid b.mid c.mid
    py -3.13 tools/cmp_transcripts.py a.mid --tracks
    py -3.13 tools/cmp_transcripts.py web/assets/scores/*.score

指标口径
--------
· 音/秒       原始音符数 ÷ 总时长（含所有轨道，不跳鼓）
· 折叠后敲击  cluster_notes + fit_sequence 之后，每秒实际落在 9 个键上的次数
· 同键连击    同一个键相邻两次敲击间隔 < 0.35 s 的次数（沙沙声/糊的主要嫌疑）
· 同键最多    任意 1 秒窗口内，同一个键被敲的最多次数
· 极短音      时长 < 80 ms 的音符占比（.score 不带时值，按 1 s 计，该列无意义）
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import autofit as af  # noqa: E402

_PC = {'C': 0, 'C#': 1, 'D': 2, 'D#': 3, 'E': 4, 'F': 5,
       'F#': 6, 'G': 7, 'G#': 8, 'A': 9, 'A#': 10, 'B': 11}


def read_score(path: Path) -> tuple[list, float, int]:
    """读 handpan-score 文本谱。返回 (音列表, BPM, 每拍 tick=0)。"""
    bpm = 100.0
    notes = []
    for line in path.read_text(encoding='utf-8').splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith('#'):
            m = re.match(r'#\s*bpm\s*[:：]\s*([\d.]+)', s)
            if m:
                bpm = float(m.group(1))
            continue
        parts = s.split()
        if len(parts) < 2:
            continue
        try:
            beat = float(parts[0])
            name = parts[1]
            midi = _PC[name[:-1]] + (int(name[-1]) + 1) * 12
        except (ValueError, KeyError, IndexError):
            continue
        vel = float(parts[2]) if len(parts) > 2 else 0.8
        notes.append(af.Note(beat * 60.0 / bpm, midi, 1.0, vel))
    return notes, bpm, 0


def smf_tracks(buf: bytes) -> list[bytes]:
    head = int.from_bytes(buf[4:8], 'big')
    pos = 8 + head
    out = []
    while pos + 8 <= len(buf) and buf[pos:pos + 4] == b'MTrk':
        ln = int.from_bytes(buf[pos + 4:pos + 8], 'big')
        out.append(buf[pos + 8:pos + 8 + ln])
        pos += 8 + ln
    return out


def track_notes(data: bytes) -> dict[int, list[int]]:
    """逐通道数 note-on（含 running status），返回 {channel: [音高...]}。"""
    i, status = 0, None
    per: dict[int, list[int]] = {}
    while i < len(data):
        while i < len(data):                      # delta time
            c = data[i]
            i += 1
            if not c & 0x80:
                break
        if i >= len(data):
            break
        b = data[i]
        if b == 0xFF:                             # meta
            i += 2
            ln = 0
            while i < len(data):
                c = data[i]
                i += 1
                ln = (ln << 7) | (c & 0x7F)
                if not c & 0x80:
                    break
            i += ln
            status = None
            continue
        if b in (0xF0, 0xF7):                     # sysex
            i += 1
            ln = 0
            while i < len(data):
                c = data[i]
                i += 1
                ln = (ln << 7) | (c & 0x7F)
                if not c & 0x80:
                    break
            i += ln
            status = None
            continue
        if b & 0x80:
            status = b
            i += 1
        if status is None:
            i += 1
            continue
        hi, ch = status & 0xF0, status & 0x0F
        if hi in (0xC0, 0xD0):
            i += 1
        elif hi == 0x90:
            key, vel = data[i], data[i + 1]
            i += 2
            if vel > 0:
                per.setdefault(ch, []).append(key)
        else:
            i += 2
    return per


def analyse(path: Path) -> dict:
    if path.suffix.lower() == '.score':
        notes, bpm, ppq = read_score(path)
    else:
        notes, bpm, ppq = af.read_midi(path)
    if not notes:
        raise SystemExit(f'{path.name}: 没有音符')
    end = max(n.at + n.dur for n in notes)
    durs = sorted(n.dur for n in notes)
    n = len(notes)

    # 折叠到 9 键
    pitches = [x.midi for x in notes]
    shift, off_key = af.choose_transpose(pitches)
    groups = af.cluster_notes(notes)
    raw = [[x.midi for x in g] for g in groups]
    voicings, stats = af.fit_sequence(raw, shift)
    hits = sorted((g[0].at, key) for g, v in zip(groups, voicings) for key in v)
    folded = len(hits)

    last: dict[int, float] = {}
    gaps = []
    for t, key in hits:
        if key in last:
            gaps.append(t - last[key])
        last[key] = t
    gaps.sort()
    repeat = sum(1 for g in gaps if g < 0.35)

    by_key_times: dict[int, list[float]] = defaultdict(list)
    for t, key in hits:
        by_key_times[key].append(t)
    worst = 0
    for ts in by_key_times.values():
        j = 0
        for i, t in enumerate(ts):
            while ts[j] < t - 1.0:
                j += 1
            worst = max(worst, i - j + 1)

    groups_sim = max((len(g) for g in groups), default=0)
    chords = sum(1 for g in groups if len(g) > 1)
    q = lambda p: durs[min(len(durs) - 1, int(len(durs) * p))]

    return dict(
        name=path.name, n=n, end=end, bpm=bpm, ppq=ppq,
        density=n / end, folded=folded, hit_rate=folded / end,
        repeat=repeat, repeat_rate=repeat / end, worst=worst,
        chords=chords, maxsim=groups_sim, onsets=len(groups),
        short=sum(1 for d in durs if d < 0.08) / n * 100,
        q10=q(0.1), q50=q(0.5), q90=q(0.9),
        lo=min(pitches), hi=max(pitches), shift=shift, off=off_key,
        clash=stats['clash'], dropped=stats['dropped'],
    )


def main() -> int:
    ap = argparse.ArgumentParser(description='对比多份转录 MIDI 的结构指标')
    ap.add_argument('midi', nargs='+', type=Path)
    ap.add_argument('--tracks', action='store_true', help='额外打印逐轨/逐通道音数')
    args = ap.parse_args()

    rows = [analyse(p) for p in args.midi]

    print('%-28s %6s %7s %7s %8s %7s %7s %6s %7s %6s' % (
        '文件', '音数', '时长s', '音/秒', '折叠后/s', '同键<.35', '同键最多',
        '同刻多', '极短%', '撞键/丢'))
    for r in rows:
        print('%-28s %6d %7.1f %7.1f %8.2f %7d %7d %6d %7.1f %6s' % (
            r['name'][:28], r['n'], r['end'], r['density'], r['hit_rate'],
            r['repeat'], r['worst'], r['maxsim'], r['short'],
            '%d/%d' % (r['clash'], r['dropped'])))

    print()
    print('%-28s %5s %5s %6s %6s %14s %12s' % (
        '文件', 'BPM', 'PPQ', '移调', '变化音', '时长分位10/50/90%', '音域'))
    for r in rows:
        print('%-28s %5.0f %5d %+6d %6d   %.3f/%.3f/%.3f %6d..%-5d' % (
            r['name'][:28], r['bpm'], r['ppq'], r['shift'], r['off'],
            r['q10'], r['q50'], r['q90'], r['lo'], r['hi']))

    if args.tracks:
        for p in args.midi:
            if p.suffix.lower() == '.score':
                continue
            print('\n==', p.name)
            for ti, data in enumerate(smf_tracks(p.read_bytes())):
                per = track_notes(data)
                if not per:
                    continue
                for ch, ps in sorted(per.items()):
                    print('   track %d  ch%-2d %5d 音  音域 %d..%d' % (
                        ti, ch, len(ps), min(ps), max(ps)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
