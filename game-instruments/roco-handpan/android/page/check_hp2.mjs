/* 用工具箱 handpan_core.build_hp2 做往返，确认 APP 解码不移调、不改音。 */
import { createRequire } from 'node:module';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const require = createRequire(import.meta.url);
const hp2 = require('./hp2.js');
const here = path.dirname(fileURLToPath(import.meta.url));
const toolbox = path.resolve(here, '..', '..', '..', '..', '洛克工具箱').replace(/\\/g, '/');

const py = spawnSync('py', ['-3.13', '-c', `
import json, base64, sys
sys.path.insert(0, ${JSON.stringify(toolbox)})
from handpan_core import build_hp2
rendered = {
  "summary": {
    "title": "试奏", "bpm": 120, "shift": -2,
    "notes_in": 3, "notes_out": 3, "onsets": 2,
    "chords": 1, "minor": 0, "major": 0, "clash": 0, "off_key": 0,
    "verdict": {"level": "ok", "text": "这首能弹"},
  },
  "meta": {"format": 0, "tracks": 1, "ppq": 480, "tempo": 120, "time_sig": "4/4",
           "key_sig": "", "track_names": ["试奏"], "channels": [0], "note_count": 3,
           "unclosed": 0, "range": [60, 64], "seconds": 1.0},
  "notes": [
    {"time": 0.0, "midi": 60, "dur": 0.5, "vel": 0.8},
    {"time": 0.0, "midi": 64, "dur": 0.5, "vel": 0.8},
    {"time": 0.5, "midi": 52, "dur": 0.4, "vel": 0.7},
  ],
}
packed = build_hp2(rendered, source_name="t.mid", source_bytes=8, source_hash="ab", mode="full")
raw = json.dumps(packed["payload"], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
print(packed["text"])
print("---")
print("ROCOBOX-HP2J:" + base64.b64encode(raw).decode("ascii"))
`], { encoding: 'utf8' });

if (py.status !== 0) {
  console.error(py.stderr || py.stdout);
  process.exit(1);
}
const parts = py.stdout.trim().split('---').map((s) => s.trim());
const zipped = parts[0];
const raw = parts[1];

function near(a, b) { return Math.abs(a - b) < 1e-6; }

let failed = 0;
function check(name, cond) {
  if (!cond) { failed++; console.error('FAIL', name); }
  else console.log('ok', name);
}

const decoded = await hp2.decode(zipped);
check('title', decoded.title === '试奏');
check('bpm', decoded.bpm === 120);
check('count', decoded.notes.length === 3);
check('chord kept', near(decoded.notes[0].time, 0) && near(decoded.notes[1].time, 0));
check('midi not shifted', decoded.notes[0].midi === 60 && decoded.notes[1].midi === 64 && decoded.notes[2].midi === 52);
check('third time', near(decoded.notes[2].time, 0.5));
check('verdict shown only', decoded.verdict === '这首能弹');

const broken = zipped.slice(0, 20) + '\n' + zipped.slice(20);
const decoded2 = await hp2.decode(broken);
check('whitespace', decoded2.notes.length === 3);

const decodedJ = await hp2.decode(raw);
check('hp2j', decodedJ.notes[1].midi === 64);

await hp2.decode('ROCOM-HP1:aaaa').then(
  () => { failed++; console.error('FAIL reject hp1'); },
  (err) => check('reject hp1', /另一套串/.test(err.message))
);
await hp2.decode('ROCOBOX-HP2:!!!!').then(
  () => { failed++; console.error('FAIL bad base64'); },
  (err) => check('bad base64', /base64/.test(err.message))
);

if (failed) process.exit(1);
console.log('hp2 roundtrip ok');
