"""Template-e2e 69: a running EH study reports its live step count.

The running study record carries ``report=None`` until the study ends, so the
Guided wait line had no "N of M calculation steps" to show. The record now
carries ``solves_consumed`` from the start (0) and the worker raises it each
time the study charges solves; the finished record agrees with the report.
"""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import json
import logging
import queue
import threading
from types import SimpleNamespace

import pytest

from models.energy_hub import AvailabilityTarget, default_strong_grid_pack
from services.adequacy import eh_study as S
from services.adequacy import eh_study_runner as R
from services.pypsa_service import PyPSAService
from services.solver_service import SolverConfig
from tests.test_eh_study_record_survives_reactivation import poll
from tests.test_eh_study_releases_project_lock import (  # noqa: F401 -- fixture
    ABORT_URL,
    STUDY_URL,
    blocked_study,
)
from tests.test_energy_hub_study import _ens_bind_network

_STAGES = ("apply_pack", "ens_solve", "assemble")
_VOLATILE = ("generated_at", "created_at", "finished_at", "started_at")


def _run(**kw):
    n = _ens_bind_network()
    pack = default_strong_grid_pack().model_copy(
        update={
            "availability": AvailabilityTarget(ens_cap_permyriad=1000.0),
        }
    )
    PyPSAService.set_network(n)
    return S.run_eh_study(
        n,
        pack,
        SolverConfig(voll=150.0, ens_cap_permyriad=1000.0),
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        stages=_STAGES,
        **kw,
    )


def test_on_solves_starts_at_zero_and_ends_at_the_report_count():
    seen: list[int] = []
    report = _run(on_solves=seen.append)
    assert seen == [0, 1]
    assert seen[-1] == report.pipeline.solves_consumed


def test_a_failing_on_solves_never_changes_the_study(caplog):
    calls: list[int] = []

    def _boom(n: int) -> None:
        calls.append(n)
        raise RuntimeError("display only")

    quiet = _run()
    with caplog.at_level(logging.WARNING, logger="pypsa_gui.eh_study"):
        loud = _run(on_solves=_boom)
    assert calls == [0, 1]  # still called after the first failure
    assert (
        len(
            [
                r
                for r in caplog.records
                if r.getMessage() == "live step count not published"
            ]
        )
        == 1
    )
    assert _stable(loud) == _stable(quiet)


def _stable(report) -> str:
    """The report as JSON, without its wall-clock fields."""
    data = report.model_dump(mode="json")
    for key in _VOLATILE:
        data.pop(key, None)
    return json.dumps(data, sort_keys=True)


def test_publisher_writes_only_its_own_current_record():
    """L1 (#1038): a late call from a replaced study changes nothing."""
    ctx = SimpleNamespace(solver_state={}, solver_state_lock=threading.RLock())
    old = {"solves_consumed": 0}
    ctx.solver_state["eh_study"] = old
    publish_old = R._solves_publisher(old, ctx)
    publish_old(1)
    assert old["solves_consumed"] == 1
    new = {"solves_consumed": 0}
    ctx.solver_state["eh_study"] = new
    publish_old(2)
    assert new["solves_consumed"] == 0
    assert old["solves_consumed"] == 1


class _SpyLock:
    def __init__(self) -> None:
        self.inner, self.held = threading.RLock(), 0

    def __enter__(self):
        self.inner.acquire()
        self.held += 1
        return self

    def __exit__(self, *exc):
        self.inner.release()


def test_publisher_takes_the_lock_captured_at_start(monkeypatch):
    """L2: the study's project lock, not whichever project is active later."""
    started = SimpleNamespace(solver_state={}, solver_state_lock=_SpyLock())
    other = SimpleNamespace(solver_state={}, solver_state_lock=_SpyLock())
    rec = {"solves_consumed": 0}
    started.solver_state["eh_study"] = rec
    publish = R._solves_publisher(rec, started)
    monkeypatch.setattr(PyPSAService, "get_active_context", lambda: other)
    monkeypatch.setattr(
        PyPSAService, "get_solver_state_lock", lambda: other.solver_state_lock
    )
    publish(3)
    assert rec["solves_consumed"] == 3
    assert started.solver_state_lock.held == 1
    assert other.solver_state_lock.held == 0


def test_running_record_starts_at_zero_steps(blocked_study, client):
    body = client.get(STUDY_URL).json()
    assert body["status"] == "running"
    assert body["report"] is None
    assert body["solves_consumed"] == 0
    assert body["budget_solves"] >= 1


