"""Check real touch scrolling, compact controls and round pads at phone widths.

Start web/serve.py first, then py -3.13 web/tools/check_mobile.py.
"""
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path(__file__).parent / '_shots'
OUT.mkdir(exist_ok=True)


def swipe(page, cdp, x, y):
    cdp.send('Input.dispatchTouchEvent', {'type':'touchStart', 'touchPoints':[{'x':x,'y':y}]})
    for delta in [15, 40, 75, 110, 150]:
        cdp.send('Input.dispatchTouchEvent', {'type':'touchMove', 'touchPoints':[{'x':x,'y':y-delta}]})
        page.wait_for_timeout(25)
    cdp.send('Input.dispatchTouchEvent', {'type':'touchEnd', 'touchPoints':[]})
    page.wait_for_timeout(200)
    return page.evaluate('scrollY')


with sync_playwright() as p:
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={'width':390,'height':844}, is_mobile=True, has_touch=True, device_scale_factor=1)
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.goto('http://127.0.0.1:8777/', wait_until='networkidle')
    page.wait_for_function('window.__player && __pan.buffers.size === 9')
    page.evaluate('''async () => {
      const song=HandpanMidi.parse(await (await fetch('songs/mid/chengnan-tk.mid')).arrayBuffer());
      __player.loadNotes(song.notes,{title:'城南花已开 · transkun',bpm:song.bpm});
    }''')
    for width in [320, 360, 390, 430, 720]:
        page.set_viewport_size({'width':width,'height':844})
        page.wait_for_timeout(120)
        checks = page.evaluate('''() => {
          const rect = id => document.getElementById(id).getBoundingClientRect();
          const pad=document.querySelector('.pad-base').getBoundingClientRect();
          const v=rect('ply-volume'), s=rect('ply-speed'), f=rect('ply-fit'), t=rect('ply-track'), p=rect('ply-play');
          return {width:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth,
            round:Math.abs(pad.width-pad.height)<1,
            compactVolume:Math.abs(v.y-s.y)<2 && Math.abs(v.y-f.y)<2,
            compactProgress:Math.abs((t.y+t.height/2)-(p.y+p.height/2))<2,
            fieldsFit:f.right<=v.left && s.right<=f.left && v.right<=innerWidth};
        }''')
        print(checks)
        assert not checks['overflow'] and all(checks[k] for k in ['round','compactVolume','compactProgress','fieldsFit'])
        page.evaluate('__player.sheet.draw(33)')
        page.screenshot(path=str(OUT / f'mobile-{width}.png'), full_page=True)

    page.set_viewport_size({'width':390,'height':844})
    cdp = ctx.new_cdp_session(page)
    for region in ['pad', 'blank', 'card', 'sheet']:
        page.evaluate('scrollTo(0,0)')
        page.wait_for_timeout(200)
        point = page.evaluate('''region => {
          const selectors={pad:'.pad[data-midi="57"] .pad-base',blank:'#pan-wrap',card:'.deck-title',sheet:'#sheet'};
          const r=document.querySelector(selectors[region]).getBoundingClientRect();
          return {x:region==='blank'?r.x+5:r.x+r.width/2,y:Math.min(innerHeight-90,r.y+r.height/2)};
        }''', region)
        moved = swipe(page, cdp, **point)
        print('swipe', region, moved)
        assert moved > 20, f'{region} blocks scrolling'
    page.evaluate('scrollTo(0,0)')
    page.wait_for_timeout(150)
    page.touchscreen.tap(190, 294)
    page.wait_for_timeout(400)
    page.locator('#ply-play').click()
    page.wait_for_timeout(120)
    assert page.evaluate('__player.playing && __pan.ctx.state === "running"')
    page.locator('#ply-play').click()
    for route in ['make', 'play']:
        page.locator(f'a.route-link[href="#/{route}"]').click()
        page.wait_for_timeout(100)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert not errors, errors
    print('Touch scroll, layouts, playback, routes: PASS')
    browser.close()
