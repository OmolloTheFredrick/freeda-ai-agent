"""Shared drawing helpers for the Freeda Dock icon generators.

Every Freeda widget icon is the same rounded-square (squircle) tile in the
Freeda blue gradient with a white glyph on top; only the glyph changes. Each
``make_*_icon.py`` supplies a glyph drawer and this module handles the tile,
gradient and masking, so the icons stay visually consistent.
"""
from __future__ import annotations

from typing import Callable

from PIL import Image, ImageChops, ImageDraw

SIZE = 1024
INSET = 96
RADIUS = 220

BLUE_TOP = (58, 158, 255)
BLUE_BOTTOM = (20, 102, 216)
GLYPH_BLUE = (20, 102, 216, 255)
WHITE = (255, 255, 255, 255)


def squircle(size: int = SIZE, inset: int = INSET, radius: int = RADIUS) -> Image.Image:
    """An ``L`` mask of the rounded-square tile."""
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (inset, inset, size - inset, size - inset), radius=radius, fill=255,
    )
    return mask


def gradient(size: int = SIZE) -> Image.Image:
    """The vertical blue gradient behind the glyph."""
    strip = Image.new("RGBA", (1, size))
    for y in range(size):
        t = y / (size - 1)
        strip.putpixel((0, y), (
            round(BLUE_TOP[0] + (BLUE_BOTTOM[0] - BLUE_TOP[0]) * t),
            round(BLUE_TOP[1] + (BLUE_BOTTOM[1] - BLUE_TOP[1]) * t),
            round(BLUE_TOP[2] + (BLUE_BOTTOM[2] - BLUE_TOP[2]) * t),
            255,
        ))
    return strip.resize((size, size))


def tile(draw_glyph: Callable[[ImageDraw.ImageDraw], None], size: int = SIZE) -> Image.Image:
    """Compose a Dock icon: gradient squircle plus a glyph drawn in white."""
    background = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    background.paste(gradient(size), (0, 0), squircle(size))

    glyph = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw_glyph(ImageDraw.Draw(glyph))
    glyph.putalpha(ImageChops.multiply(glyph.getchannel("A"), squircle(size)))
    return Image.alpha_composite(background, glyph)
