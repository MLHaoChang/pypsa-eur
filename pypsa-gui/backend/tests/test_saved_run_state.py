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

import json
import threading
import time

import pandas as pd
import pypsa
import pytest
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services import project_registry, saved_solve
from services.provenance_graph import runs
from services.solver import partial_dispatch
from tests.test_campus_electrical_service import hub_network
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


def rewrite(project, *, drop_record=False, meta=None, condition=None):
    """Change what the saved project records about its solve, as an older app version or a failed solve leaves it."""
    d = project_registry.project_dir(project)
    n = pypsa.Network(str(d / "network.nc"))
    if drop_record:
        for key in partial_dispatch._FINGERPRINTS:
            assert n.meta.pop(key), key
    n.meta.update(meta or {})
    n.export_to_netcdf(str(d / "network.nc"))
    if condition is not None:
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


@pytest.mark.parametrize("condition", ["optimal", "time_limit"])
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


# ── solves that stop part-way ──


def test_an_operational_rolling_solve_that_fails_part_way(client, hub, row):
    set_series(client, [40.0] * 6 + [75.0] * 6)
    assert solve(client, **OPERATIONAL)["condition"] == "optimal"
    save(client)
    assert judged(row).state == "current"
    set_pv(client, 3.0)
    assert solve(client)["condition"] != "optimal"
    set_pv(client, 20.0)
    save(client)
    assert judged(row).reason == runs.PARTIAL


def test_an_abort_between_two_windows(client, hub, row, monkeypatch):
    set_series(client, [40.0] * 6 + [55.0] * 6)
    assert solve(client, **ROLLING)["condition"] == "optimal"
    save(client)

    set_pv(client, 10.0)
    real, writes, between = partial_dispatch.note_write, [], threading.Event()

    def note_write(n):
        real(n)
        writes.append(1)
        if len(writes) == 2:  # window 1 is written, window 2 is solved but not
            between.set()
            for _ in range(2000):
                time.sleep(0.01)

    monkeypatch.setattr(partial_dispatch, "note_write", note_write)
    _ok(client.post("/api/simulation/run", json={}))
    assert between.wait(30)
    assert _ok(client.post("/api/simulation/abort"))["cleanup_complete"]
    monkeypatch.setattr(partial_dispatch, "note_write", real)
    set_pv(client, 20.0)
    save(client)
    assert judged(row).reason == runs.PARTIAL


def test_a_myopic_solve_that_fails_in_its_second_period(
    client, install_network, tmp_projects_dir, row
):
    n = hub_network(solved=False, priced=True)
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], n.snapshots]))
    n.investment_periods = [2030, 2035]
    n.loads_t.p_set["dc_load"] = [40.0] * 12 + [75.0] * 12
    install_network(n)
    save(client)
    config = {"solve_strategy": "myopic", "multi_investment_periods": True}
    assert solve(client, **config)["condition"] == "optimal"
    save(client)
    assert judged(row).state == "current"
    set_pv(client, 3.0)
    assert solve(client)["condition"] != "optimal"
    set_pv(client, 20.0)
    save(client)
    assert judged(row).reason == runs.PARTIAL


def test_a_rolling_solve_keeps_the_storage_initial_state(client, hub):
    assert solve(client, **ROLLING)["condition"] == "optimal"
    save(client)
    n = pypsa.Network(str(project_registry.project_dir(hub) / "network.nc"))
    assert n.storage_units.at["bess", "state_of_charge_initial"] == 0.0
