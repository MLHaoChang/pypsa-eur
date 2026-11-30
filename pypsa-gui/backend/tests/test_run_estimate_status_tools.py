"""
Run progress slice 6: the run estimate in the assistant's status tools.

`wait_for_job` (solve-queue handles) and `solve_queue_list` carry the estimate
of `GET /api/simulation/queue/{job_id}/estimate` in plain words, from the same
source (`run_estimate.for_queue_job`), after the verified outcome; unknown is
stated as unknown, never 0 or blank; another project's job reads no history;
the estimate never moves a wait's deadline or the job (GK B 62 (b), GK B 76).
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from types import SimpleNamespace

import pytest

from services import chat_tools, run_estimate, solve_job_store
from services import workflow_tools as wt
from services.solve_queue import solve_queue
from tests.test_run_estimate_route import LOPF, _persist
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401


# ── the words (hand values; JavaScript rounding, as the status line) ────────


@pytest.mark.parametrize("seconds, words", [
    (0, "under a minute"),
    (59, "under a minute"),
    (59.999, "under a minute"),
    (60, "1 min"),
    (89, "1 min"),
    (90, "2 min"),         # half rounds up, as Math.round
    (599, "10 min"),       # 9.98 min: whole minutes below 10
    (600, "10 min"),       # exactly 10: nearest 5
    (720, "10 min"),       # 12 min
    (750, "15 min"),       # 12.5 min: half up, not Python's half-even 10
    (780, "15 min"),
])
def test_about_minutes_boundaries(seconds, words):
    assert run_estimate.about_minutes(seconds) == words


@pytest.mark.parametrize("estimate, elapsed, words", [
    (300, 59, "about 4 min left"),
    (300, 240, "about 1 min left"),         # 60 s left: whole minutes start at 60
    (300, 241, "under a minute left"),      # 59 s left
    (300, 299.5, "under a minute left"),    # never "0 min left"
    (300, 300, "longer than usual (usually about 5 min)"),  # exactly at the estimate
    (300, 900, "longer than usual (usually about 5 min)"),  # never negative
    (1500, 0, "about 25 min left"),
    (1500, 750, "about 15 min left"),       # 12.5 min left
])
def test_progress_words_boundaries(estimate, elapsed, words):
    assert run_estimate.progress_words(estimate, elapsed) == words


def test_basis_names_the_count_and_this_project():
    assert run_estimate.basis_words(2) == "Based on the last 2 runs of this project."
    assert run_estimate.basis_words(1) == "Based on the last 1 run of this project."


# ── the block, without a queue ──────────────────────────────────────────────


def _job(**over):
    return {"id": str(uuid.uuid4()), "kind": "solve", "project_key": "org:p",
            "status": "running", "position": None, "started_at": 1000.0, **over}


@pytest.fixture
def open_p(monkeypatch):
    """The open project is `org:p`."""
    from services.pypsa_service import PyPSAService
    monkeypatch.setattr(PyPSAService, "get_active_context",
                        classmethod(lambda cls: SimpleNamespace(registry_key="org:p")))


def test_an_ended_run_is_not_applicable(monkeypatch, open_p):
    monkeypatch.setattr(run_estimate, "for_queue_job", lambda *a, **k: pytest.fail("read"))
    for status in ("completed", "failed", "aborted", "interrupted"):
        out = wt.queue_estimate("x", _job(status=status), now=2000)
        assert out == {"state": "not_applicable", "words": "The run has ended."}


@pytest.mark.parametrize("project_key", ["org:other", None, ""])
def test_another_projects_run_reads_no_history(monkeypatch, open_p, project_key):
    monkeypatch.setattr(run_estimate, "for_queue_job", lambda *a, **k: pytest.fail("read"))
    out = wt.queue_estimate("x", _job(project_key=project_key), now=2000)
    assert out["state"] == "not_applicable"
    assert "run_ids" not in out and "samples" not in out and "seconds" not in out
    assert "another project" in out["words"]


@pytest.mark.parametrize("open_key", [None, "", "org:other"])
def test_no_open_project_reads_no_history(open_key):
    out = run_estimate.scope_block(_job(), open_key)
    assert out is not None and out["state"] == "not_applicable"
    assert run_estimate.scope_block(_job(), "org:p") is None


def test_a_failing_read_is_unknown_with_its_reason_and_logged(monkeypatch, open_p, caplog):
    def boom(*a, **k):
        raise RuntimeError("table gone")
    monkeypatch.setattr(run_estimate, "for_queue_job", boom)
    with caplog.at_level(logging.ERROR, logger="services.workflow_tools"):
        out = wt.queue_estimate("x", _job(), now=2000)
    assert out == run_estimate.unreadable_block()
    assert out["state"] == "unknown" and out["seconds"] is None and out["words"]
    assert any(r.exc_info and "table gone" in str(r.exc_info[1]) for r in caplog.records)


@pytest.mark.parametrize("est", [
    {"kind": "solve", "seconds": None, "samples": 1, "run_ids": ["a"]},
    {"kind": "solve", "seconds": 0, "samples": 2, "run_ids": ["a", "b"]},
])
def test_unknown_is_stated_never_zero_or_blank(est):
    out = run_estimate.words_block(est, _job(), now=2000)
    assert out["state"] == "unknown"
    assert out["seconds"] is None and out["basis"] is None
    assert out["words"] == run_estimate.UNKNOWN_WORDS


def test_known_running_and_queued_words(monkeypatch, open_p):
    est = {"kind": "solve", "seconds": 600.0, "samples": 3, "run_ids": ["a", "b", "c"]}
    monkeypatch.setattr(run_estimate, "for_queue_job", lambda *a, **k: est)
    running = wt.queue_estimate("x", _job(started_at=1000.0), now=1360.0)
    assert running == {"state": "known", "seconds": 600.0, "samples": 3, "run_ids": ["a", "b", "c"],
                       "basis": "Based on the last 3 runs of this project.", "words": "about 4 min left"}
    queued = run_estimate.words_block(est, _job(status="queued", started_at=None, position=2), now=1360.0)
    assert queued["words"] == "Waiting in the queue at position 2; a run like this usually takes about 10 min."
    no_start = run_estimate.words_block(est, _job(started_at=None), now=1360.0)
    assert no_start["words"] == "Running; a run like this usually takes about 10 min."
    queued_no_position = run_estimate.words_block(est, _job(status="queued", position=None), now=1360.0)
    assert queued_no_position["words"].startswith("Waiting in the queue; a run")


def _queued(ctx, path):
    """A queued job of the open project with its stored row, as the route makes it."""
    solve_queue.pause()
    job = solve_queue.enqueue("Tool Baseline", project_key=ctx.registry_key,
                              storage_dir=str(path), solver_config_json=LOPF)
    if solve_job_store.load_job(job.id) is None:
        solve_job_store.record_enqueued(job, enqueued_by_user_id=None, solver_config_json=LOPF)
    return job


# ── one source with the route (GK B 71) ─────────────────────────────────────


def test_the_route_body_is_for_queue_job_byte_for_byte(client, baseline, monkeypatch):
    ctx, _project_id, path = baseline
    job = _queued(ctx, path)
    for i, s in enumerate((100, 200, 300)):
        _persist(ctx.registry_key, "solve", seconds=s, config=LOPF, finished=time.time() - 100 + i)
    calls = []
    real = run_estimate.for_queue_job
    monkeypatch.setattr(run_estimate, "for_queue_job",
                        lambda *a, **k: calls.append(a[0]) or real(*a, **k))
    r = client.get(f"/api/simulation/queue/{job.id}/estimate")
    assert r.status_code == 200, r.text
    assert calls == [str(job.id)]
    direct = real(str(job.id), job.to_public(None))
    canon = lambda v: json.dumps(v, sort_keys=True, separators=(",", ":"))  # noqa: E731
    assert canon(r.json()) == canon(direct)
    assert direct["seconds"] == pytest.approx(200) and direct["samples"] == 3


# ── wait_for_job ────────────────────────────────────────────────────────────


def test_wait_for_job_carries_the_estimate_after_the_outcome(baseline):
    ctx, _project_id, path = baseline
    job = _queued(ctx, path)
    first = chat_tools.wait_for_job(str(job.id), 0)
    assert first["estimate"]["state"] == "unknown"
    assert first["estimate"]["words"] == run_estimate.UNKNOWN_WORDS
    for s in (100, 200):
        _persist(ctx.registry_key, "solve", seconds=s, config=LOPF)
    out = chat_tools.wait_for_job(str(job.id), 0)
    keys = list(out)
    assert keys.index("estimate") > keys.index("outcome") > keys.index("job")
    assert keys.index("estimate") > keys.index("warnings")
    est = out["estimate"]
    assert est["state"] == "known" and est["seconds"] == pytest.approx(150) and est["samples"] == 2
    assert est["basis"] == "Based on the last 2 runs of this project."
    assert est["words"].startswith("Waiting in the queue at position ")


def test_wait_for_job_on_another_projects_job_reads_no_history(baseline, monkeypatch):
    ctx, _project_id, path = baseline
    job = _queued(ctx, path)
    job.project_key = f"{ctx.registry_key}-other"
    monkeypatch.setattr(
        "routers.solve_queue._visible_job_or_404", lambda db, user, jid: job.to_public(1))
    monkeypatch.setattr(solve_job_store, "load_completed_runs", lambda *a: pytest.fail("history read"))
    out = chat_tools.wait_for_job(str(job.id), 0)
    assert out["estimate"]["state"] == "not_applicable"
    assert "run_ids" not in out["estimate"]


def test_a_slow_or_failing_estimate_never_moves_the_wait(baseline, monkeypatch):
    ctx, _project_id, path = baseline
    job = _queued(ctx, path)

    def slow_boom(*a, **k):
        time.sleep(0.4)
        raise RuntimeError("store down")
    monkeypatch.setattr(run_estimate, "for_queue_job", slow_boom)
    out = chat_tools.wait_for_job(str(job.id), 0)
    assert out["timed_out"] and not out["terminal"] and job.status == "queued"
    assert out["waited_seconds"] < 0.3  # measured before the estimate is read
    assert out["estimate"]["state"] == "unknown"
    assert out["estimate"]["words"] == run_estimate.UNREADABLE_WORDS


def test_an_ended_job_says_so(baseline):
    ctx, _project_id, path = baseline
    job = _queued(ctx, path)
    job.status = "completed"
    out = chat_tools.wait_for_job(str(job.id), 0)
    assert out["completed"]
    assert out["estimate"] == {"state": "not_applicable", "words": "The run has ended."}


# ── solve_queue_list ────────────────────────────────────────────────────────


def test_the_list_reads_history_once_per_project_and_kind(baseline, monkeypatch):
    ctx, _project_id, path = baseline
    jobs = [_queued(ctx, path) for _ in range(5)]
    for s in (100, 200):
        _persist(ctx.registry_key, "solve", seconds=s, config=LOPF)
    reads = []
    real = solve_job_store.load_completed_runs
    monkeypatch.setattr(solve_job_store, "load_completed_runs",
                        lambda key, kind: reads.append((key, kind)) or real(key, kind))
    out = chat_tools.solve_queue_list()
    mine = {str(j.id) for j in jobs}
    rows = [r for r in out["jobs"] if r["id"] in mine]
    assert len(rows) == 5
    assert all(r["estimate"]["state"] == "known" for r in rows)
    assert all(r["estimate"]["seconds"] == pytest.approx(150) for r in rows)
    assert reads == [(ctx.registry_key, "solve")]


def test_the_list_gives_another_projects_job_no_estimate(baseline, monkeypatch):
    ctx, _project_id, path = baseline
    job = _queued(ctx, path)
    other = {**job.to_public(1), "id": str(uuid.uuid4()), "project_key": "org:elsewhere"}
    monkeypatch.setattr(chat_tools, "_route", lambda h, *a: {"jobs": [other], "running": []})
    monkeypatch.setattr(solve_job_store, "load_completed_runs", lambda *a: pytest.fail("history read"))
    out = chat_tools.solve_queue_list()
    assert out["jobs"][0]["estimate"]["state"] == "not_applicable"
    assert "run_ids" not in out["jobs"][0]["estimate"]


def test_a_raising_context_or_wording_still_answers_unknown(monkeypatch, caplog):
    from services.pypsa_service import PyPSAService

    def boom(cls):
        raise RuntimeError("no context")
    monkeypatch.setattr(PyPSAService, "get_active_context", classmethod(boom))
    with caplog.at_level(logging.ERROR, logger="services.workflow_tools"):
        assert wt.queue_estimate("x", _job(), now=2000) == run_estimate.unreadable_block()
    assert any(r.exc_info for r in caplog.records)


def test_the_list_cache_is_not_mode_blind(baseline):
    """One read per (project, kind); each job still compares only runs of its own mode."""
    ctx, _project_id, path = baseline
    lopf = _queued(ctx, path)
    other = json.dumps({"mode": "lopf", "solver_name": "gurobi"})
    solve_queue.pause()
    gurobi = solve_queue.enqueue("Tool Baseline", project_key=ctx.registry_key,
                                 storage_dir=str(path), solver_config_json=other)
    if solve_job_store.load_job(gurobi.id) is None:
        solve_job_store.record_enqueued(gurobi, enqueued_by_user_id=None, solver_config_json=other)
    for s in (100, 200):
        _persist(ctx.registry_key, "solve", seconds=s, config=LOPF)
    for s in (600, 1200):
        _persist(ctx.registry_key, "solve", seconds=s, config=other)
    rows = {r["id"]: r["estimate"] for r in chat_tools.solve_queue_list()["jobs"]}
    assert rows[str(lopf.id)]["seconds"] == pytest.approx(150)
    assert rows[str(gurobi.id)]["seconds"] == pytest.approx(900)
