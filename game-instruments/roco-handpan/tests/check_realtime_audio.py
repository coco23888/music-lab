"""Compare DSP output before/after graph reuse and exercise real-time scheduling."""
import argparse
import functools
import http.server
import json
import os
import subprocess
from pathlib import Path
import threading

from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'out'/'audio-audit'


def git_show(ref, rel):
    """取某个修订里的文件内容。

    2026-11-29 并入 MusicResearch 后本目录不再是仓库根，新提交里的路径要加前缀；
    而归档库 rocom-handpan 里的老提交（如 93ff186）仍在原路径。两种都试。
    """
    prefix=subprocess.check_output(['git','rev-parse','--show-prefix'],cwd=ROOT,text=True).strip()
    last=None
    for path in (prefix+rel, rel):
        try:
            return subprocess.check_output(['git','show',f'{ref}:{path}'],cwd=ROOT).decode('utf-8')
        except subprocess.CalledProcessError as e:
            last=e
    raise SystemExit(f'找不到 {ref}:{rel}。老提交要先从归档库取：\n'
                     '  git fetch https://github.com/coco23888/rocom-handpan.git main:refs/remotes/archive/main') from last


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--online',action='store_true')
    ap.add_argument('--baseline-ref', default='93ff186', help='Git revision before audio graph and sheet optimizations')
    args=ap.parse_args()
    server=None
    credentials=None
    if args.online:
        url=(os.environ.get('HANDPAN_BASE') or 'http://127.0.0.1:17276') + '/?realtime=2'
        credentials={'username':'handpan','password':(ROOT/'dist'/'handpan_pass.txt').read_text().strip()}
    else:
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self,*args):pass
        server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(ROOT/'web')))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        url=f'http://127.0.0.1:{server.server_port}/'
    reports=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch()
            ctx=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,http_credentials=credentials)
            page=ctx.new_page();errors=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(url,wait_until='domcontentloaded')
            page.wait_for_function('window.__player && __player.notes.length && __pan.buffers.size===9')
            page.evaluate('async()=>{await __pan.restReady}')
            page.evaluate('()=>{window.AfterAudio=HandpanAudio;window.AfterSheet=HandpanSheet}')
            if not args.online:
                def baseline_file(name):
                    return git_show(args.baseline_ref, 'web/' + name)
                page.evaluate(baseline_file('audio.js'))
                page.evaluate('()=>{window.BeforeAudio=HandpanAudio;window.HandpanAudio=AfterAudio}')
                page.evaluate(baseline_file('sheet.js'))
                page.evaluate('()=>{window.BeforeSheet=HandpanSheet;window.HandpanSheet=AfterSheet}')
                for file in ['canon-tk','canon-ms']:
                    result=page.evaluate('''async file=>{
                      const raw=HandpanMidi.parse(await(await fetch('songs/mid/'+file+'.mid')).arrayBuffer());
                      const notes=HandpanFit.adapt(raw.notes,{simplify:'full'}).notes.filter(n=>n.time>=10&&n.time<35).sort((a,b)=>a.time-b.time);
                      const rate=__pan.ctx.sampleRate;
                      let seed=12345;const random=Math.random;
                      const render=async Engine=>{
                        seed=12345;Math.random=()=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)/4294967296);
                        const context=new OfflineAudioContext(2,30*rate,rate),counts={};
                        for(const key of ['createBufferSource','createGain','createStereoPanner','createConvolver']){
                          const original=context[key].bind(context);counts[key]=0;context[key]=()=>{counts[key]++;return original()};
                        }
                        const original=window.AudioContext;window.AudioContext=function(){return context};
                        const engine=new Engine();try{engine.init()}finally{window.AudioContext=original}
                        engine.buffers=__pan.buffers;engine.pans=new Map(__pan.pans);
                        Object.defineProperty(context,'state',{value:'running'});
                        seed=54321;
                        for(const n of notes)engine.play(n.midi,{velocity:Engine.scoreVelocity(n.vel),at:n.time-10});
                        const buffer=await context.startRendering();return {buffer,counts};
                      };
                      try {
                        const before=await render(BeforeAudio),after=await render(AfterAudio);
                        let peakDifference=0,power=0,error=0;
                        for(let ch=0;ch<2;ch++){
                          const a=before.buffer.getChannelData(ch),b=after.buffer.getChannelData(ch);
                          for(let i=0;i<a.length;i++){const d=a[i]-b[i];peakDifference=Math.max(peakDifference,Math.abs(d));error+=d*d;power+=a[i]*a[i];}
                        }
                        return {file,notes:notes.length,peakDifference,relativeError:Math.sqrt(error/power),before:before.counts,after:after.counts};
                      } finally {Math.random=random;}
                    }''',file)
                    assert result['peakDifference']<2e-6,result
                    assert result['after']['createConvolver']==0,result
                    assert result['after']['createStereoPanner']<=9,result
                    reports.append(result);print(json.dumps(result),flush=True)
                visual=page.evaluate('''async()=>{
                  const raw=HandpanMidi.parse(await(await fetch('songs/mid/canon-ms.mid')).arrayBuffer());
                  const notes=HandpanFit.adapt(raw.notes,{simplify:'full'}).notes;
                  notes.push({midi:60,time:0,dur:100,vel:.8});
                  const make=Engine=>{const canvas=document.createElement('canvas');document.body.append(canvas);canvas.style.width='390px';canvas.style.height='220px';
                    const sheet=new Engine(canvas,__player.sheet.rows);sheet.setNotes(notes);return sheet;};
                  const before=make(BeforeSheet),after=make(AfterSheet);const differences=[];
                  for(const time of [0,20,80,130,250,0]){before.draw(time);after.draw(time);
                    const a=before.ctx.getImageData(0,0,before.cv.width,before.cv.height).data,b=after.ctx.getImageData(0,0,after.cv.width,after.cv.height).data;
                    let count=0;for(let i=0;i<a.length;i++)if(a[i]!==b[i])count++;differences.push({time,count});
                  }
                  before.cv.remove();after.cv.remove();return differences;
                }''')
                assert all(r['count']==0 for r in visual),visual
                reports.append({'sheetPixelComparison':visual});print('Sheet output unchanged, including long notes and backwards seeks.',flush=True)
            page.click('#ply-play');page.wait_for_function('__player.playing');page.evaluate('__player.stop()')
            for file in ['canon-tk','canon-ms']:
                page.evaluate('''async file=>{
                  const parsed=HandpanMidi.parse(await(await fetch('songs/mid/'+file+'.mid')).arrayBuffer());
                  __player.loadNotes(parsed.notes,{title:file,bpm:parsed.bpm});__player.play(70);
                }''',file)
                page.wait_for_function('__player.playing')
                # Main-thread stall shorter than the existing 1.5s lookahead must not lose notes.
                page.evaluate('()=>{const end=performance.now()+350;while(performance.now()<end){}}')
                page.wait_for_timeout(2300)
                result=page.evaluate('()=>{const d=__pan.diagnostics();__player.pause();return d}')
                assert result['schedule']['late']==0 and result['schedule']['skipped']==0,result
                assert result['reverbConnected'] is False and result['panBuses']<=9,result
                reports.append({'realtime':file,**result});print(json.dumps({'realtime':file,**result}),flush=True)
            # Switching off the optional effect must actually disconnect the processing branch.
            page.evaluate('__pan.setReverb(.12)')
            assert page.evaluate('__pan.diagnostics().reverbConnected')
            page.evaluate('__pan.setReverb(0)');page.wait_for_timeout(500)
            assert not page.evaluate('__pan.diagnostics().reverbConnected')
            assert not errors,errors
            browser.close()
    finally:
        if server:server.shutdown();server.server_close()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT/('realtime-online.json' if args.online else 'realtime-check.json')).write_text(json.dumps(reports,indent=2),encoding='utf-8')


if __name__=='__main__':main()
