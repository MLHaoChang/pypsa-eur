"""
CO2 limit goal result (DC review 02b): the dispatcher for get_co2_limit.

Schema and route: `harness/catalogue_tools/co2_limit_result.py`. A thin wrapper over
`GET /api/results/co2_limit`; the payload and its typed refusal are the route's own.
"""

from __future__ import annotations

_NO_LIMIT = (
    "the last solve had no CO2 limit goal (or nothing is solved yet). Do NOT report this as a zero cap."
)


def get_co2_limit():
    """The last solve's CO2 limit goal result, or no_data when it had none."""
    from routers.results import get_co2_limit as _h
    from services.chat_tools import _payload_or_no_data, _route

    return _payload_or_no_data("co2_limit", _route(_h), _NO_LIMIT)


DISPATCHERS = {
    "get_co2_limit": get_co2_limit,
}
