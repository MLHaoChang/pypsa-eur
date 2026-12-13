"""
CO2 limit goal result (DC review 02b): get_co2_limit, schema and route.

The chat side of `GET /api/results/co2_limit`: the limit, each period's cap and dual, and the typed
refusal of a solve that could not honour it. Dispatchers: `services/chat_dispatchers/co2_limit_result.py`.
"""

from __future__ import annotations

from harness.catalogue_base import _t

ORDER = 2026121201

TOOLS = [
    _t(
        "get_co2_limit",
        "The CO2 limit goal of the last solve, as the Results page shows it: the limit, each period's cap and "
        "its dual (the price of the cap), and, when the solve was refused, `refusal` {code, ...} with code "
        "co2_cap_unreachable (with the least emissions reachable), co2_cap_duplicate or co2_cap_invalid. "
        "Use it to say whether the limit was met, what it cost, or why a solve was refused. A last solve with "
        "no CO2 limit answers status no_data, never a zero. Safety: read.",
        {},
    ),
]

ROUTES = {
    "get_co2_limit": [("GET", "/api/results/co2_limit")],
}
