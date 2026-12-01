"""Template-e2e 69: a running EH study reports its live step count.

The running study record carries ``report=None`` until the study ends, so the
Guided wait line had no "N of M calculation steps" to show. The record now
carries ``solves_consumed`` from the start (0) and the worker raises it each
time the study charges solves; the finished record agrees with the report.
"""
from __future__ import annotations

import queue
import threading

from models.energy_hub import AvailabilityTarget, default_strong_grid_pack
from services.adequacy import eh_study as S
from services.pypsa_service import PyPSAService
from services.solver_service import SolverConfig
from tests.test_eh_study_record_survives_reactivation import poll
from tests.test_eh_study_releases_project_lock import (  # noqa: F401 (fixture)
    ABORT_URL,
    STUDY_URL,
    blocked_study,
)
from tests.test_energy_hub_study import _ens_bind_network

_STAGES = ("apply_pack", "ens_solve", "assemble")


def _run(**kw):
    n = _ens_bind_network()
    pack = default_strong_grid_pack().model_copy(update={
        "availability": AvailabilityTarget(ens_cap_permyriad=1000.0),
    })
    PyPSAService.set_network(n)
    return S.run_eh_study(
        n, pack, SolverConfig(voll=150.0, ens_cap_permyriad=1000.0),
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        stages=_STAGES,
        **kw,
    )


def test_on_solves_reports_each_charge_up_to_the_report_count():
    seen: list[int] = []
    report = _run(on_solves=seen.append)
    assert report.pipeline.solves_consumed == 1
    assert seen == [1]


def test_a_failing_on_solves_never_changes_the_study():
    def _boom(n: int) -> None:
        raise RuntimeError("display only")

    quiet = _run()
    loud = _run(on_solves=_boom)
    assert loud.pipeline.solves_consumed == quiet.pipeline.solves_consumed == 1
    assert [r.status for r in loud.pipeline.stages] == [
        r.status for r in quiet.pipeline.stages]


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
    r = client.post(STUDY_URL, json={
        "archetype": "weak_flexible",
        "stages": ["apply_pack", "ens_solve", "mc_certify", "assemble"],
    })
    assert r.status_code == 200, r.text
    try:
        assert inside.wait(60), "the study never reached the held stage"
        body = client.get(STUDY_URL).json()
        assert body["status"] == "running"
        assert body["report"] is None
        assert body["solves_consumed"] == 1
    finally:
        release.set()
    done = poll(client, 60)
    assert done["status"] == "done", done.get("error")
    assert done["solves_consumed"] == done["report"]["pipeline"]["solves_consumed"] == 1
    t = (session_state(client).get("eh_study") or {}).get("thread")
    if t is not None:
        t.join(30)


def test_aborted_record_keeps_its_count(blocked_study, client):
    client.post(ABORT_URL)
    blocked_study.release.set()
    body = poll(client, 30)
    assert body["status"] == "aborted"
    assert body["solves_consumed"] == body["report"]["pipeline"]["solves_consumed"]
