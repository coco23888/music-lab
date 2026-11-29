#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""多线程分段下载 GitHub Release 私有资产（单连接被限速时用）。

  python3 gd.py <asset_url> <out_path> [threads]
asset_url 形如 https://api.github.com/repos/OWNER/REPO/releases/assets/ID
token 从环境变量 GH_TOKEN 读。强制不走 HTTP_PROXY（本机代理比直连慢一倍）。
"""
import os
import sys
import threading
import time
import urllib.request

URL = sys.argv[1]
OUT = sys.argv[2]
N = int(sys.argv[3]) if len(sys.argv) > 3 else 24
TOKEN = os.environ['GH_TOKEN']
HDRS = {'Authorization': 'token ' + TOKEN, 'Accept': 'application/octet-stream',
        'User-Agent': 'gd/2.0'}
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def head():
    req = urllib.request.Request(URL, headers=HDRS, method='HEAD')
    with OPENER.open(req, timeout=60) as r:
        return int(r.headers['Content-Length'])


def fetch(a, b, buf, idx, done, lock):
    for attempt in range(10):
        try:
            req = urllib.request.Request(URL, headers=dict(HDRS, Range=f'bytes={a}-{b}'))
            with OPENER.open(req, timeout=180) as r:
                if r.status != 206:
                    print(f'  段 {idx} 状态 {r.status}（不是 206）', flush=True)
                pos = a
                while True:
                    chunk = r.read(262144)
                    if not chunk:
                        break
                    buf[pos - a:pos - a + len(chunk)] = chunk
                    pos += len(chunk)
                    with lock:
                        done[0] += len(chunk)
            if pos == b + 1:
                return
        except Exception as e:
            print(f'  段 {idx} 出错 {e!r}，重试', flush=True)
        time.sleep(2 + attempt * 2)
    raise SystemExit(f'段 {idx} 失败')


def main():
    total = head()
    print(f'大小 {total / 1048576:.1f} MB，{N} 段', flush=True)
    size = total // N + 1
    ranges = [(i * size, min(total - 1, (i + 1) * size - 1)) for i in range(N)]
    lock = threading.Lock()
    done = [0]
    parts, threads = [], []
    for i, (a, b) in enumerate(ranges):
        buf = bytearray(b - a + 1)
        parts.append((a, buf))
        threads.append(threading.Thread(target=fetch, args=(a, b, buf, i, done, lock), daemon=True))
    t0 = time.time()
    for t in threads:
        t.start()

    def watch():
        while any(t.is_alive() for t in threads):
            time.sleep(5)
            with lock:
                d = done[0]
            print(f'  {d / 1048576:6.1f} / {total / 1048576:.1f} MB  '
                  f'{d / max(0.1, time.time() - t0) / 1024:6.0f} KB/s', flush=True)

    w = threading.Thread(target=watch, daemon=True)
    w.start()
    for t in threads:
        t.join()
    with open(OUT, 'wb') as f:
        for a, buf in parts:
            f.write(buf)
    print(f'完成 {OUT} {os.path.getsize(OUT)} 字节，用时 {time.time() - t0:.0f}s', flush=True)


main()
