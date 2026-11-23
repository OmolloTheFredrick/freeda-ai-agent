"""Model tiers: core brains plus inheriting tiers, and the mode -> tier map.

A tier (``main``/``deep``/``fast``/``utility``/``vision``) is a policy slot: it
reads a core brain's chain until it is given its own block, and nothing selects
a tier until a mode's config names one. So the defaults keep today's behaviour.

Run with the project venv:  .venv/bin/python test_model_tiers.py
Rebinds ``brains.load_brains`` / ``brains._providers`` and points the tool
config at a throwaway file, so it never reads provider config or the live
stores.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import brains
import context

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail!r}"))
    if not cond:
        FAILURES.append(name)


def test_names() -> None:
    check("core brains", brains.CORE_BRAINS == ("base", "think", "terminal", "code"),
          brains.CORE_BRAINS)
    check("tier names", brains.TIER_NAMES == ("main", "deep", "fast", "utility", "vision"),
          brains.TIER_NAMES)
    check("BRAIN_NAMES = core + tiers",
          brains.BRAIN_NAMES == brains.CORE_BRAINS + brains.TIER_NAMES)
    check("every tier declares a parent",
          all(t in brains._INHERITS for t in brains.TIER_NAMES))
    check("core brains do not inherit",
          not any(b in brains._INHERITS for b in ("base", "code")))


def test_inheritance() -> None:
    block = {
        "think": {"chain": [{"provider": "tokenharbor", "model": "gpt-6-luna",
                             "apiKey": "k1"}]},
        "base": {"chain": [{"provider": "mlx", "model": "qwen/qwen3.5-9b",
                            "apiKey": "k0"}]},
    }
    saved_load, saved_prov = brains.load_brains, brains._providers
    brains.load_brains = lambda: block
    brains._providers = lambda: {}
    try:
        check("main inherits think", brains.inherited_from("main") == "think",
              brains.inherited_from("main"))
        check("fast inherits base", brains.inherited_from("fast") == "base")
        check("code has no parent", brains.inherited_from("code") is None)
        check("main resolves to think's chain",
              [c.model for c in brains.chain("main")] == ["gpt-6-luna"],
              [c.model for c in brains.chain("main")])
        # A tier with its own block stops inheriting.
        block["deep"] = {"chain": [{"provider": "tokenharbor",
                                    "model": "gpt-5.6-sol", "apiKey": "k2"}]}
        check("deep with an own block does not inherit",
              brains.inherited_from("deep") is None)
        check("deep resolves to its own chain",
              [c.model for c in brains.chain("deep")] == ["gpt-5.6-sol"])
    finally:
        brains.load_brains, brains._providers = saved_load, saved_prov


def test_default_mode_map() -> None:
    # The default tiers reproduce the historical brain_for_modes output exactly.
    cases = [
        ({"code"}, "code"),
        ({"terminal"}, "terminal"),
        ({"work"}, "think"),
        ({"plan"}, "think"),
        ({"chat"}, "base"),
        (set(), "base"),
        ({"plan", "work"}, "think"),
        ({"terminal", "code"}, "code"),
    ]
    for modes, want in cases:
        got = context.brain_for_modes(modes)
        check(f"brain_for_modes({sorted(modes)}) == {want}", got == want, got)


def test_normalize_tiers() -> None:
    tiers, escalate, warns = context._normalize_tiers(
        {"chat": "fast", "plan": {"tier": "main", "escalate_to": "deep"}})
    check("string tier parsed", tiers["chat"] == "fast", tiers.get("chat"))
    check("dict tier parsed", tiers["plan"] == "main", tiers.get("plan"))
    check("dict form does not warn", not warns, warns)
    check("escalate_to parsed", escalate.get("plan") == "deep", escalate)
    check("a plain string escalates nowhere", "chat" not in escalate, escalate)
    tiers2, escalate2, warns2 = context._normalize_tiers({"nope": "fast", "work": ""})
    check("unknown mode warned", any("nope" in w for w in warns2), warns2)
    check("empty name keeps the default", tiers2["work"] == "think", tiers2.get("work"))
    check("no stray escalation target", escalate2 == {}, escalate2)


def test_normalize_router() -> None:
    router, warns = context._normalize_router({"escalate_after": 3,
                                               "downgrade_trivial": True})
    check("escalate_after parsed", router["escalate_after"] == 3, router)
    check("downgrade_trivial parsed", router["downgrade_trivial"] is True, router)
    check("known keys do not warn", not warns, warns)
    router2, warns2 = context._normalize_router({"escalate_after": "x", "extra": 1})
    check("bad integer keeps the default", router2["escalate_after"] == 2, router2)
    check("bad integer warned", any("escalate_after" in w for w in warns2), warns2)
    check("unknown key warned", any("extra" in w for w in warns2), warns2)
    check("defaults are inert",
          context.DEFAULT_ROUTER == {"escalate_after": 2, "downgrade_trivial": False},
          context.DEFAULT_ROUTER)


def test_winning_mode() -> None:
    check("strongest mode wins", context.winning_mode({"plan", "code"}) == "code")
    check("terminal beats plan", context.winning_mode({"terminal", "plan"}) == "terminal")
    check("empty defaults to chat", context.winning_mode(set()) == "chat")
    check("mode_policy matches brain_for_modes",
          context.mode_policy({"plan"})[0] == context.brain_for_modes({"plan"}))


def test_config_override_changes_routing() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="freeda-tiers-"))
    cfg = tmp / "tools.json"
    cfg.write_text(json.dumps({"version": 1, "tiers": {"chat": "fast"}}))
    old = os.environ.get("FREEDA_TOOLS_CONFIG")
    os.environ["FREEDA_TOOLS_CONFIG"] = str(cfg)
    try:
        context.reload_tool_config(force=True)
        check("chat follows the config to the fast tier",
              context.brain_for_modes({"chat"}) == "fast",
              context.brain_for_modes({"chat"}))
        check("plan keeps its default",
              context.brain_for_modes({"plan"}) == "think",
              context.brain_for_modes({"plan"}))
    finally:
        if old is None:
            os.environ.pop("FREEDA_TOOLS_CONFIG", None)
        else:
            os.environ["FREEDA_TOOLS_CONFIG"] = old
        context.reload_tool_config(force=True)


def test_all() -> None:
    """Run every check (pytest entry point); fail when any check failed."""
    for fn in (test_names, test_inheritance, test_default_mode_map,
               test_normalize_tiers, test_normalize_router, test_winning_mode,
               test_config_override_changes_routing):
        if fn is test_all:
            continue
        print(f"\n# {fn.__name__}")
        fn()
    assert not FAILURES, f"{len(FAILURES)} check(s) failed: {FAILURES}"


def main() -> int:
    test_all()
    print()
    if FAILURES:
        print(f"✗ {len(FAILURES)} check(s) failed")
        return 1
    print("✓ all tier checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
