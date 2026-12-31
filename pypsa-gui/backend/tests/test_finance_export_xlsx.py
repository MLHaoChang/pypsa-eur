"""
The investment-case workbook (IC P4 WP4.6d): an Excel round trip (every
number read back equal, every None an explicit `not_established` cell) and the
formula-injection guard (a user-named value stays text).
"""
from __future__ import annotations

import io

import pytest

from models.finance import (
    IC_REPORT_SECTIONS, CashflowLine, GatesBlock, IcSectionState, InvestmentCaseReport, Provenance,
)
from services.finance.export_xlsx import NOT_ESTABLISHED, build_workbook

openpyxl = pytest.importorskip("openpyxl")


def _report():
    sections = {n: IcSectionState(status="skipped", note="P5+") for n in IC_REPORT_SECTIONS}
    sections["project"] = IcSectionState(status="ok", payload={
        "equity_post_tax_irr": 0.1234, "lifecycle_npv": None, "counterfactual": "bill+commodity",
        "flags": ["contract_ends:p1:2040", "=cmd|' /C calc'!A0"],
        "by_year": [{"year": 2031, "ebitda": 1000.5, "tax": None},
                    {"year": 2032, "ebitda": 1010.25, "tax": 12.5}]})
    sections["debt"] = IcSectionState(status="not_established", payload={
        "reasons": {"debt": ["input_missing:upfront_fee:0:term_loan"]}})
    lines = [CashflowLine(year=2031, participant="owner", counterparty="+SUM(A1:A9)",
                          value_stream="ppa_settlement", asset="@evil", amount=-1234.5678,
                          provenance=Provenance(source="contract", mode="pf", contract_id="-ppa1")),
             CashflowLine(year=2032, participant="owner", counterparty="grid",
                          value_stream="corporate_tax", amount=0.0,
                          provenance=Provenance(source="finance", mode="pf"))]
    return InvestmentCaseReport(
        case_id="case-1", assumptions_hash="abcdef0123456789", packs={"us_federal": "77ad0d6516c8d403"},
        project_irr_post_tax=0.0987, npv_at_wacc=None, min_dscr=1.3,
        gates=GatesBlock(wacc_vs_discount_rate_consistent=None),
        sections=sections, completeness={n: sections[n].status for n in IC_REPORT_SECTIONS},
        cashflow_lines=lines)


def _values(ws):
    return [[c.value for c in row] for row in ws.iter_rows()]


def test_round_trip_numbers_equal_and_none_is_explicit():
    wb = openpyxl.load_workbook(io.BytesIO(build_workbook(_report(), project="p")))
    assert wb.sheetnames[:2] == ["About", "Summary"] and "CashflowLines" in wb.sheetnames
    assert set(IC_REPORT_SECTIONS) <= set(wb.sheetnames)
    summary = dict((r[0], r[1]) for r in _values(wb["Summary"])[1:])
    assert summary["project_irr_post_tax"] == 0.0987 and summary["min_dscr"] == 1.3
    assert summary["npv_at_wacc"] == NOT_ESTABLISHED and summary["project_irr_pre_tax"] == NOT_ESTABLISHED
    proj = _values(wb["project"])
    flat = {r[0]: r[1] for r in proj if r and r[0]}
    assert flat["Status"] == "ok" and flat["equity_post_tax_irr"] == 0.1234
    assert flat["lifecycle_npv"] == NOT_ESTABLISHED
    table = proj[proj.index(["by_year"] + [None] * (len(proj[0]) - 1)) + 2:]
    assert [r[:3] for r in table[:2]] == [[1000.5, NOT_ESTABLISHED, 2031], [1010.25, 12.5, 2032]]
    cf = _values(wb["CashflowLines"])
    assert cf[1][6] == -1234.5678 and cf[2][6] == 0.0
    about = {r[0]: r[1] for r in _values(wb["About"])}
    assert about["Assumptions hash"] == "abcdef0123456789" and about["Pack us_federal"] == "77ad0d6516c8d403"
    assert about["WACC vs discount rate consistent"] == NOT_ESTABLISHED
    assert about["Section debt"] == "not_established"
    flags = [r[1] for r in _values(wb["About"]) if r[0] == "Flag"]
    assert "input_missing:upfront_fee:0:term_loan" in flags and "contract_ends:p1:2040" in flags


def test_formula_injection_stays_text():
    wb = openpyxl.load_workbook(io.BytesIO(build_workbook(_report())))
    cf = wb["CashflowLines"]
    for ref, want in (("C2", "+SUM(A1:A9)"), ("F2", "@evil"), ("M2", "-ppa1")):
        assert cf[ref].value == want and cf[ref].data_type == "s", ref
    flags = [row for row in wb["About"].iter_rows() if row[0].value == "Flag"]
    evil = [row[1] for row in flags if str(row[1].value).startswith("=")]
    assert evil and all(c.data_type == "s" for c in evil)


