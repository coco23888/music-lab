"""Render the actual browser audio engine offline; compare the three Chengnan scores.

Usage: py -3.13 tools/audit_playback.py --label before
Requires local Python playwright + Chromium. No external website or audio device needed.
"""
import argparse
import functools
import http.server
import json
from pathlib import Path
import threading
import subprocess

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def git_show(ref, rel):
    """取某个修订里的文件内容。并入 MusicResearch 后本目录不再是仓库根，
    新提交要加路径前缀；归档库 rocom-handpan 里的老提交仍在原路径。两种都试。"""
    prefix = subprocess.check_output(['git', 'rev-parse', '--show-prefix'], cwd=ROOT, text=True).strip()
    last = None
    for path in (prefix + rel, rel):
        try:
            return subprocess.check_output(['git', 'show', f'{ref}:{path}'], cwd=ROOT).decode('utf-8')
        except subprocess.CalledProcessError as e:
            last = e
    raise SystemExit(f'找不到 {ref}:{rel}。老提交要先从归档库取：\n'
                     '  git fetch https://github.com/coco23888/rocom-handpan.git main:refs/remotes/archive/main') from last


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--label', default='current')
    ap.add_argument('--engine-ref', help='Read web/audio.js from this git revision for a baseline')
    args = ap.parse_args()
    out = ROOT / 'out' / 'audio-audit'
    out.mkdir(parents=True, exist_ok=True)
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(ROOT / 'web')))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f'http://127.0.0.1:{server.server_port}/')
        page.wait_for_function('window.HandpanAudio && window.HandpanMidi && window.HandpanFit')
        if args.engine_ref:
            page.evaluate(git_show(args.engine_ref, 'web/audio.js'))
        for name, file in [('rocomusic', '53f89596-c009-47a2-bcb7-ea19fc496e29'), ('transkun', 'chengnan-tk'), ('muscriptor', 'chengnan-ms')]:
            for verb in [0, 0.12]:
                result = page.evaluate('''async ({file, verb}) => {
                    let seed = 12345;
                    Math.random = () => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296);
                    const ab = await (await fetch('songs/mid/' + file + '.mid')).arrayBuffer();
                    const raw = HandpanMidi.parse(ab).notes;
                    const notes = HandpanFit.adapt(raw, {simplify:'full'}).notes;
                    const end = Math.max(...notes.map(n => n.time)) + 6;
                    const offline = new OfflineAudioContext(2, Math.ceil(end * 44100), 44100);
                    const original = window.AudioContext;
                    window.AudioContext = function() { return offline; };
                    const engine = new HandpanAudio();
                    engine.init(); window.AudioContext = original;
                    engine.setReverb(verb);
                    await engine.load(await (await fetch('assets/notes.json')).json(), null, location.origin+'/assets/notes.json');
                    await engine.restReady;
                    Object.defineProperty(offline, 'state', {value:'running'});
                    let repeats=0, minGap=Infinity, maxChord=0;
                    const last=new Map(), groups=new Map();
                    for (const n of notes) {
                        const gap=n.time-(last.get(n.midi) ?? -Infinity);
                        if(gap < .35) repeats++;
                        minGap=Math.min(gap,minGap); last.set(n.midi,n.time);
                        const k=Math.round(n.time*1000); groups.set(k,(groups.get(k)||0)+1);
                        engine.play(n.midi, {velocity:HandpanAudio.scoreVelocity ? HandpanAudio.scoreVelocity(n.vel) : .4+n.vel*.52, at:n.time});
                    }
                    // Match the UI's 50ms chord window, not exact MIDI timestamps.
                    groups.clear();
                    for (const n of notes) { const k=Math.round(n.time*20); groups.set(k,(groups.get(k)||0)+1); }
                    maxChord=Math.max(...groups.values());
                    const buffer=await offline.startRendering();
                    let peak=0, clipped=0, sum=0, diff=0, count=0;
                    for(let ch=0;ch<2;ch++) {
                        const a=buffer.getChannelData(ch);
                        for(let i=0;i<a.length;i++) { peak=Math.max(peak,Math.abs(a[i])); if(Math.abs(a[i])>=1)clipped++; sum+=a[i]*a[i]; if(i)diff+=(a[i]-a[i-1])**2; count++; }
                    }
                    return {raw:raw.length,notes:notes.length,seconds:end-6,repeats,minGap,maxChord50ms:maxChord,peak,clipped,rms:Math.sqrt(sum/count),differenceRms:Math.sqrt(diff/count)};
                }''', {'file': file, 'verb': verb})
                result.update(name=name, verb=verb)
                results.append(result)
                print(json.dumps(result), flush=True)
        browser.close()
    server.shutdown()
    (out / f'{args.label}.json').write_text(json.dumps(results, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
