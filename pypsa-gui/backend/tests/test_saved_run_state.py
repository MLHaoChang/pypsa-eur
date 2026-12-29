# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
# ruff: noqa: F811 - pytest fixtures imported by name
"""
``provenance_graph.runs.saved_run_state``, case by case (GridSpine coherence
issue 01): what makes a saved solve out of date, not verified or current, and
the solves that stop part-way (rolling, operational rolling, myopic, an abort
between two windows), each through the real solver.
"""

import contextlib
import json
import threading
import time
from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services import (
    project_registry,
    saved_solve,
    solve_snapshot,
    solver_service,
    workflow_tools,
)
from services.adequacy import sweep
from services.dispatch_status import EDIT_KEPT_KEY
from services.provenance_graph import runs
from services.solver import (
    dc_curtailment,
    partial_dispatch,
    pcs_statcom,
    reserve_products,
    runtime,
)
from services.solver.split_storage import add_split_storage
from tests.test_campus_electrical_service import hub_network
from tests.test_campus_island_cuts_e2e import _sidecar
from tests.test_dc_architecture import _stage_dc
from tests.test_input_recipes import newer_recipe
from tests.test_investment_case_routes import _s2_inputs
from tests.test_saved_solve_gates import (  # noqa: F401 — fixtures
    ROLLING,
    RUN,
    _ok,
    hub,
    judged,
    refused,
    row,
    save,
    set_load,
    set_pv,
    set_series,
    solve,
)

OPERATIONAL = {**ROLLING, "fixed_sizes": "nameplate"}


def rewrite(project, *, drop_record=False, meta=None, condition=...):
    """Change what the saved project records about its solve, as an older app version or a failed solve leaves it."""
    d = project_registry.project_dir(project)
    n = pypsa.Network(str(d / "network.nc"))
    if drop_record:
        for key in partial_dispatch.FINGERPRINTS:
            assert n.meta.pop(key), key
    n.meta.update(meta or {})
    n.export_to_netcdf(str(d / "network.nc"))
    if condition is not ...:
        path = d / "metadata.json"
        path.write_text(
            json.dumps({**json.loads(path.read_text()), "condition": condition})
        )


# ── out of date without a fingerprint that differs ──


@pytest.mark.parametrize("change", ["added", "removed"])
def test_an_asset_added_or_removed_outside_the_app_is_out_of_date(
    hub, row, monkeypatch, change
):
    from services import ic_sensitivity

    real = ic_sensitivity._load_saved

    def load(storage_dir, name):
        ctx = real(storage_dir, name)
        table = ctx.network.generators
        if change == "added":
            table.loc["late"] = table.loc["pv"]
        else:
            ctx.network.generators = table.drop(index="pv")
        return ctx

    monkeypatch.setattr(ic_sensitivity, "_load_saved", load)
    assert (judged(row).state, judged(row).reason) == ("out_of_date", runs.SHAPE)
    assert runs.SHAPE in refused(lambda: ce.run(hub, RUN))


def test_an_asset_added_in_the_app_clears_the_solve(client, hub, row):
    _ok(
        client.post(
            "/api/network/generators",
            json={"name": "late", "bus": "mv", "carrier": "solar", "p_nom": 1.0},
        )
    )
    save(client)
    assert judged(row).state == "none"
    with pytest.raises(HTTPException) as err:
        ce.run(hub, RUN)
    assert err.value.status_code == 422, "not solved, as before"


def test_no_record_is_not_verified_and_the_campus_run_goes_on(hub, row):
    rewrite(hub, drop_record=True)
    assert (judged(row).state, judged(row).reason) == ("unknown", runs.UNRECORDED)
    assert ce.run(hub, RUN)["results"]
    check = saved_solve.read_check(ce.campus_dir(hub) / "run")
    assert (check["state"], check["reason"]) == ("unknown", runs.UNRECORDED)


def test_no_record_with_the_edit_marker_is_out_of_date(hub, row):
    from services.dispatch_status import EDIT_KEPT_KEY

    rewrite(hub, drop_record=True, meta={EDIT_KEPT_KEY: True})
    assert (judged(row).state, judged(row).reason) == ("out_of_date", runs.CHANGED)


@pytest.mark.parametrize("condition", ["infeasible", "aborted", "error"])
def test_no_record_with_a_failed_condition_is_out_of_date(hub, row, condition):
    rewrite(hub, drop_record=True, condition=condition)
    assert (judged(row).state, judged(row).reason) == ("out_of_date", runs.FAILED)


@pytest.mark.parametrize("condition", ["optimal", "time_limit", None])
def test_no_record_with_a_condition_that_leaves_a_result_is_not_verified(
    hub, row, condition
):
    rewrite(hub, drop_record=True, condition=condition)
    assert judged(row).state == "unknown"


def test_a_record_whose_inputs_cannot_be_hashed_is_refused(hub, row, monkeypatch):
    monkeypatch.setattr(runs, "_digest_set", lambda ctx, **k: (None, frozenset()))
    assert (judged(row).state, judged(row).reason) == ("out_of_date", runs.UNREADABLE)
    assert "could not be checked" in refused(lambda: ce.run(hub, RUN))


def test_an_unreadable_project_file_is_refused(hub):
    (project_registry.project_dir(hub) / "network.nc").write_bytes(b"not a network")
    assert "could not be checked" in refused(
        lambda: ce.checked_solve(hub, ce._network(hub))
    )


def test_a_save_during_the_check_says_try_again(hub, monkeypatch):
    from services import ic_sensitivity

    real = ic_sensitivity._load_saved

    def load(storage_dir, name):
        ctx = real(storage_dir, name)
        rewrite(hub, meta={"saved": "again"})
        return ctx

    monkeypatch.setattr(ic_sensitivity, "_load_saved", load)
    with pytest.raises(HTTPException) as err:
        ce.run(hub, RUN)
    assert (
        err.value.status_code == 409
        and err.value.detail["error_kind"] == "saved_solve_moved"
    )
    assert "Try again" in err.value.detail["message"]
    with pytest.raises(ic_sensitivity.StepStale):  # judged on nothing half-read
        runs.saved_run_state(project_registry.project_dir(hub), hub.name)


