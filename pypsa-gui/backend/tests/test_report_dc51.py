"""DC chain 51: the RAM-basis appendix, the findings-and-recommendations chapter and the deliverable-safe
check (no source code, script or detailed formulation reaches the PDF)."""

from __future__ import annotations

import json

import pytest

from models.report import Callout, Section
from services.reports import (
    assemble,
    chapters as C,
    deliverable_check as D,
    evidence as E,
    number_audit,
)
from tests.test_report_ram import CURRENT as RAM_CURRENT
from tests.test_report_study_chapters import _chain
from tests.test_report_study_inputs_load import VIEW

ROWS = [
    {
        "stage": "ram",
        "label": "Transformer failure rate",
        "shown": "high",
        "provenance": "library",
        "source": "public reliability table",
        "moves_result": True,
    },
    {
        "stage": "ram",
        "label": "Repair time",
        "shown": "assumed value",
        "provenance": "assumed",
        "source": "template ledger",
        "moves_result": True,
    },
    {
        "stage": "load",
        "label": "Peak load",
        "shown": "x",
        "provenance": "user",
        "source": "entered",
    },
]


def _ev(**kw):
    kw.setdefault("study_chain", _chain())
    return E.collect_evidence(study_report=None, eh_report=None, worksheet=None, **kw)


def _doc(ev):
    return assemble.evidence_only_document(
        ev, title="Template report", report_id="r", figure_pngs={}
    )


def _sec(doc, sid):
    return next(s for s in doc.sections if s.section_id == sid)


def _text(doc, sid):
    s = _sec(doc, sid)
    return "\n".join(b.text for b in s.blocks if isinstance(b, Callout))


def test_the_appendix_lists_every_ram_input_with_its_source_and_no_other_stage():
    ev = _ev(study_assumptions={"rows": ROWS})
    t = ev.tables[C.STUDY_RAM_BASIS]
    assert [r[0] for r in t.rows] == ["Transformer failure rate", "Repair time"]
    assert [r[3] for r in t.rows] == ["public reliability table", "template ledger"]
    text = _text(_doc(ev), C.STUDY_RAM_BASIS)
    for head in ("Method", "Workflow", "Interfaces", "Assumptions"):
        assert f"{head}: " in text


def test_the_appendix_says_not_established_when_the_assumptions_cannot_be_read_and_is_absent_when_not_passed():
    ev = _ev(study_assumptions={})
    assert ev.sections[C.STUDY_RAM_BASIS].status == "not_established"
    assert C.STUDY_RAM_BASIS not in _ev().sections
    ev = _ev(study_assumptions={"rows": [ROWS[2]]})
    assert "no reliability input row" in _text(_doc(ev), C.STUDY_RAM_BASIS)


def test_the_new_chapters_leave_the_evidence_hash_alone():
    base = E.evidence_hash(_ev(study_chain=None))
    assert E.evidence_hash(_ev(study_assumptions={"rows": ROWS})) == base
    assert E.evidence_hash(_ev()) == base


def test_actions_are_ranked_failed_then_out_of_date_then_not_run():
    chain = _chain()
    for st, status in zip(chain["stages"][:3], ("not_run", "failed", "out_of_date")):
        st["status"] = status
    ev = _ev(study_chain=chain)
    acts = ev.sections[C.STUDY_RECOMMENDATIONS].payload["actions"]
    words = [a.split(" ")[0] for a in acts[:3]]
    assert words[0] == "Fix" and words[1] == "Re-run" and words[2] == "Run"
    assert ev.tables[C.STUDY_RECOMMENDATIONS].rows[0][0] == "1"


def test_recommendations_without_a_chain_are_not_established():
    ev = _ev(study_chain={"stages": [], "problems": [], "started": False})
    assert ev.sections[C.STUDY_RECOMMENDATIONS].status == "not_established"


def test_every_number_in_the_recommendations_passes_the_number_audit():
    ev = _ev(study_assumptions={"rows": ROWS}, ram=RAM_CURRENT, dc_load=VIEW)
    rec = ev.sections[C.STUDY_RECOMMENDATIONS].payload
    lines = (
        rec["findings"]
        + rec["actions"]
        + rec["open_items"]
        + C.study_recommendations_disclosures(rec)
    )
    others = E.flatten_numbers(ev)
    assert number_audit.audit(lines, others).unverified == []


