"""Render the Freeda Movie Dock icon (``movie-icon.png``).

A white film strip — rounded frame, sprocket holes along both long edges and a
play triangle in the clear middle — on the Freeda blue tile, so the movie player
is recognisable in the macOS Dock next to Freeda Video. Regenerate with
``python make_movie_icon.py``.
"""
from __future__ import annotations

from PIL import Image, ImageDraw

from freeda_app.shared.icon_kit import WHITE, tile

from pathlib import Path

# The repo root, so generated icons land in the package assets wherever the script runs from.
_ROOT = Path(__file__).resolve().parents[2]



def _glyph(d: ImageDraw.ImageDraw) -> None:
    # Film strip frame.
    d.rounded_rectangle((176, 300, 848, 724), radius=64, outline=WHITE, width=40)
    # Sprocket holes along the top and bottom edges.
    for y in (344, 640):
        for x in range(238, 790, 62):
            d.rounded_rectangle((x, y, x + 30, y + 30), radius=8, fill=WHITE)
    # Play triangle in the clear middle of the strip.
    d.polygon([(452, 436), (452, 588), (604, 512)], fill=WHITE)


def build() -> Image.Image:
    return tile(_glyph)


if __name__ == "__main__":
    build().save(str(_ROOT / "app" / "freeda_app" / "assets" / "movie-icon.png"))
    print("wrote movie-icon.png")