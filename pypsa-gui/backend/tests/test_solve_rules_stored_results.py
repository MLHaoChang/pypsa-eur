# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""What is kept from a solve before a corrected solve rule does not pass for the solve after it: the saved
charts, the investment case and the two sides of Compare."""

from __future__ import annotations

import pytest

from services.solver import solve_rules as R
from tests.test_compare_eh_study import _child
from tests.test_template_marker import baseline, eh_base  # noqa: F401

FIX = {"fix": (1, lambda n, cfg: True)}


@pytest.fixture
def solved(eh_base, monkeypatch):  # noqa: F811
    """The active project with a recorded solve, from before any rule."""
    monkeypatch.setattr(R, "RULES", {})
    n = eh_base.ctx.network
    n.meta["assistant_solve_input_fingerprint"] = "inputs"
    n.meta["assistant_solve_exact_input_fingerprint"] = "exact"
    R.record(n, None)
    return eh_base.ctx


def test_a_chart_of_the_solve_before_the_rule_is_of_an_earlier_solve(
    solved, monkeypatch
):
    from services.assurance_artifacts import solve_stamp
    from services.reports.chart_snapshots import active_solve_fingerprint

    n = solved.network
    before = active_solve_fingerprint(), solve_stamp(n)
    assert before == ("inputs", {"input": "inputs", "exact": "exact"})  # as ever
    monkeypatch.setattr(R, "RULES", FIX)
    R.record(n, None)  # the same inputs, solved again
    assert active_solve_fingerprint() != before[0] and solve_stamp(n) != before[1]


def test_the_investment_case_of_such_a_run_is_out_of_date(solved, monkeypatch):
    from services.finance.investment_case_runner import after_stale_run

    fresh = {"present": True, "stale": False, "verdict": {"state": "fresh"}}
    assert after_stale_run(dict(fresh), solved) == fresh
    monkeypatch.setattr(R, "RULES", FIX)
    got = after_stale_run(dict(fresh), solved)
    assert got["stale"] is True and got["changed"] == ["solve_rules"]
    assert got["verdict"]["state"] == "stale"
    R.record(solved.network, None)
    assert after_stale_run(dict(fresh), solved) == fresh


def test_compare_names_only_the_side_whose_solve_is_from_before(
    client, solved, monkeypatch
):
    from routers import compare

    monkeypatch.setattr(
        "services.dispatch_status.dispatch_status", lambda *a, **k: "fresh"
    )
    for name in (
        "capacity",
        "dispatch",
        "economics",
        "loading",
        "prices",
        "emissions",
        "curtailment",
        "storage_cycling",
        "lost_load",
    ):
        monkeypatch.setattr(compare, f"_compute_{name}_summary", lambda *a, **k: None)
    assert client.post("/api/projects/Tool Baseline").status_code == 200
    _child(client)

    def outdated(name):
        res = client.get(f"/api/projects/{name}/results-summary")
        assert res.status_code == 200, res.text
        return res.json()["solve_outdated"]

    assert outdated("Tool Baseline") is False
    monkeypatch.setattr(R, "RULES", FIX)
    assert outdated("Tool Baseline") is True
    R.record(solved.network, None)
    assert client.post("/api/projects/Tool Baseline").status_code == 200
    assert (outdated("Tool Baseline"), outdated("Tool What If")) == (False, True)