def test_a_line_with_an_unaudited_number_is_left_out_and_a_verified_one_stays():
    stages = {
        "stages": [
            {
                "stage": "ram",
                "label": "Reliability (RAM)",
                "status": "failed",
                "freshness": None,
                "ran_at": None,
                "note": "ran 7777 times",
                "assumed": [],
            },
            {
                "stage": "load",
                "label": "Load",
                "status": "failed",
                "freshness": None,
                "ran_at": None,
                "note": "ran 42 times",
                "assumed": [],
            },
        ],
        "started": True,
        "problems": [],
    }
    limits = C.study_limitations_payload(stages)
    facts = [E.NumberFact(path="/x", value=42, unit=None)]
    out = C.study_recommendations_payload(stages, limits, [], facts)
    joined = " ".join(out["findings"] + out["open_items"])
    assert "42" in joined and "7777" not in joined and out["left_out"] >= 1
    assert "could not verify" in " ".join(C.study_recommendations_disclosures(out))


def test_the_template_reports_pass_the_deliverable_check_except_the_concentrator_formula():
    import project_templates.eh_templates as T

    assert T.TEMPLATE_META
    found = {}
    for tid, meta in T.TEMPLATE_META.items():
        ev = _ev(
            study_assumptions={"rows": ROWS},
            ram=RAM_CURRENT,
            dc_load=VIEW,
            template_ledger=meta,
        )
        found[tid] = [(f.section_id, f.kind) for f in D.check(_doc(ev))]
    # The concentrator template's ledger prints a comminution formula (a different domain from the
    # datacenter study chain); the check flags it by design. Every other template passes.
    assert {t: f for t, f in found.items() if f} == {
        "eh_concentrator_staged": [("template_ledger", "a formula")]
    }
    assert any(t.startswith("eh_datacenter") for t in found)


@pytest.mark.parametrize(
    "text,kind",
    [
        ("Run it:\n```python\nx = 1\n```", "a code block"),
        ("def solve(x):\n    return x", "source code"),
        ("import numpy as np", "source code"),
        ("rate = compute_rate(grid)", "source code"),
        ("A = MTBF / (MTBF + MTTR)", "a formula"),
        ("The result is $\\frac{a}{b}$ overall", "a formula"),
        ("total ∑ losses", "a formula"),
        ("$ pip install thing", "a script line"),
    ],
)
def test_a_seeded_code_block_or_formula_fails_naming_the_section(text, kind):
    doc = _doc(_ev())
    doc.sections.append(
        Section(
            section_id="seeded",
            heading="Seeded chapter",
            source="code",
            status="ok",
            blocks=[Callout(kind="disclosure", text=text)],
        )
    )
    found = D.check(doc)
    assert [(f.section_id, f.kind) for f in found] == [("seeded", kind)]
    assert "Seeded chapter" in D.refusal_text(found)


def test_a_seeded_table_cell_fails_too():
    from models.report import Table, TableRef

    doc = _doc(_ev())
    doc.tables["seed"] = Table(table_id="seed", columns=["a"], rows=[["x = y * z + 2"]])
    doc.sections.append(
        Section(
            section_id="seeded",
            heading="Seeded",
            source="code",
            status="ok",
            blocks=[TableRef(table_id="seed")],
        )
    )
    assert [f.section_id for f in D.check(doc)] == ["seeded"]


def test_the_pdf_export_refuses_a_seeded_report_naming_the_section(
    client, api_project, session_state, project_storage_dir, monkeypatch
):
    from services.reports import pdf, store
    from tests.test_report_roundtrip_routes import _fake_soffice, _report

    name = api_project("dc51-pdf")
    rid = _report(client, name, session_state)
    monkeypatch.setattr(pdf.shutil, "which", lambda cmd: "/usr/bin/soffice")
    run = _fake_soffice()
    monkeypatch.setattr(pdf.subprocess, "run", run)
    assert (
        client.post(
            f"/api/projects/{name}/reports/{rid}/export", json={"format": "pdf"}
        ).status_code
        == 200
    )
    path = store._version_file(store.report_dir(project_storage_dir(name), rid), 1)
    raw = json.loads(path.read_text())
    raw["sections"].append(
        {
            "section_id": "seeded",
            "heading": "Seeded chapter",
            "source": "code",
            "status": "ok",
            "blocks": [{"type": "paragraph", "md": "```\nrm -rf x\n```"}],
        }
    )
    path.write_text(json.dumps(raw))
    run.calls.clear()
    r = client.post(
        f"/api/projects/{name}/reports/{rid}/export",
        json={"format": "pdf", "filename": "again"},
    )
    assert r.status_code == 422, r.text[:300]
    d = r.json()["detail"]
    assert (
        d["error_kind"] == "report_not_deliverable_safe"
        and "Seeded chapter" in d["message"]
    )
    assert not run.calls
    assert (
        client.post(
            f"/api/projects/{name}/reports/{rid}/export", json={"format": "docx"}
        ).status_code
        == 200
    )
