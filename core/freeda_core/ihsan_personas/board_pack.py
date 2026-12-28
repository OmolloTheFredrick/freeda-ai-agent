"""The board pack order — domain structure, not presentation.

The spec's nine papers in their fixed order. The completeness check in
workflow_cos and the pack surface both draw on this; it lives kernel-side
because what a board pack must contain is a fact about governance, not a
choice of rendering.
"""

PACK_ORDER = (
    "agenda",
    "draft minutes of the last meeting",
    "action list",
    "CEO report",
    "investment committee report",
    "audit and risk committee report",
    "group finance report",
    "strategy progress",
    "reserved matters and resolutions",
)
