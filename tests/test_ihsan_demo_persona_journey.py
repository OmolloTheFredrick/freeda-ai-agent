"""D1 offline persona journey: fixture alignment and disposable-state boundaries."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from freeda_core.ihsan_demo import fixtures
from freeda_core.ihsan_demo.persona_journey import run_in_demo_root
from freeda_core.ihsan_personas.workflow_investment import _deal_facts


def test_analyst_fixture_mapping_keeps_kismayo_and_mogadishu_separate():
    kismayo = _deal_facts(
        "Blue Indian Ocean Fisheries fisheries opportunity in Kismayo for USD 250,000")
    mogadishu = _deal_facts(
        "Mogadishu cold-storage facility fisheries project for USD 1.2 million")

    assert (kismayo["title"], kismayo["geography"], kismayo["partner"],
            kismayo["ask_amount"]) == (
        "Blue Indian Ocean Fisheries cold-chain pilot", "Kismayo",
        "Blue Indian Ocean Fisheries", 250_000)
    assert (mogadishu["title"], mogadishu["geography"], mogadishu["partner"],
            mogadishu["ask_amount"]) == (
        "Mogadishu cold-storage facility", "Mogadishu, Somalia",
        "local cold-chain operator (name withheld)", 1_200_000)


def test_persona_journey_uses_one_mogadishu_fixture_and_keeps_reviews_open(tmp_path):
    root = tmp_path / "ihsan-demo"
    payload = run_in_demo_root(root)

    assert payload["scenario_id"] == "ihsan-persona-mogadishu-cold-storage-v1"
    assert payload["status"] == "incomplete"
    assert payload["project"]["id"] == fixtures.DEAL["id"]
    assert payload["project"]["location"] == "Mogadishu, Somalia"
    assert payload["project"]["ask_usd"] == 1_200_000
    assert payload["project"]["partner_claims"]["label"].startswith(
        "synthetic partner claims")
    assert payload["outputs"]["combined_summary"]["recommendation"] == \
        "Park pending verification"
    assert any(row["persona_id"] == "executive-assistant"
               and row["skill_id"] == "ea.voice-note-to-action"
               for row in payload["timeline"])
    assert all(row["approval_state"] == "not-requested"
               for row in payload["timeline"])
    assert payload["outputs"]["combined_summary"]["pending_external_reviews"]
    assert payload["outputs"]["combined_summary"]["decision_owner"] == "human"
    assert payload["outputs"]["governance_advisor_brief"]["status"] == "complete"
    assert "No advisor has been contacted" in payload["outputs"][
        "governance_advisor_brief"]["outputs"][0]["text"]
    assert payload["outputs"]["combined_summary"]["open_items"]
    assert payload["audit"]["valid"] is True

    screening_text = payload["outputs"]["screening"]["outputs"][0]["text"]
    assert "Mogadishu cold-storage facility" in screening_text
    assert "Blue Indian Ocean Fisheries" not in screening_text
    assert "USD 1,200,000" in screening_text
    assert (root / "persona-state" / "journey.json").is_file()
    assert (root / "persona-state" / "audit" / "ihsan-personas.jsonl").is_file()


def test_persona_journey_is_semantically_repeatable_and_audit_has_no_raw_inputs(tmp_path):
    root = tmp_path / "ihsan-demo"
    outside = tmp_path / "unrelated-state"
    outside.mkdir()
    sentinel = outside / "keep.txt"
    sentinel.write_text("untouched", encoding="utf-8")
    first = run_in_demo_root(root)
    first_events = [(row["persona_id"], row["skill_id"], row["status"])
                    for row in first["timeline"]]

    second = run_in_demo_root(root)
    second_events = [(row["persona_id"], row["skill_id"], row["status"])
                     for row in second["timeline"]]

    assert first_events == second_events
    assert [row["event_id"] for row in second["timeline"]] == [
        "journey-01", "journey-02", "journey-03"]
    assert sentinel.read_text(encoding="utf-8") == "untouched"
    assert {row["persona_id"] for row in second["timeline"]} == {
        "executive-assistant", "investment-analyst", "chief-of-staff"}
    assert second["outputs"]["screening"]["status"] == "complete"
    assert second["outputs"]["governance_advisor_brief"]["status"] == "complete"
    assert len(second["timeline"]) == 3
    audit_text = (root / "persona-state" / "audit" / "ihsan-personas.jsonl").read_text()
    assert "Synthetic CEO voice-note transcript:" not in audit_text
    assert "Proposed structure:" not in audit_text


def test_personas_cli_resets_and_runs_under_freeda_home_without_live_flags(tmp_path):
    env = dict(os.environ)
    env["FREEDA_HOME"] = str(tmp_path / "freeda-home")
    for name in ("FREEDA_IHSAN_DEMO", "FREEDA_IHSAN_DEMO_LIVE",
                 "FREEDA_IHSAN_DEMO_MODEL"):
        env.pop(name, None)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (".", "core", "app", "freeda-cli")))

    result = subprocess.run(
        [sys.executable, "-m", "freeda_core.ihsan_demo", "--personas"],
        cwd=Path(__file__).resolve().parents[1], env=env,
        capture_output=True, text=True, check=True,
    )

    payload = json.loads(result.stdout)
    root = tmp_path / "freeda-home" / "ihsan-demo"
    assert payload["journey"]["status"] == "incomplete"
    assert (root / "inbox.json").is_file()
    assert (root / "persona-state" / "journey.json").is_file()
    assert not (tmp_path / "freeda-home" / "principals").exists()
