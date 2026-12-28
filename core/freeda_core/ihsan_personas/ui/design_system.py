"""The design-system contract — the rules every surface inherits, as data.

Build List §3: exact colours, the five status words, menu rules, the top bar
and the page band. These are not guidelines: a fourth function colour must not
be added, yellow is not used anywhere, amber is never a status, red is only
for Critical or late items. Function colours only ever mean which function;
urgency colours only ever mean how urgent. Surfaces render from these
constants and validate against these rules — a page that breaks them fails
its tests, not just a review.
"""
from __future__ import annotations

from dataclasses import dataclass

# -- function colours: which function, never how urgent -----------------------

FUNCTIONS = {
    "investments": {"colour": "#0F6E56", "text": "#FFFFFF", "role": "Investment Analyst"},
    "governance": {"colour": "#EF9F27", "text": "#412402", "role": "Chief of Staff"},
    "my-office": {"colour": "#185FA5", "text": "#FFFFFF", "role": "EA"},
}
PORTAL_NAVY = "#0F1F55"  # board members' own view — not a function colour
HOME_BAND = "soft-grey"   # neutral; the function pages have their colour band
SIDEBAR = "#FFFFFF"

# -- urgency colours: how urgent, never which function -------------------------

URGENCY = {
    "critical": {"colour": "red", "rule": "only for Critical or late items, nothing else"},
    "important": {"colour": "#534AB7", "text": "#3C3489",
                  "rule": "anything that needs the CEO's decision; never used for a function"},
    "routine": {"colour": "#B3B3B3", "text": "#5E5E5E", "rule": "quiet: nothing needed from the CEO"},
}

# type labels: red only for alerts, purple for messages, the rest neutral
TYPE_LABEL_COLOURS = {
    "alert": "red",
    "message": "#534AB7",
    "decision": "neutral",
    "approval": "neutral",
    "deadline": "neutral",
}

# the five status words (mirrors items.py — the single source of truth lives there;
# this table adds the rendering rule for each)
STATUS_RENDERING = {
    "not-started": {"colour": "#B3B3B3", "text": "#5E5E5E"},
    "in-progress": {"colour": "#B3B3B3", "text": "#5E5E5E"},
    "waiting-on": {"colour": "#B3B3B3", "text": "#5E5E5E"},
    "done": {"colour": "#dcf3e6", "text": "#176b45"},
    "late": {"colour": "#fde6e3", "text": "#c0261d"},
}
# the greens and reds above are the mockups' exact tokens (--ok #176b45 on --okl
# #dcf3e6, --red #c0261d on --redl #fde6e3): a status pill is dark text on a
# light ground, never white on saturated colour — and the done green is NOT the
# investments function green, they are different colours in the mockups
# outcome labels show in green like Done — but they are outcomes, not progress
OUTCOME_RENDERING = {"colour": "#dcf3e6", "text": "#176b45"}

# -- the menu contract ----------------------------------------------------------

MENU_SHARED_TOP = ("Dashboard", "Needs you")
MENU_SHARED_BOTTOM = ("Files and documents", "Activity log", "Settings")
MENU_FOOTER = ('Backup approver: committee chair (payments: board chair)', "Help and tour")


@dataclass(frozen=True)
class MenuEntry:
    label: str
    function: str | None  # None for shared entries
    subpages: tuple[str, ...] = ()


def menu_section_title(function: str) -> str:
    """Colour sections carry the role in parentheses, exactly as specced."""
    titles = {
        "investments": "Investments (Investment Analyst)",
        "governance": "Governance and operations (Chief of Staff)",
        "my-office": "My office (EA)",
    }
    return titles[function]


# -- the top bar contract --------------------------------------------------------

TOP_BAR_ELEMENTS = (
    "search-or-ask",   # one box, hint suited to the page
    "speak",           # the only microphone on the platform
    "add-file",        # files can also be dragged onto any page
    "record",          # red dot, in-person meeting from the laptop
    "date-and-place",
    "ceo-initials",
)
# There is no notifications bell: Critical items and board messages are already
# in Needs you and on her phone.
NOTIFICATIONS_BELL = False

# -- the page band contract ------------------------------------------------------

BAND_ELEMENTS = (
    "where-you-are", "title", "one-line-description", "what-is-this", "updated-ago",
)

# -- validation: the rules as executable checks -----------------------------------

FORBIDDEN_COLOUR_USES = {
    "yellow": "yellow is not used anywhere",
    "amber-as-status": "amber is only the Chief of Staff's colour, never a status",
}


def validate_colour_use(*, colour: str, used_for: str) -> list[str]:
    """The colour discipline as a check. ``used_for`` is one of: function,
    status, urgency, type-label, portal, band, sidebar. Violations come back
    as a list; empty means the use is sound."""
    violations: list[str] = []
    if colour.lower() in ("yellow", "#FFFF00", "#FF0"):
        violations.append(FORBIDDEN_COLOUR_USES["yellow"])
    amber = FUNCTIONS["governance"]["colour"]
    if colour == amber and used_for == "status":
        violations.append(FORBIDDEN_COLOUR_USES["amber-as-status"])
    if colour == "red" and used_for == "function":
        violations.append("red is only for Critical or late items, never a function")
    if colour in (URGENCY["important"]["colour"],) and used_for == "function":
        violations.append("purple is never used for a function")
    if used_for == "function" and colour not in tuple(f["colour"] for f in FUNCTIONS.values()):
        violations.append("a fourth function colour must not be added")
    return violations


def validate_type_label_colour(label: str, colour: str) -> list[str]:
    """Red only for alerts, purple for messages, everything else neutral."""
    want = TYPE_LABEL_COLOURS.get(label)
    if want is None:
        return [f"unknown type label {label}"]
    if want == "neutral":
        return [] if colour in ("neutral", URGENCY["routine"]["colour"]) else [
            f"{label} labels are neutral, not {colour}"]
    return [] if colour == want else [f"{label} labels must be {want}"]


def validate_top_bar(elements: list[str]) -> list[str]:
    """Every element present, nothing added — and never a notifications bell."""
    violations = []
    missing = [e for e in TOP_BAR_ELEMENTS if e not in elements]
    if missing:
        violations.append("top bar missing: " + ", ".join(missing))
    if "notifications-bell" in elements:
        violations.append("there is no notifications bell — Critical items and board "
                          "messages are already in Needs you and on her phone")
    extra = [e for e in elements if e not in TOP_BAR_ELEMENTS and e != "notifications-bell"]
    if extra:
        violations.append("unexpected top-bar elements: " + ", ".join(extra))
    return violations


def validate_band(elements: list[str]) -> list[str]:
    missing = [e for e in BAND_ELEMENTS if e not in elements]
    return ["page band missing: " + ", ".join(missing)] if missing else []
