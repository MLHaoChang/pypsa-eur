"""
Binding detection + the minimal AdequacyReport (Phase 1 Task 3).

Design: spec §§5.5, 7; plan Phase 1 Task 3. After a solve with the target on,
the solver emits a minimal AdequacyReport into the solver state
(`adequacy_report`, persisted like `last_lost_load`). The report's numbers
are assembled from SOLVE-TIME truth: the wrapper stashes its computed
targets (restore reverts load scalers, so a post-solve recomputation of the
demand denominator would drift), and the capture computes the weighted
achieved values at capture time.
"""

from __future__ import annotations

import queue
import threading

import pandas as pd
import pypsa
import pytest

from models.adequacy import AdequacyReport
from services.project_context import RESULT_STATE_KEYS, ProjectSolverState
from services.pypsa_service import PyPSAService
from services.solver_service import SolverConfig, run_simulation
from tests.test_adequacy_ens_cap import (
    CAP_MWH,
    CAP_PERMYRIAD,
    UNCAPPED_SHED_MWH,
    VOLL,
    WEIGHT,
    ZONE_CAP_PERMYRIAD,
    ZONE_MULTIPLE,
    _network,
    _two_zone_network,
)


def _solve(n: pypsa.Network, **cfg_kw) -> dict:
    PyPSAService.set_network(n)
    sink: dict = {}
    cfg = SolverConfig(voll=VOLL, **cfg_kw)
    status, condition = run_simulation(
        cfg,
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: sink.update(kw),
    )
    assert status in ("ok", "optimal"), (status, condition)
    return sink


def _report(sink: dict) -> AdequacyReport:
    raw = sink.get("adequacy_report")
    assert raw is not None, "solve with target on emitted no adequacy_report"
    return AdequacyReport.model_validate(raw)


def test_binding_cap_yields_system_cap_report():
    n = _network()
    sink = _solve(n, ens_cap_permyriad=CAP_PERMYRIAD)
    r = _report(sink)
    assert r.engine == "lp_proxy" and r.fidelity == "deterministic_scenario"
    assert r.target.binding == "system_cap"
    assert r.metrics.ens_mwh == pytest.approx(CAP_MWH, rel=1e-3)
    assert r.metrics.shed_hours > 0
    assert r.target.system.cap_mwh == pytest.approx(CAP_MWH, rel=1e-6)
    # Cost excludes shed by construction: objective − shed cost.
    shed_cost = sink["last_lost_load"]["lost_load_cost_eur"]
    objective = float(sink.get("objective") or n.objective)
    assert r.cost.total_system_cost_eur == pytest.approx(
        objective - shed_cost, rel=1e-6
    )
    assert r.energy.involuntary_mwh == pytest.approx(
        sink["last_lost_load"]["lost_load_total_mwh"], rel=1e-9
    )
    assert r.energy.demand_response_mwh == 0.0
    assert r.target.zone_field_populated is False


def test_loose_cap_reports_voll_as_the_standard():
    sink = _solve(_network(), ens_cap_permyriad=9000.0)
    r = _report(sink)
    assert r.target.binding == "voll"
    assert r.metrics.ens_mwh == pytest.approx(UNCAPPED_SHED_MWH, rel=1e-3)


def test_zone_ceiling_reports_zone_cap_and_flags_the_zone():
    sink = _solve(
        _two_zone_network(),
        ens_cap_permyriad=ZONE_CAP_PERMYRIAD,
        ens_zone_cap_multiple=ZONE_MULTIPLE,
    )
    r = _report(sink)
    assert r.target.binding == "zone_cap"
    assert r.target.zone_field_populated is True
    binding_zones = {z.zone for z in r.target.zones if z.binding}
    assert binding_zones == {"AA", "BB"}


def test_no_target_no_report():
    sink = _solve(_network())
    assert "adequacy_report" not in sink or sink["adequacy_report"] is None


def test_report_is_a_persisted_result_state_key():
    assert "adequacy_report" in RESULT_STATE_KEYS
    assert hasattr(ProjectSolverState(), "adequacy_report")


def test_endpoint_serves_204_then_200():
    import routers.results as R
    from routers.simulation import _state

    old = _state.get("adequacy_report")
    try:
        _state["adequacy_report"] = None
        resp = R.get_adequacy()
        assert getattr(resp, "status_code", 200) == 204
        sink = _solve(_network(), ens_cap_permyriad=CAP_PERMYRIAD)
        _state["adequacy_report"] = sink["adequacy_report"]
        out = R.get_adequacy()
        r = AdequacyReport.model_validate(out)
        assert r.target.binding == "system_cap"
    finally:
        _state["adequacy_report"] = old


# ── AA 21: a cost that was not established is None with a reason, never 0 ──


def _bare_network(objective) -> pypsa.Network:
    """A one-bus network with no solve: `objective` is planted, not solved."""
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=1.0)
    if objective is not None:
        n._objective = objective
    return n


@pytest.mark.parametrize("objective", [None, float("nan"), float("inf"), float("-inf")])
def test_a_non_finite_objective_reports_no_cost_and_says_why(objective):
    """★ G3 (never 0): a missing or non-finite objective is not a zero cost.
    Bite: bring back `total_system_cost = 0.0`, or drop the reason."""
    from services.adequacy.report import build_adequacy_report

    rep = build_adequacy_report(_bare_network(objective), SolverConfig(), {}, {})
    assert rep["cost"]["total_system_cost_eur"] is None
    assert rep["cost"]["total_system_cost_reason"] == "objective_not_finite"
    AdequacyReport.model_validate(rep)


def test_a_finite_objective_reports_its_cost_and_no_reason():
    """The other half of the invariant: a reason is set iff the cost is None."""
    from services.adequacy.report import build_adequacy_report

    rep = build_adequacy_report(
        _bare_network(1234.5), SolverConfig(), {}, {"lost_load_cost_eur": 34.5}
    )
    assert rep["cost"]["total_system_cost_eur"] == pytest.approx(1200.0)
    assert rep["cost"]["total_system_cost_reason"] is None


def test_the_cost_block_refuses_a_reason_without_a_missing_cost_and_vice_versa():
    from pydantic import ValidationError

    from models.adequacy import CostBlock

    with pytest.raises(ValidationError):
        CostBlock(total_system_cost_eur=None, period_basis="single_period")
    with pytest.raises(ValidationError):
        CostBlock(
            total_system_cost_eur=1.0,
            total_system_cost_reason="objective_not_finite",
            period_basis="single_period",
        )
    with pytest.raises(ValidationError):
        CostBlock(
            total_system_cost_eur=None,
            total_system_cost_reason="something_else",
            period_basis="single_period",
        )
