# ruff: noqa: F811
"""A3.6 (AA 40, PR d): the job, cut and cancel tools are read back from the
queue rows, the registries and the files they change.

The right store is made by the service itself where it can run here (the
queue, the cuts file, the GFM planner); the wrong one is written by the test.
A successful return with a wrong read-back is not completed, and an absent or
unreadable store never reads verified.
"""

import threading
import time

import pytest
from fastapi import HTTPException

from db.models import SolveJobRow
from harness import effect_map, outcomes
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


def _record(project, *, state="running", started=None, thread=None, stop=False):
    event = threading.Event()
    if stop:
        event.set()
    return {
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
        ("campus_cancel_milp", ce._MILP_JOBS, lambda p: str(ce.campus_dir(p))),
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
