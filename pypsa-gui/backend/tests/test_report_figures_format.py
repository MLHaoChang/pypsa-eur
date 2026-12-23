# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A new report records the source of its figures (`ReportDocument.figures_format`)."""

# ruff: noqa: F811 -- shared public harness fixtures
from __future__ import annotations

import contextvars
import io
import json
import uuid
import zipfile

import pypsa
import pytest

from models.report import FIGURES_FORMAT, ReportDocument
from routers import report_jobs, reports
from services import chat_tools as T
from services.finance.case import FinanceRefused
from services.finance.investment_case_runner import case_source_unrecorded, staleness
from services.llm_fake import FakeProvider
from services.project_context import ProjectContext
from services.pypsa_service import PyPSAService
from services.reports import assemble, evidence as E, store
from services.reports.docx_writer import DOCX_MIME
from tests.test_chat_report_tools import (  # noqa: F401
    PROJECT,
    _install_provider,
    _poll,
    _script,
    _store_eh_report,
    project,
)
from tests.test_chat_tools_investment_case import _report
from tests.test_investment_case_runner import _run
from tests.test_lc06_d21_reports import SECTIONS, _generated
from tests.test_report_job_http import _ic_dump, _per_participant_setup
from tests.test_workflow_tools import helpers_state  # noqa: F401

ROUTE = f"/api/projects/{PROJECT}/reports"
MARK = {"figures_format": FIGURES_FORMAT}


def _evidence(**kw):
    return E.collect_evidence(study_report=None, eh_report=None, worksheet=None, **kw)


def _created(client) -> str:
    r = client.post(ROUTE, json={"title": "R"})
    assert r.status_code == 200, r.text
    return r.json()["report_id"]


def _without_mark(directory, report_id) -> None:
    """Make the stored version 1 a report written before the field existed."""
    path = store.report_dir(directory, report_id) / "v1.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw.pop("figures_format") == FIGURES_FORMAT
    path.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")


def _stored(directory, report_id) -> tuple[int, int | None]:
    """The latest version and its mark; an absent mark is absent from the file too."""
    doc = store.load_report(directory, report_id)
    path = store.report_dir(directory, report_id) / f"v{doc.version}.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw.get("figures_format") == doc.figures_format
    assert ("figures_format" in raw) is (doc.figures_format is not None)
    return doc.version, doc.figures_format


# ── every writer of new figures sets it ───────────────────────────────────


def test_a_created_report_has_it(project, client):
    assert _stored(project, _created(client)) == (1, 1)


def test_the_assistants_report_has_it(project, client, monkeypatch):
    assert _stored(project, _generated(monkeypatch)) == (1, 1)


def test_a_report_generated_without_an_assistant_has_it(project, client, monkeypatch):
    monkeypatch.setattr(
        report_jobs, "_provider_for_profile", lambda _p: (None, "missing_api_key")
    )
    _store_eh_report()
    r = client.post(f"{ROUTE}/generate", json={})
    assert r.status_code == 200 and r.json()["mode"] == "plain", r.text
    assert _stored(project, r.json()["report_id"]) == (1, 1)


STUDY = {"run_source": "study:5.0"}


def _with(provenance):
    """A stored investment case whose provenance is ``provenance``."""

    def mutate(rep):
        rep["sections"]["project"]["payload"]["provenance"] = provenance

    return _report(mutate=mutate)


CASES = [
    pytest.param({"inputs": STUDY}, None, id="study case saved before"),
    pytest.param({"inputs": STUDY, **MARK}, 1, id="new study case"),
    pytest.param({"inputs": {"dispatch": "d"}}, 1, id="live case"),
    pytest.param({"inputs": STUDY, "figures_format": True}, None, id="bad mark"),
    pytest.param({"inputs": STUDY, "figures_format": 2}, None, id="unknown mark"),
    pytest.param({"inputs": ["run_source"]}, None, id="bad inputs"),
    pytest.param({"inputs": ["dispatch"]}, None, id="inputs not a map"),
    pytest.param({"inputs": {}}, None, id="no inputs"),
    pytest.param({"inputs": None}, None, id="null inputs"),
    pytest.param({}, None, id="no provenance"),
    pytest.param(None, None, id="null provenance"),
    pytest.param(3, None, id="provenance not a map"),
    pytest.param({"inputs": None, **MARK}, 1, id="mark without inputs"),
]
NO_CASE = object()


