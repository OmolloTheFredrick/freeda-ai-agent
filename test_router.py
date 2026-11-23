"""Per-turn router: escalation on a failure run, optional trivial downgrade.

By default the router is inert — it returns the mode's own tier, so nothing
changes until a config opts in. These checks flip the config in a throwaway
file, so they never touch the live stores or provider config.

Run with the project venv:  .venv/bin/python test_router.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import context
import router

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail!r}"))
    if not cond:
        FAILURES.append(name)


class _Config:
    """Swap ``FREEDA_TOOLS_CONFIG`` at a throwaway file for the checks."""

    def __init__(self, body: dict) -> None:
        self.body = body

    def __enter__(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="freeda-router-"))
        cfg = tmp / "tools.json"
        cfg.write_text(json.dumps({"version": 1, **self.body}))
        self._old = os.environ.get("FREEDA_TOOLS_CONFIG")
        os.environ["FREEDA_TOOLS_CONFIG"] = str(cfg)
        context.reload_tool_config(force=True)

    def __exit__(self, *exc: object) -> None:
        if self._old is None:
            os.environ.pop("FREEDA_TOOLS_CONFIG", None)
        else:
            os.environ["FREEDA_TOOLS_CONFIG"] = self._old
        context.reload_tool_config(force=True)


def test_defaults_are_inert() -> None:
    # No config: the router is exactly the mode -> tier map, always.
    for modes, want in (({"chat"}, "base"), ({"plan"}, "think"),
                        ({"terminal"}, "terminal"), ({"code"}, "code")):
        for text, fails in (("hi", 0), ("", 0), ("please refactor this module", 0),
                            ("hi", 5), ("write code now", 9)):
            got = router.choose_tier(modes, text=text, prior_failures=fails)
            check(f"{sorted(modes)} text={text!r} fails={fails} -> {want}",
                  got == want, got)


def test_escalation() -> None:
    body = {"tiers": {"chat": {"tier": "fast", "escalate_to": "deep"}},
            "router": {"escalate_after": 2}}
    with _Config(body):
        check("ordinary turn keeps the mode tier",
              router.choose_tier({"chat"}, text="hello", prior_failures=0) == "fast")
        check("one failure does not escalate",
              router.choose_tier({"chat"}, text="hello", prior_failures=1) == "fast")
        check("two failures escalate",
              router.choose_tier({"chat"}, text="hello", prior_failures=2) == "deep")
        check("a longer run stays escalated",
              router.choose_tier({"chat"}, text="hello", prior_failures=7) == "deep")
        check("a mode with no escalate_to never escalates",
              router.choose_tier({"plan"}, text="hello", prior_failures=9) == "think")


def test_escalate_after_knob() -> None:
    body = {"tiers": {"chat": {"tier": "fast", "escalate_to": "deep"}},
            "router": {"escalate_after": 1}}
    with _Config(body):
        check("escalate_after=1 escalates on the first failure",
              router.choose_tier({"chat"}, text="hi", prior_failures=1) == "deep")
        check("escalate_after=1 stays put on a clean run",
              router.choose_tier({"chat"}, text="hi", prior_failures=0) == "fast")


def test_trivial_downgrade() -> None:
    body = {"tiers": {"plan": "think"}, "router": {"downgrade_trivial": True}}
    with _Config(body):
        check("a greeting drops to fast",
              router.choose_tier({"plan"}, text="hi there") == "fast",
              router.choose_tier({"plan"}, text="hi there"))
        check("a bare acknowledgement drops to fast",
              router.choose_tier({"plan"}, text="thanks!") == "fast")
        check("a question keeps the mode tier",
              router.choose_tier({"plan"}, text="what is the plan?") == "think")
        check("a code request keeps the mode tier",
              router.choose_tier({"plan"}, text="refactor this") == "think")
        check("a long prompt keeps the mode tier",
              router.choose_tier({"plan"}, text="hi " + "x" * 60) == "think")


def test_downgrade_off_by_default() -> None:
    with _Config({"tiers": {"plan": "think"}}):
        check("downgrade stays off unless configured",
              router.choose_tier({"plan"}, text="hi") == "think")


def test_trivial_predicate() -> None:
    check("greeting is trivial", router._is_trivial("hey"))
    check("empty is not trivial", not router._is_trivial("   "))
    check("question is not trivial", not router._is_trivial("why?"))
    check("fenced block is not trivial", not router._is_trivial("```py"))
    check("long text is not trivial", not router._is_trivial("x" * 60))
    check("many words are not trivial",
          not router._is_trivial("one two three four five six seven"))


def test_all() -> None:
    """Run every check (pytest entry point); fail when any check failed."""
    for fn in (test_defaults_are_inert, test_escalation, test_escalate_after_knob,
               test_trivial_downgrade, test_downgrade_off_by_default,
               test_trivial_predicate):
        print(f"\n# {fn.__name__}")
        fn()
    assert not FAILURES, f"{len(FAILURES)} check(s) failed: {FAILURES}"


def main() -> int:
    test_all()
    print()
    if FAILURES:
        print(f"✗ {len(FAILURES)} check(s) failed")
        return 1
    print("✓ all router checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
