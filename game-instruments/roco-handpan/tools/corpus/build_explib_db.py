#!/usr/bin/env python3
"""从已有 experimental/catalog + inventory 重建带中文分类的 SQLite（瘦身版）+ gzip，不重转 .score。

  explib.sqlite / explib.sqlite.gz   主库（网页默认用 .gz，解压后约 50MB 进 sql.js）
  catalog/*.json                     同步追加 genres 中文字段（JSON 回退）
  genre_index.json                   中文分类下拉
  manifest.json                      fields / db / genres 说明
"""
from __future__ import annotations

import argparse, gzip, json, shutil, sqlite3, sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from genres import GENRE_ORDER, GENRE_ZH, parse_genres, zh_joined  # noqa: E402

FIELDS = ["id", "title", "by", "lib", "lic", "url", "shift", "notes", "sec", "tier", "m", "modes", "dup", "genres"]


def load_genre_map(inventory: Path) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for line in open(inventory, encoding="utf-8"):
        r = json.loads(line)
        if r.get("lib") != "pdmx" or "sha256" not in r:
            continue
        sid = r["sha256"][:16]
        if sid not in out:
            out[sid] = parse_genres(r.get("genres"))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inventory", type=Path, required=True)
    ap.add_argument("--exp", type=Path, required=True)
    a = ap.parse_args()
    man = json.loads((a.exp / "manifest.json").read_text(encoding="utf-8"))
    gmap = load_genre_map(a.inventory)

    db_path = a.exp / "explib.sqlite"
    if db_path.exists():
        db_path.unlink()
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA journal_mode=OFF")
    con.execute("PRAGMA synchronous=OFF")
    con.executescript("""
    CREATE TABLE songs(
      id TEXT PRIMARY KEY,
      title TEXT NOT NULL,
      byline TEXT,
      lib TEXT NOT NULL,
      lic TEXT,
      url TEXT,
      shift INTEGER,
      notes INTEGER,
      sec REAL,
      tier TEXT NOT NULL,
      k REAL, pc REAL, o REAL, r REAL, c REAL, nps REAL,
      modes TEXT NOT NULL,
      dup INTEGER,
      genres_zh TEXT
    );
    CREATE TABLE song_genres(
      id TEXT NOT NULL,
      genre_key TEXT NOT NULL,
      PRIMARY KEY(id, genre_key)
    );
    CREATE INDEX songs_lib_tier ON songs(lib, tier);
    CREATE INDEX songs_tier ON songs(tier);
    CREATE INDEX sg_genre ON song_genres(genre_key);
    """)

    genre_counts: Counter = Counter()
    cover = Counter()
    new_shards = []
    total = 0
    song_rows, genre_rows = [], []

    for shard in man["shards"]:
        old = json.loads((a.exp / "catalog" / shard["file"]).read_text(encoding="utf-8"))
        upgraded = []
        for r in old:
            while len(r) < 13:
                r.append(None)
            sid, lib = r[0], r[3]
            keys = gmap.get(sid, []) if lib == "pdmx" else []
            zh = zh_joined(keys)
            m = r[10] or {}
            # catalog 仍保留完整 m（含 alt）；库里只存列表需要的标量
            row = r[:13] + [zh]
            upgraded.append(row)
            modes = r[11] if isinstance(r[11], list) else str(r[11] or "").split(",")
            song_rows.append((
                sid, r[1] or sid, r[2], lib, r[4], r[5], r[6], r[7], r[8], r[9],
                m.get("k"), m.get("pc"), m.get("o"), m.get("r"), m.get("c"), m.get("nps"),
                ",".join(modes), r[12], zh or None,
            ))
            for k in keys:
                genre_rows.append((sid, k))
                genre_counts[k] += 1
            if lib == "pdmx":
                cover["pdmx"] += 1
                cover["pdmx_with_genre"] += int(bool(keys))
            else:
                cover["giant"] += 1
            total += 1
        (a.exp / "catalog" / shard["file"]).write_text(
            json.dumps(upgraded, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        new_shards.append({**shard, "n": len(upgraded)})

    con.executemany(
        "INSERT INTO songs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", song_rows)
    con.executemany("INSERT INTO song_genres VALUES (?,?)", genre_rows)
    con.commit()
    con.execute("VACUUM")
    con.close()

    gz_path = a.exp / "explib.sqlite.gz"
    with open(db_path, "rb") as fin, gzip.open(gz_path, "wb", compresslevel=9) as fout:
        shutil.copyfileobj(fin, fout)

    genre_index = {
        "order": [{"key": k, "zh": GENRE_ZH[k], "n": genre_counts.get(k, 0)}
                  for k in GENRE_ORDER if genre_counts.get(k, 0)],
        "map": GENRE_ZH,
        "note": "PDMX 上传者填写的 genres；组合标签已拆成多个中文主类。GiantMIDI 无分类。",
        "cover": dict(cover),
    }
    (a.exp / "genre_index.json").write_text(
        json.dumps(genre_index, ensure_ascii=False, indent=1), encoding="utf-8")

    man["fields"] = FIELDS
    man["shards"] = new_shards
    man["songs"] = total
    man["db"] = "explib.sqlite.gz"
    man["db_uncompressed"] = "explib.sqlite"
    man["genre_index"] = "genre_index.json"
    man["engine"] = "sqljs"
    man["genres"] = ("PDMX 分类映射为中文主类（古典/民谣/影视原声/流行/摇滚/爵士/电子/宗教音乐/"
                     "世界音乐/嘻哈/金属/节奏布鲁斯/乡村/新世纪/实验/其他）；"
                     "classical-folk 等组合拆成可多选的多个主类。界面只显示中文。")
    (a.exp / "manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({
        "songs": total,
        "sqlite_bytes": db_path.stat().st_size,
        "gz_bytes": gz_path.stat().st_size,
        "genre_counts": {GENRE_ZH[k]: genre_counts[k] for k in GENRE_ORDER if genre_counts.get(k)},
        "cover": dict(cover),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
