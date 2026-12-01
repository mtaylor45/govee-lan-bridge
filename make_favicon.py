#!/usr/bin/env python3
"""
Regenerate the raster favicons (PNG / ICO / apple-touch-icon) from the same
design as static/favicon.svg: a glowing rainbow "G" on the app's dark tile.

    python3 make_favicon.py

Outputs into static/: favicon.png (512), favicon-32.png, favicon.ico,
apple-touch-icon.png (180). The SVG remains the primary icon.
"""

import os
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SIZE = 1024  # master render size, downscaled for output

RAINBOW = [
    (255, 0, 76), (255, 138, 0), (255, 238, 0),
    (0, 200, 83), (0, 176, 255), (124, 77, 255),
]


def rainbow_gradient(size, top, bottom):
    """Vertical rainbow gradient remapped to the glyph's ink extent, so the
    G itself runs the full spectrum: red at its top, violet at its bottom."""
    strip = Image.new("RGB", (1, size))
    px = strip.load()
    stops = len(RAINBOW) - 1
    span = max(1, bottom - top)
    for y in range(size):
        t = min(1.0, max(0.0, (y - top) / span)) * stops
        i = min(int(t), stops - 1)
        f = t - i
        px[0, y] = tuple(int(RAINBOW[i][k] + (RAINBOW[i + 1][k] - RAINBOW[i][k]) * f)
                         for k in range(3))
    return strip.resize((size, size), Image.BICUBIC)


def g_mask(size):
    """White 'G' on black, sized to fill the tile like the SVG (42/64)."""
    mask = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(mask)
    font = ImageFont.truetype(FONT, int(size * 0.66))
    d.text((size / 2, size / 2), "G", font=font, anchor="mm", fill=255)
    return mask


def build_master():
    mask = g_mask(SIZE)
    bbox = mask.getbbox()
    grad = rainbow_gradient(SIZE, bbox[1], bbox[3])

    # dark rounded tile (matches --bg #0d1117, SVG rx 14/64)
    tile = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    td = ImageDraw.Draw(tile)
    td.rounded_rectangle([0, 0, SIZE - 1, SIZE - 1],
                         radius=int(SIZE * 0.22), fill=(13, 17, 23, 255))

    g_rgba = grad.convert("RGBA")
    g_rgba.putalpha(mask)

    # glow: two blurred copies of the rainbow G beneath the crisp one
    for radius, boost in ((SIZE * 0.02, 1.6), (SIZE * 0.06, 1.0)):
        glow = g_rgba.filter(ImageFilter.GaussianBlur(radius))
        alpha = glow.getchannel("A").point(lambda a: min(255, int(a * boost)))
        glow.putalpha(alpha)
        tile.alpha_composite(glow)
    tile.alpha_composite(g_rgba)
    return tile


def main():
    os.makedirs(STATIC, exist_ok=True)
    master = build_master()
    master.resize((512, 512), Image.LANCZOS).save(
        os.path.join(STATIC, "favicon.png"))
    master.resize((180, 180), Image.LANCZOS).save(
        os.path.join(STATIC, "apple-touch-icon.png"))
    master.resize((32, 32), Image.LANCZOS).save(
        os.path.join(STATIC, "favicon-32.png"))
    master.save(os.path.join(STATIC, "favicon.ico"),
                sizes=[(16, 16), (32, 32), (48, 48)])
    print("favicons written to", STATIC)


if __name__ == "__main__":
    main()
