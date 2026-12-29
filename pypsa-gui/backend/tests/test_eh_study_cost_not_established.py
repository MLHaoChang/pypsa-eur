"""AA 21: an Energy Hub study over a solve whose cost was not established.

The adequacy report carries `total_system_cost_eur: None` with a reason when
the solve recorded no finite objective. The study's cost section must then
read not established, with that reason, never "ok" at a cost of 0, and the
TEA that divides the cost must not be established either.
"""

from __future__ import annotations

import queue
import threading

import pytest

from services.adequacy import eh_study as S
from services.adequacy import multi_energy as ME
from services.adequacy import solve_basis as SB
from services.solver_service import SolverConfig
from tests.test_island_rows import _hub


def _report(cost, reason) -> dict:
    return {
        "engine": "lp_proxy",
        "fidelity": "deterministic_scenario",
        "target": {
            "basis": "energy",
            "binding": "voll",
            "system": {
                "cap_mwh": 10.0,
                "achieved_ens_mwh": 1.0,
                "achieved_shed_hours": 1.0,
                "by_period": [],
            },
            "zones": [],
        },
        "metrics": {
            "ens_mwh": 1.0,
            "shed_hours": 1.0,
            "time_basis": "hours_per_horizon",
        },
        "cost": {
            "total_system_cost_eur": cost,
            "total_system_cost_reason": reason,
            "excludes_shed_cost": True,
            "period_basis": "single_period",
        },
    }


def _study(monkeypatch, report: dict, capture=None) -> S._Study:
    import services.solver_service as solver_mod
    from services import study_solve

    def fake_run_simulation(
        cfg, n, lock, stop_event, log_queue, state_update=None, **kw
    ):
        state_update(adequacy_report=report, last_lost_load=capture)
        return "ok", "optimal"

    monkeypatch.setattr(solver_mod, "run_simulation", fake_run_simulation)
    monkeypatch.setattr(study_solve, "keep", lambda *a, **k: None)
    st = S._Study(
        cfg=SolverConfig(),
        network=_hub(load=10.0),
        lock=threading.RLock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        solves=0,
        records=[],
        sections={},
        failed_reason=None,
        store=None,
        ens_cap=100.0,
        achieved_ens_permyriad=None,
        cost_at_target=None,
        period_basis=None,
        valued_to_year=None,
        ens_met=None,
        request=None,
    )
    S._stage_ens_solve(st)
    return st


def test_a_cost_that_was_not_established_is_a_not_established_cost_section(monkeypatch):
    """★ Bite: keep the cost section "ok" (or read the null cost as 0)."""
    st = _study(monkeypatch, _report(None, "objective_not_finite"))
    status, payload, note = st.sections["cost"]
    assert status == "not_established"
    assert payload["total_system_cost_eur"] is None
    assert note == "Study cost not established: the solve did not return a usable cost"
    assert st.cost_at_target is None
    assert st.sections["tea"][0] == "not_established"


def test_an_established_cost_keeps_the_cost_section_ok(monkeypatch):
    st = _study(monkeypatch, _report(1000.0, None))
    status, payload, note = st.sections["cost"]
    assert (status, payload["total_system_cost_eur"], note) == ("ok", 1000.0, None)
    assert st.cost_at_target == 1000.0


def test_a_missing_cost_without_a_reason_says_so(monkeypatch):
    note = _study(monkeypatch, _report(None, None)).sections["cost"][2]
    assert note == "Study cost not established: no reason recorded"


@pytest.mark.parametrize("capture", [None, {"lost_load_cost_eur": 5.0}])
def test_the_products_left_short_go_with_the_multi_energy_section(monkeypatch, capture):
    read = capture or {}
    short = [{"product": "H2"}]
    monkeypatch.setattr(
        S.report_mod,
        "served_electricity_mwh",
        lambda n, cfg, *, captured: (1.0 if captured == read else None, None),
    )
    monkeypatch.setattr(SB, "unmet_products", lambda n, c: short if c == read else [])
    monkeypatch.setattr(
        ME, "multi_energy_section_from_capture", lambda n, c: ("ok", {}, None)
    )
    st = _study(monkeypatch, _report(1000.0, None), capture)
    assert st.sections["multi_energy"] == ("ok", {"unmet_products": short}, None)
    assert st.sections["tea"][1]["lcoe_eur_per_mwh"] == 1000.0
