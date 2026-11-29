"""音频 -> 九音谱 一键驱动。调用 lab/ 下两个转录后端，再走 tools/autofit.py。

两个后端的分工（详见 文档/05_音频转录.md §2、§3）：
  transkun   —— 只认「独奏原声钢琴」。混音里用它会漏音。
  muscriptor —— 整首混音、可指定乐器（voice / acoustic_piano / ...）。需要 HF token。

例：
  py -3.13 lab/run.py "卡农.flac" --backend transkun --score duet
  py -3.13 lab/run.py "某首歌.mp3" --backend muscriptor --instruments voice --model small --score melody
  py -3.13 lab/run.py --list-instruments        # 35 个乐器组的中英对照

`--instruments` 默认 acoustic_piano：留空（auto 检测）会把钢琴曲误拆成 drums + electric_bass，
实测 medium 也救不回来，所以默认值不能是「自动」。要自动检测必须显式写 `--instruments auto`。

只转 MIDI、不出谱，加 --no-score。
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                     # 手碟/
AUTOFIT = ROOT / "tools" / "autofit.py"

sys.path.insert(0, str(ROOT / "tools"))
import instruments                     # noqa: E402  35 个乐器组的中英对照

# 权重（1.6 GB）与 venv（0.8 GB）不进仓库，默认装在 F:/Test/tools/transcribe，
# 由 TRANSCRIBE_HOME 覆盖；没设就退回 lab/ 自身，老布局照旧能跑。
LAB_HOME = Path(os.environ.get("TRANSCRIBE_HOME") or HERE)

# Windows 是 .venv/Scripts/*.exe，Linux（租卡）是 .venv/bin/*；两边都要能跑。
# 一律用 python 解释器而不是 Scripts/muscriptor.exe：venv 一旦搬家，那个启动器
# 里写死的绝对路径就失效（实测 rc=1 无输出），`-m` 方式不受影响。
_BIN = "Scripts" if os.name == "nt" else "bin"
_EXE = ".exe" if os.name == "nt" else ""
VENV = {
    "transkun": LAB_HOME / "transkun" / ".venv" / _BIN / f"python{_EXE}",
    "muscriptor": LAB_HOME / "muscriptor" / ".venv" / _BIN / f"python{_EXE}",
}

# 这两个 env 在部分环境里指向一个死代理（10816），会把 HF 下载打成 502。
# 统一清掉，只留系统代理；需要走代理时用 --proxy 显式指定。
ENV_DROP = ("ALL_PROXY", "all_proxy", "HTTPS_PROXY", "HTTP_PROXY",
            "https_proxy", "http_proxy", "NO_PROXY", "no_proxy")

DEFAULT_PROXY = "http://127.0.0.1:7890"


def child_env(proxy: str | None) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ENV_DROP}
    if proxy:
        env["HTTPS_PROXY"] = env["HTTP_PROXY"] = proxy
        env["https_proxy"] = env["http_proxy"] = proxy
    return env


def to_wav(src: Path, out_dir: Path, sample_rate: int = 44100) -> Path:
    """统一转 44.1k 单文件 wav；已经是 wav 且采样率对得上就原样用。"""
    if src.suffix.lower() == ".wav":
        return src
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / (src.stem + ".wav")
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return dst
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        sys.exit("找不到 ffmpeg，无法转换音频格式")
    subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(src),
                    "-ar", str(sample_rate), "-ac", "2", str(dst)], check=True)
    return dst


def run_transkun(wav: Path, midi: Path, env: dict) -> None:
    exe = VENV["transkun"]
    if not exe.exists():
        sys.exit(f"transkun 没装好：{exe} 不存在，见 lab/README.md")
    cmd = [str(exe), "-m", "transkun.transcribe", str(Path(wav).resolve()), str(Path(midi).resolve())]
    print("运行:", " ".join(cmd[1:]))
    subprocess.run(cmd, check=True, cwd=str(LAB_HOME / "transkun"), env=env)


def local_weights(model: str) -> str:
    """`--model small` 若在 $TRANSCRIBE_HOME/_weights 下有本地权重就优先用，省得每次走 HF。

    HF 直连在本机会被代理打成 502（httpx/xet），所以权重是一次性 curl 下好的；
    目录里同时放 config.json，muscriptor 会自己读它。
    """
    p = LAB_HOME / "_weights" / ("muscriptor-" + model) / ("muscriptor-" + model + ".safetensors")
    if p.exists():
        print(f"用本地权重: {p}")
        return str(p)
    return model


def run_muscriptor(wav: Path, midi: Path, env: dict, model: str,
                   instruments: str | None, device: str, dtype: str | None = None) -> None:
    exe = VENV["muscriptor"]
    if not exe.exists():
        sys.exit(f"muscriptor 没装好：{exe} 不存在，见 lab/README.md")
    # 前一个 -m 是 python 的模块启动，后一个 -m 是 muscriptor 的模型参数，别混。
    # cwd 切到了 muscriptor/，相对路径会解析错位，一律传绝对路径
    cmd = [str(exe), "-m", "muscriptor", "transcribe", str(Path(wav).resolve()),
           "-m", local_weights(model), "-d", device, "-o", str(Path(midi).resolve())]
    if dtype:
        cmd += ["--dtype", dtype]
    if instruments:
        cmd += ["--instruments", instruments]
    print("运行:", " ".join(cmd[1:]))
    subprocess.run(cmd, check=True, cwd=str(LAB_HOME / "muscriptor"), env=env)


def midi_report(midi: Path) -> None:
    """转录完先算密度：单旋律 2-3 音/秒，整首混音 8+ 音/秒。见 文档/05 §3。"""
    sys.path.insert(0, str(ROOT / "tools"))
    import autofit as af

    notes, bpm, ppq = af.read_midi(midi)
    if not notes:
        print("!! 没有解析到音符，转录可能失败了")
        return
    dur = max(n.at + n.dur for n in notes)
    per_sec = len(notes) / dur if dur else 0
    pitches = sorted({n.midi for n in notes})
    print(f"\n=== {midi.name} ===")
    print(f"音数 {len(notes)}  时长 {dur:.1f}s  密度 {per_sec:.1f} 音/秒  bpm {bpm:.0f}")
    print(f"音域 MIDI {pitches[0]}..{pitches[-1]} 跨度 {pitches[-1]-pitches[0]} 半音  "
          f"不同音高 {len(pitches)}")
    if per_sec > 6:
        print("  ↑ 密度偏高：大概把伴奏一起转进来了。只勾一个乐器（voice / acoustic_piano）会好很多")
    elif per_sec > 3.5:
        print("  ↑ 钢琴独奏的正常范围（含和弦）")
    else:
        print("  ↑ 单旋律范围")


def main() -> None:
    if "--list-instruments" in sys.argv:
        print(instruments.table_text())
        return

    ap = argparse.ArgumentParser(description="音频转 MIDI，可选直接出九音谱")
    ap.add_argument("audio", type=Path, nargs="?", help="音频文件（wav/mp3/flac…）")
    ap.add_argument("--backend", choices=["transkun", "muscriptor"], required=True)
    ap.add_argument("-o", "--out", type=Path, help="输出 MIDI 路径")
    ap.add_argument("--model", default="small",
                    help="muscriptor 模型：small/medium/large，或本地 safetensors 路径"
                         "（HF 直连不通时用 curl 下好再指过来，见 README）")
    ap.add_argument("--dtype", help="muscriptor 权重精度：float32（默认）/float16（省一半显存，"
                                    "4G 卡跑 large 才需要）")
    ap.add_argument("--instruments", default="acoustic_piano",
                    help="音频里实际有的声部（可逗号分隔多个）；默认 acoustic_piano。"
                         "传 auto 才是自动检测（会误拆鼓/贝司），全表见 --list-instruments")
    ap.add_argument("--auto-instruments", action="store_true",
                    help="等价于 --instruments auto：让模型自己猜声部（不推荐）")
    ap.add_argument("--device", default="auto", help="muscriptor 设备：auto/cpu/cuda")
    ap.add_argument("--proxy", default=DEFAULT_PROXY, help="HF 下载代理，传 none 表示不用")
    ap.add_argument("--no-score", action="store_true", help="只转 MIDI，不出九音谱")
    ap.add_argument("--score", default="duet", choices=["full", "duet", "melody"],
                    help="出谱档位（网页播放器里另有 auto/clear/rich 三档智能编配，可随时切换）")
    ap.add_argument("--simplify", dest="score_alias", help="同 --score（兼容旧写法）")
    args = ap.parse_args()

    src = args.audio
    if src is None:
        ap.error("缺少音频文件（只想看乐器表就加 --list-instruments）")
    if not src.exists():
        sys.exit(f"音频不存在：{src}")

    target = "auto" if args.auto_instruments else (args.instruments or "").strip()
    if target.lower() in ("", "auto", "none"):
        target = ""
        print("声部：自动检测（不推荐——钢琴曲会被拆成 drums / electric_bass）")
    else:
        unknown = [n for n in target.split(",") if n.strip() and not instruments.is_known(n.strip())]
        if unknown:
            print("!! 不认识的声部：" + ", ".join(unknown)
                  + "\n   用 --list-instruments 看全表；仍然会原样传给模型，可能直接报错")
        print("声部：" + " / ".join(instruments.label(n.strip()) for n in target.split(",") if n.strip()))

    proxy = None if (args.proxy or "").lower() in ("", "none", "no") else args.proxy
    env = child_env(proxy)

    wav = to_wav(src, HERE / "_audio")
    midi = args.out or (HERE / "out" / (src.stem + f".{args.backend}.mid"))
    midi.parent.mkdir(parents=True, exist_ok=True)

    if args.backend == "transkun":
        run_transkun(wav, midi, env)
    else:
        run_muscriptor(wav, midi, env, args.model, target or None, args.device, args.dtype)

    if not midi.exists():
        sys.exit(f"转录没有产出 {midi}")
    midi_report(midi)

    if args.no_score:
        print(f"\nMIDI: {midi}")
        return

    mode = args.score_alias or args.score
    score = midi.with_suffix(".score")
    cmd = [sys.executable, str(AUTOFIT), str(midi), "--simplify", mode,
           "-o", str(score), "--title", src.stem]
    print("\n出谱:", " ".join(cmd[1:]))
    subprocess.run(cmd, check=True)
    print(f"\n九音谱: {score}")
    print("拖进 http://62.234.71.186:17276/ 就能听（导入在浏览器里算，不占服务器）")


if __name__ == "__main__":
    main()
