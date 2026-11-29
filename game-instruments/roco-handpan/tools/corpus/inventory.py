#!/usr/bin/env python3
"""全量清点：PDMX（PDMX.csv 全部行）+ GiantMIDI full（midis/ 全部文件，curated 只作标记，不重复导入）。

输出 inventory.jsonl：一行一个**源文件**（不去重），带 sha256、来源库、相对路径、元数据、许可字段。
同 SHA 的多个源文件在转换阶段合并为一个曲目（保留全部出处）。

用法: python tools/corpus/inventory.py --corpora /path/to/handpan-corpora --out out/inventory.jsonl
路径写成相对 corpora 根的形式，不写本机绝对路径。
"""
import argparse, csv, hashlib, json, os, sys
from pathlib import Path

csv.field_size_limit(sys.maxsize)


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def na(v):
    return None if v in (None, '', 'NA', 'nan') else v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--corpora', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    a = ap.parse_args()
    root = a.corpora
    a.out.parent.mkdir(parents=True, exist_ok=True)
    n = {'pdmx_rows': 0, 'pdmx_missing_file': 0, 'giant_files': 0, 'giant_in_curated': 0}
    with open(a.out, 'w', encoding='utf-8') as fo:
        with open(root / 'pdmx' / 'PDMX.csv', newline='', encoding='utf-8') as fh:
            for row in csv.DictReader(fh):
                n['pdmx_rows'] += 1
                rel = 'pdmx/' + row['mid'].lstrip('./')
                p = root / rel
                rec = {'lib': 'pdmx', 'rel': rel,
                       'title': na(row.get('title')) or na(row.get('song_name')),
                       'song_name': na(row.get('song_name')), 'artist': na(row.get('artist_name')),
                       'composer': na(row.get('composer_name')),
                       'license': na(row.get('license')), 'license_url': na(row.get('license_url')),
                       'license_conflict': row.get('license_conflict') == 'True',
                       'subset_dedup': row.get('subset:deduplicated') == 'True',
                       'subset_no_conflict': row.get('subset:no_license_conflict') == 'True',
                       'genres': na(row.get('genres')), 'pdmx_metadata': na(row.get('metadata'))}
                if not p.exists():
                    rec['error'] = 'missing_file'; n['pdmx_missing_file'] += 1
                else:
                    rec['sha256'] = sha256(p); rec['bytes'] = p.stat().st_size
                fo.write(json.dumps(rec, ensure_ascii=False) + '\n')
        meta = {}
        with open(root / 'giantmidi/dl/metadata/full_music_pieces_youtube_similarity_pianosoloprob_split.csv', newline='', encoding='utf-8') as fh:
            for row in csv.DictReader(fh, delimiter='\t'):
                meta[row['youtube_id']] = row
        curated = {f for f in os.listdir(root / 'giantmidi/dl/curated/surname_checked_midis')}
        for f in sorted(os.listdir(root / 'giantmidi/dl/full/midis')):
            if not f.endswith('.mid'):
                continue
            n['giant_files'] += 1
            rel = 'giantmidi/dl/full/midis/' + f
            p = root / rel
            yid = f[:-4].rsplit(', ', 1)[-1]
            m = meta.get(yid, {})
            rec = {'lib': 'giant', 'rel': rel, 'youtube_id': yid,
                   'title': na(m.get('music')), 'composer': ' '.join(x for x in (na(m.get('firstname')), na(m.get('surname'))) if x) or None,
                   'youtube_title': na(m.get('youtube_title')), 'in_curated': f in curated,
                   'piano_solo_prob': na(m.get('piano_solo_prob')),
                   'license': 'CC-BY-4.0 (GiantMIDI-Piano 数据集；原作品版权另计，见 Disclaimer)'}
            n['giant_in_curated'] += rec['in_curated']
            rec['sha256'] = sha256(p); rec['bytes'] = p.stat().st_size
            fo.write(json.dumps(rec, ensure_ascii=False) + '\n')
    print(json.dumps(n, ensure_ascii=False))


if __name__ == '__main__':
    main()
