#!/usr/bin/env python3
"""全量转换：按 sha256 去重后逐曲调用生产 tools/autofit.py 的同一流程，写 handpan-score 2 + 质量指标。

· 每曲独立超时（SIGALRM）、错误隔离；结果追加写 results.jsonl，重跑自动跳过已完成的 id（断点续跑）。
· 确定性 id = sha256 前 16 位；输出 scores/<id[:2]>/<id>.<mode>.score。
· 并发默认 2（共享机器），--jobs 最大 3。
用法: python tools/corpus/convert.py --corpora ROOT --inventory inv.jsonl --out OUTDIR [--write duet] [--limit N]
"""
import argparse, json, os, signal, sys, time, hashlib
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import autofit as af  # noqa: E402
import score_format  # noqa: E402

# (名称, 压薄档, 最高声部方向代价)。duetc = 实验曲库默认：两音 + 轮廓代价 15（文档/06）
MODES = (('full', 'full', 0.0), ('duet', 'duet', 0.0), ('melody', 'melody', 0.0), ('duetc', 'duet', 15.0))
ALGO_VERSION = 'autofit-2026-11-08b'   # _match_sources 修复 + 微秒分组 + 代价量化
G = {}


class Timeout(Exception):
    pass


def _alarm(signum, frame):
    raise Timeout()


def sgn(x):
    return (x > 0) - (x < 0)


def convert_notes(notes, bpm, mode, shift, contour=0.0):
    """与 autofit.main() 同一流程，返回 (score rows, metrics)。"""
    source_groups = af.cluster_notes(notes)
    full_groups = [[n.midi for n in g] for g in source_groups]
    groups = af.thin_groups(full_groups, mode)
    voicings, stats = af.fit_sequence(groups, shift, contour)
    bps = round(bpm, 2) / 60.0
    rows = []
    kept = exact = octv = pc = coll = collapse = gt2 = maxk = 0
    offs = 0
    top_in, top_out = [], []
    for group, source, voicing in zip(groups, source_groups, voicings):
        picked = [next(n for n in source if n.midi == m) for m in group]
        keys = af._match_sources(picked, voicing, shift)
        kc = Counter(k for k in keys if k is not None)
        collapse += sum(kc.values()) - len(kc)
        coll += sum(c for c in kc.values() if c > 1)
        gt2 += len(kc) > 2
        maxk = max(maxk, len(kc))
        for note, key in zip(picked, keys):
            if key is None:
                continue
            rows.append(score_format.Row(round(note.at * bps, 3), key, round(note.vel, 2)))
            kept += 1
            d = key - (note.midi + shift)
            offs += abs(d)
            if d == 0: exact += 1
            elif d % 12 == 0: octv += 1
            else: pc += 1
        hi = picked.index(max(picked, key=lambda n: n.midi))
        if keys[hi] is not None:
            top_in.append(picked[hi].midi + shift); top_out.append(keys[hi])
    moves = rev = flat = 0; ierr = 0
    for i in range(1, len(top_in)):
        di = top_in[i] - top_in[i - 1]; do = top_out[i] - top_out[i - 1]
        ierr += abs(do - di)
        if di:
            moves += 1
            if sgn(do) == -sgn(di): rev += 1
            elif do == 0: flat += 1
    n_in = len(notes)
    merged = n_in - sum(len(g) for g in full_groups)
    thinned = sum(len(g) for g in full_groups) - sum(len(g) for g in groups)
    k = max(kept, 1)
    m = dict(kept=kept, merged=merged, thinned=thinned, groups=len(groups),
             exact=round(exact / k, 4), octave=round(octv / k, 4), pc=round(pc / k, 4),
             coll=round(coll / k, 4), collapse=round(collapse / k, 4),
             gt2=round(gt2 / max(len(groups), 1), 4), maxk=maxk,
             off=round(offs / k, 2), rev=round(rev / moves, 4) if moves else 0,
             flat=round(flat / moves, 4) if moves else 0,
             ierr=round(ierr / max(len(top_in) - 1, 1), 2), uniq=kept - collapse)
    return rows, m


def tier(m):
    """工程筛选分档（不是听感）：A/B/C。阈值见 文档/06。"""
    if m['pc'] < 0.05 and m['coll'] < 0.05 and m['rev'] < 0.25 and m['kept_ratio'] >= 0.5:
        return 'A'
    if m['pc'] < 0.15 and m['coll'] < 0.15 and m['rev'] < 0.35:
        return 'B'
    return 'C'


