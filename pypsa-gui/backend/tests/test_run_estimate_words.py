"""
Run progress slice 6: the run estimate's words and blocks, without a queue.

The words copy the run status line's (`frontend/src/utils/runStatus.ts`,
JavaScript rounding); unknown is stated, never 0 or blank; another project's
job and an ended run read no history; a failing read answers unknown with its
reason and is logged (GK B 62 (b), GK B 76). The queue-backed tests are in
`test_run_estimate_status_tools.py`.
"""

from __future__ import annotations

import logging
import uuid
from types import SimpleNamespace

import pytest

from services import run_estimate
from services import workflow_tools as wt


# ── the words (hand values; JavaScript rounding, as the status line) ────────


@pytest.mark.parametrize(
    "seconds, words",
    [
        (0, "under a minute"),
        (59, "under a minute"),
        (59.999, "under a minute"),
        (60, "1 min"),
        (89, "1 min"),
        (90, "2 min"),  # half rounds up, as Math.round
        (599, "10 min"),  # 9.98 min: whole minutes below 10
        (600, "10 min"),  # exactly 10: nearest 5
        (720, "10 min"),  # 12 min
        (750, "15 min"),  # 12.5 min: half up, not Python's half-even 10
        (780, "15 min"),
    ],
)
def test_about_minutes_boundaries(seconds, words):
    assert run_estimate.about_minutes(seconds) == words


@pytest.mark.parametrize(
    "estimate, elapsed, words",
    [
        (300, 59, "about 4 min left"),
        (300, 240, "about 1 min left"),  # 60 s left: whole minutes start at 60
        (300, 241, "under a minute left"),  # 59 s left
        (300, 299.5, "under a minute left"),  # never "0 min left"
        (
            300,
            300,
            "longer than usual (usually about 5 min)",
        ),  # exactly at the estimate
        (300, 900, "longer than usual (usually about 5 min)"),  # never negative
        (1500, 0, "about 25 min left"),
        (1500, 750, "about 15 min left"),  # 12.5 min left
    ],
)
def test_progress_words_boundaries(estimate, elapsed, words):
    assert run_estimate.progress_words(estimate, elapsed) == words


def test_basis_names_the_count_and_this_project():
    assert run_estimate.basis_words(2) == "Based on your last 2 runs of this project."
    assert run_estimate.basis_words(1) == "Based on your last 1 run of this project."


# ── the block, without a queue ──────────────────────────────────────────────


def _job(**over):
    return {
        "id": str(uuid.uuid4()),
        "kind": "solve",
        "project_key": "org:p",
        "status": "running",
        "position": None,
        "started_at": 1000.0,
        **over,
    }


@pytest.fixture
def open_p(monkeypatch):
    """The open project is `org:p`."""
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(
        PyPSAService,
        "get_active_context",
        classmethod(lambda cls: SimpleNamespace(registry_key="org:p")),
    )


def test_an_ended_run_is_not_applicable(monkeypatch, open_p):
    monkeypatch.setattr(
        run_estimate, "for_queue_job", lambda *a, **k: pytest.fail("read")
    )
    for status in ("completed", "failed", "aborted", "interrupted"):
        out = wt.queue_estimate("x", _job(status=status), now=2000)
        assert out == {"state": "not_applicable", "words": "The run has ended."}


@pytest.mark.parametrize("project_key", ["org:other", None, ""])
def test_another_projects_run_reads_no_history(monkeypatch, open_p, project_key):
    monkeypatch.setattr(
        run_estimate, "for_queue_job", lambda *a, **k: pytest.fail("read")
    )
    out = wt.queue_estimate("x", _job(project_key=project_key), now=2000)
    assert out["state"] == "not_applicable"
    assert "run_ids" not in out and "samples" not in out and "seconds" not in out
    assert "another project" in out["words"]


@pytest.mark.parametrize("open_key", [None, ""])
def test_no_open_project_has_its_own_words(open_key):
    out = run_estimate.scope_block(_job(), open_key)
    assert out == {
        "state": "not_applicable",
        "words": "No estimate: no project is open.",
    }


def test_another_open_project_names_it_and_the_same_one_reads():
    out = run_estimate.scope_block(_job(), "org:other")
    assert out == {
        "state": "not_applicable",
        "words": "No estimate: this run belongs to another project than the open one.",
    }
    assert run_estimate.scope_block(_job(), "org:p") is None


def test_a_short_estimate_reads_plainly():
    """GK B 76 on #2167: never "usually about under a minute"."""
    assert (
        run_estimate.progress_words(45, 50)
        == "longer than usual (usually under a minute)"
    )
    assert (
        run_estimate.progress_words(60, 61) == "longer than usual (usually about 1 min)"
    )
    est = {"kind": "solve", "seconds": 45.0, "samples": 2, "run_ids": ["a", "b"]}
    queued = run_estimate.words_block(est, _job(status="queued", position=1), now=0)
    assert queued["words"] == (
        "Waiting in the queue at position 1. A run like this usually takes under a minute."
    )
    running = run_estimate.words_block(est, _job(started_at=None), now=0)
    assert running["words"] == "Running. A run like this usually takes under a minute."


def test_a_failing_read_is_unknown_with_its_reason_and_logged(
    monkeypatch, open_p, caplog
):
    def boom(*a, **k):
        raise RuntimeError("table gone")

    monkeypatch.setattr(run_estimate, "for_queue_job", boom)
    with caplog.at_level(logging.ERROR, logger="services.workflow_tools"):
        out = wt.queue_estimate("x", _job(), now=2000)
    assert out == run_estimate.unreadable_block()
    assert out["state"] == "unknown" and out["seconds"] is None and out["words"]
    assert any(
        r.exc_info and "table gone" in str(r.exc_info[1]) for r in caplog.records
    )


