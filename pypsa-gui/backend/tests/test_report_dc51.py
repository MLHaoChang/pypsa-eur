"""DC chain 51: the RAM-basis appendix, the findings-and-recommendations chapter and the deliverable-safe
check (no source code, script or detailed formulation reaches the PDF)."""

from __future__ import annotations


import pytest

from models.report import Callout, Section
from services.llm_fake import FakeProvider
from services.reports import (
    assemble,
    chapters as C,
    deliverable_check as D,
    evidence as E,
    number_audit,
)
from services.reports.assemble import EXECUTIVE_SUMMARY_ID
from services.reports.report_job import run_report_job
from tests.test_report_job import _draft, _job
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


def test_the_cost_notes_of_a_study_are_words_and_pass(monkeypatch):
    """The report prints these notes, so a formula in one would refuse every PDF of the study."""
    from services.adequacy import eh_report
    from services.results import lcoh
    from tests.test_energy_hub_lcoa import _hb_network, _tea

    monkeypatch.setattr(eh_report, "has_electrolyser_links", lambda n: True)
    total = {"lcoh_eur_per_kg_h2": 4.0}
    row = {
        "name": "spare",
        "lcoh_eur_per_mwh_h2": None,
        "capex_eur": 5.0,
    }  # never run: the note names it
    monkeypatch.setattr(
        lcoh, "compute_lcoh", lambda *a, **k: {"total": total, "rows": [row]}
    )
    tea = _tea(_hb_network())
    assert (tea.lcoh_status, tea.lcoa_status) == ("ok", "ok")
    assert [n.split(":")[0] for n in tea.notes.split("; ")][:3] == [
        "Cost per MWh served",
        "LCOH",
        "Cost of ammonia",
    ]
    doc = _doc(_ev())
    doc.sections.append(
        Section(
            section_id="tea",
            heading="Costs",
            source="code",
            status="ok",
            blocks=[Callout(kind="disclosure", text=tea.notes)],
        )
    )
    assert D.check(doc) == []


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


@pytest.mark.parametrize(
    "text",
    [
        "Steepest load change 0.08 MW/s = 5 MW/min (the steeper of the load step and the oscillation)",
        "power factor 0.95, rated MVA = MW / PF (generic engineering)",
        "events per year = year hours × outage rate / repair time (rate 0.1, repair time 5 h)",
        "LCOE = cost / served energy (ex-shed cost)",
    ],
)
def test_a_remark_in_brackets_does_not_make_a_formula(text):
    assert D._equation(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "x = a / b (c + d)",
        "x = a / (b) (a remark)",
        "x = a * b + c (a remark)",
        "x = (a + b) / c (a remark)",
        "x = max(a) / b",
        "x = a / b(c)",
    ],
)
def test_a_formula_with_or_without_a_remark_is_still_found(text):
    assert D._equation(text) is not None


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


# ── printed text the check must read (GK B 107, 1 and 2) ──────────────────────────────────


BAD = "A = MTBF / (MTBF + MTTR)"


def test_a_seeded_heading_fails():
    doc = _doc(_ev())
    doc.sections.append(
        Section(section_id="h", heading=BAD, source="code", status="ok", blocks=[])
    )
    assert [f.section_id for f in D.check(doc)] == ["h"]


def test_a_seeded_title_fails_naming_the_title():
    doc = _doc(_ev())
    doc.title = BAD
    found = D.check(doc)
    assert [f.section_id for f in found] == ["title"]
    assert "Report title" in D.refusal_text(found)


def test_a_seeded_column_header_fails():
    from models.report import Table, TableRef

    doc = _doc(_ev())
    doc.tables["t"] = Table(table_id="t", columns=[BAD], rows=[["ok"]])
    doc.sections.append(
        Section(
            section_id="c",
            heading="C",
            source="code",
            status="ok",
            blocks=[TableRef(table_id="t")],
        )
    )
    assert [f.section_id for f in D.check(doc)] == ["c"]


def test_a_seeded_figure_caption_fails_on_the_figure_and_on_the_reference():
    from models.report import Figure, FigureRef

    doc = _doc(_ev())
    doc.figures["f1"] = Figure(figure_id="f1", png_file="f1.png", caption=BAD)
    doc.figures["f2"] = Figure(figure_id="f2", png_file="f2.png", caption="fine")
    doc.sections.append(
        Section(
            section_id="a",
            heading="A",
            source="code",
            status="ok",
            blocks=[FigureRef(figure_id="f1")],
        )
    )
    doc.sections.append(
        Section(
            section_id="b",
            heading="B",
            source="code",
            status="ok",
            blocks=[FigureRef(figure_id="f2", caption=BAD)],
        )
    )
    doc.sections.append(
        Section(
            section_id="c",
            heading="C",
            source="code",
            status="ok",
            blocks=[FigureRef(figure_id="f2")],
        )
    )
    assert [f.section_id for f in D.check(doc)] == ["a", "b"]


