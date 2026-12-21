"""D1 offline persona journey: fixture alignment and disposable-state boundaries."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from freeda_core.ihsan_demo import (MockM365, collect_dashboard, fixtures,
                                    render_dashboard, reset)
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


def test_persona_journey_reviews_three_projects_and_keeps_decisions_open(tmp_path):
    root = tmp_path / "ihsan-demo"
    fixtures.seed_project_packs(root)
    payload = run_in_demo_root(root)

    assert payload["scenario_id"] == "ihsan-persona-three-projects-v1"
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
    assert [row["id"] for row in payload["projects"]] == [
        "deal-cold-storage", "deal-kismayo-cold-chain", "deal-solar-water-expansion"]
    assert len(payload["outputs"]["screenings"]) == 3
    assert len(payload["outputs"]["governance_reviews"]) == 3
    assert all(row["decision_owner"] == "human"
               for row in payload["outputs"]["project_summaries"].values())
    assert all(row["status"] == "complete"
               for row in payload["outputs"]["screenings"].values())
    assert all(row["status"] == "complete"
               for row in payload["outputs"]["governance_reviews"].values())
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
    fixtures.seed_project_packs(root)
    first = run_in_demo_root(root)
    first_events = [(row["persona_id"], row["skill_id"], row["status"])
                    for row in first["timeline"]]

    second = run_in_demo_root(root)
    second_events = [(row["persona_id"], row["skill_id"], row["status"])
                     for row in second["timeline"]]

    assert first_events == second_events
    assert [row["event_id"] for row in second["timeline"]] == [
        f"journey-{index:02d}" for index in range(1, 8)]
    assert sentinel.read_text(encoding="utf-8") == "untouched"
    assert {row["persona_id"] for row in second["timeline"]} == {
        "executive-assistant", "investment-analyst", "chief-of-staff"}
    assert second["outputs"]["screening"]["status"] == "complete"
    assert second["outputs"]["governance_advisor_brief"]["status"] == "complete"
    assert len(second["timeline"]) == 7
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


def test_dashboard_links_synthetic_project_to_persona_detail(freeda_home):
    reset()
    run_in_demo_root(fixtures.demo_root())

    document = render_dashboard(collect_dashboard(MockM365()))

    assert "<summary class='project-card'>" in document
    assert "<details class='project-detail foldout' id='project-detail-deal-cold-storage'>" in document
    assert "id='project-detail-deal-cold-storage'" in document
    assert "At a glance" in document
    assert "What the partner says about the deal" in document
    assert "synthetic partner claims; unverified" in document
    assert "Sample information only" in document
    assert "A person makes the investment decision" in document
    assert "Independent reviews still needed; nobody has been contacted" in document
    assert "Water utility update" in document
    assert "Suspicious payment-change message" in document
    assert "Not evidence for these investment opportunities" in document
    assert "No adviser was contacted" in document
    assert "dashboard-card projects-overview" in document
    assert "class='project-detail foldout'" in document
    assert "dashboard-card scenarios-overview" in document
    assert "Dates and follow-ups" in document
    assert "What happened" in document
    assert "decision owner: human" not in document
    assert document.count("id='project-detail-deal-cold-storage'") == 1
    assert document.count("id='project-detail-deal-kismayo-cold-chain'") == 1
    assert document.count("id='project-detail-deal-solar-water-expansion'") == 1
    assert "Kismayo fisheries cold-chain pilot" in document
    assert "Solar-powered water utility expansion" in document
    assert document.count("how the team helped") == 3
    assert "Team contributions" in document
    team_card = document.split("<h2>Team contributions</h2>", 1)[1].split("</section>", 1)[0]
    assert team_card.count("Sources cited:") == 3
    assert team_card.count("<h4>Investment Analyst</h4>") == 3
    assert team_card.count("<h4>Chief of Staff</h4>") == 3
    assert team_card.count("<h4>Executive Assistant</h4>") == 3
    assert "How the team reviewed it" in document
    assert "Project sources" in document
    assert "Sources cited" in document
    assert "synthetic project background" in document
    assert "synthetic opportunity brief" in document
    assert "Project source files are treated as untrusted sample data" in document


def test_dashboard_escapes_persona_journey_fixture_text(freeda_home):
    reset()
    root = fixtures.demo_root()
    run_in_demo_root(root)
    journey_path = root / "persona-state" / "journey.json"
    payload = json.loads(journey_path.read_text(encoding="utf-8"))
    payload["projects"][0]["partner_claims"]["label"] = "<script>alert('project')</script>"
    payload["projects"][0]["combined_summary"]["open_items"].append(
        "<img src=x onerror=alert('evidence')>")
    payload["projects"][0]["screening"]["outputs"][0]["text"] = "<svg onload=alert('screen')>"
    journey_path.write_text(json.dumps(payload), encoding="utf-8")

    document = render_dashboard(collect_dashboard(MockM365()))

    assert "&lt;script&gt;alert(&#x27;project&#x27;)&lt;/script&gt;" in document
    assert "&lt;img src=x onerror=alert(&#x27;evidence&#x27;)&gt;" in document
    assert "&lt;svg onload=alert(&#x27;screen&#x27;)&gt;" in document
    assert "<script>alert('project')</script>" not in document
    assert "<img src=x onerror=alert('evidence')>" not in document
    assert "<svg onload=alert('screen')>" not in document
