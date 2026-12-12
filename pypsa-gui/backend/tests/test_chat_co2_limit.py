"""The get_co2_limit chat tool (DC review 02b): the route's result and typed refusal, a 204 as no_data."""

from __future__ import annotations

import pytest
from fastapi import Response

from services.chat_dispatchers import co2_limit_result as D


def test_the_tool_is_registered_read_only_with_the_route():
    from harness.catalogue import TOOL_ROUTES, safety_tier_for

    assert "get_co2_limit" in D.DISPATCHERS
    assert TOOL_ROUTES["get_co2_limit"] == [("GET", "/api/results/co2_limit")]
    assert safety_tier_for("get_co2_limit") == "read"


@pytest.mark.parametrize(
    "goal",
    [
        {
            "limit_t_per_yr": 1000.0,
            "periods": [{"period": 2030, "cap": 1000.0, "dual": -12.5}],
        },
        {
            "limit_t_per_yr": 1.0,
            "refusal": {"code": "co2_cap_unreachable", "least_reachable_t": 40.0},
        },
        {"refusal": {"code": "co2_cap_duplicate"}},
        {"refusal": {"code": "co2_cap_invalid"}},
    ],
)
def test_the_result_and_refusal_are_the_routes(monkeypatch, goal):
    import routers.results as R

    monkeypatch.setattr(R, "get_co2_limit", lambda: goal)
    assert D.get_co2_limit() == goal


def test_no_limit_is_no_data_never_a_zero(monkeypatch):
    import routers.results as R

    monkeypatch.setattr(R, "get_co2_limit", lambda: Response(status_code=204))
    out = D.get_co2_limit()
    assert out["status"] == "no_data" and out["kind"] == "co2_limit"
