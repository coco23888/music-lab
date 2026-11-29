"""Controlled Canon overlap comparison using the real Chromium audio engine.

Produces matched-RMS WAVs and a local listening page; does not edit scores or
production sound settings. Requires Python playwright, Chromium and numpy.
"""
import base64
import functools
import http.server
import json
from pathlib import Path
import threading
import wave

import numpy as np
from playwright.sync_api import sync_playwright
from build_audio_audit_page import build_page

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'out' / 'audio-audit' / 'canon-overlap'
MODES = [('natural', 'A · 自然延音'), ('same-key', 'B · 仅同键重击时收尾'),
         ('short-tail', 'C · 每音保留 0.5 秒后淡出')]

RENDER = r'''async ({file, mode}) => {
    const builtIn = file === 'builtin';
    const parsed = builtIn
        ? HandpanIO.parseScore(await (await fetch('assets/scores/canon.score')).text())
        : HandpanMidi.parse(await (await fetch('songs/mid/' + file + '.mid')).arrayBuffer());
    const fitted = HandpanFit.adapt(parsed.notes, {simplify:'full'});
    const notes = fitted.notes.filter(n => n.time < 35).slice().sort((a,b) => a.time-b.time);
    const offline = new OfflineAudioContext(2, 40 * 44100, 44100);
    const original = window.AudioContext;
    window.AudioContext = function() { return offline; };
    const engine = new HandpanAudio();
    try { engine.init(); } finally { window.AudioContext = original; }
    engine.setReverb(0);
    // Sequential decoding makes sample variant order deterministic between renders.
    const manifest = await (await fetch('assets/notes.json')).json();
    for (const note of manifest.notes) {
        const samples = [];
        for (const file of note.files) {
            const data = await (await fetch(new URL(file, location.origin+'/assets/notes.json'))).arrayBuffer();
            const buf = await offline.decodeAudioData(data);
            const a = buf.getChannelData(0);
            let offset = 0;
            for (let i=0; i<Math.min(a.length, Math.floor(buf.sampleRate*.08)); i++) {
                if(Math.abs(a[i])>.006) {offset=Math.max(0,(i-16)/buf.sampleRate);break;}
            }
            samples.push({buf,offset});
        }
        engine.buffers.set(note.midi,samples);
    }
    Object.defineProperty(offline,'state',{value:'running'});
    let seed=12345;
    Math.random=()=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)/4294967296);
    const last=new Map(); let repeats=0;
    function fade(voice, at, seconds) {
        if(at>=voice.end)return;
        let level=voice.level;
        if(voice.releaseAt!=null && at>=voice.releaseAt)
            level=voice.releaseLevel*Math.max(0,(voice.end-at)/(voice.end-voice.releaseAt));
        const end=Math.min(voice.end,at+seconds);
        voice.gain.gain.cancelScheduledValues(at);
        voice.gain.gain.setValueAtTime(level,at);
        voice.gain.gain.linearRampToValueAtTime(0,end);
        voice.releaseAt=at;voice.releaseLevel=level;voice.end=end;voice.src.stop(end);
    }
    for(const n of notes) {
        if(n.time-(last.get(n.midi)??-Infinity)<.35)repeats++;
        last.set(n.midi,n.time);
        if(mode==='same-key') for(const v of engine.voices.get(n.midi)||[])fade(v,n.time,.045);
        engine.play(n.midi,{velocity:HandpanAudio.scoreVelocity(n.vel),at:n.time});
        if(mode==='short-tail') {
            const voice=Array.from(engine.voices.get(n.midi)).at(-1);
            fade(voice,n.time+.5,.12);
        }
    }
    const buffer=await offline.startRendering();
    const channels=[];
    for(let ch=0;ch<2;ch++) {
        const bytes=new Uint8Array(buffer.getChannelData(ch).buffer);
        let str='';
        for(let i=0;i<bytes.length;i+=32768)str+=String.fromCharCode(...bytes.subarray(i,i+32768));
        channels.push(btoa(str));
    }
    return {channels,notes:notes.length,total:fitted.notes.length,repeats,
        transpose:fitted.report.shift,
        events:notes.map(n=>[n.time,n.midi,n.vel]),sampleRate:44100};
}'''


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(ROOT / 'web')))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    reports = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function('window.HandpanAudio && window.HandpanFit && window.HandpanIO')
            for file, title in [('builtin','内置卡农'),('canon-tk','卡农 · transkun'),('canon-ms','卡农 · muscriptor')]:
                variants = []
                reference_events = None
                for mode, label in MODES:
                    result = page.evaluate(RENDER, {'file':file,'mode':mode})
                    events = result.pop('events')
                    if reference_events is None:
                        reference_events = events
                    assert events == reference_events, 'comparison changed pitch, timing or velocity'
                    data = np.stack([np.frombuffer(base64.b64decode(c), dtype='<f4') for c in result.pop('channels')], axis=1)
                    result.update(file=file, mode=mode, peak=float(np.max(np.abs(data))),
                                  clipped=int(np.count_nonzero(np.abs(data)>=1)),
                                  rms=float(np.sqrt(np.mean(data.astype('float64')**2))))
                    variants.append((mode,label,data,result))
                # Same target RMS within each score; common safety factor prevents clipping.
                reference_rms = variants[0][3]['rms']
                factors = [reference_rms / max(v[3]['rms'], 1e-12) for v in variants]
                safety = min(1., .95/max(v[3]['peak']*f for v,f in zip(variants,factors)))
                for (mode,label,data,result), factor in zip(variants,factors):
                    gain = factor*safety
                    name = f'{file}-{mode}.wav'
                    pcm = np.rint(np.clip(data*gain,-1,1)*32767).astype('<i2')
                    with wave.open(str(OUT/name),'wb') as w:
                        w.setnchannels(2);w.setsampwidth(2);w.setframerate(44100);w.writeframes(pcm.tobytes())
                    result['listeningGain']=gain
                    reports.append(result)
                    print(json.dumps(result,ensure_ascii=False),flush=True)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
    (OUT/'report.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2),encoding='utf-8')
    build_page(OUT)


if __name__ == '__main__':
    main()
