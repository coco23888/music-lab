"""Generate Android launcher icons and web branding, then archive source PNGs.

Reruns read back/brand-2026-11-09 when the original PNGs have been archived.
"""
from pathlib import Path
import hashlib
import shutil
from PIL import Image, ImageOps, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'back/brand-2026-11-09'


def source(name):
    p = ROOT / name
    return p if p.exists() else ARCHIVE / name


def fitted(im, size, body, background=(0, 0, 0, 0)):
    out = Image.new('RGBA', (size, size), background)
    icon = ImageOps.contain(im, (body, body), Image.Resampling.LANCZOS)
    out.alpha_composite(icon, ((size-icon.width)//2, (size-icon.height)//2))
    return out


def main():
    app = Image.open(source('APPLOGO.png')).convert('RGBA')
    app = app.crop(app.getchannel('A').getbbox())
    web = Image.open(source('网页LOGO.png')).convert('RGBA')
    web = web.crop(web.getchannel('A').getbbox())
    dest = ROOT / 'web/assets/brand'
    dest.mkdir(parents=True, exist_ok=True)
    ImageOps.contain(web, (480, 320), Image.Resampling.LANCZOS).save(dest/'logo.webp', lossless=True)
    fitted(web, 180, 164).save(dest/'apple-touch-icon.png')
    fitted(web, 64, 60).save(dest/'favicon.png')
    for density, size in [('mdpi',48),('hdpi',72),('xhdpi',96),('xxhdpi',144),('xxxhdpi',192)]:
        path = ROOT / f'android/app/src/main/res/mipmap-{density}'
        path.mkdir(parents=True, exist_ok=True)
        fitted(app, size, round(size*.94)).save(path/'ic_launcher.png', optimize=True)
        # Keep the whole artwork inside the round mask; do not crop the cat's ears.
        rounded = fitted(app, size, round(size*.70), (12, 20, 36, 255))
        mask = Image.new('L',(size,size)); ImageDraw.Draw(mask).ellipse((0,0,size-1,size-1),fill=255)
        rounded.putalpha(mask); rounded.save(path/'ic_launcher_round.png', optimize=True)
        # Adaptive icon canvas is 108dp, central 66dp is the safe zone (diagonal included).
        canvas = round(size*108/48)
        fitted(app, canvas, round(canvas*.43)).save(path/'ic_launcher_foreground.png', optimize=True)
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for name in ['APPLOGO.png', '网页LOGO.png']:
        src = ROOT / name
        dst = ARCHIVE / name
        if not src.exists():
            continue
        if dst.exists():
            if hashlib.sha256(src.read_bytes()).digest() != hashlib.sha256(dst.read_bytes()).digest():
                raise FileExistsError(f'Archive differs: {dst}')
            src.unlink()  # Exact duplicate already preserved in archive.
        else:
            shutil.move(str(src), str(dst))
    print('Brand assets generated; original PNGs archived:', ARCHIVE)


if __name__ == '__main__':
    main()
