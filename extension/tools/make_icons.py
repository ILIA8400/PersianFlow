#!/usr/bin/env python3
"""Generate the PersianFlow extension icons (16/48/128 px PNG).

Standard library only (zlib + struct) — runs on any machine with Python
3.9+ and no pip installs, so the repository stays free of binary files:
contributors run this once after cloning and `extension/icons/*.png`
appear locally (they are git-ignored; Chrome falls back to the default
puzzle icon until they exist).

Design: teal-to-indigo rounded square, white speech bubble, two "subtitle
lines" (wide bar + shorter centered bar) — legible from 16 px up.

Usage:
    python extension/tools/make_icons.py [--out extension/icons]
"""

from __future__ import annotations

import argparse
import math
import os
import struct
import zlib

SIZE = 512  # supersampled master size (downscaled afterwards)
BACKGROUND_TOP = (45, 212, 191)     # teal
BACKGROUND_BOTTOM = (79, 70, 229)   # indigo
INK = (15, 23, 42)                  # subtitle bars inside the bubble
WHITE = (255, 255, 255)


def lerp(a, b, t):
    return a + (b - a) * t


def rounded_rect_alpha(x, y, rect, radius):
    """1.0 inside the rounded rectangle, 0.0 outside (1 px feather)."""
    x0, y0, x1, y1 = rect
    qx = abs(x - (x0 + x1) / 2) - (x1 - x0) / 2 + radius
    qy = abs(y - (y0 + y1) / 2) - (y1 - y0) / 2 + radius
    dist = math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - radius
    return max(0.0, min(1.0, 0.5 - dist))


def rect_alpha(x, y, rect):
    """Sharp rectangle mask (bars are drawn at 4x supersampling anyway)."""
    x0, y0, x1, y1 = rect
    return 1.0 if x0 <= x <= x1 and y0 <= y <= y1 else 0.0


def circle_alpha(x, y, cx, cy, r):
    dist = math.hypot(x - cx, y - cy)
    return max(0.0, min(1.0, r - dist + 0.5))


def triangle_alpha(x, y, p0, p1, p2):
    """1.0 inside the triangle p0-p1-p2 (sharp; supersampled)."""
    def cross(ax, ay, bx, by):
        return ax * by - ay * bx
    d1 = cross(x - p0[0], y - p0[1], p1[0] - p0[0], p1[1] - p0[1])
    d2 = cross(x - p1[0], y - p1[1], p2[0] - p1[0], p2[1] - p1[1])
    d3 = cross(x - p2[0], y - p2[1], p0[0] - p2[0], p0[1] - p2[1])
    has_neg = d1 < 0 or d2 < 0 or d3 < 0
    has_pos = d1 > 0 or d2 > 0 or d3 > 0
    return 0.0 if (has_neg and has_pos) else 1.0


def render_master():
    """Render the 512x512 RGBA master, one pixel at a time."""
    px = bytearray(SIZE * SIZE * 4)
    outer = (16, 16, SIZE - 16, SIZE - 16)
    bubble = (96, 118, SIZE - 96, SIZE - 176)
    bar1 = (136, 168, SIZE - 136, 208)
    bar2 = (170, 240, SIZE - 170, 280)
    tail = ((150, SIZE - 178), (262, SIZE - 178), (150, SIZE - 88))

    for yy in range(SIZE):
        t = yy / (SIZE - 1)
        base = tuple(int(lerp(BACKGROUND_TOP[i], BACKGROUND_BOTTOM[i], t))
                     for i in range(3))
        for xx in range(SIZE):
            r, g, b = base
            a = 255 * rounded_rect_alpha(xx + 0.5, yy + 0.5, outer, 96)
            if a <= 0:
                px[(yy * SIZE + xx) * 4 + 3] = 0
                continue
            cover = rounded_rect_alpha(xx + 0.5, yy + 0.5, bubble, 48)
            cover = max(cover, triangle_alpha(
                xx + 0.5, yy + 0.5, tail[0], tail[1], tail[2]))
            if cover > 0:
                r = int(lerp(r, WHITE[0], cover))
                g = int(lerp(g, WHITE[1], cover))
                b = int(lerp(b, WHITE[2], cover))
                ink = max(rect_alpha(xx + 0.5, yy + 0.5, bar1),
                          rect_alpha(xx + 0.5, yy + 0.5, bar2))
                if ink > 0:
                    r = int(lerp(r, INK[0], ink))
                    g = int(lerp(g, INK[1], ink))
                    b = int(lerp(b, INK[2], ink))
            idx = (yy * SIZE + xx) * 4
            px[idx] = r
            px[idx + 1] = g
            px[idx + 2] = b
            px[idx + 3] = int(a)
    return px


def downscale(px, src, dst):
    """Box-filter downscale of an RGBA buffer (src == dst * k)."""
    k = src // dst
    out = bytearray(dst * dst * 4)
    for yy in range(dst):
        for xx in range(dst):
            r = g = b = a = 0
            count = 0
            for sy in range(yy * k, yy * k + k):
                for sx in range(xx * k, xx * k + k):
                    i = (sy * src + sx) * 4
                    alpha = px[i + 3]
                    r += px[i] * alpha
                    g += px[i + 1] * alpha
                    b += px[i + 2] * alpha
                    a += alpha
                    count += 1
            o = (yy * dst + xx) * 4
            if a:
                out[o] = min(255, r // a)
                out[o + 1] = min(255, g // a)
                out[o + 2] = min(255, b // a)
            out[o + 3] = min(255, a // count)
    return out


def write_png(path, rgba, width, height):
    """Minimal PNG writer (truecolor + alpha, one IDAT)."""
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type 0 (None)
        raw.extend(rgba[y * width * 4:(y + 1) * width * 4])

    def chunk(tag, data):
        payload = tag + data
        crc = struct.pack(">I", zlib.crc32(payload) & 0xffffffff)
        return struct.pack(">I", len(data)) + payload + crc

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", ihdr)
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "icons"), help="output directory")
    args = parser.parse_args()

    os.makedirs(args.out, exist_ok=True)
    master = render_master()
    for size in (16, 48, 128):
        data = downscale(master, SIZE, size)
        path = os.path.join(args.out, f"icon{size}.png")
        write_png(path, data, size, size)
        print(f"wrote {path} ({os.path.getsize(path)} bytes)")


if __name__ == "__main__":
    main()
