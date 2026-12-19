"""The large Freeda AI Orb widget (page). Its JS bridge and the turn logic live in assistant.py.

The stage is a stack of five layers, back to front:
  ring   the circuit rings, sliced into plates that orbit the centre (clockwise / anticlockwise)
  dots   a contained, rotating cloud of particles with a live network between them
  orb    the glass globe (with its platform and orbit lines)
  face   Freeda's silhouette, lit by the state (tint, glows, scan, ripples, node waves)
  orbit  tilted 3D particle belts around Freeda's head, drawn ON TOP of everything,
         with a bright comet head and a long fading tail — same vocabulary as the
         mini face's ORBITS, but scaled to the orb's particle rotation radius.

Clicking the orb fans the modes out radially around it (Chat, Plan, Work, Code,
Research, Review, Voice, Guest); a tap switches the active mode through
``assistant.OrbApi.set_mode`` and the backend highlights it. Turn layers on/off
with the Ring / Dots / Orb / Face / Orbit buttons in the top bar, the keys
R D O F B, or cycle presets with V. Needs freeda-face.png and freeda-rings.png
next to this file.
"""
from __future__ import annotations

from freeda_app.runtime.assistant import OrbApi, set_close_callback  # noqa: F401  (re-exported for freeda.py)
from freeda_app.paths import assets_dir, repo_root

ORB_PAGE = (assets_dir() / "orb_widget.html").read_text(encoding="utf-8")


def _embed_asset(html: str, filename: str, mime: str = "image/png") -> str:
    """Inline a local image as a data URI (WKWebView blocks file:// from html strings)."""
    import base64
    from pathlib import Path

    from freeda_app.paths import asset_path

    path = asset_path(filename) or Path(__file__).with_name(filename)
    try:
        data = base64.b64encode(path.read_bytes()).decode("ascii")
    except OSError:
        print(f"[orb] {filename} not found in assets/ or at the repo root; that layer will stay empty", flush=True)
        return html
    return html.replace(filename, f"data:{mime};base64,{data}")


ORB_PAGE = _embed_asset(ORB_PAGE, "freeda-face.png")
ORB_PAGE = _embed_asset(ORB_PAGE, "freeda-rings.png")
