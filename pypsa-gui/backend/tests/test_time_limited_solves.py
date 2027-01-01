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
from pathlib import Path

import numpy as np
import pandas as pd
import pypsa
import pytest

NO_TIME = {"time_limit": 1e-6}
FEW_STEPS = {"simplex_iteration_limit": 5, "presolve": "off"}
FIRST_PLAN = {"mip_max_improving_sols": 1, "mip_rel_gap": 0.0, "presolve": "off"}
STOPS = [(NO_TIME, "time_limit"), (FEW_STEPS, "iteration_limit")]
BACKEND = Path(__file__).resolve().parent.parent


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
    stop_solve(which, status="warning")  # no valid plan in hand (E1-56)
    _, status, condition, state, lines = _solve_path(reset_backend, path)
    assert status == "warning" and "time_limit" in condition, (status, condition)
    _nothing_published(state)
    # The condition is the solver's word (E1-56); the log says where.
    assert any(named in line for line in [condition, *lines]), (condition, lines)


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

    stop_solve(3, status="warning")  # the reference, then the second window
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
        stop_solve(1, status="warning")  # no valid plan in hand (E1-56)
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
    stop_solve(1, method, status="warning")  # no valid plan in hand (E1-56)
    _, status, condition, state, lines = _solve_path(reset_backend, path)
    assert (status, condition) == ("warning", "time_limit")
    _nothing_published(state)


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


@pytest.mark.parametrize(
    "all_ring_solves_stop, condition",
    [
        (True, "time_limit: 1 of 2 periods stopped before the optimum"),
        (False, "optimal"),
    ],
    ids=["repeated-stops", "intermediate-stop"],
)
def test_myopic_counts_the_retained_ring_outcome(
    client, install_network, monkeypatch, all_ring_solves_stop, condition
):
    from pypsa.optimization.optimize import OptimizationAccessor

    from services.solver import built_rings
    from tests.test_built_rings import _ring

    n = _ring()
    n.set_investment_periods(MULTI["investment_periods"])
    n.loads_t.p_set["use"] = [150.0, 90.0, 170.0, 90.0]
    n.lines["lifetime"] = n.generators["lifetime"] = 100.0
    n.lines["build_year"] = n.generators["build_year"] = 2030
    install_network(n)

    real = OptimizationAccessor.__call__
    ring_conditions = []

    def solve(self, *args, **kwargs):
        status, word = real(self, *args, **kwargs)
        if kwargs["snapshots"][0][0] == 2030:
            # The second solve prices the originally entered impedances. The
            # lower bound is already proven and the final plan can be optimal.
            if word == "optimal" and (
                all_ring_solves_stop or len(ring_conditions) == 1
            ):
                word = "time_limit"
            ring_conditions.append(word)
        return status, word

    monkeypatch.setattr(OptimizationAccessor, "__call__", solve)
    _config(client, **MULTI)
    state = _run(client)

    (period,) = n.meta[built_rings.META_KEY]
    assert period == "2030" and len(ring_conditions) > 2
    if all_ring_solves_stop:
        assert ring_conditions.count("time_limit") > 1
    else:
        assert ring_conditions.count("time_limit") == 1
        assert ring_conditions[-1] == "optimal"
    assert (state["status"], state["condition"]) == ("completed", condition), state
    assert state["objective"] > 0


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
    stopped_one = island.island_study(n, sidecar)["variants"]["baseline"]
    assert (stopped_one["status"], stopped_one["objective"]) == ("not_checked", None)
    assert stopped_one["condition"] == word and stopped_one["reason"]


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


def test_a_relaxed_round_stopped_with_a_plan_in_hand_is_no_round_either(stop_solve):
    """E1-56 keeps such a plan "ok"; the loop compares its rounds, so it refuses it."""
    from services.adequacy.sizing_loop_runner import run_sizing
    from tests.test_sizing_loop_uc import _config, _inputs, _uc_net

    stop_solve(1)
    out = run_sizing(_uc_net(), _config(), _inputs(reduce=True, uc_inner="relaxed"))
    assert out["status"] == "failed", out
    assert (out["final"]["status"], out["final"]["condition"]) == (
        "warning",
        "time_limit",
    )
    assert out["final"].get("cost_eur") is None and out["sheet"] is None
    assert out["verdict"].startswith("Failed: round 1 hit the time limit")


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


