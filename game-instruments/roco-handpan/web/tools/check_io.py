# -*- coding: utf-8 -*-
"""导入 / 导出面板自检。

验三件事：
  1. 粘贴简谱文本 → 载入 → 导出 .score 能原样回来
  2. 导出 ROCOBOX-HP2 串 → **Python 的 score_codec 能解开**（前后端格式真的对齐，不是各自自洽）
  3. Python 编出来的串 → 粘进网页能载入（反方向）
另外看手机上抽屉不掉出视口。

用法：py -3.13 tools/check_io.py     （需要 8791 端口的静态服务）
"""
from __future__ import annotations

import functools
import http.server
import json
import socketserver
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]   # 手碟/

# web/tools 与 手碟/tools 同名，但这里没有 score_codec，所以直接加 手碟/tools 到路径即可
sys.path.insert(0, str(ROOT / "tools"))
from score_codec import decode as hp2_decode, encode as hp2_encode, load_score  # noqa: E402

OUT = Path(__file__).resolve().parent / "_shots"
OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:8791/"
SCORE = ROOT / "scores" / "twinkle.score"

FAIL = []


def check(label, cond, detail=""):
    print(f"  [{'OK  ' if cond else 'FAIL'}] {label}" + (f"  {detail}" if detail else ""))
    if not cond:
        FAIL.append(label)


def open_panel(pg):
    """拆三页后导入/导出是「制谱」页里内联的面板，靠路由切过去，没有开关按钮。"""
    pg.evaluate("location.hash = '#/make'")
    pg.wait_for_timeout(320)


