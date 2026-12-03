"""The bundled phone orb must stay visible regardless of saved desktop layers."""
from __future__ import annotations

import json
from pathlib import Path


def test_mobile_orb_forces_its_visible_layers_on():
    root = Path(__file__).resolve().parents[1]
    page = json.loads((root / "freeda-mobile/expo-freda-mobile/assets/orb/orbPage.json")
                      .read_text(encoding="utf-8"))["html"]

    assert "if (MOBILE_ORB_HIDDEN)" in page
    assert "for (const k of ['ring', 'dots', 'face', 'orbit']) { LAYERS[k].on = true; LAYERS[k].a = 1; }" in page
    assert "LAYERS.orb.on = false; LAYERS.orb.a = 0;" in page
    assert "localStorage.getItem('freeda.layers')" in page
