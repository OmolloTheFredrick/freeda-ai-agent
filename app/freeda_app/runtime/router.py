"""Per-turn router: which model tier serves *this* turn.

Separates *capability* (``context.MODE_*`` — which tools a mode may use) from
*routing* (which model serves the turn). By default it returns exactly what the
mode's own tier says, so nothing changes until a config opts in:

  * **escalation** — a mode whose ``tiers`` entry names ``escalate_to`` reaches
    that stronger tier once a run of consecutive turns have ended with a failed
    tool call.
  * **downgrade** — when ``router.downgrade_trivial`` is on, a plainly trivial
    prompt (a greeting or acknowledgement) is sent to the ``fast`` tier.

Both are config-only, in ``freeda_tools.json`` (or ``~/.freeda/tools.json``):

    "tiers":  {"chat": {"tier": "fast", "escalate_to": "deep"}}
    "router": {"escalate_after": 2, "downgrade_trivial": true}

The tier names resolve through ``brains.py``; a tier inherits a core chain until
it is given its own block (``freeda brain deep tokenharbor gpt-6-luna``).
"""
from __future__ import annotations

from typing import Any

from freeda_app.runtime import context as ctx

# A short, bare prompt with none of these markers is "trivial": a greeting or
# acknowledgement that needs no reasoning. Only consulted when the downgrade
# knob is on, and deliberately conservative so a real request never drops.
TRIVIAL_MAX_CHARS = 48
TRIVIAL_MAX_WORDS = 6
_NON_TRIVIAL_MARKERS = (
    "?", "```", "code", "why", "how", "explain", "error", "fix", "write",
    "add", "remove", "build", "run", "test", "debug", "refactor", "review",
    "plan", "search", "find", "read", "open", "deploy", "install", "update",
)


def _is_trivial(text: str) -> bool:
    """Whether ``text`` is a plainly trivial prompt (greeting/ack)."""
    stripped = (text or "").strip()
    if not stripped or len(stripped) > TRIVIAL_MAX_CHARS:
        return False
    if len(stripped.split()) > TRIVIAL_MAX_WORDS:
        return False
    low = stripped.lower()
    return not any(marker in low for marker in _NON_TRIVIAL_MARKERS)


def choose_tier(modes: set[str], text: str = "", prior_failures: int = 0) -> str:
    """The tier that should serve this turn.

    ``prior_failures`` is the number of consecutive recent turns that ended with
    a failed tool call. Returns the mode's tier unless the mode declares an
    ``escalate_to`` and the run has reached ``router.escalate_after``; a trivial
    prompt drops to ``fast`` only when ``router.downgrade_trivial`` is on.

    Never raises for routing reasons: an unknown mode falls through to the
    historical mapping in ``context.mode_policy``.
    """
    tier, escalate_to = ctx.mode_policy(modes)
    router: dict[str, Any] = ctx.ROUTER
    after = int(router.get("escalate_after") or 2)
    if escalate_to and prior_failures >= after:
        return escalate_to
    if router.get("downgrade_trivial") and _is_trivial(text):
        return "fast"
    return tier
