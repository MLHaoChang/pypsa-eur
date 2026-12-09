"""Finance-2 walkthrough 05: of the finance inputs, only the currency is in the
solve fingerprint (a solve refuses a price in another currency); the rest is
read only by the investment case, which keeps it as its own key part, so a
finance edit leaves the optimisation current. A project without finance inputs
keeps the fingerprint master gave it (the literals below were computed on master
51c3a9cb, never by this branch)."""

from __future__ import annotations

import types
from dataclasses import replace

import pandas as pd
import pytest
import pypsa

from services.solver_service import SolverConfig
from services.workflow_tools import _network_input_fingerprint

MASTER_FP_NO_FINANCE = (
    "cb7e3586f1f0156d642e279a38539c7d5ca773cf27b6e44c96e825e1f08ae0ef",
    "621e5b52aaadd4d26750f0914781d28e5d05303e83839fe5769fc29e3a67add1",
)
FINANCE = {"currency": "EUR", "analysis_years": 25}


def _fps(cfg):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", p_nom=10.0)
    ctx = types.SimpleNamespace(
        network=n, solver_state={"solver_config": cfg}, user_ts={}, storage_dir=None
    )
    return _network_input_fingerprint(ctx), _network_input_fingerprint(ctx, exact=True)


def test_a_project_without_finance_inputs_keeps_masters_fingerprint():
    assert _fps(SolverConfig()) == MASTER_FP_NO_FINANCE


def test_finance_inputs_but_the_currency_leave_the_solve_fingerprint_alone():
    base = _fps(SolverConfig(finance=FINANCE))
    assert _fps(SolverConfig(finance={**FINANCE, "analysis_years": 30})) == base
    assert _fps(SolverConfig(finance={**FINANCE, "currency": "eur"})) == base


def test_a_currency_edit_still_moves_the_solve_fingerprint():
    base = _fps(SolverConfig(finance=FINANCE))
    usd = _fps(SolverConfig(finance={**FINANCE, "currency": "USD"}))
    assert usd[0] != base[0] and usd[1] != base[1]
    assert base != MASTER_FP_NO_FINANCE  # a stated currency is hashed, null is not


def test_a_setting_the_solve_reads_still_moves_it():
    base = _fps(SolverConfig(finance=FINANCE))
    moved = _fps(replace(SolverConfig(finance=FINANCE), co2_limit_t_per_yr=0.0))
    assert moved[0] != base[0] and moved[1] != base[1]


def test_a_finance_edit_through_the_route_leaves_the_solve_current(client, session_ctx):
    name = "IPP finance edit"
    r = client.post("/api/projects/from_template/eh_ipp_hybrid", params={"name": name})
    assert r.status_code == 200, r.text
    assert client.post(f"/api/projects/{name}").status_code == 200
    ctx = session_ctx(client)
    before = (_network_input_fingerprint(ctx), _network_input_fingerprint(ctx, exact=True))
    fin = client.get("/api/simulation/finance").json()["finance"]
    fin["analysis_years"] = int(fin["analysis_years"]) + 1
    r = client.put("/api/simulation/finance", json={"finance": fin}, headers={"If-Match": "*"})
    assert r.status_code == 200, r.text
    assert ctx.solver_state["solver_config"].finance["analysis_years"] == fin["analysis_years"]
    assert (_network_input_fingerprint(ctx), _network_input_fingerprint(ctx, exact=True)) == before


def _optimisation_state(ctx) -> str:
    from services.pypsa_service import PyPSAService
    from services.provenance_graph import runs

    token = PyPSAService.bind_request_context(ctx)
    try:
        return runs.results_verdicts(runs.read(ctx))["optimisation"].state
    finally:
        PyPSAService.reset_request_context(token)


@pytest.mark.live_solve
def test_a_finance_edit_stales_the_case_only_and_one_case_run_clears_it(client, session_ctx):
    """GK B F3, GK A check 1: after a finance edit the optimisation stays current
    and a re-solve gives the same objective (no solve reads the edited input);
    the investment case alone is out of date, and one run of it clears it."""
    from tests.test_ic_sensitivity_e2e import _run_case, _solve

    name = "IPP finance case"
    r = client.post("/api/projects/from_template/eh_ipp_hybrid", params={"name": name})
    assert r.status_code == 200, r.text
    assert client.post(f"/api/projects/{name}").status_code == 200
    ctx = session_ctx(client)
    _solve(client)
    objective = ctx.network.objective
    _run_case(client)
    assert _optimisation_state(ctx) == "fresh"
    assert client.get("/api/results/investment_case").json()["report"]["stale"] is False

    fin = client.get("/api/simulation/finance").json()["finance"]
    fin["analysis_years"] = int(fin["analysis_years"]) + 1
    r = client.put("/api/simulation/finance", json={"finance": fin}, headers={"If-Match": "*"})
    assert r.status_code == 200, r.text
    assert _optimisation_state(ctx) == "fresh"
    assert client.get("/api/results/investment_case").json()["report"]["stale"] is True

    _run_case(client)
    assert client.get("/api/results/investment_case").json()["report"]["stale"] is False
    assert _optimisation_state(ctx) == "fresh"

    _solve(client)
    assert ctx.network.objective == objective