@pytest.mark.parametrize(
    "est",
    [
        {"kind": "solve", "seconds": None, "samples": 1, "run_ids": ["a"]},
        {"kind": "solve", "seconds": 0, "samples": 2, "run_ids": ["a", "b"]},
    ],
)
def test_unknown_is_stated_never_zero_or_blank(est):
    out = run_estimate.words_block(est, _job(), now=2000)
    assert out["state"] == "unknown"
    assert out["seconds"] is None and out["basis"] is None
    assert out["words"] == run_estimate.UNKNOWN_WORDS


def test_known_running_and_queued_words(monkeypatch, open_p):
    est = {"kind": "solve", "seconds": 600.0, "samples": 3, "run_ids": ["a", "b", "c"]}
    monkeypatch.setattr(run_estimate, "for_queue_job", lambda *a, **k: est)
    running = wt.queue_estimate("x", _job(started_at=1000.0), now=1360.0)
    assert running == {
        "state": "known",
        "seconds": 600.0,
        "samples": 3,
        "run_ids": ["a", "b", "c"],
        "basis": "Based on your last 3 runs of this project.",
        "words": "about 4 min left",
    }
    queued = run_estimate.words_block(
        est, _job(status="queued", started_at=None, position=2), now=1360.0
    )
    assert (
        queued["words"]
        == "Waiting in the queue at position 2. A run like this usually takes about 10 min."
    )
    no_start = run_estimate.words_block(est, _job(started_at=None), now=1360.0)
    assert no_start["words"] == "Running. A run like this usually takes about 10 min."
    queued_no_position = run_estimate.words_block(
        est, _job(status="queued", position=None), now=1360.0
    )
    assert queued_no_position["words"].startswith("Waiting in the queue. A run")


def test_a_raising_context_or_wording_still_answers_unknown(monkeypatch, caplog):
    from services.pypsa_service import PyPSAService

    def boom(cls):
        raise RuntimeError("no context")

    monkeypatch.setattr(PyPSAService, "get_active_context", classmethod(boom))
    with caplog.at_level(logging.ERROR, logger="services.workflow_tools"):
        assert (
            wt.queue_estimate("x", _job(), now=2000) == run_estimate.unreadable_block()
        )
    assert any(r.exc_info for r in caplog.records)


# ── for_queue_job, with the store stubbed ───────────────────────────────────

_CFG = '{"mode": "lopf", "solver_name": "highs"}'


def _run(rid, seconds, finished):
    from datetime import UTC, datetime

    return {
        "id": rid,
        "status": "completed",
        "solver_config": _CFG,
        "started_at": datetime.fromtimestamp(finished - seconds, UTC),
        "finished_at": datetime.fromtimestamp(finished, UTC),
    }


@pytest.fixture
def store(monkeypatch):
    """A stubbed store: one stored job row, three past runs; counts history reads."""
    from services import solve_job_store

    job_id = str(uuid.uuid4())
    state = {"row": {"solver_config": _CFG}, "reads": []}
    runs = [_run(job_id, 999, 1000), _run("a", 100, 2000), _run("b", 300, 3000)]

    def load_completed_runs(key, kind):
        state["reads"].append((key, kind))
        return runs

    monkeypatch.setattr(solve_job_store, "load_job", lambda jid: state["row"])
    monkeypatch.setattr(solve_job_store, "load_completed_runs", load_completed_runs)
    state["job_id"] = job_id
    return state


def test_for_queue_job_reads_the_stored_mode_and_skips_the_job_itself(store):
    out = run_estimate.for_queue_job(store["job_id"], _job(kind=None))
    assert out == {
        "kind": "solve",
        "seconds": 200.0,
        "samples": 2,
        "run_ids": ["b", "a"],
    }
    assert store["reads"] == [("org:p", "solve")]


@pytest.mark.parametrize(
    "over",
    [{"kind": "not-a-kind"}, {"project_key": None}, {"project_key": ""}],
)
def test_for_queue_job_without_kind_or_project_is_unknown(store, over):
    out = run_estimate.for_queue_job(store["job_id"], _job(**over))
    assert out["seconds"] is None and out["samples"] == 0
    assert store["reads"] == []


def test_for_queue_job_without_a_stored_row_or_id_is_unknown(store):
    store["row"] = None
    assert run_estimate.for_queue_job(store["job_id"], _job())["seconds"] is None
    store["row"] = {"solver_config": _CFG}
    assert run_estimate.for_queue_job("not-a-uuid", _job())["seconds"] is None
    assert store["reads"] == []


def test_the_history_cache_reads_once_and_is_optional(store):
    history: dict = {}
    for _ in range(3):
        run_estimate.for_queue_job(store["job_id"], _job(), history)
    assert store["reads"] == [("org:p", "solve")]
    assert set(history) == {("org:p", "solve")}
    run_estimate.for_queue_job(store["job_id"], _job())
    run_estimate.for_queue_job(store["job_id"], _job())
    assert len(store["reads"]) == 3


def test_a_running_job_with_a_non_finite_start_gets_no_countdown():
    est = {"kind": "solve", "seconds": 600.0, "samples": 2, "run_ids": ["a", "b"]}
    out = run_estimate.words_block(est, _job(started_at=float("nan")), now=1360.0)
    assert out["words"] == "Running. A run like this usually takes about 10 min."