def _loop(outcomes, **kw):
    from services.adequacy.coupling import run_coupling_loop

    seen = iter(outcomes)

    def solve_at(_eps):
        status, condition = next(seen)
        return {"status": status, "condition": condition}

    def evaluate():
        raise AssertionError("a plan that did not solve was sampled")

    return run_coupling_loop(
        solve_at, evaluate, target_lole_h=3.0, eps0=10.0, max_solves=4, **kw
    )


def test_an_infeasible_value_after_an_unsolved_one_proves_nothing():
    """The margin loop's case: two stopped solves, then a value past the lever's
    range. The looser two were never solved, so "unreachable" is not known."""
    out = _loop(
        [
            ("warning", "time_limit"),
            ("warning", "time_limit"),
            ("error", "infeasible: out of lever"),
        ]
    )
    assert out["status"] == "budget_exhausted" and len(out["iterations"]) == 3


def test_a_miss_after_an_unsolved_value_restores_the_proof():
    from services.adequacy.coupling import run_coupling_loop

    seen = iter(
        [("warning", "time_limit"), ("ok", "optimal"), ("warning", "infeasible")]
    )

    def solve_at(_eps):
        status, condition = next(seen)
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
    out = run_coupling_loop(
        solve_at, lambda: ("h", metrics), target_lole_h=3.0, eps0=10.0, max_solves=4
    )
    assert out["status"] == "unreachable"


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


def test_a_search_that_stops_early_does_not_say_its_budget_was_spent():
    """A miss, a tighter value that did not solve, then an infeasible one."""
    from services.adequacy.coupling import (
        nothing_solved_copy,
        run_coupling_loop,
        unsolved_end,
    )

    seen = iter(
        [("ok", "optimal"), ("warning", "time_limit"), ("warning", "infeasible")]
    )

    def solve_at(_eps):
        status, condition = next(seen)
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
    out = run_coupling_loop(
        solve_at, lambda: ("h", metrics), target_lole_h=3.0, eps0=10.0, max_solves=8
    )
    assert out["status"] == "budget_exhausted" and out["solves_used"] == 3
    text = nothing_solved_copy(out["iterations"], 8)
    assert "stopped after 3 of 8 solves" in text and "1 of them did not finish" in text
    assert "hit the time limit" in text and "budget does not help" in text
    assert unsolved_end(out["iterations"], 8) == "not_decided"
    # With every solve spent, the caller's own words about the budget are right.
    assert nothing_solved_copy(out["iterations"], 3) is None
    assert unsolved_end(out["iterations"], 3) is None


def test_a_search_without_rows_has_no_unsolved_end():
    from services.adequacy.coupling import nothing_solved_copy, unsolved_end

    assert unsolved_end(None) is None and nothing_solved_copy(None) is None


def test_an_infeasible_first_value_is_still_unreachable():
    assert _loop([("warning", "infeasible")])["status"] == "unreachable"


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


# ── the count of PyPSA's own rolling loop ───────────────────────────────────


def test_a_failed_status_is_never_rewritten():
    from services.solver import stopped

    assert stopped.optimum_only("error", "infeasible") == ("error", "infeasible")


def test_the_window_count_can_be_copied():
    """Copy and pickle look attributes up before `__init__` has set any."""
    import copy

    from services.solver.stopped import WindowCount

    assert copy.copy(WindowCount(len)).windows == 0


