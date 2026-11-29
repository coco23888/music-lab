# -*- coding: utf-8 -*-
"""实验曲库数据完整性：manifest → 分片 → 每条每种策略的 .score 存在、能解析、全部落在九个键上。

默认检查仓库自带的 web/experimental-samples/；若 web/experimental/（完整包）存在，再按固定步长抽查
（EXPLIB_FULL=1 时逐条全查，较慢）。
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import score_format  # noqa: E402

KEYS = {45, 52, 53, 55, 57, 59, 60, 62, 64}


def check(testcase, root: Path, step: int):
    man = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    fields = man["fields"]
    testcase.assertEqual(fields[:3], ["id", "title", "by"])
    total = 0; seen = set(); checked = 0
    present = None   # 只下了 core 包时只有 duetc：以第一条实际存在的策略为准，之后每条都必须齐全
    for s in man["shards"]:
        rows = json.loads((root / "catalog" / s["file"]).read_text(encoding="utf-8"))
        testcase.assertEqual(len(rows), s["n"], s["file"])
        for i, r in enumerate(rows):
            testcase.assertEqual(len(r), len(fields))
            sid = r[0]
            testcase.assertNotIn(sid, seen); seen.add(sid)
            testcase.assertEqual(r[3], s["lib"]); testcase.assertEqual(r[9], s["tier"])
            total += 1
            if (total - 1) % step:
                continue
            if present is None:
                present = [m for m in r[fields.index("modes")]
                           if (root / "scores" / sid[:2] / f"{sid}.{m}.score").exists()]
                testcase.assertIn(r[fields.index("modes")][0], present)
            for mode in present:
                p = root / "scores" / sid[:2] / f"{sid}.{mode}.score"
                testcase.assertTrue(p.exists(), p)
                sc = score_format.load(p)
                testcase.assertTrue(sc.rows, p)
                testcase.assertTrue({row.midi for row in sc.rows} <= KEYS, p)
                checked += 1
    testcase.assertEqual(total, man["songs"])
    for v in json.dumps(man, ensure_ascii=False), :
        testcase.assertNotIn("/workspace/", v)
    return total, checked


class ExpLibDataTest(unittest.TestCase):
    def test_samples(self):
        root = ROOT / "web" / "experimental-samples"
        total, checked = check(self, root, 1)
        self.assertGreaterEqual(total, 10)
        self.assertEqual(checked, total * 4)
        for p in root.rglob("*.json"):
            self.assertNotIn("/workspace/", p.read_text(encoding="utf-8"))

    @unittest.skipUnless((ROOT / "web" / "experimental" / "manifest.json").exists(), "没有解压完整实验包")
    def test_full_pack(self):
        step = 1 if os.environ.get("EXPLIB_FULL") else 97
        total, checked = check(self, ROOT / "web" / "experimental", step)
        print(f"\n完整包 {total} 首，抽查 {checked} 个 .score", file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
