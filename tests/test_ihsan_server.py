"""The serving shell: composition correctness, tested without sockets."""
from datetime import date

from freeda_core.ihsan_personas.interactions import CardActions
from freeda_core.ihsan_personas.server import BANNER, build_demo_loop, compose_home, handle_action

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
