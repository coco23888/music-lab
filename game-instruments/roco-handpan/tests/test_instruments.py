"""乐器表三方一致：tools/instruments.py、web/instruments.js、muscriptor 本体。

这三个地方任何一处改了没同步，界面上就会出现「选得到但模型不认」或「模型支持但选不到」。
"""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'web'))

import instruments  # noqa: E402


def js_table():
    """从 web/instruments.js 里按出现顺序取出 (id, 中文名)。"""
    text = (ROOT / 'web' / 'instruments.js').read_text(encoding='utf-8')
    pairs = re.findall(r"\[\s*'([a-z_]+)'\s*,\s*'([^']+)'", text)
    return [(key, cn) for key, cn in pairs if key != 'auto']


class InstrumentTableTests(unittest.TestCase):
    def test_count(self):
        self.assertEqual(len(instruments.IDS), 35)
        self.assertEqual(len(set(instruments.IDS)), 35, '乐器 id 不能重复')

    def test_js_matches_python(self):
        py = [(key, instruments.LABELS[key]) for key in instruments.IDS]
        self.assertEqual(js_table(), py, 'web/instruments.js 与 tools/instruments.py 不一致')

    def test_service_targets(self):
        from transcribe_service import TARGETS
        self.assertTrue(set(instruments.IDS) <= TARGETS, '服务端缺少乐器')
        self.assertIn('auto', TARGETS)

    def test_muscriptor_agrees(self):
        exe = ROOT / 'lab' / 'muscriptor' / '.venv' / ('Scripts' if sys.platform == 'win32' else 'bin') / (
            'muscriptor.exe' if sys.platform == 'win32' else 'muscriptor')
        if not exe.exists():
            self.skipTest('本机没装 muscriptor')
        out = subprocess.run([str(exe), 'list-instruments'], capture_output=True, text=True, timeout=60)
        listed = {line.strip() for line in out.stdout.splitlines() if line.strip()}
        self.assertEqual(listed, set(instruments.IDS),
                         '与 muscriptor list-instruments 不一致（模型升级后要同步本表）')

    def test_labels_are_chinese(self):
        for key in instruments.IDS:
            cn = instruments.LABELS[key]
            self.assertTrue(re.search(r'[\u4e00-\u9fff]', cn), f'{key} 中文名缺失：{cn}')


if __name__ == '__main__':
    unittest.main()