# ── still current ──


def test_a_finance_edit_reads_current(client, hub, row):
    """Finance inputs already there, then changed: only their currency is an input of the solve."""
    url, inputs = "/api/simulation/finance", _s2_inputs()
    _ok(client.put(url, json={"finance": inputs}))
    assert solve(client)["condition"] == "optimal"
    save(client)
    assert judged(row).state == "current"
    _ok(client.put(url, json={"finance": {**inputs, "financial_close": "2028-01-01"}}))
    save(client)
    stored = json.loads(
        (project_registry.project_dir(hub) / "solver_config.json").read_text()
    )["finance"]
    assert stored["financial_close"] != inputs["financial_close"]
    assert judged(row).state == "current"


def test_a_solve_stamped_under_an_older_recipe_reads_current(
    client, hub, row, monkeypatch
):
    newer_recipe(monkeypatch)
    assert judged(row).state == "current"
    set_load(client, 41.0)
    save(client)
    assert judged(row).state == "out_of_date"


def test_a_failed_solve_that_wrote_nothing_is_out_of_date_only_while_the_edit_stands(
    client, hub, row
):
    set_load(client, 95.0)
    assert solve(client)["condition"] != "optimal"
    save(client)
    assert (judged(row).state, judged(row).reason) == ("out_of_date", runs.CHANGED)
    set_load(client, 40.0)
    save(client)
    assert judged(row).state == "current"


def test_the_data_centre_template_reads_current(
    client, tmp_projects_dir, tmp_path, monkeypatch, row
):
    _stage_dc(tmp_path, monkeypatch)
    _ok(client.post("/api/projects/from_template/eh_datacenter", params={"name": "DC"}))
    assert solve(client)["condition"] in ("optimal", "ok")
    save(client, "DC")
    assert judged(row, "DC").state == "current"


def test_a_solve_recorded_since_an_unverified_run_is_another_solve(hub, row):
    """A run whose check recorded no solve matches only the very file it judged."""
    nc = project_registry.project_dir(row()) / "network.nc"
    assert judged(row).solved
    unverified = {"state": "unknown", "network_sha256": "another file", "solved": None}
    assert not saved_solve.same_solve(unverified, nc)
    same_file = unverified | {"network_sha256": runs.file_sha256(nc)}
    assert saved_solve.same_solve(same_file, nc)


@pytest.mark.parametrize("text", ["[]", "{}", '{"state": 1}', "not json"])
def test_a_check_file_that_says_nothing_reads_as_no_check(tmp_path, text):
    (tmp_path / saved_solve.CHECK_FILE).write_text(text)
    assert saved_solve.read_check(tmp_path) is None


@pytest.mark.parametrize(
    "damage",
    [
        {"state": "zzz"},
        {"reason": 1},
        {"reason": "x" * 10_000},
        {"network": None},
        {"network": "x" * 100_000},
        {"network_sha256": 5},
        {"solved": 5},
        {"solved": ["a"]},
        {"solved": [1, "b"]},
        {"solved": ["a", 2]},
    ],
)
def test_a_check_file_of_another_shape_reads_as_no_check(tmp_path, damage):
    saved_solve.write_check(
        tmp_path, runs.SavedRun("current", None, "0" * 64, ("a", None)), "network.nc"
    )
    whole = saved_solve.read_check(tmp_path)
    assert whole["solved"] == ["a", None]
    (tmp_path / saved_solve.CHECK_FILE).write_text(json.dumps(whole | damage))
    assert saved_solve.read_check(tmp_path) is None


@pytest.mark.parametrize(
    "name, text",
    [
        ("solver_config.json", "[1]"),
        ("solver_config.json", "[" * 200_000),
        ("user_ts.json", "[1]"),
        ("metadata.json", "[1]"),
    ],
)
def test_a_project_file_of_another_shape_is_refused(hub, row, name, text):
    folder = project_registry.project_dir(row())
    (folder / name).write_text(text)
    with pytest.raises(HTTPException) as err:
        saved_solve.require(folder, "Hub")
    assert err.value.detail["error_kind"] == "saved_solve_out_of_date"
    assert runs.UNREADABLE in err.value.detail["message"]


def test_a_refusal_in_plain_text_while_the_project_is_read_is_the_same_409(
    hub, row, monkeypatch
):
    def denied(*_a):
        raise HTTPException(status_code=423, detail="a file is locked")

    monkeypatch.setattr(runs, "saved_run_state", denied)
    folder = project_registry.project_dir(row())
    with pytest.raises(HTTPException) as err:
        saved_solve.require(folder, "Hub")
    assert err.value.detail["error_kind"] == "saved_solve_out_of_date"
    check = {"state": "current", "network_sha256": "another", "solved": ["a", "b"]}
    assert not saved_solve.same_solve(check, folder / "network.nc")


def test_the_guided_studys_own_solve_is_recorded_as_current(tmp_path):
    """Its run stamp named the run, so the saved project is not judged; the file it read is recorded."""
    nc = tmp_path / ce.study_solve_file()
    nc.write_bytes(b"the study's network")
    solve = ce.checked_solve(None, nc)
    assert solve is None
    ce._record_solve_check(tmp_path, nc, solve)
    assert saved_solve.read_check(tmp_path) == {
        "state": "current",
        "reason": None,
        "network": str(nc),
        "network_sha256": runs.file_sha256(nc),
        "solved": None,
    }


