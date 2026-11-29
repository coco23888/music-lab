# -*- coding: utf-8 -*-
"""wem → wav / mp3 / flac。

.wem 是 Wwise Vorbis，ffmpeg 直接读不了，必须先过 vgmstream。
vgmstream 在 `_tools/vgmstream-win64/`（随仓库走，不走 PATH）；
ffmpeg 不进仓库，按 PATH → C:\\ffmpeg\\bin 找。

用法
----
  py decode.py --src out/wem --dest out/wav
  py decode.py --src out/wem --dest out/mp3 --format mp3
  py decode.py --src out/wem/123456.wem --dest out/wav        # 单文件也行
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import paths


def find_vgmstream() -> Path:
    if paths.VGMSTREAM.exists():
        return paths.VGMSTREAM
    hit = shutil.which("vgmstream-cli")
    if hit:
        return Path(hit)
    raise SystemExit(
        f"找不到 vgmstream-cli：{paths.VGMSTREAM}\n"
        "把它放进 _toolchain/_tools/vgmstream-win64/，或设 VGMSTREAM_CLI 环境变量")


def decode_one(src: Path, dest: Path, fmt: str, vgm: Path, ffm: Path | None) -> tuple[str, str]:
    """返回 (状态, 说明)。wav 只要 vgmstream；mp3/flac 再过一遍 ffmpeg。"""
    dest.mkdir(parents=True, exist_ok=True)
    if fmt == "wav":
        out = dest / f"{src.stem}.wav"
        r = subprocess.run([str(vgm), "-o", str(out), str(src)],
                           capture_output=True, text=True)
        return ("ok" if out.exists() else "fail", out.name if out.exists() else r.stderr.strip()[:200])

    if not ffm:
        return ("fail", "缺 ffmpeg")
    tmp = dest / f"{src.stem}.__tmp.wav"
    r = subprocess.run([str(vgm), "-o", str(tmp), str(src)], capture_output=True, text=True)
    if not tmp.exists():
        return ("fail", r.stderr.strip()[:200])
    out = dest / f"{src.stem}.{fmt}"
    r = subprocess.run([str(ffm), "-y", "-loglevel", "error", "-i", str(tmp), str(out)],
                       capture_output=True, text=True)
    tmp.unlink(missing_ok=True)
    if not out.exists():
        return ("fail", r.stderr.strip()[:200])
    return ("ok", out.name)


def collect(src: Path) -> list[Path]:
    if src.is_file():
        return [src]
    return sorted(p for p in src.iterdir() if p.suffix.lower() == ".wem")


def main() -> int:
    ap = argparse.ArgumentParser(description="wem → wav/mp3/flac")
    ap.add_argument("--src", type=Path, required=True, help="wem 文件或目录")
    ap.add_argument("--dest", type=Path, required=True, help="输出目录")
    ap.add_argument("--format", choices=("wav", "mp3", "flac"), default="wav")
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()

    files = collect(args.src)
    if not files:
        print(f"{args.src} 里没有 .wem", file=sys.stderr)
        return 2

    vgm = find_vgmstream()
    ffm = paths.ffmpeg() if args.format != "wav" else None
    if args.format != "wav" and not ffm:
        print("找不到 ffmpeg，只能出 wav", file=sys.stderr)
        return 2

    ok = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for state, note in pool.map(lambda f: decode_one(f, args.dest, args.format, vgm, ffm), files):
            if state == "ok":
                ok += 1
            else:
                print(f"  失败：{note}", file=sys.stderr)
    print(f"{ok}/{len(files)} → {args.dest}  ({args.format})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