def test_a_field_and_a_bullet_are_read():
    from models.report import Bullets, Field

    doc = _doc(_ev())
    doc.sections.append(
        Section(
            section_id="b",
            heading="B",
            source="code",
            status="ok",
            blocks=[Bullets(items=["fine", BAD])],
        )
    )
    doc.sections.append(
        Section(
            section_id="f",
            heading="F",
            source="code",
            status="ok",
            blocks=[Field(key="k", value=BAD)],
        )
    )
    assert [f.section_id for f in D.check(doc)] == ["b", "f"]


def test_a_report_with_no_section_text_reads_not_evaluated_never_a_pass():
    doc = _doc(_ev())
    doc.sections = []
    found = D.check(doc)
    assert [(f.section_id, f.kind) for f in found] == [("report", "not evaluated")]
    assert "could not be checked" in D.refusal_text(found)
    assert D.check(_doc(_ev())) == []


# ── the recommendations and appendix chapters, pinned with literals (GK B 107, 4-8) ───────────


def _stage(stage, label, status, note="", assumed=()):
    return {
        "stage": stage,
        "label": label,
        "status": status,
        "freshness": None,
        "ran_at": None,
        "note": note,
        "assumed": list(assumed),
    }


def _rec(stages, ram_missing=(), facts=None, **limits_kw):
    st = {"stages": stages, "started": True, "problems": limits_kw.pop("problems", [])}
    lim = C.study_limitations_payload(st)
    lim.update(limits_kw)
    return C.study_recommendations_payload(st, lim, list(ram_missing), facts)


def test_only_assumed_values_that_move_the_result_are_acted_on():
    a = {"item": "Repair time", "value": 1, "unit": None, "moves_result": True}
    b = {"item": "Colour", "value": 1, "unit": None, "moves_result": False}
    out = _rec([_stage("ram", "Reliability (RAM)", "done", assumed=[a, b])])
    assert out["actions"] == [
        "Replace the assumed value of Repair time (Reliability (RAM)) with a measured or "
        "entered one."
    ]


def test_running_ranks_before_skipped_and_not_run_before_running():
    out = _rec(
        [
            _stage("a", "A", "skipped"),
            _stage("b", "B", "running"),
            _stage("c", "C", "not_run"),
            _stage("d", "D", "failed"),
            _stage("e", "E", "out_of_date"),
        ]
    )
    assert out["actions"] == [
        "Fix and re-run D.",
        "Re-run E.",
        "Run C.",
        "Wait for B.",
        "Decide whether to run A.",
    ]


def test_open_items_name_gaps_uncompared_stages_problems_and_the_not_established_fallback():
    out = _rec(
        [_stage("a", "A", "done"), _stage("b", "B", "not_run", note="")],
        ["RAM chapter"],
        uncompared=["A"],
        problems=["x"],
    )
    assert out["open_items"] == [
        "B: not established.",
        "RAM chapter: not established.",
        "Freshness could not be compared for: A.",
        "The Study chain reported a problem; this list may be incomplete.",
    ]
    assert out["findings"][0] == "Recorded as done: A."
    fresh = _stage("a", "A", "done")
    fresh["freshness"] = "fresh"
    quiet = _rec([fresh])
    assert quiet["open_items"] == [] and quiet["actions"] == []
    assert (
        "No action is called for by the recorded stage state."
        in C.study_recommendations_disclosures(quiet)
    )
    assert "none recorded." in C.study_recommendations_disclosures(quiet)[1]


def test_the_ram_open_item_names_a_chapter_that_is_not_ok_through_collect_evidence():
    ev = _ev(ram={"state": "busy", "message": "writing"})
    items = ev.sections[C.STUDY_RECOMMENDATIONS].payload["open_items"]
    for t in (C.TITLES[k] for k in C.RAM_CHAPTERS):
        assert f"{t}: not established." in items
    ok = _ev(ram=RAM_CURRENT).sections[C.STUDY_RECOMMENDATIONS].payload["open_items"]
    assert not any(C.TITLES[k] in i for k in C.RAM_CHAPTERS for i in ok)
    none = _ev().sections[C.STUDY_RECOMMENDATIONS].payload["open_items"]
    assert not any(C.TITLES[k] in i for k in C.RAM_CHAPTERS for i in none)


