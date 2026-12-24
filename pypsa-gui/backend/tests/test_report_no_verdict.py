"""
Reports walk 2026-12-09, issues 04 + 05 (owner RPT-04).

04: the evidence report's Executive summary leads with the headline figures
that exist (the solve's cost, the investment case's NPV and IRR), before any
caveat. 05: a site type with no reliability verdict (the process hubs) has no
reliability chapter or caveat until a study is stored, and the "run the study
first" hint never names an internal class.
"""

from __future__ import annotations

import json
import pathlib
import re

from services import flow_scope as S
from services.reports import chapters as C
from services.reports import network_chapters as NC
from services.reports.assemble import evidence_only_document
from services.reports.evidence import (
    NO_STUDY_HINT_DISPLAY,
    SUMMARY_FIGURES,
    collect_evidence,
)
from tests.test_chat_tools_investment_case import _report as _ic_report
from tests.test_flow_scope import _create
from tests.test_report_network_chapters import _sources

FRONTEND_NO_VERDICT = (
    pathlib.Path(__file__).resolve().parents[2]
    / "frontend/src/pages/hubDesign/noVerdict.tsx"
)


def _doc(ev):
    return evidence_only_document(
        ev, title="Hub", report_id="0123456789abcdef", figure_pngs={}
    )


def test_the_backend_no_verdict_list_is_the_frontends_but_the_ipp_plant():
    src = FRONTEND_NO_VERDICT.read_text("utf-8")
    block = src[src.index("const CHECK_INSTEAD") :]
    block = block[: block.index("}")]
    keys = set(re.findall(r"^\s*(\w+):", block, re.M))
    # The IPP plant's rule is the no-load one (TE2E-27): a Load added brings reliability back.
    assert keys == S.NO_VERDICT_TEMPLATES | {"eh_ipp_hybrid"}
    assert S.no_verdict_site({"id": "eh_h2_hub"})
    assert not S.no_verdict_site({"id": "eh_datacenter"}) and not S.no_verdict_site(
        None
    )


def test_the_summary_leads_with_the_solve_cost_and_the_investment_figures():
    ev = collect_evidence(
        study_report=None,
        eh_report=None,
        worksheet=None,
        network=_sources(),
        ic_report=_ic_report(),
        ic_stale=False,
    )
    summary = _doc(ev).sections[0]
    assert summary.section_id == "executive_summary"
    assert summary.blocks[0].table_id == SUMMARY_FIGURES
    # Figures from the solve establish the summary, even with no reliability study.
    # A study that applies and was not run keeps the verdict (no stored headline); the figures lead.
    assert summary.status == "not_established"
    rows = dict(_doc(ev).tables[SUMMARY_FIGURES].rows)
    assert rows["Total system cost"] == "120.00 EUR"
    assert not any("of which" in k for k in rows)
    inv = ev.sections[C.INVESTMENT].payload
    npv = next(v for k, v in rows.items() if k.startswith("Project NPV"))
    # the investment table's own figure, with a true minus
    assert npv == ev.tables[C.INVESTMENT].rows[0][1]
    assert inv["npv_at_wacc_eur"] is not None
    assert "Project IRR after tax" in rows


def test_a_stale_investment_case_is_marked_in_the_summary():
    ev = collect_evidence(
        study_report=None,
        eh_report=None,
        worksheet=None,
        ic_report=_ic_report(),
        ic_stale=True,
    )
    rows = _doc(ev).tables[SUMMARY_FIGURES].rows
    assert rows and all(v.endswith(" · Out of date") for _k, v in rows)
    assert not any("Out of date" in k for k, _v in rows)


def test_no_figure_no_table_and_the_summary_stays_not_established():
    ev = collect_evidence(study_report=None, eh_report=None, worksheet=None)
    assert SUMMARY_FIGURES not in ev.tables and SUMMARY_FIGURES not in _doc(ev).tables
    assert _doc(ev).sections[0].status == "not_established"


def test_the_run_the_study_hint_names_no_internal_class():
    assert "reliability study has been stored" in NO_STUDY_HINT_DISPLAY
    assert "ReferenceDesignReport" not in NO_STUDY_HINT_DISPLAY


