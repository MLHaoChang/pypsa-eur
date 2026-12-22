# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A solve stopped by a limit is not a result (E8-10).

linopy returns status "ok" when a time or iteration limit stops the solver.
A stopped LP leaves a finite objective that no plan has: 0, or a value below
the true minimum. These tests stop real HiGHS solves and read what the app
shows: the run, the queue, the frontier and both reliability loops.

HiGHS stops at the same point on every machine: a time limit of 1 microsecond
stops it before the first step, `simplex_iteration_limit` after a fixed number
of steps, and `mip_max_improving_sols` at the first feasible plan of a MIP.
"""

import time

import numpy as np
import pandas as pd
import pypsa
import pytest

NO_TIME = {"time_limit": 1e-6}
FEW_STEPS = {"simplex_iteration_limit": 5, "presolve": "off"}
FIRST_PLAN = {"mip_max_improving_sols": 1, "mip_rel_gap": 0.0, "presolve": "off"}
STOPS = [(NO_TIME, "time_limit"), (FEW_STEPS, "iteration_limit")]


def _network(uc: bool = False) -> pypsa.Network:
    """One day, a firm unit too small for the load, six candidates to build."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    n.add("Carrier", "gas")
    n.add("Bus", "b", carrier="AC", country="AA")
    load = np.full(24, 100.0)
    load[18] = 130.0
    load[3:7] = 40.0
    n.add("Load", "l", bus="b", p_set=pd.Series(load, n.snapshots))
    outages = dict(outage_rate_basis="EFORd", mttr_hours=4.0)
    commit = dict(
        committable=True,
        p_min_pu=0.8,
        start_up_cost=500.0,
        up_time_before=0,
        min_up_time=3,
    )
    n.add(
        "Generator",
        "firm",
        bus="b",
        carrier="gas",
        p_nom=60.0,
        marginal_cost=10.0,
        outage_rate_value=0.001,
        **outages,
        **(commit if uc else {}),
    )
    for i in range(6):
        n.add(
            "Generator",
            f"pk{i}",
            bus="b",
            carrier="gas",
            p_nom_extendable=True,
            p_nom_max=15.0,
            capital_cost=7.3e6 * (1 + i * 0.005),
            marginal_cost=250.0,
            outage_rate_value=0.05,
            **outages,
        )
    return n


def _config(client, **cfg) -> None:
    r = client.put(
        "/api/simulation/solver_config",
        json={"solver_name": "highs", "voll": 3000.0, **cfg},
    )
    assert r.status_code == 200, r.text


def _wait(read, busy=("running", "queued", "idle")) -> dict:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        body = read()
        if body and body.get("status") not in busy:
            return body
        time.sleep(0.05)
    raise AssertionError(f"not finished: {body}")


def _run(client) -> dict:
    r = client.post("/api/simulation/run")
    assert r.status_code == 200, r.text
    return _wait(lambda: client.get("/api/simulation/status").json())


# ── the run and the queue ───────────────────────────────────────────────────


@pytest.mark.parametrize("options, word", STOPS)
def test_a_stopped_lp_is_a_failed_run_with_no_cost(
    client, install_network, options, word
):
    install_network(_network())
    _config(client, solver_options=options)
    state = _run(client)
    assert (state["status"], state["condition"], state["objective"]) == (
        "failed",
        word,
        None,
    ), state


