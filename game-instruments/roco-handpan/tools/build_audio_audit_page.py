"""Build the phone-friendly listening page without rerendering any audio."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'out' / 'audio-audit' / 'canon-overlap'


def build_page(out=OUT):
    cards = []
    for file, title in [('builtin', '内置卡农'), ('canon-tk', '卡农 · transkun'), ('canon-ms', '卡农 · muscriptor')]:
        cards.append(f'<section><h2>{title}</h2>')
        for mode, label in [('natural', 'A · 自然延音'), ('same-key', 'B · 仅同键重击时收尾'), ('short-tail', 'C · 每音保留 0.5 秒后淡出')]:
            name = f'{file}-{mode}.wav'
            cards.append(f'''<div class="track" data-file="{name}"><h3>{label}</h3>
<button class="load" type="button">加载并试听</button><span class="status" role="status">40 秒 · 点击后加载</span>
<progress hidden max="100" value="0" aria-label="音频加载进度"></progress>
<audio controls preload="none" hidden aria-label="{title} {label}"></audio></div>''')
        cards.append('</section>')
    html = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>卡农叠音试听对照</title><style>
*{box-sizing:border-box}body{font:16px/1.7 system-ui;background:#121820;color:#e5edf4;max-width:850px;margin:auto;padding:20px}
section{padding:18px;background:#1d2733;border-radius:16px;margin:20px 0}h1{font-size:25px}h2{font-size:20px}h3{font-size:16px;font-weight:500}
.track{margin:20px 0;border-top:1px solid #354152;padding-top:8px}audio,progress{width:100%;margin-top:12px}audio{display:block}
[hidden]{display:none!important}p,.status{color:#bbc9d7}.status{display:block;font-size:14px;margin-top:8px}
button{padding:10px 16px;min-height:44px;border-radius:8px;border:0;background:#c2e2fa;color:#102030;font:inherit}button:disabled{opacity:.65}
</style><h1>卡农：延音重叠试听</h1>
<p>每段 40 秒（前 35 秒演奏，另留 5 秒尾音）。点选一段后下载，显示进度；加载完成才出现播放条。每段约 7 MB，慢网络请稍等。</p>
<p>同一首 A/B/C 的音符、起音时间、力度、采样变体和音高一致，均无混响；只改变尾音。每首内部按整段 RMS 匹配音量。</p>
<p>A 是自然延音；B 只收掉同键旧音；C 缩短全部尾音，仅用于定位。请选择同一首、同一时间对比。</p>
<button id="sync" type="button">记住当前时间，切换后从这里试听</button><span id="position" class="status">对比位置：0:00</span>
''' + ''.join(cards) + '''
<p>这是独立试听页，未改变正式播放器的音色。若 A 文件干净而实时播放有杂音，继续排查实时播放；若 A 也有相同沙声，再比较 B/C。</p>
<script>
(() => {
  'use strict';
  let current = null, pending = null, position = 0;
  const tracks = [...document.querySelectorAll('.track')];
  function setPosition(audio) { if(Number.isFinite(audio.duration)) audio.currentTime = Math.min(position, Math.max(0, audio.duration-.01)); }
  function reset(row) {
    const audio=row.querySelector('audio');audio.pause();audio.removeAttribute('src');audio.load();audio.hidden=true;
    if(row.blobURL){URL.revokeObjectURL(row.blobURL);row.blobURL=null;}
  }
  async function start(audio,status) {
    setPosition(audio);
    try { await audio.play();status.textContent='已加载 · 40 秒'; }
    catch { status.textContent='已加载 · 请点播放条的播放按钮'; }
  }
  tracks.forEach(row => {
    const audio=row.querySelector('audio'), button=row.querySelector('button'), status=row.querySelector('.status'), progress=row.querySelector('progress');
    audio.addEventListener('play',()=>{current=audio;tracks.forEach(r=>{const other=r.querySelector('audio');if(other!==audio)other.pause();});});
    audio.addEventListener('error',()=>{status.textContent='音频解码或加载失败，请点击重试';button.disabled=false;button.textContent='重新加载';reset(row);});
    button.addEventListener('click',async()=>{
      if(audio.readyState>=1){await start(audio,status);return;}
      if(pending)pending.abort();
      const controller=new AbortController();pending=controller;
      tracks.forEach(r=>{if(r!==row)reset(r);});
      button.disabled=true;progress.hidden=false;progress.value=0;status.textContent='正在连接…';
      try {
        if(location.protocol==='file:') {
          // Local playback has no HTTP fetch; keep native controls for the user gesture.
          audio.src=row.dataset.file;audio.hidden=false;audio.load();status.textContent='本地音频 · 请点播放';return;
        }
        const response=await fetch(row.dataset.file+'?v=pcm40', {credentials:'same-origin',cache:'no-cache',signal:controller.signal});
        if(!response.ok)throw new Error(response.status===401?'登录已失效，请刷新页面重新登录':'音频请求失败（HTTP '+response.status+'）');
        const reader=response.body.getReader(), chunks=[];let received=0;
        const total=Number(response.headers.get('Content-Length'))||0;
        while(true){
          const {done,value}=await reader.read();if(done)break;chunks.push(value);received+=value.length;
          if(total){progress.value=received/total*100;status.textContent='正在加载 '+Math.floor(received/total*100)+'%';}
          else{progress.removeAttribute('value');status.textContent='已下载 '+(received/1048576).toFixed(1)+' MB';}
        }
        if(controller.signal.aborted)throw new DOMException('Aborted','AbortError');
        if(total && received!==total)throw new Error('下载不完整，请重试');
        const blob=new Blob(chunks,{type:'audio/wav'});
        const head=new Uint8Array(await blob.slice(0,12).arrayBuffer());
        if(String.fromCharCode(...head.slice(0,4))!=='RIFF'||String.fromCharCode(...head.slice(8,12))!=='WAVE')throw new Error('服务器返回的不是 WAV 音频');
        row.blobURL=URL.createObjectURL(blob);
        const ready=new Promise((resolve,reject)=>{
          const cleanup=()=>{clearTimeout(timer);audio.removeEventListener('loadedmetadata',ok);audio.removeEventListener('error',bad);controller.signal.removeEventListener('abort',abort);};
          const ok=()=>{cleanup();resolve();},bad=()=>{cleanup();reject(new Error('浏览器无法解码该音频'));},abort=()=>{cleanup();reject(new DOMException('Aborted','AbortError'));};
          const timer=setTimeout(()=>{cleanup();reject(new Error('解码超时，请重试'));},15000);
          audio.addEventListener('loadedmetadata',ok);audio.addEventListener('error',bad);controller.signal.addEventListener('abort',abort,{once:true});
        });
        audio.src=row.blobURL;audio.load();await ready;
        if(controller.signal.aborted)throw new DOMException('Aborted','AbortError');
        audio.hidden=false;button.textContent='从对比位置试听';await start(audio,status);
      } catch(error) {
        reset(row);status.textContent=error.name==='AbortError'?'已切换到其他音轨，点击可重新加载':error.message;button.textContent='重新加载';
      } finally {
        button.disabled=false;progress.hidden=true;if(pending===controller)pending=null;
      }
    });
  });
  document.getElementById('sync').onclick=()=>{
    if(current && Number.isFinite(current.currentTime))position=current.currentTime;
    document.getElementById('position').textContent='对比位置：'+Math.floor(position/60)+':'+String(Math.floor(position%60)).padStart(2,'0');
  };
})();
</script></html>'''
    (out / 'index.html').write_text(html, encoding='utf-8')
    return out / 'index.html'


if __name__ == '__main__':
    print(build_page())
