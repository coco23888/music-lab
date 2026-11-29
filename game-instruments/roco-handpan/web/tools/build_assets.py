# -*- coding: utf-8 -*-
"""把手碟研究目录里导出的采样，转成网页可用的 mp3 + 音符清单。

输入
----
  ../data/handpan_notes.json   音符 → 变体（wem id）
  ../out/wav/<wem>.wav         32kHz 立体声 16bit

输出
----
  assets/audio/m<midi>_<i>.mp3              9 音 × 4 变体 = 36 条，单声道 128k
  assets/notes.json                         前端用的音符清单（含键位、布局）

用法
----
  py -3.13 tools/build_assets.py            # 转码（已存在则跳过）
  py -3.13 tools/build_assets.py --force    # 强制重转
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
SRC = PROJECT.parent            # 手碟/ 研究侧（data、out 都在这层）
INDEX = SRC / "data" / "handpan_notes.json"
WAV_DIR = SRC / "out" / "wav"
OUT = PROJECT / "assets"
FFMPEG = Path(r"C:\ffmpeg\bin\ffmpeg.exe")

# 游戏里的键位（DEFAULT_BUTTON_CONF 215..223），大写
KEY_BY_NOTE = {60: "T", 64: "U", 62: "Y", 59: "K", 45: "B", 53: "G", 52: "F", 55: "H", 57: "J"}

# 布局：ring 0 = 中央 Ding，ring 1 = 内环高音 3 个，ring 2 = 外环低音 5 个
# angle 单位为度，0 = 正右，顺时针为负方向（SVG 的 y 轴向下，画的时候取 -angle）
LAYOUT = {
    45: (0, 0),
    # 内环：C4 D4 E4，避开外环音位
    60: (1, -30),
    62: (1, 90),
    64: (1, 210),
    # 外环：E3 F3 G3 A3 B3，从顶部开始每 72°
    52: (2, -90),
    53: (2, -18),
    55: (2, 54),
    57: (2, 126),
    59: (2, 198),
}


def convert(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            str(FFMPEG), "-y", "-loglevel", "error",
            "-i", str(src),
            "-ac", "1",            # 单声道：手碟独奏用不上立体声，前端按位置做定位
            "-ar", "44100",
            "-codec:a", "libmp3lame",
            "-b:a", "128k",
            "-map_metadata", "-1",
            str(dst),
        ],
        check=True,
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="已存在的 mp3 也重新转")
    args = ap.parse_args()

    if not INDEX.exists():
        print(f"找不到索引：{INDEX}", file=sys.stderr)
        return 1
    if not FFMPEG.exists():
        print(f"找不到 ffmpeg：{FFMPEG}", file=sys.stderr)
        return 1

    data = json.loads(INDEX.read_text(encoding="utf-8"))
    notes: list[dict] = []
    total = sum(len(v["variants"]) for v in data["notes"].values())
    done = 0

    for midi_s, info in sorted(data["notes"].items(), key=lambda kv: int(kv[0])):
        midi = int(midi_s)
        ring, angle = LAYOUT.get(midi, (2, 0))
        files: list[str] = []
        for i, variant in enumerate(info["variants"]):
            name = f"m{midi}_{i}.mp3"
            dst = OUT / "audio" / name
            if args.force or not dst.exists():
                wav = WAV_DIR / f"{variant['wem']}.wav"
                if not wav.exists():
                    print(f"缺 wav：{wav}", file=sys.stderr)
                    return 1
                convert(wav, dst)
            files.append(f"audio/{name}")
            done += 1
            print(f"[{done:2d}/{total}] {info['name']:3s} 变体{i}  {name}  {dst.stat().st_size // 1024} KB")

        notes.append({
            "midi": midi,
            "name": info["name"],
            "key": KEY_BY_NOTE.get(midi, "?"),
            "role": info.get("role", "field"),
            "seconds": round(info["variants"][0]["seconds"], 2),
            "ring": ring,
            "angle": angle,
            "files": files,
        })

    manifest = {
        "generated": date.today().isoformat(),
        "source": "Interactive_Toy_Instrument.bnk",
        "count": len(notes),
        "variants": total,
        "notes": notes,
    }
    (OUT / "notes.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    size = sum(f.stat().st_size for f in (OUT / "audio").glob("*.mp3"))
    print(f"\n完成：{len(notes)} 个音 / {total} 条采样 / 共 {size / 1024 / 1024:.1f} MB")
    print(f"清单：{OUT / 'notes.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