def test_the_window_count_tells_a_kept_plan_from_a_stop_without_one():
    from services.solver.stopped import WindowCount

    endings = iter([("ok", "optimal"), ("ok", "time_limit"), ("warning", "time_limit")])
    count = WindowCount(lambda: next(endings))
    assert [count() for _ in range(3)][1] == ("ok", "time_limit")
    assert (count.windows, count.kept, count.failed) == (
        3,
        [(2, "time_limit")],
        [(3, "time_limit")],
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


def test_the_run_s_page_does_not_say_that_the_budget_was_spent():
    from services import run_gates

    spent = {"status": "budget_exhausted"}
    assert "used up its solves" in run_gates._missed_words(spent)
    verdict = "No solve in this search gave a plan to check (2 of 2 did not finish)."
    unsolved = {**spent, "unsolved": "no_result", "verdict": verdict}
    assert run_gates._missed_words(unsolved) == verdict


# ── a real stop in each study (A5) ──────────────────────────────────────────
# `_many_units` under FIRST_PLAN: HiGHS stops at its first plan, with the same
# ending on one thread and on several. No figure of that plan is read here.

THREADS = [1, 2, 4]


def _first_plan(threads: int, **cfg):
    from services.solver_service import SolverConfig

    options = {**FIRST_PLAN, "threads": threads}
    return SolverConfig(voll=3000.0, solver_options=options, **cfg)


def _really_refused(row):
    assert row["status"] == "warning", row
    assert row["condition"].startswith("terminated_by_limit (gap "), row


@pytest.mark.parametrize("threads", THREADS)
def test_a_real_stop_in_the_sweep_s_solve(reset_backend, threads):
    import queue

    from services.adequacy import sweep
    from services.pypsa_service import PyPSAService

    n, sink = _many_units(), {}
    PyPSAService.set_network(n)
    lock = PyPSAService.get_lock()
    sweep._solve_once(_first_plan(threads), n, lock, queue.SimpleQueue(), sink)
    _really_refused({"status": sink["_status"], "condition": sink["_condition"]})
    assert [key for key in sink if not key.startswith("_")] == []


@pytest.mark.parametrize("threads", THREADS)
def test_a_real_stop_in_the_redundancy_table(reset_backend, threads):
    from models.energy_hub import AvailabilityTarget
    from services.adequacy import redundancy

    table = _call(
        redundancy.compare_redundancy_scenarios,
        _many_units(),
        _first_plan(threads, ens_cap_permyriad=1000.0),
        scenarios=("base",),
        availability=AvailabilityTarget(ens_cap_permyriad=1000.0),
    )
    row = table["options"][0]
    _really_refused(row)
    figures = ("cost_at_target_eur", "achieved_ens_mwh", "meets_target")
    assert {f: row[f] for f in figures} == dict.fromkeys(figures), row


@pytest.mark.parametrize("threads", THREADS)
def test_a_real_stop_in_the_island_stress_table(reset_backend, threads):
    from models.energy_hub import DtcConfig
    from services.adequacy import dtc

    n = _many_units()
    n.add("Carrier", "AC")
    n.add("Bus", "grid", carrier="AC")
    n.add("Generator", "remote", bus="grid", carrier="gas", p_nom=200.0)
    n.generators.loc["remote", "marginal_cost"] = 300.0
    n.add("Link", "import_poc", bus0="grid", bus1="b", p_nom=10.0, carrier="AC")
    n.links["eh_role"] = ""
    n.links.at["import_poc", "eh_role"] = "grid_import"
    n.buses["eh_poc"] = n.buses.index == "grid"
    n.buses["eh_critical"] = n.buses.index == "b"
    island = DtcConfig(
        critical_bus_ids=["b"],
        critical_load_ids=["l"],
        islanding_contingencies=["import_poc"],
    )
    table = _call(dtc.run_dtc_stress, n, _first_plan(threads), dtc=island)
    row = table["contingencies"][0]
    _really_refused(row)
    assert row["critical_unserved_mwh"] is None, row
    assert table["comparable_solved"] == 0


@pytest.mark.parametrize("threads", THREADS)
def test_a_real_stop_in_the_energy_hub_study(reset_backend, threads):
    import queue
    import threading

    from models.energy_hub import AvailabilityTarget, default_strong_grid_pack
    from services.adequacy import eh_study
    from services.pypsa_service import PyPSAService

    n = _many_units()
    pack = default_strong_grid_pack().model_copy(
        update={"availability": AvailabilityTarget(ens_cap_permyriad=1000.0)}
    )
    PyPSAService.set_network(n)
    report = eh_study.run_eh_study(
        n,
        pack,
        _first_plan(threads, ens_cap_permyriad=1000.0),
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        stages=("apply_pack", "ens_solve", "assemble"),
    )
    assert report.completeness["cost"] == "not_established"
    assert "terminated_by_limit" in str(report.model_dump())
    assert report.achieved_ens_permyriad is None


# ── every solve a study starts (A2) ─────────────────────────────────────────

_SOLVE_CALLS = {
    "run_simulation",
    "optimize",
    "optimize_security_constrained",
    "optimize_with_rolling_horizon",
    "_solve_once",
}
_REFUSALS = {"refuse_stopped", "optimum_only", "_solve_once"}

#: The functions under ``services`` that start a solve and hand its ending to
#: the studies' refusal (``sweep._solve_once`` is itself one of them).
REFUSING = {
    ("adequacy/coupling_loop_runner.py", "solve_at"),
    ("adequacy/coupling_loop_runner.py", "start_coupling_loop"),
    ("adequacy/dtc.py", "run_dtc_planning"),
    ("adequacy/dtc.py", "run_dtc_stress"),
    ("adequacy/eh_study.py", "_stage_ens_solve"),
    ("adequacy/front.py", "_solve_point"),
    ("adequacy/frontier.py", "run_frontier_sweep"),
    ("adequacy/levers.py", "compare_lever_scenarios"),
    ("adequacy/margin_loop_runner.py", "solve_at"),
    ("adequacy/margin_loop_runner.py", "start_margin_loop"),
    ("adequacy/redundancy.py", "compare_redundancy_scenarios"),
    ("adequacy/sizing_loop_runner.py", "solve_once"),
    ("adequacy/sweep.py", "_solve_once"),
    ("adequacy/sweep.py", "run_contingency_sweep"),
    ("integrated_design/normal_operation.py", "_dispatch"),
    ("solver/operational_gap.py", "reference"),
    ("solver/process_uc.py", "_solve_window"),
}

#: The ones that do not, each with its reason.
OTHER_RULE = {
    # The run itself: a stop with a valid plan is kept and named (E1-56).
    ("solver_service.py", "run_simulation"): "the run",
    ("solver_service.py", "_solve_once"): "the run",
    ("solver/myopic.py", "_run_myopic_foresight"): "the run",
    ("solver/myopic.py", "secured_solve"): "the run",
    ("solver/myopic.py", "_solve_once"): "the run",
    ("solver/operational.py", "run_windows"): "the run",
    ("solve_queue.py", "_run_solve_job"): "the run",
    # The closing solve that puts the base plan back: nothing is compared with
    # it, and `restore_is_clean` reads its ending.
    ("adequacy/coupling_loop_runner.py", "_restore_closing"): "restore",
    ("adequacy/margin_loop_runner.py", "_restore_closing"): "restore",
    ("adequacy/frontier.py", "_restore_base"): "restore",
    ("adequacy/sweep.py", "_restore_base_guarded"): "restore",
    # Inside `solve_once`, which judges what it returns.
    ("adequacy/sizing_loop_runner.py", "solve"): "inner",
    # Master's own rule: a variant counts only with the condition "optimal"
    # (`island.not_checked_reason`; `test_the_cost_of_islanding_needs_two_optima`).
    ("solver/island.py", "_default_solve"): "reads the condition itself",
    # Takes only the condition "optimal" as survived (`test_island_survival.py`).
    ("adequacy/island_survival.py", "_solve"): "reads the condition itself",
}


def _solve_sites() -> dict:
    import ast

    root = BACKEND / "services"
    found = {}
    for path in sorted(root.rglob("*.py")):
        for fn in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            called = {
                getattr(c.func, "attr", None) or getattr(c.func, "id", "")
                for c in ast.walk(fn)
                if isinstance(c, ast.Call)
            }
            if called & _SOLVE_CALLS:
                key = (path.relative_to(root).as_posix(), fn.name)
                found[key] = bool(called & _REFUSALS)
    return found


def test_every_solve_of_a_study_goes_through_the_refusal():
    found = _solve_sites()
    assert set(found) == REFUSING | set(OTHER_RULE), (
        "a new place starts a solve: hand its ending to `sweep.refuse_stopped` "
        "or `stopped.optimum_only`, or give the reason it follows another rule"
    )
    assert {site for site, refuses in found.items() if refuses} >= REFUSING
