"""E1-62: a run in windows or period by period that ends without a plan leaves the results of the run before it whole.

The case: 50 MW of load; `g` holds 60 MW at 10, `x` can be built up to 40 MW and runs at 5. The first run builds 40 MW
and runs `g` at 10 MW. In the second run the load is 20 MW, and the last of three parts fails.
"""

from __future__ import annotations

import contextlib
import json
import queue
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import linopy
import numpy as np
import pandas as pd
import pypsa
import pytest

from gridspine.producers import campus, pypsa_nodal
from gridspine.producers import unsolved_hours as grid_unsolved_hours
from services import campus_electrical_service
from services.solver_service import SolverConfig
from services.failure_taxonomy import opened_run, saved_run_status
from services import saved_solve
from services.provenance_graph import runs
from services.pypsa_service import PyPSAService
from services.solve_queue import solve_queue
from services.solve_snapshot import TAG_KEY
from services.solver import (
    battery_wear,
    built_rings,
    earlier_results,
    partial_dispatch,
    solve_rules,
    unsolved_hours,
)
from services.solver_service import run_simulation
from tests.test_battery_wear import cfg as battery_cfg
from tests.test_battery_wear import net as battery_net
from tests.test_battery_wear import run as battery_run

SETTINGS = {
    "myopic": {"solve_strategy": "myopic", "multi_investment_periods": True},
    "rolling": {
        "solve_strategy": "rolling",
        "rolling_horizon": 2,
        "rolling_overlap": 0,
    },
    "one go": {},
}
KINDS = ("myopic", "rolling", "one go")
PARTS = {"myopic": 3, "rolling": 3, "one go": 1}
ENDS = ("infeasible", "error", "stop")


def _net(kind, load=50.0, g=60.0):
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=6 if kind != "myopic" else 2, freq="h")
    if kind == "myopic":
        years = [2030, 2035, 2045]
        n.set_snapshots(
            pd.MultiIndex.from_product([years, hours], names=["period", "timestep"])
        )
        n.investment_periods = years
    else:
        n.set_snapshots(hours)
    n.add("Carrier", "gas")
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=load)
    life = {"build_year": 2020, "lifetime": 60}
    n.add("Generator", "g", bus="b", carrier="gas", p_nom=g, marginal_cost=10.0, **life)
    n.add(
        "Generator",
        "x",
        bus="b",
        carrier="gas",
        p_nom_extendable=True,
        p_nom_max=40.0,
        capital_cost=5.0,
        marginal_cost=5.0,
        **life,
    )
    return n


def _solve(n, kind, stop=None):
    log = queue.Queue()
    said = {}
    end = run_simulation(
        SolverConfig(solver_name="highs", **SETTINGS[kind]),
        n,
        threading.RLock(),
        stop or threading.Event(),
        log,
        state_update=lambda **kw: said.update(kw),
    )
    return end, "\n".join(str(line) for line in log.queue), said


def _shown(n):
    """Every table, asset column and total on the network, inputs included."""
    totals = {k: v for k, v in vars(n).items() if isinstance(v, int | float | list)}
    out = {("total", a): v for a, v in totals.items()}
    out |= {("record", k): repr(v) for k, v in n.meta.items()}
    for c in n.components:
        if c.name == "SubNetwork":  # worked out anew from the inputs by every solve
            continue
        out[c.name, "static"] = c.static.copy()
        out |= {
            # On all hours: a run in windows leaves the angles of its last one, and the next run fills them up.
            (c.name, a): t.reindex(n.snapshots)
            for a, t in c.dynamic.items()
            if not t.columns.empty
        }
    return out


def _attributes(n):
    return {a: vars(n)[a] for a in partial_dispatch.RESULT_ATTRS if a in vars(n)}


def _same(a, b):
    assert set(a) == set(b)
    for key in a:
        if isinstance(a[key], pd.DataFrame):
            pd.testing.assert_frame_equal(a[key], b[key], obj=str(key))
        else:
            assert a[key] == b[key], key


def _stopped(press):
    """A stop as the user asks for it: the run's own watcher interrupts it, once."""
    press()
    until = time.monotonic() + 60
    while time.monotonic() < until:
        time.sleep(0.01)
    raise AssertionError("nothing interrupted the run")


def _fail(monkeypatch, n, kind, how, press=None):
    """The next run fails in its last part."""
    if how == "infeasible":
        n.loads_t.p_set["l"] = pd.Series([20.0] * 4 + [500.0] * 2, index=n.snapshots)
        return threading.Event()
    n.loads.at["l", "p_set"] = 20.0
    stop, solve, parts = threading.Event(), linopy.Model.solve, []

    def last_fails(self, *args, **kwargs):
        parts.append(1)
        if len(parts) < PARTS[kind]:
            return solve(self, *args, **kwargs)
        if how == "stop":
            _stopped(press or stop.set)
        raise RuntimeError("the solver broke down")

    monkeypatch.setattr(linopy.Model, "solve", last_fails)
    return stop


