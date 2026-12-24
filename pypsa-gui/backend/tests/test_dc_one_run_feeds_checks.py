"""DC coherence 04 (owner decision DC-STUDY-RUN-1): one Run feeds the grid checks and the
investment case.

On a fresh project from either data-centre template, the Guided study solves a private copy.
The investment case and the grid checks (the campus draft and run) read that run through the
one results selector (`routers.results._results_run`), as the results workbook and the dispatch
status do. The study saves its solve beside the project at its end (`study_solve.write_file`).
Each surface names the run it read, in each state:

| state                    | IC source | campus source | workbook X-Results-Source | status objective |
|--------------------------|-----------|---------------|---------------------------|------------------|
| study only               | study:<t> | study:<t>     | study                     | the study's      |
| edited since the study   | refused   | refused       | no run (409)              | none             |
| study, then a solve      | live      | live          | none (live)               | the solve's      |
| solve, then a study      | live      | live          | none (live)               | the solve's      |
"""

from __future__ import annotations

import time
import uuid

import pytest

from services import study_solve

TEMPLATES = ("eh_datacenter", "eh_datacenter_staged")
NOT_SOLVED = "the project is not solved; solve it and save, then draft the campus"
WORKBOOK = "/api/results/workbook.xlsx"


def _poll(pred, timeout: float, interval: float = 0.3):
    end = time.time() + timeout
    while time.time() < end:
        got = pred()
        if got:
            return got
        time.sleep(interval)
    raise AssertionError("timed out")


def _study(client) -> dict:
    """The Guided §9 "Run study": a goal-free body, the stored goal fills it."""
    r = client.post("/api/results/eh_study", json={"budget_solves": 4})
    assert r.status_code == 200, r.text
    rec = _poll(
        lambda: (lambda b: b if b.get("status") != "running" else None)(
            client.get("/api/results/eh_study").json()
        ),
        600,
    )
    assert rec["status"] == "done", rec
    return rec


def _dispatch_solve(client, name: str) -> None:
    """The project's own solve, as the header queues it: save, then the solve queue."""
    from services.solve_queue import solve_queue

    r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    r = client.post("/api/simulation/queue", json={"project_id": name})
    assert r.status_code == 200, r.text
    job_id = uuid.UUID(str(r.json()["id"]))
    job = _poll(
        lambda: (
            lambda j: (
                j if j.get("status") in ("completed", "failed", "aborted") else None
            )
        )(solve_queue.get_job(job_id) or {}),
        600,
    )
    assert job["status"] == "completed", job


def _run_case(client) -> dict:
    r = client.post("/api/results/investment_case", json={})
    assert r.status_code == 200, r.text
    rec = _poll(
        lambda: (lambda b: b if b.get("status") != "running" else None)(
            client.get("/api/results/investment_case").json()
        ),
        600,
    )
    assert rec["status"] == "done", rec
    return rec


def _draft(client, name: str):
    return client.post(f"/api/campus-electrical/{name}/draft", json={"overwrite": True})


def _workbook_source(client) -> str | None:
    """The run the workbook reads: "study", None for the live solve, "none" when it has no run."""
    r = client.get(WORKBOOK)
    if (
        r.status_code == 409
        and r.json()["detail"]["error_kind"] == "results_workbook_no_run"
    ):
        return "none"
    assert r.status_code == 200, r.text[:300]
    return r.headers.get(study_solve.SOURCE_HEADER)


def _edit_bus(client):
    bus = client.get("/api/network/buses").json()[0]
    r = client.put(
        f"/api/network/buses/{bus['name']}",
        json={**bus, "x": float(bus.get("x") or 0.0) + 0.001},
    )
    assert r.status_code == 200, r.text


def _live_objective(client, session_ctx) -> float:
    """The project's own solve's objective (the live network's)."""
    return float(session_ctx(client).network.objective)


def _case_provenance(client, session_ctx) -> dict:
    """The provenance the stored investment case recorded."""
    report = session_ctx(client).solver_state["investment_case_report"]
    return report["sections"]["project"]["payload"]["provenance"]


def _new(client, tid: str, name: str) -> None:
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": name})
    assert r.status_code == 200, r.text
    assert client.post(f"/api/projects/{name}").status_code == 200


