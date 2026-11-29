"""Real-browser regression for bounded score scheduling, pause, seek and speed."""
import functools
import http.server
import json
from pathlib import Path
import threading
import zipfile
import argparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apk', type=Path, help='Also verify this APK contains the current source')
    args = parser.parse_args()
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(ROOT / 'web')))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    reports = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={'width':390,'height':844})
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function('window.__player && window.__pan && __pan.buffers.size===9 && __player.notes.length')
            # A genuine user gesture unlocks audio without an autoplay exemption.
            page.click('#ply-play')
            page.wait_for_function('__player.playing')
            page.evaluate('__player.stop()')
            for file in ['builtin','canon-tk','canon-ms']:
                loaded = page.evaluate('''async file => {
                    const parsed=file==='builtin' ? HandpanIO.parseScore(await (await fetch('assets/scores/canon.score')).text())
                      : HandpanMidi.parse(await (await fetch('songs/mid/'+file+'.mid')).arrayBuffer());
                    __player.loadNotes(parsed.notes,{title:file,bpm:parsed.bpm});
                    __scheduled=[];
                    if(!__pan.originalPlay)__pan.originalPlay=__pan.play;
                    __pan.play=function(midi,opts) {__scheduled.push({midi,...opts});return this.originalPlay(midi,opts)};
                    __player.play(0);
                    return {file,total:__player.notes.length,shift:__player.fitReport.shift};
                }''', file)
                page.wait_for_function('__player.playing')
                initial = page.evaluate('__pan.active.size')
                assert initial < 40 and initial < loaded['total'], (loaded, initial)
                page.wait_for_timeout(1900)
                timing = page.evaluate('''() => {
                    const played=__scheduled.slice();__player.pause();
                    return {played,origin:__player.origin,rate:__player.rate,
                      expected:__player.notes.slice().sort((a,b)=>a.time-b.time).slice(0,played.length).map(n=>({midi:n.midi,at:__player.origin+n.time/__player.rate,velocity:HandpanAudio.scoreVelocity(n.vel)})),
                      active:__pan.active.size,timer:__pan.scoreTimer};
                }''')
                assert timing['played'] == timing['expected'], 'scheduled score changed notes/time/velocity'
                assert timing['active'] == 0 and timing['timer'] is None
                before = len(timing['played'])
                page.wait_for_timeout(300)
                assert page.evaluate('__scheduled.length') == before, 'notes leaked after pause'
                page.evaluate('__scheduled=[];__player.rate=2;__player.play(20)')
                page.wait_for_function('__player.playing && __scheduled.length>0')
                seek = page.evaluate('''() => {
                    const ok=__scheduled.every((p,i)=>{const n=__player.notes.filter(n=>n.time>=19.995).sort((a,b)=>a.time-b.time)[i];
                      return p.midi===n.midi && Math.abs(p.at-(__player.origin+(n.time-20)/2))<1e-8});
                    const pitch=[...__pan.active].every(s=>s.playbackRate.value===1);
                    __player.stop();__player.rate=1;return {ok,pitch};
                }''')
                assert seek['ok'] and seek['pitch'], seek
                loaded.update(initialSources=initial,scheduledAfter1900ms=before)
                reports.append(loaded)
                print(json.dumps(loaded),flush=True)
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
    if args.apk:
        with zipfile.ZipFile(args.apk) as z:
            for local, asset in [('web/audio.js','audio.js'),('android/page/play.js','play.js')]:
                assert z.read('assets/www/'+asset) == (ROOT/local).read_bytes(), asset
    out = ROOT/'out'/'audio-audit'
    out.mkdir(parents=True,exist_ok=True)
    (out/'stream-check.json').write_text(json.dumps(reports,indent=2),encoding='utf-8')
    print('Browser scheduling, pause, seek and speed passed.' + (' APK source equality passed.' if args.apk else ''))


if __name__ == '__main__':
    main()