@pytest.mark.parametrize(
    "how,status", [("infeasible", None), ("error", "error"), ("stop", "aborted")]
)
@pytest.mark.parametrize("kind", KINDS)
def test_the_earlier_results_stay_whole(monkeypatch, reset_backend, kind, how, status):
    n = _net(kind)
    assert _solve(n, kind)[0][0] == "ok"
    before = _shown(n)
    assert n.generators.at["x", "p_nom_opt"] == pytest.approx(40)
    assert n.generators_t.p["g"].tolist() == pytest.approx([10] * 6)

    stop = _fail(monkeypatch, n, kind, how)
    (end, _), log, said = _solve(n, kind, stop)

    assert end not in ("ok", "optimal") and (status is None or end == status)
    after = _shown(n)
    # The load is what the user changed between the runs.
    for key in (("Load", "static"), ("Load", "p_set")):
        before.pop(key, None), after.pop(key, None)
    _same(before, after)
    assert partial_dispatch.KEPT in log
    if how != "stop":
        assert said["last_failure"]["hint"].endswith(partial_dispatch.KEPT)


@pytest.mark.parametrize("how", ENDS)
@pytest.mark.parametrize("kind", KINDS)
def test_a_first_run_without_a_plan_leaves_no_results(
    monkeypatch, reset_backend, kind, how
):
    n = _net(kind)
    stop = _fail(monkeypatch, n, kind, how)
    # Every run writes these two, and neither is a result: what hangs together, and an input's default.
    n.determine_network_topology()
    n.generators["p_max_pu_includes_outages"] = False
    before = _shown(n), _attributes(n)
    (end, _), log, _ = _solve(n, kind, stop)

    assert end not in ("ok", "optimal")
    assert not n.is_solved
    assert n.generators_t.p.empty and n.buses_t.marginal_price.empty
    assert n.generators.at["x", "p_nom_opt"] == 0
    assert partial_dispatch.NONE in log and "Stored: " not in log
    _same(before[0], _shown(n))
    assert _attributes(n) == before[1]


def test_the_results_go_back_after_the_changes_of_the_run_are_undone():
    """Undoing them writes sizes too, those of the vintages for example, with a plan or without."""
    n = _net("one go")
    n.generators["p_nom_opt"] = 7.0
    before = _shown(n)
    with contextlib.suppress(RuntimeError), partial_dispatch.Watch(n) as watch:
        watch.undo = lambda: n.generators.__setitem__("p_nom_opt", 9.0)
        raise RuntimeError
    _same(before, _shown(n))


def test_what_a_failed_run_added_goes():
    """A shadow price and a table over time that the network did not have before: the solve options decide on them."""
    n = _net("one go")
    before = _shown(n)
    watch = partial_dispatch.Watch(n).__enter__()
    n.generators["mu_ext_p_nom_upper"] = 1.0
    n.generators_t["mu_own"] = pd.DataFrame({"x": 1.0}, index=n.snapshots)
    assert set(_shown(n)) != set(before)
    watch.__exit__(None, None, None)
    _same(before, _shown(n))


@pytest.mark.parametrize("kind", KINDS)
def test_a_run_with_a_plan_replaces_the_earlier_results(reset_backend, kind):
    n = _net(kind)
    assert _solve(n, kind)[0][0] == "ok"
    n.loads.at["l", "p_set"] = 20.0
    end, log, said = _solve(n, kind)

    assert end[0] == "ok"
    assert n.generators_t.p["g"].tolist() == pytest.approx([0] * 6)
    assert n.generators.at["x", "p_nom_opt"] == pytest.approx(20)
    assert partial_dispatch.KEPT not in log and partial_dispatch.NONE not in log
    assert said["last_failure"] is None


