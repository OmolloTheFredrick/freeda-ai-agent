"""Render the Freeda Media Dock icon (``media-icon.png``).

A classic media button - a white disc with a blue play triangle - on the Freeda
blue tile, for the media hub in the macOS Dock. Regenerate with
``python make_media_icon.py``.
"""
from __future__ import annotations

from PIL import Image, ImageDraw

from freeda_app.shared.icon_kit import GLYPH_BLUE, WHITE, tile

from pathlib import Path

# The repo root, so generated icons land in the package assets wherever the script runs from.
_ROOT = Path(__file__).resolve().parents[2]



def _glyph(d: ImageDraw.ImageDraw) -> None:
    d.ellipse((242, 242, 782, 782), fill=WHITE)
    d.polygon([(397, 380), (397, 644), (627, 512)], fill=GLYPH_BLUE)


def build() -> Image.Image:
    return tile(_glyph)


if __name__ == "__main__":
    build().save(str(_ROOT / "app" / "freeda_app" / "assets" / "media-icon.png"))
    print("wrote media-icon.png")
