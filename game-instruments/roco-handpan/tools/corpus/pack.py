#!/usr/bin/env python3
"""把 convert.py 的结果整理成网页实验曲库 + 统计 + 分卷 zip。

  python tools/corpus/pack.py --inventory inv.jsonl --run RUN_DIR --out PACK_DIR [--zip] [--part-mb 250]

PACK_DIR/experimental/ 下：manifest.json、catalog/*.json（每片 ≤1000 条）、provenance.jsonl（全部出处）、
stats.json、failures.jsonl（可重试清单）。scores 不复制，打 zip 时直接从 RUN_DIR/scores 读取，
包内路径统一是 experimental/...，解压到 web/ 即可。不写任何本机绝对路径（只写相对语料根的路径）。
"""
import argparse, hashlib, json, os, zipfile
from collections import Counter, defaultdict
from pathlib import Path

FIELDS = ['id', 'title', 'by', 'lib', 'lic', 'url', 'shift', 'notes', 'sec', 'tier', 'm', 'modes', 'dup', 'genres']
SHARD = 1000
LIC = {'publicdomain': 'PD 标记', 'cc-zero': 'CC0'}


def lic_of(srcs):
    tags = set()
    for s in srcs:
        if s['lib'] == 'giant':
            tags.add('CC BY 4.0 (GiantMIDI)')
        else:
            t = LIC.get(s.get('license'), s.get('license') or '未知')
            tags.add(t + (' · 许可冲突' if s.get('license_conflict') else ''))
    return ' / '.join(sorted(tags)) if tags else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--inventory', type=Path, required=True)
    ap.add_argument('--run', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--zip', action='store_true')
    ap.add_argument('--part-mb', type=int, default=250)
    ap.add_argument('--modes', default='duetc,full,melody')
    a = ap.parse_args()
    modes = a.modes.split(',')
    exp = a.out / 'experimental'
    (exp / 'catalog').mkdir(parents=True, exist_ok=True)

    srcs = defaultdict(list); inv = Counter(); missing = []
    for line in open(a.inventory, encoding='utf-8'):
        r = json.loads(line)
        inv[r['lib'] + '_files'] += 1
        if 'sha256' not in r:
            inv[r['lib'] + '_' + r.get('error', 'error')] += 1
            missing.append({'rel': r['rel'], 'lib': r['lib'], 'status': r.get('error')})
            continue
        srcs[r['sha256'][:16]].append(r)
    res = {}
    for line in open(a.run / 'results.jsonl', encoding='utf-8'):
        r = json.loads(line)
        res[r['id']] = r            # 重试后后写的覆盖先写的

    stats = {'inventory': dict(inv), 'unique_sha': len(srcs)}
    by = defaultdict(Counter)
    # 去重统计：同 SHA 多文件
    dup_files = sum(len(v) - 1 for v in srcs.values())
    cross = sum(1 for v in srcs.values() if len({s['lib'] for s in v}) > 1)
    stats['duplicate_files_merged'] = dup_files
    stats['sha_in_both_libs'] = cross
    rows_by = defaultdict(list); fails = []
    with open(exp / 'provenance.jsonl', 'w', encoding='utf-8') as pv:
        for sid, ss in srcs.items():
            r = res.get(sid)
            lib = 'giant' if any(s['lib'] == 'giant' for s in ss) else 'pdmx'
            st = r['status'] if r else 'not_run'
            by[lib][st] += 1
            pv.write(json.dumps({'id': sid, 'status': st, 'sources': [
                {k: s.get(k) for k in ('lib', 'rel', 'title', 'license', 'license_conflict', 'youtube_id', 'in_curated', 'pdmx_metadata')}
                for s in ss]}, ensure_ascii=False) + '\n')
            if st != 'ok':
                if st not in ('empty',):
                    fails.append({'id': sid, 'status': st, 'error': (r or {}).get('error'), 'rel': ss[0]['rel']})
                continue
            first = next((s for s in ss if s['lib'] == lib), ss[0])
            title = first.get('title') or first.get('song_name') or first['rel'].rsplit('/', 1)[-1][:-4]
            who = first.get('composer') or first.get('artist')
            url = ('https://www.youtube.com/watch?v=' + first['youtube_id']) if first.get('youtube_id') else None
            m = r['m']['duetc']
            for mode in r['m']:
                by[lib + '|' + mode]['tier_' + r['m'][mode]['tier']] += 1
            entry = [sid, title, who, lib, lic_of(ss), url, r['shift'], r['notes'], r['sec'], m['tier'],
                     {'k': m['kept_ratio'], 'pc': m['pc'], 'o': m['octave'], 'r': m['rev'], 'c': m['coll'],
                      'nps': m['nps'], 'gt2': m['gt2'],
                      'alt': {md: {'k': r['m'][md]['kept_ratio'], 'pc': r['m'][md]['pc'], 'r': r['m'][md]['rev'], 'tier': r['m'][md]['tier']}
                              for md in r['m'] if md != 'duetc'}},
                     modes, len(ss)]
            rows_by[(lib, m['tier'])].append(entry)
    stats['by'] = {k: dict(v) for k, v in by.items()}
    shards = []
    for (lib, tier), rows in sorted(rows_by.items()):
        rows.sort(key=lambda e: (str(e[1]).lower(), e[0]))
        for i in range(0, len(rows), SHARD):
            f = f'{lib}-{tier}-{i // SHARD:04d}.json'
            (exp / 'catalog' / f).write_text(json.dumps(rows[i:i + SHARD], ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
            shards.append({'file': f, 'lib': lib, 'tier': tier, 'n': len(rows[i:i + SHARD])})
    with open(exp / 'failures.jsonl', 'w', encoding='utf-8') as fo:
        for f in fails + missing:
            fo.write(json.dumps(f, ensure_ascii=False) + '\n')
    algo = next(iter(res.values()))['algo'] if res else None
    manifest = {'format': 'handpan-explib 1', 'algo': algo, 'fields': FIELDS, 'modes': modes,
                'songs': sum(s['n'] for s in shards), 'shards': shards,
                'tiers': '工程筛选（duetc）：A = 音级更改<5% 且 碰撞参与<5% 且 最高声部反向<25% 且 保留≥50%；'
                         'B = 音级更改<15% 且 碰撞<15% 且 反向<35%；其余 C。不是听感评价。',
                'licenses': 'PDMX: 各曲 PD 标记 / CC0 为上传者声明，「许可冲突」= PDMX 标注的冲突；数据集本身 CC BY 4.0。'
                            'GiantMIDI-Piano: 数据集 CC BY 4.0，原作品/录音版权另计（见其 Disclaimer）。仅供个人研究练习。'}
    (exp / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')
    stats['catalog_songs'] = manifest['songs']; stats['shards'] = len(shards); stats['failures_listed'] = len(fails) + len(missing)
    (exp / 'stats.json').write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: v for k, v in stats.items() if k != 'by'}, ensure_ascii=False))
    if a.zip:
        make_zips(a, exp, modes, [e[0] for rows in rows_by.values() for e in rows])


def make_zips(a, exp, modes, ids):
    """core 包：manifest/catalog/stats/provenance/failures + duetc；其余策略各自分卷。每卷 ≤ part-mb（按原始字节估）。"""
    zdir = a.out / 'zips'; zdir.mkdir(exist_ok=True)
    limit = a.part_mb * 1024 * 1024 * 3      # 文本压缩约 3~5 倍，按原始 3×part 切
    parts = []
    ids = sorted(ids)

    def new_zip(name):
        z = zipfile.ZipFile(zdir / name, 'w', zipfile.ZIP_DEFLATED, compresslevel=6)
        parts.append(name); return z
    z = new_zip('explib-core.zip')
    for p in sorted(exp.rglob('*')):
        if p.is_file():
            z.write(p, 'experimental/' + p.relative_to(exp).as_posix())
    for mode in modes:
        n = 1; size = 0
        if mode != modes[0]:
            z.close(); z = new_zip(f'explib-{mode}-{n:02d}.zip')
        for sid in ids:
            src = a.run / 'scores' / sid[:2] / f'{sid}.{mode}.score'
            if not src.exists():
                continue
            if size > limit:
                z.close(); n += 1; size = 0
                z = new_zip(f'explib-{mode}-{n:02d}.zip' if mode != modes[0] else f'explib-core-{n:02d}.zip')
            z.write(src, f'experimental/scores/{sid[:2]}/{sid}.{mode}.score')
            size += src.stat().st_size
    z.close()
    with open(zdir / 'SHA256SUMS.txt', 'w') as fo:
        for name in parts:
            h = hashlib.sha256()
            with open(zdir / name, 'rb') as f:
                for b in iter(lambda: f.read(1 << 20), b''):
                    h.update(b)
            fo.write(f'{h.hexdigest()}  {name}  {os.path.getsize(zdir / name)}\n')
    print('zips', parts)


if __name__ == '__main__':
    main()
