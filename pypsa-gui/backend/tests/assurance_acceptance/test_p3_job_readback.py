# ruff: noqa: F811
"""A3.6 (AA 40, PR d): the job, cut and cancel tools are read back from the
queue rows, the registries and the files they change.

The right store is made by the service itself where it can run here (the
queue, the cuts file, the GFM planner); the wrong one is written by the test.
A successful return with a wrong read-back is not completed, and an absent or
unreadable store never reads verified.
"""

import json
import threading
import time

import pytest
from fastapi import HTTPException

from db.models import SolveJobRow
from harness import effect_map, job_readback, outcomes
from services import campus_electrical_service as ce
from services import campus_island_cuts as cic
from services import campus_island_tuning as cit
from services import gridspine_service as gs
from services import solve_queue as sq
from tests.test_campus_run_queue import _clean_queue, _job, _wait, fake_run, hub  # noqa: F401
from tests.test_campus_island_tuning import REC, fake_recommend  # noqa: F401

TOOLS = {
    "campus_run_study",
    "campus_recommend_gfm_settings",
    "gridspine_run_pipeline",
    "campus_apply_gfm_settings",
    "campus_apply_island_cuts",
    "campus_remove_island_cut",
    "campus_clear_island_cuts",
    "campus_start_milp",
    "campus_cancel_milp",
    "campus_cancel_island_cuts",
}
NAME = "Queue Hub"


def _note(tool, **args):
    return outcomes.note_write(tool, {"project_id": NAME, **args})


def _verdict(note):
    return outcomes.project_write(note)


@pytest.fixture(autouse=True)
def _restore_job_registries():
    """The cancel and start tests seed the process-wide job registries with
    fake-thread records; leave them as found so no later test joins one."""
    jobs, milp = dict(cic._JOBS), dict(ce._MILP_JOBS)
    yield
    cic._JOBS.clear()
    cic._JOBS.update(jobs)
    ce._MILP_JOBS.clear()
    ce._MILP_JOBS.update(milp)


def test_the_job_tools_are_exactly_these_and_verified():
    assert outcomes.CAMPUS_JOB_TOOLS == TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert tool in outcomes.WRITE_TOOLS


# ── queued jobs: solve_jobs rows ────────────────────────────────────────────


def test_a_queued_campus_study_with_the_requested_settings_is_completed(
    hub, monkeypatch
):
    _db, user, project = hub
    monkeypatch.setattr(ce, "run", fake_run([]))
    note = _note("campus_run_study", k=2, pf=0.95)
    ce.enqueue_run(project, {"k": 2, "pf": 0.95}, user)
    assert _verdict(note)["outcome"] == "completed"


def test_a_queued_study_with_other_settings_is_not_completed(hub, monkeypatch):
    _db, user, project = hub
    monkeypatch.setattr(ce, "run", fake_run([]))
    note = _note("campus_run_study", k=2, pf=0.95)
    ce.enqueue_run(project, {"k": 3, "pf": 0.95}, user)
    verdict = _verdict(note)
    assert (verdict["outcome"], verdict["reason"]) == ("partial", "not_as_requested")


def test_a_study_that_queued_nothing_is_failed(hub):
    note = _note("campus_run_study", k=2)
    assert _verdict(note)["outcome"] == "failed"
    assert outcomes.project_raised(note)["outcome"] == "failed"


def test_a_study_refused_while_another_job_is_queued_reads_failed(hub, monkeypatch):
    _db, user, project = hub
    gate = threading.Event()
    monkeypatch.setattr(ce, "run", fake_run([], gate=gate))
    ce.enqueue_run(project, {}, user)
    note = _note("campus_run_study")
    with pytest.raises(HTTPException):
        ce.enqueue_run(project, {}, user)
    assert outcomes.project_raised(note)["outcome"] == "failed"
    gate.set()


def test_a_study_whose_row_has_another_kind_is_not_completed(hub, monkeypatch):
    _db, user, project = hub
    monkeypatch.setattr(ce, "run", fake_run([]))
    note = _note("campus_run_study")
    ce.enqueue_run(project, {}, user)
    row = _db.query(SolveJobRow).filter_by(project_id=NAME).one()
    row.kind = sq.KIND_SOLVE
    _db.commit()
    assert _verdict(note)["outcome"] == "partial"


def test_a_recommendation_job_is_read_by_its_action_and_flag(hub, monkeypatch):
    _db, user, project = hub
    (ce.campus_dir(project) / "run").mkdir(exist_ok=True)
    (ce.campus_dir(project) / "run" / ce.cs.FREQ_EVENTS_CSV).write_text(
        "period,hour,event\n"
    )
    monkeypatch.setattr(cit, "recommend", fake_recommend([]))
    note = _note("campus_recommend_gfm_settings", allow_i_max=True)
    cit.enqueue_settings(project, user, allow_i_max=True)
    assert _verdict(note)["outcome"] == "completed"


def test_a_recommendation_with_the_other_flag_is_not_completed(hub, monkeypatch):
    _db, user, project = hub
    (ce.campus_dir(project) / "run").mkdir(exist_ok=True)
    (ce.campus_dir(project) / "run" / ce.cs.FREQ_EVENTS_CSV).write_text(
        "period,hour,event\n"
    )
    monkeypatch.setattr(cit, "recommend", fake_recommend([]))
    note = _note("campus_recommend_gfm_settings", allow_i_max=False)
    cit.enqueue_settings(project, user, allow_i_max=True)
    assert _verdict(note)["reason"] == "not_as_requested"


