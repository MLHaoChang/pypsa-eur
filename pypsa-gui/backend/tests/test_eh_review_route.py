"""
P24-BE — ``GET /api/results/eh_review``: the chat tool's review as a route.

One source: ``eh_review.review_latest`` serves both ``review_eh_study`` and
the route, so their bodies are deep-equal on the same state. 204 is the
``no_data`` case (same convention as ``/eh_reference_design``); a running
study is 200 ``{"status": "running", ...}``. ``stale`` is a boolean — true
when the stored report was cleared by a later solve and the study record's
copy was reviewed — so the frontend never parses the ``source`` prose.
"""
from __future__ import annotations

import threading
import time

import pytest

from services import chat_tools as T
from services.adequacy.eh_report import EH_REPORT_STORE_KEY
from services.chat_tools_schema import TOOL_ROUTES

REVIEW_URL = "/api/results/eh_review"
STUDY_URL = "/api/results/eh_study"


def _setup(client, install_network):
    from tests.test_energy_hub_frontier_fmea import _feeder_hub
    install_network(_feeder_hub())
    r = client.put("/api/simulation/solver_config",
                   json={"solver_name": "highs", "voll": 3000.0})
    assert r.status_code == 200, r.text


def _tool(ctx):
    """``review_eh_study`` run against the client's OWN context (the active
    project is per session; the test thread would read the process
    foreground otherwise — see conftest ``session_ctx``)."""
    from services.pypsa_service import PyPSAService
    token = PyPSAService.bind_request_context(ctx)
    try:
        return T.review_eh_study()
    finally:
        PyPSAService.reset_request_context(token)