def test_an_h2_hub_report_has_no_reliability_chapter_until_a_study_is_stored(
    client, tmp_projects_dir, project_storage_dir
):
    name = _create(client, "eh_h2_hub", "h2_report")
    r = client.post(
        f"/api/projects/{name}/reports", json={"mode": "evidence_only", "title": "H2"}
    )
    assert r.status_code == 200, r.text[:400]
    doc = r.json()["document"]
    text = json.dumps(doc)
    for words in (
        "reliability study has been stored",
        "Reliability surfaces",
        "Study pipeline",
        "reserve margin",
    ):
        assert words not in text, words
    ids = {s["section_id"] for s in doc["sections"]}
    assert ids.isdisjoint({"cost", "sizing", "redundancy", "levers", "tea"})


def test_an_h2_hub_with_a_stored_study_keeps_its_reliability_chapters(
    client, tmp_projects_dir, project_storage_dir, monkeypatch
):
    """Either kind of stored study (EH reference design or adequacy write-up) brings them back."""
    import routers.reports as RR
    from services.reports import evidence as E

    seen = []
    real = E.collect_evidence

    def spy(**kw):
        seen.append(kw.get("no_reliability", False))
        return real(**kw)

    monkeypatch.setattr(E, "collect_evidence", spy)
    name = _create(client, "eh_h2_hub", "h2_study")
    run = {"sections": [{"id": "mc", "status": "ok"}]}
    # Surfaces any solve fills (adequacy, reserve margin, COPT) are not a study run.
    solve_only = {
        "sections": [
            {"id": "adequacy", "status": "ok"},
            {"id": "reserve_margin", "status": "ok"},
            {"id": "copt", "status": "ok"},
            {"id": "mc", "status": "no_data"},
        ]
    }
    cases = ((None, None), (None, solve_only), ({"stored": True}, None), (None, run))
    for eh, study in cases:
        monkeypatch.setattr(RR, "_current_eh_report", lambda eh=eh: eh)
        monkeypatch.setattr(RR, "_current_study_report", lambda study=study: study)
        r = client.get(f"/api/projects/{name}/reports/evidence_hash")
        assert r.status_code == 200, r.text[:400]
    assert seen == [True, True, False, False]


def test_a_data_centre_report_keeps_its_reliability_chapters(
    client, tmp_projects_dir, project_storage_dir
):
    name = _create(client, "eh_datacenter", "dc_report")
    r = client.post(
        f"/api/projects/{name}/reports", json={"mode": "evidence_only", "title": "DC"}
    )
    assert r.status_code == 200, r.text[:400]
    assert "reliability study has been stored" in json.dumps(r.json()["document"])


def test_the_summary_total_is_the_workbook_overviews_on_one_solved_network():
    """GK B R1: one service, the same number on both surfaces."""
    from services.results.cost_breakdown import compute_cost_breakdown
    from services.results_workbook.overview import overview_figures
    from services.solver_service import SolverConfig
    from tests.test_economics_time_varying_marginal_cost import (
        _result_df,
        solved_network,
    )

    n = solved_network()
    cfg = SolverConfig()
    src = _sources()
    src["reads"]["results_summary"]["cost_breakdown"] = compute_cost_breakdown(n, cfg)
    ev = collect_evidence(
        study_report=None, eh_report=None, worksheet=None, network=src
    )
    figs = {line.key: line for line in overview_figures(n, cfg, None, _result_df).lines}
    from services.reports import formatting as F

    total = dict(_doc(ev).tables[SUMMARY_FIGURES].rows)["Total system cost"]
    assert total == F.fmt_number(figs["system_cost"].total * 1e6, unit="EUR")


def test_non_numbers_are_not_figures():
    from services.reports.evidence import _finite_number

    assert not _finite_number(True) and not _finite_number(float("nan"))
    assert not _finite_number(float("inf"))
    assert _finite_number(0) and _finite_number(-2.5)