def test_a_gridspine_run_is_a_gridspine_row_with_no_settings(hub, monkeypatch):
    db, user, _project = hub
    out = gs.create_study(
        db,
        user,
        "Spine Run",
        config={"hours": 2, "k": 1, "window": 24, "overlap": 0, "screen": False},
    )
    row = db.get(type(_project), __import__("uuid").UUID(out["id"]))
    monkeypatch.setattr(gs, "run_study", lambda *a, **k: None)
    note = outcomes.note_write("gridspine_run_pipeline", {"project_id": "Spine Run"})
    gs.run_pipeline(db, row, user)
    assert _verdict(note)["outcome"] == "completed"


# ── the cuts file ───────────────────────────────────────────────────────────

CUT = {
    "period": 2030,
    "hour": 5,
    "scenario": "seamless",
    "event": "E1",
    "kind": "inertia",
    "required": 1.0,
    "current": 0.5,
    "delta": 0.5,
    "unit": "MW·s",
}
OTHER = {**CUT, "hour": 6}


def _cuts(project, cuts=(CUT, OTHER)):
    cic._write(project, {"cuts": list(cuts), "trials": [{"trial": 1}]})


def _remove(**extra):
    return _note(
        "campus_remove_island_cut", period=2030, hour=5, kind="inertia", **extra
    )


def test_a_removed_cut_that_left_the_others_is_completed(hub):
    _db, _user, project = hub
    _cuts(project)
    note = _remove()
    cic.remove_cut(project, period=2030, hour=5, kind="inertia")
    assert _verdict(note)["outcome"] == "completed"


def test_a_removal_that_changed_nothing_is_failed(hub):
    _db, _user, project = hub
    _cuts(project)
    assert _verdict(_remove())["outcome"] == "failed"


def test_a_removal_that_dropped_another_cut_too_is_not_completed(hub):
    _db, _user, project = hub
    _cuts(project)
    note = _remove()
    cic._write(project, {"cuts": [], "trials": [{"trial": 1}]})
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_removal_that_dropped_the_trials_is_not_completed(hub):
    _db, _user, project = hub
    _cuts(project)
    note = _remove()
    cic._write(project, {"cuts": [OTHER], "trials": []})
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_removal_of_a_cut_that_is_not_there_reads_failed(hub):
    _db, _user, project = hub
    _cuts(project, [OTHER])
    note = _remove()
    with pytest.raises(HTTPException):
        cic.remove_cut(project, period=2030, hour=5, kind="inertia")
    assert outcomes.project_raised(note)["outcome"] == "failed"
    assert _verdict(note)["outcome"] == "failed"


def test_clearing_the_cuts_is_completed_when_the_file_is_gone(hub):
    _db, _user, project = hub
    _cuts(project)
    note = _note("campus_clear_island_cuts")
    cic.clear_cuts(project)
    assert _verdict(note)["outcome"] == "completed"


def test_clearing_that_left_the_file_is_not_completed(hub):
    _db, _user, project = hub
    _cuts(project)
    assert _verdict(_note("campus_clear_island_cuts"))["outcome"] == "failed"


# ── the registries: start and cancel ────────────────────────────────────────


def _record(
    project, *, state="running", started=None, thread=None, stop=False, shape="cuts"
):
    event = threading.Event()
    if stop:
        event.set()
    return {
        **({"trials": 0} if shape == "cuts" else {"iteration": None}),
        "state": state,
        "project": project.name,
        "started_at": started or time.time(),
        "finished_at": None,
        "thread": thread,
        "stop_event": event,
    }


def test_a_started_cuts_job_with_a_new_record_is_completed(hub):
    _db, _user, project = hub
    note = _note("campus_apply_island_cuts")
    cic._JOBS[cic._job_key(project)] = _record(project)
    assert _verdict(note)["outcome"] == "completed"


def test_a_start_that_left_the_old_record_is_failed(hub):
    _db, _user, project = hub
    cic._JOBS[cic._job_key(project)] = _record(project, state="done", started=1.0)
    note = _note("campus_apply_island_cuts")
    assert _verdict(note)["outcome"] == "failed"


def test_a_start_whose_record_names_another_project_is_not_completed(hub):
    _db, _user, project = hub
    note = _note("campus_apply_island_cuts")
    record = _record(project)
    record["project"] = "Elsewhere"
    cic._JOBS[cic._job_key(project)] = record
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_start_whose_record_is_older_than_the_call_is_not_completed(hub):
    _db, _user, project = hub
    note = _note("campus_apply_island_cuts")
    cic._JOBS[cic._job_key(project)] = _record(project, started=note["at"] - 100)
    assert _verdict(note)["outcome"] == "uncertain"


class _Thread:
    def __init__(self, alive):
        self.ident = 1
        self._alive = alive

    def is_alive(self):
        return self._alive


