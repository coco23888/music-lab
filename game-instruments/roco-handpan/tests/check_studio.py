"""真实浏览器验证制谱会话；--audio 跑实际模型的音频上传闭环。"""
import argparse
import http.server
import json
from pathlib import Path
import sys
import threading
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'web'))
from serve import Handler
from transcribe_service import Jobs


def _vlq(n):
    out = bytearray([n & 0x7f])
    n >>= 7
    while n:
        out.insert(0, (n & 0x7f) | 0x80)
        n >>= 7
    return bytes(out)


def _trk(events):
    body = b''.join(_vlq(d) + e for d, e in events)
    return b'MTrk' + len(body).to_bytes(4, 'big') + body


def band_midi():
    """现造一份「乐队版」：扫弦（密集、同刻叠音）+ 贝斯（低音）+ 人声（单声部）。
    入库样例只放真实曲目，这种测试夹具现场拼，免得仓库里躺一份假曲子。"""
    def build(items, program):
        raw = [(0, 0, bytes([0xC0, program]))]
        for tick, pitch, dur in items:
            raw.append((tick, 1, bytes([0x90, pitch, 100])))
            raw.append((tick + dur, 0, bytes([0x80, pitch, 64])))
        raw.sort(key=lambda x: (x[0], x[1]))     # 同 tick 先关后开
        ev, last = [], 0
        for tick, _, data in raw:
            ev.append((tick - last, data))
            last = tick
        ev.append((0, b'\xff\x2f\x00'))
        return _trk(ev)

    guitar = []
    for i in range(64):                          # 16 分扫弦，每个点两个音 = 和弦
        guitar.append((i * 120, 40 + (i % 7) * 6, 100))
        guitar.append((i * 120, 52 + (i % 4) * 4, 100))
    bass = [(i * 240, 30 + (i % 3) * 2, 200) for i in range(16)]
    voice = [(i * 480, 52 + (i % 5) * 3, 400) for i in range(8)]
    return (b'MThd' + (6).to_bytes(4, 'big') + (1).to_bytes(2, 'big') + (4).to_bytes(2, 'big')
            + (480).to_bytes(2, 'big')
            + _trk([(0, b'\xff\x51\x03\x07\xa1\x20'), (0, b'\xff\x2f\x00')])
            + build(guitar, 29) + build(bass, 33) + build(voice, 52))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--audio', type=Path)
    parser.add_argument('--target', default='auto')
    args = parser.parse_args()
    Handler.jobs = Jobs()
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    out = ROOT / 'out/audio-audit'; out.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
            errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(f'http://127.0.0.1:{server.server_port}/#/make')
            page.wait_for_function('window.__player && __player.studio && __player.raw.length')
            # 路由可能重建 player：确认 studio 绑的是当前实例，否则导入会落到上一个实例上
            page.wait_for_function('__player.studio.player === __player')
            page.locator('#file-input').set_input_files(ROOT / 'web/songs/mid/canon-tk.mid')
            # canon-tk 1653 音；导入整理（tidy.js）丢掉 79 个低于 A2 的音 → 1574
            page.wait_for_function('__player.fitMode === "auto" && __player.raw.length === 1574')
            assert page.evaluate('__player.meta.tidy.dropped') == 79
            original = page.evaluate('JSON.stringify(__player.raw)')
            base = page.evaluate('__player.notes.map(n=>[n.time,n.midi])')
            page.locator('#edit-a').fill('10'); page.locator('#edit-b').fill('18')
            page.locator('#edit-clear').click()
            page.wait_for_function('__player.studio.pending && __player.playing')
            after = page.evaluate('__player.notes.map(n=>[n.time,n.midi])')
            assert sorted(n for n in base if n[0]<10 or n[0]>=18) == sorted(n for n in after if n[0]<10 or n[0]>=18)
            page.locator('#edit-before').click()
            assert page.evaluate('__player.notes.map(n=>[n.time,n.midi])') == base
            page.locator('#edit-after').click()
            assert page.evaluate('__player.notes.map(n=>[n.time,n.midi])') == after
            page.locator('#edit-accept').click()
            assert page.evaluate('__player.abLoop') == {'a':10,'b':18}
            page.locator('#edit-undo').click()
            assert page.evaluate('__player.notes.map(n=>[n.time,n.midi])') == base
            page.locator('#edit-redo').click()
            assert page.evaluate('__player.notes.map(n=>[n.time,n.midi])') == after
            assert page.evaluate('JSON.stringify(__player.raw)') == original
            with page.expect_download() as download:
                page.locator('#edit-project').click()
            project = out / 'studio-roundtrip.handpan.json'; download.value.save_as(project)
            page.locator('#file-input').set_input_files(project)
            page.wait_for_function('__player.studio.regions.length === 1')
            assert page.evaluate('__player.notes.map(n=>[n.time,n.midi])') == after
            with page.expect_download() as download:
                page.locator('#edit-midi').click()
            midi = out / 'studio-roundtrip.mid'; download.value.save_as(midi)
            assert midi.read_bytes()[:4] == b'MThd'
            for width in [320,390,900]:
                page.set_viewport_size({'width':width,'height':844})
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width
            page.set_viewport_size({'width':390,'height':844})
            # 同键连击：整曲动作，导入完就该能点（不要求先进编辑模式）；屏蔽数要与界面预报一致，且不删音
            assert page.evaluate('document.getElementById("edit-dedupe").disabled') is False
            # 按钮下方那一行要在导入后就报数（以前只写 #edit-status，滚出屏幕就以为按钮坏了）
            note = page.locator('#dedupe-note').inner_text()
            assert '连击' in note and '150ms' in note, note
            # 导入 MIDI 时前端会 POST /api/scores 留档；本地服务同样落盘（var/scores）
            page.wait_for_function('document.querySelector("#transcribe-status").textContent.includes("留档")', timeout=10000)
            assert list((ROOT / 'var/scores').glob('*.mid')), '本地留档目录里应该有导入的 MIDI'
            page.locator('#edit-mode').click()
            total = page.evaluate('__player.notes.length')
            page.locator('#edit-dedupe-ms').select_option('150')
            page.locator('#edit-dedupe-mode').select_option('thin')
            thin = page.evaluate('__player.studio.describeDedupe(true)')
            assert thin['clusters'] > 0, thin
            page.locator('#edit-dedupe').click()
            muted = page.evaluate('__player.notes.filter(n=>n.muted).length')
            assert muted == thin['gone'], (muted, thin)
            # 结果要看得见：按钮下方那行换成「本次屏蔽 N 个」，浮动提示也亮起来
            assert '本次屏蔽' in page.locator('#dedupe-note').inner_text()
            assert page.evaluate('document.getElementById("toast").classList.contains("on")') is True
            assert page.evaluate('__player.notes.length') == total
            page.locator('#edit-undo').click()
            assert page.evaluate('__player.notes.filter(n=>n.muted).length') == 0
            page.locator('#edit-dedupe-mode').select_option('first')
            first = page.evaluate('__player.studio.describeDedupe(true)')
            assert first['gone'] >= thin['gone'], (first, thin)
            page.locator('#edit-dedupe').click()
            assert page.evaluate('__player.notes.filter(n=>n.muted).length') == first['gone']
            page.locator('#edit-reset').click()
            assert page.evaluate('__player.notes.filter(n=>n.muted).length') == 0
            page.locator('#edit-mode').click()
            page.evaluate('__player.pause()')
            page.screenshot(path=str(out / 'studio-mobile.png'), full_page=True)
            # 多轨 MIDI：默认只取最像旋律的那条，别把扫弦当旋律折进九音
            page.locator('#file-input').set_input_files({'name': 'band.mid', 'mimeType': 'audio/midi', 'buffer': band_midi()})
            page.wait_for_function('__player.parts && __player.parts.length === 3')
            assert page.locator('#part-field').is_visible(), '多轨 MIDI 应显示声部下拉'
            assert page.evaluate('document.getElementById("part-select").value') == 'auto'
            assert page.evaluate('__player.meta.part.key') == 'trk3', page.evaluate('__player.meta.part')
            voice_n = page.evaluate('__player.raw.length')
            page.select_option('#part-select', 'all')
            page.wait_for_function('__player.raw.length > 100')
            assert page.evaluate('__player.meta.part') is None
            # 换了声部：逐音编辑按 sourceId 记，必须清空，不能串到新谱上
            page.select_option('#part-select', 'auto')
            page.wait_for_function(f'__player.raw.length === {voice_n}')
            assert page.evaluate('__player.studio.edits.size') == 0
            # 单轨文件不该出现这个下拉（canon-tk 是单轨，回到它确认一次）
            page.locator('#file-input').set_input_files(ROOT / 'web/songs/mid/canon-tk.mid')
            page.wait_for_function('__player.raw.length === 1574')
            assert page.locator('#part-field').is_hidden()
            print(json.dumps({'parts': 3, 'autoPicked': 'trk3', 'voiceNotes': voice_n}), flush=True)
            print(json.dumps({'original':1574,'auto':len(base),'edited':len(after),'projectRoundTrip':True,'mobileWidths':[320,390,900]}), flush=True)
            if args.audio:
                page.get_by_text('只想转录某个声部？', exact=False).click()
                page.locator('#transcribe-target').select_option(args.target)
                page.locator('#file-input').set_input_files(args.audio.resolve())
                page.wait_for_function('document.querySelector("#transcribe-status").textContent.includes("已完成") || document.querySelector("#transcribe-status").textContent.includes("转换失败")', timeout=600000)
                status = page.locator('#transcribe-status').inner_text()
                print(status, flush=True)
                assert '已完成' in status, status
                assert page.evaluate('__player.raw.length > 0 && __player.notes.length > 0 && __player.fitMode === "auto"')
                print(json.dumps(page.evaluate('({raw:__player.raw.length,notes:__player.notes.length,duration:__player.duration})')),flush=True)
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown(); server.server_close(); Handler.jobs.close()


if __name__ == '__main__':
    main()
