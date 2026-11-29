# -*- coding: utf-8 -*-
"""从已有实验曲库目录（catalog 分片或旧 explib.sqlite）重建「服务器端」只读 SQLite。

不重跑转换。输出单文件 explib-server.sqlite：
  songs(rowid, id, title, byline, lib, lic, url, shift, notes, sec, tier, k,pc,o,r,c,nps, modes, dup, genres_zh, sk)
  song_genres(genre_key, tier, lib, sk, id)    —— 分类筛选+分页走覆盖索引
  songs_fts(hay)  FTS5 trigram（标题/作曲/中文分类，≥3 字走 MATCH，短词走 instr 参数化）
  genres(key, zh, n, ord)  meta(k, v)
排序/分页键：sk = 小写标题，(sk, id) keyset，不用 OFFSET。

用法：python3 tools/corpus/build_server_db.py --src web/experimental/explib.sqlite \
        --genre-index web/experimental/genre_index.json --manifest web/experimental/manifest.json \
        --out /tmp/explib-server.sqlite
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path

SCHEMA = 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', required=True, help='旧 explib.sqlite（含 songs/song_genres）')
    ap.add_argument('--genre-index', required=True)
    ap.add_argument('--manifest', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)

    out = Path(a.out)
    tmp = out.with_suffix('.tmp')
    if tmp.exists():
        tmp.unlink()
    gi = json.loads(Path(a.genre_index).read_text(encoding='utf-8'))
    man = json.loads(Path(a.manifest).read_text(encoding='utf-8'))
    src = sqlite3.connect(f'file:{a.src}?mode=ro', uri=True)
    db = sqlite3.connect(tmp)
    db.executescript('''
    PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA page_size=4096;
    CREATE TABLE songs(
      rid INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, title TEXT NOT NULL, byline TEXT,
      lib TEXT NOT NULL, lic TEXT, url TEXT, shift INTEGER, notes INTEGER, sec REAL, tier TEXT NOT NULL,
      k REAL, pc REAL, o REAL, r REAL, c REAL, nps REAL, modes TEXT NOT NULL, dup INTEGER,
      genres_zh TEXT, sk TEXT NOT NULL);
    CREATE TABLE song_genres(genre_key TEXT NOT NULL, tier TEXT NOT NULL, lib TEXT NOT NULL,
      sk TEXT NOT NULL, id TEXT NOT NULL, PRIMARY KEY(genre_key, id)) WITHOUT ROWID;
    CREATE TABLE genres(key TEXT PRIMARY KEY, zh TEXT NOT NULL, n INTEGER, ord INTEGER);
    CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
    CREATE VIRTUAL TABLE songs_fts USING fts5(hay, content='', tokenize='trigram', detail=none);
    ''')
    cols = 'id,title,byline,lib,lic,url,shift,notes,sec,tier,k,pc,o,r,c,nps,modes,dup,genres_zh'
    n = 0
    for row in src.execute(f'SELECT {cols} FROM songs ORDER BY lower(title), id'):
        sk = (row[1] or '').strip().lower()
        cur = db.execute(f'INSERT INTO songs({cols},sk) VALUES ({",".join("?"*19)},?)', (*row, sk))
        hay = ' '.join(x for x in (row[1], row[2], row[18]) if x).lower()
        db.execute('INSERT INTO songs_fts(rowid, hay) VALUES (?,?)', (cur.lastrowid, hay))
        n += 1
    for gk, sid in src.execute('SELECT genre_key, id FROM song_genres'):
        db.execute('INSERT OR IGNORE INTO song_genres SELECT ?, tier, lib, sk, id FROM songs WHERE id=?', (gk, sid))
    for i, g in enumerate(gi.get('order', [])):
        db.execute('INSERT INTO genres VALUES (?,?,?,?)', (g['key'], g['zh'], g.get('n'), i))
    meta = {
        'schema': SCHEMA, 'songs': n, 'algo': man.get('algo'), 'modes': man.get('modes'),
        'tiers': man.get('tiers'), 'licenses': man.get('licenses'), 'genres': man.get('genres'),
    }
    for k, v in meta.items():
        db.execute('INSERT INTO meta VALUES (?,?)', (k, json.dumps(v, ensure_ascii=False)))
    db.executescript('''
    CREATE INDEX songs_sk ON songs(sk, id);
    CREATE INDEX songs_tier_sk ON songs(tier, sk, id);
    CREATE INDEX songs_lib_tier_sk ON songs(lib, tier, sk, id);
    CREATE INDEX sg_tier ON song_genres(genre_key, tier, sk, id);
    CREATE INDEX sg_lib_tier ON song_genres(genre_key, lib, tier, sk, id);
    INSERT INTO songs_fts(songs_fts) VALUES('optimize');
    ANALYZE;
    ''')
    db.commit()
    db.execute('VACUUM')
    db.close()
    os.replace(tmp, out)
    h = hashlib.sha256(out.read_bytes()).hexdigest()
    print(json.dumps({'out': str(out), 'songs': n, 'bytes': out.stat().st_size, 'sha256': h}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