@pytest.mark.parametrize(
    "tool, registry, keyer",
    [
        ("campus_cancel_island_cuts", cic._JOBS, cic._job_key),
        ("campus_cancel_milp", ce._MILP_JOBS, ce._milp_key),
    ],
)
class TestCancel:
    def _setup(self, project, tool, registry, keyer, *, thread):
        key = keyer(project)
        record = _record(project, thread=thread)
        registry[key] = record
        return key, record, _note(tool)

    def test_a_job_that_stopped_and_exited_reads_cancelled(
        self, hub, tool, registry, keyer
    ):
        _db, _user, project = hub
        key, record, note = self._setup(
            project, tool, registry, keyer, thread=_Thread(True)
        )
        record.update(state="cancelled")
        record["stop_event"].set()
        record["thread"] = _Thread(False)
        assert _verdict(note)["outcome"] == "cancelled"

    def test_a_job_still_running_with_the_stop_set_is_only_requested(
        self, hub, tool, registry, keyer
    ):
        _db, _user, project = hub
        _key, record, note = self._setup(
            project, tool, registry, keyer, thread=_Thread(True)
        )
        record["stop_event"].set()
        verdict = _verdict(note)
        assert (verdict["outcome"], verdict["reason"]) == (
            "cancel_requested",
            "stop_unconfirmed",
        )

    def test_a_cancelled_state_with_the_thread_alive_is_only_requested(
        self, hub, tool, registry, keyer
    ):
        _db, _user, project = hub
        _key, record, note = self._setup(
            project, tool, registry, keyer, thread=_Thread(True)
        )
        record.update(state="cancelled")
        record["stop_event"].set()
        assert _verdict(note)["outcome"] == "cancel_requested"

    def test_a_job_whose_stop_was_never_set_reads_failed(
        self, hub, tool, registry, keyer
    ):
        _db, _user, project = hub
        _key, _record_, note = self._setup(
            project, tool, registry, keyer, thread=_Thread(True)
        )
        assert _verdict(note)["outcome"] == "failed"

    def test_a_job_that_finished_on_its_own_is_partial(
        self, hub, tool, registry, keyer
    ):
        _db, _user, project = hub
        _key, record, note = self._setup(
            project, tool, registry, keyer, thread=_Thread(True)
        )
        record.update(state="done")
        record["thread"] = _Thread(False)
        assert _verdict(note)["outcome"] == "partial"

    def test_a_registry_dropped_by_a_restart_is_not_evidenced(
        self, hub, tool, registry, keyer
    ):
        _db, _user, project = hub
        key, _record_, note = self._setup(
            project, tool, registry, keyer, thread=_Thread(True)
        )
        registry.pop(key)
        verdict = _verdict(note)
        assert (verdict["outcome"], verdict["reason"]) == (
            "uncertain",
            "readback_failed",
        )

    def test_another_job_in_the_registry_is_not_this_one(
        self, hub, tool, registry, keyer
    ):
        _db, _user, project = hub
        key, _record_, note = self._setup(
            project, tool, registry, keyer, thread=_Thread(True)
        )
        registry[key] = _record(
            project, state="cancelled", thread=_Thread(False), stop=True
        )
        assert _verdict(note)["outcome"] == "uncertain"

    def test_nothing_running_before_reads_failed(self, hub, tool, registry, keyer):
        _db, _user, project = hub
        key = keyer(project)
        registry[key] = _record(project, state="done", thread=_Thread(False))
        note = _note(tool)
        assert _verdict(note)["outcome"] == "failed"

    def test_no_job_at_all_reads_failed(self, hub, tool, registry, keyer):
        _db, _user, project = hub
        registry.pop(keyer(project), None)
        assert _verdict(_note(tool))["outcome"] == "failed"


# ── apply_gfm: the planned files and the applied record ─────────────────────

CHANGE = {"unit": "u1", "field": "droop", "from": 1, "to": 2}


def _fake_plan(project, monkeypatch):
    """A plan the service would make, with paths inside the project."""
    base = ce.campus_dir(project)
    base.mkdir(parents=True, exist_ok=True)
    plan = {
        "sidecar_path": base / "island.json",
        "sidecar_text": '{"units": {"a": 1}}',
        "campus_path": base / ce.CAMPUS_FILE,
        "campus_text": "campus: new\n",
        "study_path": base / "island_study.json",
        "old_sidecar": "{}",
        "changes": [CHANGE],
    }
    monkeypatch.setattr(cit, "_plan_apply", lambda _p: plan)
    plan["study_path"].write_text("old")
    return plan


def _apply(
    project, plan, *, sidecar=None, campus=None, keep_study=False, record=(CHANGE,)
):
    plan["sidecar_path"].write_text(
        plan["sidecar_text"] if sidecar is None else sidecar
    )
    plan["campus_path"].write_text(plan["campus_text"] if campus is None else campus)
    if not keep_study:
        plan["study_path"].unlink(missing_ok=True)
    if record is not None:
        (plan["sidecar_path"].parent / cit.APPLIED_FILE).write_text(
            json.dumps({"changes": list(record)})
        )


