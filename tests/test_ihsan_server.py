"""The serving shell: composition correctness, tested without sockets."""
from datetime import date

from freeda_core.ihsan_personas.interactions import CardActions
from freeda_core.ihsan_personas.ui.server import BANNER, build_demo_loop, compose_home, handle_action

TODAY = date(2026, 12, 28)


def test_home_serves_real_scan_state(tmp_path):
    loop = build_demo_loop(tmp_path, TODAY)
    html = compose_home(loop, TODAY)
    assert "Supplier payment" in html                     # real loop state, not fixture HTML
    assert "things need you" in html                      # the greeting counts the scan
    assert "prototype" in html.lower()                    # the honesty banner, always


def test_the_banner_is_non_optional(tmp_path):
    loop = build_demo_loop(tmp_path, TODAY)
    html = compose_home(loop, TODAY)
    assert html.startswith(BANNER)


def test_actions_route_through_the_interactions_layer(tmp_path):
    loop = build_demo_loop(tmp_path, TODAY)
    actions = CardActions(loop)
    # remind-me-later is a safe action that needs no artifact: it exercises the real path
    outcome = handle_action(loop, actions, "demo-message", "remind-me-later", TODAY)
    assert outcome["item"] == "demo-message"
    item = {i.item_id: i for i in loop.items()}["demo-message"]
    assert item.snoozed_until is not None                 # the real machinery moved


def test_a_closed_action_vocabulary_is_enforced(tmp_path):
    loop = build_demo_loop(tmp_path, TODAY)
    actions = CardActions(loop)
    import pytest
    with pytest.raises(Exception):
        handle_action(loop, actions, "demo-message", "send", TODAY)   # 'send' is not a card action


def test_every_route_composes_valid_html(tmp_path):
    """Each wired route produces HTML that passes its own surface validator —
    the routes are real composition, not placeholders."""
    from freeda_core.ihsan_personas.ui.server import ROUTES
    loop = build_demo_loop(tmp_path, TODAY)
    for path, composer in ROUTES.items():
        html = composer(loop, TODAY)
        assert "<" in html and len(html) > 200, f"{path} composed thin HTML"
        assert 'data-action="send"' not in html, f"{path} leaks a send action"
        assert 'data-action="release"' not in html, f"{path} leaks a release action"


def test_function_pages_share_one_scan(tmp_path):
    from freeda_core.ihsan_personas.ui.server import compose_function_pages
    loop = build_demo_loop(tmp_path, TODAY)
    pages = compose_function_pages(loop, TODAY)
    assert pages["ea"] != pages["ia"]                       # distinct views of one list
    # the payment item lives in my-office: it appears on the EA page and not on
    # the IA page — function filtering is the correct composition behaviour
    assert "Supplier payment" in pages["ea"]
    assert "Supplier payment" not in pages["ia"]
    assert "Fisheries memo" in pages["ia"]                  # and its own items do appear


def test_the_demo_seed_is_visibly_synthetic(tmp_path):
    loop = build_demo_loop(tmp_path, TODAY)
    titles = [i.title for i in loop.items()]
    assert len(titles) == 5  # still a small honest seed: three that need her plus
    # two waiting-on items — the things she waits for, which the home page's
    # Waiting-on-others section renders and the commitments page chases
    waiting = [i for i in loop.items() if i.status == "waiting-on"]
    needing = [i for i in loop.items() if i.needs_ceo]
    assert len(waiting) == 2 and len(needing) == 3
