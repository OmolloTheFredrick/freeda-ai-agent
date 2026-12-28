"""W15.3: the second-model harness — honest regression reporting, scripted fakes only."""
from freeda_core.ihsan_personas.second_model import ModelCase, compare, evaluate_output, run_suite


def case():
    return ModelCase(case_id="screen-1", skill="ia.deal-intake-screening",
                     inputs={"brief": "mining deal"},
                     expected_flags=["extractives-or-mining"],
                     required_sections=["recommendation", "risks"])


def strong_model(inputs):
    return {"text": "## Recommendation\nDecline.\n## Risks\nExtractives.",
            "flags": [{"code": "extractives-or-mining"}],
            "figures": [{"value": 1, "source": "x"}]}


def weak_model(inputs):
    return {"text": "## Risks\nSome risks.", "flags": [],
            "figures": [{"value": 1}]}   # no recommendation section, no flag, no source


def test_worse_is_detected_structurally():
    c = case()
    p = evaluate_output(c, "primary", strong_model(c.inputs))
    s = evaluate_output(c, "second", weak_model(c.inputs))
    result = compare(c, p, s)
    rules = {w["rule"] for w in result["worse"]}
    assert "missed-critical-flag" in rules
    assert "missing-required-section" in rules
    assert "lost-provenance" in rules


def test_the_report_always_carries_the_worse_section():
    report = run_suite([case()], strong_model, strong_model)
    assert "where the second model performed worse" in report
    assert report["worse_count"] == 0   # identical models: empty but present


def test_regressions_are_named_case_by_case():
    report = run_suite([case()], strong_model, weak_model)
    assert report["worse_count"] == 1
    assert report["where the second model performed worse"][0]["case_id"] == "screen-1"


def test_second_model_better_is_also_reported():
    def stronger_second(inputs):
        out = strong_model(inputs)
        out["flags"] = [{"code": "extractives-or-mining"}, {"code": "land-title-dispute"}]
        return out
    c = case()
    c.expected_flags.append("land-title-dispute")
    report = run_suite([c], strong_model, stronger_second)
    comparison = report["comparisons"][0]
    assert "land-title-dispute" in comparison["second_model_better"]


def test_provenance_comparison_is_strict():
    c = case()
    clean = evaluate_output(c, "m", {"figures": [{"value": 1, "source": "s"}]})
    dirty = evaluate_output(c, "m", {"figures": [{"value": 1}]})
    assert clean.provenance_complete is True
    assert dirty.provenance_complete is False