def test_an_applied_setting_with_every_planned_file_is_completed(hub, monkeypatch):
    _db, _user, project = hub
    plan = _fake_plan(project, monkeypatch)
    note = _note("campus_apply_gfm_settings")
    _apply(project, plan)
    assert _verdict(note)["outcome"] == "completed"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"sidecar": "{}"},
        {"campus": "campus: old\n"},
        {"keep_study": True},
        {"record": None},
        {"record": ()},
    ],
    ids=["sidecar", "campus", "study_kept", "no_record", "record_misses_change"],
)
def test_an_apply_with_a_wrong_or_missing_part_is_not_completed(
    hub, monkeypatch, kwargs
):
    _db, _user, project = hub
    plan = _fake_plan(project, monkeypatch)
    note = _note("campus_apply_gfm_settings")
    _apply(project, plan, **kwargs)
    assert _verdict(note)["outcome"] != "completed"


def test_an_apply_that_wrote_nothing_is_failed(hub, monkeypatch):
    _db, _user, project = hub
    plan = _fake_plan(project, monkeypatch)
    note = _note("campus_apply_gfm_settings")
    assert _verdict(note)["outcome"] == "failed"
    assert plan["study_path"].exists()


def test_an_apply_the_service_refuses_reads_failed(hub, monkeypatch):
    _db, _user, project = hub

    def refuse(_p):
        raise HTTPException(status_code=409, detail="no recommendation")

    monkeypatch.setattr(cit, "_plan_apply", refuse)
    assert _verdict(_note("campus_apply_gfm_settings"))["outcome"] == "failed"


# ── start_milp: run_milp basis and the registry record ──────────────────────


def _milp_inputs(project, monkeypatch, names=("a.csv", "b.csv")):
    d = ce.campus_dir(project)
    run = d / "run"
    run.mkdir(parents=True, exist_ok=True)
    for n in names:
        (run / n).write_text(f"data {n}")
    monkeypatch.setattr(ce, "_milp_inputs", lambda: tuple(names))
    return d


def _settings(project, **given):
    from routers.campus_electrical import RunSettings

    return ce._settings(
        RunSettings(**given).model_dump(), ce.profiles(project), project
    )


def _milp_record(project, started=None):
    ce._MILP_JOBS[ce._milp_key(project)] = _record(
        project, started=started, shape="milp"
    )


def test_a_milp_start_with_the_requested_basis_and_a_new_record_is_completed(
    hub, monkeypatch
):
    _db, _user, project = hub
    d = _milp_inputs(project, monkeypatch)
    note = _note("campus_start_milp")
    ce._prepare_milp_dir(d, _settings(project))
    _milp_record(project)
    assert _verdict(note)["outcome"] == "completed"


def test_a_milp_start_with_other_settings_is_not_completed(hub, monkeypatch):
    _db, _user, project = hub
    d = _milp_inputs(project, monkeypatch)
    note = _note("campus_start_milp")
    ce._prepare_milp_dir(d, {**_settings(project), "k": 99})
    _milp_record(project)
    assert _verdict(note)["outcome"] != "completed"


def test_a_milp_start_whose_copied_input_changed_is_not_completed(hub, monkeypatch):
    _db, _user, project = hub
    d = _milp_inputs(project, monkeypatch)
    note = _note("campus_start_milp")
    ce._prepare_milp_dir(d, _settings(project))
    (d / ce.MILP_SUBDIR / "a.csv").write_text("tampered")
    _milp_record(project)
    assert _verdict(note)["outcome"] != "completed"


def test_a_milp_start_with_an_old_record_is_not_completed(hub, monkeypatch):
    _db, _user, project = hub
    d = _milp_inputs(project, monkeypatch)
    ce._MILP_JOBS[ce._milp_key(project)] = _record(
        project, state="done", started=1.0, shape="milp"
    )
    note = _note("campus_start_milp")
    ce._prepare_milp_dir(d, _settings(project))
    assert _verdict(note)["outcome"] != "completed"


@pytest.mark.parametrize("same", [True, False])
def test_a_waiting_milp_start_is_completed_with_the_settings_asked_for(hub, monkeypatch, same):
    """run_milp/ is set up when its turn comes, so its record is what there is to read."""
    _db, _user, project = hub
    _milp_inputs(project, monkeypatch)
    note = _note("campus_start_milp", k=2)
    record = _record(project, state="queued", shape="milp")
    record["settings"] = _settings(project, k=2 if same else 3)
    ce._MILP_JOBS[ce._milp_key(project)] = record
    assert (_verdict(note)["outcome"] == "completed") is same


@pytest.mark.parametrize("same", [True, False])
def test_a_milp_start_that_queued_the_campus_study_first_is_completed(hub, monkeypatch, same):
    _db, user, project = hub
    monkeypatch.setattr(ce, "run", fake_run([]))
    monkeypatch.setattr(ce, "_milp_after_run", lambda p: None)
    note = _note("campus_start_milp", k=2)
    ce.enqueue_run(project, _settings(project, k=2 if same else 3), user)
    assert (_verdict(note)["outcome"] == "completed") is same


def test_a_waiting_milp_job_that_was_taken_out_of_the_queue_reads_cancelled(hub):
    _db, _user, project = hub
    record = _record(project, state="queued", shape="milp")
    ce._MILP_JOBS[ce._milp_key(project)] = record
    note = _note("campus_cancel_milp")
    assert _verdict(note)["outcome"] != "cancelled"
    record["state"] = "cancelled"
    assert _verdict(note)["outcome"] == "cancelled"


