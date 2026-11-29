# -*- coding: utf-8 -*-
"""按乐谱渲染手碟音频，并输出可直接照着按的按键序列。

乐谱格式：handpan-score 2（见 tools/score_format.py；必须有版本行和 # bpm）
------------------------------------
    <拍位> <音> [力度]
  音：可以写键位（T U Y K B G F H J）、音名（C4 / A3）或 MIDI（60）
  力度：0~1，省略按 1.0

例：
    0.0  T      # 第一拍按 T（C4）
    0.5  Y 0.8  # 半拍后按 Y（D4），轻一点

可用音（手碟 9 个音，别超范围）：
    45 A2(ding/最低)  52 E3  53 F3  55 G3  57 A3  59 B3  60 C4  62 D4  64 E4

输出
----
  out/render/<名字>.mp3       离线试听（把采样按谱混音，4 秒自然衰减）
  out/render/<名字>.keys.txt  按键序列：`等待毫秒<TAB>键`，给按键脚本用

用法
----
  python tools/play_score.py scores/twinkle.score          # 按谱里的 # bpm
  python tools/play_score.py scores/twinkle.score --bpm 80 # 显式覆盖
"""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
sys.path.insert(0, str(HERE))

from pitch_hps import read  # noqa: E402

FFMPEG = Path(r"C:\ffmpeg\bin\ffmpeg.exe")
WAV_DIR = PROJECT / "out/wav"
INDEX = PROJECT / "data/handpan_notes.json"

# 游戏里 9 个按键（DEFAULT_BUTTON_CONF 215~223）
KEY_BY_NOTE = {60: "T", 64: "U", 62: "Y", 59: "K", 45: "B", 53: "G", 52: "F", 55: "H", 57: "J"}
NOTE_BY_KEY = {v: k for k, v in KEY_BY_NOTE.items()}
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def parse_note(token: str) -> int | None:
    t = token.strip()
    if t.upper() in NOTE_BY_KEY:
        return NOTE_BY_KEY[t.upper()]
    if t.lstrip("-").isdigit():
        return int(t)
    if len(t) >= 2 and t[0].upper() in NAMES:
        i = 1
        if len(t) > 1 and t[1] == "#":
            i = 2
        try:
            return 12 * (int(t[i:]) + 1) + NAMES.index(t[:i].upper())
        except ValueError:
            return None
    return None


def load_score(path: Path):
    """读 handpan-score 2；返回 score_format.Score。"""
    import score_format

    try:
        return score_format.load(path)
    except score_format.ScoreError as exc:
        raise SystemExit(str(exc)) from exc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("score", type=Path)
    ap.add_argument("--bpm", type=float, default=None, help="覆盖谱里的 # bpm（默认按谱）")
    ap.add_argument("--seed", type=int, default=7, help="变体选择种子，固定后每次渲染一致")
    ap.add_argument("--name", default=None)
    args = ap.parse_args()

    index = json.loads(INDEX.read_text(encoding="utf-8"))["notes"]
    score = load_score(args.score)
    events = [(r.beat, r.midi, r.vel) for r in score.rows]
    bpm = args.bpm if args.bpm else score.bpm
    if not events:
        raise SystemExit("乐谱是空的")

    name = args.name or args.score.stem
    beat_sec = 60.0 / bpm
    rng = random.Random(args.seed)
    cache: dict[int, tuple[np.ndarray, int]] = {}

    span = max(b for b, _, _ in events) * beat_sec + 5.0
    tmp_sr = 44100
    mix = np.zeros(int(span * tmp_sr) + tmp_sr, dtype=np.float64)
    for beat, midi, vel in events:
        key = str(midi)
        if key not in index:
            raise SystemExit(f"{midi}（{NAMES[midi % 12]}{midi // 12 - 1}）不在手碟的 9 个音里")
        variant = rng.choice(index[key]["variants"])
        wem = variant["wem"]
        if wem not in cache:
            cache[wem] = read(WAV_DIR / f"{wem}.wav")
        data, sr = cache[wem]
        if sr != tmp_sr:
            n = int(len(data) * tmp_sr / sr)
            data = np.interp(np.linspace(0, len(data) - 1, n), np.arange(len(data)), data)
        start = int(beat * beat_sec * tmp_sr)
        end = min(len(mix), start + len(data))
        mix[start:end] += data[:end - start] * vel

    peak = np.max(np.abs(mix)) or 1.0
    if peak > 0.98:
        mix *= 0.98 / peak
    out_dir = PROJECT / "out/render"
    out_dir.mkdir(parents=True, exist_ok=True)
    wav_path = out_dir / f"{name}.wav"
    with wave.open(str(wav_path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(tmp_sr)
        f.writeframes((mix * 32767).astype("<i2").tobytes())
    mp3_path = out_dir / f"{name}.mp3"
    if FFMPEG.is_file():
        subprocess.run([str(FFMPEG), "-y", "-loglevel", "error", "-i", str(wav_path),
                        "-b:a", "160k", str(mp3_path)], check=True)

    # 按键序列：给宏/脚本人肉照着按
    keys = ["# 等待毫秒\t按键\t(音)"]
    prev = 0.0
    for beat, midi, _ in events:
        wait = int(round((beat - prev) * beat_sec * 1000))
        keys.append(f"{max(wait, 0):>6}\t{KEY_BY_NOTE[midi]}\t({NAMES[midi % 12]}{midi // 12 - 1})")
        prev = beat
    keys_path = out_dir / f"{name}.keys.txt"
    keys_path.write_text("\n".join(keys), encoding="utf-8")

    print(f"{len(events)} 个音 / {bpm:g} BPM / 时长 {span:.1f}s")
    print(f"  音频：{mp3_path if mp3_path.is_file() else wav_path}")
    print(f"  按键：{keys_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
