# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A swap to another network carries a short named list, and a study's held solve is served only for
its own run."""

from __future__ import annotations

import io
import threading

import pytest

from services import shutdown, study_solve
from services.project_context import (
    STUDY_KEYS,
    ProjectContext,
    ProjectSolverState,
)
from services.pypsa_service import PyPSAService
from tests.test_eh_study_record_survives_reactivation import (
    STUDY_URL,
    _drop_resident,
    _save,
    _wait_thread_exit,
    hub_project,
    poll,
)

UNDECLARED = ("a_key_nobody_declared",)


class _Alive:
    """A worker thread that is still running."""

    ident = 1

    def is_alive(self):
        return True


def _marked_state() -> dict:
    keys = [*ProjectSolverState().as_dict(), *UNDECLARED]
    return {key: f"marker of {key}" for key in keys}


def _swap(state: dict, carry: str) -> dict:
    import pypsa

    PyPSAService._publish_active(
        ProjectContext(network=pypsa.Network(), solver_state=state)
    )
    PyPSAService.reset_network(carry=carry, allow_during_study=True)
    return PyPSAService.get_active_context().solver_state


def _survivors(before: dict, after: dict) -> set[str]:
    return {key for key in before if after.get(key) is before[key]}


# The keys that may survive are written out here on purpose: a list read from the code under test
# would follow a mistake in it.
CONFIG = {"fresh": set(), "copy": {"solver_config"}}


@pytest.mark.parametrize("carry", ["fresh", "copy"])
def test_nothing_else_survives_a_swap(client, carry):
    before = _marked_state()
    after = _swap(dict(before), carry)
    assert _survivors(before, after) == CONFIG[carry]
    assert set(after) == set(ProjectSolverState().as_dict())
    assert after["status"] == "idle"


@pytest.mark.parametrize("carry", ["fresh", "copy"])
def test_a_running_solve_keeps_its_lifecycle_and_nothing_else(client, carry):
    before = {**_marked_state(), "status": "running", "thread": _Alive()}
    after = _swap(dict(before), carry)
    assert (
        _survivors(before, after)
        == {
            "status",
            "condition",
            "objective",
            "solve_time",
            "thread",
            "stop_event",
            "log_queue",
            "last_failure",
            "kind",
        }
        | CONFIG[carry]
    )


@pytest.mark.parametrize("carry", ["fresh", "copy"])
def test_an_aborted_solve_still_stopping_keeps_its_worker_handles(client, carry):
    before = {**_marked_state(), "status": "aborted", "thread": _Alive()}
    after = _swap(dict(before), carry)
    assert (
        _survivors(before, after)
        == {"thread", "stop_event", "log_queue", "kind"} | CONFIG[carry]
    )
    assert after["status"] == "idle"


@pytest.mark.parametrize("study", STUDY_KEYS)
@pytest.mark.parametrize("carry", ["fresh", "copy"])
def test_a_running_study_keeps_its_own_record_and_nothing_else(client, carry, study):
    before = {**_marked_state(), study: {"status": "running", "thread": _Alive()}}
    after = _swap(dict(before), carry)
    assert _survivors(before, after) == {study} | CONFIG[carry]


def test_the_reset_between_tests_drops_a_running_study(client):
    from tests.conftest import _reset_backend_state

    state = PyPSAService.get_active_context().solver_state
    state.update({key: {"status": "running", "thread": _Alive()} for key in STUDY_KEYS})
    _reset_backend_state()
    after = PyPSAService.get_active_context().solver_state
    assert {key for key in STUDY_KEYS if after.get(key) is not None} == set()


def test_an_in_place_swap_drops_the_finished_studies_only(client):
    """An undo swaps in place: the same project goes on; `apply_undo` puts its finished studies back."""
    before = _marked_state()
    after = _swap(dict(before), "same")
    assert set(before) - _survivors(before, after) == {
        "fmea_sweep",
        "frontier",
        "mc",
        "coupling_loop",
        "margin_loop",
        "eh_study",
        "investment_case",
        "business_case",
        "decision_study",
        "report_job",
        "front",
    }
    after.pop(*UNDECLARED)


def test_a_project_keeps_its_own_state_across_a_swap(client):
    before = _marked_state()
    state = dict(before)
    _swap(state, "fresh")
    assert state == before


def test_replacing_the_network_in_place_drops_the_held_solve_and_the_studies_only(
    client,
):
    """`set_network` (clustering): the same project goes on, so its state does."""
    import pypsa

    before = _marked_state()
    PyPSAService._publish_active(
        ProjectContext(network=pypsa.Network(), solver_state=dict(before))
    )
    PyPSAService.set_network(pypsa.Network())
    after = PyPSAService.get_active_context().solver_state
    assert set(before) - _survivors(before, after) == {
        "eh_study_solve",
        "fmea_sweep",
        "frontier",
        "mc",
        "coupling_loop",
        "margin_loop",
        "eh_study",
        "investment_case",
        "business_case",
        "decision_study",
        "report_job",
        "front",
    }
    after.pop(*UNDECLARED)


# ── the held solve names its run ──────────────────────────────────────────


def _real_study(client) -> dict:
    r = client.post(
        STUDY_URL,
        json={
            "archetype": "weak_flexible",
            "stages": ["apply_pack", "ens_solve", "assemble"],
        },
    )
    assert r.status_code == 200, r.text
    rec = poll(client)
    assert rec.get("status") == "done", rec
    return rec


WORKBOOK = "/api/results/workbook.xlsx"


def _served(client) -> tuple:
    """What the dispatch status, the cost, the workbook and one results table answer from."""
    status = client.get("/api/simulation/status").json()
    workbook = client.get(WORKBOOK)
    loads = client.get("/api/results/loads")
    r = client.get("/api/results/objective_decomposition")
    assert r.status_code == 200, r.text
    return (
        status["dispatch"],
        status["objective"],
        r.headers.get(study_solve.SOURCE_HEADER),
        (workbook.status_code, workbook.headers.get(study_solve.SOURCE_HEADER)),
        (loads.status_code, loads.headers.get(study_solve.SOURCE_HEADER)),
    )


def _figures(client) -> tuple:
    """A results table, the data of the Generation chart, and the workbook's Overview numbers."""
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(client.get(WORKBOOK).content))
    rows = book["Overview"].iter_rows(values_only=True)
    lines = [r for r in rows if any(isinstance(v, float) for v in r)]
    assert lines
    tables = [client.get(f"/api/results/{r}").json() for r in ("loads", "generators")]
    return (*tables, lines)


