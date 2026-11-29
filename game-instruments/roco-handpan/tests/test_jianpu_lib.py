# -*- coding: utf-8 -*-
"""简谱曲库：索引/偏移读取/搜索排序。

不碰 46 MB 真库（var/jianpu 不入库），现场造一份三首歌的小库：
排序（完全命中 > 前缀 > 包含）、同名的可信度优先级、按偏移取正文、没装时不报错。
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))

import jianpu_lib as J  # noqa: E402


def build(root: Path, rows) -> None:
    """按 build_jianpu_lib.py 的口径写 data.jsonl + index.json。"""
    index = []
    offset = 0
    with (root / 'data.jsonl').open('wb') as fh:
        for i, row in enumerate(rows):
            row = dict(row, id=i)
            line = (json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')
            fh.write(line)
            index.append({
                'id': i, 'title': row['title'], 'status': row['status'],
                'n_notes': row['n_notes'], 'source': row['source'],
                'source_host': row['source_host'], 'tags': row.get('tags') or [],
                'off': offset, 'len': len(line),
            })
            offset += len(line)
    (root / 'index.json').write_text(
        json.dumps({'count': len(index), 'items': index}, ensure_ascii=False), encoding='utf-8')


ROWS = [
    {'title': '青花瓷', 'score': '1 5 5 3', 'status': 'ocr', 'n_notes': 334, 'source': 'a', 'source_host': 'qupu123'},
    {'title': '青花瓷', 'score': '5 5 3 2', 'status': 'ok', 'n_notes': 300, 'source': 'b', 'source_host': 'jp114'},
    {'title': '青花瓷之恋', 'score': '1 2 3', 'status': 'ocr', 'n_notes': 120, 'source': 'c', 'source_host': 'jianpujia'},
    {'title': '稻香', 'score': '3 2 1', 'status': 'ocr', 'n_notes': 385, 'source': 'd', 'source_host': 'qupu123',
     'tags': ['周杰伦']},
]


class LibraryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        build(self.root, ROWS)
        self.lib = J.Library(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_ready_and_total(self):
        self.assertTrue(self.lib.ready())
        self.assertEqual(self.lib.total(), 4)

    def test_search_ranking(self):
        hits = self.lib.search('青花瓷', 10)
        # 完全同名的排前面（同名的按可信度：ok 先于 ocr），包含的排最后
        self.assertEqual([h['title'] for h in hits], ['青花瓷', '青花瓷', '青花瓷之恋'])
        self.assertEqual(hits[0]['status'], 'ok')

    def test_prefix_beats_contains(self):
        hits = self.lib.search('青花', 10)
        self.assertEqual(hits[-1]['title'], '青花瓷之恋')

    def test_tag_search(self):
        self.assertEqual([h['title'] for h in self.lib.search('周杰伦', 5)], ['稻香'])

    def test_empty_query_returns_nothing(self):
        self.assertEqual(self.lib.search('', 10), [])
        self.assertEqual(self.lib.search('   ', 10), [])

    def test_get_reads_by_offset(self):
        row = self.lib.get(3)
        self.assertEqual(row['title'], '稻香')
        self.assertEqual(row['score'], '3 2 1')
        self.assertIsNone(self.lib.get(99))
        self.assertIsNone(self.lib.get(-1))

    def test_limit(self):
        self.assertEqual(len(self.lib.search('青花瓷', 1)), 1)

    def test_missing_library_is_not_an_error(self):
        empty = Path(self.tmp.name) / 'nope'
        lib = J.Library(empty)
        self.assertFalse(lib.ready())
        self.assertEqual(lib.total(), 0)
        self.assertEqual(lib.search('青花瓷'), [])
        self.assertIsNone(lib.get(0))

    def test_singleton(self):
        """每个 Handler 一份会把 8 MB 索引反复解析，必须全进程共用一个。"""
        J._lib = None
        a = J.library()
        b = J.library(object())
        self.assertIs(a, b)


FEATURED_ROWS = [
    # 同一首有两个版本：音数超上限的那个是伴奏一起被识别进来的，别选它
    {'title': '青花瓷', 'score': '1 5', 'status': 'ocr', 'n_notes': 1840, 'source': 'x', 'source_host': 'a'},
    {'title': '青花瓷', 'score': '1 5 5 3', 'status': 'ocr', 'n_notes': 334, 'source': 'y', 'source_host': 'b'},
    # 只有音高没有时值，听着像念经，精选里要跳过
    {'title': '稻香', 'score': '3 2 1', 'status': 'bare-numbers', 'n_notes': 385, 'source': 'z', 'source_host': 'c'},
    {'title': '孤勇者', 'score': '1 1 2', 'status': 'ocr', 'n_notes': 426, 'source': 'w', 'source_host': 'd'},
]


class FeaturedTest(unittest.TestCase):
    """空搜索给熟歌列表：曲库标题太杂，列前 N 条没人看得懂。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        build(root, FEATURED_ROWS)
        self.lib = J.Library(root)
        self._saved = J.FEATURED
        J.FEATURED = ['青花瓷', '稻香', '孤勇者', '没这首歌']

    def tearDown(self):
        J.FEATURED = self._saved
        self.tmp.cleanup()

    def test_order_follows_featured_list(self):
        got = [it['title'] for it in self.lib.featured(12)]
        self.assertEqual(got, ['青花瓷', '孤勇者'])

    def test_prefers_playable_length_version(self):
        """同名的 1840 音版本先命中（音数排序给了它），但 334 音的那个才弹得下来。"""
        hit = self.lib.featured(1)[0]
        self.assertEqual(hit['title'], '青花瓷')
        self.assertEqual(hit['n_notes'], 334)

    def test_skips_bare_numbers(self):
        self.assertNotIn('稻香', [it['title'] for it in self.lib.featured(12)])

    def test_cached(self):
        first = self.lib.featured(12)
        self.lib._items = []          # 索引坏掉也还能出结果，说明走的是缓存
        self.assertEqual(self.lib.featured(12), first)

    def test_missing_library(self):
        lib = J.Library(Path(self.tmp.name) / 'nope')
        self.assertEqual(lib.featured(12), [])


if __name__ == '__main__':
    unittest.main()
