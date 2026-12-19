"""Render the Freeda Video Dock icon (``video-icon.png``).

A white screen outline with a play triangle on the Freeda blue tile, so the
video / movie player is recognisable in the macOS Dock. Regenerate with
``python make_video_icon.py``.
"""
from __future__ import annotations

from PIL import Image, ImageDraw

from freeda_app.shared.icon_kit import WHITE, tile


def _glyph(d: ImageDraw.ImageDraw) -> None:
    # Screen bezel.
    d.rounded_rectangle((236, 316, 788, 708), radius=72, outline=WHITE, width=44)
    # Play triangle.
    d.polygon([(395, 392), (395, 632), (629, 512)], fill=WHITE)


def build() -> Image.Image:
    return tile(_glyph)


if __name__ == "__main__":
    build().save("video-icon.png")
    print("wrote video-icon.png")
