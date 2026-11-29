# -*- coding: utf-8 -*-
"""2026-11-08 转换修复的回归：用**真正的生产输出**（autofit CLI 写出的 .score、网页 fit.js 经 Node）对照。

1. _match_sources 按移调后音高配对（以前按原音高，shift≠0 时同组键的时刻/力度对调）
2. 恰好 30 ms 的分组边界两边一致（按微秒取整）
3. 同组同音高去重留力度最大者，两边一致
4. 实验 contour 代价两边一致，且只改八度、不增删音
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
import autofit  # noqa: E402
import score_format  # noqa: E402
from test_autofit_midi import midi, off, on, tempo, track  # noqa: E402
from test_cross_language import NODE, run_js  # noqa: E402

# 降 B 大调（挑调 +2）：第一组 F3(力度 40) + G3(力度 120，晚 10 tick)，后面五个单音
COUNTER = midi([track([(0, on(53, v=40)), (10, on(55, v=120)), (470, off(53)), (0, off(55))]
                      + sum([[(0, on(p, v=90)), (480, off(p))] for p in (58, 63, 60, 62, 57)], []))])
# division 1000 + 500000 µs/拍 → 1 tick = 0.5 ms，60 tick 恰好 30 ms
BOUNDARY = midi([track([(0, tempo(500_000)), (0, on(53)), (60, on(55)), (60, on(57)),
                        (400, off(53)), (0, off(55)), (0, off(57))])], division=1000)
DUPVEL = midi([track([(0, on(60, 0, 40)), (480, off(60, 0))]),
               track([(10, on(60, 1, 120)), (470, off(60, 1))]),
               track([(0, on(64, 2, 90)), (480, off(64, 2))])])
WIDE = midi([track(sum([[(0, on(p)), (240, off(p))] for p in (72, 60, 74, 62, 76, 64, 79, 65, 81, 67)], []))])
# C4（力度 64）+ C5（力度 120）同一时刻：九音里 C 只有一个键（C4=60），C5 没有自己的八度，
# 折叠必然撞键。按「离键近的优先」应当留下 C4，丢掉 C5——即使 C5 更响。
CLASH = midi([track([(0, on(60, v=64)), (0, on(72, v=120)), (480, off(60)), (0, off(72))])])


def cli_rows(path: Path, *args: str):
    out = path.with_suffix(".score")
    subprocess.run([sys.executable, str(ROOT / "tools" / "autofit.py"), str(path), "-o", str(out), *args],
                   check=True, capture_output=True)
    sc = score_format.load(out)
    return [(round(r.beat * 60 / sc.bpm * 1000), r.midi, r.vel) for r in sc.rows]


class FitRegressionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        for name, data in {"counter": COUNTER, "boundary": BOUNDARY, "dupvel": DUPVEL, "wide": WIDE,
                           "clash": CLASH}.items():
            (cls.dir / f"{name}.mid").write_bytes(data)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_match_sources_uses_shifted_pitch(self):
        rows = cli_rows(self.dir / "counter.mid")
        # F3+2=G3 → 键 G3(55)，力度 40；G3+2=A3 → 键落 A2(45)，力度 120
        self.assertEqual(rows[0][:2], (0, 55))
        self.assertAlmostEqual(rows[0][2], 0.31, places=2)
        self.assertEqual(rows[1][1], 45)
        self.assertAlmostEqual(rows[1][2], 0.94, places=2)

    @unittest.skipUnless(NODE, "需要 node")
    def test_counter_example_same_as_web(self):
        py = cli_rows(self.dir / "counter.mid")
        js = run_js([{"kind": "midi", "path": str(self.dir / "counter.mid"), "simplify": "full"}])[0]
        self.assertEqual([(m, round(v, 2)) for _, m, v in py], [(m, v) for _, m, v in js["fitv"]])
        for (a, _, _), (b, _, _) in zip(py, js["fitv"]):
            self.assertLessEqual(abs(a - b), 1)

    def test_exact_30ms_boundary_groups(self):
        notes, _, _ = autofit.read_midi(self.dir / "boundary.mid")
        groups = autofit.cluster_notes(notes)
        self.assertEqual([[n.midi for n in g] for g in groups], [[53, 55], [57]])

    @unittest.skipUnless(NODE, "需要 node")
    def test_boundary_and_dupvel_same_as_web(self):
        for name in ("boundary", "dupvel", "wide"):
            for mode in ("full", "duet", "melody"):
                py = cli_rows(self.dir / f"{name}.mid", "--simplify", mode)
                js = run_js([{"kind": "midi", "path": str(self.dir / f"{name}.mid"), "simplify": mode}])[0]["fitv"]
                # .score 按 (拍位, 音) 排序，网页按组输出：按时刻排序后逐音比，时刻允许 1 ms 取整差
                py, js = sorted(py), sorted(js)
                self.assertEqual([(m, round(v, 2)) for _, m, v in py], [(m, v) for _, m, v in js], (name, mode))
                for (a, _, _), (b, _, _) in zip(py, js):
                    self.assertLessEqual(abs(a - b), 1)

    def test_duplicate_keeps_loudest(self):
        notes, _, _ = autofit.read_midi(self.dir / "dupvel.mid")
        g = autofit.cluster_notes(notes)[0]
        c4 = [n for n in g if n.midi == 60]
        self.assertEqual(len(c4), 1)
        self.assertAlmostEqual(c4[0].vel, 120 / 127)

    def test_clash_keeps_nearest_fold(self):
        """同键冲突留「离键近」的那个：C5 更响也照样丢，因为它本来就不在这个键上。"""
        rows = cli_rows(self.dir / "clash.mid")
        self.assertEqual([(m, round(v, 2)) for _, m, v in rows], [(60, 0.5)])
        path, stats = autofit.fit_sequence([[60, 72]], 0)
        self.assertEqual(path, [(60,)])          # 输出里不再有重复键
        self.assertEqual((stats["clash"], stats["dropped"]), (1, 1))

    @unittest.skipUnless(NODE, "需要 node")
    def test_clash_same_as_web(self):
        for name in ("clash", "wide"):
            for mode in ("full", "duet", "melody"):
                py = sorted(cli_rows(self.dir / f"{name}.mid", "--simplify", mode))
                got = run_js([{"kind": "midi", "path": str(self.dir / f"{name}.mid"),
                               "simplify": mode}])[0]
                js = sorted(got["fitv"])
                self.assertEqual([(m, round(v, 2)) for _, m, v in py], [(m, v) for _, m, v in js], (name, mode))
                # 每个时刻的键必须互不相同：这就是「没有沙沙声」的充要条件
                for _, group in __import__("itertools").groupby(js, key=lambda r: r[0]):
                    keys = [m for _, m, _ in group]
                    self.assertEqual(len(keys), len(set(keys)), (name, mode, keys))
        got = run_js([{"kind": "midi", "path": str(self.dir / "clash.mid"), "simplify": "full"}])[0]
        self.assertEqual(len(got["fit"]), 1)

    @unittest.skipUnless(NODE, "需要 node")
    def test_contour_same_as_web_and_keeps_notes(self):
        for c in ("0", "15", "40"):
            py = cli_rows(self.dir / "wide.mid", "--contour", c)
            js = run_js([{"kind": "midi", "path": str(self.dir / "wide.mid"), "simplify": "full",
                          "contour": float(c)}])[0]["fitv"]
            self.assertEqual([m for _, m, _ in py], [m for _, m, _ in js], c)
            self.assertEqual(len(py), 10)
            for (_, k, _), p in zip(py, (72, 60, 74, 62, 76, 64, 79, 65, 81, 67)):
                self.assertEqual((k - p) % 12, 0)   # 只换八度，不改音名（这条旋律全是自然音、挑调 0）


if __name__ == "__main__":
    unittest.main()
