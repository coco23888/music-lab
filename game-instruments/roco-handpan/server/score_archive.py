# -*- coding: utf-8 -*-
"""网页导入的 MIDI 留档：落在站点目录的 var/scores 下，事后好取回来对照分析。

为什么要有这个：网页上的「一键转录 / 导入 MIDI」都是在浏览器里解析的，原始文件
用完就没了；等想复盘「为什么这首编配出来这么密」时，手上没有原件。留档只做两件事——

  POST /api/scores?name=xxx.mid   原样存盘（≤ 2 MB，必须是 MThd 开头）
  GET  /api/scores                最近 50 条（名字 / 大小 / 时间 / sha256）
  GET  /api/scores/<文件名>        取回原件

不做数据库：目录 + index.jsonl 就够，`ls var/scores` 也能直接看。
接线方式见 server/serve_auth.py（线上）与 web/serve.py（本地）。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

MAX_BYTES = 2 * 1024 * 1024      # 一分钟的钢琴 MIDI 一般 10–60 KB，2 MB 已经很宽松
KEEP = 200                       # 只留最近 200 份，避免长期偷偷长成一个垃圾场
SAFE = re.compile(r'[^0-9A-Za-z\u4e00-\u9fff._-]+')


def default_root() -> Path:
    return Path(__file__).resolve().parent.parent / 'var/scores'


class Archive:
    def __init__(self, root=None):
        self.root = Path(root or os.environ.get('HANDPAN_SCORE_DIR') or default_root())
        self.root.mkdir(parents=True, exist_ok=True)

    # --- 存 ---

    def clean_name(self, name: str) -> str:
        """只留文件名：去掉路径、扩展名、怪字符，统一 .mid。中文名保留（曲名多是中文）。"""
        stem = Path(str(name or '')).stem[:60]
        stem = SAFE.sub('_', stem).strip('._-') or 'score'
        return stem + '.mid'

    def save(self, name: str, data: bytes) -> dict:
        if not data:
            raise ValueError('文件是空的')
        if len(data) > MAX_BYTES:
            raise ValueError('MIDI 不能超过 2 MB')
        if data[:4] != b'MThd':
            raise ValueError('不是标准 MIDI 文件（缺少 MThd 头）')
        digest = hashlib.sha256(data).hexdigest()
        stamp = time.strftime('%Y%m%d-%H%M%S')
        base = self.clean_name(name)
        target = self.root / ('%s-%s' % (stamp, base))
        for n in range(1, 100):
            if not target.exists():
                break
            target = self.root / ('%s-%02d-%s' % (stamp, n, base))
        temp = target.with_name(target.name + '.part')
        temp.write_bytes(data)
        os.replace(temp, target)          # 原子落盘：半截文件不会被当成一次导入
        record = {'name': target.name, 'size': len(data), 'sha256': digest[:16],
                  'at': int(time.time())}
        with (self.root / 'index.jsonl').open('a', encoding='utf-8') as f:
            f.write(json.dumps(record, ensure_ascii=False) + '\n')
        self.prune()
        return record

    def prune(self) -> int:
        files = sorted((p for p in self.root.glob('*.mid') if p.is_file()),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        removed = 0
        for old in files[KEEP:]:
            old.unlink(missing_ok=True)
            removed += 1
        return removed

    # --- 取 ---

    def listing(self, limit: int = 50) -> list:
        files = sorted((p for p in self.root.glob('*.mid') if p.is_file()),
                       key=lambda p: p.stat().st_mtime, reverse=True)[:max(1, limit)]
        return [{'name': p.name, 'size': p.stat().st_size, 'at': int(p.stat().st_mtime)} for p in files]

    def find(self, name: str):
        """只认目录里的单层文件名——传 ../ 之类一律不认。"""
        base = Path(unquote(str(name or ''))).name
        if not base or not base.endswith('.mid'):
            return None
        path = (self.root / base).resolve()
        if path.parent != self.root.resolve() or not path.is_file():
            return None
        return path


_store = None


def archive_for(handler=None) -> Archive:
    """进程内单例；目录按需创建，不拖慢服务启动。"""
    global _store
    if _store is None:
        _store = Archive()
    return _store


def _reply(handler, code: int, data: dict) -> None:
    body = json.dumps(data, ensure_ascii=False).encode('utf-8')
    handler.send_response(code)
    handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Content-Length', str(len(body)))
    handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
    try:
        handler.wfile.write(body)
    except (BrokenPipeError, ConnectionAbortedError):
        # 留档是附带动作：页面切走导致请求被掐，不该在日志里刷一条假异常
        pass


def _same_origin(handler) -> bool:
    origin = handler.headers.get('Origin')
    return not origin or urlparse(origin).netloc == handler.headers.get('Host')


def handle(handler) -> bool:
    """在 SimpleHTTPRequestHandler 子类里调用：命中 /api/scores 就处理掉并返回 True。

    handler 需要已经做过鉴权（线上是 serve_auth.py 的 Basic 认证，本地只监听 127.0.0.1）。
    """
    path = urlparse(handler.path).path
    if path != '/api/scores' and not path.startswith('/api/scores/'):
        return False
    method = handler.command
    store = archive_for(handler)

    if path == '/api/scores' and method == 'POST':
        if not _same_origin(handler):
            _reply(handler, 403, {'error': '不接受跨站上传'})
            return True
        try:
            size = int(handler.headers.get('Content-Length', '0'))
        except ValueError:
            size = 0
        if not 0 < size <= MAX_BYTES:
            _reply(handler, 413, {'error': 'MIDI 需在 2 MB 以内且不能为空'})
            return True
        try:
            handler.connection.settimeout(30)
            data = handler.rfile.read(size)
            name = parse_qs(urlparse(handler.path).query).get('name', [''])[0]
            record = store.save(name, data)
        except ValueError as exc:
            _reply(handler, 400, {'error': str(exc)})
        except OSError:
            _reply(handler, 500, {'error': '留档失败：磁盘写入出错'})
        else:
            _reply(handler, 201, record)
        return True

    if path == '/api/scores' and method == 'GET':
        _reply(handler, 200, {'items': store.listing(), 'maxBytes': MAX_BYTES})
        return True

    if path.startswith('/api/scores/') and method == 'GET':
        found = store.find(path[len('/api/scores/'):])
        if not found:
            _reply(handler, 404, {'error': '没有这份留档'})
            return True
        body = found.read_bytes()
        handler.send_response(200)
        handler.send_header('Content-Type', 'audio/midi')
        handler.send_header('Content-Length', str(len(body)))
        handler.send_header('Content-Disposition', 'inline; filename="%s"' % found.name)
        handler.send_header('Cache-Control', 'no-store')
        handler.end_headers()
        handler.wfile.write(body)
        return True

    _reply(handler, 405, {'error': '不支持的请求方法'})
    return True
