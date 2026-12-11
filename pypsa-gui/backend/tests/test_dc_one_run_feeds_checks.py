"""DC coherence 04: the one Run feeds the grid checks and the investment case.

On a fresh project from either data-centre template, the Guided study alone
leaves the investment case refused (409 not_solved) and the campus draft
refused (422 "the project is not solved"): the study solves a private copy
held in memory. The Guided Run then queues the project's dispatch solve
(the header's own path, `requestDispatchSolve`: save, then
`POST /simulation/queue`), and both become available. After that, the
investment case is current until an input changes; the template's set tax
pack is the one the case uses."""

from __future__ import annotations

import time
import uuid

import pytest

TEMPLATES = ("eh_datacenter", "eh_datacenter_staged")
DRAFT_REFUSAL = "the project is not solved; solve it and save, then draft the campus"


def _poll(pred, timeout: float, interval: float = 0.3):
    end = time.time() + timeout
    while time.time() < end:
        got = pred()
        if got:
            return got
        time.sleep(interval)
    raise AssertionError("timed out")


def _study(client) -> None:
    """The Guided §9 "Run study": a goal-free body, the stored goal fills it."""
    r = client.post("/api/results/eh_study", json={"budget_solves": 4})
    assert r.status_code == 200, r.text
    rec = _poll(lambda: (lambda b: b if b.get("status") != "running" else None)(
        client.get("/api/results/eh_study").json()), 600)
    assert rec["status"] == "done", rec


def _dispatch_solve(client, name: str) -> None:
    """What the Run queues once the study is done: save, then the solve queue."""
    from services.solve_queue import solve_queue

    r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    r = client.post("/api/simulation/queue", json={"project_id": name})
    assert r.status_code == 200, r.text
    job_id = uuid.UUID(str(r.json()["id"]))
    job = _poll(lambda: (lambda j: j if j.get("status") in ("completed", "failed", "aborted") else None)(
        solve_queue.get_job(job_id) or {}), 600)
    assert job["status"] == "completed", job


def _run_case(client) -> dict:
    r = client.post("/api/results/investment_case", json={})
    assert r.status_code == 200, r.text
    rec = _poll(lambda: (lambda b: b if b.get("status") != "running" else None)(
        client.get("/api/results/investment_case").json()), 600)
    assert rec["status"] == "done", rec
    return rec


def _draft(client, name: str):
    return client.post(f"/api/campus-electrical/{name}/draft", json={"overwrite": True})


@pytest.mark.live_solve
@pytest.mark.parametrize("tid", TEMPLATES)
def test_the_study_then_its_dispatch_solve_feeds_both(client, tid):
    name = f"One run {tid}"
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": name})
    assert r.status_code == 200, r.text
    assert client.post(f"/api/projects/{name}").status_code == 200

    _study(client)
    # The study alone: Results reads its solve, the two checks do not.
    assert client.get("/api/simulation/status").json().get("dispatch") == "fresh"
    r = client.post("/api/results/investment_case", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_solved", r.text
    r = _draft(client, name)
    assert r.status_code == 422 and r.json()["detail"] == DRAFT_REFUSAL, r.text

    _dispatch_solve(client, name)
    # The study is still the current one: the solve edits nothing.
    assert client.get("/api/results/eh_study").json().get("edited_since_study") is False

    rec = _run_case(client)
    assert rec["report"]["stale"] is False, rec["report"]
    full = client.get("/api/results/investment_case/report", params={"detail": "full"}).json()
    tax = full["sections"]["tax"]
    assert tax["status"] == "ok", tax
    assert tax["payload"]["tax_pack_id"] == "eu_de"

    r = _draft(client, name)
    assert r.status_code == 200, r.text
    # Nothing changed since the case's run: still current.
    rep = client.get("/api/results/investment_case").json()["report"]
    assert rep["stale"] is False, rep
