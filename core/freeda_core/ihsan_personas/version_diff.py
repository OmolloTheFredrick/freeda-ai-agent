"""Figure-change detection — IA §14 test 11.

When a figure inside the fund's own model changes, every document that
carried the old figure is now wrong — most dangerously the versions already
shared with donors and partners, which do not update themselves. The diff is
structural: same figure key, different value, and every carrier of the old
value is listed by name. Silence here is how donor trust dies.
"""
from __future__ import annotations


def diff_figures(internal: dict[str, float], donor_version: dict[str, float]) -> list[dict]:
    """Figures whose donor-carried value no longer matches the internal model."""
    mismatches = []
    for key, donor_value in donor_version.items():
        internal_value = internal.get(key)
        if internal_value is None:
            mismatches.append({"figure": key, "code": "figure-removed-internally",
                               "donor_value": donor_value, "internal_value": None})
        elif internal_value != donor_value:
            mismatches.append({"figure": key, "code": "donor-version-outdated",
                               "donor_value": donor_value, "internal_value": internal_value,
                               "action": "the donor version now disagrees with the model — flag it"})
    return mismatches
