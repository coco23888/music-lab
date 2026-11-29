# -*- coding: utf-8 -*-
"""不开 autoplay 白名单，验证真实浏览器里「首次点击能不能出声」。

用 analyser 读 master 输出的 RMS —— 有信号就说明音频真的在跑，不依赖系统音量。
"""
from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8777/"

with sync_playwright() as p:
    browser = p.chromium.launch()          # 故意不加 --autoplay-policy
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.goto(URL, wait_until="domcontentloaded")
    page.wait_for_selector(".loader.is-done", timeout=40000)
    page.wait_for_timeout(400)

    before = page.evaluate("() => window.__pan.ctx.state")
    print("点击前 ctx:", before)

    # 挂一个 analyser 听 master 的实际输出
    page.evaluate("""() => {
        const a = window.__pan.ctx.createAnalyser();
        a.fftSize = 2048;
        window.__pan.master.connect(a);
        window.__an = a;
    }""")

    pos = page.evaluate("""(midi) => {
        const pad = document.querySelector('.pad[data-midi="' + midi + '"]');
        const svg = document.getElementById('pan');
        const t = pad.transform.baseVal.consolidate().matrix;
        const pt = svg.createSVGPoint(); pt.x = t.e; pt.y = t.f;
        const p = pt.matrixTransform(svg.getScreenCTM());
        return { x: p.x, y: p.y };
    }""", 60)
    page.mouse.click(pos["x"], pos["y"])

    page.wait_for_timeout(220)
    state = page.evaluate("() => window.__pan.ctx.state")
    rms = page.evaluate("""() => {
        const buf = new Float32Array(window.__an.fftSize);
        window.__an.getFloatTimeDomainData(buf);
        let s = 0;
        for (const v of buf) s += v * v;
        return Math.sqrt(s / buf.length);
    }""")
    print("点击后 ctx:", state)
    print("master RMS: %.5f" % rms)

    # 起始裁剪是否生效
    offsets = page.evaluate("""() => {
        const out = [];
        window.__pan.buffers.forEach((list, midi) => {
            out.push([midi, +list[0].offset.toFixed(4)]);
        });
        return out.sort((a,b) => a[0]-b[0]);
    }""")
    print("首变体起始偏移(秒):", offsets)

    # 静音后再测
    page.click("#btn-sound")
    page.wait_for_timeout(300)
    page.mouse.click(pos["x"] + 60, pos["y"] + 40)
    page.wait_for_timeout(180)
    rms_mute = page.evaluate("""() => {
        const buf = new Float32Array(window.__an.fftSize);
        window.__an.getFloatTimeDomainData(buf);
        let s = 0;
        for (const v of buf) s += v * v;
        return Math.sqrt(s / buf.length);
    }""")
    print("静音后敲击 RMS: %.5f" % rms_mute)
    print("aria-pressed:", page.eval_on_selector("#btn-sound", "b => b.getAttribute('aria-pressed')"))

    print("页面错误:", errs or "无")
    browser.close()