def test_a_milp_start_that_prepared_nothing_is_failed(hub, monkeypatch):
    _db, _user, project = hub
    _milp_inputs(project, monkeypatch)
    note = _note("campus_start_milp")
    assert _verdict(note)["outcome"] == "failed"


# ── unreadable stores, refused calls, a handler that raised ─────────────────


def _raised(note):
    return outcomes.project_raised(note)


def test_an_unreadable_cuts_file_is_uncertain_never_verified(hub, monkeypatch):
    _db, _user, project = hub
    _cuts(project)
    note = _remove()
    cic._write(project, {"cuts": [OTHER], "trials": [{"trial": 1}]})

    monkeypatch.setattr(
        job_readback, "_read", lambda path: (_ for _ in ()).throw(PermissionError("x"))
    )
    verdict = _verdict(note)
    assert verdict["outcome"] == "uncertain"
    assert verdict["reason"] == "readback_failed"


def test_an_unreadable_queue_is_uncertain(hub, monkeypatch):
    _db, user, project = hub
    monkeypatch.setattr(ce, "run", fake_run([]))
    note = _note("campus_run_study", k=2, pf=0.95)
    ce.enqueue_run(project, {"k": 2, "pf": 0.95}, user)
    monkeypatch.setattr(
        job_readback, "_rows", lambda key: (_ for _ in ()).throw(OSError("db"))
    )
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_removal_of_a_cut_that_is_not_there_changes_nothing_and_reads_failed(hub):
    _db, _user, project = hub
    _cuts(project, cuts=(OTHER,))
    note = _remove()
    assert note.get("refused")
    assert _verdict(note)["outcome"] == "failed"


def test_a_refused_call_that_changed_the_store_is_uncertain(hub):
    _db, _user, project = hub
    _cuts(project, cuts=(OTHER,))
    note = _remove()
    cic._write(project, {"cuts": [], "trials": []})
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_removal_that_raised_with_the_file_untouched_is_failed(hub):
    _db, _user, project = hub
    _cuts(project)
    note = _remove()
    assert _raised(note)["outcome"] == "failed"


def test_a_removal_that_raised_after_writing_is_uncertain(hub):
    _db, _user, project = hub
    _cuts(project)
    note = _remove()
    cic._write(project, {"cuts": [OTHER], "trials": []})
    assert _raised(note)["outcome"] == "uncertain"


def test_a_queue_call_that_raised_with_no_new_row_is_failed(hub):
    note = _note("campus_run_study", k=2)
    assert _raised(note)["outcome"] == "failed"


def test_a_queue_call_that_raised_after_queueing_is_uncertain(hub, monkeypatch):
    _db, user, project = hub
    monkeypatch.setattr(ce, "run", fake_run([]))
    note = _note("campus_run_study", k=2)
    ce.enqueue_run(project, {"k": 2}, user)
    assert _raised(note)["outcome"] == "uncertain"


def test_a_cancel_that_raised_with_the_registry_untouched_is_failed(hub):
    _db, _user, project = hub
    cic._JOBS[cic._job_key(project)] = _record(project)
    note = _note("campus_cancel_island_cuts")
    assert _raised(note)["outcome"] == "failed"


def test_a_job_start_that_raised_with_nothing_changed_is_failed(hub, monkeypatch):
    _db, _user, project = hub
    _milp_inputs(project, monkeypatch)
    assert _raised(_note("campus_start_milp"))["outcome"] == "failed"


def test_an_apply_that_raised_with_nothing_written_is_failed(hub, monkeypatch):
    _db, _user, project = hub
    _fake_plan(project, monkeypatch)
    assert _raised(_note("campus_apply_gfm_settings"))["outcome"] == "failed"


def test_no_note_is_uncertain():
    assert job_readback.classify(None, None)["reason"] == "no_submission"
    assert (
        job_readback.classify({"tool": "x", "error": True}, {})["outcome"]
        == "uncertain"
    )


def test_a_queue_tool_adds_nothing_extra(hub, monkeypatch):
    _db, user, project = hub
    monkeypatch.setattr(ce, "run", fake_run([]))
    note = _note("campus_run_study", k=2)
    ce.enqueue_run(project, {"k": 2}, user)
    assert "paths_extra" not in _verdict(note)


# ── branches the flows above do not reach (mutants) ─────────────────────────


def _queue_note(config=None):
    return {
        "tool": "campus_run_study",
        "rows_before": set(),
        "want": {"kind": "campus", "config": config},
    }


def test_no_new_row_is_failed_not_as_requested():
    got = job_readback.classify(_queue_note(), {"rows": {}})
    assert got == {"outcome": "failed", "reason": "not_as_requested"}


def test_two_new_rows_are_partial_wrong_count():
    rows = {"a": ("campus", "queued", None), "b": ("campus", "queued", None)}
    got = job_readback.classify(_queue_note(), {"rows": rows})
    assert got == {"outcome": "partial", "reason": "wrong_count"}


def test_an_empty_stored_config_is_no_config():
    got = job_readback.classify(
        _queue_note(), {"rows": {"a": ("campus", "queued", "")}}
    )
    assert got["outcome"] == "completed"


def _files_note(**plan):
    return {"tool": "campus_apply_gfm_settings", "plan": plan}


