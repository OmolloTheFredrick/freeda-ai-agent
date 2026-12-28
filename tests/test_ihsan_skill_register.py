"""The controlbook skill inventory must cover all 67 persona skills.

Build List + persona docs: 20 IA + 19 EA + 28 CoS = 67. The extraction once
stopped at 53; this test exists so the inventory can never silently shrink
or drift from the register again.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "docs" / "ihsan"
EXPECTED = {"IA": 20, "EA": 19, "CoS": 28}


def load():
    return json.loads((ROOT / "controlbook" / "skills.json").read_text(encoding="utf-8"))


def test_all_67_skills_present():
    data = load()
    assert len(data) == 67
    counts = {"IA": 0, "EA": 0, "CoS": 0}
    for entry in data:
        m = re.match(r"(IA|EA|COS?)-(\d+)", entry["legacy_ref"], re.I)
        assert m, f"unparseable legacy_ref {entry['legacy_ref']}"
        prefix = m.group(1).upper().replace("COS", "CoS")
        counts[prefix] += 1
    assert counts == EXPECTED


def test_every_persona_number_covered():
    data = load()
    have = set()
    for entry in data:
        m = re.match(r"(IA|EA|COS?)-(\d+)", entry["legacy_ref"], re.I)
        prefix = m.group(1).upper().replace("COS", "CoS")
        have.add((prefix, int(m.group(2))))
    for prefix, count in EXPECTED.items():
        for n in range(1, count + 1):
            assert (prefix, n) in have, f"{prefix}-{n} missing from the controlbook"


def test_register_and_controlbook_agree_on_names():
    register = (ROOT / "client-pack" / "SKILL_REGISTER.md").read_text(encoding="utf-8")
    data = load()
    # spot-check: every controlbook name's first words appear in the register
    missing = []
    for entry in data:
        key = entry["name"].split("(")[0].strip()[:30]
        if key.lower() not in register.lower():
            missing.append((entry["legacy_ref"], key))
    assert not missing, f"controlbook names missing from the register: {missing}"


def test_every_skill_has_trigger_steps_outputs_approval():
    for entry in load():
        assert entry["trigger"]["details"], entry["id"]
        assert entry["steps"], entry["id"]
        assert entry["outputs"], entry["id"]
        assert entry["approval"]["notes"], entry["id"]
        assert entry["human_only_actions"], entry["id"]
