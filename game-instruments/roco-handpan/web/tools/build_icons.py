"""从游戏图集切出手碟 UI 素材，输出到 assets/icons/。

素材来源（全部是解包原始像素，没有重绘）：
  MainUIStatic.atlas  ←  v12 PAK 定点解包（_temp/handpan-atlas）
    ├ Frames/img_Handpan_Icon01..07_png   7 个简谱数字图形（1~7，各带一种颜色）
    └ Frames/img_Handpan_di01..03_png     键底圆 / 黄色弹波 / 小粒子

用法：
  python tools/build_icons.py --atlas <MainUIStatic.png>

atlas 不在包里现成躺着（它只在 v12 PAK 内），需要先定点解一次：

  py -3.13 exporter/tools/s5_extract_subtree.py \
      --catalog _temp/s5-catalog/s4_catalog_report.json \
      --inventory _temp/s5-catalog/pak_inventory.json \
      --prefix "NRC/Content/NewRoco/Modules/System/MainUI/Raw/Atlas/MainUIStatic/Textures/MainUIStatic." \
      --out _temp/handpan-atlas

  dotnet run -c Release --project exporter/export -- \
      --textures-from _tex_manifest.json \
      --loose "<repo>/_temp/handpan-atlas/NRC" --out <目录>
  # _tex_manifest.json 内容：{"MainUIStatic.png": "/Game/NewRoco/.../Textures/MainUIStatic"}

坐标系已固化在 tools/handpan_uv.json，不用每次再跑 --inspect-assets。

产出：
  assets/icons/num1.png .. num7.png   128×128，透明底，黑块提亮成可见深灰
  assets/icons/wave.png               192×192，白色剪影 + 原始 alpha
  assets/icons/wave_h<hue>.png        同一形状按音高着色，9 个音各一张
  assets/icons/disk.png               128×128，键底米白圆
  assets/icons/manifest.json          尺寸与来源，供前端读取

波为什么预生成 9 张而不是运行时染色：
  SVG `<image>` 没法像 `<rect>` 那样 fill，用 mask + 外部图片在部分浏览器上
  会因 objectBoundingBox 换算出错。9 张纯色 PNG 一共才 45 KB，换零风险。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "icons"

# 游戏图里数字的"灰块"是压在浅色键底上的阴影（#272727），可我们的盘面本身
# 就是深灰，照搬会糊成一片脏斑。提亮成比盘面明显亮的蓝灰，数字轮廓才立得住。
BLACK_MAX = 52          # 三通道都 <= 52 视为灰块
BLACK_NEW = (91, 102, 117)

NUM_SIZE = 128          # 数字画布边长
NUM_BODY = 100          # 数字本身缩放到多高（画布 128，留一点边）
WAVE_SIZE = 192
DISK_SIZE = 128

# 和 app.js 的 hueFor() 必须一致，否则波纹颜色跟音位高亮对不上。
HANDPAN_MIDI = [45, 52, 53, 55, 57, 59, 60, 62, 64]


def hue_for(midi: int) -> int:
    from build_note_palette import hue_for as palette_hue
    return palette_hue(midi)


def hsl_rgb(h: float, s: float, light: float) -> tuple[int, int, int]:
    """HSL → RGB，纯 Python，避免依赖 colorsys 的浮点误差影响观感。"""
    h = (h % 360) / 360
    def f(n: float) -> float:
        k = (n + h * 12) % 12
        a = s * min(light, 1 - light)
        return light - a * max(-1, min(k - 3, 9 - k, 1))
    return tuple(int(round(f(n) * 255)) for n in (0, 8, 4))



def load_atlas(atlas: Path, uv: dict[str, dict]) -> dict[str, Image.Image]:
    sheet = Image.open(atlas).convert("RGBA")
    out = {}
    for name, m in uv.items():
        box = (m["x"], m["y"], m["x"] + m["w"], m["y"] + m["h"])
        out[name] = sheet.crop(box)
    return out


def lift_black(im: Image.Image) -> Image.Image:
    """把近黑像素换成可见的深灰，彩色与半透明边缘不动。"""
    px = im.load()
    for y in range(im.height):
        for x in range(im.width):
            r, g, b, a = px[x, y]
            if a > 8 and r <= BLACK_MAX and g <= BLACK_MAX and b <= BLACK_MAX:
                px[x, y] = (*BLACK_NEW, a)
    return im


def trim(im: Image.Image) -> Image.Image:
    box = im.getbbox()
    return im.crop(box) if box else im


def fit(im: Image.Image, canvas: int, body: int) -> Image.Image:
    """等比缩放到 body 高，居中放进 canvas 正方形画布。"""
    w, h = im.size
    scale = body / max(w, h)
    im = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
    out = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    out.alpha_composite(im, ((canvas - im.width) // 2, (canvas - im.height) // 2))
    return out


def silhouette(im: Image.Image, canvas: int) -> Image.Image:
    """白色剪影 + 原 alpha，网页拿它当 mask 或当染色底。"""
    body = trim(im)
    w, h = body.size
    scale = canvas / max(w, h) * 0.96
    body = body.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
    white = Image.new("RGBA", body.size, (255, 255, 255, 0))
    white.putalpha(body.getchannel("A"))
    out = Image.new("RGBA", (canvas, canvas), (255, 255, 255, 0))
    out.alpha_composite(white, ((canvas - body.width) // 2, (canvas - body.height) // 2))
    return out


def tint(sil: Image.Image, rgb: tuple[int, int, int]) -> Image.Image:
    out = Image.new("RGBA", sil.size, (*rgb, 0))
    out.putalpha(sil.getchannel("A"))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--atlas", type=Path, required=True, help="MainUIStatic.png")
    ap.add_argument("--uv", type=Path, default=ROOT / "tools" / "handpan_uv.json",
                    help="切片坐标（默认 tools/handpan_uv.json）")
    args = ap.parse_args()

    raw = json.loads(args.uv.read_text(encoding="utf-8"))
    uv = {
        name: {"x": m["uv"][0], "y": m["uv"][1], "w": m["dim"][0], "h": m["dim"][1]}
        for name, m in raw["sprites"].items()
    }
    crops = load_atlas(args.atlas, uv)
    OUT.mkdir(parents=True, exist_ok=True)

    manifest = {"source": "MainUIStatic.atlas", "icons": {}}

    for i in range(1, 8):
        key = f"img_Handpan_Icon{i:02d}_png"
        im = lift_black(trim(crops[key]))
        out = fit(im, NUM_SIZE, NUM_BODY)
        name = f"num{i}.png"
        out.save(OUT / name, optimize=True)
        manifest["icons"][name] = {
            "kind": "number",
            "note": i,
            "size": out.size,
            "atlas_uv": raw["sprites"][key],
        }

    wave = silhouette(crops["img_Handpan_di02_png"], WAVE_SIZE)
    wave.save(OUT / "wave.png", optimize=True)
    manifest["icons"]["wave.png"] = {
        "kind": "wave",
        "size": wave.size,
        "atlas_uv": raw["sprites"]["img_Handpan_di02_png"],
    }

    # 9 个音各一张着色版，颜色和 app.js 的 hueFor() 完全一致
    for midi in HANDPAN_MIDI:
        hue = hue_for(midi)
        name = f"wave_h{hue}.png"
        tint(wave, hsl_rgb(hue, 0.90, 0.72)).save(OUT / name, optimize=True)
        manifest["icons"][name] = {"kind": "wave_tint", "midi": midi, "hue": hue, "size": wave.size}

    disk = crops["img_Handpan_di01_png"]
    disk = fit(trim(disk), DISK_SIZE, DISK_SIZE - 8)
    disk.save(OUT / "disk.png", optimize=True)
    manifest["icons"]["disk.png"] = {
        "kind": "ring",
        "size": disk.size,
        "atlas_uv": raw["sprites"]["img_Handpan_di01_png"],
    }

    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    for name, meta in manifest["icons"].items():
        size = (OUT / name).stat().st_size
        print(f"  {name:12s} {meta['size'][0]}x{meta['size'][1]}  {size/1024:.1f} KB")
    from build_note_palette import build
    build()
    print(f"完成，输出 {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