def work(task):
    sid, rel = task
    out = G['out']; root = G['root']
    t0 = time.time()
    rec = {'id': sid, 'rel': rel, 'algo': ALGO_VERSION}
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(G['timeout'])
    try:
        notes, bpm, ppq = af.read_midi(root / rel)
        if not notes:
            rec['status'] = 'empty'
        else:
            pitches = [n.midi for n in notes]
            shift, off_key = af.choose_transpose(pitches)
            dur = max(n.at + n.dur for n in notes)
            rec.update(status='ok', notes=len(notes), bpm=round(bpm, 2), shift=shift,
                       offkey=round(off_key / len(notes), 4), sec=round(dur, 1),
                       lo=min(pitches), hi=max(pitches))
            rec['m'] = {}
            d = out / 'scores' / sid[:2]
            d.mkdir(parents=True, exist_ok=True)
            for mode, thin, contour in MODES:
                rows, m = convert_notes(notes, bpm, thin, shift, contour)
                m['kept_ratio'] = round(m['kept'] / len(notes), 4)
                m['nps'] = round(m['uniq'] / dur, 2) if dur > 0 else 0
                m['tier'] = tier(m)
                rec['m'][mode] = m
                if mode in G['write']:
                    score = score_format.Score(
                        bpm=round(bpm, 2), title=G['titles'].get(sid) or sid,
                        rows=rows, comments=[f'autofit shift {shift:+d} · {thin} · contour {contour:g} · {ALGO_VERSION}',
                                             f'source sha256 {sid}'])
                    (d / f'{sid}.{mode}.score').write_text(score_format.dump(score), encoding='utf-8')
    except Timeout:
        rec['status'] = 'timeout'
    except af.MidiError as exc:
        rec['status'] = 'parse_error'; rec['error'] = str(exc)[:200]
    except Exception as exc:  # 错误隔离：记录类型，继续下一首
        rec['status'] = 'error'; rec['error'] = f'{type(exc).__name__}: {str(exc)[:200]}'
    finally:
        signal.alarm(0)
    rec['t'] = round(time.time() - t0, 3)
    return rec


def init(root, out, write, timeout, titles):
    G.update(root=root, out=out, write=write, timeout=timeout, titles=titles)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--corpora', type=Path, required=True)
    ap.add_argument('--inventory', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--write', default='duetc', help='逗号分隔，写哪些策略的 .score')
    ap.add_argument('--jobs', type=int, default=2)
    ap.add_argument('--timeout', type=int, default=120)
    ap.add_argument('--limit', type=int)
    ap.add_argument('--retry', action='store_true', help='重跑 timeout/error 的曲目')
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    first = {}; titles = {}
    for line in open(a.inventory, encoding='utf-8'):
        r = json.loads(line)
        if 'sha256' not in r:
            continue
        sid = r['sha256'][:16]
        if sid not in first:
            first[sid] = r['rel']; titles[sid] = r.get('title')
    res = a.out / 'results.jsonl'
    done = {}
    if res.exists():
        for line in open(res, encoding='utf-8'):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            done[r['id']] = r['status']
    skip = {'ok', 'empty', 'parse_error'} | (set() if a.retry else {'timeout', 'error'})
    tasks = [(s, rel) for s, rel in first.items() if done.get(s) not in skip]
    if a.limit:
        tasks = tasks[:a.limit]
    print(f'unique {len(first)} done {len(done)} todo {len(tasks)}', flush=True)
    t0 = time.time(); cnt = Counter()
    with Pool(min(a.jobs, 3), initializer=init,
              initargs=(a.corpora, a.out, set(a.write.split(',')), a.timeout, titles),
              maxtasksperchild=500) as pool, open(res, 'a', encoding='utf-8') as fo:
        for i, rec in enumerate(pool.imap_unordered(work, tasks, chunksize=8), 1):
            fo.write(json.dumps(rec, ensure_ascii=False) + '\n')
            cnt[rec['status']] += 1
            if i % 2000 == 0:
                fo.flush()
                el = time.time() - t0
                print(f'{i}/{len(tasks)} {dict(cnt)} {el:.0f}s eta {el / i * (len(tasks) - i):.0f}s', flush=True)
    print('done', dict(cnt), f'{time.time() - t0:.0f}s', flush=True)


if __name__ == '__main__':
    main()
