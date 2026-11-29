# -*- coding: utf-8 -*-
"""把内置曲目（assets/scores/*.score）编译成内置数据 builtin.js。

APP 内嵌页和抓包工具箱都读同一份 `assets/scores/builtin.js`：
`window.HANDPAN_BUILTIN = [{id,title,bpm,seconds,notes:[[t,midi,dur,vel],…]}]`

解析口径与 `web/io.js` 的 `parseScore` 保持一致（同一份 .score 在网页和 APP 里必须得到同样的音）：
- 第一行必须是 `# handpan-score 2`
- `# bpm: N`；缺省时用 index.json 的 bpm
- 数据行 `<拍位> <音> [力度] [时值(拍)]`，力度缺省 1、时值缺省 0.9 拍
- time = 拍位 × 60/bpm，dur = 时值 × 60/bpm

用法：py -3.13 web/tools/build_builtin.py          # 写入
      py -3.13 web/tools/build_builtin.py --check  # 只校验是否最新
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEB = HERE.parent
SCORES = WEB / "assets" / "scores"
OUT = SCORES / "builtin.js"

MAGIC = "# handpan-score 2"
DUR_DEFAULT_BEATS = 0.9
STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


class ScoreError(Exception):
    pass


def to_midi(name: str) -> int:
    s = name.strip()
    if not s:
        raise ScoreError("空音名")
    letter = s[0].upper()
    if letter not in STEPS:
        raise ScoreError(f"认不出这个音 {name}")
    i, semi = 1, STEPS[letter]
    while i < len(s) and s[i] in "#b":
        semi += 1 if s[i] == "#" else -1
        i += 1
    try:
        octave = int(s[i:])
    except ValueError:
        raise ScoreError(f"认不出这个音 {name}") from None
    midi = 12 * (octave + 1) + semi
    if not 0 <= midi <= 127:
        raise ScoreError(f"音高越界 {name}")
    return midi


def parse_score(text: str, bpm_fallback: float | None) -> tuple[str, float, list[list[float]]]:
    lines = text.splitlines()
    first = next((l.strip() for l in lines if l.strip()), "")
    if first != MAGIC:
        raise ScoreError(f"第一行应为「{MAGIC}」")

    bpm: float | None = None
    title = ""
    rows: list[tuple[float, int, float, float | None]] = []
    for index, raw in enumerate(lines, 1):
        line = raw.strip()
        at = f"第 {index} 行"
        if not line or line == MAGIC:
            continue
        if line.startswith("#"):
            body = line.lstrip("#").strip()
            if body.lower().startswith("bpm:"):
                if bpm is not None:
                    raise ScoreError(f"{at}：bpm 重复")
                bpm = float(body.split(":", 1)[1].strip())
                if bpm <= 0:
                    raise ScoreError(f"{at}：bpm 必须为正数")
            elif not title and body:
                title = body.split("（")[0].split("(")[0].split("：")[0].strip()
            continue
        parts = line.split("#")[0].split()
        if not 2 <= len(parts) <= 4:
            raise ScoreError(f"{at}：应为 <拍位> <音> [力度] [时值]")
        beat_pos = float(parts[0])
        midi = to_midi(parts[1])
        vel = 1.0 if len(parts) < 3 else float(parts[2])
        dur = None if len(parts) < 4 else float(parts[3])
        if dur is not None and dur <= 0:
            raise ScoreError(f"{at}：时值必须为正数")
        rows.append((beat_pos, midi, vel, dur))

    if bpm is None:
        bpm = bpm_fallback
    if not bpm or bpm <= 0:
        raise ScoreError("缺少「# bpm: 数字」")
    beat = 60.0 / bpm
    notes = []
    for beat_pos, midi, vel, dur in rows:
        d = (dur if dur is not None else DUR_DEFAULT_BEATS) * beat
        notes.append([
            round(beat_pos * beat, 4),
            midi,
            round(d, 4),
            round(min(1.0, max(0.05, vel)), 3),
        ])
    notes.sort(key=lambda n: (n[0], n[1]))
    return title, bpm, notes


def build() -> str:
    index = json.loads((SCORES / "index.json").read_text(encoding="utf-8"))
    items = []
    for entry in index["scores"]:
        path = SCORES / entry["file"]
        text = path.read_text(encoding="utf-8-sig")
        title, bpm, notes = parse_score(text, entry.get("bpm"))
        seconds = max((n[0] + n[2] for n in notes), default=0.0)
        items.append({
            "id": entry["id"],
            "title": entry.get("title") or title or entry["id"],
            "bpm": round(bpm, 2),
            "seconds": round(seconds, 2),
            "notes": notes,
        })

    payload = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
    head = (
        "/* 自动生成，别手改 —— py -3.13 web/tools/build_builtin.py\n"
        " * 内置曲目：网页、APP 内嵌页、抓包工具箱共用这一份。\n"
        " * notes 每项是 [起音秒, midi, 时值秒, 力度]。\n"
        " * 想换曲子就改 assets/scores/*.score 和 index.json，再跑一次脚本。\n"
        " */\n"
    )
    return head + "window.HANDPAN_BUILTIN = " + payload + ";\n"


def main() -> int:
    text = build()
    if "--check" in sys.argv:
        old = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if old != text:
            print("需要更新：" + str(OUT.relative_to(WEB)))
            return 1
        print("已是最新：" + str(OUT.relative_to(WEB)))
        return 0
    OUT.write_text(text, encoding="utf-8", newline="\n")
    count = text.count("[")
    print(f"已写入 {OUT.relative_to(WEB)}（{len(text) / 1024:.1f} KB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
