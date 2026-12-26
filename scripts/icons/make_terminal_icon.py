"""Create Freeda Terminal's Dock icon without third-party image packages."""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

SIZE = 1024


def _coverage(distance: float) -> float:
    return max(0.0, min(1.0, 0.5 - distance))


def _round_rect(x: float, y: float, x0: float, y0: float, x1: float, y1: float, radius: float) -> float:
    qx, qy = abs(x - (x0 + x1) / 2) - ((x1 - x0) / 2 - radius), abs(y - (y0 + y1) / 2) - ((y1 - y0) / 2 - radius)
    return math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - radius


def _line(x: float, y: float, ax: float, ay: float, bx: float, by: float, width: float) -> float:
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(x - ax - t * dx, y - ay - t * dy) - width / 2


def _blend(dst: list[float], color: tuple[int, int, int], alpha: float) -> None:
    if alpha <= 0:
        return
    for c in range(3):
        dst[c] = dst[c] * (1 - alpha) + color[c] * alpha


def build() -> bytes:
    rows = bytearray()
    for py in range(SIZE):
        rows.append(0)
        y = py + 0.5
        for px in range(SIZE):
            x = px + 0.5
            tile = _coverage(_round_rect(x, y, 96, 96, 928, 928, 220))
            if tile <= 0:
                rows.extend((0, 0, 0, 0))
                continue
            t = y / SIZE
            glow = max(0.0, 1 - math.hypot((x - 340) / 760, (y - 150) / 740)) * 0.12
            color = [20 + (58 - 20) * (0.10 * (1 - t) + glow),
                     102 + (158 - 102) * (0.10 * (1 - t) + glow),
                     216 + (255 - 216) * (0.10 * (1 - t) + glow)]

            outer = _coverage(_round_rect(x, y, 218, 266, 806, 758, 72))
            _blend(color, (244, 248, 255), outer)
            inner = _coverage(_round_rect(x, y, 254, 302, 770, 722, 44))
            _blend(color, (8, 30, 72), inner)
            # Terminal title bar and three small status lights.
            _blend(color, (22, 63, 119), _coverage(_round_rect(x, y, 254, 302, 770, 396, 44)))
            _blend(color, (244, 119, 143), _coverage(math.hypot(x - 306, y - 350) - 13))
            _blend(color, (255, 204, 107), _coverage(math.hypot(x - 350, y - 350) - 13))
            _blend(color, (102, 225, 184), _coverage(math.hypot(x - 394, y - 350) - 13))
            # Prompt chevron and cursor, drawn as a simple high-contrast glyph.
            prompt = min(_line(x, y, 354, 472, 458, 548, 34), _line(x, y, 458, 548, 354, 624, 34))
            _blend(color, (255, 255, 255), _coverage(prompt))
            _blend(color, (133, 190, 255), _coverage(_line(x, y, 512, 625, 640, 625, 28)))
            rows.extend((round(color[0]), round(color[1]), round(color[2]), round(255 * tile)))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (struct.pack(">I", len(body)) + kind + body +
                struct.pack(">I", zlib.crc32(kind + body) & 0xffffffff))

    return (b"\x89PNG\r\n\x1a\n" +
            chunk(b"IHDR", struct.pack(">2I5B", SIZE, SIZE, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))


if __name__ == "__main__":
    Path("terminal-icon.png").write_bytes(build())
    print("wrote terminal-icon.png")