def test_dropped_reliability_chapters_are_said_in_the_summary_and_figures_are_right_aligned():
    from services.reports.assemble import NO_RELIABILITY_CHAPTERS

    ev = collect_evidence(
        study_report=None,
        eh_report=None,
        worksheet=None,
        network=_sources(),
        no_reliability=True,
    )
    doc = _doc(ev)
    texts = [getattr(b, "text", "") for b in doc.sections[0].blocks]
    assert NO_RELIABILITY_CHAPTERS in texts
    assert doc.tables[SUMMARY_FIGURES].right_columns == [1]


def test_the_evidence_hash_on_unchanged_inputs_is_masters():
    """MASTER-FIXTURE-IMMUTABLE-1: the new no-study wording and the headline figures
    are applied at assembly, so a stored report's `evidence_hash` is what master
    computed (`_refuse_stale` would otherwise 409 every stored export). The three
    hashes were taken on master ca629f3b."""
    from services.reports.evidence import evidence_hash

    empty = collect_evidence(study_report=None, eh_report=None, worksheet=None)
    net = collect_evidence(
        study_report=None, eh_report=None, worksheet=None, network=_sources()
    )
    net_ic = collect_evidence(
        study_report=None,
        eh_report=None,
        worksheet=None,
        network=_sources(),
        ic_report=_ic_report(),
        ic_stale=False,
    )
    assert (
        evidence_hash(empty)
        == "0123bc4df2c312a435863ed3b377cff469b4363ef5c48c429db9a9f2aee7590c"
    )
    assert (
        evidence_hash(net)
        == "94e727fceb5260100224df3085a263ed819fe758f71fc271b4ff8c03543d4576"
    )
    assert (
        evidence_hash(net_ic)
        == "aef2086d86e9575c689ba4bbd4431d79f2578a30f5f8d15948937ad4e686c3c7"
    )
    assert SUMMARY_FIGURES not in net_ic.tables


def test_the_report_says_from_when_the_payback_counts():
    """The wording is the page's, put in at assembly: the collected evidence, and so its hash, keeps
    the label every stored report was hashed with."""
    from services import figure_words as FW
    from services.reports.chapters import INVESTMENT

    ev = collect_evidence(
        study_report=None,
        eh_report=None,
        worksheet=None,
        network=_sources(),
        ic_report=_ic_report(),
        ic_stale=False,
    )
    said = f"{FW.name('payback_years')} (years)"
    assert "from financial close" in said
    collected = [r[0] for r in ev.tables[INVESTMENT].rows]
    shown = [r[0] for r in _doc(ev).tables[INVESTMENT].rows]
    assert "Payback (years)" in collected and said not in collected
    assert shown == [said if r == "Payback (years)" else r for r in collected]


def _summary_rows(section):
    from services.reports.evidence import summary_figures_table

    table = summary_figures_table({section.section_id: section})
    return table.rows if table else []


def test_only_an_ok_dict_section_of_the_right_kind_yields_a_summary_figure():
    from services.reports.evidence import EvidenceSection

    payload = {"cost_eur": {"total": 1234.0}}
    good = dict(
        section_id=NC.HEADLINE, title="Headline", kind="network", payload=payload
    )
    assert _summary_rows(EvidenceSection(status="ok", **good))
    # wrong kind, non-ok status, non-dict payload: none is a figure
    assert not _summary_rows(
        EvidenceSection(status="ok", **{**good, "kind": "investment"})
    )
    assert not _summary_rows(EvidenceSection(status="not_established", **good))
    assert not _summary_rows(
        EvidenceSection.model_construct(status="ok", **{**good, "payload": [payload]})
    )


def test_the_document_carries_the_hash_of_the_collected_evidence():
    """`_refuse_stale` recomputes `evidence_hash` from collected evidence, so the
    document must be stamped with that hash, not the display copy's."""
    from services.reports.evidence import evidence_hash

    ev = collect_evidence(
        study_report=None,
        eh_report=None,
        worksheet=None,
        network=_sources(),
        ic_report=_ic_report(),
        ic_stale=False,
    )
    assert _doc(ev).evidence_hash == evidence_hash(ev)
