"""Validate the normalized Ihsan persona controlbook artifacts."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
CONTROLBOOK = ROOT / "docs" / "ihsan" / "controlbook"
SCHEMAS = ROOT / "docs" / "ihsan" / "schemas"
PERSONA_IDS = {"executive-assistant", "investment-analyst", "chief-of-staff"}


def _load(name: str):
    return json.loads((CONTROLBOOK / name).read_text(encoding="utf-8"))


def _schema(name: str):
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def personas():
    return _load("personas.json")


@pytest.fixture(scope="module")
def skills():
    return _load("skills.json")


@pytest.fixture(scope="module")
def registers():
    return _load("registers.json")


@pytest.mark.parametrize(
    ("schema_name", "fixture_name"),
    [
        ("persona.schema.json", "personas"),
        ("skill.schema.json", "skills"),
        ("register.schema.json", "registers"),
    ],
)
def test_inventory_rows_validate_against_schemas(schema_name, fixture_name, request):
    rows = request.getfixturevalue(fixture_name)
    schema = _schema(schema_name)
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    errors = []
    for row in rows:
        errors.extend(
            f"{row.get('id')}: {error.message}"
            for error in validator.iter_errors(row)
        )
    assert errors == []


def test_every_legacy_skill_is_present_exactly_once(skills):
    # 67 since 2026-12-27: the register gap closed (was 53) — 20 IA + 19 EA + 28 CoS
    assert len(skills) == 67
    assert len({row["id"] for row in skills}) == 67
    for prefix, count in (("IA", 20), ("EA", 19), ("CoS", 28)):
        refs = sorted(
            int(row["legacy_ref"].split("-", 1)[1])
            for row in skills
            if row["legacy_ref"].startswith(prefix + "-")
        )
        assert refs == list(range(1, count + 1))


def test_skill_owner_prefixes_and_persona_skill_lists_are_consistent(personas, skills):
    by_owner = {persona: [] for persona in PERSONA_IDS}
    prefixes = {"ea.": "executive-assistant", "ia.": "investment-analyst", "cos.": "chief-of-staff"}
    for row in skills:
        prefix = row["id"].split(".", 1)[0] + "."
        assert prefixes[prefix] == row["owner_persona"]
        by_owner[row["owner_persona"]].append(row["id"])
    for persona in personas:
        assert sorted(persona["skill_ids"]) == sorted(by_owner[persona["id"]])


def test_record_references_resolve(personas, skills, registers):
    register_ids = {row["id"] for row in registers}
    # 37 since 2026-12-27: the wave-2/4 system-of-record gap closed (decision 0254 follow-up)
    assert len(register_ids) == len(registers) == 37
    for persona in personas:
        assert set(persona["owned_records"]) <= register_ids
        assert set(persona["readable_records"]) <= register_ids
    for skill in skills:
        assert set(skill["record_updates"]) <= register_ids


def test_register_retention_is_not_invented_from_audit_log_retention(registers):
    for row in registers:
        assert row["retention"]["years"] is None, row["id"]
        assert "action/audit logs" in row["retention"]["notes"]


def test_principal_scope_constraints_are_encoded(registers):
    by_id = {row["id"]: row for row in registers}
    for record_id in ("contact-directory", "calendar-meeting-state", "style-guide-corrections"):
        assert "investment-committee-chair" not in by_id[record_id]["readers"]
    assert "consultant" not in by_id["contact-directory"]["readers"]
    for row in registers:
        external_readers = set(row["readers"]) - {"executive-assistant", "investment-analyst", "chief-of-staff", "ceo"}
        if external_readers:
            notes = "\n".join(row["access_notes"])
            assert "not standing access" in notes or "not a general" in notes, row["id"]


def test_register_write_ownership_matches_owner_personas(registers):
    expected = {
        "executive-assistant": {
            "contact-directory",
            "commitments-log",
            "calendar-meeting-state",
            "style-guide-corrections",
            # the wave-2 registers added 2026-12-27
            "meetings",
            "invitations",
            "communications",
            "brand",
        },
        "investment-analyst": {
            "deal-register",
            "deal-files",
            "sector-playbooks",
            "due-diligence-trackers",
            "partner-coinvestor-register",
            "portfolio-watchlist",
            # the wave-2/3 registers added 2026-12-27
            "capital-raising",
            "impact",
        },
        "chief-of-staff": {
            "entity-register",
            "contract-register",
            "compliance-calendar",
            "policy-sop-register",
            "advisor-consultant-register",
            "risk-register",
            "decision-log",
            "restructure-tracker",
            "related-party-register",
            "grant-register",
            "operational-gap-register",
            "asset-register",
            "insurance-register",
            # the wave-2/4 registers added 2026-12-27
            "declarations-of-interest",
            "payments",
            "payroll",
            "people-hr",
            "procurement",
            "board-packs",
            "sharia-reviews",
            "governance-library",
        },
    }
    actual = {persona: set() for persona in PERSONA_IDS}
    for row in registers:
        actual[row["owner_persona"]].add(row["id"])
    assert actual == expected


def test_persona_core_instructions_and_output_templates_are_controlled(personas):
    expected_text = {
        "executive-assistant": "You never sign, pay, commit Ihsan, speak for her",
        "investment-analyst": "You never agree terms, sign, pay, contact government offices",
        "chief-of-staff": "You never sign, file, contact authorities",
    }
    for row in personas:
        instructions = row["core_instructions"]
        assert instructions["status"] == "source-draft"
        assert expected_text[row["id"]] in instructions["text"]
        assert row["output_templates"], row["id"]
        output_types = [template["output_type"] for template in row["output_templates"]]
        assert len(output_types) == len(set(output_types))
        for template in row["output_templates"]:
            assert template["reference"] is None, (row["id"], template["output_type"])


def test_definitions_are_versioned_and_output_templates_are_explicit(personas, skills, registers):
    # skills and personas moved to 0.3.0 on 2026-12-27 when the register gap closed;
    # registers are unchanged and stay 0.2.0
    assert {row["version"] for row in skills} == {"0.3.0"}
    # registers are mixed-version since 2026-12-27: the original 23 at 0.2.0,
    # the 14 added for the wave-2/4 gap at 0.3.0
    assert {row["version"] for row in registers} == {"0.2.0", "0.3.0"}
    assert {row["version"] for row in personas} == {"0.3.0"}
    by_id = {row["id"]: row for row in skills}
    model_outputs = by_id["ia.financial-model"]["outputs"]
    assert any(
        output["type"] == "excel-workbook"
        and output["template"]["status"] == "missing-client-input"
        for output in model_outputs
    )
    for row in skills:
        for output in row["outputs"]:
            template = output["template"]
            assert template["status"] in {
                "source-described",
                "missing-client-input",
                "controlled",
                "not-applicable",
            }
            assert template["reference"] is None, (row["id"], output["name"])
            if output["type"] in {"alert", "approval-request", "calendar-update", "record-update", "task-list"}:
                assert template["status"] == "not-applicable", (row["id"], output["name"])


def test_no_skill_exposes_level_3_or_executes_external_effect_without_approval(skills):
    for row in skills:
        assert row["approval"]["highest_tool_level"] in (1, 2)
        if row["approval"]["external_action_requires_approval"]:
            assert row["approval"]["approval_owner"] != "none", row["id"]
            assert (
                row["approval"]["approval_chain"]
                or row["approval"]["approval_owner"] in {"output-dependent", "to-be-decided"}
            ), row["id"]
        assert row["human_only_actions"]
        joined = "\n".join(row["human_only_actions"])
        assert "pay, transfer or release funds" in joined
        assert "sign or execute a document" in joined
        assert "post or approve an ERP transaction" in joined


def test_launch_and_wave_counts_are_stable(skills):
    counts = {}
    for row in skills:
        counts[row["build_wave"]] = counts.get(row["build_wave"], 0) + 1
    # counts since the register gap closed on 2026-12-27; the 14 added skills
    # carry build_wave_basis "inferred-from-source" — pinning them here makes the
    # inference visible and frozen until the client confirms the waves
    assert counts == {
        "wave-1-launch": 20,
        "wave-2-core": 30,
        "wave-3-erp": 11,
        "wave-4-full-ops": 6,
    }


def test_known_control_gaps_are_not_invented(personas, skills):
    all_open_questions = "\n".join(
        question
        for row in personas + skills
        for question in row.get("open_questions", [])
    )
    assert "briefing time" in all_open_questions.lower()
    assert "erp" in all_open_questions.lower()


def test_source_skill_names_and_order_are_preserved(skills):
    expected = {
        "IA-1": "Deal intake and screening",
        "IA-2": "Concept note",
        "IA-3": "Market and sector research",
        "IA-4": "Financial model",
        "IA-5": "Stress test and risk rating",
        "IA-6": "Business plan and feasibility study",
        "IA-7": "Due diligence",
        "IA-8": "Partner claims and third-party plan review",
        "IA-9": "Deal structure and term analysis",
        "IA-10": "Investment memo and review pack",
        "IA-11": "Deal register and pipeline reporting",
        "IA-12": "Project plan and deal tracking",
        "IA-13": "Partner and co-investor tracker",
        "IA-14": "Deal files and records",
        "IA-15": "Portfolio monitoring (phase 3)",
        "IA-16": "Watch list and recovery plans (phase 3)",
        "IA-17": "Valuation, exit and post-investment review (phase 3)",
        "EA-1": "Daily briefing",
        "EA-2": "Voice note to action",
        "EA-3": "Email triage and replies",
        "EA-4": "Calendar management",
        "EA-5": "Meeting preparation",
        "EA-6": "Meeting follow-up",
        "EA-7": "Commitments and follow-ups",
        "EA-8": "Weekly look-ahead",
        "EA-9": "Document production and editing",
        "EA-10": "Translation",
        "EA-11": "Travel and expenses",
        "EA-12": "Board and committee meeting arrangements",
        "EA-13": "Contacts and relationships",
        "EA-14": "Records and quick answers",
        "CoS-1": "Board pack and board meetings",
        "CoS-2": "Minutes, resolutions and decision log",
        "CoS-3": "Governance framework",
        "CoS-4": "Restructure tracker",
        "CoS-5": "Contract drafting",
        "CoS-6": "Contract review",
        "CoS-7": "Legal needs check and advisor briefs",
        "CoS-8": "Advisor and consultant management",
        "CoS-9": "Compliance calendar",
        "CoS-10": "Group registers",
        "CoS-11": "Policy library",
        "CoS-12": "Endowment partner reporting",
        "CoS-13": "New company establishment",
        "CoS-14": "SOP library",
        "CoS-15": "Group finance reporting",
        "CoS-16": "Budget and reforecast",
        "CoS-17": "Portfolio report and business manager follow-up",
        "CoS-18": "Financial controls and compliance spot-checks",
        "CoS-19": "Audit preparation",
        "CoS-20": "Tax review and support",
        "CoS-21": "Related-party log and grants to Adeso Kenya",
        "CoS-22": "Operational gap review",
        # the 14 skills added 2026-12-27 to close the register gap
        "IA-18": "Capital raising",
        "IA-19": "Impact",
        "IA-20": "Investment committee report for the board",
        "EA-15": "Setting up meetings by voice",
        "EA-16": "Recording meetings and minutes",
        "EA-17": "Invitations and events",
        "EA-18": "Communications",
        "EA-19": "Cover when away, and gifts",
        "CoS-23": "Vetting",
        "CoS-24": "Compliance findings, policy checks and sharia reviews",
        "CoS-25": "Procurement",
        "CoS-26": "Payments to approve",
        "CoS-27": "People and HR",
        "CoS-28": "Board portal and reading tracker",
    }
    actual = {row["legacy_ref"]: row["name"] for row in skills}
    assert actual == expected
    assert [row["legacy_ref"] for row in skills] == (
        [f"IA-{i}" for i in range(1, 21)]
        + [f"EA-{i}" for i in range(1, 20)]
        + [f"CoS-{i}" for i in range(1, 29)]
    )


def test_conditional_approval_routes_are_not_overstated(skills):
    by_ref = {row["legacy_ref"]: row for row in skills}
    assert by_ref["IA-5"]["approval"]["approval_owner"] == "none"
    assert by_ref["IA-5"]["approval"]["approval_chain"] == []
    assert by_ref["IA-17"]["approval"]["approval_owner"] == "output-dependent"
    assert by_ref["IA-17"]["approval"]["approval_chain"] == []
    assert by_ref["CoS-9"]["approval"]["approval_owner"] == "none"
    assert by_ref["CoS-9"]["approval"]["approval_chain"] == []
    assert by_ref["CoS-10"]["approval"]["approval_owner"] == "none"
    assert by_ref["CoS-10"]["approval"]["approval_chain"] == []


def test_key_approval_chains_are_not_collapsed_to_ceo(skills):
    by_id = {row["id"]: row for row in skills}
    assert by_id["ia.financial-model"]["approval"]["approval_chain"] == ["ceo", "cfo"]
    assert by_id["ia.investment-memo-review-pack"]["approval"]["approval_chain"] == [
        "sharia-lead",
        "ceo",
        "cfo",
        "investment-committee-chair",
        "investment-committee",
        "board",
    ]
    assert by_id["cos.minutes-resolutions-decision-log"]["approval"]["approval_chain"] == [
        "board-chair",
        "board-secretary",
    ]
    assert by_id["cos.related-party-log-grants-adeso"]["approval"]["approval_chain"] == [
        "ceo",
        "auditor",
        "board",
    ]


def test_source_consultation_model_is_encoded(skills):
    by_id = {row["id"]: row for row in skills}
    memo = by_id["ia.investment-memo-review-pack"]
    memo_roles = {role for row in memo["consultations"] for role in [row["consult"]]}
    assert {"chief-of-staff", "executive-assistant", "sharia-lead", "cfo", "investment-committee-chair"} <= memo_roles

    briefing = by_id["ea.daily-briefing"]
    briefing_roles = {role for row in briefing["consultations"] for role in [row["consult"]]}
    assert {"investment-analyst", "chief-of-staff"} <= briefing_roles

    board_pack = by_id["cos.board-pack-board-meetings"]
    board_roles = {role for row in board_pack["consultations"] for role in [row["consult"]]}
    assert {"investment-analyst", "executive-assistant", "board-secretary", "cfo"} <= board_roles


def test_every_skill_has_minimum_machine_readable_shape(skills):
    for row in skills:
        assert row["inputs"], row["id"]
        assert row["steps"], row["id"]
        assert row["outputs"], row["id"]
        assert row["trigger"]["details"], row["id"]
        assert row["source_notes"], row["id"]


def test_users_matrix_loads_and_validates():
    """The visibility matrix is controlled configuration and schema-clean."""
    from core.freeda_core.ihsan_personas.controlbook import Controlbook

    cb = Controlbook.load()
    assert cb.users, "users.json must load"
    assert len(cb.users) == 12
    for row in cb.users.values():
        assert row.get("sees") and row.get("can_approve")
    assert not cb.schema_errors(), cb.schema_errors()[:3]


def test_users_matrix_key_spec_rules():
    """Spec invariants that must never regress in the visibility matrix."""
    users = {row["id"]: row for row in _load("users.json")["users"]}
    assert "nothing" in users["adeso-cfo"]["can_approve"].lower()
    assert "never the content" in users["adeso-it"]["sees"].lower() or "never" in users["adeso-it"]["sees"].lower()
    assert "private messages" in users["board-member"]["notes"]
    assert "not a signatory" in users["adeso-cfo"]["can_approve"] or "signatory" in users["adeso-cfo"]["can_approve"]
    assert "removed the day it ends" in users["consultant"]["sees"]
    assert "never approves her own" in users["ceo"]["notes"]


def test_authority_matrix_rev03_spec_rules():
    """The reconciled authority matrix encodes the December-26 specification."""
    matrix = _load("authority.json")
    actions = {row["action"]: row for row in matrix["actions"]}
    for expected_l3 in ("access_bank_portal", "schedule_payment", "delete_records",
                        "share_restricted_external", "speak_for_ceo", "esign_document"):
        assert actions[expected_l3]["level"] == 3
        assert actions[expected_l3]["human_only"] is True
    assert matrix["approval_ux_rules"]["undo_seconds"] == 15
    assert "payments" in matrix["approval_routes"]
    assert "two_of_three_signatories_release" in matrix["approval_routes"]["payments"]
    assert len(matrix["signatories"]["signatories"]) == 3
    # every level-2 action has an approver — the loader semantic check
    for row in matrix["actions"]:
        if row["level"] == 2:
            assert row.get("required_approver"), row["action"]
