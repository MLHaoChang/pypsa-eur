"""Finance-2 walkthrough 05: the finance inputs are in no solve fingerprint.
No solve reads `SolverConfig.finance` (only the investment case, which keeps
it as its own key part), so a finance edit leaves the optimisation current.
The key is hashed as null, so a project without finance inputs keeps the
fingerprint master gave it (the literals below were computed on master
51c3a9cb, never by this branch)."""

from __future__ import annotations

import types
from dataclasses import replace

import pandas as pd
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


def test_finance_inputs_leave_the_solve_fingerprint_alone():
    assert _fps(SolverConfig(finance=FINANCE)) == MASTER_FP_NO_FINANCE
    assert _fps(SolverConfig(finance={**FINANCE, "analysis_years": 30})) == MASTER_FP_NO_FINANCE


def test_a_setting_the_solve_reads_still_moves_it():
    moved = _fps(replace(SolverConfig(finance=FINANCE), co2_limit_t_per_yr=0.0))
    assert moved[0] != MASTER_FP_NO_FINANCE[0]
    assert moved[1] != MASTER_FP_NO_FINANCE[1]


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
