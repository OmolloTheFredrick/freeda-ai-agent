"""Handler coverage against the 67-skill register — the gap made visible."""
import json

import pytest
from freeda_core.ihsan_personas.runner import PrototypeContext


def context(tmp_path):
    return PrototypeContext.build(tmp_path / "state", None)


def registered_skill_ids(tmp_path):
    ctx = context(tmp_path)
    return set(ctx.engine.handlers.keys())


def all_skill_ids():
    return {s["id"] for s in json.load(open("docs/ihsan/controlbook/skills.json"))}


def test_every_registered_handler_names_a_real_skill(tmp_path):
    # no phantom handlers: everything registered exists in the controlled inventory
    assert registered_skill_ids(tmp_path) <= all_skill_ids()


def test_wave_1_ia_core_is_covered(tmp_path):
    have = registered_skill_ids(tmp_path)
    for skill in ("ia.deal-intake-screening", "ia.concept-note", "ia.market-sector-research",
                  "ia.financial-model", "ia.stress-test-risk-rating", "ia.business-plan-feasibility",
                  "ia.due-diligence", "ia.partner-claims-third-party-review",
                  "ia.investment-memo-review-pack", "ia.portfolio-monitoring"):
        assert skill in have, f"{skill} is wave-1 core and must have a handler"


def test_the_coverage_gap_is_counted_not_hidden(tmp_path):
    # the exact gap as of 2026-12-28: shrink it, don't let it grow silently
    missing = all_skill_ids() - registered_skill_ids(tmp_path)
    assert len(missing) <= 41, (
        f"handler coverage regressed: {sorted(missing)}")
    # and the wave-1 EA handlers stay registered
    have = registered_skill_ids(tmp_path)
    for skill in ("ea.voice-note-to-action", "ea.daily-briefing", "ea.email-triage-replies"):
        assert skill in have
