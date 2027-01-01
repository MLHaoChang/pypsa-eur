"""
WP3 — the generation routes (`routers/report_jobs.py`) over the fake provider.

  POST /api/projects/{name}/reports/generate                          → {status: running, report_id}
  GET  /api/projects/{name}/reports/generate/status                   → the record (204 never run)
  POST /api/projects/{name}/reports/generate/abort                    → idempotent, 404 never run
  POST /api/projects/{name}/reports/{report_id}/sections/{sid}/regenerate → version+1

The provider is the one `chat_service._provider_for_profile` would build for
the active profile; the tests replace the factory the route looks up so no
key and no network are involved. The result is readable through WP1's GET
and exportable through WP5's export.
"""
from __future__ import annotations

import json
import threading
import time

import pytest

from models.energy_hub import ReferenceDesignReport, SectionState, empty_section_map
from services.adequacy import eh_report as R
from services.llm_fake import FakeProvider
from services.llm_provider import LLMEvent
from services.reports.assemble import EXECUTIVE_SUMMARY_ID


def _store_eh_report(state: dict) -> None:
    sections = empty_section_map(default="skipped")
    sections["fmea_top"] = SectionState(status="ok", payload={
        "top": [{"rank": 1, "mode_id": "gen:g:forced_outage",
                 "component_class": "Generator", "name": "g",
                 "failure_class": "A", "occurrence_per_year": 1.0,
                 "occurrence_basis": "FOR", "severity_eur": 10.0,
                 "criticality_eur_per_year": 10.0, "delta_eue_mwh": 0.5,
                 "engine": "copt", "fidelity": "analytic_convolution"}],
        "classes_included": ["A"], "note": "Link-primary residual risk",
    })
    report = ReferenceDesignReport(
        archetype="strong_grid", pack_hash="p", assumptions_hash="a",
        sections=sections, ens_cap_permyriad=10.0, mc_lole_h=3.21,
    )
    R.store_eh_report(state, report)


def _draft(section_id: str, *paragraphs: str) -> dict:
    text = json.dumps({"section_id": section_id, "paragraphs": list(paragraphs),
                       "bullets": []})
    return {"events": [LLMEvent(type="text_delta", text=text)],
            "blocks": [{"type": "text", "text": text}]}


def _script() -> list[dict]:
    return [_draft(EXECUTIVE_SUMMARY_ID, "The plan meets 3.2 h/yr."),
            _draft("fmea_top", "Generator g dominates.")]


def _install_provider(monkeypatch, provider):
    import routers.report_jobs as jobs
    monkeypatch.setattr(jobs, "_provider_for_profile", lambda profile: (provider, None))
    return provider