def test_a_stop_after_the_plan_undoes_the_records_of_that_run_too(
    monkeypatch, reset_backend
):
    """The user stops between the plan and the power flow that follows it: nothing of that run is kept."""
    edits = [7]  # the edit counter, which each run stamps on its plan
    monkeypatch.setattr(
        "services.solver_service._revision_or_none", lambda _n: edits[-1]
    )
    n = _net("one go")
    assert _solve(n, "one go")[0][0] == "ok"
    assert n._solved_network_revision == 7
    before = _shown(n)
    stop, solve = threading.Event(), linopy.Model.solve

    def and_stop(self, *args, **kwargs):
        out = solve(self, *args, **kwargs)
        monkeypatch.setattr(
            "services.solver_service._persist_reserves", lambda _n: stop.set()
        )
        return out

    monkeypatch.setattr(linopy.Model, "solve", and_stop)
    edits.append(9)
    n.loads.at["l", "p_set"] = 20.0
    (end, _), _, said = _solve(n, "one go", stop)

    assert end == "aborted"
    after = _shown(n)
    before.pop(("Load", "static")), after.pop(("Load", "static"))
    _same(before, after)
    assert said["last_solve_settings"] is None


class _LockWithWaiters:
    """The network's lock; whoever waits for it gets in as soon as it is free."""

    def __init__(self):
        self._lock, self._held = threading.RLock(), 0

    def __enter__(self):
        self._lock.acquire()
        self._held += 1

    def __exit__(self, *_):
        self._held -= 1
        free = not self._held
        self._lock.release()
        if free:
            time.sleep(0.3)


@pytest.mark.parametrize("how", ["error", "stop"])
@pytest.mark.parametrize("kind", KINDS)
def test_a_run_that_waits_for_the_failed_one_keeps_its_own_plan(
    monkeypatch, reset_backend, kind, how
):
    """As after "reset" on a run that hangs, followed by a new run."""
    n = _net(kind)
    assert _solve(n, kind)[0][0] == "ok"
    lock, solve = _LockWithWaiters(), linopy.Model.solve
    stop = _fail(monkeypatch, n, kind, how)
    fails, first, ended = linopy.Model.solve, threading.get_ident(), {}
    config = SolverConfig(solver_name="highs", **SETTINGS[kind])

    def one(name, event):
        ended[name] = run_simulation(config, n, lock, event, queue.Queue())

    second = threading.Thread(target=one, args=("second", threading.Event()))

    def by_run(self, *args, **kwargs):
        if threading.get_ident() != first:
            return solve(self, *args, **kwargs)
        if second.ident is None:
            second.start()
            time.sleep(0.5)  # until it waits for the lock
        return fails(self, *args, **kwargs)

    monkeypatch.setattr(linopy.Model, "solve", by_run)
    one("first", stop)
    second.join(60)

    assert ended["first"][0] in ("error", "aborted") and ended["second"][0] == "ok"
    assert n.loads_t.p["l"].tolist() == pytest.approx([20] * 6)
    assert n.generators.at["x", "p_nom_opt"] == pytest.approx(20)
    assert n.generators_t.p["g"].tolist() == pytest.approx([0] * 6)


def _run(client):
    assert client.post("/api/simulation/run").status_code < 300
    for _ in range(600):
        state = client.get("/api/simulation/status").json()
        if not state["running"]:
            return state["status"], state["condition"]
        time.sleep(0.1)
    raise AssertionError("the run did not end")


def _cost(client):
    answer = client.get("/api/results/cost_breakdown")
    return answer.json()["total"] if answer.status_code == 200 else None


@pytest.fixture
def project(client, install_network, session_ctx):
    def start(kind, **case):
        install_network(_net(kind, **case), name="demo")
        assert (
            client.post(
                "/api/projects/demo", params={"force": True, "rebind": True}
            ).status_code
            == 200
        )
        settings = {"solver_name": "highs", **SETTINGS[kind]}
        assert (
            client.put("/api/simulation/solver_config", json=settings).status_code
            == 200
        )
        return session_ctx(client)

    return start


def _reopen(client):
    assert client.post("/api/projects/demo", params={"force": True}).status_code == 200
    assert client.get("/api/projects/demo").status_code == 200
    state = client.get("/api/simulation/status").json()
    return state["status"], state["condition"]


def _load(client, mw):
    body = {"name": "l", "bus": "b", "p_set": mw}
    assert client.put("/api/network/loads/l", json=body).status_code == 200


def _fail_through_the_app(monkeypatch, client, n, kind, how):
    """A run of the app that ends without a plan in its last part; its inputs are those of the page."""
    with monkeypatch.context() as patch:
        if how == "infeasible":
            solve, parts = linopy.Model.solve, []

            def last_has_no_plan(self, *args, **kwargs):
                parts.append(1)
                if len(parts) == PARTS[kind]:
                    p = self.variables["Generator-p"]
                    self.add_constraints(p.sum() <= -1, name="none")
                return solve(self, *args, **kwargs)

            patch.setattr(linopy.Model, "solve", last_has_no_plan)
        else:
            at = n.loads.at["l", "p_set"]
            stop = threading.Thread(target=client.post, args=["/api/simulation/abort"])
            _fail(patch, n, kind, how, stop.start)
            n.loads.at["l", "p_set"] = at
        ended = _run(client)
        if how == "stop":
            stop.join()  # the status says "aborted" before the run has let go of the network
        return ended


