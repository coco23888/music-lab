#!/usr/bin/env python3
"""从全量结果里挑少量样例，写进 web/experimental-samples/（入 git，几百 KB），供没下载完整包时上手。

每首写 4 种：duetc（默认）/ duet（旧 DP，对照）/ full / melody。只挑 PDMX 无许可冲突的 CC0/PD 标记曲目
与 GiantMIDI（CC BY 4.0，带 YouTube 出处）；按 A/B/C 档各取几首，固定排序，可复现。
用法: python tools/corpus/make_samples.py --corpora ROOT --inventory inv.jsonl --run RUN --out web/experimental-samples
"""
import argparse, json, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent))
import autofit as af  # noqa: E402
import score_format  # noqa: E402
import convert  # noqa: E402
import pack  # noqa: E402
from genres import parse_genres, zh_joined, GENRE_ORDER, GENRE_ZH  # noqa: E402

PLAN = [('pdmx', 'A', 8), ('pdmx', 'B', 4), ('pdmx', 'C', 3), ('giant', 'A', 2), ('giant', 'B', 3), ('giant', 'C', 3)]
MODES = (('duetc', 'duet', 15.0), ('duet', 'duet', 0.0), ('full', 'full', 0.0), ('melody', 'melody', 0.0))


def main():
    ap = argparse.ArgumentParser()
    for k in ('corpora', 'inventory', 'run', 'out'):
        ap.add_argument('--' + k, type=Path, required=True)
    a = ap.parse_args()
    srcs = {}
    for line in open(a.inventory, encoding='utf-8'):
        r = json.loads(line)
        if 'sha256' in r:
            srcs.setdefault(r['sha256'][:16], []).append(r)
    res = {}
    for line in open(a.run / 'results.jsonl', encoding='utf-8'):
        r = json.loads(line); res[r['id']] = r
    ok = lambda ss: all(s['lib'] == 'giant' or not s.get('license_conflict') for s in ss)
    picked = []
    for lib, tier, n in PLAN:
        c = [sid for sid, r in res.items() if r['status'] == 'ok' and r['m']['duetc']['tier'] == tier
             and sid in srcs and srcs[sid][0]['lib'] == lib and ok(srcs[sid]) and 40 <= r['notes'] <= 1500
             and srcs[sid][0].get('title')]
        c.sort()
        picked += c[:: max(1, len(c) // n)][:n]
    out = a.out; (out / 'catalog').mkdir(parents=True, exist_ok=True)
    rows = []
    for sid in picked:
        ss = srcs[sid]; r = res[sid]; first = ss[0]
        notes, bpm, _ = af.read_midi(a.corpora / first['rel'])
        d = out / 'scores' / sid[:2]; d.mkdir(parents=True, exist_ok=True)
        ms = {}
        for mode, thin, c in MODES:
            score_rows, m = convert.convert_notes(notes, bpm, thin, r['shift'], c)
            m['kept_ratio'] = round(m['kept'] / len(notes), 4); m['nps'] = round(m['uniq'] / r['sec'], 2) if r['sec'] else 0
            m['tier'] = convert.tier(m); ms[mode] = m
            sc = score_format.Score(bpm=round(bpm, 2), title=first.get('title') or sid, rows=score_rows,
                                    comments=[f'autofit shift {r["shift"]:+d} · {thin} · contour {c:g} · {convert.ALGO_VERSION}',
                                              f'source sha256 {sid} · 自动转换，未经试听'])
            (d / f'{sid}.{mode}.score').write_text(score_format.dump(sc), encoding='utf-8')
        m = ms['duetc']
        lib = first['lib']
        gkeys = parse_genres(first.get('genres')) if lib == 'pdmx' else []
        # inventory 行可能没带 genres：再从 sources 找
        if lib == 'pdmx' and not gkeys:
          for s in ss:
            gkeys = parse_genres(s.get('genres'));
            if gkeys: break
        rows.append([sid, first.get('title'), first.get('composer') or first.get('artist'), lib, pack.lic_of(ss),
                     ('https://www.youtube.com/watch?v=' + first['youtube_id']) if first.get('youtube_id') else None,
                     r['shift'], r['notes'], r['sec'], m['tier'],
                     {'k': m['kept_ratio'], 'pc': m['pc'], 'o': m['octave'], 'r': m['rev'], 'c': m['coll'], 'nps': m['nps'], 'gt2': m['gt2'],
                      'alt': {md: {'k': ms[md]['kept_ratio'], 'pc': ms[md]['pc'], 'r': ms[md]['rev'], 'tier': ms[md]['tier']} for md in ms if md != 'duetc'}},
                     [x[0] for x in MODES], len(ss), zh_joined(gkeys)])
    shards = []
    for lib in ('pdmx', 'giant'):
        for tier in 'ABC':
            rr = [x for x in rows if x[3] == lib and x[9] == tier]
            if rr:
                f = f'{lib}-{tier}-0000.json'
                (out / 'catalog' / f).write_text(json.dumps(rr, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
                shards.append({'file': f, 'lib': lib, 'tier': tier, 'n': len(rr)})
    from collections import Counter
    gc = Counter()
    for row in rows:
      if row[3] != 'pdmx' or not row[13]: continue
      for zh in row[13].split('、'):
        for k, z in GENRE_ZH.items():
          if z == zh: gc[k] += 1
    gi = {'order': [{'key': k, 'zh': GENRE_ZH[k], 'n': gc.get(k, 0)} for k in GENRE_ORDER if gc.get(k)],
          'map': GENRE_ZH, 'note': '样例包分类（中文）'}
    (out / 'genre_index.json').write_text(json.dumps(gi, ensure_ascii=False, indent=1), encoding='utf-8')
    man = {'format': 'handpan-explib 1', 'algo': convert.ALGO_VERSION, 'fields': pack.FIELDS + (['genres'] if 'genres' not in pack.FIELDS else []),
           'modes': [x[0] for x in MODES], 'songs': len(rows), 'shards': shards,
           'genre_index': 'genre_index.json',
           'sample': '样例：可对比 两音+轮廓 / 两音旧 DP / 原样 / 只留最高音；分类为中文；未经试听',
           'tiers': '同完整包（文档/06）',
           'genres': '同完整包：PDMX 分类显示为中文主类'}
    # pack.FIELDS 可能已含 genres
    man['fields'] = ['id','title','by','lib','lic','url','shift','notes','sec','tier','m','modes','dup','genres']
    (out / 'manifest.json').write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding='utf-8')
    print(len(rows), 'samples')


if __name__ == '__main__':
    main()
