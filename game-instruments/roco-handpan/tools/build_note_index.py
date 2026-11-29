# -*- coding: utf-8 -*-
"""把手碟音库整理成「音符 → 采样」索引。

思路
----
Wwise bank 只存事件哈希、不存名字，事件名反查不通；但音频本身能自证：
S4 版 bank 里 9 个随机组 × 4 个变体 = 36 条，逐条测基频后正好等于
ROLEPLAY_MUSIC_CONF 的 9 个 note_number（45/52/53/55/57/59/60/62/64）。
所以按「测出来的音高」建索引，比按事件名更可靠。

输出 data/handpan_notes.json：
  {"notes": {"45": {"name": "A2", "role": "ding", "variants": [{wem, seconds, f0}...]}}}

用法：python tools/build_note_index.py
"""
from __future__ import annotations

import json
import sys
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
sys.path.insert(0, str(HERE))

from pitch_hps import estimate, nm, read  # noqa: E402

WAV = PROJECT / "out/wav"
S4_BANK_WEMS = PROJECT / "data/s4_bank_wems.json"

# ROLEPLAY_MUSIC_CONF[1001] 的 9 个音；45 是最低的「叮」（ding，中心音）
DING = 45


def main() -> int:
    if not S4_BANK_WEMS.is_file():
        print("缺少 data/s4_bank_wems.json，先跑 ../_toolchain/bank_extract.py --groups",
              file=sys.stderr)
        return 2
    groups = json.loads(S4_BANK_WEMS.read_text(encoding="utf-8"))
    # out/wav 是忽略产物，换机器常是空的；空着还往下跑会把 handpan_notes.json 写成空表
    if not any(WAV.glob("*.wav")):
        print(f"{WAV} 里没有 wav，先跑解码：\n"
              "  ../_toolchain/bank_extract.py --dump-wem out/wem\n"
              "  ../_toolchain/decode.py --src out/wem --dest out/wav",
              file=sys.stderr)
        return 2
    notes: dict[str, dict] = {}
    for item in groups["group_list"]:
        variants = []
        for wid in item["wems"]:
            path = WAV / f"{wid}.wav"
            if not path.is_file():
                continue
            x, sr = read(path)
            f0, _ = estimate(x, sr)
            name, midi = nm(f0)
            variants.append({
                "wem": wid,
                "seconds": round(len(x) / sr, 2),
                "f0": round(f0, 1),
                "midi_measured": round(midi, 2),
                "note": name,
            })
        if not variants:
            continue
        # 用中位数定音，避免个别样本测偏
        midi = int(round(float(np.median([v["midi_measured"] for v in variants]))))
        notes[str(midi)] = {
            "name": variants[0]["note"],
            "role": "ding" if midi == DING else "field",
            "spread_cents": round(float(np.ptp([v["midi_measured"] for v in variants])) * 100, 1),
            "variants": variants,
        }
    out = {
        "source_bank": "NRC/Content/NewRoco/WwiseAudio/Android/Interactive_Toy_Instrument.bnk",
        "note_count": len(notes),
        "variants_total": sum(len(n["variants"]) for n in notes.values()),
        "notes": dict(sorted(notes.items(), key=lambda kv: int(kv[0]))),
    }
    dest = PROJECT / "data/handpan_notes.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"{'MIDI':>5} {'音名':>5} {'角色':>5} {'变体':>4} {'音分误差':>8}  wem")
    for k, v in out["notes"].items():
        print(f"{k:>5} {v['name']:>5} {v['role']:>5} {len(v['variants']):>4} {v['spread_cents']:>8.0f}  "
              + ",".join(str(x["wem"]) for x in v["variants"]))
    print(f"\n{len(notes)} 个音 / {out['variants_total']} 个变体 → {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
