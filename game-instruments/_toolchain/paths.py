# -*- coding: utf-8 -*-
"""路径约定：PAK 解包产物在哪、解码器在哪。

所有脚本只从这里取路径，不再各自 `parents[1]` 往上摸——
目录一搬（比如从 quickbms 下搬进 MusicResearch）也不会断。

覆盖方式：
  set ROCO_EXPORT_ROOT=F:\\别的地方\\AndroidExports
  set VGMSTREAM_CLI=D:\\vgmstream\\vgmstream-cli.exe
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

TOOLCHAIN = Path(__file__).resolve().parent

# vgmstream：.wem（Wwise Vorbis）只有它能解，ffmpeg 读不了
VGMSTREAM = Path(os.environ.get(
    "VGMSTREAM_CLI", TOOLCHAIN / "_tools/vgmstream-win64/vgmstream-cli.exe"))

# PAK 解包产物根。产物由 RocoClientToolkit/tools/pak/s4 生成
EXPORT_ROOT = Path(os.environ.get("ROCO_EXPORT_ROOT", r"F:\roco\UE4\quickbms\AndroidExports"))

# 正式服某一次导出里的 bank 目录（相对 EXPORT_ROOT）
BANK_SUBDIR = r"zhengshi/261101/NRC/Content/NewRoco/WwiseAudio/Android"

# 手碟用的 bank
HANDIPAN_BANK = "Interactive_Toy_Instrument.bnk"


def bank_dir(root: Path | str | None = None) -> Path:
    return Path(root or EXPORT_ROOT) / BANK_SUBDIR


def bank_path(name: str = HANDIPAN_BANK, root: Path | str | None = None) -> Path:
    return bank_dir(root) / name


def ffmpeg() -> Path | None:
    """ffmpeg 不在仓库里，按 PATH → 常见安装位置找。"""
    hit = shutil.which("ffmpeg")
    if hit:
        return Path(hit)
    for p in (r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\ffmpeg\ffmpeg.exe"):
        if Path(p).exists():
            return Path(p)
    return None
