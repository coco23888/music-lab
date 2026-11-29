# -*- coding: utf-8 -*-
"""打开页面 → 等载入 → 点几个音 → 截图 + 收集控制台错误。"""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8777/"
OUT = Path(__file__).resolve().parent / "_shots"
OUT.mkdir(exist_ok=True)

def adv_click(pg, sel):
    """「显示设置」折叠区里的按钮：先展开再点，不依赖可见性判断。"""
    pg.evaluate("document.getElementById('adv-display').open = true")
    pg.eval_on_selector(sel, "b => b.click()")


def run():
    logs = []
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        ctx = browser.new_context(viewport={"width": 1280, "height": 900}, device_scale_factor=1)
        page = ctx.new_page()
        page.on("console", lambda m: logs.append(f"[{m.type}] {m.text}"))
        page.on("pageerror", lambda e: logs.append(f"[PAGEERROR] {e}"))

        page.goto(URL, wait_until="domcontentloaded")
        page.wait_for_selector(".loader.is-done", timeout=40000)
        page.wait_for_timeout(600)

        def pad_center(midi):
            return page.evaluate("""(midi) => {
                const pad = document.querySelector('.pad[data-midi="' + midi + '"]');
                const svg = document.getElementById('pan');
                const t = pad.transform.baseVal.consolidate().matrix;
                const pt = svg.createSVGPoint(); pt.x = t.e; pt.y = t.f;
                const m = pt.matrixTransform(svg.getScreenCTM());
                return { x: m.x, y: m.y };
            }""", midi)

        info = page.evaluate("""() => ({
            pads: document.querySelectorAll('.pad').length,
            notes: [...document.querySelectorAll('.pad')].map(p => ({
                midi: +p.dataset.midi,
                label: p.getAttribute('aria-label'),
                num: p.querySelector('.pad-num') ? p.querySelector('.pad-num').getAttribute('href').split('/').pop() : '-',
                key: p.querySelector('.pad-key').textContent,
                tf: p.getAttribute('transform')
            })),
            buffers: window.__pan ? window.__pan.buffers.size : -1,
            variants: window.__pan ? [...window.__pan.buffers.values()].reduce((n,a)=>n+a.length,0) : -1,
            state: window.__pan ? window.__pan.ctx.state : 'none',
            sampleRate: window.__pan ? window.__pan.ctx.sampleRate : 0
        })""")
        print("== 初始状态 ==")
        print(f"音位 {info['pads']} 个，buffer {info['buffers']} 组 / {info['variants']} 条，"
              f"ctx={info['state']} @ {info['sampleRate']} Hz")
        for n in info["notes"]:
            print(f"  {n['num']:10s} key={n['key']}  midi={n['midi']:3d}  {n['label']}")

        page.screenshot(path=str(OUT / "desktop.png"), full_page=False)

        sound_btn = page.evaluate("""() => {
            const b = document.getElementById('btn-sound');
            return { pressed: b.getAttribute('aria-pressed'),
                     on: getComputedStyle(b.querySelector('.ico-on')).display,
                     off: getComputedStyle(b.querySelector('.ico-off')).display };
        }""")
        print("音量按钮：", sound_btn)

        # 点三个不同音位，看波纹与播放
        for midi in (45, 64, 52):
            c = pad_center(midi)
            page.mouse.move(c["x"], c["y"])
            page.mouse.down()
            page.wait_for_timeout(60)
            page.mouse.up()
            page.wait_for_timeout(120)

        page.wait_for_timeout(200)
        fx = page.evaluate("() => document.querySelectorAll('#fx > *').length")
        print(f"\n点击后特效元素存活：{fx}")

        # 再敲一下，抓波纹还在扩散的瞬间
        c = pad_center(57)
        page.mouse.move(c["x"], c["y"])
        page.mouse.down()
        page.wait_for_timeout(70)
        page.mouse.up()
        page.wait_for_timeout(90)
        page.screenshot(path=str(OUT / "desktop-ripple.png"))

        # 演示曲：拆三页后 #btn-demo 没了，改走曲库选内置曲目（选中即自播）
        page.click("#btn-lib")
        page.wait_for_selector("#lib-list .lib-item", timeout=15000)
        page.query_selector_all("#lib-list .lib-item")[0].click()
        page.wait_for_timeout(1600)
        page.screenshot(path=str(OUT / "desktop-demo.png"))
        demo = page.evaluate("""() => ({
            title: document.getElementById('deck-title').textContent,
            playing: document.getElementById('ply-play').classList.contains('is-playing'),
            libClosed: document.getElementById('lib-panel').hidden
        })""")
        print(f"曲库选曲：{demo}")

        # 音位标记切换：两种模式各截一张，顺便验证互斥显示
        page.wait_for_timeout(1200)
        # 这两颗按钮拆页后收进「显示设置」折叠区，adv_click 会自己展开
        adv_click(page, "#btn-labels")
        page.wait_for_timeout(400)
        state = page.evaluate("""() => ({
            mode: document.documentElement.dataset.labels,
            btn: document.getElementById('label-txt').textContent,
            num: getComputedStyle(document.querySelector('.pad-num')).display,
            note: getComputedStyle(document.querySelector('.pad-note')).display
        })""")
        print(f"切到音名：{state}")
        page.screenshot(path=str(OUT / "desktop-note.png"))
        adv_click(page, "#btn-labels")
        page.wait_for_timeout(300)
        back = page.evaluate("""() => ({
            mode: document.documentElement.dataset.labels,
            num: getComputedStyle(document.querySelector('.pad-num')).display,
            note: getComputedStyle(document.querySelector('.pad-note')).display,
            saved: localStorage.getItem('handpan.labels')
        })""")
        print(f"切回简谱：{back}")

        # 排列切换：盘面 → 游戏三排
        page.mouse.move(4, 4)   # 先把指针移开，避免 hover 光晕干扰截图
        page.wait_for_timeout(250)
        ring_tf = page.evaluate("""() => [...document.querySelectorAll('.pad')]
            .map(p => p.getAttribute('transform')).join('|')""")
        adv_click(page, "#btn-layout")
        page.wait_for_timeout(400)
        stage = page.evaluate("""() => ({
            layout: document.documentElement.dataset.layout,
            viewBox: document.getElementById('pan').getAttribute('viewBox'),
            dish: getComputedStyle(document.getElementById('dish-body')).display,
            btn: document.getElementById('layout-txt').textContent,
            saved: localStorage.getItem('handpan.board'),
            keys: [...document.querySelectorAll('.pad')].map(p => ({
                midi: +p.dataset.midi,
                tf: p.getAttribute('transform'),
                keyY: p.querySelector('.pad-key').getAttribute('y')
            }))
        })""")
        print(f"\n排列切换后：layout={stage['layout']} viewBox={stage['viewBox']} "
              f"盘体={stage['dish']} 按钮={stage['btn']} 记忆={stage['saved']}")
        for k in sorted(stage["keys"], key=lambda x: x["midi"]):
            print(f"  midi={k['midi']:3d}  {k['tf']}  键y={k['keyY']}")
        page.screenshot(path=str(OUT / "desktop-stage.png"))

        # 三排布局下点一次 Y(D4)，确认波纹与声音都还通
        c = pad_center(62)
        page.mouse.move(c["x"], c["y"])
        page.mouse.down()
        page.wait_for_timeout(70)
        page.mouse.up()
        page.wait_for_timeout(110)
        print("  三排布局点击后特效元素：",
              page.evaluate("() => document.querySelectorAll('#fx > *').length"))
        page.screenshot(path=str(OUT / "desktop-stage-ripple.png"))

        page.wait_for_timeout(300)
        adv_click(page, "#btn-layout")
        page.wait_for_timeout(350)
        back_ring = page.evaluate("""() => ({
            layout: document.documentElement.dataset.layout,
            viewBox: document.getElementById('pan').getAttribute('viewBox'),
            dish: getComputedStyle(document.getElementById('dish-body')).display,
            tf: [...document.querySelectorAll('.pad')].map(p => p.getAttribute('transform')).join('|'),
            saved: localStorage.getItem('handpan.board')
        })""")
        print(f"再切一次：layout={back_ring['layout']} viewBox={back_ring['viewBox']} "
              f"盘体={back_ring['dish']} 位置还原={back_ring['tf'] == ring_tf} "
              f"记忆={back_ring['saved']}")

        # 手机视口
        mob = browser.new_context(
            viewport={"width": 390, "height": 844}, device_scale_factor=2,
            is_mobile=True, has_touch=True,
        )
        mp = mob.new_page()
        mp.on("pageerror", lambda e: logs.append(f"[MOBILE PAGEERROR] {e}"))
        mp.goto(URL, wait_until="domcontentloaded")
        mp.wait_for_selector(".loader.is-done", timeout=40000)
        mp.wait_for_timeout(900)
        mp.screenshot(path=str(OUT / "mobile.png"))
        adv_click(mp, "#btn-layout")
        mp.wait_for_timeout(450)
        mob_pad = mp.evaluate("""() => {
            const pad = document.querySelector('.pad[data-midi="62"]');
            const g = pad.getScreenCTM();
            const box = pad.querySelector('.pad-face').getBoundingClientRect();
            return { w: Math.round(box.width), h: Math.round(box.height) };
        }""")
        mp.screenshot(path=str(OUT / "mobile-stage.png"))
        print(f"手机视口截图完成（三排布局单个音位点击区 {mob_pad['w']}×{mob_pad['h']} px）")

        browser.close()

    print("\n== 控制台 ==")
    if not logs:
        print("（无输出）")
    for line in logs[:30]:
        print(" ", line)
    return 0

if __name__ == "__main__":
    sys.exit(run())
