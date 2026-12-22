# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Every reader of the AC power flow leaves the unsolved hours out, and a failed flow leaves the solve alone.

Engine check E2-12 (the bus card averaged trial values) and E7-01 (a flow that raised marked the solve failed).
"""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import threading

import numpy as np
import pandas as pd
import pytest

from routers.results import _result_df
from services import ac_pf_service, run_evidence, workflow_tools
from harness import outcomes
from services.pypsa_service import PyPSAService
from services.results import solved_hours
from services.results.emissions import compute_emissions
from services import run_grid_pf
from services.run_grid_pf import failure_reason, flow_error, flow_failed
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


def test_the_curve_of_a_bus_stops_where_the_flow_has_no_solution(client, site):
    _solved_in(client, _two_buses([60, 150, 60], 3), "curve", site)
    client.post("/api/simulation/run_ac_pf")
    _wait_idle(client)
    curves = {}
    for source in ("lopf", "ac_pf"):
        url = f"/api/results/asset/Bus/b?category=dispatch&source={source}"
        curves[source] = client.get(url).json()["series"]["bus_load"]
    assert [v and round(v) for v in curves["ac_pf"]] == [60, None, 60]
    assert [round(v) for v in curves["lopf"]] == [60, 150, 60]


@pytest.mark.parametrize("load", [120, 150])
def test_a_saved_project_that_is_not_open_reads_the_same(client, site, load):
    """The run queue shows a project's results without opening it. The failed flow at 120 MW leaves a number."""
    _solved_in(client, _two_buses([60, load], 2), "queued", site)
    client.post("/api/simulation/run_ac_pf")
    _wait_idle(client)
    client.post("/api/projects/queued", params={"force": True}).raise_for_status()

    def g(source):
        url = f"/api/projects/queued/results_bundle?source={source}"
        table = client.get(url).json()["generators"]
        return [row[table["columns"].index("g")] for row in table["data"]]

    solved, unsolved = g("ac_pf")
    assert solved > 60 and unsolved is None
    assert g("lopf") == pytest.approx([60, load])


def test_without_a_solved_hour_there_is_no_figure(client, site):
    _solved_in(client, _two_buses([150, 150], 2), "none", site)
    client.post("/api/simulation/run_ac_pf")
    _wait_idle(client)
    ids = ("bus_v_min", "bus_v_mean", "bus_v_max", "bus_load_mwh", "bus_load_factor")
    assert _scalars(client, "Bus", "b", *ids) == [None] * len(ids)


def test_no_sum_of_energy_hours_or_money_without_a_solved_hour():
    from services.asset_results import compute

    n = _two_buses([60, 60, 60], 3)
    s = pd.Series([1.0, 2.0, 4.0], index=n.snapshots)

    def sums(solved, values=s, mask=s > 1):
        hours = pd.Series(solved, index=n.snapshots)
        weights = pd.Series(1.0, index=n.snapshots).where(hours, 0.0)
        ctx = compute.Ctx(
            n=n,
            component_class="Bus",
            name="b",
            source="ac_pf",
            sns=n.snapshots,
            weights=weights,
            is_multi=False,
            params={},
            solver_config=None,
            solved=hours,
        )
        return [
            compute._wsum(ctx, values),
            compute._whours(ctx, mask),
            compute._cost_wsum(ctx, values),
        ]

    assert sums([True, True, False]) == [3.0, 1.0, 3.0]
    assert sums([False] * 3) == [None] * 3
    assert sums([True] * 3, None, None) == [None] * 3


@pytest.mark.parametrize(
    "cls, source, noted",
    [
        ("Bus", "lopf", True),  # its voltages come from the flow under either source
        ("Bus", "ac_pf", True),
        ("Link", "lopf", False),  # it has no figure of the flow
        ("Link", "ac_pf", True),
    ],
)
def test_the_note_is_on_the_cards_that_show_the_flow(cls, source, noted):
    from services.asset_results.service import _hours_note

    n = _two_buses([60, 60], 2)
    state = {
        "ac_pf_results": {},
        "ac_pf_convergence_list": [{"ok": True}, {"ok": False}],
    }
    notes = _hours_note(n, cls, source, state)
    assert ["1 of 2" in t for t in notes] == [True] * noted
    assert _hours_note(n, cls, source, state | {"ac_pf_results": None}) == []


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


@pytest.mark.parametrize(
    "condition, solved",
    [
        ("optimal", True),
        ("optimal; ac_pf_failed: boom", True),
        ("infeasible; ac_pf_failed: boom", False),
        ("infeasible", False),
        (None, False),
    ],
)
def test_a_failed_flow_after_the_solve_leaves_the_solve_solved(condition, solved):
    assert run_grid_pf.lp_solved({"condition": condition}) is solved


@pytest.mark.parametrize(
    "rows", [None, "ab", [{"ok": True}], [{"ok": True}] * 3, {0: 1, 1: 2}]
)
def test_a_record_that_does_not_fit_the_hours_counts_as_not_solved(rows):
    snaps = pd.RangeIndex(2)
    state = {"ac_pf_convergence_list": rows}
    table = pd.DataFrame({"L": [1.0, 2.0]})
    assert solved_hours.mask(table, "lines_t.p0", state, snaps)["L"].isna().all()
    assert solved_hours.summary(state, snaps) == {
        "total": 2,
        "solved": 0,
        "left_out": [],
    }


