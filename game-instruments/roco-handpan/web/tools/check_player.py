# -*- coding: utf-8 -*-
"""谱面播放器自检：布局、demo 载入、播放推进、MIDI 导入、多指和弦。

默认曲目是卡农，所以这里显式 `select_option` 切到小星星再断言。
导入 / 导出面板的回归看 `check_io.py`（那个自带服务端口 8791）。

用法：py -3.13 tools/check_player.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent / "_shots"
OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:8777/"
# 测试 MIDI 在旧工作区，不在仓库里；换机器没有就跳过（第 195 行）
MIDI = Path(os.environ.get("ROCO_MUSIC_TEMP", r"F:\roco\UE4\quickbms\模型加载测试\_temp")) \
    / "rocomusic" / "unheard.mid"

FAIL = []


def check(label, cond, detail=""):
    mark = "OK  " if cond else "FAIL"
    if not cond:
        FAIL.append(label)
    print(f"  [{mark}] {label}" + (f"  {detail}" if detail else ""))


def main():
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append(str(e)))

        pg.goto(URL, wait_until="domcontentloaded")
        pg.wait_for_selector(".loader.is-done", timeout=45000)
        pg.wait_for_timeout(500)

        print("\n== 布局 ==")
        box = pg.evaluate("""() => {
            const d = document.getElementById('deck').getBoundingClientRect();
            const s = document.getElementById('sheet').getBoundingClientRect();
            const p = document.querySelector('.pan-wrap').getBoundingClientRect();
            return { deck: [d.x, d.y, d.width, d.height], sheet: [s.width, s.height],
                     pan: [p.width, p.height], vh: innerHeight,
                     canvasPx: [document.getElementById('sheet').width,
                                document.getElementById('sheet').height] };
        }""")
        print("   ", json.dumps(box, ensure_ascii=False))
        check("谱面 canvas 有尺寸", box["canvasPx"][0] > 300 and box["canvasPx"][1] > 60,
              f'{box["canvasPx"]}')
        # 拆三页后 play 页前面多了页头，1280×900 下 deck 底大约超出 70px。
        # 页头 + 盘面 + 播放器 + 设置区本来就不止一屏，判据放宽成「看得到或滚得到」。
        scrollable = pg.evaluate("document.body.scrollHeight > innerHeight + 10")
        deck_bottom = box["deck"][1] + box["deck"][3]
        check("deck 完整可见或可滚到", deck_bottom <= box["vh"] + 1 or scrollable,
              f'deck 底 {deck_bottom:.0f} vs {box["vh"]}，可滚动={scrollable}')
        check("盘面未被裁", box["pan"][1] <= box["vh"] * 0.72)

        print("\n== 内置谱（城南花已开）==")
        # 拆三页后没有 #song-select 了，改从曲库选内置曲目；选完会自动开播，先停掉再测
        pg.click("#btn-lib")
        pg.wait_for_selector('#lib-list .lib-item[data-builtin="chengnan"]', timeout=15000)
        pg.click('#lib-list .lib-item[data-builtin="chengnan"]')
        pg.wait_for_timeout(1400)
        if pg.evaluate("__player.playing"):
            pg.click("#ply-play")
            pg.wait_for_timeout(300)
        st = pg.evaluate("""() => ({
            title: document.getElementById('deck-title').textContent,
            stats: document.getElementById('deck-stats').textContent,
            warn: document.getElementById('deck-warn').textContent,
            n: __player.notes.length,
            dur: +__player.duration.toFixed(2),
            chordGroups: (() => {
                const g = new Map();
                __player.notes.forEach(n => {
                    const k = Math.round(n.time * 20);
                    if (!g.has(k)) g.set(k, new Set());
                    g.get(k).add(n.midi);
                });
                let c = 0, mx = 1;
                g.forEach(s => { if (s.size >= 2) c++; mx = Math.max(mx, s.size); });
                return [c, mx];
            })(),
            sorted: __player.notes.every((n, i, a) => i === 0 || a[i-1].time <= n.time + 1e-6)
        })""")
        print("   ", json.dumps(st, ensure_ascii=False))
        check("音量/标题已填", st["title"] == "城南花已开", st["title"])
        check("含和弦", st["chordGroups"][0] >= 2, f'和弦组 {st["chordGroups"]}')
        check("音符按时间有序", st["sorted"])

        print("\n== 播放 ==")
        pg.click("#ply-play")
        pg.wait_for_timeout(1400)
        play = pg.evaluate("""() => ({
            playing: __player.playing,
            t: +(((audio = __pan, 0)), 0) || 0,
            fill: document.getElementById('ply-fill').style.width,
            time: document.getElementById('ply-time').textContent,
            label: document.getElementById('ply-play').getAttribute('aria-label'),
            lit: document.querySelectorAll('.pad.is-on').length
        })""")
        print("   ", json.dumps(play, ensure_ascii=False))
        check("进入播放态", play["playing"] and play["label"] == "暂停")
        check("进度条在走", float(play["fill"].rstrip("%") or 0) > 0.5, play["fill"])
        check("时间在走", not play["time"].startswith("0:00 /"), play["time"])

        pg.screenshot(path=str(OUT / "player-playing.png"))

        print("\n== 暂停 / 停止 ==")
        pg.click("#ply-play")
        pg.wait_for_timeout(400)
        t1 = pg.evaluate("() => document.getElementById('ply-time').textContent")
        pg.wait_for_timeout(700)
        t2 = pg.evaluate("() => document.getElementById('ply-time').textContent")
        check("暂停后时间冻结", t1 == t2, f"{t1} → {t2}")
        pg.click("#ply-stop")
        pg.wait_for_timeout(300)
        check("停止回到 0", pg.evaluate("() => __player.startScore") == 0)

        print("\n== 拖动 / 倍速 / 空格 ==")
        r = pg.evaluate("""() => {
            const r = document.getElementById('ply-track').getBoundingClientRect();
            return [r.x, r.y, r.width, r.height];
        }""")
        pg.mouse.click(r[0] + r[2] * 0.5, r[1] + r[3] / 2)
        pg.wait_for_timeout(300)
        mid = pg.evaluate("() => +__player.startScore.toFixed(2)")
        check("点进度条中点跳到一半", abs(mid - pg.evaluate("() => __player.duration") / 2) < 2,
              f"{mid}s / 总 {pg.evaluate('() => __player.duration'):.1f}s")

        pg.evaluate("() => __player.seek(0)")
        pg.select_option("#ply-speed", "0.5")
        pg.wait_for_timeout(200)
        check("倍速已切到 0.5", pg.evaluate("() => __player.rate") == 0.5)
        pg.click("#ply-play")
        pg.wait_for_timeout(2000)
        slow = pg.evaluate("""() => (__pan.ctx.currentTime - __player.origin) * __player.rate + __player.startScore""")
        check("0.5× 两秒只走约一秒", 0.7 <= slow <= 1.4, f"{slow:.2f}s")
        pg.click("#ply-stop")

        pg.select_option("#ply-speed", "1")
        pg.evaluate("() => document.body.focus()")
        pg.keyboard.press("Space")
        pg.wait_for_timeout(300)
        check("空格开始播放", pg.evaluate("() => __player.playing"))
        pg.keyboard.press("Space")
        pg.wait_for_timeout(200)
        check("空格再按暂停", not pg.evaluate("() => __player.playing"))

        print("\n== 导入 MIDI ==")
        if MIDI.exists():
            pg.set_input_files("#file-input", str(MIDI))
            pg.wait_for_timeout(900)
            mi = pg.evaluate("""() => ({
                title: document.getElementById('deck-title').textContent,
                stats: document.getElementById('deck-stats').textContent,
                warn: document.getElementById('deck-warn').textContent,
                n: __player.notes.length,
                dur: +__player.duration.toFixed(1),
                bpm: __player.bpm,
                rows: __player.sheet.notes.length,
                chordGroups: (() => {
                    const g = new Map();
                    __player.notes.forEach(n => {
                        const k = Math.round(n.time * 20);
                        if (!g.has(k)) g.set(k, new Set());
                        g.get(k).add(n.midi);
                    });
                    let c = 0, mx = 1;
                    g.forEach(s => { if (s.size >= 2) c++; mx = Math.max(mx, s.size); });
                    return [c, mx];
                })()
            })""")
            print("   ", json.dumps(mi, ensure_ascii=False))
            check("导入后音符数 248", mi["n"] == 248, str(mi["n"]))
            check("BPM 120", mi["bpm"] == 120, str(mi["bpm"]))
            check("时长 ≈67s", 66 <= mi["dur"] <= 68, str(mi["dur"]))
            check("和弦组数 52", mi["chordGroups"][0] == 52, str(mi["chordGroups"]))
            check("全部落在 9 行", mi["rows"] == 248, str(mi["rows"]))
            check("无超范围告警", "超出" not in mi["warn"], mi["warn"] or "（无）")

            pg.click("#ply-play")
            pg.wait_for_timeout(2200)
            pg.screenshot(path=str(OUT / "player-midi.png"))
            pg.click("#ply-stop")
        else:
            print("   跳过：找不到测试 MIDI", MIDI)

        print("\n== 多指和弦 ==")
        chord = pg.evaluate("""() => {
            const pads = [...document.querySelectorAll('.pad')].slice(0, 3);
            const before = __pan.active.size;
            const res = pads.map((pad, i) => {
                const g = pad.querySelector('.pad-face').getBoundingClientRect();
                const opt = { bubbles: true, cancelable: true, pointerId: 100 + i,
                              pointerType: 'touch', clientX: g.x + g.width / 2,
                              clientY: g.y + g.height / 2 };
                pad.dispatchEvent(new PointerEvent('pointerdown', opt));
                return Number(pad.dataset.midi);
            });
            return { midis: res, before: before, after: __pan.active.size,
                     lit: document.querySelectorAll('.pad.is-on').length };
        }""")
        print("   ", json.dumps(chord, ensure_ascii=False))
        check("三指同时触发三个音", chord["after"] - chord["before"] >= 3,
              f'新增 {chord["after"] - chord["before"]} 个发声源')
        check("三个音位同时点亮", chord["lit"] >= 3, f'{chord["lit"]} 个')
        pg.evaluate("""() => document.querySelectorAll('.pad').forEach(p =>
            p.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, pointerId: 100 })))""")

        print("\n== 移动端 ==")
        m = b.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        merr = []
        m.on("pageerror", lambda e: merr.append(str(e)))
        m.goto(URL, wait_until="domcontentloaded")
        m.wait_for_selector(".loader.is-done", timeout=45000)
        m.wait_for_timeout(600)
        mb = m.evaluate("""() => {
            const d = document.getElementById('deck').getBoundingClientRect();
            const s = document.getElementById('sheet').getBoundingClientRect();
            const bar = document.querySelector('.deck-bar').getBoundingClientRect();
            const btns = [...document.querySelectorAll('.deck-bar > *')].map(e => {
                const r = e.getBoundingClientRect(); return [e.id || e.className, Math.round(r.x), Math.round(r.width)];
            });
            return { deckBottom: Math.round(d.bottom), vh: innerHeight,
                     sheet: [Math.round(s.width), Math.round(s.height)],
                     barH: Math.round(bar.height),
                     overflowBar: bar.scrollWidth > bar.clientWidth + 1, btns };
        }""")
        print("   ", json.dumps(mb, ensure_ascii=False))
        check("手机端 deck 不溢出", mb["deckBottom"] <= mb["vh"] + 1,
              f'{mb["deckBottom"]} vs {mb["vh"]}')
        check("手机端控制条不横向溢出", not mb["overflowBar"])
        check("手机端谱面有高度", mb["sheet"][1] >= 80, str(mb["sheet"]))
        m.screenshot(path=str(OUT / "player-mobile.png"))

        print("\n== 控制台 ==")
        hard = [e for e in errors if "favicon" not in e.lower()]
        check("无 JS 报错", not hard, " | ".join(hard[:3]))
        print(f"   手机端报错：{merr or '无'}")

        b.close()

    print("\n" + ("全部通过" if not FAIL else f"失败 {len(FAIL)} 项：{FAIL}"))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
