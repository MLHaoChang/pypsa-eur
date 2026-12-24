# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""What is kept from a solve before a corrected solve rule does not pass for the solve after it: the saved
charts, the investment case and the two sides of Compare."""

from __future__ import annotations

import pytest

from services.solver import solve_rules as R
from tests.test_compare_eh_study import _child
from tests.test_pg13_edit_keeps_run import _solved_site
from tests.test_project_flow import _flow, site  # noqa: F401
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


def test_a_project_without_a_solve_has_no_case_from_before_a_rule(
    eh_base,  # noqa: F811
    monkeypatch,
):
    from services.finance.investment_case_runner import after_stale_run

    monkeypatch.setattr(R, "RULES", FIX)
    eh_base.ctx.network.meta.pop("assistant_solve_input_fingerprint", None)
    fresh = {"present": True, "stale": False, "verdict": {"state": "fresh"}}
    assert after_stale_run(dict(fresh), eh_base.ctx) == fresh


@pytest.mark.parametrize("deferred", [False, True])
def test_the_flow_says_when_only_the_app_changed(client, site, monkeypatch, deferred):  # noqa: F811
    """The Results page picks its words by this (`useOnlyRulesChanged`)."""
    from routers import simulation

    project = _solved_site(client, site, "rules_flow")
    if (
        deferred
    ):  # the readiness check waits for a running solve: the flow's other answer
        busy = {"deferred": True, "deferred_reason": "busy"}
        monkeypatch.setattr(
            simulation, "preflight_validate", lambda _gather: (busy, [], None)
        )

    def results():
        sections = _flow(client, project)["sections"]
        return next(s for s in sections if s["section"] == "results")

    assert "only_rules_changed" not in results()
    monkeypatch.setattr(R, "RULES", FIX)
    after = results()
    assert after["freshness_by_kind"]["optimisation"] == "stale"
    assert after["only_rules_changed"] is True
    # An edited input is the user's change: the words about the app alone no longer hold.
    row = next(r for r in client.get("/api/network/loads").json() if r["name"] == "l")
    assert (
        client.put("/api/network/loads/l", json={**row, "p_set": 35.0}).status_code
        == 200
    )
    edited = results()
    assert edited["freshness_by_kind"]["optimisation"] == "stale"
    assert "only_rules_changed" not in edited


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
