# -*- coding: utf-8 -*-
"""中文简谱曲库（chinese-jianpu-corpus 精简版）的只读查询服务。

曲库本体 46 MB（5.5 万首），全部读进内存不值当，所以拆成两份：

    var/jianpu/data.jsonl    每行一首：{id,title,score,status,n_notes,source,source_host,tags}
    var/jianpu/index.json    只含元信息 + 该行在 data.jsonl 里的字节偏移

启动只读 index.json（几 MB），命中后按偏移 seek 取那一行——内存里始终只有索引。

    GET /api/jianpu?q=青花瓷&limit=20     搜歌名（也搜标签）
    GET /api/jianpu/<id>                  取整首（含 score 字段，前端自己解析）

接线见 server/serve_auth.py（线上）与 web/serve.py（本地）。
数据从哪来：web/tools/build_jianpu_lib.py。
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

STATUS_RANK = {'ok': 0, 'converted': 1, 'bare-numbers': 2, 'ocr': 3}
DEFAULT_LIMIT = 20
MAX_LIMIT = 60

# 空搜索时给一批熟歌名：曲库 5.5 万首里 96% 是图片转写、标题杂乱，
# 直接列前 N 条会是一堆看不懂的名字。这里是「先听到一首认识的」的入口，
# 名字都在 build 后的精简库里核对过（见 tests/test_jianpu_lib.py）。
FEATURED = [
    '青花瓷', '稻香', '孤勇者', '晴天', '起风了', '平凡之路',
    '小幸运', '成都', '南山南', '大鱼', '月亮代表我的心', '海阔天空',
]
FEATURED_NOTES = (100, 800)   # 太短像片段、太长手指跟不上，挑中间那段


def default_dir() -> Path:
    return Path(__file__).resolve().parent.parent / 'var/jianpu'


class Library:
    def __init__(self, root=None):
        self.root = Path(root or os.environ.get('HANDPAN_JIANPU_DIR') or default_dir())
        self.data = self.root / 'data.jsonl'
        self.index_file = self.root / 'index.json'
        self._items = None
        self._featured = None
        self._lock = threading.Lock()

    # --- 索引 ---

    def ready(self) -> bool:
        return self.data.exists() and self.index_file.exists()

    def _load(self):
        if self._items is not None:
            return self._items
        with self._lock:
            if self._items is not None:
                return self._items
            if not self.ready():
                self._items = []
                return self._items
            try:
                payload = json.loads(self.index_file.read_text(encoding='utf-8'))
                self._items = payload.get('items') or []
            except (OSError, ValueError):
                self._items = []
            return self._items

    # --- 查询 ---

    def search(self, query: str, limit: int = DEFAULT_LIMIT) -> list:
        q = (query or '').strip()
        if not q:
            return []
        needle = q.lower()
        items = self._load()
        hits = []
        for it in items:
            title = it.get('title') or ''
            low = title.lower()
            if low == needle:
                rank = 0
            elif low.startswith(needle):
                rank = 1
            elif needle in low:
                rank = 2
            elif any(needle in str(t).lower() for t in (it.get('tags') or [])):
                rank = 3
            else:
                continue
            hits.append((rank, STATUS_RANK.get(it.get('status'), 9), -int(it.get('n_notes') or 0), it))
        hits.sort(key=lambda x: x[:3])
        return [
            {k: it.get(k) for k in ('id', 'title', 'status', 'n_notes', 'source', 'source_host', 'tags')}
            for _, _, _, it in hits[:limit]
        ]

    def total(self) -> int:
        return len(self._load())

    def featured(self, limit: int = 12) -> list:
        """熟歌各取一首。同名往往有好几个版本，挑音数适中的那个——
        转写错得离谱的版本音数会明显偏多（伴奏被一起识别进来）。"""
        with self._lock:
            if self._featured is not None:
                return self._featured[:limit]
        if not self._load():
            return []
        lo, hi = FEATURED_NOTES
        picked, seen = [], set()
        for name in FEATURED:
            hits = self.search(name, 8)
            best = None
            for h in hits:
                if h['status'] == 'bare-numbers':      # 只有音高没有节奏，听着像念经
                    continue
                n = int(h.get('n_notes') or 0)
                if lo <= n <= hi:
                    best = h
                    break
                if best is None:
                    best = h
            if best and best['title'] not in seen:
                seen.add(best['title'])
                picked.append(best)
        with self._lock:
            self._featured = picked
        return picked[:limit]

    def get(self, sid: int):
        items = self._load()
        if sid < 0 or sid >= len(items):
            return None
        it = items[sid]
        try:
            with self.data.open('rb') as fh:
                fh.seek(it['off'])
                line = fh.read(it['len'])
        except (OSError, KeyError):
            return None
        try:
            return json.loads(line.decode('utf-8'))
        except ValueError:
            return None


_lib = None
_lib_lock = threading.Lock()


def library(_handler=None) -> Library:
    """全进程一份。**不能按 Handler 缓存**：每个请求都是新 Handler，
    按 id(handler) 存会把 8 MB 索引重复解析几十万次，还会把字典撑成内存泄漏。"""
    global _lib
    if _lib is None:
        with _lib_lock:
            if _lib is None:
                _lib = Library()
    return _lib


def _reply(handler, code: int, data: dict) -> None:
    body = json.dumps(data, ensure_ascii=False).encode('utf-8')
    try:
        handler.send_response(code)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(body)))
        handler.send_header('Cache-Control', 'no-store')
        handler.end_headers()
        handler.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError):
        pass


def handle(handler) -> bool:
    """命中 /api/jianpu 就处理掉并返回 True。handler 应已完成鉴权。"""
    parsed = urlparse(handler.path)
    path = parsed.path
    if path != '/api/jianpu' and not path.startswith('/api/jianpu/'):
        return False
    if handler.command != 'GET':
        _reply(handler, 405, {'error': '曲库只读'})
        return True

    lib = library(handler)
    if not lib.ready():
        _reply(handler, 200, {
            'ready': False,
            'reason': '这台服务器还没装简谱曲库（缺 var/jianpu/data.jsonl）。本地可运行 '
                      'web/tools/build_jianpu_lib.py 生成，或先用手贴的简谱。',
        })
        return True

    if path == '/api/jianpu':
        qs = parse_qs(parsed.query)
        q = (qs.get('q') or [''])[0]
        try:
            limit = int((qs.get('limit') or [DEFAULT_LIMIT])[0])
        except ValueError:
            limit = DEFAULT_LIMIT
        limit = max(1, min(MAX_LIMIT, limit))
        if q.strip():
            items, featured = lib.search(q, limit), False
        else:
            items, featured = lib.featured(limit), True
        _reply(handler, 200, {'ready': True, 'q': q, 'total': lib.total(),
                              'featured': featured, 'items': items})
        return True

    raw = unquote(path[len('/api/jianpu/'):]).strip('/')
    try:
        sid = int(raw)
    except ValueError:
        _reply(handler, 404, {'error': 'id 要是数字'})
        return True
    row = lib.get(sid)
    if not row:
        _reply(handler, 404, {'error': '没有这首'})
        return True
    _reply(handler, 200, {'ready': True, **row})
    return True