def test_running_record_counts_a_finished_step_while_the_study_runs(
    client, install_network, monkeypatch, session_state
):
    """After the real ENS solve, a later stage holds the study open: the
    record served mid-run says 1 step done, and the finished record agrees
    with its report."""
    from tests.test_eh_study_record_survives_reactivation import hub_project

    hub_project(client, install_network, "live-count")
    inside, release = threading.Event(), threading.Event()

    def _held_stage(st) -> None:
        inside.set()
        release.wait(30)
        st.mark("mc_certify", "skipped", note="held by the test")

    monkeypatch.setitem(S._STAGE_HANDLERS, "mc_certify", _held_stage)
    r = client.post(
        STUDY_URL,
        json={
            "archetype": "weak_flexible",
            "stages": ["apply_pack", "ens_solve", "mc_certify", "assemble"],
        },
    )
    assert r.status_code == 200, r.text
    try:
        assert inside.wait(60), "the study never reached the held stage"
        body = client.get(STUDY_URL).json()
        assert body["status"] == "running"
        assert body["report"] is None
        assert body["solves_consumed"] == 1
    finally:
        release.set()
    done = poll(client)
    assert done["status"] == "done", done.get("error")
    assert done["solves_consumed"] == done["report"]["pipeline"]["solves_consumed"] == 1
    t = (session_state(client).get("eh_study") or {}).get("thread")
    if t is not None:
        t.join(30)


def test_aborted_record_keeps_its_count(blocked_study, client):
    client.post(ABORT_URL)
    blocked_study.release.set()
    body = poll(client)
    assert body["status"] == "aborted"
    assert body["solves_consumed"] == body["report"]["pipeline"]["solves_consumed"]


@pytest.mark.parametrize("budget", [1, 2, 3, 6])
def test_the_count_never_passes_the_budget(budget):
    """L3: every stage the default pipeline runs is capped by what is left,
    so "N of M" never reads N > M, and N never goes back."""
    seen: list[int] = []
    n = _ens_bind_network()
    pack = default_strong_grid_pack().model_copy(
        update={
            "availability": AvailabilityTarget(ens_cap_permyriad=1000.0),
        }
    )
    PyPSAService.set_network(n)
    report = S.run_eh_study(
        n,
        pack,
        SolverConfig(voll=150.0, ens_cap_permyriad=1000.0),
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        budget_solves=budget,
        on_solves=seen.append,
    )
    assert seen[0] == 0
    assert seen == sorted(seen)
    assert max(seen) <= report.pipeline.budget_solves == budget
    assert seen[-1] == report.pipeline.solves_consumed


def _held_study(client, install_network, monkeypatch, name, handler):
    from tests.test_eh_study_record_survives_reactivation import hub_project

    hub_project(client, install_network, name)
    monkeypatch.setitem(S._STAGE_HANDLERS, "mc_certify", handler)
    r = client.post(
        STUDY_URL,
        json={
            "archetype": "weak_flexible",
            "stages": ["apply_pack", "ens_solve", "mc_certify", "assemble"],
        },
    )
    assert r.status_code == 200, r.text


def test_polling_while_charges_publish_never_deadlocks(
    client, install_network, monkeypatch, session_state
):
    """L2 (#1079 pattern): the GET polls while the study publishes many
    charges; both finish inside the timeout."""
    published = threading.Event()

    def _busy_stage(st) -> None:
        for _ in range(300):
            st.solves = st.solves  # each assignment publishes
        published.set()
        st.mark("mc_certify", "skipped", note="busy test stage")

    _held_study(client, install_network, monkeypatch, "live-busy", _busy_stage)
    stop, errors = threading.Event(), []

    def _poll() -> None:
        try:
            while not stop.is_set():
                assert client.get(STUDY_URL).status_code == 200
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    poller = threading.Thread(target=_poll, daemon=True)
    poller.start()
    try:
        assert published.wait(60), "the study's charges deadlocked"
        done = poll(client)
    finally:
        stop.set()
        poller.join(10)
    assert not poller.is_alive(), "the GET deadlocked"
    assert not errors, errors
    assert done["status"] == "done"
    assert done["solves_consumed"] == 1
    t = (session_state(client).get("eh_study") or {}).get("thread")
    if t is not None:
        t.join(30)


def test_failed_record_keeps_its_last_count(
    client, install_network, monkeypatch, session_state
):
    """L4: a worker that dies after the first step leaves status failed and
    the count it had published."""

    def _crash(st) -> None:
        raise RuntimeError("worker crash after one step")

    _held_study(client, install_network, monkeypatch, "live-failed", _crash)
    body = poll(client)
    assert body["status"] == "failed", body
    assert body["solves_consumed"] == 1
    t = (session_state(client).get("eh_study") or {}).get("thread")
    if t is not None:
        t.join(30)


def test_finished_record_takes_its_count_from_the_report(
    client, install_network, monkeypatch, session_state
):
    """L4: a missed live update never leaves the finished record behind its
    report."""
    from tests.test_eh_study_record_survives_reactivation import hub_project

    monkeypatch.setattr(
        R,
        "_solves_publisher",
        lambda record, ctx, key="solves_consumed": lambda n: None,
    )
    hub_project(client, install_network, "live-missed")
    r = client.post(
        STUDY_URL, json={"archetype": "weak_flexible", "stages": list(_STAGES)}
    )
    assert r.status_code == 200, r.text
    body = poll(client)
    assert body["status"] == "done", body.get("error")
    assert body["solves_consumed"] == body["report"]["pipeline"]["solves_consumed"] == 1
    t = (session_state(client).get("eh_study") or {}).get("thread")
    if t is not None:
        t.join(30)