def _poll(client, timeout: float = 300.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(STUDY_URL).json()
        if body.get("status") != "running":
            return body
        time.sleep(0.1)
    raise AssertionError("eh_study never finished")


def test_tool_routes_pins_the_review_route():
    assert TOOL_ROUTES["review_eh_study"] == [("GET", REVIEW_URL)]


def test_no_study_is_204_and_the_tool_says_no_data(client, install_network,
                                                    session_ctx):
    _setup(client, install_network)
    r = client.get(REVIEW_URL)
    assert r.status_code == 204
    assert r.content == b""
    assert _tool(session_ctx(client))["status"] == "no_data"


def test_running_is_200_running_and_equals_the_tool(client, install_network,
                                                    monkeypatch, session_ctx):
    reached, release = threading.Event(), threading.Event()

    def fake_run(network, pack, cfg, **kw):
        reached.set()
        release.wait(30)
        raise RuntimeError("stop")

    monkeypatch.setattr("services.adequacy.eh_study.run_eh_study", fake_run)
    _setup(client, install_network)
    try:
        assert client.post(STUDY_URL,
                           json={"archetype": "weak_flexible"}).status_code == 200
        assert reached.wait(10)
        r = client.get(REVIEW_URL)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "running"
        assert isinstance(body["message"], str) and body["message"]
        assert body == _tool(session_ctx(client))
    finally:
        release.set()
        _poll(client)


@pytest.mark.live_solve
def test_done_route_equals_tool_and_stale_follows_the_stored_report(
        client, install_network, session_ctx):
    _setup(client, install_network)
    r = client.post(STUDY_URL, json={
        "archetype": "weak_flexible",
        "stages": ["apply_pack", "ens_solve", "assemble"]})
    assert r.status_code == 200, r.text
    assert _poll(client)["status"] == "done"

    r = client.get(REVIEW_URL)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert body["stale"] is False
    assert body["edited_since_study"] is False   # P33b: no edit since the study
    assert body["source"] == "stored report"
    assert {"summary", "findings", "next_steps"} <= set(body)
    ctx = session_ctx(client)
    assert body == _tool(ctx)                          # one source, deep-equal

    # A later solve clears the stored report: the study record's copy is
    # reviewed and ``stale`` says so as a boolean.
    ctx.solver_state.pop(EH_REPORT_STORE_KEY, None)
    # TE2E-16: the export route serves the study record's copy, not 204.
    exp = client.get("/api/results/eh_reference_design")
    assert exp.status_code == 200 and exp.json()["archetype"]
    r = client.get(REVIEW_URL)
    assert r.status_code == 200, r.text
    stale = r.json()
    assert stale["status"] == "ok"
    assert stale["stale"] is True
    assert stale["source"].startswith("study record")
    assert stale == _tool(ctx)


def test_review_latest_is_the_one_source():
    """The pure helper: running / no_data / ok+stale without HTTP."""
    from services.adequacy.eh_review import review_latest

    assert review_latest({}, {"status": "running"})["status"] == "running"
    nd = review_latest({}, None, no_data_message="nothing yet")
    assert nd == {"status": "no_data", "message": "nothing yet"}
    rec_report = {"archetype": "strong_grid", "sections": {}, "notes": []}
    out = review_latest({}, {"status": "done", "report": rec_report})
    assert out["status"] == "ok"
    assert out["stale"] is True
    assert out["source"].startswith("study record")


# ── P31 C5: the route docstring's 204 / 200 cases, each pinned ────────────
# The docstring says: 204 only when neither a stored report nor a study
# record WITH a report exists — a study whose worker raised has a record but
# no report (204); an aborted or stage-failed study keeps its partial report
# (200 ``ok``), whose ``summary.verdict`` is null unless MC certification
# finished before the stop.

_PARTIAL = {"archetype": "weak_flexible", "sections": {}, "notes": []}


class _Stage:
    def __init__(self, stage, status, note=None):
        self.stage, self.status, self.note = stage, status, note


class _Report:
    """What the worker reads off ``run_eh_study``'s result: ``pipeline``
    (``aborted``, ``stages``) and ``model_dump``."""

    def __init__(self, body, *, stages=()):
        self._body = body
        self.pipeline = type("P", (), {"aborted": False, "stages": list(stages)})()

    def model_dump(self, mode="json"):
        return dict(self._body)


def _run_fake(client, install_network, monkeypatch, fake, *, abort=False):
    started = threading.Event()

    def run(network, pack, cfg, **kw):
        started.set()
        return fake(kw["stop_event"])

    monkeypatch.setattr("services.adequacy.eh_study.run_eh_study", run)
    _setup(client, install_network)
    assert client.post(STUDY_URL,
                       json={"archetype": "weak_flexible"}).status_code == 200
    assert started.wait(10)
    if abort:
        assert client.post(f"{STUDY_URL}/abort").status_code == 200
    return _poll(client)


def test_a_study_whose_worker_raised_is_204(client, install_network, monkeypatch):
    def fake(stop):
        raise RuntimeError("boom")

    rec = _run_fake(client, install_network, monkeypatch, fake)
    assert rec["status"] == "failed" and rec["report"] is None
    r = client.get(REVIEW_URL)
    assert r.status_code == 204, r.text


def test_an_aborted_study_is_200_ok_with_a_null_verdict(client, install_network,
                                                         monkeypatch):
    def fake(stop):
        assert stop.wait(30)
        return dict(_PARTIAL)

    rec = _run_fake(client, install_network, monkeypatch, fake, abort=True)
    assert rec["status"] == "aborted"
    r = client.get(REVIEW_URL)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert body["summary"]["verdict"] is None


def test_an_aborted_study_keeps_a_verdict_mc_already_reached(client, install_network,
                                                             monkeypatch):
    certified = {**_PARTIAL, "sections": {"certification": {
        "status": "ok", "payload": {"verdict": "pass", "lole_h_per_year": 0.5,
                                    "target_lole_h": 3.0}}}}

    def fake(stop):
        assert stop.wait(30)
        return dict(certified)

    rec = _run_fake(client, install_network, monkeypatch, fake, abort=True)
    assert rec["status"] == "aborted"
    r = client.get(REVIEW_URL)
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["verdict"] == "pass"


def test_a_stage_failed_study_is_200_ok(client, install_network, monkeypatch):
    def fake(stop):
        return _Report(_PARTIAL, stages=[_Stage("ens_solve", "failed", "infeasible")])

    rec = _run_fake(client, install_network, monkeypatch, fake)
    assert rec["status"] == "failed" and isinstance(rec["report"], dict)
    r = client.get(REVIEW_URL)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok"


def test_a_study_clears_an_earlier_stored_report_so_a_raised_study_is_204(
        client, install_network, monkeypatch, session_ctx):
    """P31 gate S-1: the docstring's "a study clears the stored report when it
    starts". An earlier stored report is reviewed (200); then the REAL
    ``run_eh_study`` raises right after its clear, and the review is 204 —
    not the previous study's report as ``ok``."""
    _setup(client, install_network)
    ctx = session_ctx(client)
    ctx.solver_state[EH_REPORT_STORE_KEY] = {**_PARTIAL, "pack_hash": "h",
                                             "assumptions_hash": "a"}
    before = client.get(REVIEW_URL)
    assert before.status_code == 200, before.text
    assert before.json()["stale"] is False

    def boom(network):
        raise RuntimeError("after the clear")

    monkeypatch.setattr("services.adequacy.redundancy._detach_solver_model", boom)
    assert client.post(STUDY_URL,
                       json={"archetype": "weak_flexible"}).status_code == 200
    rec = _poll(client)
    assert rec["status"] == "failed" and "after the clear" in (rec["error"] or "")
    r = client.get(REVIEW_URL)
    assert r.status_code == 204, r.text


@pytest.mark.live_solve
def test_the_workbook_about_carries_the_real_study_verdict(
        client, install_network, session_ctx):
    """template-e2e 46: the real review over a held study built by the runner (not a stub): About's
    Verdict row is the lead of what the Guided card reads; a cleared report (stale) gives none."""
    import io

    from openpyxl import load_workbook

    from services.adequacy.verdict_line import verdict_line

    _setup(client, install_network)
    r = client.post(STUDY_URL, json={
        "archetype": "weak_flexible",
        "stages": ["apply_pack", "ens_solve", "assemble"]})
    assert r.status_code == 200, r.text
    assert _poll(client)["status"] == "done"
    expected = verdict_line(client.get(REVIEW_URL).json()["summary"])
    assert expected

    def about():
        w = client.get("/api/results/workbook.xlsx")
        assert w.status_code == 200, w.text
        sheet = load_workbook(io.BytesIO(w.content))["About"]
        return {row[0].value: row[1].value for row in sheet.iter_rows() if row[0].value}

    assert about()["Verdict"] == expected
    session_ctx(client).solver_state.pop(EH_REPORT_STORE_KEY, None)  # a later solve cleared the report
    assert "Verdict" not in about()


def test_the_lever_table_survives_a_later_solve(client, install_network, session_ctx):
    """Microgrid walkthrough issue 10: a solve clears the stored table; the kept study report
    still holds it, so the route serves that copy and says so."""
    _setup(client, install_network)
    url = "/api/results/eh_levers"
    state = session_ctx(client).solver_state
    table = {"kind": "storage_duration", "options": [{"kind": "storage_duration", "value": 8.0}]}
    record = {"status": "done", "report": {"sections": {
        "levers": {"status": "ok", "payload": table, "note": None}}}}
    try:
        state["eh_lever_comparison"], state["eh_study"] = None, record
        r = client.get(url)
        assert r.status_code == 200, r.text
        assert r.json() == {**table, "stale": True}
        # The stored table wins and carries no mark.
        state["eh_lever_comparison"] = {**table, "options": []}
        assert client.get(url).json() == {**table, "options": []}
        # A running study's record describes another run; a study without levers has none.
        state["eh_lever_comparison"] = None
        state["eh_study"] = {**record, "status": "running"}
        assert client.get(url).status_code == 204
        state["eh_study"] = {"status": "done", "report": {"sections": {}}}
        assert client.get(url).status_code == 204
        # A damaged record (an older or imported project) has no table either.
        for bad in ("text", [1], 7):
            for sections in (bad, {"levers": bad}, {"levers": {"payload": bad}}):
                state["eh_study"] = {"status": "done", "report": {"sections": sections}}
                assert client.get(url).status_code == 204, sections
    finally:
        state["eh_lever_comparison"] = state["eh_study"] = None