def test_a_mark_without_a_dispatch_is_no_results(
    client, install_network, tmp_projects_dir, row
):
    """The mark speaks of a dispatch; a project without one is unsolved, not out of date."""
    install_network(hub_network(solved=False, priced=True))
    save(client)
    rewrite(row(), meta={partial_dispatch.KEY: True})
    assert judged(row).state == "none"


def test_a_source_saved_during_the_comparison_says_try_again(hub, row, monkeypatch):
    """A save in progress is not an out-of-date study: only a judged difference is."""
    nc = project_registry.project_dir(row()) / "network.nc"
    check = {"network_sha256": "another file", "solved": ["a", "b"]}
    raised = saved_solve.moved("")
    monkeypatch.setattr(
        saved_solve, "require", lambda *a: (_ for _ in ()).throw(raised)
    )
    with pytest.raises(HTTPException) as err:
        saved_solve.same_solve(check, nc)
    assert err.value is raised
    raised = saved_solve.out_of_date("", runs.CHANGED)
    assert saved_solve.same_solve(check, nc) is False


@pytest.mark.parametrize(
    ("solved", "same"), [(("a", "b"), True), (("a", "c"), False), (None, False)]
)
def test_a_project_solved_again_holds_another_solve(
    hub, row, monkeypatch, solved, same
):
    nc = project_registry.project_dir(row()) / "network.nc"
    check = {"network_sha256": "another file", "solved": ["a", "b"]}
    now = runs.SavedRun("current" if solved else "unknown", None, "sha", solved)
    monkeypatch.setattr(saved_solve, "require", lambda *a: now)
    assert saved_solve.same_solve(check, nc) is same


@pytest.mark.parametrize(
    ("error", "words"),
    [
        (
            saved_solve.moved("Hub"),
            "The study could not start: project 'Hub' was saved",
        ),
        (HTTPException(422, "no campus file"), "HTTPException: no campus file"),
        (HTTPException(409, {"error_kind": "k"}), "HTTPException: {'error_kind': 'k'}"),
        (ValueError("bad table"), "ValueError: bad table"),
    ],
)
def test_a_job_error_is_a_sentence(error, words):
    assert saved_solve.sentence(error).startswith(words)


# ── solves that stop part-way ──


def the_run_before_comes_back(client, row, edit, undo, fail):
    """`fail`, between an edit and its undo, leaves the saved project as the same edit and undo without it: every
    table, column and record of the earlier run. While the edit stands, that run reads out of date."""
    nc = project_registry.project_dir(row()) / "network.nc"
    edit()
    undo()
    save(client)
    before = saved_values(nc)
    assert judged(row).state == "current", judged(row).reason
    edit()
    fail()
    save(client)
    assert (judged(row).state, judged(row).reason) == ("out_of_date", runs.CHANGED)
    undo()
    save(client)
    after = saved_values(nc)
    changed = {k for k in before | after if before.get(k) != after.get(k)}
    assert not changed - MAY_DIFFER, sorted(changed)
    assert (judged(row).state, judged(row).reason) == ("current", None)


def fails(client):
    return lambda: solve(client)["condition"] != "optimal" or pytest.fail("a plan")


def test_an_operational_rolling_solve_that_fails_part_way(client, hub, row):
    set_series(client, [40.0] * 6 + [75.0] * 6)
    set_pv(client, 20.0)
    assert solve(client, **OPERATIONAL)["condition"] == "optimal"
    the_run_before_comes_back(
        client,
        row,
        lambda: set_pv(client, 3.0),
        lambda: set_pv(client, 20.0),
        fails(client),
    )


def test_an_operational_run_that_fails_in_its_first_window(client, hub, row):
    """Nothing is assigned, but the failed window's hours are blanked."""
    assert solve(client, **OPERATIONAL)["condition"] == "optimal"
    the_run_before_comes_back(
        client,
        row,
        lambda: set_load(client, 95.0),
        lambda: set_load(client, 40.0),
        fails(client),
    )


def abort_between_windows(client, monkeypatch):
    """A rolling solve the user aborts once window 1 is written and window 2 is solved but not written."""
    real, writes, between = partial_dispatch.note_write, [], threading.Event()

    def note_write(n):
        real(n)
        writes.append(1)
        if len(writes) == 2:
            between.set()
            for _ in range(2000):
                time.sleep(0.01)

    with monkeypatch.context() as m:
        m.setattr(partial_dispatch, "note_write", note_write)
        _ok(client.put("/api/simulation/solver_config", json=ROLLING))
        _ok(client.post("/api/simulation/run", json={}))
        assert between.wait(60)
        assert _ok(client.post("/api/simulation/abort"))["cleanup_complete"]


def test_an_abort_between_two_windows(client, hub, row, monkeypatch):
    set_series(client, [40.0] * 6 + [55.0] * 6)
    set_pv(client, 20.0)
    assert solve(client, **ROLLING)["condition"] == "optimal"
    the_run_before_comes_back(
        client,
        row,
        lambda: set_pv(client, 10.0),
        lambda: set_pv(client, 20.0),
        lambda: abort_between_windows(client, monkeypatch),
    )


def assert_results_withheld(client, network):
    """The results routes say "out of date", never a partly written run's figures, and no earlier run's."""
    for route in ("generators", "cost_breakdown"):
        r = client.get(f"/api/results/{route}")
        assert (r.status_code, r.headers.get("X-Results-State")) == (204, "out_of_date")
    assert solve_snapshot.for_stale_run(network) is None
    # No record of the solve is left that could match the inputs again.
    assert not set(partial_dispatch.FINGERPRINTS) & set(network.meta)
    assert runs.kept_run_withheld(network)
    # A network that is not the open project's (a scenario) carries the same mark.
    scenario = pypsa.Network()
    assert not runs.kept_run_withheld(scenario)
    for mark in (partial_dispatch.KEY, EDIT_KEPT_KEY):
        scenario.meta = {mark: True}
        assert runs.kept_run_withheld(scenario), mark


