"""Add consistent depth and a richer blue finish to the existing Dock icons."""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path


def _chunks(data: bytes):
    pos = 8
    while pos < len(data):
        n = struct.unpack_from(">I", data, pos)[0]
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + n]
        pos += n + 12
        yield kind, body
        if kind == b"IEND":
            break


def _read(path: Path):
    data = path.read_bytes()
    chunks = list(_chunks(data))
    ihdr = next(body for kind, body in chunks if kind == b"IHDR")
    w, h, depth, color, comp, filt, interlace = struct.unpack(">2I5B", ihdr)
    if (depth, color, interlace) != (8, 6, 0):
        raise ValueError(f"unsupported PNG format: {path}")
    raw = zlib.decompress(b"".join(body for kind, body in chunks if kind == b"IDAT"))
    stride, bpp = w * 4, 4
    rows, prior, p = [], bytearray(w * 4), 0
    for _ in range(h):
        ft = raw[p]; p += 1
        row = bytearray(raw[p:p + stride]); p += stride
        for i in range(stride):
            a = row[i - bpp] if i >= bpp else 0
            b = prior[i]
            c = prior[i - bpp] if i >= bpp else 0
            if ft == 1: row[i] = (row[i] + a) & 255
            elif ft == 2: row[i] = (row[i] + b) & 255
            elif ft == 3: row[i] = (row[i] + ((a + b) >> 1)) & 255
            elif ft == 4:
                q = a + b - c
                pa, pb, pc = abs(q-a), abs(q-b), abs(q-c)
                row[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
            elif ft != 0: raise ValueError("unsupported PNG filter")
        rows.append(row); prior = row
    return w, h, rows


def _write(path: Path, w: int, h: int, rows) -> None:
    raw = b"".join(b"\0" + bytes(row) for row in rows)
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xffffffff)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", w, h, 8, 6, 0, 0, 0)) +
                     chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def polish(path: Path) -> None:
    w, h, rows = _read(path)
    # Keep each recognizable glyph, adding a soft navy drop shadow beneath it.
    glyph = [[1 if row[x*4] > 220 and row[x*4+1] > 220 and row[x*4+2] > 220 and row[x*4+3] else 0
              for x in range(w)] for row in rows]
    for y, row in enumerate(rows):
        t = y / max(1, h - 1)
        for x in range(w):
            i = x * 4
            a = row[i+3]
            if not a: continue
            if glyph[y][x]:
                sheen = 1 - 0.10 * t
                row[i:i+4] = bytes((round(255*sheen), round(255*sheen), 255, a))
            elif y >= 5 and x+2 < w and glyph[y-5][x+2]:
                row[i:i+4] = bytes((8, 35, 90, a))
            else:
                # Deep, slightly brighter upper blue; subtle radial light adds volume.
                light = max(0.0, 1 - math.hypot((x-w*.34)/(w*.8), (y-h*.08)/(h*.75)))
                top = 0.12 * (1-t) + 0.06 * light
                row[i] = round(20 + (58-20)*top)
                row[i+1] = round(102 + (158-102)*top)
                row[i+2] = round(216 + (255-216)*top)
    _write(path, w, h, rows)


if __name__ == "__main__":
    for filename in ("music-icon.png", "radio-icon.png", "video-icon.png",
                     "movie-icon.png", "workspace-icon.png"):
        polish(Path(filename))
        print(f"polished {filename}")
