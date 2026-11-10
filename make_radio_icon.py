"""Render the Freeda Radio Dock icon (``radio-icon.png``).

A rounded-square tile in the Freeda blue with a white radio glyph, so the
radio player is recognisable in the macOS Dock instead of showing the generic
Python rocket. Regenerate with ``python make_radio_icon.py``.
"""
from __future__ import annotations

from PIL import Image, ImageChops, ImageDraw

SIZE = 1024
BLUE_TOP = (58, 158, 255)
BLUE_BOTTOM = (20, 102, 216)
GLYPH_BLUE = (20, 102, 216, 255)
WHITE = (255, 255, 255, 255)


def _squircle(size: int, inset: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (inset, inset, size - inset, size - inset), radius=radius, fill=255,
    )
    return mask


def _gradient(size: int) -> Image.Image:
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


def build() -> Image.Image:
    background = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    background.paste(_gradient(SIZE), (0, 0), _squircle(SIZE, 96, 220))

    glyph = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(glyph)
    # Antenna (drawn first so the body hides its foot).
    d.line((336, 438, 258, 306), fill=WHITE, width=22, joint="curve")
    d.ellipse((232, 280, 278, 326), fill=WHITE)
    # Carry handle above the body.
    d.arc((404, 348, 596, 470), start=180, end=360, fill=WHITE, width=26)
    # Body.
    d.rounded_rectangle((250, 438, 774, 762), radius=64, fill=WHITE)
    # Tuner display.
    d.rounded_rectangle((300, 476, 566, 544), radius=16, fill=GLYPH_BLUE)
    # Control knobs.
    d.ellipse((624, 474, 694, 544), fill=GLYPH_BLUE)
    d.ellipse((712, 488, 764, 540), fill=GLYPH_BLUE)
    # Speaker: concentric rings.
    cx, cy = 396, 652
    for radius, width in ((84, 20), (52, 20)):
        d.ellipse((cx - radius, cy - radius, cx + radius, cy + radius),
                  outline=GLYPH_BLUE, width=width)
    d.ellipse((cx - 16, cy - 16, cx + 16, cy + 16), fill=GLYPH_BLUE)
    # Feet.
    d.rounded_rectangle((344, 748, 412, 792), radius=16, fill=WHITE)
    d.rounded_rectangle((612, 748, 680, 792), radius=16, fill=WHITE)

    glyph.putalpha(ImageChops.multiply(glyph.getchannel("A"), _squircle(SIZE, 96, 220)))
    return Image.alpha_composite(background, glyph)


if __name__ == "__main__":
    build().save("radio-icon.png")
    print("wrote radio-icon.png")