def test_the_summary_sheet_reads_the_gate_flags_from_the_export_view():
    """P4 gate driver finding: the gate flags live under `gates`; the Summary
    sheet wrote them as not established whatever their value."""
    rep = _report().model_copy(update={"gates": GatesBlock(wacc_vs_discount_rate_consistent=True,
                                                           conservation_ok=False)})
    wb = openpyxl.load_workbook(io.BytesIO(build_workbook(rep)))
    summary = {r[0].value: r[1].value for r in wb["Summary"].iter_rows(min_row=2, max_col=2)}
    assert summary["wacc_vs_discount_rate_consistent"] is True
    assert summary["conservation_ok"] is False


def test_the_summary_says_when_the_comparison_baseline_could_not_run():
    """Review of #283: a counterfactual that exceeds the connection (or its
    supply) is said beside the headline figures, not only as an About flag."""
    rep = _report()
    rep.sections["project"].payload["flags"] = ["counterfactual_exceeds_connection",
                                                "load_shed_excluded:1.5"]
    wb = openpyxl.load_workbook(io.BytesIO(build_workbook(rep)))
    caveats = [r[1] for r in _values(wb["Summary"]) if r[0] == "Caveat"]
    assert len(caveats) == 1 and "more than the connection can carry" in caveats[0]
    assert "NPV, IRR and payback" in caveats[0]
    clean = openpyxl.load_workbook(io.BytesIO(build_workbook(_report())))
    assert not [r for r in _values(clean["Summary"]) if r[0] == "Caveat"]


def test_the_summary_says_an_irrs_note_and_no_code_of_it():
    rep = _report()
    payload = rep.sections["project"].payload
    payload["flags"] = ["project_post_tax:irr_hangs_on_early_income:0.03:0.02:1", "kept"]
    payload["irr_notes"] = {"project_post_tax": "Why."}
    wb = openpyxl.load_workbook(io.BytesIO(build_workbook(rep)))
    assert [r[1] for r in _values(wb["Summary"]) if r[0] == "Caveat"] == ["Project IRR, post-tax: Why."]
    flags = [r[1] for r in _values(wb["About"]) if r[0] == "Flag"]
    assert "kept" in flags and not [f for f in flags if "irr_hangs" in f]


def test_the_summary_says_the_comparison_shed_is_valued_at_voll():
    """Owner decision 2026-10-15: the load above the comparison's connection is
    shed at the VoLL; the Summary says so (the flag carries its MWh)."""
    rep = _report()
    rep.sections["project"].payload["flags"] = ["counterfactual_shed_at_voll:812.5"]
    wb = openpyxl.load_workbook(io.BytesIO(build_workbook(rep)))
    caveats = [r[1] for r in _values(wb["Summary"]) if r[0] == "Caveat"]
    assert len(caveats) == 1 and "valued at the value of lost load" in caveats[0]
    assert "impossible" not in caveats[0]


def test_the_about_sheet_says_the_avoided_co2_cost_and_never_reads_not_established_as_none():
    """H2e (gatekeeper review of #305): "Of which avoided CO2 cost" is the
    horizon's sum; a case that prices CO2 but cannot establish it is
    not established, never "none"."""
    def about(block):
        rep = _report()
        rep.sections["project"].payload["counterfactual"] = block
        wb = openpyxl.load_workbook(io.BytesIO(build_workbook(rep)))
        return dict((r[0], r[1]) for r in _values(wb["About"]) if r and r[0])
    priced = {"present": True, "co2_priced": True, "avoided_co2_cost": [100.0, 250.5]}
    assert about(priced)["Of which avoided CO2 cost"] == 350.5
    unknown = {"present": True, "co2_priced": True, "avoided_co2_cost": None}
    assert about(unknown)["Of which avoided CO2 cost"] == NOT_ESTABLISHED
    unpriced = {"present": True, "co2_priced": False, "avoided_co2_cost": None}
    assert about(unpriced)["Of which avoided CO2 cost"] == "none"


def test_the_summary_says_what_the_figures_are_compared_with():
    """Owner decision 2026-10-15: the counterfactual basis and the baseline's
    notes sit beside the Summary figures."""
    rep = _report()
    rep.sections["project"].payload["counterfactual"] = {
        "present": True, "counterfactual_basis": "site_today",
        "basis": "compared with the site as it stands today (existing assets kept, new builds "
                 "removed, re-solved)",
        "notes": ["pv has no typed cost; treated as a new investment. Type overnight 0 if it "
                  "already exists."]}
    wb = openpyxl.load_workbook(io.BytesIO(build_workbook(rep)))
    rows = {r[0]: r[1] for r in _values(wb["Summary"]) if r[0] in ("Compared with", "Note")}
    assert rows["Compared with"].startswith("compared with the site as it stands today")
    assert rows["Note"].startswith("pv has no typed cost")


def test_the_summary_states_the_island_capability_break_even():
    rep = _report()
    rep.sections["project"].payload["island_breakeven"] = {
        "eur_per_year": 693523.0, "text": "The island capability must be worth at least "
        "EUR 693,523 a year (2027 money, escalating with opex) for the plan to break even. Per "
        "outage hour: needs an outage duration (enter the expected outage hours a year and "
        "their source). No value of lost load is assumed."}
    wb = openpyxl.load_workbook(io.BytesIO(build_workbook(rep)))
    rows = {r[0]: r[1] for r in _values(wb["Summary"])}
    assert rows["Island-capability break-even"].startswith(
        "The island capability must be worth at least EUR 693,523 a year")
