# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A planned stop of a process unit is an input of the plan (task 83, PR 1b; GK A2 (14) point 4)."""

from __future__ import annotations

import json

import pytest

from services.adequacy import planned_stops as S
from services.adequacy import ram_inputs as R
from services.pypsa_service import PyPSAService
from services.workflow_tools import _network_input_fingerprint
from tests.test_planned_stops_in_plan import _site


def _save(folder, *windows) -> None:
    version = R.load_windows(folder).version
    rows = [{"component": c, "start_h": a, "end_h": z} for c, a, z in windows]
    R.save_windows(folder, version, rows, lambda _w: None)


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    n = _site()
    n.add("Generator", "genset", bus="site", p_nom=5.0)
    PyPSAService.set_network(n)
    ctx = PyPSAService.get_active_context()
    monkeypatch.setattr(ctx, "storage_dir", tmp_path, raising=False)
    return ctx


def test_the_part_holds_the_windows_of_process_units_alone(tmp_path):
    n = _site()
    assert (
        S.fingerprint_part(n, tmp_path) is None and S.fingerprint_part(n, None) is None
    )
    _save(tmp_path, ("conveyor", 0, 24))
    assert S.fingerprint_part(n, tmp_path) is None
    _save(tmp_path, ("conveyor", 0, 24), ("mill", 100, 340), ("mill", 10, 20))
    assert json.loads(S.fingerprint_part(n, tmp_path)) == [
        ["mill", 10, 20],
        ["mill", 100, 340],
    ]
    n.links.loc["mill", "eh_process"] = False
    assert S.fingerprint_part(n, tmp_path) is None
    n.links.loc["conveyor", "eh_process"] = True
    assert json.loads(S.fingerprint_part(n, tmp_path)) == [["conveyor", 0, 24]]


def test_a_file_that_cannot_be_read_is_its_own_input(tmp_path):
    (tmp_path / R.MW_FILE).write_text("{not json")
    assert "invalid" in json.loads(S.fingerprint_part(_site(), tmp_path))


def test_a_stop_of_a_process_unit_changes_the_plans_fingerprint_and_no_other_window_does(
    ctx, tmp_path
):
    none = _network_input_fingerprint(ctx)
    _save(tmp_path, ("genset", 0, 24))
    assert _network_input_fingerprint(ctx) == none  # the plan does not read it
    _save(tmp_path, ("genset", 0, 24), ("mill", 100, 340))
    one = _network_input_fingerprint(ctx)
    assert one != none  # a plan from before reads out of date
    _save(tmp_path, ("genset", 0, 24), ("mill", 100, 341))
    moved = _network_input_fingerprint(ctx)
    assert moved not in (none, one)
    _save(tmp_path, ("genset", 0, 24))
    assert _network_input_fingerprint(ctx) == none
    assert _network_input_fingerprint(ctx, exact=True) != _network_input_fingerprint(
        ctx
    )


def _done(ctx, **more) -> dict:
    from services import dirty_state

    return {
        "status": "done",
        "network_revision": dirty_state.revision(ctx),
        "project_dir": ctx.storage_dir,
        **more,
    }


def test_a_stop_moved_after_a_study_read_it_marks_the_front_and_the_comparison(
    ctx, tmp_path
):
    from routers.compare import _sidecars_changed
    from services.adequacy.front_runner import _snapshot_sidecars, front_edited_since

    _save(tmp_path, ("mill", 100, 340))
    read = S.read_now(ctx.network, tmp_path)
    digests = _snapshot_sidecars(tmp_path)[1]
    front = _done(ctx, result={"sidecar_digests": digests}, planned_stops_read=read)
    pick = {"sidecar_digests": digests, "planned_stops_read": read}

    def marked():
        return front_edited_since(front), _sidecars_changed(tmp_path, pick)

    _save(tmp_path, ("mill", 100, 340), ("genset", 0, 24))  # not a process unit
    assert marked() == (False, False)
    for windows in ([("mill", 101, 341)], [("mill", 100, 340), ("mill", 0, 9)], []):
        _save(tmp_path, *windows)
        assert marked() == (True, True), windows
    _save(tmp_path, ("mill", 100, 340))
    assert marked() == (False, False)  # put back
    (tmp_path / R.MW_FILE).write_text("{not json")
    assert marked() == (True, True)


