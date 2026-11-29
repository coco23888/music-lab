# -*- coding: utf-8 -*-
"""手碟曲谱交换串的编解码（对应 文档/03_格式与播放.md §1）。

对外只有一种产出：**ROCOBOX-HP2**。网页、洛克工具箱、抓包工具箱、手碟 APP
全都收它，粘贴区四处通用。旧串 `ROCOM-HP1` 仍然能解开——历史消息里的、
别人手机里存的都还得打开——但不再生成。

格式（两套结构完全一样，只差头部字段）
------------------------------------
    ROCOBOX-HP2:  + base64( gzip( UTF-8 JSON ) )      ← 新
    ROCOM-HP1:    + base64( gzip( UTF-8 JSON ) )      ← 旧，只读

    {
      "schema": 2,                     # HP1 是 1
      "kind": "handpan-score",         # 仅 HP2；APP 硬校验
      "title": "卡农（三声部 · C 大调）",
      "credit": "来源说明",
      "bpm": 68, "ppq": 480,
      "notes": [[dt, dp, dur], ...]    # dt/dp 都是相对上一个音的差
    }

为什么用差分：音高只在 9 个值里来回跳，差分后绝大多数是 0/±2/±4，
gzip 压缩率比存绝对值高 30–40%。实测 248 音的曲子 704 字符，
微信一条消息装得下。

用法
----
    # .score → 一段可粘贴的串（默认 HP2）
    python tools/score_codec.py encode scores/canon.score --bpm 68 -o out/canon.hp2

    # 旧串 → .score（HP1 / HP2 都认，看前缀自动切换）
    python tools/score_codec.py decode out/canon.hp2 -o out/canon_roundtrip.score

    # 只打印（不写文件），方便直接复制
    python tools/score_codec.py encode scores/twinkle.score --bpm 96

    # 确实需要旧格式（给自己留档）时显式指定
    python tools/score_codec.py encode scores/twinkle.score --format hp1
"""
from __future__ import annotations

import argparse
import base64
import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from canon_build import HANDPAN, name_of, parse_name  # noqa: E402,F401

HP2_PREFIX = "ROCOBOX-HP2:"
HP2_PREFIX_RAW = "ROCOBOX-HP2J:"     # 无 CompressionStream 时的降级：不压缩
HP1_PREFIX = "ROCOM-HP1:"
HP1_PREFIX_RAW = "ROCOM-HP1J:"
HP2_KIND = "handpan-score"

# 兼容旧调用点：不写 format 时给的就是 HP2
PREFIX = HP2_PREFIX
PREFIX_RAW = HP2_PREFIX_RAW

PPQ = 480
BASE_MIDI = 60                  # 第一个音的 dp 相对 C4


def load_score(path: Path) -> tuple[str, list[tuple[float, int, float]], float]:
    """读 handpan-score 2，返回 (标题, [(拍位, 音高, 力度)], bpm)。"""
    import score_format

    score = score_format.load(path)
    return score.title or path.stem, [(r.beat, r.midi, r.vel) for r in score.rows], score.bpm


def encode(title: str, rows: list[tuple[float, int, float]],
           bpm: float = 68.0, credit: str = "", compress: bool = True,
           fmt: str = "hp2") -> str:
    """拍位 → tick。谱里拍位是「拍」，tick 按 PPQ 折算。

    fmt="hp2"（默认，给所有端）× 或 "hp1"（旧格式，只给自己留档）。
    """
    tick_per_beat = PPQ
    prev_t = prev_m = 0
    notes = []
    for beat, midi, _vel in rows:
        t = round(beat * tick_per_beat)
        notes.append([t - prev_t, midi - (prev_m if notes else BASE_MIDI), tick_per_beat])
        prev_t, prev_m = t, midi

    hp2 = fmt == "hp2"
    payload = {
        "schema": 2 if hp2 else 1,
        "title": title,
        "credit": credit,
        "bpm": round(bpm, 2),
        "ppq": PPQ,
        "notes": notes,
    }
    if hp2:
        payload["kind"] = HP2_KIND
    prefix, prefix_raw = ((HP2_PREFIX, HP2_PREFIX_RAW) if hp2 else (HP1_PREFIX, HP1_PREFIX_RAW))

    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if compress:
        return prefix + base64.b64encode(gzip.compress(blob, 9)).decode("ascii")
    return prefix_raw + base64.b64encode(blob).decode("ascii")


