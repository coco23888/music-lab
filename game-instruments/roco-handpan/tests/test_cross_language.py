# -*- coding: utf-8 -*-
"""Python（tools/）与网页（web/*.js，经 Node）对同一批合成夹具的结果对照。没有 node 时跳过。"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autofit  # noqa: E402
import score_format  # noqa: E402
from test_autofit_midi import midi, melody, off, on, tempo, track  # noqa: E402

NODE = shutil.which("node")


def run_js(jobs):
    proc = subprocess.run([NODE, str(ROOT / "tests" / "web_harness.mjs")], input=json.dumps(jobs),
                          capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


FIXTURES = {
    "tempo_change": midi([track([(0, tempo(500_000)), (960, tempo(1_000_000))]), track(melody([60, 62, 64, 65]))]),
    "doubled": midi([track(melody([60, 62, 64, 65, 67])), track(melody([60, 62, 64, 65, 67], ch=1))]),
    "drums": midi([track(melody([60, 62, 64])), track(melody([35, 38, 42], ch=9))]),
    "two_channels": midi([track([(0, on(60, 0)), (240, on(60, 1)), (240, off(60, 0)), (480, off(60, 1))])]),
    "melody_over_accomp": midi([track([(0, on(64)), (0, on(72)), (480, off(64)), (0, off(72))])]),
    "late_tempo": midi([track([(480, tempo(1_000_000))] + melody([60, 62, 64]))]),
    "zero_tempo": midi([track([(0, tempo(0))] + melody([60, 62]))]),
    "unclosed": midi([track([(0, on(65, v=0)), (4, on(65)), (0, on(65)), (480, on(65, v=0))])]),
}
BAD = {
    "smpte": midi([track(melody([60]))], division=0xE728),
    "format2": midi([track(melody([60]))], fmt=2),
    "division0": midi([track(melody([60]))], division=0),
    "truncated": midi([track(melody([60, 62, 64]))])[:-10],
}


@unittest.skipUnless(NODE, "需要 node")
class CrossLanguageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        for name, data in {**FIXTURES, **BAD}.items():
            (cls.dir / f"{name}.mid").write_bytes(data)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_parse_matches(self):
        names = list(FIXTURES)
        js = run_js([{"kind": "midi", "path": str(self.dir / f"{n}.mid")} for n in names])
        for name, got in zip(names, js):
            with self.subTest(name):
                self.assertNotIn("error", got)
                notes, bpm, _ = autofit.read_midi(self.dir / f"{name}.mid")
                py = sorted([round(n.at * 1000), n.midi] for n in notes)
                self.assertEqual(sorted(got["notes"]), py)
                self.assertAlmostEqual(got["bpm"], round(bpm, 2), places=2)

    def test_keep_drums_option(self):
        got = run_js([{"kind": "midi", "path": str(self.dir / "drums.mid"), "opts": {"keepDrums": True}}])[0]
        self.assertEqual(len(got["notes"]), 6)

    def test_both_reject_bad_files(self):
        js = run_js([{"kind": "midi", "path": str(self.dir / f"{n}.mid")} for n in BAD])
        for name, got in zip(BAD, js):
            with self.subTest(name):
                self.assertIn("error", got)
                with self.assertRaises(autofit.MidiError):
                    autofit.read_midi(self.dir / f"{name}.mid")

    def test_melody_thinned_before_fold_both_sides(self):
        got = run_js([{"kind": "midi", "path": str(self.dir / "melody_over_accomp.mid"), "simplify": "melody"}])[0]
        self.assertEqual([m for _, m in got["fit"]], [60])     # C（原 C5）而不是伴奏 E4
        groups = autofit.thin_groups([[64, 72]], "melody")
        path, _ = autofit.fit_sequence(groups, 0)
        self.assertEqual(path, [(60,)])

    def test_score_text_same_on_both_sides(self):
        text = (ROOT / "scores" / "twinkle.score").read_text(encoding="utf-8")
        py = score_format.parse(text)
        got = run_js([{"kind": "score", "text": text}])[0]
        self.assertEqual(got["bpm"], py.bpm)
        beat = 60 / py.bpm
        self.assertEqual([r.midi for r in py.rows], [m for _, m in got["notes"]])
        for row, (ms, _) in zip(py.rows, got["notes"]):   # JS Math.round 与 Python round 的 .5 取整不同，允许 1 ms
            self.assertLessEqual(abs(row.beat * beat * 1000 - ms), 1)

    def test_score_rejections_same_on_both_sides(self):
        cases = {
            "no_magic": "# bpm: 96\n0 C4\n",
            "no_bpm": "# handpan-score 2\n0 C4\n",
            "bad_note": "# handpan-score 2\n# bpm: 96\n0 X9\n",
            "dup_bpm": "# handpan-score 2\n# bpm: 96\n# bpm: 90\n0 C4\n",
        }
        js = run_js([{"kind": "score", "text": t} for t in cases.values()])
        for (name, text), got in zip(cases.items(), js):
            with self.subTest(name):
                self.assertIn("error", got)
                with self.assertRaises(score_format.ScoreError):
                    score_format.parse(text)

    def test_js_export_parses_in_python(self):
        notes = [{"midi": 60, "time": 0, "dur": 0.5, "vel": 0.8}, {"midi": 64, "time": 0.5, "dur": 0.5, "vel": 0.8}]
        text = run_js([{"kind": "format", "notes": notes, "meta": {"title": "t", "bpm": 120}}])[0]["text"]
        score = score_format.parse(text)
        self.assertEqual((score.bpm, [(r.beat, r.midi) for r in score.rows]), (120, [(0, 60), (1, 64)]))

    def test_python_score_parses_in_js(self):
        text = score_format.dump(score_format.Score(bpm=90, title="x", rows=[score_format.Row(0, 60), score_format.Row(1.5, 62, 0.5)]))
        got = run_js([{"kind": "score", "text": text}])[0]
        self.assertEqual(got["notes"], [[0, 60], [1000, 62]])


if __name__ == "__main__":
    unittest.main()
