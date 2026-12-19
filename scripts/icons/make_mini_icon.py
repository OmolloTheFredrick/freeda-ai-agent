"""Render Freeda Mini's macOS Dock icon (``mini-icon.png``).

A white glowing orb with an orbital ring on the shared Freeda blue tile.
Regenerate with ``python make_mini_icon.py``.
"""
from __future__ import annotations

from PIL import Image, ImageDraw

from freeda_app.shared.icon_kit import WHITE, tile

from pathlib import Path

# The repo root, so generated icons land in the package assets wherever the script runs from.
_ROOT = Path(__file__).resolve().parents[2]



def _glyph(d: ImageDraw.ImageDraw) -> None:
    # Orb core and its soft-looking concentric outline.
    d.ellipse((330, 278, 694, 642), fill=WHITE)
    d.ellipse((386, 334, 638, 586), outline=(20, 102, 216, 255), width=18)
    # Orbital arc and the small satellite sparkle.
    d.ellipse((246, 354, 778, 670), outline=WHITE, width=28)
    d.ellipse((695, 300, 769, 374), fill=WHITE)


def build() -> Image.Image:
    return tile(_glyph)


if __name__ == "__main__":
    build().save(str(_ROOT / "app" / "freeda_app" / "assets" / "mini-icon.png"))
    print("wrote mini-icon.png")