def test_a_record_missing_one_planned_change_is_not_done():
    a, b = {"unit": "a"}, {"unit": "b"}
    note = _files_note(want={}, applied=("rec.json", [a, b]))
    read_ = {
        "data": {"rec.json": json.dumps({"changes": [a]}).encode()},
        "after_files": {},
    }
    assert job_readback._files_not_done(note, read_) == ["rec.json"]


@pytest.mark.parametrize(
    "basis",
    [
        {"settings": {"k": 1}, "inputs": ["a"]},
        {"settings": {"k": 1}, "inputs": {}},
    ],
    ids=["inputs_not_a_dict", "inputs_empty"],
)
def test_a_malformed_milp_basis_is_not_done(basis):
    note = _files_note(want={}, basis=("m/basis.json", {"k": 1}))
    read_ = {"data": {"m/basis.json": json.dumps(basis).encode()}, "after_files": {}}
    assert job_readback._files_not_done(note, read_) == ["m/basis.json"]


def test_unsorted_paths_not_done_are_reported_sorted():
    note = {
        "tool": "campus_apply_gfm_settings",
        "files": {},
        "plan": {"want": {"z": "h", "a": "h"}},
    }
    got = job_readback.classify(note, {"data": {}, "after_files": {}})
    assert got["paths_not_done"] == ["a", "z"]


def test_a_milp_start_in_the_same_instant_as_the_call_is_completed():
    view = {
        "started_at": 5.0,
        "project": "P",
        "state": "running",
        "shape": "milp",
    }
    rec = object()

    class _P:
        name = "P"

    note = {
        "tool": "campus_start_milp",
        "plan": {"want": {}, "basis": ("m/b.json", {})},
        "record": None,
        "view": None,
        "at": 5.0,
        "project": _P,
        "files": {},
    }
    basis = json.dumps({"settings": {}, "inputs": {"a": _sha_of(b"x")}}).encode()
    read_ = {
        "record": rec,
        "view": view,
        "data": {"m/b.json": basis, "m/a": b"x"},
        "after_files": {"m/b.json": "1", "m/a": "2"},
    }
    assert job_readback.classify(note, read_)["outcome"] == "completed"
    read_["view"] = {**view, "started_at": 4.9}
    assert job_readback.classify(note, read_)["outcome"] != "completed"


def _sha_of(data):
    return job_readback._sha(data)


def test_a_start_with_the_registry_gone_is_not_evidenced():
    note = {
        "tool": "campus_apply_island_cuts",
        "record": None,
        "view": None,
        "at": 1.0,
        "project": type("P", (), {"name": "P"}),
    }
    got = job_readback.classify(note, {"record": None, "view": None})
    assert got == {
        "outcome": "uncertain",
        "reason": "readback_failed",
        "check": "process_local",
    }


def test_a_view_of_a_never_started_thread_has_not_exited():
    stub = type("P", (), {"name": "P"})
    record = _record(
        stub, state="cancelled", thread=threading.Thread(target=lambda: None)
    )
    assert job_readback._view(record, lambda _r: False)["exited"] is False


def test_a_job_that_ended_by_itself_with_stop_set_is_partial():
    rec = object()
    note = {
        "tool": "campus_cancel_island_cuts",
        "view": {"running": True},
        "record": rec,
    }
    view = {"state": "running", "running": False, "stop": True, "exited": False}
    got = job_readback.classify(note, {"record": rec, "view": view})
    assert got["outcome"] == "partial"


def test_a_refused_milp_start_watches_the_run_milp_dir(hub, monkeypatch):
    _db, _user, project = hub
    _milp_inputs(project, monkeypatch)
    monkeypatch.setattr(
        ce,
        "_settings",
        lambda *a, **k: (_ for _ in ()).throw(HTTPException(409, "busy")),
    )
    note = _note("campus_start_milp")
    assert note["refused"] and "files" in note["before"]


# ── GK B (91) P3: a non-FileNotFoundError OSError is uncertain, classify never raises ──


def test_a_permission_error_reading_a_watched_directory_is_uncertain(hub, monkeypatch):
    _db, _user, project = hub
    d = _milp_inputs(project, monkeypatch)
    note = _note("campus_start_milp")
    ce._prepare_milp_dir(d, _settings(project))
    _milp_record(project)

    def denied(*_a, **_k):
        raise PermissionError("denied")

    monkeypatch.setattr(job_readback, "_dir_files", denied)
    got = _verdict(note)
    assert (got["outcome"], got["reason"]) == ("uncertain", "readback_failed")


@pytest.mark.parametrize("tool", sorted(TOOLS))
@pytest.mark.parametrize(
    "read_", [None, {}, {"error": "x"}, {"rows": 1}, {"data": None}]
)
def test_classify_never_raises_on_a_malformed_read(tool, read_):
    for note_ in (None, {"tool": tool}, {"tool": tool, "error": True}):
        job_readback.classify(note_, read_)


# ── GK B (91) #2590: real read errors, bounded lock, G1, G4 ─────────────────


def test_a_file_that_is_missing_reads_absent_and_other_errors_raise(
    tmp_path, monkeypatch
):
    assert job_readback._read(tmp_path / "none") is None
    real = type(tmp_path).read_bytes

    def denied(self):
        raise PermissionError("denied")

    monkeypatch.setattr(type(tmp_path), "read_bytes", denied)
    with pytest.raises(job_readback._Unreadable):
        job_readback._read(tmp_path / "x")
    monkeypatch.setattr(type(tmp_path), "read_bytes", real)


