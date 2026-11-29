# -*- coding: utf-8 -*-
"""本地起服务并打开浏览器 —— 直接双击 index.html 会因为跨域读不到音频。

用法：py -3.13 serve.py    （或双击 启动.cmd）
"""
from __future__ import annotations

import http.server
import argparse
import sys
import threading
import webbrowser
from pathlib import Path
from transcribe_service import Jobs, TranscriptionHandler

ROOT = Path(__file__).resolve().parent
PORT = 8777

# MIDI 留档（POST /api/scores）和线上是同一份实现，本地也能试：
# 存到 <项目>/var/scores，目录被 .gitignore 掉。
sys.path.insert(0, str(ROOT.parent / 'server'))
import score_archive  # noqa: E402
import jianpu_lib  # noqa: E402


class Handler(TranscriptionHandler, http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):
        if score_archive.handle(self) or jianpu_lib.handle(self):
            return
        super().do_GET()

    def do_POST(self):
        if self.path.split('?', 1)[0] == '/api/scores':
            if not self.same_origin():
                return self.reply(403, {'error': '不接受跨站上传'})
            return score_archive.handle(self)
        return super().do_POST()

    def log_message(self, *args):
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=PORT)
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    Handler.jobs = Jobs()
    port = args.port
    httpd = None
    for candidate in range(args.port, args.port + 12):
        try:
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", candidate), Handler)
            port = candidate
            break
        except OSError:
            continue

    if httpd is None:
        print("找不到可用端口")
        return 1

    url = f"http://127.0.0.1:{port}/"
    print(f"手碟 · 网页版 → {url}    （Ctrl+C 退出）")
    if not args.no_browser:
        threading.Timer(0.7, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已退出")
    finally:
        httpd.server_close()
        Handler.jobs.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