@pytest.mark.parametrize("options, word", STOPS)
def test_a_stopped_lp_in_the_queue_fails_and_is_not_saved(
    client, install_network, project_storage_dir, options, word
):
    install_network(_network(), name="stopped")
    r = client.post("/api/projects/stopped", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    _config(client, solver_options=options)
    assert (
        client.post("/api/projects/stopped", params={"force": True}).status_code == 200
    )
    r = client.post("/api/simulation/queue", json={"project_id": "stopped"})
    assert r.status_code in (200, 201, 202), r.text
    jid = r.json().get("id") or r.json()["job"]["id"]

    def job():
        body = client.get("/api/simulation/queue").json()
        rows = body if isinstance(body, list) else body["jobs"]
        return next((j for j in rows if j["id"] == jid), None)

    done = _wait(job)
    assert (done["status"], done["condition"], done.get("objective")) == (
        "failed",
        word,
        None,
    ), done
    saved = pypsa.Network(project_storage_dir("stopped") / "network.nc")
    assert not np.isfinite(getattr(saved, "_objective", None) or np.nan)


# ── the studies ─────────────────────────────────────────────────────────────


def _many_units() -> pypsa.Network:
    """`_network` with five small units to commit: HiGHS stops at its first plan
    under an energy cap and a reserve margin too, before it can prove it."""
    n = _network(uc=True)
    n.generators.loc["firm", "p_nom"] = 12.0
    for i in range(4):
        n.add(
            "Generator",
            f"unit{i}",
            bus="b",
            carrier="gas",
            p_nom=12.0,
            marginal_cost=11.0 + 3 * i,
            committable=True,
            p_min_pu=0.7,
            start_up_cost=400.0 + 150 * i,
            up_time_before=0,
            min_up_time=3 + i,
            outage_rate_value=0.001,
            outage_rate_basis="EFORd",
            mttr_hours=4.0,
        )
    return n


def _study(client, url: str, body: dict) -> dict:
    r = client.post(url, json=body)
    assert r.status_code == 200, r.text
    return _wait(lambda: client.get(url).json(), busy=("running",))


@pytest.mark.parametrize(
    "uc, options, word",
    [
        (False, NO_TIME, "time_limit"),
        (False, FEW_STEPS, "iteration_limit"),
        (True, FIRST_PLAN, "terminated_by_limit"),
    ],
)
def test_a_stopped_frontier_point_has_no_numbers(
    client, install_network, uc, options, word
):
    install_network(_many_units() if uc else _network())
    _config(client, solver_options=options)
    out = _study(client, "/api/results/frontier", {"targets_permyriad": [100.0, 50.0]})
    assert [p["point"] for p in out["points"]] == [None] * 2, out["points"]
    # A MIP's row also names the gap it stopped at.
    assert [p["status"].split(" (gap ")[0] for p in out["points"]] == [word] * 2, out[
        "points"
    ]
    assert all((" (gap " in p["status"]) == uc for p in out["points"]), out["points"]


LOOPS = ["/api/results/coupling_loop", "/api/results/margin_loop"]


@pytest.mark.parametrize("url", LOOPS)
@pytest.mark.parametrize(
    "uc, options, word",
    [
        (False, NO_TIME, "time_limit"),
        (True, FIRST_PLAN, "terminated_by_limit"),
    ],
)
def test_a_stopped_loop_round_is_neither_sampled_nor_an_answer(
    client, install_network, url, uc, options, word
):
    install_network(_many_units() if uc else _network())
    _config(client, solver_options=options)
    out = _study(
        client, url, {"target_lole_h": 5.0, "draws": 500, "seed": 5, "max_solves": 3}
    )
    assert out["status"] not in ("met", "unreachable"), out
    assert out["iterations"], out
    for row in out["iterations"]:
        assert row.get("mc") is None and row.get("cost_eur") is None, row
    assert word in str(out["iterations"][0]), out["iterations"]
    # A larger budget can't help when no solve finished: the verdict names the limit in plain words.
    assert "No solve in this search gave a plan" in out["verdict"], out["verdict"]
    says = {
        "time_limit": "hit the time limit",
        "terminated_by_limit": "stopped at a solver limit",
    }[word]
    assert says in out["verdict"] and word not in out["verdict"], out["verdict"]
    assert "Raise max_solves" not in out["verdict"], out["verdict"]
    assert "limit in the solver settings" in out["verdict"], out["verdict"]
    assert out["unsolved"] == "no_result", out


# ── every path of the main run ──────────────────────────────────────────────


def _flat(uc: bool = False, sized: bool = False) -> pypsa.Network:
    """Eight hours on fixed units (``sized``: one to size), solvable in any window."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=8, freq="h"))
    n.add("Carrier", "gas")
    n.add("Bus", ["a", "b"], carrier="AC", v_nom=110.0)
    for name in ("l1", "l2"):
        n.add("Line", name, bus0="a", bus1="b", x=0.1, r=0.01, s_nom=500.0)
    n.add(
        "Load", "l", bus="b", p_set=pd.Series(np.linspace(40.0, 110.0, 8), n.snapshots)
    )
    n.add(
        "Generator",
        "cheap",
        bus="a",
        carrier="gas",
        p_nom=60.0,
        marginal_cost=10.0,
        **(
            dict(committable=True, p_min_pu=0.5, start_up_cost=100.0, up_time_before=0)
            if uc
            else {}
        ),
    )
    n.add(
        "Generator",
        "dear",
        bus="b",
        carrier="gas",
        p_nom=120.0,
        marginal_cost=50.0,
        p_nom_extendable=sized,
        p_nom_max=200.0,
        capital_cost=1000.0 if sized else 0.0,
    )
    return n


def _periods(sized: bool, uc: bool = False) -> pypsa.Network:
    n = _flat(uc, sized)
    hours = n.snapshots
    load = n.loads_t.p_set["l"].to_numpy()
    n.set_snapshots(
        pd.MultiIndex.from_product([[2030, 2040], hours], names=["period", "timestep"])
    )
    n.investment_periods = [2030, 2040]
    n.loads_t.p_set["l"] = np.tile(load, 2)
    for c in ("generators", "lines"):
        getattr(n, c)["build_year"] = 2030
        getattr(n, c)["lifetime"] = 40.0
    return n


MULTI = dict(
    multi_investment_periods=True,
    investment_periods=[2030, 2040],
    solve_strategy="myopic",
    voll=0.0,
)
ROLLING = dict(solve_strategy="rolling", rolling_horizon=2, rolling_overlap=0)
PATHS = {
    "full": (_flat, {}),
    "sclopf": (_flat, dict(sclopf=True, sclopf_include_all_lines=True)),
    "rolling": (_flat, ROLLING),
    "operational": (_flat, dict(ROLLING, fixed_sizes="nameplate")),
    "myopic_sized": (lambda uc=False: _periods(True, uc), MULTI),
    "myopic_fixed": (lambda uc=False: _periods(False, uc), MULTI),
}


def _solve_path(reset, path: str, uc: bool = False, **cfg):
    from tests.test_fixed_sizes import _install, _solve

    build, settings = PATHS[path]
    n = _install(build(uc=uc))
    status, condition, state, lines = _solve(n, **{**settings, **cfg})
    return n, status, condition, state, lines


def _nothing_published(state: dict) -> None:
    """What a finished run hands to the results and the studies is absent."""
    for key in ("last_solve_settings", "adequacy_report", "last_lost_load"):
        assert not state.get(key), (key, state[key])


@pytest.fixture
def stop_solve(monkeypatch):
    """``stop_solve(k)``: the k-th solve of the run ends "ok"/``word``. The
    solve itself is real, so its objective is finite, as a stopped one's is."""
    from pypsa.optimization.optimize import OptimizationAccessor

    def install(
        which: int,
        method: str = "__call__",
        word: str = "time_limit",
        status: str = "ok",
    ):
        real, calls = getattr(OptimizationAccessor, method), []

        def stopped(self, *args, **kwargs):
            out = real(self, *args, **kwargs)
            calls.append(out)
            return (status, word) if len(calls) == which else out

        monkeypatch.setattr(OptimizationAccessor, method, stopped)
        return calls

    return install


@pytest.mark.parametrize("path", PATHS)
def test_each_path_finishes_without_a_stop(reset_backend, path):
    """The control: the same networks solve, so only the stop fails them."""
    _, status, condition, state, lines = _solve_path(reset_backend, path)
    assert (status, condition) == ("ok", "optimal"), state
    assert not any("so there is no result" in line for line in lines), lines


@pytest.mark.parametrize("path", PATHS)
def test_a_really_stopped_lp_fails_on_each_path(reset_backend, path):
    _, status, condition, state, lines = _solve_path(
        reset_backend,
        path,
        solver_options={"simplex_iteration_limit": 1, "presolve": "off"},
    )
    assert status == "warning", (status, condition)
    assert "iteration_limit" in condition
    _nothing_published(state)


# The operational run first solves its full-horizon reference, then the windows.
@pytest.mark.parametrize(
    "path, which, named",
    [
        ("rolling", 2, "window 2"),
        ("operational", 3, "window 2"),
        ("myopic_sized", 1, "period 2030"),
        ("myopic_sized", 2, "period 2040"),
        ("myopic_fixed", 2, "period 2040"),
    ],
)
def test_one_stopped_lp_solve_fails_the_run_and_is_named(
    reset_backend, stop_solve, path, which, named
):
    stop_solve(which)
    _, status, condition, state, lines = _solve_path(reset_backend, path)
    assert status == "warning" and "time_limit" in condition, (status, condition)
    _nothing_published(state)
    assert named in condition, (condition, lines)


@pytest.mark.parametrize("path", ["myopic_sized", "myopic_fixed"])
def test_an_infeasible_period_is_not_called_stopped(reset_backend, stop_solve, path):
    stop_solve(1, word="infeasible", status="warning")
    _, status, condition, _, lines = _solve_path(reset_backend, path)
    assert (status, condition) == ("warning", "infeasible")
    assert not any("was stopped" in line for line in lines), lines


@pytest.mark.parametrize("a_later_one_stops", [False, True])
def test_an_infeasible_first_window_is_what_the_run_reports(
    reset_backend, stop_solve, a_later_one_stops
):
    stop_solve(1, word="infeasible", status="warning")
    if a_later_one_stops:
        stop_solve(3)
    _, status, condition, _, lines = _solve_path(reset_backend, "rolling")
    assert (status, condition) == ("warning", "infeasible"), lines


def test_a_failed_window_is_not_counted_as_a_stopped_plan(reset_backend, stop_solve):
    from services.solver.operational_gap import GAP_KEY

    stop_solve(3)  # the reference, then the second window, an LP
    n, *_ = _solve_path(reset_backend, "operational")
    windows = n.meta[GAP_KEY]["windows"]
    assert windows["failed"] == 1 and "stopped" not in windows, windows


def _short() -> pypsa.Network:
    """`_flat` with less capacity than the load, so an hour sheds at the price
    of unserved energy, and a carrier the CO2 limit counts."""
    n = _flat()
    n.generators.loc["dear", "p_nom"] = 20.0
    n.carriers.loc["gas", "co2_emissions"] = 0.2
    return n


@pytest.mark.parametrize("stops", [False, True])
def test_a_stopped_lp_publishes_no_shedding_and_no_co2_price(
    reset_backend, stop_solve, stops
):
    """The solve is real, so the slack generators and the CO2 row carry values:
    the control publishes them, the stopped twin may not."""
    from tests.test_fixed_sizes import _install, _solve

    if stops:
        stop_solve(1)
    status, condition, state, _ = _solve(
        _install(_short()), voll=3000.0, co2_limit_t_per_yr=1.0
    )
    assert (status, condition) == (
        ("warning", "time_limit") if stops else ("ok", "optimal")
    )
    row = state["last_co2_cap"]["rows"][0]
    if stops:
        _nothing_published(state)
        assert (row["mu"], row["shadow_price_eur_per_t"]) == (None, None)
    else:
        assert state["last_lost_load"]["lost_load_total_mwh"] > 0
        assert row["mu"] and row["shadow_price_eur_per_t"] > 0


@pytest.mark.parametrize(
    "path, method", [("full", "__call__"), ("sclopf", "optimize_security_constrained")]
)
def test_one_stopped_lp_solve_fails_a_single_solve(
    reset_backend, stop_solve, path, method
):
    stop_solve(1, method)
    _, status, condition, state, lines = _solve_path(reset_backend, path)
    assert (status, condition) == ("warning", "time_limit")
    _nothing_published(state)
    assert any("Solver stopped (time_limit)" in line for line in lines), lines


# "myopic_sized" sizes in its first period and only dispatches in its second:
# two different solve calls. The operational run solves its reference first.
@pytest.mark.parametrize(
    "path, which, total, unit",
    [
        ("rolling", 2, 4, "window"),
        ("operational", 3, 4, "window"),
        ("myopic_sized", 1, 2, "period"),
        ("myopic_sized", 2, 2, "period"),
        ("myopic_fixed", 2, 2, "period"),
    ],
)
def test_a_run_with_one_stopped_mip_solve_completes_and_never_reads_optimal(
    reset_backend, stop_solve, path, which, total, unit
):
    calls = stop_solve(which)
    _, status, condition, state, _ = _solve_path(reset_backend, path, uc=True)
    assert len(calls) == total + (path == "operational")
    assert (status, condition) == (
        "ok",
        f"time_limit: 1 of {total} {unit}s stopped before the optimum",
    )
    assert state["last_solve_settings"], state


@pytest.mark.parametrize("stops", [False, True])
def test_the_operational_gap_counts_the_windows_a_limit_stopped(
    reset_backend, stop_solve, stops
):
    from services.solver.operational_gap import GAP_KEY, well_formed

    if stops:
        stop_solve(3)  # the reference, then the second window
    n, *_ = _solve_path(reset_backend, "operational", uc=True)
    record = n.meta[GAP_KEY]
    assert well_formed(record)
    assert record["windows"] == {
        "total": 4,
        "solved": 4,
        "failed": 0,
        "failed_index": None,
        **({"stopped": 1} if stops else {}),
    }


@pytest.mark.parametrize("word", ["time_limit", "suboptimal"])
def test_a_stopped_full_horizon_reference_gives_no_gap(reset_backend, stop_solve, word):
    from services.solver.operational_gap import GAP_KEY

    stop_solve(1, word=word)
    n, status, condition, _, _ = _solve_path(reset_backend, "operational", uc=True)
    assert (status, condition) == ("ok", "optimal")
    assert n.meta[GAP_KEY]["reference"] == {
        "status": "warning",
        "condition": word,
    }


@pytest.mark.parametrize("word", ["time_limit", "suboptimal"])
def test_the_binary_check_needs_two_optima(stop_solve, word):
    from services.solver import process_uc
    from services.solver_service import SolverConfig
    from tests.test_process_uc_solve_path import _process_net

    n = _process_net()
    n.optimize(solver_name="highs", linearized_unit_commitment=True)
    assert process_uc.binary_check(n, SolverConfig())["status"] == "ok"
    stop_solve(1, word=word)
    check = process_uc.binary_check(n, SolverConfig())
    (row,) = check["periods"]
    assert (check["status"], row["status"], row["pct"]) == (
        "unverified",
        "unverified",
        None,
    )
    assert word in row["reason"] and word in check["message"], check


@pytest.mark.parametrize("word", ["time_limit", "suboptimal"])
def test_the_cost_of_islanding_needs_two_optima(stop_solve, word):
    from services.solver import island

    n = _flat()
    sidecar = {"requirements": {"scenarios": []}}
    finished = island.island_study(n, sidecar)["variants"]["baseline"]
    assert finished["status"] == "ok" and finished["objective"] > 0
    stop_solve(1, word=word)
    assert island.island_study(n, sidecar)["variants"]["baseline"] == {
        "status": "warning",
        "condition": word,
        "objective": None,
    }


def test_a_stopped_mip_completes_in_the_main_run(client, install_network):
    install_network(_network(uc=True))
    _config(client, solver_options=FIRST_PLAN)
    state = _run(client)
    assert (state["status"], state["condition"]) == (
        "completed",
        "terminated_by_limit",
    ), state
    assert state["objective"] > 0


# ── a finished solve is unchanged (T10) ─────────────────────────────────────


@pytest.mark.parametrize("uc", [False, True])
def test_a_generous_limit_changes_nothing(reset_backend, uc):
    from tests.test_fixed_sizes import _install, _solve

    seen = []
    for options in ({}, {"time_limit": 600.0}):
        n = _install(_network(uc))
        status, condition, state, _ = _solve(n, voll=3000.0, solver_options=options)
        seen.append(
            (
                status,
                condition,
                bool(state["last_solve_settings"]),
                float(n.objective),
                n.generators_t.p.copy(),
                n.generators.p_nom_opt.copy(),
            )
        )
    a, b = seen
    assert a[:3] == b[:3] == ("ok", "optimal", True)
    assert a[3] == pytest.approx(b[3])
    pd.testing.assert_frame_equal(a[4], b[4])
    pd.testing.assert_series_equal(a[5], b[5])


# ── the one check the studies use (T6) ──────────────────────────────────────


class _Mip:
    """A network whose kept HiGHS model reports the gap it stopped at."""

    class model:  # noqa: N801
        class solver_model:  # noqa: N801
            @staticmethod
            def getInfo():
                return type("Info", (), {"mip_gap": 0.314159})


@pytest.mark.parametrize(
    "condition",
    ["optimal", "ok", "lopf+ac_pf_ok", "optimal; ac_pf_failed: did not converge", None],
)
def test_a_finished_solve_is_kept_by_the_studies(condition):
    from services.adequacy.sweep import refuse_stopped

    sink = {"objective": 1.0}
    assert refuse_stopped(_Mip(), "ok", condition, sink) == ("ok", condition)
    assert sink == {"objective": 1.0}


@pytest.mark.parametrize(
    "condition",
    ["time_limit", "iteration_limit", "terminated_by_limit", "suboptimal", "imprecise"],
)
def test_an_unfinished_solve_is_refused_with_its_gap_and_no_figures(condition):
    from services.adequacy.sweep import refuse_stopped

    sink = {"objective": 1.0, "adequacy_report": {"cost": {}}}
    assert refuse_stopped(_Mip(), "ok", condition, sink) == (
        "warning",
        f"{condition} (gap 0.314)",
    )
    assert sink == {}


def test_a_run_of_several_solves_is_refused_without_the_last_ones_gap():
    from services.adequacy.sweep import refuse_stopped

    word = "time_limit: 1 of 4 windows stopped before the optimum"
    assert refuse_stopped(_Mip(), "ok", word, {}) == ("warning", word)
    assert refuse_stopped(object(), "ok", "time_limit", {}) == ("warning", "time_limit")


def test_a_failed_solve_passes_through_the_check():
    from services.adequacy.sweep import refuse_stopped

    sink = {"validation_report": []}
    assert refuse_stopped(_Mip(), "warning", "infeasible", sink) == (
        "warning",
        "infeasible",
    )
    assert sink == {"validation_report": []}


# ── each study's own solve ──────────────────────────────────────────────────


@pytest.fixture
def studies_stop(monkeypatch):
    """Every solve of a study runs for real and then reads as a MIP stopped with a plan."""
    from services import solver_service

    real = solver_service.run_simulation

    def stopped(*args, **kwargs):
        status, _ = real(*args, **kwargs)
        assert status == "ok"
        return "ok", "terminated_by_limit"

    monkeypatch.setattr(solver_service, "run_simulation", stopped)


def _call(study, n, cfg, **kw):
    import queue
    import threading

    from services.pypsa_service import PyPSAService

    PyPSAService.set_network(n)
    return study(
        n,
        cfg,
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        **kw,
    )


def _refused(row, *figures):
    assert row["status"] == "warning" and row["condition"].startswith(
        "terminated_by_limit"
    ), row
    assert {f: row[f] for f in figures} == dict.fromkeys(figures), row


def test_the_lever_table_refuses_a_stopped_plan(reset_backend, studies_stop):
    from models.energy_hub import AvailabilityTarget
    from services.adequacy import levers
    from services.solver_service import SolverConfig
    from tests.test_energy_hub_levers import _off_grid_network

    table = _call(
        levers.compare_lever_scenarios,
        _off_grid_network(),
        SolverConfig(voll=1000.0, ens_cap_permyriad=1000.0),
        kind="storage_duration",
        values=(4.0,),
        availability=AvailabilityTarget(ens_cap_permyriad=1000.0),
    )
    _refused(
        table["options"][0], "cost_at_target_eur", "achieved_ens_mwh", "meets_target"
    )
    assert table["comparable_solved"] == 0


def test_the_redundancy_table_refuses_a_stopped_plan(reset_backend, studies_stop):
    from models.energy_hub import AvailabilityTarget
    from services.adequacy import redundancy
    from services.solver_service import SolverConfig
    from tests.test_energy_hub_redundancy import _network as hub

    table = _call(
        redundancy.compare_redundancy_scenarios,
        hub(),
        SolverConfig(voll=150.0, ens_cap_permyriad=1000.0),
        scenarios=("base",),
        availability=AvailabilityTarget(ens_cap_permyriad=1000.0),
    )
    _refused(
        table["options"][0], "cost_at_target_eur", "achieved_ens_mwh", "meets_target"
    )


def _island():
    from models.energy_hub import DtcConfig

    return DtcConfig(
        critical_bus_ids=["crit"],
        critical_load_ids=["critical"],
        islanding_contingencies=["import_poc"],
    )


def test_the_island_stress_table_refuses_a_stopped_dispatch(
    reset_backend, studies_stop
):
    from services.adequacy import dtc
    from services.solver_service import SolverConfig
    from tests.test_energy_hub_dtc import _weak_network

    table = _call(
        dtc.run_dtc_stress, _weak_network(), SolverConfig(voll=500.0), dtc=_island()
    )
    _refused(
        table["contingencies"][0], "critical_unserved_mwh", "noncritical_unserved_mwh"
    )
    assert table["comparable_solved"] == 0


def test_the_island_planning_table_refuses_a_stopped_plan(reset_backend, studies_stop):
    from services.adequacy import dtc
    from services.solver_service import SolverConfig
    from tests.test_energy_hub_dtc_planning import _planning_network

    table = _call(
        dtc.run_dtc_planning,
        _planning_network(),
        SolverConfig(voll=500.0, ens_cap_permyriad=500.0),
        dtc=_island(),
    )
    _refused(
        table["contingencies"][0],
        "cost_at_target_eur",
        "achieved_ens_mwh",
        "built_p_nom_mw",
    )


def test_the_energy_hub_study_fails_on_a_stopped_plan(reset_backend, studies_stop):
    import queue
    import threading

    from models.energy_hub import AvailabilityTarget, default_strong_grid_pack
    from services.adequacy import eh_study
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig
    from tests.test_energy_hub_study import _ens_bind_network

    n = _ens_bind_network()
    pack = default_strong_grid_pack().model_copy(
        update={"availability": AvailabilityTarget(ens_cap_permyriad=1000.0)}
    )
    PyPSAService.set_network(n)
    report = eh_study.run_eh_study(
        n,
        pack,
        SolverConfig(voll=150.0, ens_cap_permyriad=1000.0),
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        stages=("apply_pack", "ens_solve", "assemble"),
    )
    assert report.completeness["cost"] == "not_established"
    assert "terminated_by_limit" in str(report.model_dump())
    assert report.achieved_ens_permyriad is None


def test_the_outage_sweep_refuses_a_stopped_base(reset_backend, studies_stop):
    import threading

    from services.adequacy.sweep import run_contingency_sweep
    from services.solver_service import SolverConfig

    with pytest.raises(
        RuntimeError, match="base operational solve failed: terminated_by_limit"
    ):
        run_contingency_sweep(
            _flat(), threading.Lock(), SolverConfig(voll=3000.0), [], restore_base=False
        )


def test_a_stopped_outage_row_has_no_severity(reset_backend, monkeypatch):
    import threading

    from services import solver_service
    from services.adequacy.sweep import run_contingency_sweep
    from services.solver_service import SolverConfig

    real, calls = solver_service.run_simulation, []

    def stopped(*args, **kwargs):
        calls.append(real(*args, **kwargs))
        return calls[-1] if len(calls) == 1 else ("ok", "time_limit")

    monkeypatch.setattr(solver_service, "run_simulation", stopped)
    out = run_contingency_sweep(
        _flat(),
        threading.Lock(),
        SolverConfig(voll=3000.0),
        [{"id": "none", "mutate": lambda n: lambda: None}],
        restore_base=False,
    )
    row = out["contingencies"]["none"]
    assert (row["status"], row["eue_mwh"], row["delta_eue_mwh"]) == (
        "warning",
        None,
        None,
    )


def test_a_stopped_relaxed_round_of_the_sizing_loop_is_no_round():
    """The project's MIP time limit also reaches the relaxed inner rounds, which are LPs."""
    from services.adequacy.sizing_loop_runner import run_sizing
    from tests.test_sizing_loop_uc import _config, _inputs, _uc_net

    out = run_sizing(
        _uc_net(),
        _config(mip_time_limit_s=1e-6),
        _inputs(reduce=True, uc_inner="relaxed"),
    )
    assert out["status"] == "failed", out
    assert (out["final"]["status"], out["final"]["condition"]) == (
        "warning",
        "time_limit",
    )
    assert out["final"].get("cost_eur") is None and out["sheet"] is None
    assert out["verdict"] == (
        "Failed: round 1 hit the time limit before it finished, so it has no result. Raise or remove "
        "the time limit in the solver settings and run the sizing loop again."
    )


@pytest.mark.parametrize(
    "basis, who",
    [
        ("full_year", "the full-year solve"),
        ("library_sizes", "the solve at the library sizes"),
        ("reduced", "round 3"),
    ],
)
def test_a_stopped_sizing_solve_is_named(basis, who):
    from services.adequacy.sizing_loop_runner import _label_uc
    from tests.test_sizing_loop_uc import _config, _inputs

    final = {
        "round": 3,
        "basis": basis,
        "status": "warning",
        "condition": "time_limit",
    }
    out = {"status": "failed", "verdict": "x", "final": final, "iterations": [final]}
    _label_uc(out, _inputs(), _config())
    assert out["verdict"].startswith(
        f"Failed: {who} hit the time limit before it finished, so it has no result."
    )


# ── the search controller and its words ─────────────────────────────────────


def _loop(outcome, **kw):
    from services.adequacy.coupling import run_coupling_loop

    def solve_at(eps):
        status, condition = outcome(eps)
        return {"status": status, "condition": condition}

    def evaluate():
        raise AssertionError("a plan that did not solve was sampled")

    return run_coupling_loop(
        solve_at, evaluate, target_lole_h=3.0, eps0=10.0, max_solves=4, **kw
    )


def test_an_infeasible_value_after_an_unsolved_one_proves_nothing():
    """The two looser values were never solved, so "unreachable" is not known."""
    out = _loop(lambda eps: ("warning", "infeasible" if eps < 1.0 else "time_limit"))
    assert [r["condition"] for r in out["iterations"]][:3] == [
        "time_limit",
        "time_limit",
        "infeasible",
    ]
    assert out["status"] == "budget_exhausted"


def test_a_miss_after_an_unsolved_value_restores_the_proof(monkeypatch):
    from services.adequacy.coupling import run_coupling_loop

    def solve_at(eps):
        status, condition = (
            ("warning", "time_limit")
            if eps > 5.0
            else ("ok", "optimal")
            if eps > 2.0
            else ("warning", "infeasible")
        )
        return {
            "status": status,
            "condition": condition,
            "cost_eur": 1.0,
            "ens_mwh": 5.0,
            "cap_mwh": 5.0,
            "binding": "system_cap",
        }

    metrics = {
        "lole_hours": 50.0,
        "lole_ci": (45.0, 55.0),
        "eue_mwh": 9.0,
        "n_samples": 500,
        "event_h": 0.1,
    }
    monkeypatch.setattr("services.adequacy.coupling.SEARCH_TOLERANCE", 0.1)
    out = run_coupling_loop(
        solve_at, lambda: ("h", metrics), target_lole_h=3.0, eps0=10.0, max_solves=8
    )
    assert out["status"] == "unreachable" and out["proof"] == "bracket_closed"


def test_a_power_flow_after_a_stopped_mip_keeps_the_limit(
    reset_backend, stop_solve, monkeypatch
):
    from services import ac_pf_service
    from services.adequacy.sweep import restore_is_clean

    monkeypatch.setattr(ac_pf_service, "run_ac_pf_stage", lambda *_: {})
    _, status, condition, _, _ = _solve_path(
        reset_backend, "full", uc=True, run_ac_pf_after_lopf=True
    )
    assert (status, condition) == ("ok", "lopf+ac_pf_ok")
    stop_solve(1)
    _, status, condition, _, _ = _solve_path(
        reset_backend, "full", uc=True, run_ac_pf_after_lopf=True
    )
    assert (status, condition) == ("ok", "time_limit; ac_pf_ok")
    assert not restore_is_clean(condition)


def test_a_search_that_stops_early_does_not_say_its_budget_was_spent(monkeypatch):
    """The range closes between a miss and values that did not solve."""
    from services.adequacy.coupling import (
        nothing_solved_copy,
        run_coupling_loop,
        unsolved_end,
    )

    def solve_at(eps):
        status, condition = (
            ("ok", "optimal")
            if eps > 9.8
            else ("warning", "time_limit")
            if eps > 7.0
            else ("warning", "infeasible")
        )
        return {
            "status": status,
            "condition": condition,
            "cost_eur": 1.0,
            "ens_mwh": 5.0,
            "cap_mwh": 5.0,
            "binding": "system_cap",
        }

    metrics = {
        "lole_hours": 50.0,
        "lole_ci": (45.0, 55.0),
        "eue_mwh": 9.0,
        "n_samples": 500,
        "event_h": 0.1,
    }
    monkeypatch.setattr("services.adequacy.coupling.SEARCH_TOLERANCE", 0.2)
    out = run_coupling_loop(
        solve_at, lambda: ("h", metrics), target_lole_h=3.0, eps0=10.0, max_solves=8
    )
    assert out["status"] == "budget_exhausted" and out["solves_used"] == 5
    text = nothing_solved_copy(out["iterations"], 8)
    assert "stopped after 5 of 8 solves" in text and "2 of them did not finish" in text
    assert "hit the time limit" in text and "budget does not help" in text
    assert unsolved_end(out["iterations"], 8) == "not_decided"
    # With every solve spent, the caller's own words about the budget are right.
    assert nothing_solved_copy(out["iterations"], 5) is None
    assert unsolved_end(out["iterations"], 5) is None


def test_a_search_without_rows_has_no_unsolved_end():
    from services.adequacy.coupling import nothing_solved_copy, unsolved_end

    assert unsolved_end(None) is None and nothing_solved_copy(None) is None


def test_an_infeasible_first_value_is_still_unreachable():
    assert _loop(lambda _: ("warning", "infeasible"))["status"] == "unreachable"


@pytest.mark.parametrize(
    "rows, says",
    [
        ([], None),
        ([("ok", "optimal"), ("warning", "time_limit")], None),
        ([("warning", "infeasible")], None),
        (
            [("warning", "time_limit"), ("error", "infeasible: x")],
            "1 of 2 did not finish",
        ),
        (
            [("warning", "validation_failed")],
            "ended with: validation_failed. Fix that first",
        ),
        ([("error", None)], "ended with: error. Fix that first"),
        ([("warning", "time_limit")], "(1 of 1 did not finish)"),
        ([("warning", "terminated_by_limit (gap 0.3)")], "Raise or remove that limit"),
    ],
)
def test_the_words_when_no_solve_gave_a_plan(rows, says):
    from services.adequacy.coupling import nothing_solved_copy

    text = nothing_solved_copy([{"solve_status": s, "condition": c} for s, c in rows])
    assert text is None if says is None else says in text
    if text and "limit" not in str(rows):
        assert "limit" not in text


# ── LP or MIP, read from the solved model (T3) ──────────────────────────────


def _model(objective, *, kind=None):
    """A solved network's stand-in: a linopy model with one variable of ``kind``."""
    import types

    import linopy

    m = linopy.Model()
    m.add_variables(lower=1, upper=5, name="x", **({kind: True} if kind else {}))
    return types.SimpleNamespace(model=m, objective=objective)


@pytest.mark.parametrize(
    "kind, objective, status",
    [
        ("binary", 1.0, "ok"),
        ("integer", 1.0, "ok"),
        ("semi_continuous", 1.0, "ok"),
        (None, 1.0, "warning"),
        ("integer", float("nan"), "warning"),
        ("integer", None, "warning"),
    ],
)
@pytest.mark.parametrize(
    "limit", ["time_limit", "iteration_limit", "terminated_by_limit"]
)
def test_only_a_mip_with_a_plan_survives_a_stop(kind, objective, status, limit):
    from services.solver import stopped

    if kind == "binary":
        import linopy

        n = _model(objective)
        n.model = linopy.Model()
        n.model.add_variables(binary=True, name="x")
    else:
        n = _model(objective, kind=kind)
    assert stopped.judge(n, "ok", limit) == (status, limit)
    assert stopped.judge(n, "ok", "optimal") == ("ok", "optimal")
    assert stopped.judge(n, "ok", "suboptimal") == ("ok", "suboptimal")


def test_a_failed_status_is_never_rewritten():
    from services.solver import stopped

    assert stopped.judge(_model(None), "error", "time_limit") == ("error", "time_limit")
    assert stopped.optimum_only("error", "infeasible") == ("error", "infeasible")


def test_the_window_judge_can_be_copied():
    """Copy and pickle look attributes up before `__init__` has set any."""
    import copy

    from services.solver.stopped import WindowJudge

    assert copy.copy(WindowJudge(None, len)).windows == 0


def test_a_stop_without_a_readable_model_is_a_failure():
    import types

    from services.solver import stopped

    assert stopped.judge(types.SimpleNamespace(objective=1.0), "ok", "time_limit") == (
        "warning",
        "time_limit",
    )
    assert (
        stopped.judge(
            types.SimpleNamespace(objective=1.0, model=None), "ok", "time_limit"
        )[0]
        == "warning"
    )


# ── the solvers that compare two optima ─────────────────────────────────────


@pytest.mark.parametrize(
    "condition, status",
    [
        ("time_limit", "warning"),
        ("terminated_by_limit", "warning"),
        ("optimal", "ok"),
        ("ok", "ok"),
        ("suboptimal", "warning"),
        ("imprecise", "warning"),
    ],
)
def test_a_solve_compared_with_another_must_be_an_optimum(condition, status):
    from services.solver import stopped

    assert stopped.optimum_only("ok", condition) == (status, condition)


@pytest.mark.parametrize(
    "word, category",
    [
        ("time_limit", "time_limit"),
        ("iteration_limit", "iteration_limit"),
        ("terminated_by_limit", "solver_limit"),
    ],
)
def test_each_limit_has_its_own_failure_words(word, category):
    from services.failure_taxonomy import classify_failure

    assert classify_failure("warning", word)["category"] == category
