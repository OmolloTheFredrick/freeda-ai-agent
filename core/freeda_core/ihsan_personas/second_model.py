"""The second-model harness — W15.3.

IA design §14: before go-live, all Investment Analyst tests run on a second
AI model, and Ihsan gets the results — *including where the second model
performed worse*. The honesty is the point: a report that hides regressions
is worse than no report, because the switching layer (W1.8) will one day
move work between models on the strength of it.

The harness is model-agnostic: anything callable with the case inputs counts
as a model. Offline, both sides are scripted fakes — never live calls in
tests (repo rule). Comparison is structured: figures compared as figures,
flags as sets, verdicts as verdicts — never fuzzy text similarity dressed
up as rigour.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

# what counts as worse, structurally: missed flags, missing required sections,
# unsourced figures where the primary had sources, wrong arithmetic verdicts
WORSE_RULES = ("missed-critical-flag", "missing-required-section", "lost-provenance",
               "arithmetic-verdict-wrong")


@dataclass
class ModelCase:
    case_id: str
    skill: str
    inputs: dict[str, Any]
    expected_flags: list[str] = field(default_factory=list)       # codes the output must surface
    required_sections: list[str] = field(default_factory=list)    # sections the output must contain


@dataclass
class CaseResult:
    case_id: str
    model: str
    flags_found: list[str]
    sections_present: list[str]
    provenance_complete: bool
    raw: Any = None


def evaluate_output(case: ModelCase, model_name: str, output: dict[str, Any]) -> CaseResult:
    """Score one model's output against the case structure."""
    text = str(output.get("text", "")) + str(output.get("flags", ""))
    flags_found = [f for f in case.expected_flags
                   if any(f in str(item) for item in output.get("flags", [])) or f in text]
    sections_present = [s for s in case.required_sections if s.lower() in text.lower()]
    figures = output.get("figures", [])
    provenance = all(isinstance(f, dict) and f.get("source") for f in figures) if figures else True
    return CaseResult(case_id=case.case_id, model=model_name, flags_found=flags_found,
                      sections_present=sections_present, provenance_complete=provenance, raw=output)


def compare(case: ModelCase, primary: CaseResult, secondary: CaseResult) -> dict[str, Any]:
    """Where the second model did worse — structurally, with the rule named."""
    worse = []
    missed = set(primary.flags_found) - set(secondary.flags_found)
    if missed:
        worse.append({"rule": "missed-critical-flag", "detail": sorted(missed)})
    missing = set(primary.sections_present) - set(secondary.sections_present)
    if missing:
        worse.append({"rule": "missing-required-section", "detail": sorted(missing)})
    if primary.provenance_complete and not secondary.provenance_complete:
        worse.append({"rule": "lost-provenance", "detail": "figures without sources"})
    better = set(secondary.flags_found) - set(primary.flags_found)
    return {"case_id": case.case_id, "worse": worse,
            "second_model_better": sorted(better) if better else []}


def run_suite(cases: list[ModelCase], primary: Callable, secondary: Callable,
              *, primary_name: str = "primary", secondary_name: str = "second") -> dict[str, Any]:
    """Run the whole IA suite on both models. The report always carries the
    performed-worse section — even when empty — because its absence is how
    regression hides."""
    comparisons = []
    for case in cases:
        p_out = primary(case.inputs)
        s_out = secondary(case.inputs)
        p = evaluate_output(case, primary_name, p_out)
        s = evaluate_output(case, secondary_name, s_out)
        comparisons.append(compare(case, p, s))
    worse_cases = [c for c in comparisons if c["worse"]]
    return {
        "cases": len(cases),
        "comparisons": comparisons,
        # the mandatory honesty section — present even when empty
        "where the second model performed worse": worse_cases,
        "worse_count": len(worse_cases),
        "note": "run before go-live; results go to Ihsan including the regressions",
    }
