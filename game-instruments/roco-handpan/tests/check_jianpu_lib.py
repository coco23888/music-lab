"""简谱曲库验收：搜「青花瓷」→ 载入 → 真的出声；外加手贴简谱。

曲库本体 46 MB 不入库（var/jianpu/ 被 .gitignore 掉），没装就跳过，
不把「没数据」伪装成失败：
    py -3.13 web/tools/build_jianpu_lib.py <原始 data.jsonl> var/jianpu/data.jsonl
"""
import http.server
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'web'))
from serve import Handler            # noqa: E402
from transcribe_service import Jobs  # noqa: E402

PROBE = """() => {
  window.__an = __pan.ctx.createAnalyser();
  window.__an.fftSize = 2048;
  __pan.master.connect(window.__an);
  window.__rms = () => {
    const d = new Float32Array(__an.fftSize);
    __an.getFloatTimeDomainData(d);
    let s = 0;
    for (const v of d) s += v * v;
    return Math.sqrt(s / d.length);
  };
}"""


def main() -> int:
    if not (ROOT / 'var/jianpu/data.jsonl').exists():
        print('SKIP：还没生成 var/jianpu/data.jsonl（见文件头命令）')
        return 0

    Handler.jobs = Jobs()
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(f'http://127.0.0.1:{server.server_port}/#/make')
            page.wait_for_function('window.__player && window.__pan && __pan.buffers.size===9')
            try:
                page.locator('.loader').wait_for(state='hidden', timeout=20000)
            except Exception:
                pass
            page.evaluate(PROBE)

            page.click('#jp-lib > summary')
            page.wait_for_function("document.querySelector('#jp-msg').textContent.includes('曲库')")
            assert '首' in page.locator('#jp-msg').inner_text()

            page.fill('#jp-q', '青花瓷')
            page.wait_for_selector('#jp-hits .lib-item', timeout=15000)
            assert page.locator('#jp-hits .lib-item').count() >= 1

            page.locator('#jp-hits .lib-item').first.click()
            page.wait_for_function("__player.meta && __player.meta.source === '简谱'", timeout=15000)
            info = page.evaluate('({title:__player.title, raw:__player.raw.length, notes:__player.notes.length,'
                                 ' dur:__player.duration, off:__player.fitReport && __player.fitReport.offKey})')
            assert '青花瓷' in info['title'], info
            assert info['raw'] > 100 and info['notes'] > 50, info
            assert info['dur'] > 30, info

            page.click('#ply-play')
            page.wait_for_function('__player.playing', timeout=5000)
            peak = 0.0
            for _ in range(20):
                page.wait_for_timeout(80)
                peak = max(peak, page.evaluate('__rms()'))
            page.evaluate('__player.pause()')
            assert peak > 0.01, '没听到声音，RMS=%.4f' % peak

            # 手贴：四小节小星星开头，14 个音
            page.fill('#jp-text', '1 1 5 5 | 6 6 5 - | 4 4 3 3 | 2 2 1 -')
            page.click('#jp-load')
            page.wait_for_function('__player.raw.length === 14')
            assert page.evaluate('__player.notes.length') >= 14
            assert '14 个音' in page.locator('#jp-msg').inner_text()

            assert not errors, errors
            print('{"ok": true, "title": "%s", "raw": %d, "notes": %d, "rms": %.3f}'
                  % (info['title'], info['raw'], info['notes'], peak))
            browser.close()
    finally:
        server.shutdown()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
