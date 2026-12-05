# -*- coding: utf-8 -*-
"""页面自检：加载、切换乐器、按键发声、截图。"""
import sys
from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8777/"
OUT = r"F:/Test/MusicResearch/game-instruments/genshin-instruments/web/_shots"
import os
os.makedirs(OUT, exist_ok=True)

errs = []
with sync_playwright() as p:
    b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
    pg = b.new_page(viewport={"width": 1280, "height": 820})
    pg.on("console", lambda m: errs.append("CONSOLE %s: %s" % (m.type, m.text)) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append("PAGEERROR %s" % e))
    pg.goto(URL)
    pg.wait_for_function("document.getElementById('stat').textContent.includes('就绪')", timeout=20000)
    print("初始:", pg.inner_text("#stat"))
    print("键数:", pg.locator(".key").count())
    pg.screenshot(path=os.path.join(OUT, "01-lyre.png"))

    # 按键
    pg.keyboard.down("q")
    pg.wait_for_selector(".key.on", timeout=2000)
    print("按 Q 高亮:", pg.locator(".key.on").count())
    pg.keyboard.up("q")
    pg.wait_for_timeout(200)

    # 切换乐器
    pg.locator(".inst", has_text="晚风圆号").click()
    pg.wait_for_function("document.getElementById('stat').textContent.includes('就绪')", timeout=20000)
    print("圆号:", pg.inner_text("#stat"), "键数", pg.locator(".key").count())
    pg.screenshot(path=os.path.join(OUT, "02-horn.png"))

    # 变调 + 调式
    pg.select_option("#transpose", "5")
    pg.select_option("#mode", "Aeolian")
    pg.keyboard.down("a")
    pg.wait_for_timeout(150)
    pg.keyboard.up("a")
    print("变调后无异常")

    # 示范曲
    pg.locator("#demo").click()
    pg.wait_for_timeout(1200)
    print("播放中进度:", pg.eval_on_selector("#progress", "e=>e.style.width"))
    pg.screenshot(path=os.path.join(OUT, "03-demo.png"))
    pg.locator("#stop").click()

    # MIDI 解析（用自带构造的小文件跳过）——仅检查按钮状态
    print("play disabled:", pg.get_attribute("#play", "disabled"))
    b.close()

print("错误数:", len(errs))
for e in errs:
    print(" ", e)
sys.exit(1 if errs else 0)