def test_a_first_solve_that_fails_part_way_leaves_no_results(
    client, install_network, tmp_projects_dir, session_ctx
):
    install_network(hub_network(solved=False, priced=True))
    set_series(client, [40.0] * 6 + [95.0] * 6)
    assert solve(client, **ROLLING)["condition"] != "optimal"
    network = session_ctx(client).network
    assert not network.is_solved and network.generators_t.p.empty
    assert not partial_dispatch.is_partial(network)
    for route in ("generators", "cost_breakdown"):
        assert client.get(f"/api/results/{route}").status_code == 204
    set_series(client, [40.0] * 12)
    assert solve(client, **ROLLING)["condition"] == "optimal"
    assert client.get("/api/results/generators").status_code == 200


def test_an_abort_after_a_settings_change_shows_the_run_before(
    client, hub, monkeypatch, session_ctx
):
    before = client.get("/api/results/generators")
    assert before.status_code == 200
    loads = session_ctx(client).network.loads
    load = loads.at["dc_load", "p_set"]
    loads.at["dc_load", "p_set"] = 30.0  # the stopped run writes another dispatch
    abort_between_windows(client, monkeypatch)
    loads.at["dc_load", "p_set"] = load
    after = client.get("/api/results/generators")
    assert (after.status_code, after.json()) == (200, before.json())


@pytest.mark.parametrize("fault", ["undo", "undo the fixed sizes", "put back"])
@pytest.mark.parametrize("earlier", [True, False])
@pytest.mark.parametrize("wrote", [True, False])
def test_a_run_that_cannot_be_undone_leaves_the_mark(
    client, install_network, tmp_projects_dir, row, monkeypatch, session_ctx, fault, earlier, wrote
):  # fmt: skip
    """The network may then hold parts of two runs: no figure of it is shown, and no record vouches for it."""
    install_network(hub_network(solved=False, priced=True))
    # At 3 MW of PV the import alone carries 40 MW and not 75.
    set_series(client, [40.0 if wrote else 75.0] * 6 + [75.0] * 6)
    save(client)
    if earlier:
        assert solve(client, **ROLLING)["condition"] == "optimal"
    set_pv(client, 3.0)

    def broken(*_args):
        raise RuntimeError("this step breaks down")

    with monkeypatch.context() as m:
        if fault == "undo":
            real = solver_service._apply_modelling_assumptions
            m.setattr(
                solver_service,
                "_apply_modelling_assumptions",
                lambda *a, **kw: (broken, real(*a, **kw)[1]),
            )
        elif fault == "undo the fixed sizes":
            m.setattr(sweep, "freeze_capacities", lambda *a, **kw: broken)
        else:  # after the tables over time, before the asset tables and the records
            real, calls = partial_dispatch._output_columns, []

            def second_time(network):
                calls.append(1)
                return real(network) if len(calls) == 1 else broken()

            m.setattr(partial_dispatch, "_output_columns", second_time)
        sizes = {"fixed_sizes": "nameplate"} if "sizes" in fault else {}
        status = solve(client, **ROLLING, **sizes)
    assert status["condition"] != "optimal"
    network = session_ctx(client).network
    assert partial_dispatch.is_partial(network)
    assert not set(partial_dispatch.FINGERPRINTS) & set(network.meta)
    if earlier:
        assert_results_withheld(client, network)
        assert status["failure"]["hint"].endswith(partial_dispatch.UNFINISHED)
        save(client)
        assert judged(row).reason == runs.PARTIAL


def test_a_failed_run_after_an_unfinished_one_does_not_vouch_for_it(
    client, hub, row, session_ctx
):
    """The results it puts back are those of a run that did not finish, saved so before they were undone."""
    network = session_ctx(client).network
    partial_dispatch.note_write(network)
    set_load(client, 95.0)
    status = solve(client)
    assert status["condition"] != "optimal"
    assert status["failure"]["hint"].endswith(partial_dispatch.UNFINISHED)
    set_load(client, 40.0)
    assert partial_dispatch.is_partial(network)
    save(client)
    assert judged(row).reason == runs.PARTIAL
    assert solve(client)["condition"] == "optimal"
    save(client)
    assert judged(row).state == "current"


def test_a_solve_started_while_an_aborted_one_winds_down(client, hub, row, monkeypatch):
    """The app starts a solve as soon as the last one is told to stop; that one still holds the network. Neither
    writes anything, so the saved run stands."""
    real, watch = solver_service.validate_for_run, partial_dispatch.Watch
    first, second, go = threading.Event(), threading.Event(), threading.Event()

    def validate(network, config):
        if not first.is_set():
            first.set()
            assert go.wait(120)
        return real(network, config)

    def watched(network):  # made just before the solve asks for the network's lock
        if first.is_set():
            second.set()
        return watch(network)

    set_load(client, 95.0)
    monkeypatch.setattr(solver_service, "validate_for_run", validate)
    monkeypatch.setattr(partial_dispatch, "Watch", watched)
    _ok(client.post("/api/simulation/run", json={}))
    try:
        assert first.wait(60)
        assert not _ok(client.post("/api/simulation/abort"))["cleanup_complete"]
        _ok(client.post("/api/simulation/run", json={}))
        assert second.wait(60)
        time.sleep(0.5)  # from there to the lock it only opens a log file
    finally:
        go.set()
    for _ in range(1200):
        status = client.get("/api/simulation/status").json()
        if status["status"] != "running":
            break
        time.sleep(0.05)
    assert "infeasible" in status["condition"], status
    set_load(client, 40.0)
    save(client)
    assert (judged(row).state, judged(row).reason) == ("current", None)