def test_the_hours_left_out_are_the_unsolved_ones_with_a_row():
    rows = [{"ok": True, "snapshot": "a"}, None, {"ok": None, "snapshot": "c"}]
    state = {"ac_pf_convergence_list": rows}
    assert solved_hours.summary(state, pd.RangeIndex(3)) == {
        "total": 3,
        "solved": 1,
        "left_out": [{"snapshot": "c", "period": None}],
    }


def test_what_is_not_a_table_is_handed_back():
    assert solved_hours.mask(None, "lines_t.p0", {}, pd.RangeIndex(2)) is None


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


def test_storage_emits_in_the_solved_hours_only():
    n = _two_buses([60, 120], 2)
    n.add("Carrier", "diesel", co2_emissions=0.5)
    n.add("StorageUnit", "s", bus="b", carrier="diesel", p_nom=10)
    state = _solve(n)
    state["ac_pf_results"]["storage_units_t.p"] = pd.DataFrame(
        {"s": [10.0, 10.0]}, index=n.snapshots
    )

    def frame(n, table, attr, src="lopf"):
        return _result_df(n, table, attr, src, state=state)

    assert compute_emissions(n, "ac_pf", result_df=frame)[
        "total_tCO2"
    ] == pytest.approx(5)


def test_the_emissions_answer_says_what_it_covers(client, site):
    _solved_in(client, _two_buses([60, 120], 2), "em", site)
    client.post("/api/simulation/run_ac_pf")
    _wait_idle(client)
    got = client.get("/api/results/emissions?source=ac_pf").json()
    assert (got["hours"]["solved"], got["hours"]["total"], got["total_tCO2"]) == (
        1,
        2,
        0,
    )
    assert "hours" not in client.get("/api/results/emissions").json()

    _solved_in(client, _two_buses([150], 1), "em0", site)
    client.post("/api/simulation/run_ac_pf")
    _wait_idle(client)
    assert (
        client.get("/api/results/emissions?source=ac_pf").json()["total_tCO2"] is None
    )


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
    box = client.get("/api/results/loadflow-view?source=ac_pf").json()
    assert box["message"].startswith("No AC power flow has run yet. Switch it on")
    with bound_ctx(client):
        fresh = workflow_tools.solve_freshness(PyPSAService.get_active_context())
    book = client.get("/api/results/workbook.xlsx")

    after = _failing_flow(client, monkeypatch)
    assert after["status"] == "completed"
    assert after["condition"] == before["condition"] == "optimal"
    assert after["objective"] == before["objective"]
    with bound_ctx(client):
        ctx = PyPSAService.get_active_context()
        assert workflow_tools.solve_freshness(ctx) == fresh
    assert (
        client.get("/api/results/workbook.xlsx").status_code == book.status_code == 200
    )
    assert client.get("/api/results/ac_pf/status").json() == {
        "available": False,
        "failed": "an internal error; the solver log has the details",
        "failed_internally": True,
    }
    box = client.get("/api/results/loadflow-view?source=ac_pf").json()
    assert box["message"].startswith("The AC power flow failed: an internal error")

    # The same solve can be tried again, and a flow that works clears the failure.
    monkeypatch.undo()
    assert client.post("/api/simulation/run_ac_pf").status_code == 200
    assert _wait_idle(client)["condition"] == "ac_pf_ok"
    assert "failed" not in client.get("/api/results/ac_pf/status").json()


FAILED = {
    "kind": "ac_pf",
    "status": "completed",
    "condition": "optimal",
    "ac_pf_error": "no slack",
}


def test_the_failed_flow_is_still_reported_as_a_failed_job():
    assert flow_failed(FAILED)
    assert not flow_failed(FAILED | {"kind": "lopf"}) and not flow_failed(
        FAILED | {"ac_pf_error": None}
    )
    worker = object()
    expected = {
        "ctx": 1,
        "project": "p",
        "worker": worker,
        "run_id": "r",
        "job_id": "j",
        "started_at": "t",
    }
    read = FAILED | {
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
        solver_state_lock = threading.RLock()
        solver_state = FAILED

    fields = (
        "root project_id run_id kind started_at job_id unsaved_inputs actor_id".split()
    )
    run_evidence.publish_foreground_run(
        dict.fromkeys(fields) | {"solver_kind": "ac_pf"}, Ctx()
    )
    assert sealed["status"] == "failed" and sealed["error"]["message"] == "no slack"


def test_a_power_flow_rule_names_the_failure():
    class Ctx:
        solver_state = FAILED
        network = None

    missing = run_grid_pf.read(Ctx())
    assert missing.code == "ac_pf_failed" and missing.reason.endswith("no slack")


@pytest.mark.parametrize(
    "exc, want",
    [
        (RuntimeError("no slack"), "no slack"),
        (RuntimeError(), "an internal error; the solver log has the details"),
        (KeyError(None), "an internal error; the solver log has the details"),
    ],
)
def test_the_failure_is_said_in_words(exc, want):
    assert flow_error(exc) == want


@pytest.mark.parametrize(
    "state, why",
    [
        ({"condition": "optimal; ac_pf_failed: x"}, "x"),  # a flow chained to its solve
        (FAILED, "no slack"),
        ({"condition": "optimal"}, None),
        ({"condition": "lopf+ac_pf_ok"}, None),
        ({}, None),
    ],
)
def test_the_reason_of_either_flow(state, why):
    assert failure_reason(state) == why
