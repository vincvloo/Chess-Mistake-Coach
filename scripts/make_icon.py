"""Draw the app icon, the "?!" mark of Second Look, and write
chess_mistake_coach/web/static/icon.png and icon.ico, which ship with the
package: the desktop shortcut and the browser tab use them. "?!" is the chess
annotation for a dubious move: the app takes a second look at yours.

No image library needed: shapes are filled with 4x4 supersampling and
written as PNG with zlib. The header logo in web/templates/base.html draws
the same shapes as an SVG (a 100x100 box), so the two stay alike.

    python scripts/make_icon.py
"""

from __future__ import annotations

import math
import os
import struct
import zlib

INK = (26, 26, 26)        # the tile
PAPER = (251, 250, 247)   # the "?"
RED = (229, 72, 59)       # the "!", the coach's red pen
SS = 4  # supersampling per axis

# The shapes, in the same 0..100 units as the SVG logo.
STROKE = 8.0
HOOK = (41.0, 36.0, 11.0)          # centre x, centre y, radius of the "?" curve
STEM = ((41.0, 47.0), (41.0, 61.0))
BAR = ((71.0, 25.0), (71.0, 61.0))  # the "!"
DOT_R = 5.0
DOTS = ((41.0, 75.0), (71.0, 75.0))


def _segment(x: float, y: float, a: tuple, b: tuple) -> float:
    """Distance from (x, y) to the segment a-b."""
    (ax, ay), (bx, by) = a, b
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(x - ax - t * dx, y - ay - t * dy)


def _hook(x: float, y: float) -> float:
    """Distance to the "?" curve: three quarters of a circle, from its left
    point over the top and round to its bottom (all but the lower left)."""
    cx, cy, r = HOOK
    angle = math.degrees(math.atan2(y - cy, x - cx))  # y points down
    if not 90 < angle < 180:
        return abs(math.hypot(x - cx, y - cy) - r)
    return min(math.hypot(x - (cx - r), y - cy), math.hypot(x - cx, y - (cy + r)))


def _inside(x: float, y: float) -> tuple[bool, bool, bool]:
    """(in the rounded tile, in the "?", in the "!") for a point in 0..1 space."""
    r = 0.2
    cx = min(max(x, r), 1 - r)
    cy = min(max(y, r), 1 - r)
    tile = (x - cx) ** 2 + (y - cy) ** 2 <= r * r
    u, v = x * 100, y * 100
    half = STROKE / 2
    question = (_hook(u, v) <= half or _segment(u, v, *STEM) <= half
                or math.hypot(u - DOTS[0][0], v - DOTS[0][1]) <= DOT_R)
    bang = (_segment(u, v, *BAR) <= half
            or math.hypot(u - DOTS[1][0], v - DOTS[1][1]) <= DOT_R)
    return tile, question, bang


def render(size: int) -> bytes:
    rows = []
    for py in range(size):
        row = bytearray([0])  # PNG filter: none
        for px in range(size):
            bg = q = e = 0
            for sy in range(SS):
                for sx in range(SS):
                    x = (px + (sx + 0.5) / SS) / size
                    y = (py + (sy + 0.5) / SS) / size
                    tile, question, bang = _inside(x, y)
                    bg += tile
                    q += tile and question
                    e += tile and bang
            n = SS * SS
            a = bg / n
            if bg:
                wq, we = q / bg, e / bg
                col = [round(INK[i] * (1 - wq - we) + PAPER[i] * wq + RED[i] * we)
                       for i in range(3)]
            else:
                col = [0, 0, 0]
            row += bytes(col + [round(a * 255)])
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


def ico(pngs: dict[int, bytes]) -> bytes:
    """An .ico whose entries are PNGs (supported since Windows Vista)."""
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, blobs = b"", b""
    for size, data in sorted(pngs.items()):
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    return header + entries + blobs


def main() -> None:
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "chess_mistake_coach", "web", "static")
    os.makedirs(out, exist_ok=True)
    pngs = {s: render(s) for s in (16, 32, 48, 256)}
    with open(os.path.join(out, "icon.png"), "wb") as f:
        f.write(pngs[256])
    with open(os.path.join(out, "icon.ico"), "wb") as f:
        f.write(ico(pngs))
    print("wrote", os.path.join(out, "icon.png"), "and icon.ico")


if __name__ == "__main__":
    main()