@pytest.mark.parametrize("stop", [runtime.SolveAborted("stop"), ValueError("setup")])
def test_a_solve_stopped_before_its_model_puts_the_run_back_under_the_lock(
    client, hub, row, monkeypatch, session_ctx, stop
):
    """The next solve waits for the lock: it must not start on a network that is still being put back."""
    lock, free = session_ctx(client).mutation_lock, []

    def another_takes_the_lock():
        got = lock.acquire(blocking=False)
        free.append(got)
        if got:
            lock.release()

    def probed(real):
        def call(*args):
            other = threading.Thread(target=another_takes_the_lock)
            other.start()
            other.join()
            return real(*args)

        return call

    real_check = solver_service._check_stop
    real_apply = solver_service._apply_modelling_assumptions
    put_back = probed(partial_dispatch.Watch.put_back)

    def apply(*args, **kw):
        restore, captured = real_apply(*args, **kw)
        return probed(restore), captured

    def check(event, phase, where):
        if where == "before LP solve":
            raise stop
        real_check(event, phase, where)

    set_load(client, 95.0)
    monkeypatch.setattr(partial_dispatch.Watch, "put_back", put_back)
    monkeypatch.setattr(solver_service, "_check_stop", check)
    monkeypatch.setattr(solver_service, "_apply_modelling_assumptions", apply)
    assert solve(client)["condition"] != "optimal"
    assert free == [False, False]  # the modelling changes, then the kept results
    set_load(client, 40.0)
    save(client)
    assert (judged(row).state, judged(row).reason) == ("current", None)


@pytest.mark.parametrize("how", ["infeasible", "outside its limits"])
def test_a_myopic_solve_that_fails_in_its_second_period(
    client, install_network, tmp_projects_dir, row, monkeypatch, how
):
    n = hub_network(solved=False, priced=True)
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], n.snapshots]))
    n.investment_periods = [2030, 2035]
    n.loads_t.p_set["dc_load"] = [40.0] * 12 + [75.0] * 12
    install_network(n)
    save(client)
    set_pv(client, 20.0)
    config = {"solve_strategy": "myopic", "multi_investment_periods": True}
    assert solve(client, **config)["condition"] == "optimal"

    def outside():  # both periods have a plan, and it breaks a limit
        with monkeypatch.context() as m:
            m.setattr(solver_service, "outside_limits", lambda _n: ["pv in 2035"])
            assert "limits_per_period_broken" in solve(client)["condition"]

    mw = 3.0 if how == "infeasible" else 19.0
    the_run_before_comes_back(
        client,
        row,
        lambda: set_pv(client, mw),
        lambda: set_pv(client, 20.0),
        fails(client) if how == "infeasible" else outside,
    )


@pytest.fixture
def stored_hub(client, install_network, tmp_projects_dir, row):
    """The hub with a store and initial states above zero, saved."""
    n = hub_network(solved=False, priced=True)
    n.storage_units["state_of_charge_initial"] = 7.0
    n.add("Store", "tank", bus="mv", e_nom=20.0, e_initial=5.0)
    n.loads_t.p_set["dc_load"] = [40.0] * 6 + [55.0] * 6
    install_network(n)
    save(client)
    return n.copy()


def initial_state(client, row):
    save(client)
    n = pypsa.Network(str(project_registry.project_dir(row()) / "network.nc"))
    return n.storage_units.at["bess", "state_of_charge_initial"], n.stores.at[
        "tank", "e_initial"
    ]


def test_a_rolling_solve_keeps_the_initial_state_and_pypsas_dispatch(
    client, stored_hub, row
):
    assert solve(client, **ROLLING)["condition"] == "optimal"
    assert initial_state(client, row) == (7.0, 5.0)
    assert judged(row).state == "current"
    saved = pypsa.Network(str(project_registry.project_dir(row()) / "network.nc"))
    stored_hub.optimize.optimize_with_rolling_horizon(
        horizon=6, overlap=0, solver_name="highs"
    )
    assert stored_hub.storage_units.at["bess", "state_of_charge_initial"] != 7.0, (
        "PyPSA leaves window 2's start"
    )
    pd.testing.assert_series_equal(
        saved.generators_t.p["grid_supply"],
        stored_hub.generators_t.p["grid_supply"],
        check_freq=False,
    )


def test_an_aborted_rolling_solve_keeps_the_initial_state(
    client, stored_hub, row, monkeypatch
):
    abort_between_windows(client, monkeypatch)
    assert initial_state(client, row) == (7.0, 5.0)


# ── a failed solve that wrote nothing leaves the kept results as they were ──


def test_a_failed_solve_keeps_the_vintage_run(
    client, install_network, tmp_projects_dir, row
):
    """Undoing the vintages sums them into the parent's size, solved or not."""
    n = hub_network(solved=False, priced=True)
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], n.snapshots]))
    n.investment_periods = [2030, 2035]
    n.generators.loc["pv", ["p_nom_extendable", "capital_cost", "lifetime"]] = [
        True,
        1.0,
        20.0,
    ]
    n.generators.loc["pv", ["p_nom", "p_nom_max"]] = [0.0, 100.0]
    n.meta["vintage_bounds"] = {
        "Generator": {"pv": {"2030": {"p_nom_min": 80.0, "p_nom_max": 100.0}}}
    }
    install_network(n)
    save(client)
    assert solve(client, multi_investment_periods=True)["condition"] == "optimal"
    save(client)

    nc = project_registry.project_dir(row()) / "network.nc"
    set_load(client, 5000.0)
    set_load(client, 40.0)
    save(client)
    before = saved_values(nc)
    n = pypsa.Network(str(nc))
    assert n.generators.at["pv", "p_nom_opt"] >= 80.0 and n.meta["vintage_results"]
    set_load(client, 5000.0)
    assert solve(client)["condition"] != "optimal"
    set_load(client, 40.0)
    save(client)
    assert judged(row).state == "current"
    after = saved_values(nc)
    changed = {k for k in before | after if before.get(k) != after.get(k)}
    assert not changed - MAY_DIFFER, sorted(changed)


