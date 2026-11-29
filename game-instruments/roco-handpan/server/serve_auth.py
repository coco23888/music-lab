# -*- coding: utf-8 -*-
"""给 explib_server.py 套一层 HTTP Basic 认证（不改上游文件）。

  python3 serve_auth.py --data /var/www/handpan/data --host 0.0.0.0 --port 17276

用户名/口令读环境变量 HANDPAN_USER / HANDPAN_PASS（systemd 里用 Environment= 给），
缺 HANDPAN_PASS 直接退出。注意：本站是明文 HTTP，口令只在传输路上，别用重要密码。
"""
from __future__ import annotations

import base64
import hmac
import json
import os
import sys
from http import HTTPStatus
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import explib_server as es  # noqa: E402
import score_archive  # noqa: E402
import jianpu_lib  # noqa: E402  中文简谱曲库（只读）

USER = os.environ.get('HANDPAN_USER', 'handpan')
PASS = os.environ.get('HANDPAN_PASS', '')
REALM = 'handpan'
PUBLIC = ('/favicon.ico',)


ORIG_MAKE_HANDLER = es.make_handler  # 先抓住上游原函数，否则下面 monkeypatch 会自己调自己


def make_handler(app, web):
    Base = ORIG_MAKE_HANDLER(app, web)

    class Handler(Base):
        def authed(self) -> bool:
            h = self.headers.get('Authorization', '')
            if not h.startswith('Basic '):
                return False
            try:
                u, p = base64.b64decode(h[6:].strip()).decode('utf-8').split(':', 1)
            except Exception:
                return False
            return hmac.compare_digest(u, USER) and hmac.compare_digest(p, PASS)

        def ask(self):
            self.send_response(HTTPStatus.UNAUTHORIZED)
            self.send_header('WWW-Authenticate', 'Basic realm="%s", charset="UTF-8"' % REALM)
            self.send_header('Content-Length', '0')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()

        def translate_path(self, path):
            # Serve a lightweight entry page; index.html remains the player.
            if path.split('?', 1)[0] == '/':
                path = '/home.html'
            return super().translate_path(path)

        def do_GET(self):
            if not self.authed():
                return self.ask()
            if self.path.split('?', 1)[0] == '/api/transcription/capabilities':
                data = json.dumps({'available': False, 'reason': '线上服务器尚未配置音频转录模型；请先使用本地 WEB 转录，或导入已有 MIDI。'}, ensure_ascii=False).encode('utf-8')
                self.send_response(HTTPStatus.OK)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(data)
                return
            if score_archive.handle(self):      # 留档列表 / 取回原件
                return
            if jianpu_lib.handle(self):         # 中文简谱曲库（只读）
                return
            return Base.do_GET(self)

        def do_POST(self):
            """导入 MIDI 时前端会 POST 一份到 /api/scores，其余 POST 一律 501（只读站点）。"""
            if not self.authed():
                return self.ask()
            if score_archive.handle(self):
                return
            return Base.do_POST(self)

        def do_HEAD(self):
            if not self.authed():
                return self.ask()
            return Base.do_HEAD(self)

        def end_headers(self):
            """缓存策略。

            上游是 SimpleHTTPRequestHandler，只发 Last-Modified、不发 Cache-Control，
            浏览器就会按「启发式缓存」自己猜，结果改了页面用户还盯着旧 index.html。
            这里的规则：

            · .html / 目录索引  -> no-cache（每次回源校验，304 很快）
            · 带 ?v=xxx        -> 一年 immutable（文件名由 web/tools/stamp_assets.py 打哈希，
                                  内容变则 URL 变，所以可以放心长缓存）
            · songs/*.json     -> no-cache（曲库清单，换一首就得立刻看得见）
            · songs/ 与 audio/ -> 一天（MIDI 与采样体量大、内容不变）
            · 其它             -> no-cache（保守）

            401 已经发过 no-store，这里靠 _headers_buffer 判断，不重复发。
            """
            buf = b''.join(getattr(self, '_headers_buffer', []) or [])
            if b'Cache-Control' not in buf:
                path = self.path.split('?', 1)[0]
                if path.endswith('.html') or path in ('', '/'):
                    self.send_header('Cache-Control', 'no-cache')
                elif '?v=' in self.path:
                    self.send_header('Cache-Control', 'public, max-age=31536000, immutable')
                elif path.startswith('/songs/') and path.endswith('.json'):
                    # 清单（picks.json / index.json）是数据不是资源：改一首要立刻生效，
                    # 长缓存会让用户看不到新加的那首，且体积小、304 很便宜。
                    self.send_header('Cache-Control', 'no-cache')
                elif path.startswith('/songs/') or path.startswith('/assets/audio/'):
                    self.send_header('Cache-Control', 'public, max-age=86400')
                else:
                    self.send_header('Cache-Control', 'no-cache')
            Base.end_headers(self)

    return Handler


if __name__ == '__main__':
    if not PASS:
        sys.exit('缺少 HANDPAN_PASS 环境变量')
    es.make_handler = make_handler  # main() 里调用的是模块全局名
    sys.exit(es.main(sys.argv[1:]))
