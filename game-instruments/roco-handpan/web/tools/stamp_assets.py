# -*- coding: utf-8 -*-
"""给 index.html 里的本地资源加内容哈希版本号（?v=xxxxxxxx），解决部署后浏览器拿旧文件。

规则
----
· 只处理 href/src 指向本地 .js/.css/.png/.webp/.svg/.jpg 的引用；
· 版本号 = 文件内容 sha256 前 8 位，内容一变版本号就变，天然幂等；
· 已有 ?v= 会被替换掉，重复跑不会叠加；
· http(s)、data:、#锚点、外链一律跳过。

用法（在 web/ 目录下）
----
    py -3.13 tools/stamp_assets.py           # 写入
    py -3.13 tools/stamp_assets.py --check   # 只检查，有需要更新的就返回 1

配套：服务端对带 ?v= 的响应给长缓存，对 .html 给 no-cache，
见 /var/www/handpan/server/serve_auth.py 的 end_headers()。
"""
from __future__ import annotations

import argparse
import hashlib
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent
HTML = WEB / 'index.html'

PAT = re.compile(
    r'((?:href|src)=")([^"?]+?\.(?:js|css|png|webp|svg|jpg))(?:\?v=[0-9a-f]+)?(")'
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:8]


def main() -> int:
    ap = argparse.ArgumentParser(description='给 index.html 的本地资源加内容哈希版本号')
    ap.add_argument('--check', action='store_true', help='只检查，不写文件')
    args = ap.parse_args()

    text = HTML.read_text(encoding='utf-8')
    changed: list[str] = []
    missing: list[str] = []

    def sub(m: re.Match) -> str:
        head, url, tail = m.group(1), m.group(2), m.group(3)
        if url.startswith(('http://', 'https://', '//', 'data:', '#')):
            return m.group(0)
        path = WEB / url
        if not path.is_file():
            missing.append(url)
            return m.group(0)
        stamp = f'{url}?v={digest(path)}'
        if f'{head}{stamp}{tail}' != m.group(0):
            changed.append(url)
        return f'{head}{stamp}{tail}'

    out = PAT.sub(sub, text)

    if missing:
        print('这些引用找不到文件（已跳过）：')
        for u in sorted(set(missing)):
            print('  ', u)

    if out == text:
        print(f'无需更新：{len(set(re.findall(PAT, text)))} 处引用都已是最新')
        return 0

    print('需要更新 %d 处：' % len(set(changed)))
    for u in sorted(set(changed)):
        print('  ', u)

    if args.check:
        return 1

    HTML.write_text(out, encoding='utf-8')
    print('已写入', HTML.relative_to(WEB.parent))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
