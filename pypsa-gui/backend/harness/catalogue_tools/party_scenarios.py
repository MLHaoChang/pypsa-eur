"""
A party's NPV across scenarios (site-commercial-ux 15b): get_party_scenarios, schema and route.

The chat side of `GET /api/results/party-scenarios` (Results, Investment, My view): one party's NPV
change in each scenario, read from each scenario's stored investment-case report.
Dispatchers: `services/chat_dispatchers/party_scenarios.py`.
"""

from __future__ import annotations

from harness.catalogue_base import _t

ORDER = 2026121601

TOOLS = [
    _t(
        "get_party_scenarios",
        "One party's NPV change in each sensitivity run and each scenario branched from the open project (with a stored case), as the Results page's Investment tab "
        "(My view) shows it, read from each scenario's stored investment-case report (nothing is "
        "recalculated). Returns {scenarios: [{name, project_id, state, npv, reason, message}], omitted, not_read}, one row per "
        "scenario. `state` is figure (then `npv` is the figure), or not_established, not_run, out_of_date, "
        "not_comparable, no_report (the scenario has no investment case yet) or party_missing (the scenario "
        "does not have this party); every state but figure carries a `message` sentence (not_established also a `reason` code): say it, and NEVER "
        "report a missing figure as 0. Also returns `omitted`: [{name, project_id, why, message}] for branched "
        "scenarios with no stored case or that could not be read (say each `message`), and `not_read`, the "
        "number of branched scenarios past the read cap (`read_cap`) that are in neither list: say "
        "\"showing the first <read_cap> of <read_cap + not_read>\". An empty list means no scenarios or nothing solved. Refused with "
        "results_workbook_stale while a solve is running: read it again once the solve finishes. "
        "Safety: read.",
        {
            "party": {
                "type": "string",
                "description": "The party's name as the investment case names it, e.g. the tenant or the landlord.",
            },
        },
        required=["party"],
    ),
]

ROUTES = {
    "get_party_scenarios": [("GET", "/api/results/party-scenarios")],
}