def test_a_failed_solve_does_not_rescale_the_kept_prices(
    client, install_network, tmp_projects_dir, row
):
    n = hub_network(solved=False, priced=True)
    n.add("Carrier", "grid", co2_emissions=1.0, overwrite=True)
    n.add("Generator", "clean", bus="mv", p_nom=60.0, marginal_cost=500.0)
    n.add("GlobalConstraint", "co2", sense="<=", constant=100.0)
    n.generators.loc["grid_supply", "carrier"] = "grid"
    install_network(n)
    save(client)
    assert solve(client, user_objective_scale=10.0)["condition"] == "optimal"
    save(client)
    nc = project_registry.project_dir(row()) / "network.nc"
    before = pypsa.Network(str(nc))
    assert before.buses_t.marginal_price.to_numpy().max() == pytest.approx(500.0)
    assert before.global_constraints.at["co2", "mu"] != 0
    set_load(client, 5000.0)
    assert solve(client)["condition"] != "optimal"
    set_load(client, 40.0)
    save(client)
    assert judged(row).state == "current"
    after = pypsa.Network(str(nc))
    pd.testing.assert_frame_equal(
        after.buses_t.marginal_price, before.buses_t.marginal_price
    )
    pd.testing.assert_series_equal(
        after.global_constraints["mu"], before.global_constraints["mu"]
    )


def saved_values(nc):
    """Everything a saved network holds, by name: ``meta`` keys, attributes, static columns, series. Not the
    sub-networks: PyPSA derives them from the branches again whenever it needs them."""
    n = pypsa.Network(str(nc))
    out = {f"meta.{k}": json.dumps(v, sort_keys=True) for k, v in n.meta.items()}
    for k, v in vars(n).items():
        if isinstance(v, int | float | str):
            out[k] = repr(v)
    for c in n.components:
        if c.name == "SubNetwork":
            continue
        for k in c.static:
            out[f"{c.name}.{k}"] = c.static[k].to_csv()
        for k, frame in c.dynamic.items():
            if not frame.empty:
                out[f"{c.name}_t.{k}"] = frame.to_csv()
    return out


#: The one thing a failed solve may drop from the kept run: the tag of the copy kept for a stale run
#: (``solve_snapshot.begin``). The copy goes with it.
MAY_DIFFER = {f"meta.{solve_snapshot.TAG_KEY}"}

#: What the settings below record on the network: the list a new record joins.
RECORDED = {
    "meta.firm_power",
    "meta.scuc",
    "meta.contingency_dispatch",
    "Line_t.loss",
    "Transformer_t.loss",
    "_objective_constant",
}

# Settings whose rows and passes write to the network before the solver answers.
RECORDING = {
    "transmission_losses": True,
    "firm_power_k": 1,
    "firm_power_bess_duration_h": 2.0,
    "scuc": True,
    "contingency_scenarios": [
        {
            "kind": "grid_loss",
            "frequency_per_year": 0.1,
            "duration_h": 4.0,
        }
    ],
}


@pytest.fixture
def recording_hub(client, install_network, tmp_projects_dir, row):
    """A hub with a line and a transformer (losses) and gensets (firm power, contingencies), solved and saved."""
    n = hub_network(solved=False, priced=True)
    for carrier in ("AC", "grid", "solar", "gas", "battery"):
        n.add("Carrier", carrier, color="#777777", nice_name=carrier)
    n.add("Bus", "far", v_nom=20.0)
    n.add("Bus", "low", v_nom=20.0)
    n.add("Line", "feeder", bus0="mv", bus1="far", x=0.5, r=0.5, s_nom=30.0)
    n.add("Transformer", "tr", bus0="far", bus1="low", x=0.1, r=0.02, s_nom=30.0)
    n.add("Generator", "remote", bus="low", carrier="solar", p_nom=5.0)
    for i in range(3):
        n.add(
            "Generator",
            f"genset{i}",
            bus="mv",
            carrier="gas",
            p_nom=60.0,
            marginal_cost=200.0 + i,
            capital_cost=1.0,
            committable=True,
        )
    n.links["eh_role"] = "grid_import"
    n.generators["curtailment_cost"] = 0.0
    n.generators.loc["pv", "curtailment_cost"] = 1.0
    install_network(n)
    save(client)
    island = {
        **_sidecar(),
        "units": {"dc_load": {"kind": "load", "critical": True}},
    }
    (project_registry.project_dir(row()) / "island_config.json").write_text(
        json.dumps(island)
    )
    status = solve(client, voll=10000.0, **RECORDING)
    assert status["condition"] == "optimal", status
    save(client)
    return project_registry.project_dir(row()) / "network.nc"


def set_import(client, **values):
    base = {
        "name": "grid_import",
        "bus0": "grid",
        "bus1": "mv",
        "p_nom": 60.0,
        "efficiency": 0.99,
        "p_min_pu": 0.0,
        "capital_cost": 0.0,
        "eh_role": "grid_import",
    }
    _ok(client.put("/api/network/links/grid_import", json=base | values))


# Settings of the failing solve: the rows on, off, refused while they are built, refused before the solve holds
# the network.
OFF = {"scuc": False, "firm_power_k": None, "contingency_scenarios": []}
NOT_THERE = {**RECORDING["contingency_scenarios"][0], "outaged": [["Link", "gone"]]}
FAILS = {
    "infeasible": {},
    "infeasible, rows off": OFF,
    "firm power": {},
    "contingency_refused": {"contingency_scenarios": [NOT_THERE]},
}