@pytest.mark.live_solve
@pytest.mark.parametrize("tid", TEMPLATES)
def test_the_study_run_feeds_both_and_every_surface_names_it(client, session_ctx, tid):
    name = f"One run {tid}"
    _new(client, tid, name)

    # ── study only: every surface reads the study's run ──
    rec = _study(client)
    rid = study_solve.run_id(rec)
    assert rid and rec["solve_file"] == "written" and rec["solve_file_error"] is None, (
        rec
    )
    status = client.get("/api/simulation/status").json()
    held = session_ctx(client).solver_state[study_solve.KEY]
    assert status["dispatch"] == "fresh" and status["objective"] is not None
    assert status["objective"] == held["objective"], (status, held["objective"])
    assert _workbook_source(client) == "study"
    case = _run_case(client)
    assert case["source"] == rid, case
    assert _case_provenance(client, session_ctx)["figures_format"] == 1
    assert case["report"]["stale"] is False, case["report"]
    full = client.get(
        "/api/results/investment_case/report", params={"detail": "full"}
    ).json()
    assert (
        full["sections"]["tax"]["status"] == "ok"
        and full["sections"]["tax"]["payload"]["tax_pack_id"] == "eu_de"
    )
    r = _draft(client, name)
    assert r.status_code == 200, r.text
    assert r.json()["source"] == rid
    assert client.get("/api/results/investment_case").json()["report"]["stale"] is False

    # ── a finance change after the study (GK B on O2): the case reads finance live, as on the dispatch
    # path, so the study-based report goes out of date, and a rerun still reads the study's run ──
    fin = client.get("/api/simulation/finance").json()["finance"]
    r = client.put(
        "/api/simulation/finance",
        json={"finance": {**fin, "wacc_nominal": fin["wacc_nominal"] + 0.01}},
    )
    assert r.status_code == 200, r.text
    rep = client.get("/api/results/investment_case").json()["report"]
    assert rep["stale"] is True and "finance" in rep["changed"], rep
    case = _run_case(client)
    assert case["source"] == rid and case["report"]["stale"] is False, case

    # ── edited since the study: no surface reads it any more ──
    _edit_bus(client)
    r = client.post("/api/results/investment_case", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_solved", r.text
    rep = client.get("/api/results/investment_case").json()["report"]
    assert rep["stale"] is True, rep
    r = _draft(client, name)
    assert r.status_code == 422 and r.json()["detail"] == NOT_SOLVED, r.text
    assert _workbook_source(client) == "none"
    assert client.get("/api/simulation/status").json()["objective"] is None

    # ── then the project's own solve: every surface reads it ──
    _dispatch_solve(client, name)
    solves = _live_objective(client, session_ctx)
    assert _run_case(client)["source"] == "live"
    assert _case_provenance(client, session_ctx)["figures_format"] == 1
    r = _draft(client, name)
    assert r.status_code == 200 and r.json()["source"] == "live", r.text
    assert _workbook_source(client) is None
    assert client.get("/api/simulation/status").json()["objective"] == solves

    # ── a study after the solve: the project's own solve still wins everywhere ──
    _study(client)
    assert client.post("/api/results/investment_case", json={}).status_code == 200
    rec = _poll(
        lambda: (lambda b: b if b.get("status") != "running" else None)(
            client.get("/api/results/investment_case").json()
        ),
        600,
    )
    assert rec["source"] == "live", rec
    r = _draft(client, name)
    assert r.status_code == 200 and r.json()["source"] == "live", r.text
    assert _workbook_source(client) is None
    assert client.get("/api/simulation/status").json()["objective"] == solves
    assert _live_objective(client, session_ctx) == solves


@pytest.mark.live_solve
def test_another_study_a_solver_config_edit_or_a_restore_ends_the_read(
    client, session_ctx
):
    """GK B (92) blocker 3 and L3, on the real routes: study A then study B with nothing edited moves
    the case's key (`run_source`) and the campus reads B; a solver-config edit, and a restore of a
    snapshot taken before the study, each end the study's run, so the grid checks read the project's
    unsolved network again. The file is ignored, never deleted (it stays beside the project)."""
    from pathlib import Path

    name = "One run events"
    _new(client, "eh_datacenter", name)
    r = client.post(
        f"/api/projects/{name}/snapshots", json={"label": "before the study"}
    )
    assert r.status_code == 200, r.text
    snap_id = client.get(f"/api/projects/{name}/snapshots").json()[0]["id"]
    d = Path(session_ctx(client).storage_dir)

    # ── study A, then study B, unedited ──
    run_a = study_solve.run_id(_study(client))
    assert _run_case(client)["source"] == run_a
    run_b = study_solve.run_id(_study(client))
    assert run_b and run_b != run_a
    rep = client.get("/api/results/investment_case").json()["report"]
    assert rep["stale"] is True and "run_source" in rep["changed"], rep
    r = _draft(client, name)
    assert r.status_code == 200 and r.json()["source"] == run_b, r.text

    # ── a solver-config edit ──
    voll = client.get("/api/simulation/solver_config").json()["voll"]
    r = client.put("/api/simulation/solver_config", json={"voll": float(voll) + 1.0})
    assert r.status_code == 200, r.text
    r = _draft(client, name)
    assert r.status_code == 422 and r.json()["detail"] == NOT_SOLVED, r.text
    assert _workbook_source(client) == "none"
    assert (d / study_solve.FILE).is_file()

    # ── a restore ──
    run_c = study_solve.run_id(_study(client))
    r = _draft(client, name)
    assert r.status_code == 200 and r.json()["source"] == run_c, r.text
    r = client.post(f"/api/projects/{name}/snapshots/{snap_id}/restore")
    assert r.status_code == 200, r.text
    r = _draft(client, name)
    assert r.status_code == 422 and r.json()["detail"] == NOT_SOLVED, r.text
    assert _workbook_source(client) == "none"
    assert (d / study_solve.FILE).is_file()


@pytest.mark.live_solve
def test_the_campus_fails_closed_on_a_missing_or_foreign_study_file(
    client, session_ctx
):
    """GK B (91) O4: while the study's run is served, a missing, unreadable or another run's file is
    a 422 with its reason, never a read of the unsolved network.nc."""
    import json
    from pathlib import Path

    name = "One run closed"
    _new(client, "eh_datacenter", name)
    _study(client)
    d = Path(session_ctx(client).storage_dir)
    stamp = json.loads((d / study_solve.STAMP_FILE).read_text())

    (d / study_solve.STAMP_FILE).write_text(
        json.dumps({**stamp, "run_id": "study:1.0"})
    )
    r = _draft(client, name)
    assert r.status_code == 422 and "another run's" in r.json()["detail"], r.text

    (d / study_solve.STAMP_FILE).write_text(json.dumps({**stamp, "sha256": "0" * 64}))
    r = _draft(client, name)
    assert r.status_code == 422 and "does not match its stamp" in r.json()["detail"], (
        r.text
    )

    (d / study_solve.STAMP_FILE).write_text("{not json")
    r = _draft(client, name)
    assert r.status_code == 422 and "cannot be read" in r.json()["detail"], r.text

    (d / study_solve.FILE).unlink()
    r = _draft(client, name)
    assert (
        r.status_code == 422 and "not saved beside the project" in r.json()["detail"]
    ), r.text
    # The investment case reads the held solve itself: it is still available.
    assert client.post("/api/results/investment_case", json={}).status_code == 200


def test_no_copy_carries_the_study_solve_and_a_copy_never_reads_one(
    tmp_path, monkeypatch
):
    """GK B (91) O3: export, Save-As, a fork and a snapshot never carry the study's solve file
    (`project_contents.NOT_CARRIED`); and a project whose process holds no study run of its own
    (an import, a copy, a restart) never reads one it finds beside its network."""
    from types import SimpleNamespace

    from services import campus_electrical_service as ce
    from services import project_contents as PC

    for op in PC.OPS:
        carried = set(PC.names(op))
        assert (
            study_solve.FILE not in carried and study_solve.STAMP_FILE not in carried
        ), op
    assert (
        study_solve.FILE in PC.NOT_CARRIED and study_solve.STAMP_FILE in PC.NOT_CARRIED
    )

    # A copied folder holding the files, with no study run served: the campus reads network.nc.
    (tmp_path / ce.NETWORK_FILE).write_bytes(b"x")
    (tmp_path / study_solve.FILE).write_bytes(b"y")
    (tmp_path / study_solve.STAMP_FILE).write_text(
        '{"run_id": "study:1.0", "sha256": "0"}'
    )
    project = SimpleNamespace(name="copy")
    monkeypatch.setattr(ce.project_registry, "project_dir", lambda p: tmp_path)
    monkeypatch.setattr(ce, "_active_study_record", lambda p: None)
    assert ce._network(project) == tmp_path / ce.NETWORK_FILE
    assert ce.network_source(project) == "live"
