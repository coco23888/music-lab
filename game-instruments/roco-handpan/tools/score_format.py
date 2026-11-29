# -*- coding: utf-8 -*-
"""手碟文本谱 `.score` 第 2 版：唯一的读写实现（Python 侧）。网页 web/io.js 实现同一规范。

规范（handpan-score 2）
----------------------
    # handpan-score 2          第一处非空行，必须一字不差（版本标记）
    # bpm: 96                  必须出现一次，正数
    # 其它注释                  第一条普通注释当标题
    <拍位> <音> [力度] [时值]

· 时间轴：拍位以 `# bpm` 为**唯一且恒定**的速度。原曲有变速时，转换器先按 tempo 图
  算出真实秒数，再写成 `秒 × bpm / 60`——变速已折进拍位，播放端只认这一个 bpm。
· 音：音名（C4 / F#3 / Bb4）、MIDI 数字、或键位字母 T Y U F G H J K B。
· 力度 0–1，缺省 1；时值单位是拍，缺省由播放端决定。
· 没有版本行或没有 bpm 的旧谱一律拒绝（`ScoreError`），不猜。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

MAGIC = "# handpan-score 2"
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
KEY_LETTER = {"T": 60, "Y": 62, "U": 64, "F": 52, "G": 53, "H": 55, "J": 57, "K": 59, "B": 45}
_NAME_RE = re.compile(r"^([A-Ga-g])([#b♯♭]?)(-?\d+)$")
_BPM_RE = re.compile(r"^#\s*bpm\s*[:：=]\s*([\d.]+)\s*$", re.I)


class ScoreError(ValueError):
    """不是合法的 handpan-score 2 文本。"""


@dataclass
class Row:
    beat: float
    midi: int
    vel: float = 1.0
    dur: float | None = None


@dataclass
class Score:
    bpm: float
    title: str = ""
    rows: list[Row] = field(default_factory=list)
    comments: list[str] = field(default_factory=list)


def note_to_midi(token: str) -> int | None:
    m = _NAME_RE.match(token)
    if m:
        acc = m.group(2)
        pc = _PC[m.group(1).upper()] + (1 if acc in ("#", "♯") else -1 if acc in ("b", "♭") else 0)
        return (int(m.group(3)) + 1) * 12 + pc
    if token.isdigit():
        return int(token)
    return KEY_LETTER.get(token.upper())


def pitch_name(midi: int) -> str:
    return f"{NAMES[midi % 12]}{midi // 12 - 1}"


def parse(text: str, source: str = "<text>") -> Score:
    lines = text.splitlines()
    nonblank = [l.strip() for l in lines if l.strip()]
    if not nonblank or nonblank[0] != MAGIC:
        raise ScoreError(f"{source}: 缺少版本行 `{MAGIC}`（旧版 .score 不再支持）")
    bpm = None
    title = ""
    comments: list[str] = []
    rows: list[Row] = []
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line == MAGIC:
            continue
        if line.startswith("#"):
            bm = _BPM_RE.match(line)
            if bm:
                if bpm is not None:
                    raise ScoreError(f"{source}:{number}: bpm 重复")
                bpm = float(bm.group(1))
                if not bpm > 0:
                    raise ScoreError(f"{source}:{number}: bpm 必须为正数")
                continue
            text_ = line.lstrip("#").strip()
            comments.append(text_)
            if not title and text_:
                title = text_
            continue
        parts = line.split("#", 1)[0].split()
        if len(parts) < 2 or len(parts) > 4:
            raise ScoreError(f"{source}:{number}: 音符行应为 <拍位> <音> [力度] [时值]")
        try:
            beat = float(parts[0])
            vel = float(parts[2]) if len(parts) > 2 else 1.0
            dur = float(parts[3]) if len(parts) > 3 else None
        except ValueError as exc:
            raise ScoreError(f"{source}:{number}: 数字解析失败") from exc
        midi = note_to_midi(parts[1])
        if midi is None:
            raise ScoreError(f"{source}:{number}: 认不出这个音 {parts[1]!r}")
        rows.append(Row(beat, midi, vel, dur))
    if bpm is None:
        raise ScoreError(f"{source}: 缺少 `# bpm: <数字>`")
    rows.sort(key=lambda r: (r.beat, r.midi))
    return Score(bpm, title, rows, comments)


def load(path: Path) -> Score:
    return parse(Path(path).read_text(encoding="utf-8"), Path(path).name)


def dump(score: Score) -> str:
    out = [MAGIC, f"# bpm: {score.bpm:g}"]
    if score.title:
        out.append(f"# {score.title}")
    out += [f"# {c}" for c in score.comments if c and c != score.title]
    for r in score.rows:
        line = f"{r.beat:.3f} {pitch_name(r.midi)} {r.vel:.2f}"
        if r.dur is not None:
            line += f" {r.dur:.3f}"
        out.append(line)
    return "\n".join(out) + "\n"
