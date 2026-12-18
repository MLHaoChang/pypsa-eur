"""
Time-base fidelity (DC study chain 12): get_time_base_fidelity, schema and route.

The chat side of the Time base view: how well the linked representative days stand in for the year. The route
also returns the duration curves and the members' traces; the tool leaves those out (the view draws them).
Dispatchers: `services/chat_dispatchers/time_base_fidelity.py`.
"""

from __future__ import annotations

from harness.catalogue_base import _t

ORDER = 2026120390

TOOLS = [
    _t(
        "get_time_base_fidelity",
        "How well the project's linked representative days stand in for the full year: {n_days, metrics "
        "(per net-load metric: id, label, full, linked, error_pct or null with a reason), score "
        "{value 0-100 or null, band good|fair|poor or null, worst_metric, worst_error_pct, tolerance_pct, "
        "fair_pct, reason}, stress_cases (best, average and worst: name, probability, severity_mwh, "
        "peak_net_load_mw, renewable_yield_mwh), notes}. The score judges net-load figures only; cost and "
        "storage throughput are not evaluated. A project that does not use linked days is refused in plain "
        "words. Safety: read.",
        {},
    ),
]

ROUTES = {
    "get_time_base_fidelity": [("GET", "/api/projects/{name}/time-base-fidelity")],
}