@pytest.mark.parametrize("how", ENDS)
@pytest.mark.parametrize("kind", KINDS)
def test_the_pages_show_the_earlier_run_once_its_inputs_are_back(
    monkeypatch, client, project, kind, how
):
    """They showed 1,000 for the mix as the current system cost, now and after opening the project again."""
    ctx = project(kind)
    assert _run(client)[0] == "completed"
    cost = _cost(client)
    assert cost == pytest.approx(1800, abs=1)
    ended = "aborted" if how == "stop" else "failed"

    _load(client, 20.0)
    end = _fail_through_the_app(monkeypatch, client, ctx.network, kind, how)
    assert end[0] == ended
    assert _cost(client) is None  # the inputs are not those of the results
    _load(client, 50.0)
    assert _cost(client) == cost
    said = {"aborted": "Run stopped.", "failed": "The last run failed."}[ended]
    assert _note(client) == f"{said} {partial_dispatch.KEPT}"

    assert _reopen(client)[0] == ended
    assert _cost(client) == cost
    assert _note(client) == f"{said} {partial_dispatch.KEPT}"


@pytest.mark.parametrize("how", ENDS)
@pytest.mark.parametrize("kind", KINDS)
def test_the_pages_show_nothing_of_a_first_run_that_failed(
    monkeypatch, client, project, kind, how
):
    ctx = project(kind)
    _fail_through_the_app(monkeypatch, client, ctx.network, kind, how)
    assert _note(client).endswith("There are no results yet.")
    for _ in range(2):
        assert _cost(client) is None
        assert client.get("/api/results/generators").status_code == 204
        assert client.get("/api/results/headline_kpis").status_code == 204
        assert _reopen(client)[0] == "idle"


def test_a_project_opened_with_marked_results_says_that_their_run_did_not_finish(
    client, project
):
    """A failed run put them back with their mark; they are no whole earlier run."""
    ctx = project("one go")
    assert _run(client)[0] == "completed"
    partial_dispatch.note_write(ctx.network)
    _load(client, 5000.0)
    assert _run(client)[0] == "failed"
    for _ in range(2):
        assert _note(client) == f"The last run failed. {partial_dispatch.UNFINISHED}"
        failure = client.get("/api/simulation/status").json()["failure"]
        assert failure["hint"].endswith(partial_dispatch.UNFINISHED)
        assert _reopen(client)[0] == "failed"


def _note(client):
    return client.get("/api/simulation/status").json()["last_run_note"]


def test_a_run_with_a_plan_says_nothing_of_an_earlier_one(client, project):
    project("one go")
    assert _note(client) is None
    assert _run(client)[0] == "completed"
    assert _note(client) is None


@pytest.mark.parametrize("kind", KINDS)
def test_a_possible_mix_from_before_is_not_called_the_earlier_run(
    monkeypatch, client, project, kind
):
    ctx = project(kind)
    assert _run(client)[0] == "completed"
    _fail_through_the_app(monkeypatch, client, ctx.network, kind, "error")
    ctx.network.meta[solve_rules.META_KEY].pop(earlier_results.RULE, None)
    note = _note(client)
    assert (note is None) is (kind != "one go")


def _freshness(ctx):
    return runs.results_verdicts(runs.read(ctx))["optimisation"].state


@pytest.mark.parametrize("kind", ["myopic", "rolling"])
def test_a_plan_solved_in_parts_before_reads_out_of_date(
    client, project, session_ctx, kind
):
    ctx = project(kind)
    assert _run(client)[0] == "completed"
    assert _freshness(ctx) == "fresh"
    ctx.network.meta[solve_rules.META_KEY].pop(earlier_results.RULE)
    _reopen(client)
    assert _freshness(session_ctx(client)) == "stale"


def _without_a_fingerprint(ctx):
    for key in [k for k in ctx.network.meta if k.startswith("assistant_solve")]:
        del ctx.network.meta[key]


def _save_with_gaps(monkeypatch, client, n, kind):
    """As the app saved it: the hours before the failure solved, zeros after it, and no fingerprint."""
    with monkeypatch.context() as patch:
        patch.setattr(partial_dispatch.Watch, "put_back", lambda _: None)
        _fail_through_the_app(patch, client, n, kind, "infeasible")
    n.meta.pop(partial_dispatch.KEY)  # which it did not know either
    assert n.is_solved and _cost(client) is not None
    assert client.post("/api/projects/demo", params={"force": True}).status_code == 200


