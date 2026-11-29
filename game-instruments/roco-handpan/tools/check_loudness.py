# -*- coding: utf-8 -*-
"""量一遍九音采样的电平，解释「有声音但很小」。

网页播放链是  采样 → 力度增益 → 音量条 → 压缩器 → 输出。
采样本身没归一化，峰值散在 -4.6 ~ -12.4 dBFS 之间，同一路下来单音只剩
-14 dBFS 上下；`web/audio.js` 因此在解码时量峰值、播放时按峰值归一
（PEAK_TARGET=0.95）。改采样、换采样、或者又觉得音量不对时，先跑这个看数。

    python tools/check_loudness.py
    python tools/check_loudness.py --dir web/assets/audio

依赖 ffmpeg（在 PATH 里即可）。没有 ffmpeg 时退化为「量不出来」，不会假装正常。
"""
from __future__ import annotations

import argparse
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_DIR = HERE.parent / "web" / "assets" / "audio"

# 播放端归一到 0.95（≈ -0.45 dBFS）。离得太远说明采样该重新导出了。
TARGET_DB = 20 * math.log10(0.95)
WARN_DB = 3.0


def measure(path: Path) -> tuple[float, float] | None:
    """返回 (mean_db, max_db)；ffmpeg 读不了就 None。"""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    text = proc.stderr or ""
    mean = re.search(r"mean_volume:\s*(-?[\d.]+) dB", text)
    peak = re.search(r"max_volume:\s*(-?[\d.]+) dB", text)
    if not mean or not peak:
        return None
    return float(mean.group(1)), float(peak.group(1))


def main() -> int:
    ap = argparse.ArgumentParser(description="检查九音采样电平")
    ap.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    args = ap.parse_args()

    folder = args.dir
    if not folder.is_dir():
        print(f"没有这个目录：{folder}", file=sys.stderr)
        return 2
    files = sorted(folder.glob("m*.mp3"))
    if not files:
        print(f"{folder} 里没有 m*.mp3", file=sys.stderr)
        return 2
    if shutil.which("ffmpeg") is None:
        print("没装 ffmpeg，量不了（不是「没问题」）。", file=sys.stderr)
        return 2

    print(f"{'文件':<12}{'平均':>9}{'峰值':>9}{'归一倍数':>11}")
    peaks: list[float] = []
    bad = 0
    for path in files:
        got = measure(path)
        if got is None:
            print(f"{path.name:<12}{'读不出':>9}")
            bad += 1
            continue
        mean_db, max_db = got
        linear = 10 ** (max_db / 20)
        raw = 0.95 / linear if linear > 0.02 else 1.0
        trim = min(4.5, raw)
        flag = "  ← 顶到归一上限" if raw > 4.5 else ""
        print(f"{path.name:<12}{mean_db:>8.1f}dB{max_db:>8.1f}dB{trim:>10.2f}x{flag}")
        peaks.append(max_db)

    if not peaks:
        print("\n一个都量不出来：ffmpeg 坏了或者文件不是音频。", file=sys.stderr)
        return 1

    low, high = min(peaks), max(peaks)
    print(f"\n峰值范围 {low:.1f} ~ {high:.1f} dBFS（跨度 {high - low:.1f} dB）")
    print(f"归一目标 {TARGET_DB:.1f} dBFS；跨度越大，同一力度敲不同变体的响度差越明显。")
    if high - low > WARN_DB * 2:
        print("建议：这批采样重新导一次，统一到 -1 dBFS，播放端就不用靠归一硬拉。")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
