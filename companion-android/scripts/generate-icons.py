#!/usr/bin/env python3
"""Iter 212 — generate Rescigo Phone launcher icons from the red logo.

Produces:
  * mipmap-{m,h,xh,xxh,xxxh}dpi/ic_launcher.png       (legacy square)
  * mipmap-{m,h,xh,xxh,xxxh}dpi/ic_launcher_round.png (legacy round)
  * mipmap-{...}/ic_launcher_foreground.png           (adaptive fg 108dp)
  * drawable/ic_launcher_background.xml               (adaptive bg colour)
  * mipmap-anydpi-v26/ic_launcher.xml                 (adaptive descriptor)
  * mipmap-anydpi-v26/ic_launcher_round.xml           (adaptive descriptor)

Source: /tmp/rescigo_logo.jpg (627x627 red-square Rescigo Health lockup).
We crop out the "R" glyph for the round/adaptive foreground so the icon
looks great at every launcher shape (circle, squircle, teardrop).
"""
import os
from PIL import Image

SRC     = os.environ.get(
    "RESCIGO_LOGO",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                  "native", "res", "rescigo_logo_master.jpg"),
)
BRAND   = (218, 22, 22)   # sampled from the source red
NATIVE  = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "native", "res",
)

# Legacy icon sizes (edge length in px per density).
LEGACY = {
    "mipmap-mdpi":     48,
    "mipmap-hdpi":     72,
    "mipmap-xhdpi":    96,
    "mipmap-xxhdpi":  144,
    "mipmap-xxxhdpi": 192,
}
# Adaptive icon foreground sizes (must be 108dp @ each density → 108dp
# canvas but the visible safe zone is only the inner 66dp/108dp circle).
ADAPTIVE = {
    "mipmap-mdpi":    108,
    "mipmap-hdpi":    162,
    "mipmap-xhdpi":   216,
    "mipmap-xxhdpi":  324,
    "mipmap-xxxhdpi": 432,
}


def crop_r_glyph(src: Image.Image) -> Image.Image:
    """Return a square crop of just the R glyph on the left side of the
    source. Empirically probed the source (627×627) — the white glyph
    occupies x≈70..200, y≈210..396. We add ~15 px breathing room and
    pad to a square with brand red so the R sits dead-centre."""
    box = (55, 195, 210, 411)   # tight around the R only
    r   = src.crop(box).convert("RGBA")
    side = max(r.size)
    canvas = Image.new("RGBA", (side, side), BRAND + (255,))
    canvas.paste(r, ((side - r.size[0]) // 2,
                     (side - r.size[1]) // 2), r)
    return canvas


def render_legacy_square(edge: int, r_crop: Image.Image) -> Image.Image:
    """Fill entire tile with brand red + R glyph centred, ~68 % inset."""
    tile = Image.new("RGBA", (edge, edge), BRAND + (255,))
    inset = int(edge * 0.32)
    inner = edge - 2 * inset
    r = r_crop.resize((inner, inner), Image.LANCZOS)
    tile.paste(r, (inset, inset), r)
    return tile


def render_legacy_round(edge: int, r_crop: Image.Image) -> Image.Image:
    """Same as square but pre-clipped to a circle so pre-adaptive
    launchers that don't understand `ic_launcher_round.xml` still look
    correct.  Adaptive-icon-aware launchers ignore this file entirely."""
    from PIL import ImageDraw
    tile = render_legacy_square(edge, r_crop).convert("RGBA")
    mask = Image.new("L", (edge, edge), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, edge - 1, edge - 1), fill=255)
    out = Image.new("RGBA", (edge, edge), (0, 0, 0, 0))
    out.paste(tile, (0, 0), mask)
    return out


def render_adaptive_fg(edge: int, r_crop: Image.Image) -> Image.Image:
    """Foreground layer for adaptive icons. Android renders this on top
    of a solid-red background (see the XML). The R must live inside the
    inner 66/108 = 61 % safe zone or the launcher may crop it."""
    tile = Image.new("RGBA", (edge, edge), (0, 0, 0, 0))
    # 55 % of the tile → safely inside the 61 % safe zone regardless of
    # launcher shape (circle, squircle, teardrop, rounded-square).
    inner = int(edge * 0.55)
    r = r_crop.resize((inner, inner), Image.LANCZOS)
    tile.paste(r, ((edge - inner) // 2, (edge - inner) // 2), r)
    return tile


def main() -> None:
    src = Image.open(SRC).convert("RGBA")
    r_crop = crop_r_glyph(src)

    for folder, edge in LEGACY.items():
        d = os.path.join(NATIVE, folder)
        os.makedirs(d, exist_ok=True)
        render_legacy_square(edge, r_crop).save(
            os.path.join(d, "ic_launcher.png"), optimize=True)
        render_legacy_round(edge, r_crop).save(
            os.path.join(d, "ic_launcher_round.png"), optimize=True)

    for folder, edge in ADAPTIVE.items():
        d = os.path.join(NATIVE, folder)
        os.makedirs(d, exist_ok=True)
        render_adaptive_fg(edge, r_crop).save(
            os.path.join(d, "ic_launcher_foreground.png"), optimize=True)

    # Adaptive icon descriptors + background colour.
    anydpi = os.path.join(NATIVE, "mipmap-anydpi-v26")
    os.makedirs(anydpi, exist_ok=True)
    xml = ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
            '    <background android:drawable="@drawable/ic_launcher_background"/>\n'
            '    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>\n'
            '</adaptive-icon>\n')
    for name in ("ic_launcher.xml", "ic_launcher_round.xml"):
        with open(os.path.join(anydpi, name), "w") as f:
            f.write(xml)

    drawable = os.path.join(NATIVE, "drawable")
    os.makedirs(drawable, exist_ok=True)
    with open(os.path.join(drawable, "ic_launcher_background.xml"), "w") as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n'
                '<shape xmlns:android="http://schemas.android.com/apk/res/android"\n'
                '       android:shape="rectangle">\n'
                '    <solid android:color="#DA1616"/>\n'
                '</shape>\n')

    # A preview PNG so a human can eyeball the result in the repo.
    render_legacy_square(512, r_crop).save(
        os.path.join(NATIVE, "ic_launcher_preview.png"), optimize=True)
    print("✔ generated launcher icons + adaptive layers under", NATIVE)


if __name__ == "__main__":
    main()