@pytest.mark.parametrize("kind", ["myopic", "rolling"])
def test_a_first_run_saved_with_gaps_before_shows_no_results(
    monkeypatch, client, project, project_storage_dir, session_ctx, kind
):
    ctx = project(kind)
    _save_with_gaps(monkeypatch, client, ctx.network, kind)
    stored = pypsa.Network(str(project_storage_dir("demo") / "network.nc"))
    assert stored.is_solved
    # The checks of the electrical design refuse it, and the project's cost has none.
    assert not campus.is_solved(stored)
    assert saved_solve.require(project_storage_dir("demo"), "demo").state == "none"
    assert _reopen(client) == ("failed", "results_for_some_hours")
    assert _cost(client) is None
    n = session_ctx(client).network
    assert not n.is_solved and n.generators.at["x", "p_nom_opt"] == 0
    failure = client.get("/api/simulation/status").json()["failure"]
    assert "Run it again" in failure["hint"]


@pytest.mark.parametrize("kind", ["myopic", "rolling"])
def test_a_project_opened_without_its_gaps_can_be_changed_saved_and_solved(
    monkeypatch, client, project, session_ctx, kind
):
    ctx = project(kind)
    _save_with_gaps(monkeypatch, client, ctx.network, kind)
    assert client.get("/api/projects/demo").status_code == 200
    assert client.get("/api/simulation/status").json()["status"] == "failed"

    def save():
        answer = client.post("/api/projects/demo", params={"force": True})
        assert answer.status_code == 200, answer.text

    def version(label):
        answer = client.post("/api/projects/demo/snapshots", json={"label": label})
        assert answer.status_code < 300, answer.text
        return answer.json()["id"]

    save()
    assert client.get("/api/io/export/netcdf").status_code == 200
    _load(client, 45.0)
    assert client.post("/api/network/undo").status_code == 200
    assert session_ctx(client).network.loads.at["l", "p_set"] == 50.0
    _load(client, 45.0)
    save()
    before = version("before the run")
    # A new run has a plan for every hour: nothing says any more that hours are missing.
    assert _run(client)[0] == "completed"
    n = session_ctx(client).network
    assert not earlier_results.had_gaps(n) and not hasattr(n, "_plan_with_gaps")
    cost = _cost(client)
    assert cost is not None
    save()
    version("after the run")
    assert _reopen(client)[0] == "completed"
    assert _cost(client) == pytest.approx(cost)
    restored = client.post(f"/api/projects/demo/snapshots/{before}/restore")
    assert restored.status_code == 200, restored.text
    assert _cost(client) is None
    save()


@pytest.mark.parametrize("kind", ["myopic", "rolling"])
def test_a_copy_still_says_that_its_stored_results_had_gaps(
    monkeypatch, client, project, session_ctx, kind
):
    ctx = project(kind)
    _save_with_gaps(monkeypatch, client, ctx.network, kind)
    assert client.get("/api/projects/demo").status_code == 200
    n = session_ctx(client).network.copy()
    assert earlier_results.had_gaps(n)
    assert opened_run(n, {}, False)["condition"] == "results_for_some_hours"


def test_only_the_app_says_that_stored_results_had_gaps(tmp_path):
    """A CSV export of a project opened while the mark was a plain True holds it, and PyPSA sets what a file holds."""
    n = _net("rolling")
    n._plan_with_gaps = True
    n.export_to_csv_folder(tmp_path)
    read = pypsa.Network()
    read.import_from_csv_folder(tmp_path)
    assert read._plan_with_gaps
    assert not earlier_results.had_gaps(read)
    PyPSAService.export_network_to_netcdf(read, tmp_path / "n.nc")


@pytest.mark.parametrize("value", [True, False, np.True_, np.complex128(1)], ids=repr)
def test_a_mark_that_no_file_can_hold_does_not_stop_a_save(tmp_path, caplog, value):
    n = _net("rolling")
    n._some_mark, n._some_text, n._some_number = value, "text", 2.5
    PyPSAService.export_network_to_netcdf(n, tmp_path / "n.nc")
    read = pypsa.Network(str(tmp_path / "n.nc"))
    assert not hasattr(read, "_some_mark")
    assert (read._some_text, read._some_number) == ("text", 2.5)
    assert n._some_mark is value  # the network itself keeps it
    assert "_some_mark" in caplog.text


@pytest.mark.parametrize("relaxed", [True, False])
def test_a_file_says_whether_its_plan_is_relaxed(tmp_path, relaxed):
    """PyPSA holds this one as True or False while it builds a model."""
    n = _net("rolling")
    n._linearized_uc = relaxed
    PyPSAService.export_network_to_netcdf(n, tmp_path / "n.nc")
    assert pypsa.Network(str(tmp_path / "n.nc"))._linearized_uc == relaxed


