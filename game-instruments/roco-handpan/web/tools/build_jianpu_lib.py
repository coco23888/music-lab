"""把 chinese-jianpu-corpus 的 data.jsonl 压成手碟网页用的曲库。

原始卡片 102 MB（58k 首、含 sections/link/usertags 等用不上的字段）。这里只留
「搜索 + 载入」需要的字段，顺手把完全重复的行去掉。产物直接给 server/jianpu_lib.py 读。

    py -3.13 web/tools/build_jianpu_lib.py /tmp/jp/data.jsonl var/jianpu/data.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

KEEP = ('title', 'score', 'status', 'n_notes', 'source', 'source_host', 'tags')
STATUS_RANK = {'ok': 0, 'converted': 1, 'bare-numbers': 2, 'ocr': 3}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('src', type=Path, help='原始 data.jsonl')
    ap.add_argument('dst', type=Path, help='输出路径')
    args = ap.parse_args()

    if not args.src.exists():
        print(f'找不到 {args.src}', file=sys.stderr)
        return 2

    rows = []
    seen = set()
    dropped = 0
    for line in args.src.open(encoding='utf-8'):
        line = line.strip()
        if not line:
            continue
        raw = json.loads(line)
        score = (raw.get('score') or '').strip()
        if not score:
            continue
        # 同一首歌同一份谱会在不同站点各有一份，音高串完全一样；只留一份
        key = score
        if key in seen:
            dropped += 1
            continue
        seen.add(key)
        row = {k: raw.get(k) for k in KEEP}
        row['n_notes'] = row['n_notes'] or len(score.split())
        rows.append(row)

    # 人工校对过的排前面：搜索时同名多版本，人先看到可信的那份
    rows.sort(key=lambda r: (STATUS_RANK.get(r['status'], 9), -int(r['n_notes'] or 0)))
    for i, row in enumerate(rows):
        row['id'] = i

    args.dst.parent.mkdir(parents=True, exist_ok=True)
    index = []
    offset = 0
    with args.dst.open('wb') as f:
        for row in rows:
            line = (json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')
            f.write(line)
            index.append({
                'id': row['id'],
                'title': row['title'],
                'status': row['status'],
                'n_notes': row['n_notes'],
                'source': row['source'],
                'source_host': row['source_host'],
                'tags': (row.get('tags') or [])[:4],
                'off': offset,
                'len': len(line),
            })
            offset += len(line)

    idx_path = args.dst.parent / 'index.json'
    idx_path.write_text(json.dumps({'count': len(index), 'items': index}, ensure_ascii=False,
                                   separators=(',', ':')), encoding='utf-8')

    size = args.dst.stat().st_size
    print(json.dumps({'rows': len(rows), 'dropped_dupes': dropped, 'bytes': size,
                      'mb': round(size / 1048576, 1),
                      'index_mb': round(idx_path.stat().st_size / 1048576, 1)}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
