import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

function setup() {
  const param = () => ({value: 0, events: [],
    setValueAtTime(v,t) { this.events.push(['set',v,t]); },
    linearRampToValueAtTime(v,t) { this.events.push(['ramp',v,t]); },
    cancelScheduledValues(t) { this.events=this.events.filter(e=>e[2]<t); },
    setTargetAtTime(v,t) { this.events.push(['target',v,t]); }
  });
  const node = () => ({connect(){},disconnect(){},gain:param()});
  const sources=[];
  const ctx={state:'running',currentTime:0,createGain:node,createBufferSource() {
    const src={...node(),playbackRate:param(),start(t){this.at=t;this.started=true;},stop(t){
      assert.ok(this.started, 'source must start before stop is scheduled'); this.end=t;
    }}; sources.push(src); return src;
  }};
  const timers = new Map(); let timerId = 0;
  const sandbox={URLSearchParams,location:{search:''},setTimeout(fn){timers.set(++timerId,fn);return timerId;},clearTimeout(id){timers.delete(id);}};sandbox.window=sandbox;
  vm.createContext(sandbox);
  vm.runInContext(readFileSync(new URL('../web/audio.js',import.meta.url),'utf8'),sandbox);
  const engine=new sandbox.HandpanAudio();engine.ctx=ctx;engine.dry=node();engine.reverbIn=node();
  for(const midi of [45,60])engine.buffers.set(midi,[{buf:{duration:4},offset:0}]);
  return {engine,ctx,sources,timers,Audio:sandbox.HandpanAudio};
}

test('dry sound and original velocity balance are preserved',()=>{
  const {engine,Audio}=setup();assert.equal(engine.reverbAmount,0);
  assert.equal(Audio.scoreVelocity(.4),.4+.52*.4);assert.equal(Audio.scoreVelocity(.8),.4+.52*.8);
  assert.equal(Audio.scoreVelocity(1),.92);assert.ok(Number.isFinite(Audio.scoreVelocity(NaN)));
});
test('same-key retrigger and different pitches retain their natural decay',()=>{
  const {engine,sources}=setup();engine.play(45,{at:1});engine.play(60,{at:1.1});engine.play(45,{at:1.2});
  assert.equal(sources[0].end,undefined);assert.equal(sources[1].end,undefined);
  assert.ok(sources.every(s=>s.playbackRate.value===1));
});
test('manual note inserted before queued notes does not cancel the future score',()=>{
  const {engine,sources}=setup();engine.play(45,{at:5});engine.play(45,{at:0});
  assert.equal(sources[0].end,undefined);assert.equal(sources[1].end,undefined);
  engine.play(45,{at:3});assert.equal(sources[2].end,undefined);
  assert.equal(sources[0].at,5);assert.equal(sources[0].end,undefined);
});
test('stop cancels queued notes and gently releases current sound',()=>{
  const {engine,ctx,sources}=setup();engine.play(45,{at:0});engine.play(60,{at:5});
  ctx.currentTime=.5;engine.stopAll();assert.equal(sources[0].end,.508);assert.equal(sources[1].end,.5);
  assert.equal(engine.active.size,0);assert.equal(engine.voices.size,0);
});
test('stop while browser audio is resuming does not emit a late note',async()=>{
  const {engine,ctx,sources}=setup();ctx.state='suspended';let unlock;
  ctx.resume=()=>new Promise(r=>{unlock=r;});engine.play(45);engine.stopAll();unlock();
  await Promise.resolve();assert.equal(sources.length,0);
});
test('ended callbacks of stopped generation do not remove a new voice',()=>{
  const {engine,sources}=setup();engine.play(45);engine.stopAll();engine.play(45);
  sources[0].onended();assert.equal(engine.voices.get(45).size,1);assert.equal(engine.active.size,1);
});

test('sample peaks are normalised so variants of one note are equally loud',()=>{
  const {engine}=setup();
  // 实测峰值就差 7.8 dB（-4.6 ~ -12.4 dBFS）：不归一的话同样力度敲同一个音会忽大忽小
  engine.buffers.set(45,[{buf:{duration:4},offset:0,peak:0.24}]);
  engine.buffers.set(60,[{buf:{duration:4},offset:0,peak:0.60}]);
  const levelOf=m=>[...engine.voices.get(m)][0].gain.gain.events[0][1];
  engine.play(45,{velocity:1,at:0});
  engine.play(60,{velocity:1,at:0});
  const out45=0.24*levelOf(45);const out60=0.60*levelOf(60);
  assert.ok(Math.abs(out45-out60)<1e-9,'归一后两个采样的输出峰值应相同');
  assert.ok(Math.abs(out45-0.66*0.95)<1e-9,'单音峰值应为 0.66×0.95');
  assert.equal(engine.status().trim,1.58);
});
test('near-silent or unmeasured samples are not blown up into noise',()=>{
  const {engine}=setup();
  engine.buffers.set(45,[{buf:{duration:4},offset:0,peak:0.01}]);   // 低于 MIN_PEAK
  engine.buffers.set(60,[{buf:{duration:4},offset:0}]);             // 没有 peak 字段
  const levelOf=m=>[...engine.voices.get(m)][0].gain.gain.events[0][1];
  engine.play(45,{velocity:1,at:0});engine.play(60,{velocity:1,at:0});
  assert.equal(levelOf(45),0.66);assert.equal(levelOf(60),0.66);
});
test('long scores allocate only the lookahead window and keep exact pitch/time/velocity',()=>{
  const {engine,ctx,sources,timers}=setup();
  const notes=Array.from({length:1600},(_,i)=>({midi:45,time:i*.2,vel:.4}));
  engine.scheduleScore(notes,{from:0,origin:.16,rate:1});
  assert.equal(sources.length,7);
  assert.equal(sources[1].at,.36);
  assert.equal(sources[1].buffer,engine.buffers.get(45)[0].buf);
  const pump=timers.values().next().value;timers.clear();ctx.currentTime=1;pump();
  assert.equal(sources.length,12);
  assert.equal(sources[7].at,.16+notes[7].time);
  engine.stopAll();assert.equal(timers.size,0);
});
test('seek and speed use absolute audio time, not altered sample pitch',()=>{
  const {engine,sources}=setup();
  engine.scheduleScore([{time:9,midi:45,vel:1},{time:11,midi:60,vel:.5},{time:10,midi:45,vel:.8}],{from:10,origin:.16,rate:2});
  assert.equal(sources.length,2);assert.equal(sources[0].at,.16);assert.equal(sources[1].at,.66);
  assert.ok(sources.every(s=>s.playbackRate.value===1));
});
test('late timer does not play a backlog as a sudden chord',()=>{
  const {engine,ctx,sources,timers}=setup();
  engine.scheduleScore(Array.from({length:20},(_,i)=>({time:i,midi:45,vel:.8})),{from:0,origin:.16,rate:1});
  const before=sources.length;const pump=timers.values().next().value;timers.clear();ctx.currentTime=10;pump();
  assert.equal(sources.length-before,2);assert.equal(sources[before].at,10.16);
});