def unwrap(text: str) -> dict:
    """剥前缀 + 解压 + 校验版本，返回 payload。两套都认。"""
    text = text.strip()
    zipped = True
    body = None
    for prefix, is_zip in ((HP2_PREFIX, True), (HP2_PREFIX_RAW, False),
                           (HP1_PREFIX, True), (HP1_PREFIX_RAW, False)):
        if text.startswith(prefix):
            body = "".join(text[len(prefix):].split())
            zipped = is_zip
            break
    if body is None:
        raise ValueError("前缀不对，要 ROCOBOX-HP2: / ROCOM-HP1: 及其不压缩版本")
    if not body:
        raise ValueError("串是空的")
    try:
        raw = base64.b64decode(body, validate=True)
        if zipped:
            raw = gzip.decompress(raw)
        payload = json.loads(raw.decode("utf-8"))
    except Exception as err:  # noqa: BLE001
        raise ValueError(f"解不开（base64/gzip/JSON 其中一步失败）：{err}") from err

    schema = payload.get("schema")
    if schema == 2:
        if payload.get("kind") != HP2_KIND:
            raise ValueError("schema=2 但不是 handpan-score")
    elif schema != 1:
        raise ValueError(f"版本不支持：schema={schema}")
    return payload


def decode(text: str) -> tuple[dict, list[tuple[float, int, float]]]:
    payload = unwrap(text)
    ppq = payload.get("ppq") or PPQ

    # 解码时不静默折叠：超出九音就报错停下，免得让人以为谱子是对的
    rows, t, m = [], 0, BASE_MIDI
    for i, (dt, dp, _dur) in enumerate(payload["notes"]):
        t += dt
        m += dp
        if m not in HANDPAN:
            raise ValueError(f"第 {i + 1} 个音 {name_of(m)} 超出九音范围")
        rows.append((t / ppq, m, 0.85))
    return payload, rows


def main() -> int:
    ap = argparse.ArgumentParser(description="手碟谱交换串编解码（默认 HP2，HP1 只读）")
    ap.add_argument("action", choices=["encode", "decode"])
    ap.add_argument("path", type=Path)
    ap.add_argument("-o", "--out", type=Path, default=None)
    ap.add_argument("--bpm", type=float, default=None, help="覆盖谱里的 # bpm")
    ap.add_argument("--credit", default="")
    ap.add_argument("--format", choices=["hp2", "hp1"], default="hp2",
                    help="encode 用哪种前缀；默认 hp2（所有端统一收这个）")
    ap.add_argument("--no-compress", action="store_true", help="用不压缩的降级格式")
    args = ap.parse_args()

    if args.action == "encode":
        title, rows, score_bpm = load_score(args.path)
        text = encode(title, rows, args.bpm or score_bpm, args.credit,
                      not args.no_compress, args.format)
        print(f"曲目     : {title}")
        print(f"音符     : {len(rows)}")
        print(f"格式     : {args.format.upper()}")
        print(f"编码长度 : {len(text)} 字符")
        print()
        print(text)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text + "\n", encoding="utf-8")
            print()
            print(f"已写入   : {args.out}")
        return 0

    text = args.path.read_text(encoding="utf-8") if args.path.exists() else str(args.path)
    payload, rows = decode(text)
    fmt = "HP2" if payload.get("schema") == 2 else "HP1（旧）"
    print(f"曲目     : {payload['title']}")
    print(f"格式     : {fmt}")
    print(f"BPM      : {payload['bpm']}   PPQ: {payload['ppq']}")
    print(f"音符     : {len(rows)}")
    if args.out:
        lines = [f"# {payload['title']}（由 score_codec 解码）", ""]
        for beat, midi, vel in rows:
            lines.append(f"{beat:<8.3f} {name_of(midi):<5} {vel:.2f}")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"已写入   : {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
