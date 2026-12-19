"""Render the Freeda Radio Dock icon (``radio-icon.png``).

A rounded-square tile in the Freeda blue with a white radio glyph, so the
radio player is recognisable in the macOS Dock instead of showing the generic
Python rocket. Regenerate with ``python make_radio_icon.py``.
"""
from __future__ import annotations

from PIL import Image, ImageDraw

from freeda_app.shared.icon_kit import GLYPH_BLUE, WHITE, tile

from pathlib import Path

# The repo root, so generated icons land in the package assets wherever the script runs from.
_ROOT = Path(__file__).resolve().parents[2]



def _glyph(d: ImageDraw.ImageDraw) -> None:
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


def build() -> Image.Image:
    return tile(_glyph)


if __name__ == "__main__":
    build().save(str(_ROOT / "app" / "freeda_app" / "assets" / "radio-icon.png"))
    print("wrote radio-icon.png")