@pytest.mark.parametrize(
    ("provenance", "mark"), [pytest.param(NO_CASE, 1, id="no case"), *CASES]
)
def test_a_report_on_a_study_case_saved_before_has_none(
    project, client, session_state, provenance, mark
):
    """The investment chapter comes from the stored case, so it is not read anew."""
    case = None if provenance is NO_CASE else _with(provenance)
    session_state(client)["investment_case_report"] = case
    assert _stored(project, _created(client)) == (1, mark)


@pytest.mark.parametrize(("provenance", "mark"), CASES[:3])
def test_a_participants_report_follows_its_stored_case_too(
    project, client, session_state, monkeypatch, provenance, mark
):
    session_state(client)["investment_case_report"] = _with(provenance)
    _per_participant_setup(monkeypatch, _ic_dump())
    _store_eh_report()
    _install_provider(monkeypatch, FakeProvider(_script()))
    body = {"sections": SECTIONS, "variant": "per_participant", "participant": "dso"}
    r = client.post(f"{ROUTE}/generate", json=body)
    assert r.status_code == 200, r.text
    assert _poll()["status"] == "done"
    assert _stored(project, r.json()["report_id"]) == (1, mark)


@pytest.mark.parametrize(
    "bad", [None, "x", {"sections": 3}, {"sections": {"project": 3}}]
)
def test_a_case_that_cannot_be_read_counts_as_saved_before(bad):
    assert case_source_unrecorded(bad) is True


@pytest.mark.parametrize("bad", ["x", {"sections": 3}, {"sections": {"project": 3}}])
def test_reports_answer_beside_a_case_that_cannot_be_read(
    project, client, session_state, monkeypatch, bad
):
    session_state(client)["investment_case_report"] = bad
    report_id = _created(client)
    assert _stored(project, report_id) == (1, None)
    sections = store.load_report(project, report_id).sections
    chapter = next(s for s in sections if s.section_id == "investment_case")
    assert chapter.status != "ok"
    assert client.get(f"{ROUTE}/evidence_hash").status_code == 200
    _store_eh_report()
    _install_provider(monkeypatch, FakeProvider(_script()))
    r = client.post(f"{ROUTE}/generate", json={"sections": SECTIONS})
    assert r.status_code == 200, r.text
    assert _poll()["status"] == "done"
    assert _stored(project, r.json()["report_id"]) == (1, None)
    monkeypatch.setattr("routers.results._bc_ic_check", lambda: ("a", "b"))
    body = {"sections": SECTIONS, "variant": "per_participant", "participant": "dso"}
    r = client.post(f"{ROUTE}/generate", json=body)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error_kind"].startswith("report_")


@pytest.mark.parametrize(("marked", "mark"), [(False, None), (True, 1)])
@pytest.mark.parametrize("source", ["live", "study:5.0"])
def test_a_refused_case_counts_only_with_its_own_mark(
    project, client, session_state, source, marked, mark
):
    """A refusal names assets of the network it was run on, and records no inputs."""

    def refuses():
        raise FinanceRefused("template_not_annual", "asset:2030")

    record, case = _run(refuses, source=source)
    assert record["status"] == "refused"
    payload = case["sections"]["project"]["payload"]
    assert payload["refusal"]["detail"] == "asset:2030"
    assert payload["provenance"] == MARK
    if not marked:
        del payload["provenance"]
    session_state(client)["investment_case_report"] = case
    assert _stored(project, _created(client)) == (1, mark)


def test_the_mark_leaves_the_cases_staleness_alone():
    current = ("a" * 16, STUDY)
    old, new = _with({"inputs": STUDY}), _with({"inputs": STUDY, **MARK})
    assert staleness(old, current) == staleness(new, current)
    assert staleness(new, current)["stale"] is False


# ── a project switch while the figures are read ───────────────────────────


@pytest.mark.parametrize("path", ["create", "generate"])
def test_a_switch_while_the_figures_are_read_stores_no_report(
    project, client, monkeypatch, path
):
    def switched(*_a, **_k):
        PyPSAService._publish_active(
            ProjectContext(network=pypsa.Network(), project_uuid=uuid.uuid4())
        )
        return {}

    monkeypatch.setattr(reports, "_render_figures", switched)
    monkeypatch.setattr(report_jobs, "_render_figures", switched)
    _install_provider(monkeypatch, FakeProvider(_script()))
    if path == "generate":
        _store_eh_report()  # there must be something to report on
        r = client.post(f"{ROUTE}/generate", json={"sections": SECTIONS})
    else:
        r = client.post(ROUTE, json={"title": "R"})
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error_kind"] == "project_not_open"
    assert not list(project.rglob("v1.json"))