def test_a_walk_that_cannot_list_a_folder_raises_not_empty(tmp_path, monkeypatch):
    import os

    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "f").write_text("x")
    real = os.scandir

    def scandir(path="."):
        if str(path).endswith("sub"):
            raise PermissionError("denied")
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    with pytest.raises(job_readback._Unreadable):
        job_readback._dir_files(tmp_path)


def test_a_walk_lists_nested_files_sorted(tmp_path):
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "f").write_text("1")
    (tmp_path / "a").write_text("2")
    assert list(job_readback._dir_files(tmp_path)) == ["a", "b/f"]


def test_a_registry_lock_held_past_the_wait_reads_uncertain(hub, monkeypatch):
    _db, _user, project = hub
    cic._JOBS[cic._job_key(project)] = _record(project)
    note = _note("campus_cancel_island_cuts")
    monkeypatch.setattr(job_readback, "_LOCK_WAIT_S", 0.05)
    held = threading.Event()
    release = threading.Event()

    def hold():
        with cic._LOCK:
            held.set()
            release.wait(5)

    t = threading.Thread(target=hold)
    t.start()
    held.wait(5)
    try:
        got = _verdict(note)
    finally:
        release.set()
        t.join()
    assert (got["outcome"], got["reason"]) == ("uncertain", "readback_failed")


def _row_note(tool="campus_run_study", want=None, before=()):
    return {
        "tool": tool,
        "rows_before": set(before),
        "want": want or {"kind": "campus", "config": None},
    }


def test_an_old_matching_row_and_no_new_row_is_not_completed():
    note = _row_note(before=["old"])
    got = job_readback.classify(note, {"rows": {"old": ("campus", "done", None)}})
    assert got["outcome"] == "failed"
    queued = {"old": ("gridspine", "JobStatus.QUEUED", None)}
    spine = _row_note(
        "gridspine_run_pipeline", {"kind": "gridspine", "config": None}, before=["old"]
    )
    got = job_readback.classify(spine, {"rows": queued})
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")
    other_kind = {"old": ("gridspine", "queued", None)}
    assert job_readback.classify(note, {"rows": other_kind})["outcome"] == "failed"


def test_a_gridspine_row_that_carries_a_config_is_not_completed():
    note = _row_note("gridspine_run_pipeline", {"kind": "gridspine", "config": None})
    rows = {"n": ("gridspine", "queued", '{"x": 1}')}
    assert job_readback.classify(note, {"rows": rows})["outcome"] == "partial"


def test_a_start_record_from_before_the_call_is_not_completed(hub, monkeypatch):
    _db, _user, project = hub
    d = _milp_inputs(project, monkeypatch)
    note = _note("campus_start_milp")
    ce._prepare_milp_dir(d, _settings(project))
    ce._MILP_JOBS[ce._milp_key(project)] = _record(
        project, started=note["at"] - 5, shape="milp"
    )
    assert _verdict(note)["outcome"] != "completed"
    note = _note("campus_apply_island_cuts")
    cic._JOBS[cic._job_key(project)] = _record(project, started=note["at"] - 5)
    assert _verdict(note)["outcome"] != "completed"


@pytest.mark.parametrize(
    "kwargs",
    [{"state": "failed"}, {"shape": "milp"}],
    ids=["failed_state", "other_kind_of_job"],
)
def test_a_cuts_start_with_a_failed_or_other_record_is_not_completed(hub, kwargs):
    _db, _user, project = hub
    note = _note("campus_apply_island_cuts")
    cic._JOBS[cic._job_key(project)] = _record(project, **kwargs)
    assert _verdict(note)["outcome"] != "completed"


def test_a_milp_start_with_a_failed_record_is_not_completed(hub, monkeypatch):
    _db, _user, project = hub
    d = _milp_inputs(project, monkeypatch)
    note = _note("campus_start_milp")
    ce._prepare_milp_dir(d, _settings(project))
    ce._MILP_JOBS[ce._milp_key(project)] = _record(
        project, state="failed", shape="milp"
    )
    assert _verdict(note)["outcome"] != "completed"


def test_a_milp_start_with_the_registry_gone_is_uncertain(hub, monkeypatch):
    _db, _user, project = hub
    d = _milp_inputs(project, monkeypatch)
    note = _note("campus_start_milp")
    ce._prepare_milp_dir(d, _settings(project))
    got = _verdict(note)
    assert (got["outcome"], got["reason"]) == ("uncertain", "readback_failed")
    assert got["check"] == "process_local"


def test_every_registry_verdict_says_the_check_is_process_local(hub):
    _db, _user, project = hub
    note = _note("campus_apply_island_cuts")
    cic._JOBS[cic._job_key(project)] = _record(project)
    got = _verdict(note)
    assert got["outcome"] == "completed" and got["check"] == "process_local"
    queue = job_readback.classify(
        _row_note(), {"rows": {"n": ("campus", "queued", None)}}
    )
    assert "check" not in queue


# ── GK B (92) #2590 ─────────────────────────────────────────────────────────


def _operational_error(*_a, **_k):
    from sqlalchemy.exc import OperationalError

    raise OperationalError("select", {}, Exception("database is locked"))


