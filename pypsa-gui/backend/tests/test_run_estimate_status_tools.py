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
import time
import uuid

import pytest

from services import chat_tools, run_estimate, solve_job_store
from services.solve_queue import solve_queue
from tests.test_run_estimate_route import LOPF, _persist
from tests.test_workflow_tools import baseline, helpers_state

#: The shared fixtures, registered by import (as in test_lv11a_job_contract).
_FIXTURES = (baseline, helpers_state)


def _queued(ctx, path):
    """A queued job of the open project with its stored row, as the route makes it."""
    solve_queue.pause()
    job = solve_queue.enqueue(
        "Tool Baseline",
        project_key=ctx.registry_key,
        storage_dir=str(path),
        solver_config_json=LOPF,
    )
    if solve_job_store.load_job(job.id) is None:
        solve_job_store.record_enqueued(
            job, enqueued_by_user_id=None, solver_config_json=LOPF
        )
    return job


# ── one source with the route (GK B 71) ─────────────────────────────────────


def test_the_route_body_is_for_queue_job_byte_for_byte(client, baseline, monkeypatch):
    ctx, _project_id, path = baseline
    job = _queued(ctx, path)
    for i, s in enumerate((100, 200, 300)):
        _persist(
            ctx.registry_key,
            "solve",
            seconds=s,
            config=LOPF,
            finished=time.time() - 100 + i,
        )
    calls = []
    real = run_estimate.for_queue_job
    monkeypatch.setattr(
        run_estimate,
        "for_queue_job",
        lambda *a, **k: calls.append(a[0]) or real(*a, **k),
    )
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
    assert (
        est["state"] == "known"
        and est["seconds"] == pytest.approx(150)
        and est["samples"] == 2
    )
    assert est["basis"] == "Based on your last 2 runs of this project."
    assert est["words"].startswith("Waiting in the queue at position ")


def test_wait_for_job_on_another_projects_job_reads_no_history(baseline, monkeypatch):
    ctx, _project_id, path = baseline
    job = _queued(ctx, path)
    job.project_key = f"{ctx.registry_key}-other"
    monkeypatch.setattr(
        "routers.solve_queue._visible_job_or_404",
        lambda db, user, jid: job.to_public(1),
    )
    monkeypatch.setattr(
        solve_job_store, "load_completed_runs", lambda *a: pytest.fail("history read")
    )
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
    monkeypatch.setattr(
        solve_job_store,
        "load_completed_runs",
        lambda key, kind: reads.append((key, kind)) or real(key, kind),
    )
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
    other = {
        **job.to_public(1),
        "id": str(uuid.uuid4()),
        "project_key": "org:elsewhere",
    }
    monkeypatch.setattr(
        chat_tools, "_route", lambda h, *a: {"jobs": [other], "running": []}
    )
    monkeypatch.setattr(
        solve_job_store, "load_completed_runs", lambda *a: pytest.fail("history read")
    )
    out = chat_tools.solve_queue_list()
    assert out["jobs"][0]["estimate"]["state"] == "not_applicable"
    assert "run_ids" not in out["jobs"][0]["estimate"]


def test_the_list_cache_is_not_mode_blind(baseline):
    """One read per (project, kind); each job still compares only runs of its own mode."""
    ctx, _project_id, path = baseline
    lopf = _queued(ctx, path)
    other = json.dumps({"mode": "lopf", "solver_name": "gurobi"})
    solve_queue.pause()
    gurobi = solve_queue.enqueue(
        "Tool Baseline",
        project_key=ctx.registry_key,
        storage_dir=str(path),
        solver_config_json=other,
    )
    if solve_job_store.load_job(gurobi.id) is None:
        solve_job_store.record_enqueued(
            gurobi, enqueued_by_user_id=None, solver_config_json=other
        )
    for s in (100, 200):
        _persist(ctx.registry_key, "solve", seconds=s, config=LOPF)
    for s in (600, 1200):
        _persist(ctx.registry_key, "solve", seconds=s, config=other)
    rows = {r["id"]: r["estimate"] for r in chat_tools.solve_queue_list()["jobs"]}
    assert rows[str(lopf.id)]["seconds"] == pytest.approx(150)
    assert rows[str(gurobi.id)]["seconds"] == pytest.approx(900)


def test_the_list_reads_fresh_history_on_every_call(baseline):
    """The history cache lives for one listing only (GK B 76 on #2167)."""
    ctx, _project_id, path = baseline
    job = _queued(ctx, path)
    for s in (100, 200):
        _persist(ctx.registry_key, "solve", seconds=s, config=LOPF)

    def estimate():
        rows = {r["id"]: r["estimate"] for r in chat_tools.solve_queue_list()["jobs"]}
        return rows[str(job.id)]

    first = estimate()
    assert (first["samples"], first["seconds"]) == (2, pytest.approx(150))
    _persist(ctx.registry_key, "solve", seconds=600, config=LOPF)
    second = estimate()
    assert (second["samples"], second["seconds"]) == (3, pytest.approx(200))