def test_a_switch_elsewhere_and_back_does_not_reach_the_figures_being_read(project):
    """A chat turn shares one binding between its tools; the view being read does not follow it."""
    _store_eh_report()
    ctx = PyPSAService.get_active_context()
    cell = PyPSAService.bind_turn_cell()
    other = ProjectContext(network=pypsa.Network(), project_uuid=uuid.uuid4())
    tool = contextvars.copy_context()  # another tool of the same turn
    try:
        with reports.open_project_view(T._report_project()):
            before = reports._current_eh_report()
            tool.run(PyPSAService._set_scoped, other)
            assert tool.run(PyPSAService.get_active_context) is other
            assert tool.run(reports._current_eh_report) is None
            assert PyPSAService.get_active_context() is ctx
            assert before and reports._current_eh_report() == before
            tool.run(PyPSAService._set_scoped, ctx)
            assert tool.run(reports._current_eh_report) == before
            assert PyPSAService.get_active_context() is ctx
        assert PyPSAService.get_active_context() is ctx
    finally:
        PyPSAService._turn_cell.reset(cell)


# ── a report without it never gains it ────────────────────────────────────


def _regenerate(client, monkeypatch, directory, report_id):
    _install_provider(monkeypatch, FakeProvider(_script()))
    r = client.post(
        f"{ROUTE}/{report_id}/sections/{SECTIONS[0]}/regenerate",
        json={"instruction": "shorter", **MARK},
    )
    assert r.status_code == 200, r.text
    assert _poll()["status"] == "done"


def _comment_revision(client, monkeypatch, directory, report_id):
    doc = store.load_report(directory, report_id)
    section, index, block = next(
        (s, i, b)
        for s in doc.sections
        for i, b in enumerate(s.blocks)
        if b.type == "paragraph"
    )
    anchor = {"section_id": section.section_id, "block_index": index}
    comments = f"{ROUTE}/{report_id}/comments"
    r = client.post(comments, json={"text": "clearer", "anchor": anchor})
    assert r.status_code == 200, r.text
    address = f"{comments}/{r.json()['comment_id']}/address"
    body = {
        "base_digest": client.get(comments).json()["digest"],
        "edit": {"kind": "paragraph_text", "md": f"{block.md} Read it with care."},
    }
    assert client.post(address, json={**body, **MARK}).status_code == 422
    r = client.post(address, json={**body, "edit": {**body["edit"], **MARK}})
    assert r.status_code == 422
    r = client.post(address, json=body)
    assert r.status_code == 200, r.text


def _exported(client, report_id) -> bytes:
    r = client.post(f"{ROUTE}/{report_id}/export", json={})
    assert r.status_code == 200, r.text
    blob = client.get(f"/api/projects/{PROJECT}/uploads/{r.json()['file_id']}/blob")
    assert blob.status_code == 200, blob.text
    return blob.content


def _upload(client, content: bytes, kind: str) -> str:
    r = client.post(
        f"/api/projects/{PROJECT}/uploads",
        params={"kind": kind},
        files={"file": ("r.docx", content, DOCX_MIME)},
    )
    assert r.status_code == 200, r.text
    return r.json()["file_id"]


def _word_round_trip(client, monkeypatch, directory, report_id):
    file_id = _upload(client, _exported(client, report_id), "report_roundtrip")
    r = client.post(f"{ROUTE}/{report_id}/roundtrip", json={"file_id": file_id, **MARK})
    assert r.status_code == 200, r.text


def _template_change(client, monkeypatch, directory, report_id):
    file_id = _upload(client, _exported(client, report_id), "report_template")
    r = client.post(f"{ROUTE}/{report_id}/template", json={"file_id": file_id, **MARK})
    assert r.status_code == 200, r.text


def _template_removed(client, monkeypatch, directory, report_id):
    doc = store.load_report(directory, report_id)
    store.save_version(directory, doc.model_copy(update={"template_file_id": "t"}))
    r = client.post(f"{ROUTE}/{report_id}/template", json={"file_id": None, **MARK})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("marked", [False, True])
def test_removing_the_template_keeps_what_the_base_has(project, client, marked):
    report_id = _created(client)
    if not marked:
        _without_mark(project, report_id)
    _template_removed(client, None, project, report_id)
    assert _stored(project, report_id) == (3, 1 if marked else None)