@pytest.mark.parametrize("fails", FAILS)
def test_a_failed_solve_that_wrote_nothing_leaves_the_whole_run_as_it_was(
    client, recording_hub, row, fails
):
    """A new record written while the model is built, or cleared before it, fails here. Compared with the
    same edit and undo without a solve."""

    def edit():
        if fails == "firm power":
            set_load(client, 5000.0)  # more than the fleet can carry after the trip
        else:  # a must-run import the site cannot take; its cost moves the constant
            set_import(client, p_nom=400.0, p_min_pu=1.0, capital_cost=9.0)

    def undo():
        set_load(client, 40.0)
        set_import(client)
        save(client)
        assert judged(row).state == "current", judged(row).reason
        return saved_values(recording_hub)

    edit()
    before = undo()
    assert RECORDED <= set(before)
    edit()
    condition = solve(client, **FAILS[fails])["condition"]
    assert fails.split(",")[0] in condition, condition
    _ok(client.put("/api/simulation/solver_config", json=RECORDING))
    after = undo()
    changed = {k for k in before | after if before.get(k) != after.get(k)}
    assert not changed - MAY_DIFFER, sorted(changed)


@pytest.mark.parametrize("gap", ["text", {}, {"windows": None}])
def test_a_stored_comparison_of_another_form_does_not_mark_the_results(gap):
    """A file edited outside the app, and a run stopped before it wrote anything."""
    n = hub_network(solved=False)
    n.meta["operational_gap"] = gap
    with partial_dispatch.Watch(n):
        pass
    assert not partial_dispatch.is_partial(n)
    assert n.meta["operational_gap"] == gap


def test_what_the_failed_solve_added_is_dropped():
    n = hub_network(solved=False)
    n.add("Generator", "late", bus="mv")
    n.generators["p_nom_opt"] = 7.0
    tables = n.components["Link"].dynamic
    before = set(tables)
    with partial_dispatch.Watch(n):
        tables["extra_out"] = pd.DataFrame({"grid_import": [1.0]})
        n.meta["new_record"] = {"rows": 1}
        n.remove("Generator", "late")
        n.generators["p_nom_opt"] = 0.0
    assert set(tables) == before
    assert "new_record" not in n.meta
    assert n.generators["p_nom_opt"].to_dict() == {"grid_supply": 7.0, "pv": 7.0}


def test_only_a_solve_that_succeeds_keeps_what_it_left():
    """Also an error on the way out, after the solve succeeded, puts the results before it back."""
    n = hub_network(solved=False)
    for wrote, complete, error in (
        (False, True, False),
        (True, True, False),
        (True, False, False),
        (True, True, True),
    ):
        n.generators["p_nom_opt"] = 7.0
        with contextlib.suppress(RuntimeError), partial_dispatch.Watch(n) as watch:
            n.generators["p_nom_opt"] = 9.0
            if wrote:
                watch.note()
            if complete:
                watch.complete()
            if error:
                raise RuntimeError
        kept = complete and not error
        assert (n.generators["p_nom_opt"] == (9.0 if kept else 7.0)).all()
        assert not partial_dispatch.is_partial(n)


def test_a_solve_that_wrote_nothing_undoes_a_change_in_place_but_not_the_topology():
    n = hub_network(solved=False)
    n.determine_network_topology()
    n.generators["p_nom_opt"] = 7.0
    assert set(n.sub_networks["carrier"]) == {"AC"}
    n.add("Bus", "island")
    n.buses["carrier"] = "DC"
    before = n.buses["sub_network"].copy()
    with partial_dispatch.Watch(n):
        n.determine_network_topology()
        derived = n.buses["sub_network"].copy()
        n.generators["p_nom_opt"].array[:] = 9.0
        assert (n.generators["p_nom_opt"] == 9.0).all()
    assert derived["island"] != before["island"]
    assert n.buses["sub_network"].to_dict() == derived.to_dict()
    assert set(n.sub_networks["carrier"]) == {"DC"}
    assert (n.generators["p_nom_opt"] == 7.0).all()


def test_the_mark_without_a_dispatch_leaves_no_kept_run():
    """A write that fails before any dispatch is stored: there is no run to call out of date."""
    for solved in (False, True):
        n = hub_network(solved=solved)
        partial_dispatch.note_write(n)
        assert runs.kept_run_stale(SimpleNamespace(network=n)) is solved


def test_clearing_the_dispatch_clears_the_mark():
    from services.dispatch_status import clear_dispatch

    n = hub_network(solved=True)
    partial_dispatch.note_write(n)
    assert clear_dispatch(n)
    assert not partial_dispatch.is_partial(n)


def test_a_power_flow_that_raises_leaves_the_run_before(client, hub, row, monkeypatch):
    """It may have written part of its flows before it failed. Its settings are the edit."""
    from services.solver import pf_seed

    def run_pf(network, *a, **k):
        network.generators_t.p.iloc[0] = 1.0
        raise RuntimeError("diverged")

    def settings(mode):
        return lambda: _ok(
            client.put("/api/simulation/solver_config", json={"mode": mode})
        )

    monkeypatch.setattr(pf_seed, "run_pf", run_pf)
    the_run_before_comes_back(
        client, row, settings("pf"), settings("lopf"), fails(client)
    )