def serve_here(port=8791):
    """自己起静态服务，免得每次都得另开一个终端。"""
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    handler = functools.partial(Quiet, directory=str(ROOT / "web"))
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def main():
    paste_text = SCORE.read_text(encoding="utf-8")
    httpd = serve_here()
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1280, "height": 900})
        errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        pg.on("pageerror", lambda e: errs.append(str(e)))

        pg.goto(URL, wait_until="domcontentloaded")
        pg.wait_for_selector(".loader.is-done", timeout=45000)
        pg.wait_for_timeout(400)

        print("\n== 面板开合 ==")
        # io-panel 本身不设 hidden，可见性由父级 [data-pages] 控制
        check("演奏页不显示制谱面板",
              pg.evaluate("document.getElementById('io-panel').offsetParent === null"))
        open_panel(pg)
        check("切到制谱页显示面板", not pg.evaluate("document.getElementById('io-panel').hidden"))
        box = pg.evaluate("""() => {
            const c = document.getElementById('io-panel').getBoundingClientRect();
            return { w: Math.round(c.width), h: Math.round(c.height), vh: innerHeight };
        }""")
        print("   ", json.dumps(box))
        check("面板不出视口", box["h"] <= box["vh"], f'{box["h"]} vs {box["vh"]}')

        print("\n== 粘贴简谱文本 ==")
        pg.fill("#io-text", paste_text)
        pg.click("#io-load")
        pg.wait_for_timeout(900)
        st = pg.evaluate("""() => ({
            title: document.getElementById('deck-title').textContent,
            stats: document.getElementById('deck-stats').textContent,
            n: __player.notes.length,
            bpm: __player.bpm,
            closed: document.getElementById('io-panel').hidden
        })""")
        print("   ", json.dumps(st, ensure_ascii=False))
        check("标题取自首行注释", st["title"].startswith("小星星"), st["title"])
        check("BPM 读到 96", st["bpm"] == 96, str(st["bpm"]))
        check("载入后停在制谱页（内联面板不再收起）", not st["closed"])
        check("音符数 = 源文件行数（30）", st["n"] == 30, str(st["n"]))

        print("\n== 导出 .score ==")
        open_panel(pg)
        pg.click("#io-out-score")
        pg.wait_for_timeout(400)
        out_text = pg.eval_on_selector("#io-out", "el => el.value")
        head = out_text.split("\n")[:4]
        print("   ", head)
        check("首行版本标记", head[0] == "# handpan-score 2", head[0][:40])
        check("带标题行", head[2].startswith("# 小星星"), head[2][:40])
        check("带 bpm 指令", any("bpm: 96" in h for h in head), str(head))
        body = [l for l in out_text.split("\n") if l.strip() and not l.startswith("#")]
        check("每行 4 列（拍位/音/力度/时值）", len(body[0].split()) == 4, body[0])

        back = pg.evaluate("""t => {
            const r = HandpanIO.parseScore(t);
            return { n: r.notes.length, bpm: r.bpm,
                     notes: r.notes.map(n => [Math.round(n.time * 1000), n.midi]) };
        }""", out_text)
        fwd = pg.evaluate("() => __player.notes.map(n => [Math.round(n.time * 1000), n.midi])")
        check("导出 → 再解析 音符数一致", back["n"] == len(fwd), f'{back["n"]} vs {len(fwd)}')
        diff = next(((a, b) for a, b in zip(back["notes"], fwd) if a != b), None)
        check("导出 → 再解析 时值+音高逐条一致", not diff, diff or "")

        print("\n== 导出 HP2（Python 侧解得开吗）==")
        pg.click("#io-out-hp2")
        pg.wait_for_timeout(600)
        hp2 = pg.eval_on_selector("#io-out", "el => el.value").strip()
        print(f"    {hp2[:60]}…  共 {len(hp2)} 字符")
        check("前缀对", hp2.startswith("ROCOBOX-HP2:"))

        py_ok = True
        try:
            meta, rows = hp2_decode(hp2)
            print("   ", {k: meta[k] for k in ("title", "bpm", "ppq")}, f"rows={len(rows)}")
        except Exception as err:  # noqa: BLE001
            py_ok = False
            meta, rows = {}, []
            print("    Python 解码失败：", err)
        check("Python score_codec 解得开网页导出的串", py_ok)
        if py_ok:
            check("标题往返", meta["title"].startswith("小星星"), meta["title"])
            check("BPM 往返", meta["bpm"] == 96, str(meta["bpm"]))
            # decode() 给的是拍位，不是秒，得按 bpm 折回毫秒才对得上网页。
            # 容差 1ms：Python 的 round 是银行家舍入、JS 是四舍五入，312.5 会差一毫秒。
            py_ms = [[t * 60000 / meta["bpm"], m] for t, m, _ in rows]
            ok = len(py_ms) == len(fwd) and all(
                abs(a[0] - b[0]) <= 1 and a[1] == b[1] for a, b in zip(py_ms, fwd))
            first = next((a, b) for a, b in zip(py_ms, fwd)
                         if abs(a[0] - b[0]) > 1 or a[1] != b[1]) if not ok else None
            check("拍位+音高往返", ok, f"{len(rows)} 行" if ok else f"首个不同 {first}")

        print("\n== 反向：Python 编的串粘进网页 ==")
        py_title, py_rows, _py_bpm = load_score(ROOT / "scores" / "canon.score")
        py_hp2 = hp2_encode(py_title, py_rows, bpm=68, credit="check_io")
        print(f"    {py_hp2[:60]}…  共 {len(py_hp2)} 字符")
        open_panel(pg)
        pg.fill("#io-text", py_hp2)
        pg.click("#io-load")
        pg.wait_for_timeout(1200)
        got = pg.evaluate("""() => ({
            title: document.getElementById('deck-title').textContent,
            n: __player.notes.length,
            bpm: __player.bpm,
            src: document.getElementById('deck-stats').textContent
        })""")
        print("   ", json.dumps(got, ensure_ascii=False))
        check("Python 串 → 网页载入", got["n"] == len(py_rows), f'{got["n"]} vs {len(py_rows)}')
        check("BPM 68", got["bpm"] == 68, str(got["bpm"]))
        check("统计行标了 HP2", "HP2" in got["src"], got["src"])

        print("\n== 坏输入 ==")
        open_panel(pg)
        pg.fill("#io-text", "ROCOBOX-HP2:abc")
        pg.click("#io-load")
        pg.wait_for_timeout(600)
        msg = pg.eval_on_selector("#io-msg", "el => el.textContent")
        bad = pg.eval_on_selector("#io-msg", "el => el.classList.contains('is-bad')")
        check("坏串给红字提示且面板不关", bool(msg) and bad, msg)
        check("坏串不改当前曲目", pg.evaluate("() => __player.notes.length") == len(py_rows))

        pg.fill("#io-text", "这不是谱子\n随便写点")
        pg.click("#io-load")
        pg.wait_for_timeout(400)
        msg2 = pg.eval_on_selector("#io-msg", "el => el.textContent")
        check("无音符行也有提示", bool(msg2), msg2)
        # 内联面板不再有 Esc 关闭；改成验路由隔离：切回演奏页就该看不见
        pg.evaluate("location.hash = '#/play'")
        pg.wait_for_timeout(320)
        check("切回演奏页面板隐藏",
              pg.evaluate("document.getElementById('io-panel').offsetParent === null"))

        print("\n== 手机 390px ==")
        m = b.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        m.goto(URL, wait_until="domcontentloaded")
        m.wait_for_selector(".loader.is-done", timeout=45000)
        m.wait_for_timeout(500)
        m.evaluate("location.hash = '#/make'")
        m.wait_for_timeout(400)
        mb = m.evaluate("""() => {
            const el = document.getElementById('io-panel');
            const r = el.getBoundingClientRect();
            return { box: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
                     vw: innerWidth, vh: innerHeight,
                     overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth };
        }""")
        print("   ", json.dumps(mb))
        check("手机端面板不横向溢出", (not mb["overflow"]) and mb["box"][2] <= mb["vw"],
              f'{mb["box"][2]} vs {mb["vw"]}')
        check("手机端面板在视口内", mb["box"][0] >= 0 and mb["box"][0] + mb["box"][2] <= mb["vw"] + 1)
        m.screenshot(path=str(OUT / "io-mobile.png"))
        pg.screenshot(path=str(OUT / "io-desktop.png"))

        print("\n== 控制台 ==")
        hard = [e for e in errs if "favicon" not in e.lower()]
        check("无 JS 报错", not hard, " | ".join(hard[:3]))

        if hp2:
            (OUT / "exported.hp2").write_text(hp2 + "\n", encoding="utf-8")
        (OUT / "exported.score").write_text(out_text, encoding="utf-8")
        b.close()

    httpd.shutdown()
    print("\n" + ("全部通过" if not FAIL else f"失败 {len(FAIL)} 项：{FAIL}"))
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
