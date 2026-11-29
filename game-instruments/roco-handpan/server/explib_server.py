# -*- coding: utf-8 -*-
"""手碟 · 九音 —— 自部署服务器：静态网页 + 实验曲库只读查询 API（仅 Python 标准库）。

  python3 server/explib_server.py --data /srv/handpan/data [--host 127.0.0.1] [--port 8777]

data 目录（不在网页静态根里）：
  explib-server.sqlite        Release 资产 explib-server.sqlite.gz 解压
  experimental/scores/xx/<id>.<策略>.score   Release core 包解压（只要 scores/，可不要 catalog/）

对外只有：
  GET /                                静态网页（web/ 目录；拒绝 experimental/、*.sqlite、*.jsonl 等）
  GET /api/experimental/meta           小 JSON：首数、算法、策略、中文分类表
  GET /api/experimental/search?q=&lib=&tier=&genre=&limit=40&after=<游标>
                                       一页（limit ≤ 100，默认 40），keyset 分页
  GET /api/experimental/score/<16位hex id>/<策略>   单个谱文件
没有任意 SQL、没有任意路径。SQLite 每请求只读打开（mode=ro + query_only），查询超时中断。
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import sqlite3
import sys
import time
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

WEB = Path(__file__).resolve().parent.parent / 'web'
ID_RE = re.compile(r'^[0-9a-f]{16}$')
MODES = ('duetc', 'duet', 'full', 'melody')
LIBS = ('pdmx', 'giant')
TIERS = ('A', 'B', 'C')
PAGE_DEFAULT, PAGE_MAX = 40, 100
Q_MAX = 64
QUERY_SECONDS = 2.0
# 静态根里不给的东西（完整包误解压进 web/ 时也不外泄目录/原始数据）
DENY_STATIC = re.compile(r'(^|/)(experimental/|\.)|\.(sqlite|db|gz|jsonl|zip|py|cmd|ps1)$', re.I)
COLS = 's.id,s.title,s.byline,s.lib,s.lic,s.url,s.shift,s.notes,s.sec,s.tier,s.k,s.pc,s.o,s.r,s.c,s.nps,s.modes,s.genres_zh,s.sk'


class BadRequest(Exception):
    pass


def trigrams(term: str) -> list[str]:
    return sorted({term[i:i + 3] for i in range(len(term) - 2)})


def fts_quote(t: str) -> str:
    return '"' + t.replace('"', '""') + '"'


def build_query(params: dict, genre_keys: set[str]):
    """返回 (base_sql_without_order, args, use_genre)。全部用户值都走 ? 参数。"""
    def one(name):
        v = params.get(name, [''])
        return (v[0] if v else '').strip()

    lib, tier, genre, q = one('lib') or 'all', one('tier') or 'all', one('genre') or 'all', one('q')
    if lib not in LIBS + ('all',):
        raise BadRequest('lib')
    if tier not in TIERS + ('all',):
        raise BadRequest('tier')
    if genre not in genre_keys and genre not in ('all', 'none'):
        raise BadRequest('genre')
    if len(q) > Q_MAX:
        raise BadRequest('q too long')
    where, args = [], []
    if genre not in ('all', 'none'):
        frm = 'song_genres s0 JOIN songs s ON s.id = s0.id'
        where.append('s0.genre_key = ?'); args.append(genre)
        p = 's0'
    else:
        frm = 'songs s'
        p = 's'
        if genre == 'none':
            where.append("IFNULL(s.genres_zh, '') = ''")
    if lib != 'all':
        where.append(f'{p}.lib = ?'); args.append(lib)
    if tier != 'all':
        where.append(f'{p}.tier = ?'); args.append(tier)
    terms = [t for t in q.lower().split() if t][:6]
    grams = []
    for t in terms:
        grams.extend(trigrams(t))
        # 最终校验：子串必须真出现（参数化 instr，非 LIKE 拼接）
        where.append("instr(lower(s.title || ' ' || IFNULL(s.byline,'') || ' ' || IFNULL(s.genres_zh,'')), ?) > 0")
        args.append(t)
    if grams:  # ≥3 字的词先用 trigram 索引缩小候选
        where.append('s.rid IN (SELECT rowid FROM songs_fts WHERE songs_fts MATCH ?)')
        args.append(' AND '.join(fts_quote(g) for g in sorted(set(grams))))
    return frm, p, where, args


def decode_after(raw: str):
    if not raw:
        return None
    try:
        sk, sid = json.loads(base64.urlsafe_b64decode(raw.encode() + b'==').decode('utf-8'))
    except Exception:
        raise BadRequest('after')
    if not isinstance(sk, str) or not isinstance(sid, str) or not ID_RE.match(sid) or len(sk) > 1000:
        raise BadRequest('after')
    return sk, sid


def encode_after(sk: str, sid: str) -> str:
    return base64.urlsafe_b64encode(json.dumps([sk, sid], ensure_ascii=False).encode()).decode().rstrip('=')


class App:
    def __init__(self, data: Path):
        self.db_path = data / 'explib-server.sqlite'
        self.scores = data / 'experimental' / 'scores'
        if not self.db_path.is_file():
            raise SystemExit(f'找不到 {self.db_path}（Release 资产 explib-server.sqlite.gz 解压到 data 目录）')
        with self.connect() as c:
            self.meta = {k: json.loads(v) for k, v in c.execute('SELECT k, v FROM meta')}
            self.genres = [{'key': k, 'zh': zh, 'n': n} for k, zh, n in
                           c.execute('SELECT key, zh, n FROM genres ORDER BY ord')]
        self.genre_keys = {g['key'] for g in self.genres}

    def connect(self) -> sqlite3.Connection:
        c = sqlite3.connect(f'file:{self.db_path}?mode=ro', uri=True, timeout=1.0, check_same_thread=False)
        c.execute('PRAGMA query_only = 1')
        deadline = time.monotonic() + QUERY_SECONDS
        c.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10000)
        return c

    def meta_json(self) -> dict:
        m = dict(self.meta)
        m['genre_order'] = self.genres
        m['page_max'] = PAGE_MAX
        m['engine'] = 'server-sqlite'
        return m

    def search(self, params: dict) -> dict:
        frm, p, where, args = build_query(params, self.genre_keys)
        try:
            limit = int((params.get('limit') or [PAGE_DEFAULT])[0])
        except ValueError:
            raise BadRequest('limit')
        limit = max(1, min(PAGE_MAX, limit))
        after = decode_after((params.get('after') or [''])[0])
        w_page = list(where); a_page = list(args)
        if after:
            w_page.append(f'({p}.sk, {p}.id) > (?, ?)'); a_page.extend(after)
        sql_where = (' WHERE ' + ' AND '.join(w_page)) if w_page else ''
        sql = f'SELECT {COLS} FROM {frm}{sql_where} ORDER BY {p}.sk, {p}.id LIMIT ?'
        c = self.connect()
        try:
            try:
                rows = c.execute(sql, a_page + [limit + 1]).fetchall()
            except sqlite3.OperationalError as e:
                if 'interrupt' in str(e):
                    return {'error': '查询超时，请加关键词或分类缩小范围', 'items': [], 'total': None}
                raise
            total = None
            if not after:  # 只在第一页数总数；超时就不给
                try:
                    cw = (' WHERE ' + ' AND '.join(where)) if where else ''
                    total = c.execute(f'SELECT COUNT(*) FROM {frm}{cw}', args).fetchone()[0]
                except sqlite3.OperationalError:
                    total = None
        finally:
            c.close()
        more = len(rows) > limit
        rows = rows[:limit]
        items = [{
            'id': r[0], 'title': r[1], 'by': r[2], 'lib': r[3], 'lic': r[4], 'url': r[5], 'shift': r[6],
            'notes': r[7], 'sec': r[8], 'tier': r[9],
            'm': {'k': r[10], 'pc': r[11], 'o': r[12], 'r': r[13], 'c': r[14], 'nps': r[15]},
            'modes': (r[16] or 'duetc').split(','), 'genres': r[17] or '',
        } for r in rows]
        nxt = encode_after(rows[-1][18], rows[-1][0]) if more and rows else None
        return {'items': items, 'next': nxt, 'total': total}

    def score_path(self, sid: str, mode: str) -> Path | None:
        if not ID_RE.match(sid) or mode not in MODES:
            return None
        f = self.scores / sid[:2] / f'{sid}.{mode}.score'
        return f if f.is_file() else None


def make_handler(app: App, web: Path):
    class Handler(SimpleHTTPRequestHandler):
        server_version = 'handpan-explib'
        sys_version = ''

        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(web), **kw)

        def log_message(self, fmt, *args):
            sys.stderr.write('%s %s\n' % (self.log_date_time_string(), fmt % args))

        def send_json(self, obj, status=200):
            body = json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.send_error(HTTPStatus.METHOD_NOT_ALLOWED)
        do_PUT = do_DELETE = do_PATCH = do_POST

        def do_HEAD(self):
            if self.path.startswith('/api/'):
                return self.send_error(HTTPStatus.METHOD_NOT_ALLOWED)
            if not self.static_ok():
                return self.send_error(HTTPStatus.NOT_FOUND)
            return super().do_HEAD()

        def static_ok(self) -> bool:
            path = urlsplit(self.path).path
            return not DENY_STATIC.search(path.lstrip('/')) and '..' not in path

        def do_GET(self):
            u = urlsplit(self.path)
            if u.path.startswith('/api/'):
                return self.api(u)
            if not self.static_ok():
                return self.send_error(HTTPStatus.NOT_FOUND)
            return super().do_GET()

        def api(self, u):
            try:
                if u.path == '/api/experimental/meta':
                    return self.send_json(app.meta_json())
                if u.path == '/api/experimental/search':
                    return self.send_json(app.search(parse_qs(u.query, keep_blank_values=True, max_num_fields=12)))
                m = re.match(r'^/api/experimental/score/([0-9a-f]{16})/([a-z]+)$', u.path)
                if m:
                    f = app.score_path(m.group(1), m.group(2))
                    if not f:
                        return self.send_json({'error': 'not found'}, 404)
                    data = f.read_bytes()
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/plain; charset=utf-8')
                    self.send_header('Content-Length', str(len(data)))
                    self.send_header('Cache-Control', 'public, max-age=86400')
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.end_headers()
                    return self.wfile.write(data)
                return self.send_json({'error': 'not found'}, 404)
            except BadRequest as e:
                return self.send_json({'error': 'bad parameter: ' + str(e)}, 400)
            except Exception as e:  # 不回传内部细节
                self.log_message('api error %r', e)
                return self.send_json({'error': 'server error'}, 500)
    return Handler


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--data', required=True, help='含 explib-server.sqlite 与 experimental/scores 的目录（不要放在 web/ 下）')
    ap.add_argument('--host', default='127.0.0.1', help='默认只绑本机，公网请走 Nginx 反向代理')
    ap.add_argument('--port', type=int, default=8777)
    ap.add_argument('--web', default=str(WEB))
    a = ap.parse_args(argv)
    data, web = Path(a.data).resolve(), Path(a.web).resolve()
    if data == web or web in data.parents:
        print('data 目录不能放在网页静态根下面', file=sys.stderr)
        return 2
    app = App(data)
    httpd = ThreadingHTTPServer((a.host, a.port), make_handler(app, web))
    httpd.daemon_threads = True
    print(f'手碟 · 九音 服务 → http://{a.host}:{a.port}/   实验曲库 {app.meta.get("songs")} 首（Ctrl+C 退出）')
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