@pytest.fixture
def sizing_hub(
    client, install_network, tmp_projects_dir, row, monkeypatch, session_ctx
):
    """A hub with the app's own result columns and records: PCS and STATCOM sizes, curtailable load, reserves."""
    n = hub_network(solved=False, priced=True)
    add_split_storage(
        n,
        "split",
        "mv",
        "high_c_bess",
        p_nom=5.0,
        power_capital_cost=0.0,
        energy_capital_cost=1.0,
        e_nom_max=20.0,
    )
    pcs_statcom.tag_pcs(n, "split", r=0.2, capital_cost=9.0)
    pcs_statcom.tag_pq_link(
        n,
        "grid_import",
        x_pu=0.12,
        pf=0.98,
        s_n_mva=70.0,
        p_cap_mw=60.0,
        pf_req=0.9999,
        statcom_capital_cost=1.0,
    )
    n.add("Bus", "dc_mv", v_nom=20.0)
    n.add("Link", "cool", bus0="mv", bus1="dc_mv", p_nom=20.0)
    n.add("Load", "it_load", bus="dc_mv", p_set=1.0)
    n.add("Load", "cooling", bus="dc_mv", p_set=3.0)
    terms = dc_curtailment.Terms(price=1.0, share=0.5, max_duration_h=None)
    monkeypatch.setattr(dc_curtailment, "project_terms", lambda: terms)
    install_network(n)
    save(client)
    status = solve(client)
    assert status["condition"] == "optimal", status
    live = session_ctx(client).network
    # Reserves need a price series from the library: their record stands in, and the real solve clears it.
    live.meta[reserve_products.META_KEY] = {"products": ["fcr"]}
    live.storage_units_t["ic_reserve_mw"] = pd.DataFrame(
        {"bess|fcr": 1.0}, index=live.snapshots
    )
    save(client)
    return live


def test_a_failed_solve_keeps_the_apps_own_result_columns(client, sizing_hub, row):
    def held():
        n = sizing_hub
        columns = {
            f"{c.name}.{k}": c.static[k].sort_index().to_json()
            for c in n.components
            if c.name != "SubNetwork"  # derived again from the branches
            for k in c.static
        }
        series = {f"{c.name}_t.{k}" for c in n.components for k in c.dynamic}
        return columns, series, json.loads(json.dumps(n.meta))

    assert sizing_hub.stores["pcs_s_x_opt"].notna().any()
    assert sizing_hub.links["statcom_q_ss_opt"].max() > 0
    assert {
        pcs_statcom.BASIS_KEY,
        dc_curtailment.META_KEY,
        reserve_products.META_KEY,
    } <= set(sizing_hub.meta)
    set_load(client, 95.0)  # the same edit and undo, without a solve
    set_load(client, 40.0)
    before = held()
    kept = [
        ("storage_units_t", "ic_reserve_mw"),
        ("storage_units_t", "p"),
        ("buses_t", dc_curtailment.SERIES_ATTR),
    ]
    frames = [getattr(sizing_hub, t)[k].copy() for t, k in kept]
    assert all(f.size for f in frames)
    set_load(client, 95.0)
    assert solve(client)["condition"] != "optimal"
    set_load(client, 40.0)
    after = held()
    assert after[0] == before[0]
    assert after[1] == before[1]
    changed = {
        k
        for k in before[2].keys() | after[2].keys()
        if before[2].get(k) != after[2].get(k)
    }
    assert not changed - {solve_snapshot.TAG_KEY}
    for (t, k), frame in zip(kept, frames):
        pd.testing.assert_frame_equal(getattr(sizing_hub, t)[k], frame)


def test_a_first_solve_that_fails_leaves_the_project_unsolved(
    client, install_network, tmp_projects_dir, row
):
    install_network(hub_network(solved=False, priced=True))
    set_load(client, 95.0)
    save(client)
    status = solve(client)
    assert "infeasible" in status["condition"], status
    save(client)
    assert judged(row).state == "none"


# ── the watch acts on the watched network only ──


def test_sub_networks_found_while_the_model_is_built_do_not_stop_the_restore():
    n = hub_network(solved=False)
    n.meta["kept"] = 1
    assert "SubNetwork" not in [c.name for c in n.components]
    with partial_dispatch.Watch(n):
        n.determine_network_topology()
        n.meta.clear()
        n.generators["p_nom_opt"] = -1.0
    assert n.meta == {"kept": 1}
    assert (n.generators["p_nom_opt"] != -1.0).all()


def with_load(n, mw):
    n.loads.loc["dc_load", "p_set"] = mw
    assert n.optimize(solver_name="highs")[0] == "ok"
    return n.generators_t.p["grid_supply"].sum()


def test_a_copy_made_during_a_watched_solve_solves_for_itself():
    n = hub_network(solved=False, priced=True)
    n.meta.update(dict.fromkeys(partial_dispatch.FINGERPRINTS, "x"))
    with partial_dispatch.Watch(n) as watch:
        by_deepcopy = n.copy()
        n.optimize(solver_name="highs")
        watch.complete()
        n.meta.update(dict.fromkeys(partial_dispatch.FINGERPRINTS, "x"))
        copies = [by_deepcopy, workflow_tools._network_copy(n)]
        live = n.generators_t.p.copy(), n._objective, dict(n.meta)
        assert n.generators_t.p["grid_supply"].sum() > 0
        for copy in copies:
            assert with_load(copy, 20.0) < live[0]["grid_supply"].sum() / 1.5
        pd.testing.assert_frame_equal(n.generators_t.p, live[0])
        assert (n._objective, dict(n.meta)) == live[1:]


def test_the_copy_a_solve_keeps_solves_for_itself(client, hub, session_ctx):
    ctx = session_ctx(client)
    n, snap = ctx.network, solve_snapshot.held(ctx)
    live = n.generators_t.p.copy(), dict(n.meta)
    assert with_load(snap.copy(), 20.0) < live[0]["grid_supply"].sum() / 1.5
    pd.testing.assert_frame_equal(n.generators_t.p, live[0])
    assert dict(n.meta) == live[1]


def test_a_solve_outdated_only_by_a_solve_rule_is_refused_in_its_own_words(
    hub, row, monkeypatch
):
    from services.solver import solve_rules

    assert judged(row).state == "current"
    monkeypatch.setattr(solve_rules, "outdated_in", lambda ctx: ("a new rule",))
    assert (judged(row).state, judged(row).reason) == (
        "out_of_date",
        runs.RULES_CHANGED,
    )
    message = refused(lambda: ce.run(hub, RUN))
    assert "the app now solves this project more accurately" in message
