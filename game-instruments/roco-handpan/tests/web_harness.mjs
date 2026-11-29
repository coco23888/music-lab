// 跨语言对照用：在 Node 里加载 web/midi.js、arrange.js、fit.js、io.js（纯逻辑，无 DOM），
// 读 stdin 的 JSON 任务，输出 JSON 结果。被 tests/test_cross_language.py 调用。
// arrange.js 必须排在 fit.js 前面：fit.js 只有在 HandpanArrange 存在时才会走
// auto/clear/rich 三档编配，漏了它会静默退化成 full（量出来三档一模一样）。
import { readFileSync } from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', 'web');
const sandbox = { console };
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
for (const f of ['midi.js', 'arrange.js', 'fit.js', 'io.js']) vm.runInContext(readFileSync(path.join(WEB, f), 'utf8'), sandbox, { filename: f });

const jobs = JSON.parse(readFileSync(0, 'utf8'));
const out = jobs.map((job) => {
  try {
    if (job.kind === 'midi') {
      const buf = readFileSync(job.path);
      const m = sandbox.HandpanMidi.parse(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), job.opts || {});
      const res = { bpm: m.bpm, notes: m.notes.map((n) => [Math.round(n.time * 1000), n.midi]) };
      if (job.simplify) {
        const a = sandbox.HandpanFit.adapt(m.notes, { simplify: job.simplify, contour: job.contour || 0 });
        res.fit = a.notes.map((n) => [Math.round(n.time * 1000), n.midi]);
        res.fitv = a.notes.map((n) => [Math.round(n.time * 1000), n.midi, Math.round(n.vel * 100) / 100]);
        res.shift = a.report.shift;
      }
      return res;
    }
    if (job.kind === 'score') {
      const r = sandbox.HandpanIO.parseScore(job.text, job.opts);
      return { bpm: r.bpm, title: r.title, notes: r.notes.map((n) => [Math.round(n.time * 1000), n.midi]) };
    }
    if (job.kind === 'format') {
      return { text: sandbox.HandpanIO.formatScore(job.notes, job.meta) };
    }
    return { error: 'unknown job' };
  } catch (err) {
    return { error: String(err.message || err) };
  }
});
process.stdout.write(JSON.stringify(out));