def test_a_private_study_reads_out_of_date_after_a_stop_is_added(ctx, tmp_path):
    import contextlib
    import threading

    from services import study_state
    from services.adequacy import private_study as P

    record = {"status": "running"}
    ctx.solver_state["fmea_sweep"] = record
    with contextlib.ExitStack() as cleanup:
        private = P.enter_private_study(
            ctx.network, lock=threading.RLock(), source_ctx=ctx, cleanup=cleanup
        )
        P.mark_basis(record, ctx, private, "fmea_sweep")
    record.update(status="done", network_revision=private.revision)

    def marked():
        return study_state.edited_since(record, revision=private.revision, ctx=ctx)

    assert marked() is False
    _save(tmp_path, ("mill", 100, 340))
    assert marked() is True
    _save(tmp_path)
    assert marked() is False


@pytest.mark.parametrize("weight", [1.0, 365.0])
def test_a_study_says_of_a_stop_what_its_plan_will_say(ctx, tmp_path, weight):
    import contextlib
    import threading

    from services.adequacy import private_study as P
    from services.adequacy.ram_inputs import recorded_maintenance_note

    n = ctx.network
    n.snapshot_weightings.loc[:, :] = weight  # 365: hours that stand for the year
    _save(tmp_path, ("mill", 10, 20))
    placed = weight == 1.0
    front = S.study_note(n, tmp_path)
    with contextlib.ExitStack() as cleanup:
        private = P.enter_private_study(
            n, lock=threading.RLock(), source_ctx=ctx, cleanup=cleanup
        )
    assert private.maintenance_note == front and private.stop_lines == front
    if placed:
        assert front is None  # in the plan: nothing to say
    else:
        assert front.startswith("Planned stops of process units are not in this plan")
        assert recorded_maintenance_note([front]) == front
    _save(tmp_path, ("mill", 10, 20), ("genset", 0, 24))
    both = S.study_note(n, tmp_path)
    assert both.startswith("1 maintenance window stored, not modelled here")
    assert ("not in this plan" in both) is not placed
    assert "mill" not in n.links_t.p_max_pu.columns and S.NOT_PLACED_KEY not in n.meta


def test_a_study_reads_out_of_date_when_a_stop_of_its_units_changes(tmp_path):
    n = _site()
    _save(tmp_path, ("mill", 100, 340))
    read = S.read_now(n, tmp_path)
    assert not S.moved(tmp_path, read)
    assert not S.moved(None, read) and not S.moved(tmp_path, None)
    _save(tmp_path, ("mill", 100, 340), ("genset", 0, 24))
    assert not S.moved(tmp_path, read)
    _save(tmp_path, ("mill", 100, 341))
    assert S.moved(tmp_path, read)
    (tmp_path / R.MW_FILE).write_text("{not json")
    assert S.moved(tmp_path, read)


def test_a_loop_may_not_apply_after_a_stop_of_its_units_changed(
    ctx, tmp_path, monkeypatch
):
    from services import dirty_state
    from services.adequacy import front_runner, private_study

    monkeypatch.setattr(front_runner, "study_basis_changed", lambda *a: False)
    monkeypatch.setattr(R, "inputs_changed", lambda *a: False)
    _save(tmp_path, ("mill", 100, 340))
    record = {
        "project_dir": tmp_path,
        "planned_stops_read": S.read_now(_site(), tmp_path),
    }
    with ctx.solver_state_lock:
        ctx.solver_state["study"] = record
    revision = dirty_state.revision(ctx)
    assert private_study.final_apply_allowed(ctx, "study", record, revision)
    _save(tmp_path, ("mill", 100, 341))
    assert not private_study.final_apply_allowed(ctx, "study", record, revision)
    ctx.solver_state.pop("study")


@pytest.mark.parametrize(
    "read, folder",
    [
        ("text", None),
        (3, None),
        (["mill"], None),
        ({"units": ["mill"]}, None),
        ({"units": "mill", "part": None}, None),
        ({"units": [["mill"]], "part": None}, None),
        ({"units": ["mill"], "part": 4}, None),
        ({"units": ["mill"], "part": None}, 7),
        ({"units": ["mill"], "part": None}, "a\0b"),
    ],
)
def test_an_odd_saved_record_reads_out_of_date(ctx, read, folder):
    from routers import results

    record = _done(ctx, planned_stops_read=read)
    if folder is not None:
        record["project_dir"] = folder
    _save(ctx.storage_dir, ("mill", 100, 340))
    assert S.moved(record["project_dir"], read) is True
    ctx.solver_state["eh_study"] = record
    assert results.get_eh_study()["edited_since_study"] is True
