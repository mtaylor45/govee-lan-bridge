#!/usr/bin/env python3
"""
Regenerate the Lightwright app icon: a draped string of five glowing
bulbs on the app's dark tile — the roofline / permanent-lights look the
app is built for.

    python3 make_favicon.py

Writes into static/: favicon.svg (primary icon), favicon.png (512),
favicon-32.png, favicon.ico (16/32/48) and apple-touch-icon.png (180).
The SVG and the rasters are drawn from the same geometry below, so they
always match.
"""

import os
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")

VIEW = 64                     # design grid (SVG viewBox)
TILE = "#0b0e14"
WIRE = "#3a4560"
BULBS = ["#ff3b5c", "#ffb020", "#3ddc84", "#22d3ee", "#8b6cff"]
# Wire: quadratic Bezier across the tile, sagging in the middle.
P0, P1, P2 = (5.0, 17.0), (32.0, 41.0), (59.0, 17.0)
TS = [0.08, 0.29, 0.5, 0.71, 0.92]   # where the bulbs hang on the wire
DROP = 7.0                       # bulb centre below its wire point
RADIUS = 5.2


def _bez(t):
    a = (1 - t) ** 2
    b = 2 * (1 - t) * t
    c = t ** 2
    return (a * P0[0] + b * P1[0] + c * P2[0],
            a * P0[1] + b * P1[1] + c * P2[1])


def bulbs():
    out = []
    for t, col in zip(TS, BULBS):
        x, y = _bez(t)
        out.append((x, y, x, y + DROP, col))   # wire point, bulb centre
    return out


def svg():
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">',
        '  <defs>',
        '    <filter id="glow" x="-80%" y="-80%" width="260%" height="260%">',
        '      <feGaussianBlur stdDeviation="2.2" result="b"/>',
        '      <feMerge><feMergeNode in="b"/><feMergeNode in="b"/>'
        '<feMergeNode in="SourceGraphic"/></feMerge>',
        '    </filter>',
        '  </defs>',
        f'  <rect width="64" height="64" rx="14" fill="{TILE}"/>',
        f'  <path d="M{P0[0]} {P0[1]} Q{P1[0]} {P1[1]} {P2[0]} {P2[1]}" '
        f'fill="none" stroke="{WIRE}" stroke-width="2" stroke-linecap="round"/>',
    ]
    for wx, wy, bx, by, col in bulbs():
        parts.append(f'  <line x1="{wx:.2f}" y1="{wy:.2f}" x2="{bx:.2f}" '
                     f'y2="{by - RADIUS + 1:.2f}" stroke="{WIRE}" stroke-width="2"/>')
        parts.append(f'  <circle cx="{bx:.2f}" cy="{by:.2f}" r="{RADIUS}" '
                     f'fill="{col}" filter="url(#glow)"/>')
        parts.append(f'  <circle cx="{bx - 1.6:.2f}" cy="{by - 1.8:.2f}" r="1.5" '
                     f'fill="#ffffff" fill-opacity=".55"/>')
    parts.append('</svg>')
    return "\n".join(parts) + "\n"


def raster(size):
    """Render at 4x and downsample for clean edges."""
    s = size * 4
    k = s / VIEW
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(14 * k), fill=TILE)
    # wire
    pts = [_bez(i / 60) for i in range(61)]
    d.line([(x * k, y * k) for x, y in pts], fill=WIRE, width=max(1, int(2 * k)),
           joint="curve")
    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for wx, wy, bx, by, col in bulbs():
        d.line([(wx * k, wy * k), (bx * k, (by - RADIUS + 1) * k)], fill=WIRE,
               width=max(1, int(2 * k)))
        r = RADIUS * k * 1.6
        gd.ellipse([bx * k - r, by * k - r, bx * k + r, by * k + r], fill=col)
    glow = glow.filter(ImageFilter.GaussianBlur(2.6 * k))
    # keep the glow inside the rounded tile
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1],
                                           radius=int(14 * k), fill=255)
    tile = Image.alpha_composite(img, Image.composite(
        glow, Image.new("RGBA", (s, s), (0, 0, 0, 0)), mask))
    d = ImageDraw.Draw(tile)
    for _, _, bx, by, col in bulbs():
        r = RADIUS * k
        d.ellipse([bx * k - r, by * k - r, bx * k + r, by * k + r], fill=col)
        hx, hy, hr = (bx - 1.6) * k, (by - 1.8) * k, 1.5 * k
        d.ellipse([hx - hr, hy - hr, hx + hr, hy + hr], fill=(255, 255, 255, 140))
    return tile.resize((size, size), Image.LANCZOS)


def main():
    with open(os.path.join(STATIC, "favicon.svg"), "w") as f:
        f.write(svg())
    raster(512).save(os.path.join(STATIC, "favicon.png"))
    raster(32).save(os.path.join(STATIC, "favicon-32.png"))
    # The home-screen icon is shown on a light or dark wallpaper: no alpha.
    apple = Image.new("RGB", (180, 180), TILE)
    apple.paste(raster(180), (0, 0), raster(180))
    apple.save(os.path.join(STATIC, "apple-touch-icon.png"))
    raster(48).save(os.path.join(STATIC, "favicon.ico"),
                    sizes=[(16, 16), (32, 32), (48, 48)])
    print("Wrote favicon.svg, favicon.png, favicon-32.png, favicon.ico, "
          "apple-touch-icon.png")


if __name__ == "__main__":
    main()
