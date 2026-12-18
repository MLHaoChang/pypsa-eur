"""
Report variants (business-case 19): list_report_variants, schema and route.

The chat side of Generate report's "Top 3 by NPV" / "Greatest IRR" choice. The
variant itself is requested with `generate_report` (`variant`, `n`,
`study_id`); this read tool tells the model whether a variant is on offer.
Dispatchers: `services/chat_dispatchers/report_variants.py`.
"""

from __future__ import annotations

from harness.catalogue_base import _t

ORDER = 2026120101

TOOLS = [
    _t(
        "list_report_variants",
        "What report variants the active project can ask generate_report for "
        "(`variant` 'top_npv' with `n` 1..10, default 3, 'greatest_irr', or "
        "'per_participant' with `participant` from `participants`): "
        "{study_id (the newest decision study with an assembled report, null "
        "when none), rankable_npv, rankable_irr (how many of its options "
        "carry an NPV or an IRR), stale, stale_reasons (the compare view is "
        "out of date), participants (the other parties of the stored investment "
        "case: [{id, name, role}], empty with one owner or no case)}. Read it before offering a variant; study_id null "
        "means there are no compared options yet. Safety: read.",
        {},
    ),
]

ROUTES = {
    "list_report_variants": [("GET", "/api/projects/{name}/report-variants")],
}
