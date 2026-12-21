"""
Mix comparison (DC chain 21, PR 1): get_mix_comparison, schema and route.

The chat side of `GET /api/projects/{name}/mix-comparison`: the candidate mixes of the active data-centre
project, ranked on lifecycle cost, availability, CO2 and CFE, and the recommended pick. Dispatcher:
`services/chat_dispatchers/mix_comparison.py`.
"""

from __future__ import annotations

from harness.catalogue_base import _t

ORDER = 2026122101

#: The mix ids the schema offers, in the order `services/study_chain/mix.py::MIXES` holds them;
#: `tests/test_mix_comparison_tool.py` pins the two equal (services do not import harness).
MIX_IDS = ("scgt_heavy", "cc_bess", "fc_pv_bess", "free")

TOOLS = [
    _t(
        "get_mix_comparison",
        "The candidate generation mixes of the open data-centre project compared (gas simple-cycle heavy, "
        "combined cycle + BESS, fuel cell + PV + BESS, the solver's free choice), each a fork run through the "
        "study chain. Returns {status, run, recommended, recommended_label, no_pick_reason, rule, summary, "
        "mixes: [{mix, label, rank, lifecycle_cost, availability_pct, lole_hours_per_year, meets_target, "
        "co2_t_per_yr, cfe_pct, pareto, flags, reasons}]}. Mixes meeting the availability target rank first, "
        "then lowest lifecycle cost; ties go to higher availability, lower CO2, higher CFE. `recommended` is "
        "the best-ranked mix that meets the target, or null with `no_pick_reason`: say it, and NEVER pick a "
        "mix yourself. A figure that is null has its reason in `reasons`: say it and NEVER report it as 0. "
        "`pareto` is 'dominated', 'undominated' or 'not_compared' and does not change the rank. `summary` is "
        "the lines to say first. Answers status no_data when no mix comparison has been made for the project; "
        "refused with unknown_candidate_mix for a mix id that is not one. Safety: read.",
        {
            "mix": {
                "type": "string",
                "enum": list(MIX_IDS),
                "description": "One mix to read; omit for every mix.",
            },
        },
    ),
]

ROUTES = {
    "get_mix_comparison": [("GET", "/api/projects/{name}/mix-comparison")],
}
