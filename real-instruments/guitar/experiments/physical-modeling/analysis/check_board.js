#!/usr/bin/env node
/* P0-a1 验收：看板列是否从变调夹起算、data-f 是否仍是绝对品、paintFingers 是否对得上 */
const fs = require("fs");
const { JSDOM } = require("jsdom");

const html = fs.readFileSync(process.argv[2], "utf8");
const js = html.split("<script>")[1].split("</script>")[0];

class Node { constructor() { this.gain = { value: 1, setTargetAtTime() {}, setValueAtTime() {}, linearRampToValueAtTime() {}, cancelScheduledValues() {} }; this.frequency = { value: 0 }; this.Q = { value: 0 }; this.threshold = { value: 0 }; this.ratio = { value: 0 }; } connect(n) { return n; } disconnect() {} start() {} stop() {} }
const w = new JSDOM(html, { runScripts: "outside-only" }).window;
w.AudioContext = class { constructor() { this.sampleRate = 44100; this.currentTime = 0; this.destination = new Node(); } resume() {} createGain() { return new Node(); } createBiquadFilter() { return new Node(); } createDynamicsCompressor() { return new Node(); } createBufferSource() { return new Node(); } createBuffer() { return { copyToChannel() {}, getChannelData() { return new Float32Array(10); } }; } };
w.TextDecoder = TextDecoder;
w.eval(js);
const G = w.GuitarSynth, doc = w.document;

let fail = 0;
const ok = (c, m) => { console.log((c ? "  PASS  " : "  FAIL  ") + m); if (!c) fail++; };
const cols = () => [...doc.querySelectorAll('.s[data-i="0"] .c')].map(e => +e.dataset.f);
const head = () => [...doc.querySelectorAll(".hd b")].map(e => e.textContent);

// ── capo = 0 ──
G.drawBoard(0);
ok(JSON.stringify(cols()) === JSON.stringify([...Array(16).keys()]), "capo0: 列 data-f = 0..15  " + cols().join(","));
ok(head().filter(Boolean).join(",") === "0,3,5,7,9,12,15", "capo0: 表头 = 0,3,5,7,9,12,15  " + head().filter(Boolean).join(","));
ok(doc.querySelectorAll(".c.cp").length === 0, "capo0: 没有变调夹标记");
ok(doc.querySelector('.s[data-i="0"] .c').classList.contains("c"), "capo0: 首列存在");

// ── capo = 3 ──
G.drawBoard(3);
const c3 = cols();
ok(c3[0] === 3 && c3[15] === 18, "capo3: 可见 3..18  " + c3[0] + ".." + c3[15]);
ok(c3.length === 16, "capo3: 仍是 16 列（屏宽不变）");
ok(head().filter(Boolean).join(",") === "3,5,7,9,12,15,17", "capo3: 表头 = 3,5,7,9,12,15,17（MARK 已补高品）  " + head().filter(Boolean).join(","));
ok(head()[0] === "3", "capo3: 最左表头是 3（0/1/2 已截掉）");
const first = doc.querySelector('.s[data-i="0"] .c');
ok(first.classList.contains("cp"), "capo3: 首列标记为变调夹");

// ── capo = 5 ──
G.drawBoard(5);
ok(cols()[0] === 5 && cols()[15] === 20, "capo5: 可见 5..20  " + cols()[0] + ".." + cols()[15]);

// ── paintFingers 一致性：空弦(f=0) 在 capo3 下应落在 data-f=3 ──
const sel = doc.getElementById("capo");
sel.value = "3"; sel.onchange({ target: sel });     // → manCapo=3, drawBoard()
G.paintFingers([{ s: 0, f: 0 }]);                   // 相对 0 品 = 空弦/夹子
const held = [...doc.querySelectorAll('.s[data-i="0"] .c.hold')].map(e => +e.dataset.f);
ok(held.length === 1 && held[0] === 3, "paintFingers: 空弦落在绝对品 3  " + JSON.stringify(held));
ok(doc.querySelector('.s[data-i="0"] .c[data-f="3"]').classList.contains("open"), "空弦圆点是空心（open）");

G.paintFingers([{ s: 1, f: 2 }]);                   // 相对 2 品 → 绝对 5
const h2 = [...doc.querySelectorAll('.s[data-i="1"] .c.hold')].map(e => +e.dataset.f);
ok(h2.length === 1 && h2[0] === 5, "paintFingers: 相对 2 品 → 绝对 5  " + JSON.stringify(h2));

// 注意：非播放状态下 drawBoard 会预先把当前和弦型的圆点画出来，
// 所以不能断言"全文档没有 hold"，只能看被 paintFingers 碰过的那一行。
G.paintFingers(null);
ok(doc.querySelectorAll('.s[data-i="1"] .c.hold').length === 0, "paintFingers(null) 清掉 s1 的高亮");
ok(doc.querySelectorAll('.s[data-i="2"] .c.hold').length === 1, "s2 的和弦预设圆点未被误清（原有行为）");

// ── 左侧默认只有弦号；音名列做成高级开关，默认关（开了才占 44px）──
G.drawBoard(3);
const lb = doc.querySelector('.s[data-i="5"] .lb').textContent;
ok(lb === "1", "左侧第 1 弦弦号 = 1  实际 " + lb);
ok(doc.querySelectorAll(".s .lb").length === 6, "六行都有弦号");
ok(!doc.getElementById("board").classList.contains("names"), "默认不显示音名列");
ok(doc.querySelectorAll(".s .nt").length === 6, "音名格已画好，等开关打开");
const ntHidden = doc.querySelector('.s[data-i="5"] .nt').textContent;
ok(ntHidden === "G4", "音名格内容是实际发声音高 G4（capo3 + 1 弦空弦）  实际 " + ntHidden);

// 打开开关：类名一加，列宽重新分配，音名可见
doc.getElementById("board").classList.add("names");
G.drawBoard(3);
ok(doc.querySelector('.s[data-i="5"] .nt').textContent === "G4", "开关打开后 1 弦仍显示 G4");
ok(doc.getElementById("board").classList.contains("names"), "board 带上 names 类（CSS 据此显示该列）");
doc.getElementById("board").classList.remove("names");

// ── 超出可见窗口 → 最右列给 › 提示，且能被下一次 paintFingers 清掉 ──
sel.value = "0"; sel.onchange({ target: sel });      // manCapo=0，窗口 0..15
G.paintFingers([{ s: 5, f: 19 }]);                   // 绝对 19 品，超出窗口
const lastCol = doc.querySelector('.s[data-i="5"] .c:last-child');
ok(lastCol.classList.contains("beyond"), "19 品（超出窗口）在最右列标 beyond");
ok(doc.querySelectorAll('.s[data-i="5"] .c.hold').length === 0, "超出时不画错位置的圆点");
G.paintFingers([{ s: 5, f: 3 }]);                    // 回到窗口内
ok(!doc.querySelector('.s[data-i="5"] .c:last-child').classList.contains("beyond"), "回到窗口内后 beyond 清除");
ok(doc.querySelector('.s[data-i="5"] .c[data-f="3"]').classList.contains("hold"), "窗口内的音正常画圆点");

console.log(fail ? "\n有 " + fail + " 项失败" : "\n全部通过");
process.exit(fail ? 1 : 0);
