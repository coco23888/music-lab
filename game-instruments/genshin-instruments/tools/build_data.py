# -*- coding: utf-8 -*-
"""生成 data/instruments.json 与 web/js/data.js（唯一数据源）。

键位与游戏一致：三排 7 键，上排最高音（Q 排）、中排（A 排）、下排最低音（Z 排）。
采样文件按「上排左起 → 下排右起」顺序编号，与上游分轨一致。
"""
import json
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(BASE, "data", "instruments.json")
JSDATA = os.path.join(BASE, "web", "js", "data.js")

# C 大调三排：上排 C5-B5，中排 C4-B4，下排 C3-B3
DIATONIC = [0, 2, 4, 5, 7, 9, 11]
SYL = ["do", "re", "mi", "fa", "so", "la", "ti"]
JIANPU = ["1", "2", "3", "4", "5", "6", "7"]
FLAT = {1: "♭2", 3: "♭3", 6: "♭6", 8: "♭7", 10: "♭7"}

STANDARD_21 = [72, 74, 76, 77, 79, 81, 83,
               60, 62, 64, 65, 67, 69, 71,
               48, 50, 52, 53, 55, 57, 59]
HORN_14 = [60, 62, 64, 65, 67, 69, 71, 48, 50, 52, 53, 55, 57, 59]
VOICE_14 = [72, 74, 76, 77, 79, 81, 83, 60, 62, 64, 65, 67, 69, 71]

KEYS_3X7 = ["QWERTYU", "ASDFGHJ", "ZXCVBNM"]
KEYS_2X7 = ["ASDFGHJ", "ZXCVBNM"]
KEYS_2X4 = ["ASDF", "ZXCV"]


def note(midi, idx=None, file=None):
    pc = midi % 12
    octave = midi // 12 - 1
    if pc in DIATONIC:
        deg = DIATONIC.index(pc)
        n = {"midi": midi, "name": "%s%d" % (["C", "D", "E", "F", "G", "A", "B"][deg], octave),
             "jianpu": JIANPU[deg], "syllable": SYL[deg], "dot": octave - 4}
    else:
        n = {"midi": midi, "name": "%s%d" % (["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"][pc], octave),
             "jianpu": FLAT.get(pc, "?"), "syllable": "", "dot": octave - 4}
    if file:
        n["file"] = file
    return n


def rows_of(midis, keysets, prefix_index=True):
    rows, per = [], 7 if len(keysets[0]) == 7 else 4
    for r, keys in enumerate(keysets):
        chunk = midis[r * per:(r + 1) * per]
        rows.append({"keys": keys, "notes": [note(m, file="%d.mp3" % (r * per + i)) for i, m in enumerate(chunk)]})
    return rows


def drum_rows():
    labels = ["1", "2", "3", "4", "5", "6", "7", "8"]
    out = []
    for r, keys in enumerate(KEYS_2X4):
        out.append({"keys": keys,
                    "notes": [{"midi": r * 4 + i, "name": labels[r * 4 + i], "jianpu": labels[r * 4 + i],
                               "syllable": "", "dot": 0, "file": "%d.mp3" % (r * 4 + i)} for i in range(4)]})
    return out


INSTR = [
    # id, 中文名, 英文名, 分类, 主色, 采样行, 持续音配置, 备注
    ("Lyre", "风物之诗琴", "Windsong Lyre", "strings", "#589990", rows_of(STANDARD_21, KEYS_3X7), None, ""),
    ("Vintage-Lyre", "老旧的诗琴", "Vintage Lyre", "strings", "#7FB363", rows_of(STANDARD_21, KEYS_3X7), None, ""),
    ("Zither", "镜花之琴", "Floral Zither", "strings", "#cdb68e", rows_of(STANDARD_21, KEYS_3X7), None, ""),
    ("Old-Zither", "镜花之琴·旧", "Old Zither", "strings", "#b8a98f", rows_of(STANDARD_21, KEYS_3X7), None, ""),
    ("Ukulele", "悠可琴", "Ukulele", "strings", "#6586d9", rows_of(STANDARD_21, KEYS_3X7), None, "实录音区比标称高八度"),
    ("HarmonicKey", "谐律键琴", "Harmonic Keys", "piano", "#dcb154", rows_of(STANDARD_21, KEYS_3X7), {"release": 0.5}, ""),
    ("LeapingSpiritPiano", "跃律琴", "Leaping Spirit Piano", "piano", "#58afb9", rows_of(STANDARD_21, KEYS_3X7), {"release": 0.3}, ""),
    ("LingeringEuphonia", "「余音」", "Lingering Euphonia", "strings", "#9288d3", rows_of(STANDARD_21, KEYS_3X7), None, ""),
    ("NightwindHorn", "晚风圆号", "Nightwind Horn", "brass", "#dbb361",
     [{"keys": "ASDFGHJ", "notes": [note(m, file="m%d.mp3" % m) for m in HORN_14[:7]]},
      {"keys": "ZXCVBNM", "notes": [note(m, file="m%d.mp3" % m) for m in HORN_14[7:]]}],
     {"release": 0.3, "minLength": 0.2}, "只有中、下两排"),
    ("Vodyanitsa", "沃雅妮莎之琴", "Vodyanitsa", "voice", "#4a9ede",
     [{"keys": "QWERTYU", "notes": [note(m, file="m%d.mp3" % m) for m in VOICE_14[:7]]},
      {"keys": "ASDFGHJ", "notes": [note(m, file="m%d.mp3" % m) for m in VOICE_14[7:]]}],
     {"release": 0.8}, "人声乐器 · 只有上、中两排 14 键"),
    ("DjemDjemDrum", "豪鼓", "Djem Djem Drum", "percussion", "#c9754a", drum_rows(), None, ""),
    ("DunDun", "聚聚鼓", "Dun Dun", "percussion", "#F99C55", drum_rows(), None, ""),
]


def main():
    insts = []
    for iid, name, en, fam, color, rows, sustain, note_text in INSTR:
        insts.append({
            "id": iid, "name": name, "nameEn": en, "family": fam, "color": color,
            "sustain": sustain, "rows": rows, "note": note_text,
            "count": sum(len(r["notes"]) for r in rows),
        })
    doc = {
        "game": "原神", "version": "7.2.0",
        "source": {
            "audio": "https://github.com/Specy/genshin-music (MIT, 游戏内实录分轨)",
            "fetchedBy": "tools/fetch_samples.py",
        },
        "instruments": insts,
    }
    os.makedirs(os.path.dirname(DATA), exist_ok=True)
    json.dump(doc, open(DATA, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    js = "// 由 tools/build_data.py 生成，勿手改\nwindow.GI_DATA = " + \
        json.dumps(doc, ensure_ascii=False, indent=1) + ";\n"
    open(JSDATA, "w", encoding="utf-8").write(js)
    print("乐器 %d，采样 %d 条" % (len(insts), sum(i["count"] for i in insts)))
    for i in insts:
        print("  %-22s %-12s %2d" % (i["id"], i["name"], i["count"]))


if __name__ == "__main__":
    main()
