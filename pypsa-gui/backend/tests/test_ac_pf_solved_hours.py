# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Every reader of the AC power flow leaves the unsolved hours out, and a failed flow leaves the solve alone.

Engine check E2-12 (the bus card averaged trial values) and E7-01 (a flow that raised marked the solve failed).
"""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from routers.results import _result_df
from services import ac_pf_service, run_evidence, workflow_tools
from harness import outcomes
from services.pypsa_service import PyPSAService
from services.results import solved_hours
from services.results.emissions import compute_emissions
from services.run_grid_pf import failure_reason, flow_failed, lp_after_failed_flow
from tests.test_ac_pf_honest_hours import _solve, _two_buses
from tests.test_project_flow import site  # noqa: F401  (fixture)
from tests.test_run_separability import _line_network, _wait_idle


def _solved_in(client, network, name, site):
    site(network, name=name)
    assert client.post("/api/simulation/run").status_code == 200
    assert _wait_idle(client)["status"] == "completed"


def _scalars(client, cls, name, *ids):
    """The values of these metrics under the AC source, from the category that has each."""
    from services.asset_results.registry import METRICS

    found = {}
    for cat in {m.category for m in METRICS if m.id in ids}:
        url = f"/api/results/asset/{cls}/{name}?category={cat}&source=ac_pf"
        found |= client.get(url).json()["scalars"]
    return [found.get(i) for i in ids]


# --- E2-12 -----------------------------------------------------------------------------------


@pytest.mark.parametrize("p", [120, 150])
def test_the_bus_card_covers_the_solved_hours(client, site, p):
    _solved_in(client, _two_buses([60, 60, 60, p], 4), f"card{p}", site)
    assert client.post("/api/simulation/run_ac_pf").status_code == 200
    assert _wait_idle(client)["status"] == "completed"

    volts = client.get("/api/results/voltages").json()
    b = volts["columns"].index("b")
    solved = [row[b] for row in volts["data"][:3]]
    assert min(solved) > 0.5 and volts["data"][3] == [None] * len(volts["columns"])

    assert _scalars(
        client, "Bus", "b", "bus_v_min", "bus_v_mean", "bus_v_max"
    ) == pytest.approx([solved[0]] * 3, rel=1e-4)
    # The other figures of the asset cover the same three hours of 60 MW.
    assert _scalars(
        client, "Bus", "b", "bus_load_mwh", "bus_peak_load", "bus_load_factor"
    ) == pytest.approx([180, 60, 1])
    energy, factor = _scalars(
        client, "Generator", "g", "energy_mwh", "mean_capacity_factor"
    )
    assert energy > 180 and factor == pytest.approx(energy / (3 * 1000))

    card = client.get("/api/results/asset/Bus/b?category=summary&source=ac_pf").json()
    assert any("no solution for 1 of 4 snapshots" in t for t in card["reading_notes"])


def test_without_a_solved_hour_there_is_no_figure(client, site):
    _solved_in(client, _two_buses([150, 150], 2), "none", site)
    client.post("/api/simulation/run_ac_pf")
    _wait_idle(client)
    ids = ("bus_v_min", "bus_v_mean", "bus_v_max", "bus_load_mwh", "bus_load_factor")
    assert _scalars(client, "Bus", "b", *ids) == [None] * len(ids)


def test_a_flow_that_solved_every_hour_says_nothing(client, site):
    _solved_in(client, _two_buses([60, 60], 2), "allok", site)
    client.post("/api/simulation/run_ac_pf")
    _wait_idle(client)
    card = client.get("/api/results/asset/Bus/b?category=summary&source=ac_pf").json()
    assert not any("no solution" in t for t in card["reading_notes"])


def test_reading_does_not_change_the_record():
    n = _two_buses([60, 120], 2)
    state = _solve(n)
    before = state["ac_pf_results"]["lines_t.p0"].copy()
    masked = _result_df(n, "lines_t", "p0", "ac_pf", state=state)
    assert masked.iloc[1].isna().all() and masked.iloc[0].notna().all()
    pd.testing.assert_frame_equal(state["ac_pf_results"]["lines_t.p0"], before)


def test_the_optimisations_own_tables_keep_every_hour():
    n = _two_buses([60, 120], 2)
    state = _solve(n)
    assert _result_df(n, "loads_t", "p", "lopf", state=state).notna().all().all()
    price = pd.DataFrame({"b": [1.0, 2.0]}, index=n.snapshots)
    assert (
        solved_hours.mask(price, "buses_t.marginal_price", state, n.snapshots) is price
    )
    assert solved_hours.mask(price, "buses_t.v_mag_pu", state, n.snapshots)[
        "b"
    ].isna().tolist() == [False, True]


def test_emissions_of_the_flow_count_the_solved_hours_only():
    n = _two_buses([60, 60, 120], 3)
    n.add("Carrier", "gas", co2_emissions=0.2)
    n.generators["carrier"] = "gas"
    state = _solve(n)

    def frame(n, table, attr, src="lopf"):
        return _result_df(n, table, attr, src, state=state)

    want = 0.2 * state["ac_pf_results"]["generators_t.p"]["g"].iloc[:2].sum()
    got = compute_emissions(n, "ac_pf", result_df=frame)
    assert np.isfinite(want) and got["total_tCO2"] == pytest.approx(want)


# --- E7-01 -----------------------------------------------------------------------------------


def _failing_flow(client, monkeypatch):
    def broken(*_a, **_k):
        raise KeyError(None)

    monkeypatch.setattr(ac_pf_service, "_flow_and_capture", broken)
    assert client.post("/api/simulation/run_ac_pf").status_code == 200
    return _wait_idle(client)


def test_a_flow_that_fails_leaves_the_solve_as_it_was(
    client, site, bound_ctx, monkeypatch
):
    _solved_in(client, _line_network(), "failflow", site)
    before = client.get("/api/simulation/status").json()
    with bound_ctx(client):
        fresh = workflow_tools.solve_freshness(PyPSAService.get_active_context())
    book = client.get("/api/results/workbook.xlsx")

    after = _failing_flow(client, monkeypatch)
    assert after["status"] == "completed" and after["condition"].startswith(
        "optimal; ac_pf_failed: "
    )
    assert after["objective"] == before["objective"]
    with bound_ctx(client):
        ctx = PyPSAService.get_active_context()
        assert workflow_tools.solve_freshness(ctx) == fresh
    assert (
        client.get("/api/results/workbook.xlsx").status_code == book.status_code == 200
    )
    assert client.get("/api/results/ac_pf/status").json() == {
        "available": False,
        "failed": "KeyError: None",
    }

    # The same solve can be tried again, and a flow that works clears the failure.
    monkeypatch.undo()
    assert client.post("/api/simulation/run_ac_pf").status_code == 200
    assert _wait_idle(client)["condition"] == "ac_pf_ok"
    assert "failed" not in client.get("/api/results/ac_pf/status").json()


def test_the_failed_flow_is_still_reported_as_a_failed_job():
    state = {
        "kind": "ac_pf",
        "status": "completed",
        "condition": "optimal; ac_pf_failed: x",
    }
    assert flow_failed(state)
    # The same words after a chained flow belong to a solve that succeeded.
    assert not flow_failed(state | {"kind": "lopf"})
    worker = object()
    expected = {
        "ctx": 1,
        "project": "p",
        "worker": worker,
        "run_id": "r",
        "job_id": "j",
        "started_at": "t",
    }
    read = state | {
        "ctx": 1,
        "project": "p",
        "worker": worker,
        "run": {"run_id": "r", "job_id": "j", "started_at": "t"},
    }
    assert outcomes.classify("run_ac_pf_stage", expected, read)["outcome"] == "failed"
    assert (
        outcomes.classify("run_simulation", expected, read | {"kind": "lopf"})[
            "outcome"
        ]
        == "completed"
    )


def test_the_sealed_run_of_a_failed_flow_is_failed(monkeypatch):
    sealed = {}
    monkeypatch.setattr(run_evidence, "publish_run", lambda *_a, **k: sealed.update(k))

    class Ctx:
        import threading

        solver_state_lock = threading.RLock()
        solver_state = {
            "kind": "ac_pf",
            "status": "completed",
            "condition": "optimal; ac_pf_failed: x",
        }

    token = dict.fromkeys(
        (
            "root",
            "project_id",
            "run_id",
            "kind",
            "started_at",
            "solver_kind",
            "job_id",
            "unsaved_inputs",
            "actor_id",
        )
    )
    run_evidence.publish_foreground_run(token | {"solver_kind": "ac_pf"}, Ctx())
    assert sealed["status"] == "failed" and "ac_pf_failed" in sealed["error"]["message"]


@pytest.mark.parametrize(
    "before, exc, want",
    [
        ("optimal", RuntimeError("no slack"), "optimal; ac_pf_failed: no slack"),
        (
            "optimal; ac_pf_failed: old",
            RuntimeError("new"),
            "optimal; ac_pf_failed: new",
        ),
        ("suboptimal", KeyError(None), "suboptimal; ac_pf_failed: KeyError: None"),
        (None, RuntimeError(), "optimal; ac_pf_failed: RuntimeError: "),
    ],
)
def test_the_optimisations_condition_stands_beside_the_failure(before, exc, want):
    assert lp_after_failed_flow(before, exc) == want
    assert failure_reason(want) == want.split("ac_pf_failed: ")[1]


@pytest.mark.parametrize("condition", [None, "", "optimal", "lopf+ac_pf_ok", 3])
def test_a_condition_without_a_failure_has_no_reason(condition):
    assert failure_reason(condition) is None
