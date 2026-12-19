"""Render the Freeda Workspace Dock icon (``workspace-icon.png``).

A white workspace layout - one wide panel above two smaller panes - on the
Freeda blue tile, so the desktop workspace is recognisable in the macOS Dock.
Regenerate with ``python make_workspace_icon.py``.
"""
from __future__ import annotations

from PIL import Image, ImageDraw

from freeda_app.shared.icon_kit import WHITE, tile


def _glyph(d: ImageDraw.ImageDraw) -> None:
    # Wide panel across the top.
    d.rounded_rectangle((252, 252, 772, 470), radius=40, fill=WHITE)
    # Two panes below it.
    d.rounded_rectangle((252, 502, 492, 772), radius=40, fill=WHITE)
    d.rounded_rectangle((532, 502, 772, 772), radius=40, fill=WHITE)


def build() -> Image.Image:
    return tile(_glyph)


if __name__ == "__main__":
    build().save("workspace-icon.png")
    print("wrote workspace-icon.png")