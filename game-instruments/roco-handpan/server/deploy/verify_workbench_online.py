import os
from pathlib import Path
import base64,json,urllib.request,urllib.error
from playwright.sync_api import sync_playwright
root=Path.cwd();base=os.environ.get('HANDPAN_BASE') or 'http://127.0.0.1:17276'
password=(root/'dist/handpan_pass.txt').read_text().strip()
auth='Basic '+base64.b64encode(('handpan:'+password).encode()).decode()
try:
    urllib.request.urlopen(base+'/',timeout=20)
    raise AssertionError('Authentication missing')
except urllib.error.HTTPError as e: assert e.code==401
for path in ['/','/index.html','/listening-examples/','/_audit/canon-overlap/','/api/transcription/capabilities']:
    with urllib.request.urlopen(urllib.request.Request(base+path,headers={'Authorization':auth}),timeout=30) as r:
        body=r.read();assert r.status==200
        if path=='/': assert '手碟工作台'.encode() in body
        if path.endswith('capabilities'): assert json.loads(body)['available'] is False
        print('Public authenticated URL OK:',path,flush=True)
with sync_playwright() as p:
    browser=p.chromium.launch()
    context=browser.new_context(http_credentials={'username':'handpan','password':password},viewport={'width':390,'height':844})
    page=context.new_page();errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(base+'/',wait_until='domcontentloaded',timeout=90000)
    assert page.title()=='手碟工作台 · 首页'
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    page.screenshot(path='out/audio-audit/workbench-online.png',full_page=True)
    page.get_by_role('link',name='LISTEN & COMPARE',exact=False).click()
    page.wait_for_selector('article',timeout=60000)
    for card in page.locator('article').all():
        audio=card.locator('.preview')
        audio.evaluate('(a)=>a.play()')
        page.wait_for_timeout(400)
        assert audio.evaluate('(a)=>!a.paused && a.currentTime>0 && a.duration>41')
        print('Online audio playing:',card.locator('h2').inner_text(),flush=True)
    page.goto(base+'/#/make',wait_until='domcontentloaded',timeout=90000)
    page.wait_for_url('**/index.html#/make',timeout=30000)
    page.wait_for_function('window.__player && __player.studio && __player.notes.length',timeout=90000)
    assert page.locator('#ply-fit-make').is_visible()
    assert page.locator('a[href="listening-examples/"]').is_visible()
    result=page.evaluate('async()=>{const r=await fetch("listening-examples/canon-tk-auto.handpan.json");const data=await r.json();await __player.studio.importFile(new File([JSON.stringify(data)],"canon.handpan.json"));return {raw:__player.raw.length,notes:__player.notes.length,mode:__player.fitMode};}')
    assert result=={'raw':1653,'notes':1053,'mode':'auto'},result
    print('Online legacy URL, studio and saved project OK:',result,flush=True)
    assert not errors,errors
    browser.close()
print('ONLINE VERIFICATION PASSED')
