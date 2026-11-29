# -*- coding: utf-8 -*-
"""服务器实验曲库 API：只读、参数化、分页上限、中文分类、静态根不外泄、与社区曲库隔离。

小测试：用仓库 22 首样例临时建库起服务（总会跑）。
大库测试：有 /workspace/handpan-full-out/server/data 或 HANDPAN_EXPLIB_DATA 时对 22 万首真库跑。
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools' / 'corpus'))
sys.path.insert(0, str(ROOT / 'server'))
import build_server_db  # noqa: E402
import explib_server  # noqa: E402
from genres import GENRE_ZH  # noqa: E402

SAMPLES = ROOT / 'web' / 'experimental-samples'
ZH2KEY = {v: k for k, v in GENRE_ZH.items()}


def build_sample_data(tmp: Path) -> Path:
    man = json.loads((SAMPLES / 'manifest.json').read_text(encoding='utf-8'))
    src = tmp / 'src.sqlite'
    c = sqlite3.connect(src)
    c.execute('CREATE TABLE songs(id,title,byline,lib,lic,url,shift,notes,sec,tier,k,pc,o,r,c,nps,modes,dup,genres_zh)')
    c.execute('CREATE TABLE song_genres(id, genre_key)')
    for s in man['shards']:
        for r in json.loads((SAMPLES / 'catalog' / s['file']).read_text(encoding='utf-8')):
            m = r[10] or {}
            modes = r[11] if isinstance(r[11], str) else ','.join(r[11])
            g = r[13] if len(r) > 13 else ''
            c.execute('INSERT INTO songs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                      (r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], m.get('k'), m.get('pc'),
                       m.get('o'), m.get('r'), m.get('c'), m.get('nps'), modes, r[12], g or None))
            for zh in filter(None, (g or '').split('、')):
                c.execute('INSERT INTO song_genres VALUES (?,?)', (r[0], ZH2KEY.get(zh, 'other')))
    c.commit(); c.close()
    data = tmp / 'data'
    (data / 'experimental').mkdir(parents=True)
    os.symlink(SAMPLES / 'scores', data / 'experimental' / 'scores')
    build_server_db.main(['--src', str(src), '--genre-index', str(SAMPLES / 'genre_index.json'),
                          '--manifest', str(SAMPLES / 'manifest.json'), '--out', str(data / 'explib-server.sqlite')])
    return data


class Base(unittest.TestCase):
    data: Path = None

    @classmethod
    def start(cls, data: Path):
        cls.app = explib_server.App(data)
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), explib_server.make_handler(cls.app, ROOT / 'web'))
        cls.base = 'http://127.0.0.1:%d' % cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown(); cls.httpd.server_close()

    def get(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def j(self, path):
        st, body, _ = self.get(path)
        return st, json.loads(body)


class SampleServerTest(Base):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.start(build_sample_data(Path(cls.tmp.name)))

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass(); cls.tmp.cleanup()

    def test_meta_chinese_genres(self):
        st, m = self.j('/api/experimental/meta')
        self.assertEqual(st, 200)
        self.assertEqual(m['songs'], 22)
        self.assertTrue(m['genre_order'])
        for g in m['genre_order']:
            self.assertRegex(g['zh'], r'[\u4e00-\u9fff]')

    def test_page_and_cursor(self):
        st, d = self.j('/api/experimental/search?tier=all&limit=5')
        self.assertEqual((st, len(d['items']), d['total']), (200, 5, 22))
        ids = [x['id'] for x in d['items']]
        cur = d['next']
        while cur:
            _, d = self.j('/api/experimental/search?tier=all&limit=5&after=' + cur)
            ids += [x['id'] for x in d['items']]; cur = d['next']
            self.assertIsNone(d['total'])
        self.assertEqual(len(ids), 22); self.assertEqual(len(set(ids)), 22)

    def test_filters(self):
        _, d = self.j('/api/experimental/search?tier=A&lib=pdmx&limit=100')
        self.assertTrue(all(x['tier'] == 'A' and x['lib'] == 'pdmx' for x in d['items']))
        _, m = self.j('/api/experimental/meta')
        g = m['genre_order'][0]
        _, d = self.j('/api/experimental/search?tier=all&genre=' + g['key'])
        self.assertTrue(d['items'])
        self.assertTrue(all(g['zh'] in x['genres'] for x in d['items']))
        _, d = self.j('/api/experimental/search?tier=all&q=' + quote(g['zh']))
        self.assertTrue(all(g['zh'] in x['genres'] or g['zh'] in x['title'] for x in d['items']))
        self.assertTrue(d['items'])

    def test_text_search_title_and_composer(self):
        _, d = self.j('/api/experimental/search?tier=all&limit=100')
        first = d['items'][0]
        word = first['title'].split()[0][:6]
        _, r = self.j('/api/experimental/search?tier=all&q=' + quote(word))
        self.assertIn(first['id'], [x['id'] for x in r['items']])
        if first['by']:
            _, r = self.j('/api/experimental/search?tier=all&q=' + quote(first['by'][:5]))
            self.assertIn(first['id'], [x['id'] for x in r['items']])

    def test_rejects_and_injection(self):
        self.assertEqual(self.get('/api/experimental/search?tier=Z')[0], 400)
        self.assertEqual(self.get('/api/experimental/search?genre=x%27--')[0], 400)
        self.assertEqual(self.get('/api/experimental/search?after=garbage')[0], 400)
        self.assertEqual(self.get('/api/experimental/search?q=' + 'a' * 65)[0], 400)
        st, d = self.j('/api/experimental/search?tier=all&q=' + quote("' OR 1=1 --"))
        self.assertEqual((st, d['items']), (200, []))
        st, d = self.j('/api/experimental/search?tier=all&q=%25')
        self.assertEqual(d['items'], [])   # % 不是通配
        _, d = self.j('/api/experimental/search?tier=all&limit=100000')
        self.assertLessEqual(len(d['items']), explib_server.PAGE_MAX)
        self.assertEqual(self.get('/api/experimental/sql?q=select')[0], 404)

    def test_score_endpoint(self):
        _, d = self.j('/api/experimental/search?tier=all&limit=1')
        st, body, h = self.get('/api/experimental/score/%s/duetc' % d['items'][0]['id'])
        self.assertEqual(st, 200)
        self.assertTrue(body.startswith(b'# handpan-score'))
        self.assertEqual(self.get('/api/experimental/score/../../etc/passwd')[0], 404)
        self.assertEqual(self.get('/api/experimental/score/%s/evil' % d['items'][0]['id'])[0], 404)

    def test_static_root_does_not_leak(self):
        self.assertEqual(self.get('/index.html')[0], 200)
        self.assertEqual(self.get('/explib.js')[0], 200)
        for p in ('/experimental/manifest.json', '/experimental/explib.sqlite', '/serve.py',
                  '/x.jsonl', '/%2e%2e/server/explib_server.py', '/.git/config'):
            self.assertEqual(self.get(p)[0], 404, p)
        st, body, h = self.get('/api/experimental/meta')
        self.assertNotIn(b'provenance', body)

    def test_read_only(self):
        c = self.app.connect()
        with self.assertRaises(sqlite3.OperationalError):
            c.execute("DELETE FROM songs")
        c.close()
        req = urllib.request.Request(self.base + '/api/experimental/search', data=b'x', method='POST')
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        self.assertEqual(e.exception.code, 405)

    def test_community_library_untouched(self):
        # 社区曲库文件仍是静态、与 API 无关
        self.assertNotIn('experimental', (ROOT / 'web' / 'library.js').read_text(encoding='utf-8').lower())

    def test_client_has_no_full_db_path(self):
        js = (ROOT / 'web' / 'explib.js').read_text(encoding='utf-8')
        self.assertNotIn('sql-wasm', js); self.assertNotIn('explib.sqlite', js)
        self.assertIn('api/experimental/search', js)
        self.assertFalse((ROOT / 'web' / 'vendor' / 'sqljs').exists())


BIG = Path(os.environ.get('HANDPAN_EXPLIB_DATA', '/workspace/handpan-full-out/server/data'))


@unittest.skipUnless((BIG / 'explib-server.sqlite').exists(), '无全量服务器库')
class BigServerTest(Base):
    @classmethod
    def setUpClass(cls):
        cls.start(BIG)

    def timed(self, path, limit_s=1.5):
        t = time.monotonic(); st, d = self.j(path); dt = time.monotonic() - t
        self.assertEqual(st, 200, d); self.assertLess(dt, limit_s, path)
        return d

    def test_big_queries(self):
        d = self.timed('/api/experimental/search?tier=A')
        self.assertEqual(len(d['items']), 40); self.assertGreater(d['total'], 1000)
        d = self.timed('/api/experimental/search?tier=all&genre=classical')
        self.assertGreater(d['total'], 50000)
        self.timed('/api/experimental/search?tier=all&q=bach')
        self.timed('/api/experimental/search?tier=all&q=' + quote('古典'))
        self.timed('/api/experimental/search?tier=all&q=moonlight%20sonata')
        self.timed('/api/experimental/search?tier=all&genre=none&limit=100')
        d = self.timed('/api/experimental/search?tier=all&genre=jazz&lib=pdmx&q=river')
        self.assertTrue(all('爵士' in x['genres'] for x in d['items']))


if __name__ == '__main__':
    unittest.main()
