"""DC chain 51: the RAM-basis appendix, the findings-and-recommendations chapter and the deliverable-safe
check (no source code, script or detailed formulation reaches the PDF)."""

from __future__ import annotations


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


def test_the_template_reports_pass_the_deliverable_check():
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
    # Every shipped template passes, so the next formula in template data fails here, not in a user's export.
    assert {t: f for t, f in found.items() if f} == {}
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


def test_the_clause_ends_at_an_unmatched_bracket_a_semicolon_or_a_sentence_end():
    assert D._clause("1 - e); then more (a, b)") == "1 - e"
    assert D._clause("a (b) c + d") == "a (b) c + d"
    assert D._clause("a (b)); x") == "a (b)"
    assert D._clause("a; b") == "a"
    assert D._clause("a. b") == "a"
    assert D._clause("a.b + c;") == "a.b + c"
    assert D._clause("a, b. c; d") == "a, b"


def test_an_equation_needs_two_operators_or_one_beside_a_bracket():
    assert D._equation("loss = 1 - eff") is None
    assert D._equation("loss = f(x)") is None
    assert D._equation("loss = a - (b)") is not None
    assert D._equation("loss = a - b + c") is not None
    assert D._equation("loss = eff") is None
    assert D._equation("(loss = 1 - eff); losses (a) + (b) are not in it") is None


def test_a_section_note_is_read_too():
    doc = _doc(_ev())
    doc.sections.append(
        Section(
            section_id="n",
            heading="Noted",
            source="code",
            status="ok",
            blocks=[],
            note="A = B / (B + C)",
        )
    )
    assert [f.section_id for f in D.check(doc)] == ["n"]


def test_a_seeded_caption_fails_and_a_missing_caption_is_read_as_empty():
    from models.report import Table, TableRef

    doc = _doc(_ev())
    doc.tables["cap"] = Table(
        table_id="cap", columns=["a"], rows=[["ok"]], caption="A = B / (B + C)"
    )
    doc.tables["nocap"] = Table(table_id="nocap", columns=["a"], rows=[["ok"]])
    doc.sections.append(
        Section(
            section_id="c1",
            heading="C1",
            source="code",
            status="ok",
            blocks=[TableRef(table_id="cap")],
        )
    )
    doc.sections.append(
        Section(
            section_id="c2",
            heading="C2",
            source="code",
            status="ok",
            blocks=[TableRef(table_id="nocap", caption="x = y * z + 2")],
        )
    )
    doc.sections.append(
        Section(
            section_id="c3",
            heading="C3",
            source="code",
            status="ok",
            blocks=[TableRef(table_id="nocap")],
        )
    )
    assert [f.section_id for f in D.check(doc)] == ["c1", "c2"]
