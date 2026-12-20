"""The ASCII face for the Freeda TUI.

Extracted from ``freeda_tui`` — the artwork file loading, cropping, resampling
and fitting. Pure rendering; reads only the artwork file beside the facade.
"""
from __future__ import annotations

from pathlib import Path

from freeda_app.cli.tui_render import mix

# ---------------------------------------------------------------------------
# Freeda Face ASCII is stored beside this module so the artwork can be edited independently.
FACE_PATH = Path(__file__).with_name("freeda_face_ascii.txt")
try:
    FREEDA_FACE = FACE_PATH.read_text(encoding="utf-8").splitlines()
except OSError:
    FREEDA_FACE = []


def _crop_face(lines):
    """Trim blank rows/columns so the artwork can be centred exactly."""
    if not lines:
        return []
    width = max(map(len, lines))
    grid = [line.ljust(width) for line in lines]
    ys = [y for y, line in enumerate(grid) if line.strip()]
    if not ys:
        return []
    xs = [x for x in range(width) if any(line[x] != " " for line in grid)]
    return [line[xs[0]:xs[-1] + 1] for line in grid[ys[0]:ys[-1] + 1]]


FREEDA_FACE = _crop_face(FREEDA_FACE)
FACE_COLOR_TOP = "#00f3ff"      # original g4vtest gradient
FACE_COLOR_BOTTOM = "#a855f7"
_FACE_COVER = {"█": (1.0, 1.0), "▀": (1.0, 0.0), "▄": (0.0, 1.0),
               "▒": (0.55, 0.55), "░": (0.25, 0.25), " ": (0.0, 0.0)}


def fitted_face_size(max_width: int, max_height: int) -> tuple[int, int]:
    if not FREEDA_FACE or max_width < 1 or max_height < 1:
        return 0, 0
    source_width = len(FREEDA_FACE[0])
    if source_width < 1:
        return 0, 0
    scale = min(max_width / source_width, max_height / len(FREEDA_FACE), 1.0)
    return max(1, int(source_width * scale)), max(1, int(len(FREEDA_FACE) * scale))


def _resample_face(width: int, height: int):
    """Area-average half-block coverage so thin strands survive a downscale."""
    src_w, src_h = len(FREEDA_FACE[0]), len(FREEDA_FACE)
    top = [[_FACE_COVER.get(ch, (0.0, 0.0))[0] for ch in line] for line in FREEDA_FACE]
    bot = [[_FACE_COVER.get(ch, (0.0, 0.0))[1] for ch in line] for line in FREEDA_FACE]
    x_ranges = [(x * src_w / width, (x + 1) * src_w / width) for x in range(width)]
    y_ranges = [(y * src_h / height, (y + 1) * src_h / height) for y in range(height)]
    rows = []
    for y0, y1 in y_ranges:
        line = []
        for x0, x1 in x_ranges:
            area = (x1 - x0) * (y1 - y0)
            t = b = 0.0
            for yy in range(int(y0), min(src_h, int(y1) + 1)):
                wy = max(0.0, min(y1, yy + 1) - max(y0, yy))
                if wy <= 0:
                    continue
                for xx in range(int(x0), min(src_w, int(x1) + 1)):
                    wx = max(0.0, min(x1, xx + 1) - max(x0, xx))
                    if wx > 0:
                        t += top[yy][xx] * wx * wy
                        b += bot[yy][xx] * wx * wy
            t, b = t / area, b / area
            if t > 0.62 and b > 0.62:
                ch = "█"
            elif t > 0.42 and b < 0.30:
                ch = "▀"
            elif b > 0.42 and t < 0.30:
                ch = "▄"
            elif (t + b) / 2 > 0.34:
                ch = "▒"
            elif (t + b) / 2 > 0.12:
                ch = "░"
            else:
                ch = " "
            line.append(ch)
        rows.append("".join(line))
    return rows


def build_face_ascii(max_width: int, max_height: int):
    width, height = fitted_face_size(max_width, max_height)
    if not width or not height:
        return []
    if width == len(FREEDA_FACE[0]) and height == len(FREEDA_FACE):
        rows = FREEDA_FACE
    else:
        rows = _resample_face(width, height)
    out = []
    for y, line in enumerate(rows):
        color = mix(FACE_COLOR_TOP, FACE_COLOR_BOTTOM, y / max(1, len(rows) - 1))
        out.append([(f"fg:{color}", line)])
    return out