@pytest.mark.parametrize("gaps", [True, False])
def test_every_reader_of_a_file_says_whether_it_is_solved(
    monkeypatch, client, project, project_storage_dir, gaps
):
    """The readers that do not open the project: a file with gaps has no results for them, one with a plan has."""
    ctx = project("rolling")
    if gaps:
        _save_with_gaps(monkeypatch, client, ctx.network, "rolling")
    else:
        assert _run(client)[0] == "completed"
        assert (
            client.post("/api/projects/demo", params={"force": True}).status_code == 200
        )
    folder = project_storage_dir("demo")

    taken = client.post("/api/projects/demo/snapshots", json={"label": "s"}).json()
    assert (taken["dispatch_status"] == "none") == gaps
    bundle = client.get("/api/projects/demo/results_bundle")
    assert bundle.status_code == (204 if gaps else 200)

    monkeypatch.setattr(
        campus_electrical_service.project_registry, "project_dir", lambda _: folder
    )
    monkeypatch.setattr(campus_electrical_service, "solved_network", lambda _: None)
    cost, why = campus_electrical_service.hub_cost(SimpleNamespace(name="demo"))
    assert (cost is None) == gaps
    assert ("only some of its hours" in (why or "")) == gaps

    stored = pypsa.Network(str(folder / "network.nc"))
    with pytest.raises(
        Exception
    ) as refused:  # with a plan: only that there is no grid beside it
        pypsa_nodal.tables_from_network(stored, None, None)
    assert ("only some of its hours" in str(refused.value)) == gaps


@pytest.mark.parametrize("empty_hours", [False, True])
def test_an_old_plan_for_all_hours_stays(client, project, session_ctx, empty_hours):
    """Without a fingerprint it can't be compared, but it is a plan, also where a load is 0 or was edited since."""
    ctx = project("one go")
    if empty_hours:
        load = pd.Series([20.0] * 4 + [0.0] * 2, index=ctx.network.snapshots)
        ctx.network.loads_t.p_set["l"] = load
    assert _run(client)[0] == "completed"
    cost = _cost(client)
    _without_a_fingerprint(ctx)
    if not empty_hours:
        ctx.network.loads.at["l", "p_set"] = 70.0
    assert _reopen(client)[0] == "completed"
    assert _cost(client) == cost
    assert _freshness(session_ctx(client)) == "uncompared"


def _queue(client):
    job = client.post("/api/simulation/queue", json={"project_id": "demo"}).json()
    for _ in range(900):
        done = solve_queue.get_job(uuid.UUID(str(job["id"]))) or {}
        if done.get("status") in ("completed", "failed", "aborted"):
            return done["status"]
        time.sleep(0.1)
    raise AssertionError("the job did not end")


def test_a_queued_run_without_a_plan_leaves_the_earlier_results(
    monkeypatch, client, project, session_ctx
):
    """The queue starts and ends a run itself: the results and the records beside them are of the run before."""
    ctx = project("one go", g=5.0)
    settings = {"solver_name": "highs", "voll": 3000.0}
    assert client.put("/api/simulation/solver_config", json=settings).status_code == 200
    _reopen(client)
    assert _queue(client) == "completed"
    ctx = session_ctx(client)
    before, lost = _shown(ctx.network), client.get("/api/results/lost_load").json()
    assert lost["total_mwh"] > 0

    with monkeypatch.context() as patch:
        at = ctx.network.loads.at["l", "p_set"]
        _fail(patch, ctx.network, "one go", "error")
        ctx.network.loads.at["l", "p_set"] = at
        assert _queue(client) == "failed"
    ctx = session_ctx(client)
    # The copy kept for a later edit goes at the start of every run (`solve_snapshot.begin`), and its tag with it.
    before.pop(("record", TAG_KEY))
    _same(before, _shown(ctx.network))
    assert client.get("/api/results/lost_load").json() == lost


ENDS_EARLY = (*ENDS, "refused")


@pytest.mark.parametrize("how", ENDS_EARLY)
def test_the_battery_wear_of_the_earlier_plan_stays_on_record(
    monkeypatch, reset_backend, how
):
    """Its cost is part of the plan. The rules of the next run empty the record before that run solves anything."""
    n = battery_net()
    battery_run(n, battery_cfg())
    before = battery_wear.charged(n)
    assert before and before[0]["eur_per_year"] > 0

    _end_early(monkeypatch, n, how, battery_cfg(), load="l")
    assert battery_wear.charged(n) == before


