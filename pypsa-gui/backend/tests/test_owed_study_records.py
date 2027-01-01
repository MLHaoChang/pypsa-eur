# ruff: noqa: F811  (shared pytest fixtures are imported by name)
"""Readback and write boundaries that keep a study's inputs and effects honest."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event

import pytest
from fastapi import HTTPException

from gridspine.drivers import freshness
from harness import experiment_execution
from models.energy_hub import default_off_grid_pack
from services import campus_electrical_service as ce
from services import campus_island_tuning as cit
from services import chat_tools, control_strategy as cst, gridspine_service as gs
from services import project_registry
from services.adequacy import eh_study, levers
from services.solve_queue import solve_queue
from services.solver import held_reserves
from services.solver_service import SolverConfig
from tests.test_campus_electrical_service import user_and_db  # noqa: F401
from tests.test_campus_island_tuning_apply import _recommend
from tests.test_control_strategy_service import _campus, _make, _run, _sidecar_of, _uid
from tests.test_control_strategy_service import _no_campus_run  # noqa: F401
from tests.test_experiment_case_advancement import arm, invoke, prepared, tool
from tests.test_experiment_reconciliation import fail_checkpoint
from tests.test_gridspine_router import row, study  # noqa: F401
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401


def test_a_grid_code_put_marks_the_control_strategy_stale(client, user_and_db):
    project = _make(user_and_db, name="Grid code switch")
    _run(project)
    base = "/api/campus-electrical/Grid code switch"
    strategy = f"{base}/island/control-strategy"
    before = client.get(strategy)
    assert before.status_code == 200 and before.json()["state"] == "ready", before.text
    saved = client.put(f"{base}/grid-code-setting", json={"profile": "generic_assumed"})
    assert saved.status_code == 200 and saved.json()["id"] == "generic_assumed", (
        saved.text
    )
    after = client.get(strategy)
    assert after.status_code == 200 and after.json()["state"] == "stale", after.text


def test_an_island_apply_waits_for_the_other_writer(client, user_and_db, monkeypatch):
    project = _make(user_and_db, name="Two island writers")
    run = _run(project)
    _recommend(project)
    summary = run / ce.cs.FREQ_SUMMARY_JSON
    summary.write_text(
        json.dumps(
            {
                **json.loads(summary.read_text()),
                "running_rule": ce.RUNNING_RULE,
                "event_rule": ce.EVENT_RULE,
                "hours_rule": ce.HOURS_RULE,
            }
        )
    )
    assert cit.get_settings(project)["state"] == "ready"
    bess_before = _sidecar_of(project)["units"]["bess"]
    strategy = "/api/campus-electrical/Two island writers/island/control-strategy"
    card = client.get(f"{strategy}/card")
    assert card.status_code == 200, card.text

    first_writing, release_first, second_checked = Event(), Event(), Event()
    real_write = cit.write_island_files
    real_plan = cit._plan_apply
    real_lock = ce.campus_file_lock
    blocked = []

    def pause_strategy_write(*args):
        if not first_writing.is_set():
            first_writing.set()
            assert release_first.wait(10), "the test must release the strategy writer"
        return real_write(*args)

    @contextmanager
    def observe_tuning_lock(project):
        lock = real_lock(project)
        acquired = lock.acquire(blocking=False)
        blocked.append(not acquired)
        second_checked.set()
        if not acquired:
            assert lock.acquire(timeout=10), "the tuning writer never acquired the lock"
        try:
            yield
        finally:
            lock.release()

    def observe_tuning_plan(project):
        # Also signal if a regression skips the lock and reads immediately.
        second_checked.set()
        return real_plan(project)

    monkeypatch.setattr(cit, "write_island_files", pause_strategy_write)
    monkeypatch.setattr(ce, "campus_file_lock", observe_tuning_lock)
    monkeypatch.setattr(cit, "_plan_apply", observe_tuning_plan)

    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(
            client.post, f"{strategy}/apply", json={"digest": card.json()["digest"]}
        )
        try:
            if not first_writing.wait(8):
                pytest.fail(
                    f"the strategy did not reach the write: {first.result(timeout=1).text}"
                )
            second = workers.submit(cit.apply_settings, project)
            assert second_checked.wait(8), "the second apply never arrived"
            assert blocked == [True], "tuning reached the shared files without waiting"
        finally:
            release_first.set()
        applied = first.result(timeout=10)
        assert applied.status_code == 200, applied.text
        assert "qu_points" in {change["field"] for change in applied.json()["changes"]}
        # Once it gains the lock, tuning must see that this recommendation
        # was made on the settings before the strategy write.
        with pytest.raises(HTTPException) as exc:
            second.result(timeout=10)
        assert (
            exc.value.status_code == 409 and "recommend them again" in exc.value.detail
        )

    side = _sidecar_of(project)["units"]
    campus = _campus(project)["units"]
    points = [[0.93, 0.33], [0.97, 0.0], [1.03, 0.0], [1.07, -0.33]]
    assert side["pv"]["qu_points"]["value"] == points
    assert campus[_uid(project, "pv")]["island"]["qu_points"]["value"] == points
    assert side["bess"] == bess_before
    assert (
        campus[_uid(project, "bess")]["island"]["droop_pct"] == bess_before["droop_pct"]
    )
    lock = cst.apply_lock(project)
    assert lock.acquire(timeout=1)
    lock.release()


def test_the_lever_note_names_the_base_design_when_it_lacks_reserves(monkeypatch):
    options = [
        {
            "kind": "storage_duration",
            "value": hours,
            "unit": "h",
            "status": "ok",
            "cost_at_target_eur": cost,
            "island_reserves": held_reserves.HELD,
        }
        for hours, cost in [(2, 240), (4, 260)]
    ]
    monkeypatch.setattr(
        levers,
        "compare_lever_scenarios",
        lambda *args, **kw: {
            "kind": "storage_duration",
            "options": options,
            "solves_attempted": 2,
            "comparable_solved": 2,
            "aborted": False,
        },
    )
    study_state = eh_study._Study(
        pack=default_off_grid_pack(),
        network=object(),
        cfg=SolverConfig(),
        lock=None,
        stop_event=Event(),
        log_queue=None,
        store={},
        budget_solves=10,
        solves=1,
        cost_at_target=200.0,
        base_reserves=held_reserves.NOT_HELD,
        pack_h="h",
        sections={},
        records=[],
        pack_notes=[],
    )
    eh_study._stage_levers(study_state)
    status, table, _ = study_state.sections["levers"]
    assert status == "ok" and table["base_cost_eur"] == 200.0
    assert "Plan without the reserves: “Base design”." in table["reserves_note"]
    assert study_state.pack_notes == [f"Levers: {table['reserves_note']}"]


def test_grid_study_status_stays_readable_with_an_invalid_saved_network(client, row):
    project = row[1]
    root = gs.gridspine_dir(project)
    run = gs.run_dir(project)
    run.mkdir(exist_ok=True)
    # The legacy manifest and current input record match the same bytes.
    # The file is readable for hashing, but is not a NetCDF network.
    network = root / "network.nc"
    damaged = b"not a NetCDF network"
    network.write_bytes(damaged)
    (root / "config.json").write_text(json.dumps({"from_network": str(network)}))
    freshness.write_record(run, gs.config_for_dir(root))
    source = {
        "balance": {"checked": True, "largest_gap_mw": 0, "hour": 0},
        "project": {"network_sha256": hashlib.sha256(damaged).hexdigest()},
        "notes": [],
        "unchecked": [],
    }
    (run / "manifest.json").write_text(
        json.dumps(
            {
                "status": "completed",
                "screen": False,
                "dispatch_source": source,
            }
        )
    )
    for artifact in ("loads.csv", "dispatch.csv", "metrics.csv", "selected.csv"):
        (run / artifact).write_text(
            "hour\n"
        )  # completion artifacts, with no selected hours
    result = client.get("/api/gridspine/Router Study/status")
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["status"] == "completed"
    assert body["freshness"] == "stale" and body["stale_inputs"] == ["rules"], body
    assert body["resumable"] is False


def test_a_failed_study_rename_restores_the_previous_study(tmp_path, monkeypatch):
    published, pending = tmp_path / "run", tmp_path / ce._RUN_PARTIAL
    published.mkdir()
    pending.mkdir()
    (published / "study.csv").write_text("previous\n")
    (pending / "study.csv").write_text("replacement\n")
    settings = tmp_path / ce.SETTINGS_FILE
    settings.write_text('{"margin": 0.2}')
    rename = Path.rename

    def fail_install(source, target):
        if source == pending and target == published:
            raise OSError("cannot install the next study")
        return rename(source, target)

    monkeypatch.setattr(Path, "rename", fail_install)
    with pytest.raises(OSError, match="cannot install the next study"):
        ce._publish_run(pending, published, {"margin": 0.6})
    assert published.is_dir(), "the previous study was not restored"
    assert (published / "study.csv").read_text() == "previous\n"
    assert settings.read_text() == '{"margin": 0.2}'
    assert pending.is_dir() and not (tmp_path / ce._RUN_BACKUP).exists()


@pytest.mark.parametrize("phase", ["child_created", "child_saved"])
def test_a_case_created_before_its_receipt_is_not_reported_as_no_effects(
    baseline,
    monkeypatch,
    phase,
):
    _, parent_id, folder = baseline
    eid = prepared()
    _, record = experiment_execution._load(eid)
    child_name = experiment_execution._name(record)
    parent_network = (folder / "network.nc").read_bytes()
    session, armed = arm(eid)
    with monkeypatch.context() as fault:
        fail_checkpoint(fault, phase)
        partial = invoke(session, armed["next_call"])
    assert partial["status"] == "partial"

    with chat_tools._acting() as (db, user):
        child = project_registry.find_project(db, user, child_name)
        assert child is not None and str(child.parent_project_id) == parent_id
    assert (folder / "network.nc").read_bytes() == parent_network
    if phase == "child_created":
        # The ledger records the child while the disk receipt still lacks it.
        with pytest.raises(HTTPException) as exc:
            tool("refresh_experiment", experiment_id=eid)
        assert exc.value.detail["error_kind"] == "experiment_checkpoint_unreadable"
    else:
        current = tool("refresh_experiment", experiment_id=eid)
        call = current["reconciliation"]["next_call"]
        result = tool(call["tool"], **call["args"])
        assert result["reconciliation"]["outcome"] == "unresolved", result
        assert result["status"] == "uncertain" and not result["result_available"]
        assert result["job_id"] is None and "objective" not in result
    with pytest.raises(HTTPException) as exc:
        invoke(session, armed["next_call"])
    assert exc.value.detail["error_kind"] == "experiment_effect_already_reserved"
    assert not solve_queue.list_jobs()
