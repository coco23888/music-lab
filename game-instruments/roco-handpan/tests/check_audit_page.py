"""Verify lazy audio loading, 40-second metadata, playback and visible failures."""
import argparse
import functools
import http.server
import os
from pathlib import Path
import threading

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'out'/'audio-audit'/'canon-overlap'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--online', action='store_true')
    args = parser.parse_args()
    server = None
    if args.online:
        url = (os.environ.get('HANDPAN_BASE') or 'http://127.0.0.1:17276') + '/_audit/canon-overlap/?fix=lazy1'
        credentials = {'username':'handpan','password':(ROOT/'dist'/'handpan_pass.txt').read_text().strip()}
    else:
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(OUT)))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        url=f'http://127.0.0.1:{server.server_port}/'
        credentials=None
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch()
            ctx=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,http_credentials=credentials)
            page=ctx.new_page()
            errors=[];requests=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.on('request',lambda r:requests.append(r.url) if '.wav' in r.url else None)
            page.goto(url,wait_until='domcontentloaded')
            assert page.locator('.track').count()==9
            page.wait_for_timeout(300)
            assert not requests, 'page eagerly downloaded audio'
            for i in range(9):
                row=page.locator('.track').nth(i)
                row.locator('button').click()
                row.locator('audio').wait_for(state='visible',timeout=60000)
                page.wait_for_function('(i)=>{const a=document.querySelectorAll("audio")[i];return a.duration===40 && a.currentTime>0}',arg=i,timeout=15000)
                assert len(requests)==i+1, 'more than one download per selected track'
                assert page.locator('audio:visible').count()==1
                print(f'{"online" if args.online else "local"}: track {i+1}/9 duration=40; playback advances',flush=True)
                if i==0:
                    row.locator('audio').evaluate('(a)=>{a.pause();a.currentTime=12}')
                    page.locator('#sync').click()
                if i==1:
                    assert row.locator('audio').evaluate('(a)=>a.currentTime')>=12
            if not args.online:
                def failure(route):
                    route.fulfill(status=404,body='not found')
                page.route('**/*.wav?*',failure)
                row=page.locator('.track').first
                row.locator('button').click()
                page.wait_for_function('document.querySelector(".status").textContent!==""')
                row.locator('.status').filter(has_text='HTTP 404').wait_for()
                assert row.locator('button').is_enabled()
                assert row.locator('audio').is_hidden()
                page.unroute('**/*.wav?*',failure)
                # Switch away during a throttled download; the old track must not start later.
                cdp=ctx.new_cdp_session(page)
                cdp.send('Network.enable')
                cdp.send('Network.emulateNetworkConditions',{'offline':False,'latency':20,'downloadThroughput':1024*1024,'uploadThroughput':1024*1024})
                row.locator('button').click()
                page.wait_for_timeout(300)
                assert row.locator('progress').is_visible()
                page.locator('.track').nth(1).locator('button').click()
                page.locator('.track').nth(1).locator('audio').wait_for(state='visible',timeout=30000)
                assert row.locator('audio').is_hidden()
                assert '切换' in row.locator('.status').inner_text()
                print('404 retry, progress, abort on switch and remembered position passed.',flush=True)
            for width in [320,390,900]:
                page.set_viewport_size({'width':width,'height':844})
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            assert not errors,errors
            page.set_viewport_size({'width':390,'height':844})
            page.screenshot(path=str(OUT/('online-fixed.png' if args.online else 'local-fixed.png')),full_page=True)
            browser.close()
    finally:
        if server:
            server.shutdown();server.server_close()


if __name__=='__main__':
    main()