@pytest.mark.parametrize("how", ENDS_EARLY)
def test_every_record_and_table_that_the_rules_empty_comes_back(
    monkeypatch, reset_backend, how
):
    """The failed run has these rules switched off: it takes the records out and writes none of its own."""
    n = _net("one go")
    n.add("StorageUnit", "s", bus="b", p_nom=1.0)
    assert _solve(n, "one go")[0][0] == "ok"
    for key in (
        "firm_power",
        "scuc",
        "contingency_dispatch",
        "dc_curtailment",
        "ic_reserve",
        "pcs_statcom_basis",
        "operational_run",
    ):
        n.meta[key] = {"of": "the earlier run"}
    n.buses_t["dc_curtailment_p"] = pd.DataFrame({"b": 3.0}, index=n.snapshots)
    n.storage_units_t["ic_reserve_mw"] = pd.DataFrame({"s": 1.0}, index=n.snapshots)
    before = _shown(n)

    config = SolverConfig(solver_name="highs")
    _end_early(monkeypatch, n, how, config, load="l")
    _same(before, _shown(n))


def _end_early(monkeypatch, n, how, config, load):
    """A run without a plan, or one that the check before it refuses. The inputs are then as they were."""
    stop, bus = threading.Event(), n.loads.at[load, "bus"]
    with monkeypatch.context() as patch:
        if how == "refused":
            n.loads.at[load, "bus"] = "nowhere"
        else:

            def ends(self, *args, **kwargs):
                if how == "infeasible":
                    return "warning", "infeasible"
                if how == "stop":
                    _stopped(stop.set)
                raise RuntimeError("the solver broke down")

            patch.setattr(linopy.Model, "solve", ends)
        end = run_simulation(config, n, threading.RLock(), stop, queue.Queue())
    n.loads.at[load, "bus"] = bus
    assert end[0] not in ("ok", "optimal")
    assert how != "refused" or end[1] == "validation_failed"


@pytest.mark.parametrize("failed", [False, True], ids=["", "a failed run between"])
def test_windows_leave_the_entered_initial_fill(monkeypatch, reset_backend, failed):
    """300 MWh of load, 62 of them in store at the start: 238 from the generator, however often the project is solved.
    Each window's start was left in the asset tables, and the next runs gave 290 and 300."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=6, freq="h"))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=50.0)
    n.add("Generator", "g", bus="b", p_nom=60.0, marginal_cost=10.0)
    n.add("StorageUnit", "s", bus="b", p_nom=50.0, max_hours=2.0)
    n.storage_units["state_of_charge_initial"] = 50.0
    n.add("Store", "e", bus="b", e_nom=20.0, e_initial=12.0)
    for turn in range(3):
        if failed and turn == 1:
            with monkeypatch.context() as patch:
                stop = _fail(patch, n, "rolling", "error")
                assert _solve(n, "rolling", stop)[0][0] == "error"
            n.loads.at["l", "p_set"] = 50.0
        assert _solve(n, "rolling")[0][0] == "ok"
        assert n.generators_t.p["g"].sum() == pytest.approx(238.0)
        assert n.storage_units.at["s", "state_of_charge_initial"] == 50.0
        assert n.stores.at["e", "e_initial"] == 12.0


@pytest.mark.parametrize(
    "stored",
    [7, 1.5, True, ["time_limit"], {"a": 1}, "\ud800", "x" * 5000],
    ids=["whole", "number", "yes", "list", "object", "cannot be written", "long"],
)
def test_a_project_opens_whatever_its_file_says_of_the_last_run(
    client, project, stored
):
    """The file can come from elsewhere. What is no text, or none that can be written, counts as not given."""
    ctx = project("one go")
    assert _run(client)[0] == "completed"
    assert client.post("/api/projects/demo", params={"force": True}).status_code == 200
    path = next(Path(ctx.storage_dir).rglob("metadata.json"))
    meta = json.loads(path.read_text()) | {"condition": stored}
    path.write_text(json.dumps(meta))

    assert client.get("/api/projects/demo").status_code == 200
    answer = client.get("/api/simulation/status")
    assert answer.status_code == 200
    said = answer.json()["condition"]
    assert len(said) <= 200 if stored == "x" * 5000 else said == "optimal"


@pytest.mark.parametrize("since", ["nothing", "a restored version", "a new run"])
def test_a_run_that_was_reset_writes_only_beside_its_own_network(
    monkeypatch, client, project, since
):
    """While the old run still hangs, the project gets another network or a new run: the records are then not the old
    run's."""
    ctx = project("one go")
    assert _run(client)[0] == "completed"
    entered, go = threading.Event(), threading.Event()
    ctx.solver_state["last_lost_load"] = {"of": "the earlier run"}

    def hangs(self, *args, **kwargs):
        entered.set()
        go.wait(30)
        raise RuntimeError("the solver broke down")

    monkeypatch.setattr(linopy.Model, "solve", hangs)
    assert client.post("/api/simulation/run").status_code < 300
    assert entered.wait(30)
    worker = ctx.solver_state["thread"]
    assert client.post("/api/simulation/force_reset").status_code == 200
    if since == "a restored version":
        ctx.network = _net("one go")
    if since == "a new run":
        ctx.solver_state["thread"] = threading.Thread()
    if since != "nothing":
        ctx.solver_state["last_lost_load"] = {"of": since}
    go.set()
    worker.join(60)

    of = "the earlier run" if since == "nothing" else since
    assert ctx.solver_state["last_lost_load"] == {"of": of}


