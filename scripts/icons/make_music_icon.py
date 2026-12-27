"""Render the Freeda Music Dock icon (``music-icon.png``).

A white beamed pair of eighth notes on the Freeda blue tile, so the music
player is recognisable in the macOS Dock. Regenerate with
``python make_music_icon.py``.
"""
from __future__ import annotations

from PIL import Image, ImageDraw

from freeda_app.shared.icon_kit import WHITE, tile

from pathlib import Path

# The repo root, so generated icons land in the package assets wherever the script runs from.
_ROOT = Path(__file__).resolve().parents[2]



def _glyph(d: ImageDraw.ImageDraw) -> None:
    # Two note heads.
    d.ellipse((262, 652, 422, 772), fill=WHITE)
    d.ellipse((582, 592, 742, 712), fill=WHITE)
    # Stems.
    d.rounded_rectangle((406, 312, 442, 712), radius=18, fill=WHITE)
    d.rounded_rectangle((726, 252, 762, 652), radius=18, fill=WHITE)
    # Beam joining the stems.
    d.polygon([(406, 312), (762, 252), (762, 347), (406, 407)], fill=WHITE)


def build() -> Image.Image:
    return tile(_glyph)


if __name__ == "__main__":
    build().save(str(_ROOT / "app" / "freeda_app" / "assets" / "music-icon.png"))
    print("wrote music-icon.png")