def test_a_database_error_reading_the_queue_is_uncertain_not_raised(hub, monkeypatch):
    _db, user, project = hub
    monkeypatch.setattr(ce, "run", fake_run([]))
    note = _note("campus_run_study", k=2)
    ce.enqueue_run(project, {"k": 2}, user)
    monkeypatch.setattr(job_readback, "_rows", _operational_error)
    got = _verdict(note)
    assert (got["outcome"], got["reason"]) == ("uncertain", "readback_failed")
    got = outcomes.project_raised(note)
    assert got["outcome"] == "uncertain"


def test_an_earlier_project_row_with_no_new_one_is_not_a_start(hub, monkeypatch):
    _db, user, project = hub
    monkeypatch.setattr(ce, "run", fake_run([]))
    ce.enqueue_run(project, {"k": 1}, user)  # an earlier job of the project
    note = _note("campus_run_study", k=2)
    assert note["rows_before"]
    assert _verdict(note)["outcome"] != "completed"


def test_a_malformed_note_that_does_not_return_early_is_uncertain():
    note = {"tool": "campus_run_study", "rows_before": None, "want": {}}
    got = job_readback.classify(note, {"rows": {"a": ("campus", "queued", None)}})
    assert (got["outcome"], got["reason"]) == ("uncertain", "readback_failed")


def test_a_cancel_verdict_says_the_check_is_process_local(hub):
    _db, _user, project = hub
    rec = _record(project, stop=True)
    cic._JOBS[cic._job_key(project)] = rec
    note = _note("campus_cancel_island_cuts")
    got = _verdict(note)
    assert got["check"] == "process_local"


def test_a_raised_registry_call_keeps_the_process_local_mark(hub):
    _db, _user, project = hub
    cic._JOBS[cic._job_key(project)] = _record(project)
    note = _note("campus_cancel_island_cuts")
    got = _raised(note)
    assert (got["outcome"], got["check"]) == ("failed", "process_local")
    cic._JOBS[cic._job_key(project)]["state"] = "cancelled"
    cic._JOBS[cic._job_key(project)]["stop_event"].set()
    got = _raised(note)
    assert got["outcome"] == "uncertain" and got["check"] == "process_local"


# ── GK B (92) #2590, second list ────────────────────────────────────────────


def test_an_unreadable_store_is_logged_once_with_the_traceback(
    hub, caplog, monkeypatch
):
    _db, user, project = hub
    monkeypatch.setattr(ce, "run", fake_run([]))
    note = _note("campus_run_study", k=2)
    ce.enqueue_run(project, {"k": 2}, user)
    monkeypatch.setattr(job_readback, "_rows", _operational_error)
    with caplog.at_level("WARNING", logger="harness.job_readback"):
        _verdict(note)
    records = [r for r in caplog.records if "read-back failed" in r.getMessage()]
    assert len(records) == 1 and records[0].exc_info


def test_a_gridspine_job_already_running_reads_uncertain_not_failed():
    note = _row_note(
        "gridspine_run_pipeline", {"kind": "gridspine", "config": None}, before=["old"]
    )
    running = {"old": ("gridspine", "JobStatus.RUNNING", None)}
    got = job_readback.classify(note, {"rows": running})
    assert (got["outcome"], got["reason"]) == ("uncertain", "not_as_requested")
    done = {"old": ("gridspine", "done", None)}
    assert job_readback.classify(note, {"rows": done})["outcome"] == "failed"


@pytest.mark.parametrize("tool", ["campus_run_study", "campus_recommend_gfm_settings"])
def test_a_campus_call_with_no_new_row_reads_failed_even_with_a_queued_job(tool):
    note = _row_note(tool, {"kind": "campus", "config": None}, before=["old"])
    queued = {"old": ("campus", "queued", None)}
    assert job_readback.classify(note, {"rows": queued})["outcome"] == "failed"


# ── GK B (92) #2590, third list ─────────────────────────────────────────────


def test_a_gridspine_call_with_no_new_row_ignores_a_campus_job_of_the_project():
    note = _row_note(
        "gridspine_run_pipeline", {"kind": "gridspine", "config": None}, before=["c"]
    )
    for status in ("queued", "running"):
        rows = {"c": ("campus", status, None)}
        assert job_readback.classify(note, {"rows": rows})["outcome"] == "failed"


def _one_record(caplog, text):
    records = [r for r in caplog.records if text in r.getMessage()]
    assert len(records) == 1 and records[0].exc_info


def test_a_call_with_no_note_logs_once_with_the_traceback(hub, caplog, monkeypatch):
    monkeypatch.setattr(
        job_readback, "_project", lambda _a: (_ for _ in ()).throw(RuntimeError("x"))
    )
    with caplog.at_level("WARNING", logger="harness.job_readback"):
        got = job_readback.note("campus_run_study", {})
    assert got == {"tool": "campus_run_study", "error": True}
    _one_record(caplog, "no note for")


def test_a_classify_that_could_not_judge_logs_once_with_the_traceback(caplog):
    note = {"tool": "campus_run_study", "rows_before": None, "want": {}}
    with caplog.at_level("WARNING", logger="harness.job_readback"):
        job_readback.classify(note, {"rows": {"a": ("campus", "queued", None)}})
    _one_record(caplog, "classify failed")
