"""只读比较工具箱与网页转换器；使用现有合成夹具和可选本地 MIDI。"""
from __future__ import annotations

import argparse
from collections import defaultdict
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def compare_events(left, right, tolerance_ms=1):
    """按音高配对相近起音，容许两端序列化造成的 1ms 舍入差。"""
    groups = [defaultdict(list), defaultdict(list)]
    for events, group in zip((left, right), groups):
        for time_ms, pitch in events:
            group[pitch].append(time_ms)
    matched = 0
    for pitch in groups[0].keys() | groups[1].keys():
        a, b = sorted(groups[0][pitch]), sorted(groups[1][pitch])
        i = j = 0
        while i < len(a) and j < len(b):
            if abs(a[i] - b[j]) <= tolerance_ms:
                matched += 1
                i += 1
                j += 1
            elif a[i] < b[j]:
                i += 1
            else:
                j += 1
    return {'toolbox_notes': len(left), 'player_notes': len(right),
            'matched_pitch_onset_1ms': matched,
            'unmatched_toolbox': len(left) - matched,
            'unmatched_player': len(right) - matched}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--toolbox', type=Path,
                        default=Path(os.environ.get('ROCO_TOOLBOX',
                                                    r'F:\roco\UE4\quickbms\洛克工具箱')))
    parser.add_argument('--midi', type=Path, action='append', default=[])
    parser.add_argument('--out', type=Path, default=ROOT / 'out/audio-audit/converter-parity.json')
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location('audited_handpan_core', args.toolbox / 'handpan_core.py')
    hc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hc)
    sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
    import autofit
    from test_cross_language import FIXTURES

    report = {'tolerance_ms': 1, 'note': '仅对照音高与起音；不是转录准确率或听感评分。',
              'fixtures': [], 'files': []}
    modes = ('full', 'duet', 'melody')
    with tempfile.TemporaryDirectory() as td:
        inputs = []
        for name, data in FIXTURES.items():
            path = Path(td) / (name + '.mid')
            path.write_bytes(data)
            inputs.append(('fixtures', name, path))
        inputs.extend(('files', p.name, p.resolve()) for p in args.midi)
        jobs = [{'kind': 'midi', 'path': str(p), 'simplify': mode}
                for _, _, p in inputs for mode in modes]
        process = subprocess.run(['node', str(ROOT / 'tests/web_harness.mjs')],
                                 input=json.dumps(jobs), capture_output=True, text=True, check=True)
        outputs = json.loads(process.stdout)
        for i, (category, name, path) in enumerate(inputs):
            parsed = hc.parse_midi(path.read_bytes())['notes']
            reference, _, _ = autofit.read_midi(path)
            item = {'name': name, 'toolbox_input': len(parsed), 'player_input': len(reference), 'modes': {}}
            # 只在原音高序列一致时按序比较解析时间；不把不同配对当成同一音。
            if [n.midi for n in parsed] == [n.midi for n in reference]:
                item['parse_max_onset_difference_seconds'] = max(
                    (abs(a.at-b.at) for a, b in zip(parsed, reference)), default=0)
            for j, mode in enumerate(modes):
                browser = outputs[i * len(modes) + j]
                if 'error' in browser:
                    raise RuntimeError(f'{name}: {browser["error"]}')
                rendered = hc.render(path.read_bytes(), mode=mode)
                events = [(n['time'] * 1000, n['midi']) for n in rendered['notes']]
                item['modes'][mode] = compare_events(events, browser['fit'])
            report[category].append(item)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
