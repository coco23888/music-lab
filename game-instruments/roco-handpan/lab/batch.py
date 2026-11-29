"""批量转录：一个目录里所有音频跑成 MIDI，支持断点续跑与汇总表。

本地和租来的 Linux 卡上用法一样（run.py 内部已按 os.name 选 .venv/Scripts 或 .venv/bin）。

  py -3.13 lab/batch.py ../音乐 --backend muscriptor --model medium --out lab/out/batch
  python  lab/batch.py /root/data/music --backend muscriptor --model medium \
          --instruments acoustic_piano --proxy none --out /root/data/out

行为：
· 输出目录里已有同名 .mid 就跳过（改了参数要重跑就加 --force）；
· 一首失败不影响后面的，最后统一列出来；
· 每首单独一行写进 <out>/batch_report.csv，跑完直接排序看哪首最费时间。
"""

import argparse
import csv
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUN = HERE / "run.py"
SUFFIXES = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac", ".opus"}
FIELDS = ["file", "status", "seconds", "audio_sec", "notes", "realtime_x", "midi"]


def audio_files(folder: Path, recursive: bool = False) -> list[Path]:
    """默认只看这一层：音乐/ 下面常挂着整棵 rocomusic 快照，递归会把上千首混进来。"""
    walker = folder.rglob("*") if recursive else folder.glob("*")
    return sorted(p for p in walker if p.suffix.lower() in SUFFIXES and p.is_file())


def midi_stats(midi: Path) -> tuple[int, float]:
    """(音数, 谱面时长秒)。时长取最后一个音的结束，够用来算实时系数。"""
    sys.path.insert(0, str(ROOT / "tools"))
    import autofit as af
    try:
        notes, _, _ = af.read_midi(midi)
        return len(notes), (max(n.at + n.dur for n in notes) if notes else 0.0)
    except Exception:
        return 0, 0.0


def main() -> None:
    ap = argparse.ArgumentParser(description="批量音频转 MIDI（断点续跑）")
    ap.add_argument("folder", type=Path, help="音频目录（含子目录）")
    ap.add_argument("--backend", choices=["transkun", "muscriptor"], default="muscriptor")
    ap.add_argument("--model", default="medium", help="small / medium / large / 本地 safetensors 路径")
    ap.add_argument("--instruments", default="acoustic_piano",
                    help="默认原声钢琴；auto 才是自动检测（不推荐）。可逗号分隔多个")
    ap.add_argument("--dtype", help="float32（默认）/ float16（显存减半）")
    ap.add_argument("--device", default="auto", help="auto / cpu / cuda")
    ap.add_argument("--proxy", default="none", help="HF 下载代理；租的机器上一般传 none")
    ap.add_argument("--out", type=Path, required=True, help="输出目录（.mid 与 batch_report.csv）")
    ap.add_argument("--force", action="store_true", help="已有输出也重跑")
    ap.add_argument("--limit", type=int, help="只跑前 N 首（先试水用）")
    ap.add_argument("--recursive", action="store_true", help="连子目录一起跑（默认只看第一层）")
    args = ap.parse_args()

    if not args.folder.is_dir():
        sys.exit(f"不是目录：{args.folder}")
    files = audio_files(args.folder, args.recursive)
    if args.limit:
        files = files[:args.limit]
    if not files:
        sys.exit(f"{args.folder} 里没有可转的音频")
    args.out.mkdir(parents=True, exist_ok=True)
    report = args.out / "batch_report.csv"

    print(f"共 {len(files)} 首 → {args.out}")
    rows, done, skipped, failed = [], 0, 0, []
    started = time.time()
    for index, src in enumerate(files, 1):
        midi = args.out / (src.stem + ".mid")
        if midi.exists() and midi.stat().st_size > 0 and not args.force:
            skipped += 1
            n_skip, sec_skip = midi_stats(midi)
            rows.append({"file": src.name, "status": "skip", "seconds": 0,
                         "audio_sec": round(sec_skip, 1), "notes": n_skip,
                         "realtime_x": "", "midi": midi.name})
            print(f"[{index}/{len(files)}] 跳过（已有）{src.name}")
            continue

        cmd = [sys.executable, str(RUN), str(src), "--backend", args.backend,
               "-o", str(midi), "--no-score", "--device", args.device, "--proxy", args.proxy]
        if args.backend == "muscriptor":
            cmd += ["--instruments", args.instruments]
            if args.model:
                cmd += ["--model", args.model]
            if args.dtype:
                cmd += ["--dtype", args.dtype]

        print(f"[{index}/{len(files)}] {src.name}", flush=True)
        tick = time.time()
        with (args.out / (src.stem + ".log")).open("wb") as log:
            code = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=str(ROOT)).returncode
        cost = time.time() - tick

        if code != 0 or not midi.exists():
            failed.append(src.name)
            rows.append({"file": src.name, "status": "fail", "seconds": round(cost, 1),
                         "audio_sec": "", "notes": 0, "realtime_x": "", "midi": ""})
            print(f"    失败（{cost:.0f}s），日志看 {src.stem}.log")
            continue

        done += 1
        notes, audio_sec = midi_stats(midi)
        rows.append({"file": src.name, "status": "ok", "seconds": round(cost, 1),
                     "audio_sec": round(audio_sec, 1), "notes": notes,
                     "realtime_x": round(audio_sec / cost, 2) if cost > 0 and audio_sec else "",
                     "midi": midi.name})
        print(f"    完成 {cost:.0f}s，{notes} 音，{audio_sec/cost:.2f}x 实时" if cost > 0 and audio_sec
              else f"    完成 {cost:.0f}s，{notes} 音")

    with report.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    total = time.time() - started
    print(f"\n完成 {done} / 跳过 {skipped} / 失败 {len(failed)}，总耗时 {total/60:.1f} 分钟")
    if failed:
        print("失败列表：")
        for name in failed:
            print("  " + name)
    print(f"汇总表：{report}")
    if total > 0 and done:
        print(f"平均每首 {total/done/60:.1f} 分钟（{os.cpu_count()} 核 / device={args.device}）")


if __name__ == "__main__":
    main()
