# -*- coding: utf-8 -*-
"""实验曲库：中文分类映射、SQLite 目录、与社区曲库隔离（数据层）。"""
from __future__ import annotations

import json
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "corpus"))
from genres import GENRE_ZH, parse_genres, zh_joined  # noqa: E402


class GenreMapTest(unittest.TestCase):
    def test_chinese_names(self):
        self.assertEqual(GENRE_ZH["classical"], "古典")
        self.assertEqual(GENRE_ZH["folk"], "民谣")
        self.assertEqual(GENRE_ZH["soundtrack"], "影视原声")
        self.assertEqual(GENRE_ZH["rbfunksoul"], "节奏布鲁斯")

    def test_split_composite(self):
        self.assertEqual(parse_genres("classical-folk"), ["classical", "folk"])
        self.assertEqual(zh_joined(["classical", "folk"]), "古典、民谣")

    def test_unknown_to_other(self):
        self.assertEqual(parse_genres("blues,classical"), ["other", "classical"])


class ExpLibSqliteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = ROOT / "web" / "experimental" / "explib.sqlite"
        cls.man = ROOT / "web" / "experimental" / "manifest.json"
        cls.gi = ROOT / "web" / "experimental" / "genre_index.json"

    @unittest.skipUnless((ROOT / "web" / "experimental" / "explib.sqlite").exists(), "无完整实验包")
    def test_db_query_chinese_genre(self):
        con = sqlite3.connect(self.db); self.addCleanup(con.close)
        n = con.execute("select count(*) from songs").fetchone()[0]
        self.assertGreater(n, 200000)
        row = con.execute(
            "select s.title, s.genres_zh from songs s "
            "join song_genres g on g.id=s.id where g.genre_key='folk' limit 1"
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertIn("民谣", row[1])
        # 筛选不返回英文键给「显示」列
        zh = con.execute("select genres_zh from songs where genres_zh is not null limit 20").fetchall()
        for (g,) in zh:
            self.assertNotRegex(g, r"[a-z]{4,}")  # 不应出现 classical 等英文

    @unittest.skipUnless((ROOT / "web" / "experimental" / "genre_index.json").exists(), "无 genre_index")
    def test_genre_index_zh_only_labels(self):
        gi = json.loads(self.gi.read_text(encoding="utf-8"))
        for item in gi["order"]:
            self.assertEqual(item["zh"], GENRE_ZH[item["key"]])
            self.assertNotEqual(item["zh"], item["key"])

    def test_samples_fields_compatible(self):
        man = json.loads((ROOT / "web" / "experimental-samples" / "manifest.json").read_text(encoding="utf-8"))
        self.assertIn("genres", man["fields"])
        self.assertEqual(man["fields"][-1], "genres")
        for s in man["shards"]:
            rows = json.loads((ROOT / "web" / "experimental-samples" / "catalog" / s["file"]).read_text(encoding="utf-8"))
            for r in rows:
                self.assertEqual(len(r), 14)
                # genres 是中文或空，不是英文键
                if r[13]:
                    self.assertNotIn("classical", r[13])


class IsolationTest(unittest.TestCase):
    def test_explib_not_mixed_into_library_js(self):
        lib = (ROOT / "web" / "library.js").read_text(encoding="utf-8")
        self.assertNotIn("experimental", lib)
        self.assertIn("songs/index.json", lib)
        exp = (ROOT / "web" / "explib.js").read_text(encoding="utf-8")
        self.assertIn("api/experimental/search", exp)
        self.assertNotIn("sql-wasm", exp)
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn("社区曲库", html)
        self.assertIn("btn-exp", html)
        self.assertIn("explib.js", html)


if __name__ == "__main__":
    unittest.main()
