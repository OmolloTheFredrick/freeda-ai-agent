"""The TV orb ships its TV-only render budget in the generated WebView page."""
from pathlib import Path


def test_tv_orb_page_uses_reduced_render_budget_without_changing_phone_profile():
    root = Path(__file__).resolve().parents[1]
    generated = (root / "freeda-tv/src/launcher/orb/orbPage.generated.ts").read_text(
        encoding="utf-8"
    )
    source = (root / "app" / "freeda_app" / "assets" / "orb_widget.html").read_text(encoding="utf-8")
    builder = (root / "freeda-tv/scripts/build-orb-page.mjs").read_text(encoding="utf-8")

    assert "window.__freedaMobile = true; window.__freedaTV = true;" in builder
    assert "window.__freedaTV = true" in generated
    assert "const TV_ORB_PERF = !!window.__freedaTV;" in generated
    assert "TV_ORB_PERF ? 0.8 : 1" in generated
    assert "TV_ORB_PERF ? 300 : 420" in generated
    assert "TV_ORB_PERF ? 96 : 140" in generated
    assert "TV_ORB_PERF ? 32 : 56" in generated
    assert "TV_ORB_PERF ? 8 : 12" in generated
    assert "TV_ORB_PERF ? 10 : 16" in generated
    assert "TV_ORB_PERF ? 3 : WEB_LINKS" in generated
    assert "TV_ORB_PERF ? 1000 / 24 : 0" in generated

    # The shared phone/desktop widget keeps the same default profile; only the
    # generated TV page opts into the reduced budget.
    assert "const MAX_DPR = MOBILE_ORB_HIDDEN ? (TV_ORB_PERF ? 0.8 : 1) : 2;" in source
    assert "const FRAME_INTERVAL = TV_ORB_PERF ? 1000 / 24 : 0;" in source