def _study_of(objective: float) -> tuple:
    return ("fresh", objective, "study", (200, "study"), (200, "study"))


UNSOLVED = ("none", None, None, (409, None), (204, None))


@pytest.mark.live_solve
def test_a_loaded_project_answers_only_with_its_own_study_solve(
    client, install_network, session_state, session_ctx, registry_key_for
):
    b = hub_project(client, install_network, "own-b")
    rec_b = _real_study(client)
    _wait_thread_exit(session_state, client)
    held_b = session_state(client)[study_solve.KEY]
    assert held_b["run_id"] == study_solve.run_id(rec_b)
    assert _served(client) == _study_of(held_b["objective"])
    figures_b = _figures(client)
    _save(client, b)
    _drop_resident(registry_key_for, b)

    a = hub_project(client, install_network, "other-a")
    session_ctx(client).network.loads_t.p_set *= 0.8  # another load, so other costs
    _real_study(client)
    _wait_thread_exit(session_state, client)
    held_a = session_state(client)[study_solve.KEY]
    assert held_a["objective"] != pytest.approx(held_b["objective"], rel=1e-3)
    assert _served(client) == _study_of(held_a["objective"])
    figures_a = _figures(client)
    assert all(own != other for own, other in zip(figures_a, figures_b, strict=True))

    assert client.get(f"/api/projects/{b}").status_code == 200
    assert client.get(STUDY_URL).json()["started_at"] == rec_b["started_at"]
    assert _served(client) == UNSOLVED
    r = client.post("/api/results/investment_case", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_solved", r.text

    # A solve that got into this project's state by any other way names another run.
    session_state(client)[study_solve.KEY] = held_a
    assert _served(client) == UNSOLVED
    # Its own solve is served.
    session_state(client)[study_solve.KEY] = held_b
    assert _served(client) == _study_of(held_b["objective"])
    assert _figures(client) == figures_b

    assert client.post(f"/api/projects/{a}/activate").status_code == 200
    assert _served(client) == _study_of(held_a["objective"])
    assert _figures(client) == figures_a


@pytest.mark.parametrize(
    ("held", "started_at", "served"),
    [
        ("study:5.0", 5.0, True),
        ("study:4.0", 5.0, False),
        (None, 5.0, False),
        (None, None, False),
    ],
)
def test_only_the_record_with_the_solves_run_id_is_served(held, started_at, served):
    record = {"status": "done", "started_at": started_at}
    state = {"eh_study": record, study_solve.KEY: {"run_id": held}}
    assert (study_solve._held_for(state) is not None) is served


@pytest.mark.parametrize("carry", ["fresh", "copy", "same"])
def test_a_reply_still_being_written_at_the_swap_goes_to_its_own_projects_history(
    client, tmp_path, carry
):
    """The conversation state is one object across a swap; the file follows the context a turn
    belongs to."""
    from harness import history

    def bind(ctx, name):
        (tmp_path / name).mkdir()
        ctx.loaded_project, ctx.storage_dir = name, str(tmp_path / name)

    def texts(ctx):
        return [turn["content"] for turn in history.read_all_turns(ctx)]

    left = PyPSAService.get_active_context()
    bind(left, "left")
    history.append_turn(left, {"role": "user", "content": "asked in left"})
    PyPSAService.reset_network(carry=carry)
    opened = PyPSAService.get_active_context()
    assert opened is not left
    bind(opened, "opened")
    history.append_turn(opened, {"role": "user", "content": "asked in opened"})
    history.append_turn(left, {"role": "assistant", "content": "reply in left"})
    assert texts(left) == ["asked in left", "reply in left"]
    assert texts(opened) == ["asked in opened"]


# ── each lock alone, and the three readers of the run id ──────────────────


def _foreign(monkeypatch) -> dict:
    """A finished, unedited study beside a solve another run kept."""
    from services import study_state

    monkeypatch.setattr(study_state, "edited_since", lambda record: True)
    return {
        "eh_study": {"status": "done", "started_at": 5.0},
        study_solve.KEY: {"run_id": "study:4.0", "network": object()},
    }


def test_another_runs_solve_is_not_named_as_withheld(client, monkeypatch):
    state = _foreign(monkeypatch)
    ctx = PyPSAService.get_active_context()
    ctx.solver_state.update(state)
    assert study_solve.withheld_state(ctx) is None
    ctx.solver_state[study_solve.KEY]["run_id"] = "study:5.0"
    assert study_solve.withheld_state(ctx) == "out_of_date"


def test_another_runs_solve_is_never_written_beside_the_project(monkeypatch, tmp_path):
    from services import study_state

    state = _foreign(monkeypatch)
    monkeypatch.setattr(study_state, "edited_since", lambda record: False)
    answer = study_solve.write_file(
        tmp_path,
        state["eh_study"],
        state[study_solve.KEY],
        lock=threading.RLock(),
        io_lock=threading.RLock(),
    )
    assert answer == "another_run"
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("carry", ["fresh", "copy"])
def test_the_swap_alone_drops_the_held_solve(client, monkeypatch, carry):
    """With the run id check switched off, the swapped context still holds no solve to serve."""
    monkeypatch.setattr(study_solve, "_is_run_of", lambda held, record: True)
    after = _swap({**_marked_state(), study_solve.KEY: {"run_id": "study:4.0"}}, carry)
    after["eh_study"] = {"status": "done", "started_at": 5.0}
    assert study_solve._held_for(after) is None


# ── a solve that is running or stopping at the swap ───────────────────────


@pytest.fixture
def worker():
    """A real thread that ends when its stop event is set, as a solve does."""
    stop = threading.Event()
    thread = threading.Thread(target=stop.wait, daemon=True)
    thread.start()
    yield thread, stop
    stop.set()
    thread.join(5)


def _swap_while(worker, status, carry):
    thread, stop = worker
    state = {
        **ProjectSolverState().as_dict(),
        "status": status,
        "thread": thread,
        "stop_event": stop,
        "kind": "lopf",
    }
    after = _swap(state, carry)
    # Only the new context is left: the shutdown walk finds the solve through it or not at all.
    ctx = PyPSAService.get_active_context()
    return ctx, after


@pytest.mark.parametrize("carry", ["fresh", "copy"])
def test_shutdown_finds_and_stops_a_solve_that_was_running_at_the_swap(
    client, worker, carry
):
    from routers import simulation as sim

    ctx, _after = _swap_while(worker, "running", carry)
    assert (ctx, worker[0], "lopf") in shutdown._context_solves()
    assert [s.path for s in shutdown.solves_in_flight()] == ["active"]
    assert sim.abort() == {"status": "abort_requested", "cleanup_complete": True}
    assert shutdown.solves_in_flight() == []


@pytest.mark.parametrize("carry", ["fresh", "copy"])
@pytest.mark.parametrize("status", ["aborted", "completed", "failed"])
def test_a_worker_that_has_not_ended_yet_is_still_seen_after_the_swap(
    client, worker, status, carry
):
    """Its final status is written but the thread is alive: a save must keep waiting for it."""
    from routers import simulation as sim

    ctx, after = _swap_while(worker, status, carry)
    assert after["status"] == "idle"
    assert sim._solver_in_flight() and sim._solver_in_flight_ctx(ctx)
    assert sim.lock_status()["worker_alive"] is True
    assert [s.path for s in shutdown.solves_in_flight()] == ["active"]
    worker[1].set()
    worker[0].join(5)
    assert not sim._solver_in_flight()
    assert sim.lock_status()["worker_alive"] is False
    assert shutdown.solves_in_flight() == []


@pytest.mark.parametrize("carry", ["fresh", "copy"])
def test_no_reader_of_the_worker_handles_needs_an_ended_solves(client, worker, carry):
    """After an ended solve every reader answers as in a project that never solved."""
    from fastapi import HTTPException

    from routers import simulation as sim

    worker[1].set()
    worker[0].join(5)
    log = sim.BufferedLogQueue()
    log.put("a line of the project that was left")
    before = {
        **ProjectSolverState().as_dict(),
        "status": "completed",
        "thread": worker[0],
        "stop_event": worker[1],
        "log_queue": log,
        "kind": "lopf",
    }
    after = _swap(before, carry)
    assert [after[k] for k in ("thread", "stop_event", "log_queue", "kind")] == [
        None
    ] * 4
    assert not sim._solver_in_flight()
    assert sim.lock_status()["worker_alive"] is False
    assert shutdown.solves_in_flight() == []
    assert client.get("/api/simulation/log_history").json() == {
        "lines": [],
        "running": False,
    }
    with pytest.raises(HTTPException) as refused:
        sim.abort()
    assert refused.value.status_code == 400


# ── what a report and the study's own tables keep ─────────────────────────


def _process_project(client, install_network, session_state, name, load=1.0):
    """A saved project with a process unit, no dispatch of its own and a finished study's solve."""
    from tests.test_grid_risk_production import _network
    from tests.test_study_solve_fallback import _unsolved

    solved = _network()
    for frame in (solved.links_t.p0, solved.links_t.p1, solved.generators_t.p):
        frame *= load
    install_network(_unsolved(solved))
    r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    info = client.get("/api/network/undo/info").json()
    state = session_state(client)
    state["eh_study"] = {
        "status": "done",
        "started_at": 1700000000.5 + load,
        "network_revision": info["network_revision"],
    }
    study_solve.keep(state, solved, None, {})
    return state[study_solve.KEY]


def _report_of(client, name) -> tuple[str, str]:
    """A new evidence-only report: its id and its grid-risk section and table as stored."""
    body = {"mode": "evidence_only", "title": name}
    r = client.post(f"/api/projects/{name}/reports", json=body)
    assert r.status_code == 200, r.text
    document = r.json()["document"]
    risk = [s for s in document["sections"] if s["section_id"] == "grid_risk"]
    assert len(risk) == 1
    return r.json()["report_id"], str([risk[0], document["tables"].get("grid_risk")])


def test_a_report_whose_grid_risk_names_another_run_is_not_exported(
    client, install_network, session_state, tmp_projects_dir, registry_key_for
):
    _process_project(client, install_network, session_state, "report-b")
    _, own_b = _report_of(client, "report-b")
    _save(client, "report-b")
    _drop_resident(registry_key_for, "report-b")
    held_a = _process_project(client, install_network, session_state, "report-a", 0.5)
    _, own_a = _report_of(client, "report-a")
    assert own_a != own_b and "t/yr" in own_a

    assert client.get("/api/projects/report-b").status_code == 200
    _, unsolved = _report_of(client, "report-b")
    assert unsolved not in (own_a, own_b)
    assert "no grid risk to production for this project" in unsolved

    # Planted: a report whose grid risk comes from another run's solve.
    state = session_state(client)
    rid = study_solve.run_id(state["eh_study"])
    state[study_solve.KEY] = {**held_a, "run_id": rid}
    report, planted = _report_of(client, "report-b")
    assert planted == own_a
    route = "/api/projects/report-b/reports"
    stored = client.get(f"{route}/{report}").json()
    stored = stored.get("document", stored)["evidence_hash"]
    assert client.get(f"{route}/evidence_hash").json()["evidence_hash"] == stored
    assert client.post(f"{route}/{report}/export", json={}).status_code == 200

    # With the project's own evidence it reads as "evidence changed" and is not exported.
    state[study_solve.KEY] = None
    assert client.get(f"{route}/evidence_hash").json()["evidence_hash"] != stored
    r = client.post(f"{route}/{report}/export", json={})
    detail = r.json()["detail"]
    assert (r.status_code, detail["error_kind"], detail["reason"]) == (
        409,
        "report_stale",
        "study_changed",
    )


SIBLING_ROUTES = {
    "eh_redundancy_comparison": "eh_redundancy",
    "eh_lever_comparison": "eh_levers",
    "eh_dtc_stress": "eh_dtc",
    "eh_dtc_planning": "eh_dtc_planning",
    "eh_front": "eh_front",
    "eh_reference_design_report": "eh_reference_design",
}


@pytest.mark.live_solve
def test_a_later_study_and_a_project_switch_leave_nothing_of_the_first_study(
    client, install_network, session_state, session_ctx, registry_key_for
):
    from services.adequacy import eh_report, eh_study

    assert set(SIBLING_ROUTES) == {
        *eh_study.SIBLING_STORE_KEYS,
        eh_report.EH_REPORT_STORE_KEY,
    }

    def answers() -> dict:
        got = {k: client.get(f"/api/results/{r}") for k, r in SIBLING_ROUTES.items()}
        return {k: r.text if r.status_code == 200 else "" for k, r in got.items()}

    b = hub_project(client, install_network, "tables-b")
    _drop_resident(registry_key_for, b)
    a = hub_project(client, install_network, "tables-a")
    _real_study(client)
    _wait_thread_exit(session_state, client)
    state = session_state(client)
    assert state[study_solve.KEY]["run_id"]
    report = state["eh_reference_design_report"]
    state.update({key: {"only_in": "tables-a"} for key in eh_study.SIBLING_STORE_KEYS})
    state["eh_reference_design_report"] = {**report, "pack_hash": "tables-a"}
    held = {k for k, text in answers().items() if "tables-a" in text}
    assert held == set(SIBLING_ROUTES)

    # A newly opened project answers with none of them.
    assert client.get(f"/api/projects/{b}").status_code == 200
    assert not [k for k, text in answers().items() if text]
    assert session_state(client)[study_solve.KEY] is None

    # A study whose solve fails drops the earlier study's solve and tables, and coming back to
    # the project from another one does not bring them back.
    assert client.post(f"/api/projects/{a}/activate").status_code == 200
    n = session_ctx(client).network
    n.loads.p_set *= 1e4  # no site can serve this
    n.loads_t.p_set *= 1e4
    body = {"archetype": "weak_flexible", "stages": ["apply_pack", "ens_solve"]}
    r = client.post(STUDY_URL, json=body)
    assert r.status_code == 200, r.text
    assert poll(client)["status"] == "failed"
    _wait_thread_exit(session_state, client)
    assert client.post(f"/api/projects/{b}/activate").status_code == 200
    assert client.post(f"/api/projects/{a}/activate").status_code == 200
    assert session_state(client)[study_solve.KEY] is None
    assert not [k for k, text in answers().items() if "tables-a" in text]


@pytest.mark.parametrize("path", ["create", "generate"])
def test_a_new_projects_report_names_no_campaign(
    client, api_project, session_ctx, registry_key_for, monkeypatch, path
):
    """The campaign's objective reaches the stored evidence and the summary writer."""
    from routers import report_jobs, reports
    from services.adequacy import campaign
    from services.llm_fake import FakeProvider
    from services.pypsa_service import PyPSAService
    from services.reports import report_job
    from tests.test_chat_report_tools import (
        _install_provider,
        _poll,
        _script,
        _store_eh_report,
    )
    from tests.test_lc06_d21_reports import SECTIONS

    seen: list = []

    def noted(module, name):
        real = getattr(module, name)

        def wrapper(*args, **kwargs):
            out = real(*args, **kwargs)
            evidence = out[0] if isinstance(out, tuple) else out
            read = (
                evidence.get
                if isinstance(evidence, dict)
                else evidence.model_dump().get
            )
            seen.append((name, read("campaign"), read("objective")))
            return out

        monkeypatch.setattr(module, name, wrapper)

    noted(reports, "_current_evidence")
    noted(report_jobs, "_evidence_for")
    noted(report_job, "_summary_slice")

    def report(name) -> dict:
        seen.clear()
        token = PyPSAService.bind_request_context(session_ctx(client))
        try:
            route = f"/api/projects/{name}/reports"
            if path == "create":
                r = client.post(route, json={"title": "R"})
            else:
                _store_eh_report()
                _install_provider(monkeypatch, FakeProvider(_script()))
                r = client.post(f"{route}/generate", json={"sections": SECTIONS})
            assert r.status_code == 200, r.text
            assert path == "create" or _poll()["status"] == "done"
        finally:
            PyPSAService.reset_request_context(token)
        assert len(seen) == (1 if path == "create" else 2), seen
        return {step: (spent, objective) for step, spent, objective in seen}

    b = api_project("campaign-b")
    a = api_project("campaign-a")
    _drop_resident(registry_key_for, b)
    token = PyPSAService.bind_request_context(session_ctx(client))
    try:
        campaign.start("objective of project a")
    finally:
        PyPSAService.reset_request_context(token)
    own = report(a)
    assert {objective for _, objective in own.values()} == {"objective of project a"}

    assert client.get(f"/api/projects/{b}").status_code == 200
    assert all(found == (None, None) for found in report(b).values())
