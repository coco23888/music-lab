# -*- coding: utf-8 -*-
"""autofit 的 MIDI 边界回归测试（纯标准库，夹具在临时目录现场合成，不入库外部 MIDI）。

运行：python -m unittest discover -s tests -v
"""
from __future__ import annotations

import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import autofit  # noqa: E402


def vlq(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.insert(0, (n & 0x7F) | 0x80)
        n >>= 7
    return bytes(out)


def track(events: list[tuple[int, bytes]]) -> bytes:
    body = b"".join(vlq(d) + e for d, e in events) + b"\x00\xff\x2f\x00"
    return b"MTrk" + struct.pack(">I", len(body)) + body


def midi(tracks: list[bytes], fmt: int = 1, division: int = 480) -> bytes:
    return b"MThd" + struct.pack(">IHHH", 6, fmt, len(tracks), division) + b"".join(tracks)


def on(p, ch=0, v=80):
    return bytes([0x90 | ch, p, v])


def off(p, ch=0):
    return bytes([0x80 | ch, p, 0])


def tempo(us):
    return b"\xff\x51\x03" + us.to_bytes(3, "big")


def melody(pitches, ch=0, step=480):
    ev = []
    for p in pitches:
        ev += [(0, on(p, ch)), (step, off(p, ch))]
    return ev


class AutofitMidiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def run_cli(self, path, *args):
        out = self.dir / (path.stem + ".score")
        proc = subprocess.run([sys.executable, str(ROOT / "tools" / "autofit.py"), str(path), "-o", str(out), *args],
                              capture_output=True, text=True)
        return proc, out

    def score_rows(self, out):
        rows = [l.split() for l in out.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")]
        return [(float(a), b) for a, b, *_ in rows]

    def test_tempo_map_seconds(self):
        # 120 BPM 两拍后变 60 BPM：第 4 个音应在 2.0 s（旧代码只取首个 tempo → 1.5 s）
        f = self.write("t.mid", midi([track([(0, tempo(500_000)), (960, tempo(1_000_000))]),
                                      track(melody([60, 62, 64, 65]))]))
        notes, bpm, _ = autofit.read_midi(f)
        self.assertEqual(bpm, 120)
        self.assertAlmostEqual(notes[3].at, 2.0, places=6)

    def test_score_beats_and_bpm_header(self):
        f = self.write("t.mid", midi([track([(0, tempo(500_000))] + melody([60, 62, 64]))]))
        proc, out = self.run_cli(f)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("# bpm: 120", out.read_text(encoding="utf-8"))
        self.assertEqual(self.score_rows(out), [(0.0, "C4"), (1.0, "D4"), (2.0, "E4")])

    def test_doubled_tracks_stay_aligned(self):
        f = self.write("d.mid", midi([track(melody([60, 62, 64, 65, 67])),
                                      track(melody([60, 62, 64, 65, 67], ch=1))]))
        proc, out = self.run_cli(f)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual([b for _, b in self.score_rows(out)], ["C4", "D4", "E4", "F3", "G3"])
        self.assertEqual([a for a, _ in self.score_rows(out)], [0.0, 1.0, 2.0, 3.0, 4.0])

    def test_drums_skipped_by_default(self):
        data = midi([track(melody([60, 62, 64])), track(melody([35, 38, 42], ch=9))])
        f = self.write("dr.mid", data)
        self.assertEqual(sorted({n.midi for n in autofit.read_midi(f)[0]}), [60, 62, 64])
        kept = autofit.read_midi(f, skip_channels=frozenset())[0]
        self.assertEqual(len(kept), 6)

    def test_melody_thinned_before_fold(self):
        # 旋律 C5 叠伴奏 E4：旧逻辑折叠后取最高 → E4（伴奏）；新逻辑应保留 C
        f = self.write("m.mid", midi([track([(0, on(64)), (0, on(72)), (480, off(64)), (0, off(72))])]))
        proc, out = self.run_cli(f, "--simplify", "melody")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual([b for _, b in self.score_rows(out)], ["C4"])

    def test_running_status_and_vel0(self):
        ev = [(0, on(60)), (480, bytes([60, 0])), (0, bytes([64, 80])), (480, bytes([64, 0]))]
        notes = autofit.read_midi(self.write("r.mid", midi([track(ev)])))[0]
        self.assertEqual([(round(n.at, 3), n.midi) for n in notes], [(0.0, 60), (0.5, 64)])

    def test_same_pitch_two_channels_paired_per_channel(self):
        ev = [(0, on(60, 0)), (240, on(60, 1)), (240, off(60, 0)), (480, off(60, 1))]
        notes = autofit.read_midi(self.write("o.mid", midi([track(ev)])))[0]
        self.assertEqual([(round(n.at, 3), round(n.dur, 3)) for n in notes], [(0.0, 0.5), (0.25, 0.75)])

    def test_orphan_off_and_unclosed_note(self):
        # GiantMIDI 里 28 首的形态：孤立 vel0 + 同 tick 重复 note-on（其中一个永不关闭）
        ev = [(0, on(65, v=0)), (4, on(65)), (0, on(65)), (480, on(65, v=0))]
        notes = autofit.read_midi(self.write("u.mid", midi([track(ev)])))[0]
        self.assertEqual(len(notes), 2)

    def test_rejects_smpte_format2_truncated_zero_tempo(self):
        smpte = midi([track(melody([60]))], division=0xE728)
        with self.assertRaises(autofit.MidiError):
            autofit.read_midi(self.write("s.mid", smpte))
        with self.assertRaises(autofit.MidiError):
            autofit.read_midi(self.write("f2.mid", midi([track(melody([60]))], fmt=2)))
        good = midi([track(melody([60, 62, 64]))])
        with self.assertRaises(autofit.MidiError):
            autofit.read_midi(self.write("tr.mid", good[:-10]))
        notes, bpm, _ = autofit.read_midi(self.write("z.mid", midi([track([(0, tempo(0))] + melody([60]))])))
        self.assertEqual((len(notes), bpm), (1, 120))


if __name__ == "__main__":
    unittest.main()


class ScoreFormatTest(unittest.TestCase):
    def test_repo_scores_are_v2(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import score_format
        for path in sorted((ROOT / "scores").glob("*.score")) + sorted((ROOT / "web/assets/scores").glob("*.score")):
            with self.subTest(path.name):
                self.assertGreater(len(score_format.load(path).rows), 0)

    def test_play_score_bpm_precedence(self):
        import play_score
        src = (ROOT / "tools" / "play_score.py").read_text(encoding="utf-8")
        self.assertIn("bpm = args.bpm if args.bpm else score.bpm", src)
        score = play_score.load_score(ROOT / "scores" / "twinkle.score")
        self.assertEqual(score.bpm, 96)
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "old.score"
            old.write_text("# 旧谱\n# bpm: 96\n0 C4\n", encoding="utf-8")
            with self.assertRaises(SystemExit):
                play_score.load_score(old)

    def test_fit_check_uses_shared_reader(self):
        import fit_check
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "t.mid"
            f.write_bytes(midi([track([(0, tempo(500_000)), (960, tempo(1_000_000))]),
                                track(melody([60, 62, 64, 65])), track(melody([35], ch=9))]))
            events, _ = fit_check.read_midi_events(f)
        self.assertEqual([(round(b, 3), m) for b, m in events], [(0, 60), (1, 62), (2, 64), (4, 65)])
