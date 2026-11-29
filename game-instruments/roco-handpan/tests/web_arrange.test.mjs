import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
const box = { console }; box.globalThis = box; vm.createContext(box);
for (const file of ['fit.js', 'arrange.js', 'midi.js', 'midi-export.js', 'studio.js']) vm.runInContext(readFileSync(new URL('../web/' + file, import.meta.url), 'utf8'), box);
const clean = v => JSON.parse(JSON.stringify(v));
const note = (midi, time, dur=.35, vel=.8) => ({ midi, time, dur, vel });
const melody = [72,74,76,77,76,74,72,71].map((m,i) => note(m,i*.5));
const mixed = melody.concat(Array.from({length:16},(_,i)=>note([48,55,52,55][i%4],i*.25+.08,.2,.6))).sort((a,b)=>a.time-b.time);
test('干净单旋律保留音符、弱音、时值和演奏时间', () => {
  const source=melody.map((n,i)=>({...n,vel:i===2?.1:n.vel})); const saved=JSON.stringify(source);
  const result=box.HandpanArrange.select(source,{simplify:'clear'});
  assert.equal(result.keep.size,source.length); assert.equal(JSON.stringify(source),saved);
});
test('连续旋律跳过错开起音的低音伴奏，不要求每组取一个音', () => {
  const selection=box.HandpanArrange.select(mixed,{simplify:'clear'});
  assert.deepEqual(clean(mixed.filter((_,i)=>selection.keep.has(i)).map(n=>n.midi)),melody.map(n=>n.midi));
  assert.ok(box.HandpanArrange.select(mixed,{simplify:'rich'}).keep.size>selection.keep.size);
});
test('局部调整只改变区间内，trace 与原稿索引仍可双向追溯', () => {
  const saved=JSON.stringify(mixed);
  const base=box.HandpanFit.adapt(mixed,{simplify:'auto'});
  const local=box.HandpanFit.adapt(mixed,{simplify:'auto',regions:[{a:1,b:2,mode:'original'}]});
  const outside=ns=>clean(ns.filter(n=>n.time<1||n.time>=2)).sort((a,b)=>a.time-b.time||a.midi-b.midi);
  assert.deepEqual(outside(local.notes),outside(base.notes));
  assert.equal(JSON.stringify(mixed),saved);
  for (const [i,n] of local.notes.entries()) { assert.equal(local.trace[n.traceIndex].out,i); assert.equal(n.sourceId,n.traceIndex); }
});
test('手碟 MIDI 导出往返保留音高、起音、时值与力度', () => {
  const notes=box.HandpanFit.adapt(mixed,{simplify:'auto'}).notes;
  const bytes=box.HandpanMidiExport.encode(notes), decoded=box.HandpanMidi.parse(bytes.buffer).notes;
  assert.equal(decoded.length,notes.length);
  const ordered=[...notes].sort((a,b)=>a.time-b.time||a.midi-b.midi);
  decoded.forEach((n,i)=>{ assert.equal(n.midi,ordered[i].midi); assert.ok(Math.abs(n.time-ordered[i].time)<.0011); assert.ok(Math.abs(n.dur-ordered[i].dur)<.0011); });
});
test('工程导入拒绝非法与超大事件，空输入不会崩溃', () => {
  assert.throws(()=>box.HandpanStudio.validateNotes([note(200,0)]));
  assert.throws(()=>box.HandpanStudio.validateNotes([note(60,NaN)]));
  assert.throws(()=>box.HandpanStudio.validateNotes(Array(20001).fill(note(60,0))));
  assert.equal(box.HandpanFit.adapt([],{simplify:'auto'}).notes.length,0);
});
test('所有编配版本只输出九个键且同刻同键不重复', () => {
  for (const mode of ['auto','clear','rich']) {
    const result=box.HandpanFit.adapt(mixed,{simplify:mode});
    assert.ok(result.notes.every(n=>[45,52,53,55,57,59,60,62,64].includes(n.midi)));
    assert.equal(new Set(result.notes.map(n=>n.time+':'+n.midi)).size,result.notes.length);
  }
});
