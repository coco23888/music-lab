"""从「已经做好的整张图标」生成安卓启动图标。

和 `build_brand_assets.py` 不是一回事，别混用：
  那份吃的是 APPLOGO.png —— 主体抠图（只有猫，没有底板），所以要自己铺底色、
        再把主体缩进安全区，缩多少都行。
  这份吃的是成品图 —— 已经是圆角方板 + 暗底 + 霓虹描边，四角透明。
        再往里缩就是「给图标再套一层框」，也就是看起来被缩小的原因。
        所以这张图只需要：裁掉方板外的透明/外发光 → 按目标比例摆进去。

用法：
  python tools/build_app_icon.py                      # 默认读 霓虹手碟音乐精灵.png
  python tools/build_app_icon.py 别的图.png --preview _icon_preview.png

产出（覆盖 res/ 下同名文件，和 build_brand_assets.py 的产物同名，两套不会打架）：
  mipmap-{mdpi,hdpi,xhdpi,xxhdpi,xxxhdpi}/ic_launcher.png        旧图标，方板铺满
  mipmap-*/ic_launcher_round.png                                  圆形启动器
  mipmap-*/ic_launcher_foreground.png                             自适应前景（108dp 画布）

源图放在仓库根或 `back/brand-*/`（back/ 不入库，1.3 MB 的大图只归档在那儿）。

自适应图标的比例 `FOREGROUND` 是唯一要斟酌的数：108dp 画布里保证可见的只有中间 72dp
（= 0.667），但方板自带圆角、蒙版也多是圆角方形，压到 0.667 会在周围留一圈空底。
0.86 时圆角蒙版只啃掉方板最外那圈光，观感最接近「原图」。改这一个数即可。
"""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parents[1]

DENSITIES = [('mdpi', 48), ('hdpi', 72), ('xhdpi', 96), ('xxhdpi', 144), ('xxxhdpi', 192)]
FOREGROUND = 0.86          # 方板边长 / 108dp 画布边长
ROUND_BODY = 0.86          # 圆形图标里方板占画布的比例（圆内切后四角只啃到外光）
SOLID = 200                # alpha 到这个值就算「方板实心」，低于它的是外发光
DEFAULT_SRC = '霓虹手碟音乐精灵.png'


def find_src(name: str) -> Path:
    """先找仓库根，再找 back/brand-*/ 的归档（back/ 不入库，大图只放那儿）。"""
    p = Path(name)
    if p.is_absolute():
        return p
    if (ROOT / p).exists():
        return ROOT / p
    for cand in sorted(ROOT.glob(f'back/brand-*/{p.name}'), reverse=True):
        return cand
    raise SystemExit(f'找不到源图：{name}（也没在 back/brand-*/ 里）')


def plate(im: Image.Image) -> Image.Image:
    """裁到方板本体：外发光（alpha 很低）连带一起切掉，只留实心那圈。"""
    a = im.getchannel('A')
    box = a.point(lambda v: 255 if v >= SOLID else 0).getbbox()
    return im.crop(box) if box else im


def square(im: Image.Image, size: int, body: float, crop: bool) -> Image.Image:
    """把图摆进 size×size 的透明画布，内容边长 = size*body。

    crop=True 用中心裁切（旧图标要铺满，四周不能留空底）；
    crop=False 用等比缩放（自适应/圆形要留安全区，不能裁掉方板的边）。
    """
    side = max(1, round(size * body))
    icon = (ImageOps.fit(im, (side, side), Image.Resampling.LANCZOS) if crop
            else ImageOps.contain(im, (side, side), Image.Resampling.LANCZOS))
    out = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    out.alpha_composite(icon, ((size - icon.width) // 2, (size - icon.height) // 2))
    return out


def round_icon(im: Image.Image, size: int, bg: tuple[int, int, int, int]) -> Image.Image:
    """圆形启动器：先铺满圆底，再放方板——留空的部分和方板内的暗底同色，看不出边。"""
    out = Image.new('RGBA', (size, size), bg)
    out.alpha_composite(square(im, size, ROUND_BODY, crop=False), (0, 0))
    mask = Image.new('L', (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    out.putalpha(mask)
    return out


def preview(im: Image.Image, bg: tuple[int, int, int, int], path: Path) -> None:
    """把几个比例分别套上圆形/圆角方形蒙版，排一张图看效果（验收用）。"""
    cell, pad = 192, 18
    scales = [0.667, 0.74, 0.80, 0.86, 1.0]
    sheet = Image.new('RGBA', (pad + len(scales) * (cell + pad), pad + 2 * (cell + pad)), (10, 15, 24, 255))
    for row, mask_kind in enumerate(('circle', 'squircle')):
        for col, s in enumerate(scales):
            canvas = 432                       # 108dp 画布按 4x 取
            layer = Image.new('RGBA', (canvas, canvas), bg)   # 背景层
            layer.alpha_composite(square(im, canvas, s, crop=False), (0, 0))
            m = Image.new('L', (canvas, canvas), 0)
            d = ImageDraw.Draw(m)
            if mask_kind == 'circle':
                d.ellipse((0, 0, canvas - 1, canvas - 1), fill=255)
            else:
                d.rounded_rectangle((0, 0, canvas - 1, canvas - 1), radius=canvas * 0.28, fill=255)
            layer.putalpha(m)
            cell_img = layer.resize((cell, cell), Image.Resampling.LANCZOS)
            sheet.alpha_composite(cell_img, (pad + col * (cell + pad), pad + row * (cell + pad)))
    sheet.convert('RGB').save(path)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('src', nargs='?', default=DEFAULT_SRC)
    ap.add_argument('--preview', default='')
    ap.add_argument('--bg', default='#0C1424', help='自适应图标背景层颜色，默认和 values/colors.xml 一致')
    args = ap.parse_args()

    src = Image.open(find_src(args.src)).convert('RGBA')
    bg = tuple(int(args.bg[i:i + 2], 16) for i in (1, 3, 5)) + (255,)
    body = plate(src)
    print('源图', src.size, '→ 方板', body.size)

    if args.preview:
        preview(body, bg, ROOT / args.preview)

    for density, size in DENSITIES:
        out = ROOT / f'android/app/src/main/res/mipmap-{density}'
        out.mkdir(parents=True, exist_ok=True)
        square(body, size, 1.0, crop=True).save(out / 'ic_launcher.png', optimize=True)
        round_icon(body, size, bg).save(out / 'ic_launcher_round.png', optimize=True)
        canvas = round(size * 108 / 48)
        square(body, canvas, FOREGROUND, crop=False).save(out / 'ic_launcher_foreground.png', optimize=True)
        print(f'  {density:<8} 图标 {size}px  自适应画布 {canvas}px')

    print('完成：res/mipmap-*/ 三套 + 无其他产物')


if __name__ == '__main__':
    main()