@pytest.mark.parametrize("marked", [False, True])
def test_a_project_saved_as_another_keeps_what_the_report_had(
    project, client, project_storage_dir, marked
):
    report_id = _created(client)
    if not marked:
        _without_mark(project, report_id)
    r = client.post("/api/projects/saved_as", params={"rebind": True})
    assert r.status_code == 200, r.text
    copied = project_storage_dir("saved_as")
    assert _stored(copied, report_id) == (1, 1 if marked else None)


@pytest.mark.parametrize(
    "change", [_regenerate, _comment_revision, _word_round_trip, _template_change]
)
@pytest.mark.parametrize("marked", [False, True])
def test_a_new_version_keeps_what_its_base_has(
    project, client, monkeypatch, change, marked
):
    report_id = _generated(monkeypatch)
    if not marked:
        _without_mark(project, report_id)
    change(client, monkeypatch, project, report_id)
    assert _stored(project, report_id) == (2, 1 if marked else None)


@pytest.mark.parametrize("marked", [False, True])
def test_a_restored_project_state_keeps_what_the_report_had(project, client, marked):
    report_id = _created(client)
    if not marked:
        _without_mark(project, report_id)
    snapshots = f"/api/projects/{PROJECT}/snapshots"
    r = client.post(snapshots, json={"label": "before"})
    assert r.status_code in (200, 201), r.text
    later = _created(client)
    restored = client.post(f"{snapshots}/{r.json()['id']}/restore")
    assert restored.status_code == 200, restored.text
    assert not store.report_dir(project, later).exists()
    assert _stored(project, report_id) == (1, 1 if marked else None)


@pytest.mark.parametrize("marked", [False, True])
def test_an_imported_copy_keeps_what_the_report_had(
    project, client, project_storage_dir, marked
):
    report_id = _created(client)
    if not marked:
        _without_mark(project, report_id)
    bundle = client.get(f"/api/projects/{PROJECT}/bundle").content
    r = client.post(
        "/api/projects/import_bundle",
        params={"name": "copied"},
        files={"file": ("p.pypsaproj.zip", bundle)},
    )
    assert r.status_code == 200, r.text
    copied = project_storage_dir("copied")
    assert _stored(copied, report_id) == (1, 1 if marked else None)


def test_a_report_without_it_is_byte_equal_and_still_current(project, client):
    report_id = _created(client)
    _without_mark(project, report_id)
    path = store.report_dir(project, report_id) / "v1.json"
    old = store.load_report(project, report_id)
    store._write_version(path.parent, old.model_copy(update={"version": 9}))
    before, again = path.read_bytes(), path.with_name("v9.json").read_bytes()
    assert again.replace(b'"version": 9', b'"version": 1', 1) == before
    assert b"figures_format" not in again
    path.with_name("v9.json").unlink()
    now = client.get(f"{ROUTE}/evidence_hash").json()["evidence_hash"]
    assert old.evidence_hash == now
    assert client.post(f"{ROUTE}/{report_id}/export", json={}).status_code == 200


# ── the value itself ──────────────────────────────────────────────────────


def test_it_is_not_part_of_the_evidence_hash():
    plain, marked = _evidence(), _evidence(figures_format=FIGURES_FORMAT)
    assert marked.figures_format == FIGURES_FORMAT == 1
    assert E.evidence_hash(plain) == E.evidence_hash(marked)
    assert plain.model_dump() == marked.model_dump()


@pytest.mark.parametrize("bad", [0, 2, -1, 1.0, "1", "", True, None, {"a": 1}, [1]])
def test_an_unknown_or_malformed_value_reads_as_absent(bad):
    doc = assemble.evidence_only_document(
        _evidence(figures_format=FIGURES_FORMAT),
        title="R",
        report_id=store.new_report_id(),
        figure_pngs={},
    )
    assert doc.figures_format == FIGURES_FORMAT
    raw = {**doc.model_dump(mode="json"), "figures_format": bad}
    assert ReportDocument.model_validate(raw).figures_format is None


def test_no_export_and_no_chat_read_names_it(project, client):
    report_id = _created(client)
    with zipfile.ZipFile(io.BytesIO(_exported(client, report_id))) as docx:
        content = b"".join(docx.read(name) for name in docx.namelist())
    assert len(content) > 1000 and b"figures_format" not in content
    assert "figures_format" not in json.dumps(T.get_report(report_id), default=str)
