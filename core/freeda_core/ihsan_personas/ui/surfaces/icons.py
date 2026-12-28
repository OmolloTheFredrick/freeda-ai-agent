"""The icon set — inline SVG in the mockups' own style.

The client's mockups draw their icons the same way throughout: a 24-by-24
box, strokes in the current colour, width 2, nothing filled, round caps —
the feather style. Type chips, state marks and controls use these; a glyph
that a platform may paint as a coloured emoji never appears in the UI,
because the same mark must look the same on every device.
"""
from __future__ import annotations

_PATHS = {
    # the five item types
    "alert": '<path d="M12 3 2.5 20h19L12 3z"/><path d="M12 10v4.5"/><circle cx="12" cy="17.2" r=".4" fill="currentColor"/>',
    "approval": '<path d="M4.5 12.5 10 18 19.5 6.5"/>',
    "decision": '<rect x="6" y="6" width="12" height="12" transform="rotate(45 12 12)"/>',
    "deadline": '<circle cx="12" cy="13" r="7.5"/><path d="M12 9.5V13l2.5 2"/><path d="M9.5 2.5h5"/>',
    "message": '<rect x="3" y="5.5" width="18" height="13" rx="2"/><path d="m3.5 7 8.5 6.5L20.5 7"/>',
    # state marks
    "check": '<path d="M4.5 12.5 10 18 19.5 6.5"/>',
    "half": '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor" stroke="none"/>',
    "empty": '<circle cx="12" cy="12" r="8"/>',
    # controls
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
    "mic": '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
    "upload": '<path d="M12 16V4m0 0-4 4m4-4 4 4M4 20h16"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "arrow-right": '<path d="M4 12h15m0 0-5-5m5 5-5 5"/>',
    "external": '<path d="M8 8h8v8"/><path d="M8 16 16 8"/>',
    "play": '<path d="M8 5.5v13l11-6.5z"/>',
    "offline": '<path d="M12 3a8 8 0 0 1 8 8"/><path d="M5 21l14-14" stroke-linecap="round"/><circle cx="12" cy="12" r="8.5"/>',
}


def icon(name: str, size: int = 14) -> str:
    """One icon as inline SVG. Inherits the surrounding colour, scales with
    the type, and is invisible to assistive technology — the words beside it
    already say what it means."""
    path = _PATHS.get(name)
    if path is None:
        raise KeyError(f"'{name}' is not in the icon set — add it here, never a glyph")
    return (f'<svg class="icon" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
            f'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            f'stroke-linejoin="round" aria-hidden="true">{path}</svg>')


ICON_NAMES = tuple(_PATHS)
