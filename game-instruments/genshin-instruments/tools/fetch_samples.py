# -*- coding: utf-8 -*-
"""从上游仓库抓原神乐器采样（游戏内实录，非 pck 提取）。

来源: https://github.com/Specy/genshin-music  (MIT)
路径: src/lib/games/genshin/instruments/<Inst>/<file>

用法: python tools/fetch_samples.py [--force]
"""
import json
import os
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, "data", "samples")
RAW = "https://raw.githubusercontent.com/Specy/genshin-music/main/src/lib/games/genshin/instruments"

SEQ21 = ["%d.mp3" % i for i in range(21)]
SEQ8 = ["%d.mp3" % i for i in range(8)]
HORN = ["m%d.mp3" % m for m in (60, 62, 64, 65, 67, 69, 71, 48, 50, 52, 53, 55, 57, 59)]
VOICE = ["m%d.mp3" % m for m in (72, 74, 76, 77, 79, 81, 83, 60, 62, 64, 65, 67, 69, 71)]

FILES = {
    "Lyre": SEQ21, "Vintage-Lyre": SEQ21, "Zither": SEQ21, "Old-Zither": SEQ21,
    "Ukulele": SEQ21, "HarmonicKey": SEQ21, "LeapingSpiritPiano": SEQ21,
    "LingeringEuphonia": SEQ21, "NightwindHorn": HORN, "Vodyanitsa": VOICE,
    "DjemDjemDrum": SEQ8, "DunDun": SEQ8,
}


def grab(job):
    inst, fn, force = job
    d = os.path.join(OUT, inst)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, fn)
    if os.path.exists(p) and os.path.getsize(p) > 2000 and not force:
        return inst, fn, "skip"
    try:
        with urllib.request.urlopen("%s/%s/%s" % (RAW, inst, fn), timeout=60) as r:
            data = r.read()
        if len(data) < 2000:
            return inst, fn, "short"
        open(p, "wb").write(data)
        return inst, fn, len(data)
    except Exception as e:
        return inst, fn, "ERR %s" % e


def main():
    force = "--force" in sys.argv
    jobs = [(inst, fn, force) for inst, files in FILES.items() for fn in files]
    bad = []
    with ThreadPoolExecutor(max_workers=12) as ex:
        for inst, fn, r in ex.map(grab, jobs):
            if isinstance(r, str) and (r.startswith("ERR") or r == "short"):
                bad.append((inst, fn, r))

    total = 0
    for inst, files in FILES.items():
        d = os.path.join(OUT, inst)
        # 清掉不在清单里的旧文件
        for f in os.listdir(d):
            if f.endswith(".mp3") and f not in files:
                os.remove(os.path.join(d, f))
        got = [f for f in os.listdir(d) if f.endswith(".mp3")]
        size = sum(os.path.getsize(os.path.join(d, f)) for f in got)
        total += len(got)
        flag = "OK" if len(got) == len(files) else "缺 %d" % (len(files) - len(got))
        print("%-22s %2d/%2d %-6s %5.2f MB" % (inst, len(got), len(files), flag, size / 1e6))
    print("合计 %d 条" % total)
    for b in bad:
        print("失败", b)
    json.dump({"repo": "https://github.com/Specy/genshin-music",
               "license": "MIT (code)；音频为游戏内实录素材，仅本地研究使用",
               "path": "src/lib/games/genshin/instruments",
               "files": FILES},
              open(os.path.join(BASE, "data", "samples_source.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
