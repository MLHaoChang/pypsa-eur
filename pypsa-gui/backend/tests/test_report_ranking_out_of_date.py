"""Coherence 26: a report says how the study's failure-mode ranking stood
against the project when its evidence was read. The evidence hash never moves."""

from __future__ import annotations

import io

import pytest
from docx import Document
from services.reports.assemble import evidence_only_document
from services.reports.docx_writer import render_reference_design_docx
from services.reports.evidence import Evidence, collect_evidence, evidence_hash
from services.study_state import (
    LINK_SWEEP_RULE_CHANGED,
    LINK_SWEEP_RULE_CHANGED_REST_UNKNOWN,
)

EDIT = "The network was edited since this study, so these rows are out of date."
RULE = (
    "The app's link-outage check has changed since this study, "
    "so these rows are out of date."
)
UNKNOWN = (
    "It is not known whether the network changed since this study, "
    "so these rows may be out of date."
)
STATES = [
    pytest.param({"edited_since_study": False}, "", id="current"),
    pytest.param({"edited_since_study": True}, EDIT, id="edit"),
    pytest.param(
        {
            "edited_since_study": True,
            "edited_since_study_cause": LINK_SWEEP_RULE_CHANGED,
        },
        RULE,
        id="check",
    ),
    pytest.param(
        {
            "edited_since_study": True,
            "edited_since_study_cause": LINK_SWEEP_RULE_CHANGED_REST_UNKNOWN,
        },
        f"{RULE} Whether the network changed as well is not known.",
        id="check, rest unknown",
    ),
    pytest.param({"edited_since_study": None}, UNKNOWN, id="unknown"),
]
#: The report alone, as a caller without the study's record holds it.
REPORT = {
    "sections": {
        "fmea_top": {
            "status": "ok",
            "payload": {
                "top": [
                    {
                        "rank": 1,
                        "mode_id": "link:tie:forced_outage",
                        "component_class": "Link",
                        "name": "tie",
                        "failure_class": "B",
                        "occurrence_per_year": 1.0,
                        "severity_eur": 10.0,
                        "criticality_eur_per_year": 10.0,
                        "delta_eue_mwh": 0.5,
                        "criticality_basis": "per_year",
                        "engine": "lp",
                        "fidelity": "lp_proxy",
                    }
                ],
                "classes_included": ["B"],
            },
        }
    }
}
#: ``evidence_hash`` of ``REPORT`` before this change.
HASH_BEFORE = "564df75ef6cd08879906229d22ac27c4b750d434816d658d26bbe6575e79e142"
PNG = {"fmea_pareto": b"png"}


def _evidence(**keys):
    return collect_evidence(
        study_report=None, eh_report={**REPORT, **keys}, worksheet=None
    )


def _captions(evidence):
    doc = evidence_only_document(
        evidence, title="t", report_id="0123456789abcdef", figure_pngs=PNG
    )
    figure = next(
        b
        for s in doc.sections
        if s.section_id == "fmea_top"
        for b in s.blocks
        if b.type == "figure_ref"
    )
    assert figure.caption == doc.figures["fmea_pareto"].caption
    return doc.tables["fmea_top"].caption, figure.caption


def _said(words, captions):
    """Each caption leads with ``words``, or holds none of the sentences."""
    for caption in captions:
        if words:
            assert caption.startswith(f"{words} "), caption
        rest = caption[len(words) :]
        assert "since this study" not in rest and "not known" not in rest, caption


@pytest.mark.parametrize(("keys", "words"), STATES)
def test_the_table_and_the_picture_say_it_and_the_hash_stays(keys, words):
    evidence = _evidence(**keys)
    _said(words, _captions(evidence))
    assert evidence_hash(evidence) == HASH_BEFORE


def test_evidence_that_never_recorded_it_reads_unknown():
    _said(UNKNOWN, _captions(_evidence()))
    stored = _evidence(edited_since_study=False).model_dump()
    _said(UNKNOWN, _captions(Evidence.model_validate(stored)))


@pytest.mark.parametrize(
    "report",
    [
        {},
        {"sections": {"fmea_top": {"status": "ok", "payload": {"top": []}}}},
    ],
)
def test_no_ranking_no_sentence(report):
    evidence = collect_evidence(study_report=None, eh_report=report, worksheet=None)
    doc = evidence_only_document(
        evidence, title="t", report_id="0123456789abcdef", figure_pngs={}
    )
    assert "since this study" not in doc.model_dump_json()


def _word_text(data):
    doc = Document(io.BytesIO(data))
    return "\n".join(p.text for p in doc.paragraphs)


@pytest.fixture
def project(client, api_project, session_state, monkeypatch):
    """An open project with a stored study report; ``project(keys)`` sets how it stands."""
    from routers import results
    from tests.test_report_routes import _store_eh_report

    name = api_project("rep-freshness")
    _store_eh_report(session_state(client))

    def stands(keys):
        monkeypatch.setattr(results, "get_eh_study", lambda: dict(keys))
        return name

    return stands


@pytest.mark.parametrize(("keys", "words"), STATES)
def test_the_post_and_the_word_file_say_it(client, project, keys, words):
    name = project(keys)
    made = client.post(f"/api/projects/{name}/reports", json={"mode": "evidence_only"})
    assert made.status_code == 200, made.text[:300]
    doc = made.json()["document"]
    _said(
        words,
        [
            doc["tables"]["fmea_top"]["caption"],
            doc["figures"]["fmea_pareto"]["caption"],
        ],
    )
    word = client.post(
        f"/api/projects/{name}/reports/{made.json()['report_id']}/export",
        json={},
    )
    assert word.status_code == 200, word.text[:300]
    file = client.get(f"/api/projects/{name}/uploads/{word.json()['file_id']}/blob")
    text = _word_text(file.content)
    assert text.count(words or "since this study") == (2 if words else 0)


@pytest.mark.parametrize(("keys", "words"), STATES)
def test_a_report_job_reads_it_too(
    session_state, monkeypatch, tmp_path, client, project, keys, words
):
    import types

    from routers import report_jobs, reports
    from services.adequacy.eh_report import eh_reference_design_http_payload

    project(keys)
    body, _status = eh_reference_design_http_payload(session_state(client), dict(keys))
    monkeypatch.setattr(report_jobs, "_current_eh_report", lambda: body)
    monkeypatch.setattr(report_jobs, "_current_study_report", lambda: None)
    monkeypatch.setattr(report_jobs, "_current_chapter_sources", lambda _p: {})
    monkeypatch.setattr(reports, "_render_figures", lambda *_a, **_k: {})
    evidence, _figures = report_jobs._evidence_for(
        types.SimpleNamespace(name="p", directory=tmp_path)
    )
    _said(words, _captions(evidence))


def test_the_reference_design_file_says_it_from_the_report_alone():
    figures = {"fmea_top": _png()}
    text = _word_text(render_reference_design_docx(dict(REPORT), figures=figures))
    assert text.count(UNKNOWN) == 2
    current = {**REPORT, "edited_since_study": False}
    text = _word_text(render_reference_design_docx(current, figures=figures))
    assert "since this study" not in text


def _png():
    from services.reports.evidence import fmea_top_modes
    from services.reports.figures import fmea_pareto_png

    return fmea_pareto_png(fmea_top_modes(REPORT["sections"]["fmea_top"]["payload"]))