def _failed_chain(reason):
    chain = _chain()
    chain["stages"][0]["status"] = "failed"
    chain["stages"][0]["attempt"] = {"reason": reason}
    return chain


def _figure_rows(**shown):
    return {
        "rows": [
            {
                "stage": "load",
                "label": "L",
                "shown": "x",
                "provenance": "user",
                "source": "s",
                **shown,
            }
        ]
    }


def test_a_figure_in_a_recommendation_stays_only_when_another_chapter_carries_it_through_collect_evidence():
    kept = _ev(
        study_chain=_failed_chain("stopped at 12.5 MW"),
        study_assumptions=_figure_rows(peak_mw=12.5),
    )
    assert any(
        "12.5 MW" in x
        for x in kept.sections[C.STUDY_RECOMMENDATIONS].payload["findings"]
    )
    assert kept.sections[C.STUDY_RECOMMENDATIONS].payload["left_out"] == 0
    other = _ev(
        study_chain=_failed_chain("stopped at 13.7 MW"),
        study_assumptions=_figure_rows(peak_mw=12.5),
    )
    p = other.sections[C.STUDY_RECOMMENDATIONS].payload
    assert (
        not any("13.7" in x for x in p["findings"] + p["open_items"])
        and p["left_out"] >= 1
    )
    no_source = _ev(study_chain=_failed_chain("stopped at 12.5 MW"))
    assert no_source.sections[C.STUDY_RECOMMENDATIONS].payload["left_out"] >= 1


def test_a_generated_report_finishes_when_the_audit_left_lines_out(tmp_path):
    """The findings chapter's ``left_out`` is a count, not the "Left out" line of another chapter."""
    ev = _ev(study_chain=_failed_chain("stopped at 12.5 MW"))
    assert ev.sections[C.STUDY_RECOMMENDATIONS].payload["left_out"] >= 1
    sections = [EXECUTIVE_SUMMARY_ID, C.STUDY_RECOMMENDATIONS]
    provider = FakeProvider([_draft(sid, "Plain words.") for sid in sections])
    job = _job(tmp_path, ev, provider, sections=sections)
    doc = run_report_job(job)
    assert job.record["status"] == "done"
    assert _sec(doc, C.STUDY_RECOMMENDATIONS).source == "llm"


def test_the_audit_rounds_to_the_printed_digits_and_refuses_a_unit_mismatch():
    rows = _figure_rows(avail_pct=99.94)
    ok = _ev(study_chain=_failed_chain("reached 99.9 %"), study_assumptions=rows)
    assert ok.sections[C.STUDY_RECOMMENDATIONS].payload["left_out"] == 0
    far = _ev(study_chain=_failed_chain("reached 99.96 %"), study_assumptions=rows)
    assert far.sections[C.STUDY_RECOMMENDATIONS].payload["left_out"] >= 1
    unit = _ev(study_chain=_failed_chain("reached 99.9 MW"), study_assumptions=rows)
    assert unit.sections[C.STUDY_RECOMMENDATIONS].payload["left_out"] >= 1


def test_the_new_kinds_do_not_enter_not_established():
    base = _ev(study_chain=None)
    for kw in (
        {"study_assumptions": {}},
        {"study_chain": {"stages": [], "problems": [], "started": False}},
        {"study_assumptions": {"rows": ROWS}},
        {},
    ):
        ev = _ev(**kw)
        assert ev.not_established == base.not_established, kw
        assert E.evidence_hash(ev) == E.evidence_hash(base), kw


def test_the_appendix_excludes_other_stages_and_marks_unreadable_rows():
    rows = ROWS + [
        {
            "stage": "time_base",
            "label": "Step",
            "shown": "x",
            "provenance": "user",
            "source": "s",
        },
        {
            "stage": "ram",
            "label": "Hidden",
            "unreadable": True,
            "provenance": "user",
            "source": "s",
        },
    ]
    ev = _ev(study_assumptions={"rows": rows})
    labels = [r[0] for r in ev.tables[C.STUDY_RAM_BASIS].rows]
    assert labels == ["Transformer failure rate", "Repair time", "Hidden"]
    assert ev.tables[C.STUDY_RAM_BASIS].rows[2][1] == "Not readable"
    assert "A source that could not be read is listed as not readable" in " ".join(
        C.study_ram_basis_disclosures(ev.sections[C.STUDY_RAM_BASIS].payload)
    )
    assert ev.tables[C.STUDY_RAM_BASIS].rows[0][1] == "high"
