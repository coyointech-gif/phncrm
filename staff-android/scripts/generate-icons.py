#!/usr/bin/env python3
"""Rescigo WM Partner — generate launcher icons from the master logo.

Same generator as `/app/companion-android/scripts/generate-icons.py`
(reusing the empirical crop box + adaptive-icon layout). Kept as a
separate copy so this shell can be moved to its own git repo without
a cross-project symlink.
"""
import os
from PIL import Image, ImageDraw

# Iter 213b — resolve paths relative to THIS file so the script runs
# on any checkout (Emergent pod, GitHub Actions runner, a dev laptop)
# without any hardcoded `/app/…` prefix.
_HERE   = os.path.dirname(os.path.abspath(__file__))
_REPO   = os.path.dirname(_HERE)
SRC     = os.environ.get(
    "RESCIGO_LOGO",
    os.path.join(_REPO, "native", "res", "rescigo_logo_master.jpg"),
)
BRAND  = (218, 22, 22)
NATIVE = os.path.join(_REPO, "native", "res")

LEGACY   = {"mipmap-mdpi": 48, "mipmap-hdpi": 72, "mipmap-xhdpi": 96,
             "mipmap-xxhdpi": 144, "mipmap-xxxhdpi": 192}
ADAPTIVE = {"mipmap-mdpi": 108, "mipmap-hdpi": 162, "mipmap-xhdpi": 216,
             "mipmap-xxhdpi": 324, "mipmap-xxxhdpi": 432}


def crop_r_glyph(src):
    box = (55, 195, 210, 411)
    r = src.crop(box).convert("RGBA")
    side = max(r.size)
    canvas = Image.new("RGBA", (side, side), BRAND + (255,))
    canvas.paste(r, ((side - r.size[0]) // 2, (side - r.size[1]) // 2), r)
    return canvas


def render_square(edge, r_crop):
    tile = Image.new("RGBA", (edge, edge), BRAND + (255,))
    inset = int(edge * 0.32)
    inner = edge - 2 * inset
    r = r_crop.resize((inner, inner), Image.LANCZOS)
    tile.paste(r, (inset, inset), r)
    return tile


def render_round(edge, r_crop):
    tile = render_square(edge, r_crop).convert("RGBA")
    mask = Image.new("L", (edge, edge), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, edge - 1, edge - 1), fill=255)
    out = Image.new("RGBA", (edge, edge), (0, 0, 0, 0))
    out.paste(tile, (0, 0), mask)
    return out


def render_fg(edge, r_crop):
    tile = Image.new("RGBA", (edge, edge), (0, 0, 0, 0))
    inner = int(edge * 0.55)
    r = r_crop.resize((inner, inner), Image.LANCZOS)
    tile.paste(r, ((edge - inner) // 2, (edge - inner) // 2), r)
    return tile


def main():
    src = Image.open(SRC).convert("RGBA")
    r_crop = crop_r_glyph(src)
    for folder, edge in LEGACY.items():
        d = os.path.join(NATIVE, folder); os.makedirs(d, exist_ok=True)
        render_square(edge, r_crop).save(
            os.path.join(d, "ic_launcher.png"), optimize=True)
        render_round(edge, r_crop).save(
            os.path.join(d, "ic_launcher_round.png"), optimize=True)
    for folder, edge in ADAPTIVE.items():
        d = os.path.join(NATIVE, folder); os.makedirs(d, exist_ok=True)
        render_fg(edge, r_crop).save(
            os.path.join(d, "ic_launcher_foreground.png"), optimize=True)

    anydpi = os.path.join(NATIVE, "mipmap-anydpi-v26")
    os.makedirs(anydpi, exist_ok=True)
    xml = ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
            '    <background android:drawable="@drawable/ic_launcher_background"/>\n'
            '    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>\n'
            '</adaptive-icon>\n')
    for name in ("ic_launcher.xml", "ic_launcher_round.xml"):
        open(os.path.join(anydpi, name), "w").write(xml)

    drawable = os.path.join(NATIVE, "drawable")
    os.makedirs(drawable, exist_ok=True)
    open(os.path.join(drawable, "ic_launcher_background.xml"), "w").write(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<shape xmlns:android="http://schemas.android.com/apk/res/android"\n'
        '       android:shape="rectangle">\n'
        '    <solid android:color="#DA1616"/>\n'
        '</shape>\n')

    render_square(512, r_crop).save(
        os.path.join(NATIVE, "ic_launcher_preview.png"), optimize=True)

    # iOS AppIcon.appiconset — flat PNG sizes for Xcode. We drop the
    # generated set at native/AppIcon.appiconset/ and `scripts/apply-ios.sh`
    # copies it into the Xcode project after `npx cap add ios`.
    ios_dir = os.path.join(NATIVE, "AppIcon.appiconset")
    os.makedirs(ios_dir, exist_ok=True)
    ios_sizes = {
        "Icon-20@2x.png": 40, "Icon-20@3x.png": 60,
        "Icon-29@2x.png": 58, "Icon-29@3x.png": 87,
        "Icon-40@2x.png": 80, "Icon-40@3x.png": 120,
        "Icon-60@2x.png": 120, "Icon-60@3x.png": 180,
        "Icon-1024.png":  1024,
    }
    for fname, edge in ios_sizes.items():
        render_square(edge, r_crop).convert("RGB").save(
            os.path.join(ios_dir, fname), optimize=True)
    contents = {
        "images": [
            {"idiom": "iphone", "size": "20x20", "scale": "2x", "filename": "Icon-20@2x.png"},
            {"idiom": "iphone", "size": "20x20", "scale": "3x", "filename": "Icon-20@3x.png"},
            {"idiom": "iphone", "size": "29x29", "scale": "2x", "filename": "Icon-29@2x.png"},
            {"idiom": "iphone", "size": "29x29", "scale": "3x", "filename": "Icon-29@3x.png"},
            {"idiom": "iphone", "size": "40x40", "scale": "2x", "filename": "Icon-40@2x.png"},
            {"idiom": "iphone", "size": "40x40", "scale": "3x", "filename": "Icon-40@3x.png"},
            {"idiom": "iphone", "size": "60x60", "scale": "2x", "filename": "Icon-60@2x.png"},
            {"idiom": "iphone", "size": "60x60", "scale": "3x", "filename": "Icon-60@3x.png"},
            {"idiom": "ios-marketing", "size": "1024x1024", "scale": "1x", "filename": "Icon-1024.png"},
        ],
        "info": {"version": 1, "author": "rescigo"},
    }
    import json
    open(os.path.join(ios_dir, "Contents.json"), "w").write(
        json.dumps(contents, indent=2))
    print("✔ generated launcher icons + adaptive layers + iOS AppIcon set")


if __name__ == "__main__":
    main()