@pytest.mark.parametrize("last", [1, 5], ids=["at once", "during the search"])
@pytest.mark.parametrize("how,status", [("error", "error"), ("stop", "aborted")])
def test_the_notes_about_built_lines_are_those_of_the_earlier_run(
    monkeypatch, reset_backend, how, status, last
):
    """The search for the sizes of lines in a ring keeps its own record of the plan (E1-42)."""
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", ["a", "b", "c"], v_nom=110.0)
    n.add("Load", "l", bus="b", p_set=[150.0, 90.0])
    n.add("Generator", "g", bus="a", p_nom=300.0, marginal_cost=1.0)
    n.add("Generator", "dear", bus="b", p_nom=1e4, marginal_cost=100.0)
    size = {"s_nom_extendable": True, "s_nom_max": 300.0, "capital_cost": 20.0}
    n.add("Line", "ab", bus0="a", bus1="b", x=10.0, s_nom=50.0, **size)
    n.add("Line", ["ac", "cb"], bus0=["a", "c"], bus1=["c", "b"], x=10.0, s_nom=60.0)
    assert _solve(n, "one go")[0][0] == "ok"
    before = _shown(n)
    assert before["record", built_rings.META_KEY]

    stop, solve, parts = threading.Event(), linopy.Model.solve, []

    def fails(self, *args, **kwargs):
        parts.append(1)
        if len(parts) < last:
            return solve(self, *args, **kwargs)
        if how == "stop":
            _stopped(stop.set)
        raise RuntimeError("the solver broke down")

    n.loads_t.p_set["l"] = [120.0, 90.0]
    monkeypatch.setattr(linopy.Model, "solve", fails)
    assert _solve(n, "one go", stop)[0][0] == status
    n.loads_t.p_set["l"] = [150.0, 90.0]
    _same(before, _shown(n))


@pytest.mark.parametrize("page", ["lost_load", "adequacy", "reserve_margin"])
@pytest.mark.parametrize("how", ENDS)
def test_the_records_beside_the_results_are_those_of_the_earlier_run(
    monkeypatch, client, project, page, how
):
    """Without them a reader would take a missing record for no lost load or a goal that is met."""
    if page == "reserve_margin":
        ctx, goal = project("one go"), {"reserve_margin": 0.1}
    else:  # 5 MW and at most 40 MW for 50 MW of load
        ctx = project("one go", g=5.0)
        goal = {"voll": 3000.0, "ens_cap_permyriad": 2000.0}
    settings = {"solver_name": "highs", **goal}
    assert client.put("/api/simulation/solver_config", json=settings).status_code == 200
    assert _run(client)[0] == "completed"
    before = client.get(f"/api/results/{page}")
    assert before.status_code == 200

    _fail_through_the_app(monkeypatch, client, ctx.network, "one go", how)
    assert client.get(f"/api/results/{page}").json() == before.json()
    _reopen(client)
    assert client.get(f"/api/results/{page}").json() == before.json()


@pytest.mark.parametrize(
    "condition,objective,status",
    [
        ("optimal", 5.0, "completed"),
        (None, None, "completed"),
        ("time_limit", 5.0, "completed"),
        ("ok", None, "completed"),
        ("ac_pf_ok", None, "completed"),
        ("infeasible", None, "failed"),
        ("time_limit", None, "failed"),
        ("user_aborted:native_solve", None, "aborted"),
    ],
)
def test_an_opened_project_says_how_its_last_run_ended(condition, objective, status):
    assert saved_run_status(condition, objective) == status


def test_the_app_and_the_grid_package_find_such_projects_alike():
    here = Path(unsolved_hours.__file__).read_text()
    assert here == Path(grid_unsolved_hours.__file__).read_text()