def _poll(client, name: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    body = None
    while time.time() < deadline:
        r = client.get(f"/api/projects/{name}/reports/generate/status")
        assert r.status_code == 200, r.text
        body = r.json()
        if body.get("status") != "running":
            return body
        time.sleep(0.02)
    raise AssertionError(f"report job never finished: {body!r}")


class _Holding(FakeProvider):
    def __init__(self, turns, hold: threading.Event):
        super().__init__(turns)
        self.hold = hold

    def stream(self, request):
        self.hold.wait(timeout=10)
        yield from super().stream(request)


# ── generate → status → done ────────────────────────────────────────────────

def test_report_worker_blocks_reset_then_finished_record_is_cleared(
        client, api_project, session_state, monkeypatch):
    """Reset must preserve a live worker's controls, and drop its finished record."""
    name = api_project("report-reset")
    _store_eh_report(session_state(client))
    hold = threading.Event()
    _install_provider(monkeypatch, _Holding(_script(), hold))
    try:
        started = client.post(f"/api/projects/{name}/reports/generate", json={
            "title": "Reset lifecycle", "sections": [EXECUTIVE_SUMMARY_ID, "fmea_top"],
        })
        assert started.status_code == 200, started.text
        report_id = started.json()["report_id"]
        reset = client.post("/api/network/reset")
        assert reset.status_code == 409, reset.text
        active = client.get(f"/api/projects/{name}/reports/generate/status")
        assert active.status_code == 200
        assert active.json()["report_id"] == report_id
    finally:
        hold.set()
    finished = _poll(client, name)
    assert finished["status"] == "done", finished
    assert client.post("/api/network/reset").status_code == 200
    # Reset clears the runtime slot, not the durable completed document.
    assert not session_state(client).get("report_job")
    # ...and, with no project open any more, the job routes refuse.
    assert client.get(f"/api/projects/{name}/reports/generate/status").status_code == 409
    assert client.get(f"/api/projects/{name}/reports/{report_id}").status_code == 200

def test_done_waits_for_persisted_generation_summary(
        client, api_project, session_state, monkeypatch):
    """A slow metadata write cannot expose a completed job with missing receipts."""
    from services.reports import report_job

    name = api_project("gen-meta-receipt")
    _store_eh_report(session_state(client))
    _install_provider(monkeypatch, FakeProvider(_script()))
    entered = threading.Event()
    release = threading.Event()
    write = report_job.atomic_write_text

    def delayed_write(path, text):
        if path.name == "meta.json" and '"generation"' in text:
            entered.set()
            if not release.wait(timeout=10):
                raise TimeoutError("test metadata write not released")
        return write(path, text)

    monkeypatch.setattr(report_job, "atomic_write_text", delayed_write)
    try:
        started = client.post(f"/api/projects/{name}/reports/generate", json={
            "title": "Generation receipt", "sections": [EXECUTIVE_SUMMARY_ID, "fmea_top"],
        })
        assert started.status_code == 200, started.text
        assert entered.wait(timeout=10), "worker did not reach metadata persistence"
        while_saving = client.get(f"/api/projects/{name}/reports/generate/status").json()
    finally:
        release.set()
        finished = _poll(client, name)
    assert while_saving["status"] == "running", while_saving
    assert finished["status"] == "done", finished
    reports = client.get(f"/api/projects/{name}/reports").json()
    meta = next(r for r in reports if r["report_id"] == finished["report_id"])
    assert meta["generation"]["sections"] == [EXECUTIVE_SUMMARY_ID, "fmea_top"]
    assert meta["generation"]["aborted"] is False


def test_status_is_204_before_any_run(client, api_project):
    name = api_project("gen-204")
    r = client.get(f"/api/projects/{name}/reports/generate/status")
    assert r.status_code == 204, r.text
    r = client.post(f"/api/projects/{name}/reports/generate/abort")
    assert r.status_code == 404
    assert r.json()["detail"]["error_kind"] == "report_job_not_found"


def test_generate_runs_to_done_and_the_report_is_readable_and_exportable(
        client, api_project, project_storage_dir, session_state, monkeypatch):
    name = api_project("gen-ok")
    _store_eh_report(session_state(client))
    provider = _install_provider(monkeypatch, FakeProvider(_script()))

    # Named sections: the fixture network also yields an on-demand COPT
    # screen (an `ok` adequacy surface), so the default target list is
    # longer than this script; the unit tests cover the default.
    r = client.post(f"/api/projects/{name}/reports/generate",
                    json={"title": "Client report", "language": "en",
                          "sections": [EXECUTIVE_SUMMARY_ID, "fmea_top"]})
    assert r.status_code == 200, r.text[:400]
    assert r.json()["status"] == "running"
    rid = r.json()["report_id"]

    body = _poll(client, name)
    assert body["status"] == "done", body
    assert body["report_id"] == rid and body["version"] == 1
    assert "thread" not in body and "stop_event" not in body
    assert body["progress"] == {"done": 2, "total": 2, "current": None}
    assert body["profile_id"] and body["model"]
    assert len(provider.requests) == 2
    # No tools, stable system block, on the profile's model.
    assert provider.requests[0].tools == [] and provider.requests[0].tools_stable is True
    assert provider.requests[0].model == body["model"]

    doc = client.get(f"/api/projects/{name}/reports/{rid}")
    assert doc.status_code == 200, doc.text[:200]
    doc = doc.json()
    assert doc["mode"] == "generated" and doc["version"] == 1
    assert doc["title"] == "Client report"
    by_id = {s["section_id"]: s for s in doc["sections"]}
    assert by_id["fmea_top"]["source"] == "llm"
    assert by_id["fmea_top"]["blocks"][0] == {"type": "paragraph", "md": "Generator g dominates."}
    assert by_id[EXECUTIVE_SUMMARY_ID]["audit"]["verified"][0]["path"] == "/headline/mc_lole_h"
    assert (project_storage_dir(name) / "reports" / rid / "figures" / "fmea_pareto.png").is_file()
    listed = client.get(f"/api/projects/{name}/reports").json()
    assert [m["report_id"] for m in listed] == [rid] and listed[0]["mode"] == "generated"

    exp = client.post(f"/api/projects/{name}/reports/{rid}/export", json={})
    assert exp.status_code == 200, exp.text[:300]
    assert exp.json()["kind"] == "agent_export"


def test_a_second_generate_while_running_is_409_and_abort_ends_it(
        client, api_project, session_state, monkeypatch):
    name = api_project("gen-busy")
    _store_eh_report(session_state(client))
    hold = threading.Event()
    _install_provider(monkeypatch, _Holding(_script(), hold))

    r = client.post(f"/api/projects/{name}/reports/generate", json={})
    assert r.status_code == 200, r.text[:300]
    rid = r.json()["report_id"]

    r2 = client.post(f"/api/projects/{name}/reports/generate", json={})
    assert r2.status_code == 409, r2.text[:300]
    assert r2.json()["detail"]["error_kind"] == "report_job_in_flight"

    st = client.get(f"/api/projects/{name}/reports/generate/status").json()
    assert st["status"] == "running" and st["report_id"] == rid

    ab = client.post(f"/api/projects/{name}/reports/generate/abort")
    assert ab.status_code == 200, ab.text
    assert ab.json() == {"status": "running", "aborting": True}
    hold.set()
    body = _poll(client, name)
    assert body["status"] == "aborted", body
    # Idempotent once finished.
    ab2 = client.post(f"/api/projects/{name}/reports/generate/abort")
    assert ab2.status_code == 200 and ab2.json()["aborting"] is False
    # The slot is free again; the partial report exists.
    assert client.get(f"/api/projects/{name}/reports/{rid}").status_code == 200


def test_status_and_abort_answer_only_for_the_open_project(
        client, api_project, session_state, monkeypatch):
    other = api_project("job-other")
    name = api_project("job-open")
    _store_eh_report(session_state(client))
    hold = threading.Event()
    _install_provider(monkeypatch, _Holding(_script(), hold))
    try:
        r = client.post(f"/api/projects/{name}/reports/generate",
                        json={"sections": [EXECUTIVE_SUMMARY_ID, "fmea_top"]})
        assert r.status_code == 200, r.text[:300]
        for refused in (client.get(f"/api/projects/{other}/reports/generate/status"),
                        client.post(f"/api/projects/{other}/reports/generate/abort")):
            assert refused.status_code == 409, refused.text
            assert refused.json()["detail"]["error_kind"] == "project_not_open"
            assert r.json()["report_id"] not in refused.text
        assert not session_state(client)["report_job"]["stop_event"].is_set()
    finally:
        hold.set()
    assert _poll(client, name)["status"] == "done"


def test_regenerate_one_section_saves_version_2(
        client, api_project, session_state, monkeypatch):
    name = api_project("gen-regen")
    _store_eh_report(session_state(client))
    _install_provider(monkeypatch, FakeProvider(_script()))
    rid = client.post(f"/api/projects/{name}/reports/generate",
                      json={"sections": [EXECUTIVE_SUMMARY_ID, "fmea_top"]}).json()["report_id"]
    assert _poll(client, name)["status"] == "done"

    provider = _install_provider(monkeypatch, FakeProvider([
        _draft("fmea_top", "Generator g dominates, said shorter.")]))
    r = client.post(f"/api/projects/{name}/reports/{rid}/sections/fmea_top/regenerate",
                    json={"instruction": "shorter"})
    assert r.status_code == 200, r.text[:300]
    assert r.json()["status"] == "running" and r.json()["report_id"] == rid
    body = _poll(client, name)
    assert body["status"] == "done" and body["version"] == 2, body
    assert len(provider.requests) == 1
    doc = client.get(f"/api/projects/{name}/reports/{rid}").json()
    assert doc["version"] == 2
    by_id = {s["section_id"]: s for s in doc["sections"]}
    assert by_id["fmea_top"]["blocks"][0]["md"] == "Generator g dominates, said shorter."
    v1 = client.get(f"/api/projects/{name}/reports/{rid}/versions/1").json()
    assert v1["sections"][0] == doc["sections"][0]  # the summary is untouched

    missing = client.post(f"/api/projects/{name}/reports/{rid}/sections/nope/regenerate",
                          json={})
    assert missing.status_code == 404
    assert missing.json()["detail"]["error_kind"] == "report_section_not_found"
    gone = client.post(f"/api/projects/{name}/reports/ffffffffffffffff/sections/fmea_top/regenerate",
                       json={})
    assert gone.status_code == 404
    assert gone.json()["detail"]["error_kind"] == "report_not_found"


def test_generate_without_any_evidence_is_400_no_evidence(client, api_project, monkeypatch):
    name = api_project("gen-empty")
    _install_provider(monkeypatch, FakeProvider([]))
    # A loaded network already yields an on-demand COPT screen, which IS an
    # adequacy surface; an empty session is one with no write-up at all.
    import routers.report_jobs as jobs
    monkeypatch.setattr(jobs, "_current_study_report", lambda: None)
    r = client.post(f"/api/projects/{name}/reports/generate", json={})
    assert r.status_code == 400, r.text[:300]
    assert r.json()["detail"]["error_kind"] == "no_evidence"
    assert client.get(f"/api/projects/{name}/reports").json() == []
    assert client.get(f"/api/projects/{name}/reports/generate/status").status_code == 204


@pytest.mark.parametrize("kind", ["missing_api_key", "sdk_not_installed"])
def test_no_usable_llm_profile_builds_a_plain_report_from_stored_results(
        client, api_project, session_state, monkeypatch, kind):
    """TE2E-16-PLAIN-1: no key, Generate report still produces a report."""
    name = api_project("gen-nokey")
    _store_eh_report(session_state(client))
    import routers.report_jobs as jobs
    monkeypatch.setattr(jobs, "_provider_for_profile", lambda profile: (None, kind))
    r = client.post(f"/api/projects/{name}/reports/generate", json={})
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body["status"] == "done" and body["mode"] == "plain"
    listed = client.get(f"/api/projects/{name}/reports").json()
    assert [m["report_id"] for m in listed] == [body["report_id"]]
    assert listed[0]["mode"] == "evidence_only"
    # No job was started.
    assert client.get(f"/api/projects/{name}/reports/generate/status").status_code == 204


@pytest.mark.parametrize("body, plain", [({}, True), ({"instruction": "be brief"}, False)])
def test_an_unusable_model_choice_stops_only_a_report_that_needs_the_model(
        client, api_project, session_state, monkeypatch, body, plain):
    from services import llm_config
    name = api_project("gen-unusable")
    _store_eh_report(session_state(client))
    import routers.report_jobs as jobs

    def unusable(profile_id):
        raise llm_config.ActiveProfileUnusableError("made-up reason")

    monkeypatch.setattr(llm_config, "resolve_profile", unusable)
    monkeypatch.setattr(jobs, "_provider_for_profile",
                        lambda profile: pytest.fail("no other model may be used"))
    r = client.post(f"/api/projects/{name}/reports/generate", json=body)
    listed = client.get(f"/api/projects/{name}/reports").json()
    if plain:
        assert r.status_code == 200, r.text[:300]
        assert r.json()["mode"] == "plain" and r.json()["model_problem"].endswith("can't be used: made-up reason")
        assert [m["mode"] for m in listed] == ["evidence_only"]
    else:
        assert r.status_code == 409
        assert r.json()["detail"]["error_kind"] == "active_profile_unusable"
        assert "made-up reason" in r.json()["detail"]["message"]
        assert listed == []


def test_the_plain_report_is_what_post_reports_builds(
        client, api_project, session_state, monkeypatch):
    name = api_project("gen-nokey-same")
    _store_eh_report(session_state(client))
    import routers.report_jobs as jobs
    monkeypatch.setattr(jobs, "_provider_for_profile", lambda profile: (None, "missing_api_key"))
    monkeypatch.setattr(jobs, "start_report_job",
                        lambda **kw: pytest.fail("no job may start without a key"))
    plain = client.post(f"/api/projects/{name}/reports/generate", json={"title": "T"}).json()
    built = client.post(f"/api/projects/{name}/reports", json={"mode": "evidence_only", "title": "T"}).json()
    a = client.get(f"/api/projects/{name}/reports/{plain['report_id']}").json()
    b = client.get(f"/api/projects/{name}/reports/{built['report_id']}").json()
    for d in (a, b):
        for k in ("report_id", "created_at", "updated_at"):
            d.pop(k, None)
    assert a == b


@pytest.mark.parametrize("body", [
    {"instruction": "be brief"}, {"sections": ["executive_summary"]},
    {"language": "de"}, {"summaries": [{"section_id": "executive_summary", "sections": []}]},
])
def test_an_llm_only_input_without_a_key_keeps_the_400(
        client, api_project, session_state, monkeypatch, body):
    name = api_project("gen-nokey-llm-only")
    _store_eh_report(session_state(client))
    import routers.report_jobs as jobs
    monkeypatch.setattr(jobs, "_provider_for_profile", lambda profile: (None, "missing_api_key"))
    r = client.post(f"/api/projects/{name}/reports/generate", json=body)
    assert r.status_code == 400, r.text[:300]
    assert r.json()["detail"]["error_kind"] == "missing_api_key"
    assert client.get(f"/api/projects/{name}/reports").json() == []


def test_the_assistants_strict_call_never_gets_a_plain_report(
        client, api_project, session_state, monkeypatch):
    name = api_project("gen-nokey-strict")
    _store_eh_report(session_state(client))
    import routers.report_jobs as jobs
    monkeypatch.setattr(jobs, "_provider_for_profile", lambda profile: (None, "missing_api_key"))
    monkeypatch.setattr(jobs, "assistant_strict_active", lambda: True)
    r = client.post(f"/api/projects/{name}/reports/generate", json={})
    assert r.status_code == 400 and r.json()["detail"]["error_kind"] == "missing_api_key"


def test_no_usable_llm_profile_and_no_evidence_still_says_no_evidence(
        client, api_project, monkeypatch):
    name = api_project("gen-nokey-empty")
    import routers.report_jobs as jobs
    monkeypatch.setattr(jobs, "_current_study_report", lambda: None)
    monkeypatch.setattr(jobs, "_provider_for_profile", lambda profile: (None, "missing_api_key"))
    r = client.post(f"/api/projects/{name}/reports/generate", json={})
    assert r.status_code == 400
    assert r.json()["detail"]["error_kind"] == "no_evidence"


def test_any_other_provider_failure_stays_a_400(
        client, api_project, session_state, monkeypatch):
    name = api_project("gen-badprov")
    _store_eh_report(session_state(client))
    import routers.report_jobs as jobs
    monkeypatch.setattr(jobs, "_provider_for_profile", lambda profile: (None, "internal_error"))
    r = client.post(f"/api/projects/{name}/reports/generate", json={})
    assert r.status_code == 400, r.text[:300]
    assert r.json()["detail"]["error_kind"] == "internal_error"


@pytest.mark.parametrize("body", [{"sections": ["nope"]}, {"sections": []}])
def test_an_unknown_or_empty_section_list_is_refused(client, api_project, session_state,
                                                     monkeypatch, body):
    name = api_project("gen-sections")
    _store_eh_report(session_state(client))
    _install_provider(monkeypatch, FakeProvider([]))
    r = client.post(f"/api/projects/{name}/reports/generate", json=body)
    assert r.status_code in (404, 422), r.text[:300]
    if r.status_code == 404:
        assert r.json()["detail"]["error_kind"] == "report_section_not_found"


@pytest.mark.parametrize("no_key", [False, True])
def test_generate_is_refused_under_a_foreign_lock(client, api_project, session_state,
                                                  monkeypatch, _auth_db, seeded_identity, no_key):
    import uuid as _uuid
    from datetime import datetime, UTC

    from fastapi.testclient import TestClient

    import main
    from db.models import OrgMembership, User
    from services.auth_service import hash_password
    from tests.conftest import attach_session

    name = api_project("gen-lock")
    _store_eh_report(session_state(client))
    if no_key:
        # No usable profile: the plain fallback must still sit behind the lock.
        import routers.report_jobs as jobs
        monkeypatch.setattr(jobs, "_provider_for_profile", lambda profile: (None, "missing_api_key"))
    else:
        _install_provider(monkeypatch, FakeProvider([]))
    assert client.post(f"/api/projects/{name}/lock").status_code == 200

    _engine, session_local = _auth_db
    with session_local() as db:
        u = User(id=_uuid.uuid4(), email=f"col-{_uuid.uuid4().hex[:6]}@example.com",
                 password_hash=hash_password("irrelevant"), status="active",
                 is_super_admin=False, created_at=datetime.now(tz=UTC))
        db.add(u)
        db.flush()
        db.add(OrgMembership(id=_uuid.uuid4(), user_id=u.id,
                             org_id=seeded_identity["org_id"], role="admin"))
        db.commit()
        uid = u.id
    with TestClient(main.app) as c:
        other = attach_session(c, session_local, uid)
        r = other.post(f"/api/projects/{name}/reports/generate", json={})
        assert r.status_code == 409, r.text[:300]
        assert r.json()["detail"]["error_kind"] == "project_locked"
    # Nothing was stored by the refused call.
    assert client.get(f"/api/projects/{name}/reports").json() == []


def test_variant_report_stores_the_variant_the_section_and_survives_a_regenerate(
        client, api_project, session_state, monkeypatch):
    """Business-case 19 (V4): top_npv n=2 stores the variant on the document and the job
    record, writes the Option ranking section and its table, a regenerate keeps them, and
    a standard report stores no variant key."""
    import routers.studies as studies
    from services.study import option_ranking as OR

    figs = [{"option_id": o, "label": o.upper(), "npv": n, "irr": i, "irr_reason": None}
            for o, n, i in (("a", 10.0, 0.1), ("b", 30.0, 0.2), ("c", None, None))]
    monkeypatch.setattr(
        studies, "ranking_for_study",
        lambda project, sid, db, variant, n: __import__("dataclasses").replace(
            OR.rank(figs, variant, n), study_id=sid))
    monkeypatch.setattr(studies, "report_variants",
                        lambda project, db: {"study_id": "s1", "rankable_npv": 3,
                                             "rankable_irr": 2, "stale": False,
                                             "stale_reasons": []})
    name = api_project("gen-variant")
    _store_eh_report(session_state(client))
    _install_provider(monkeypatch, FakeProvider(_script()))
    r = client.post(f"/api/projects/{name}/reports/generate",
                    json={"sections": [EXECUTIVE_SUMMARY_ID, "fmea_top"],
                          "variant": "top_npv", "n": 2})
    assert r.status_code == 200, r.text[:300]
    rid = r.json()["report_id"]
    body = _poll(client, name)
    assert body["status"] == "done" and body["variant"] == {
        "variant": "top_npv", "n": 2, "study_id": "s1"}, body
    doc = client.get(f"/api/projects/{name}/reports/{rid}").json()
    assert doc["variant"] == {"variant": "top_npv", "n": 2, "study_id": "s1"}
    assert [s["section_id"] for s in doc["sections"]].count("option_ranking") == 1
    table = doc["tables"]["option_ranking"]
    assert [row[1] for row in table["rows"][:2]] == ["B", "A"] and len(table["rows"]) == 3
    assert "Shows all 2 options" in table["caption"] and table["rows"][2][0] == "—"

    _install_provider(monkeypatch, FakeProvider([_draft("fmea_top", "Shorter.")]))
    assert client.post(f"/api/projects/{name}/reports/{rid}/sections/fmea_top/regenerate",
                       json={}).status_code == 200
    assert _poll(client, name)["status"] == "done"
    again = client.get(f"/api/projects/{name}/reports/{rid}").json()
    assert again["version"] == 2 and again["variant"] == doc["variant"]
    assert again["tables"]["option_ranking"] == table

    _install_provider(monkeypatch, FakeProvider(_script()))
    rid2 = client.post(f"/api/projects/{name}/reports/generate",
                       json={"sections": [EXECUTIVE_SUMMARY_ID, "fmea_top"]}).json()["report_id"]
    assert _poll(client, name)["status"] == "done"
    plain = client.get(f"/api/projects/{name}/reports/{rid2}").json()
    assert "variant" not in plain and "option_ranking" not in plain["tables"]


def _ic_dump(party_npv=None, structure="multi_party"):
    return {"sections": {
        "participants": {"payload": {
            "structure": structure, "owner": "site",
            "party_npv": [{"participant": "dso", "npv": 120.0, "reason": None, "basis": "b"},
                          {"participant": "ten", "npv": 80.0, "reason": None, "basis": "b"}]
            if party_npv is None else party_npv,
            "declared_participants": [
                {"id": "dso", "name": "Grid Co", "role": "network_operator", "currency": "EUR"},
                {"id": "ten", "name": "Tenant Ltd", "role": "tenant", "currency": "EUR"}],
            "operating_cash_by_counterparty": {"dso": [-5.0, -6.0], "ten": [-1.0, -2.0]},
            "counterparties_not_established": []}},
        "project": {"payload": {"years": [2030, 2031], "currency": "EUR"}}}}


def _per_participant_setup(monkeypatch, dump):
    import routers.report_jobs as rj
    import routers.results as results

    monkeypatch.setattr(rj, "_stored_ic_report", lambda: dump)
    monkeypatch.setattr(rj, "_declared_now", lambda: {"dso": "Grid Co", "ten": "Tenant Ltd", "newco": "Newco Ltd"})
    monkeypatch.setattr(results, "_bc_ic_check", lambda: ("a", "c"))
    monkeypatch.setattr(results, "_bc_ic_current", lambda: None)


def test_per_participant_report_stores_the_participant_and_two_parties_are_two_reports(
        client, api_project, session_state, monkeypatch):
    """19b P5: the variant meta carries the participant, a regenerate keeps it, and two POSTs
    with different participants on one case are two reports with their own tables."""
    _per_participant_setup(monkeypatch, _ic_dump())
    name = api_project("gen-participant")
    _store_eh_report(session_state(client))
    docs = {}
    for who, first_cash in (("dso", "5"), ("ten", "1")):
        _install_provider(monkeypatch, FakeProvider(_script()))
        r = client.post(f"/api/projects/{name}/reports/generate",
                        json={"sections": [EXECUTIVE_SUMMARY_ID, "fmea_top"],
                              "variant": "per_participant", "participant": who})
        assert r.status_code == 200, r.text[:300]
        rid = r.json()["report_id"]
        assert _poll(client, name)["variant"]["participant"] == who
        docs[who] = (rid, client.get(f"/api/projects/{name}/reports/{rid}").json())
    assert docs["dso"][0] != docs["ten"][0]
    for who, (rid, doc) in docs.items():
        assert doc["variant"] == {"variant": "per_participant", "n": None, "study_id": None,
                                  "participant": who}
        assert [s["section_id"] for s in doc["sections"]].count("participant_view") == 1
    assert docs["dso"][1]["tables"]["participant_view"]["rows"][0][1] != \
        docs["ten"][1]["tables"]["participant_view"]["rows"][0][1]
    _install_provider(monkeypatch, FakeProvider([_draft("fmea_top", "Shorter.")]))
    rid = docs["ten"][0]
    assert client.post(f"/api/projects/{name}/reports/{rid}/sections/fmea_top/regenerate",
                       json={}).status_code == 200
    assert _poll(client, name)["status"] == "done"
    again = client.get(f"/api/projects/{name}/reports/{rid}").json()
    assert again["variant"] == docs["ten"][1]["variant"]
    assert again["tables"]["participant_view"] == docs["ten"][1]["tables"]["participant_view"]


@pytest.mark.parametrize("body,status,words", [
    ({"variant": "per_participant"}, 422, "Choose which participant"),
    ({"variant": "per_participant", "participant": "dso", "n": 2}, 422, "n goes with"),
    ({"variant": "per_participant", "participant": "dso", "study_id": "s1"}, 422, "study_id"),
    ({"variant": "top_npv", "participant": "dso"}, 422, "participant goes with"),
    ({"participant": "dso"}, 422, "go with a report variant"),
    ({"variant": "per_participant", "participant": "site"}, 422, "project NPV"),
    ({"variant": "per_participant", "participant": "ghost"}, 422, "No participant “ghost”"),
    ({"variant": "per_participant", "participant": "newco"}, 422, "Run the investment case again"),
])
def test_per_participant_refusals(client, api_project, session_state, monkeypatch, body, status, words):
    _per_participant_setup(monkeypatch, _ic_dump())
    name = api_project("gen-participant-refused")
    _store_eh_report(session_state(client))
    r = client.post(f"/api/projects/{name}/reports/generate", json=body)
    assert r.status_code == status and words in str(r.json()), r.text[:300]
    assert r.json()["detail"]["error_kind"] == "report_variant_invalid"


def test_per_participant_single_owner_and_stale_and_the_variants_list(
        client, api_project, session_state, monkeypatch):
    from fastapi import HTTPException

    import routers.results as results

    name = api_project("gen-participant-single")
    _store_eh_report(session_state(client))
    _per_participant_setup(monkeypatch, _ic_dump([], "single_owner"))
    r = client.post(f"/api/projects/{name}/reports/generate",
                    json={"variant": "per_participant", "participant": "dso"})
    assert r.status_code == 422 and "single owner" in str(r.json())
    assert client.get(f"/api/projects/{name}/report-variants").json()["participants"] == []
    _per_participant_setup(monkeypatch, _ic_dump())
    assert client.get(f"/api/projects/{name}/report-variants").json()["participants"] == [
        {"id": "dso", "name": "Grid Co", "role": "network_operator"},
        {"id": "ten", "name": "Tenant Ltd", "role": "tenant"}]

    def stale():
        raise HTTPException(409, {"code": "investment_case_missing", "reason": "stale"})
    monkeypatch.setattr(results, "_bc_ic_check", stale)
    monkeypatch.setattr(results, "_bc_ic_current", lambda: "investment_case_out_of_date")
    assert client.get(f"/api/projects/{name}/report-variants").json()["participants"] == []
    r = client.post(f"/api/projects/{name}/reports/generate",
                    json={"variant": "per_participant", "participant": "dso"})
    assert r.status_code == 409
