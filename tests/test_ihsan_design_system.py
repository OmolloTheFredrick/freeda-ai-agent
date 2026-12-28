"""The design-system contract: colours mean one thing each, the menu and the
top bar follow the spec exactly."""
from freeda_core.ihsan_personas.ui.design_system import (
    FUNCTIONS, MENU_SHARED_BOTTOM, MENU_SHARED_TOP, TOP_BAR_ELEMENTS,
    menu_section_title, validate_band, validate_colour_use,
    validate_top_bar, validate_type_label_colour,
)


def test_exact_function_colours():
    assert FUNCTIONS["investments"]["colour"] == "#0F6E56"
    assert FUNCTIONS["governance"]["colour"] == "#EF9F27"
    assert FUNCTIONS["governance"]["text"] == "#412402"
    assert FUNCTIONS["my-office"]["colour"] == "#185FA5"


def test_no_fourth_function_colour():
    violations = validate_colour_use(colour="#FF6600", used_for="function")
    assert any("fourth" in v for v in violations)
    for f in FUNCTIONS.values():
        assert validate_colour_use(colour=f["colour"], used_for="function") == []


def test_yellow_is_not_used_anywhere():
    for use in ("function", "status", "urgency", "type-label", "band"):
        assert validate_colour_use(colour="yellow", used_for=use) != []


def test_amber_is_never_a_status():
    amber = FUNCTIONS["governance"]["colour"]
    assert validate_colour_use(colour=amber, used_for="status") != []
    assert validate_colour_use(colour=amber, used_for="function") == []


def test_red_only_for_critical_or_late():
    assert validate_colour_use(colour="red", used_for="function") != []
    assert validate_colour_use(colour="red", used_for="urgency") == []


def test_purple_never_a_function():
    assert validate_colour_use(colour="#534AB7", used_for="function") != []


def test_type_label_colours():
    assert validate_type_label_colour("alert", "red") == []
    assert validate_type_label_colour("alert", "neutral") != []
    assert validate_type_label_colour("message", "#534AB7") == []
    assert validate_type_label_colour("decision", "neutral") == []
    assert validate_type_label_colour("decision", "red") != []


def test_menu_contract():
    assert MENU_SHARED_TOP == ("Dashboard", "Needs you")
    assert "Activity log" in MENU_SHARED_BOTTOM and "Settings" in MENU_SHARED_BOTTOM
    assert menu_section_title("investments") == "Investments (Investment Analyst)"
    assert menu_section_title("governance") == "Governance and operations (Chief of Staff)"
    assert menu_section_title("my-office") == "My office (EA)"


def test_the_top_bar_has_no_notifications_bell():
    elements = list(TOP_BAR_ELEMENTS)
    assert validate_top_bar(elements) == []
    assert validate_top_bar(elements + ["notifications-bell"]) != []
    assert validate_top_bar(["speak"]) != []  # missing most elements


def test_the_band_contract():
    full = ["where-you-are", "title", "one-line-description", "what-is-this", "updated-ago"]
    assert validate_band(full) == []
    assert validate_band(["title"]) != []


def test_done_green_is_the_mockups_exact_token():
    # verified against the mockup :root blocks (IA/CoS/EA all agree):
    # --ok #176b45 on --okl #dcf3e6 — dark green text on a light green ground,
    # never the CSS keyword 'green' and never white on saturated colour
    from freeda_core.ihsan_personas.ui.design_system import OUTCOME_RENDERING, STATUS_RENDERING
    assert STATUS_RENDERING["done"] == {"colour": "#dcf3e6", "text": "#176b45"}
    assert OUTCOME_RENDERING == {"colour": "#dcf3e6", "text": "#176b45"}
    # and the done green is not the investments function green — they differ in the mockups
    assert STATUS_RENDERING["done"]["text"] != "#1e7a4d"


def test_the_live_css_wears_the_status_green_for_done_states():
    css = open("core/freeda_core/ihsan_personas/ui/static/ihsan.css").read()
    assert ".step-done .step-marker { background: #176b45; }" in css
    assert ".step-done .step-name { color: #176b45; }" in css
    # the function green stays where it belongs — investments-function contexts only
    assert ".step-done .step-marker { background: #1e7a4d; }" not in css
