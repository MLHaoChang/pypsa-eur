"""
The results workbook, package 01 (`.scratch/results-workbook/issues/01-engine-overview-finance.md`):
the Overview's figures equal the services the Results tabs read, the
investment-case block equals the stored report (or is `not_established`
without one, nothing run), the charts are native and read the sheet's own
cells, a stale run is refused, formula-like text stays text, the 25 MB cap
holds, and the workbook opens in openpyxl and (when installed) LibreOffice.
"""
from __future__ import annotations

import io
import shutil
import subprocess

import pandas as pd
import pypsa
import pytest
from openpyxl import load_workbook

from models.finance import IC_REPORT_SECTIONS, IcSectionState, InvestmentCaseReport
from routers import results as results_router
from services import results_workbook as RW
from services.finance.metrics import npv
from services.finance.report import IC_REPORT_STORE_KEY
from services.results.asset_economics import compute_asset_economics
from services.results.cost_breakdown import compute_cost_breakdown
from services.results.economics_by_carrier import compute_economics_by_carrier
from services.results_workbook import registry
from services.results_workbook.cells import NOT_ESTABLISHED
from services.results_workbook.overview import CASE_ROWS, RUN_THE_CASE
from services.results_workbook.finance import CASE_SHEET_WORDS, case_sheet_title
from services.solver_service import SolverConfig

URL = "/api/results/workbook.xlsx"
EVIL = '=HYPERLINK("http://x","y")'
PLUS = "+cmd|' /C calc'!A0"
PERIODS = ["2030", "2040"]


def _network(energy_weight: float = 2190.0) -> pypsa.Network:
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=4, freq="h")
    mi = pd.MultiIndex.from_product([[2030, 2040], hours], names=["period", "timestep"])
    n.set_snapshots(mi)
    n.investment_periods = [2030, 2040]
    # Stated weights (GK B condition 2): each snapshot stands for 2190 h, each
    # period for 10 years, undiscounted.
    n.snapshot_weightings.loc[:, :] = 2190.0
    # Energy columns on another weighting (GK B (8)): the Overview must not use them.
    n.snapshot_weightings.loc[:, ["generators", "stores"]] = energy_weight
    n.investment_period_weightings.loc[:, "years"] = 10.0
    n.investment_period_weightings.loc[:, "objective"] = 1.0
    n.add("Carrier", ["gas", "solar", EVIL, PLUS, "AC"])
    n.add("Bus", "A", carrier="AC")
    n.add("Load", "L", bus="A", p_set=[50.0, 60.0, 70.0, 55.0] * 2)
    n.add("Generator", "gas", bus="A", carrier="gas", p_nom_extendable=True,
          capital_cost=60_000.0, marginal_cost=45.0)
    n.add("Generator", "solar", bus="A", carrier="solar", p_nom_extendable=True,
          capital_cost=25_000.0, marginal_cost=0.5, p_max_pu=[0.0, 0.6, 0.9, 0.3] * 2)
    n.add("Generator", "evil", bus="A", carrier=EVIL, p_nom=5.0, capital_cost=1_000.0,
          marginal_cost=20.0)
    n.add("Generator", "plus", bus="A", carrier=PLUS, p_nom=3.0, capital_cost=1_000.0,
          marginal_cost=10.0)
    n.optimize(solver_name="highs", multi_investment_periods=True)
    return n


@pytest.fixture(scope="module")
def solved():
    return _network()


@pytest.fixture(scope="module")
def split_weights():
    """Cost (objective) weighting 2190 h, energy (generators) weighting 1000 h."""
    return _network(energy_weight=1000.0)


def _rdf(n, accessor, attr, source="lopf"):
    return getattr(getattr(n, accessor), attr, None)


def _report() -> InvestmentCaseReport:
    years = [2029, 2030, 2031, 2032, 2033]
    cash = [-1_000_000.0, 260_000.0, 270_000.0, 280_000.0, 400_000.0]
    rate = 0.07
    sections = {s: IcSectionState(status="skipped", note="not in this fixture")
                for s in IC_REPORT_SECTIONS}
    sections["project"] = IcSectionState(status="ok", payload={
        "years": years, "cash": {"project_post_tax": cash}, "wacc_nominal": rate,
        "project_pre_tax_npv": 123_456.0, "equity_pre_tax_irr": 0.15,
        "equity_post_tax_irr": 0.13, "payback_years": 3.4, "currency": "EUR",
        "currency_year": 2025})
    sections["debt"] = IcSectionState(status="ok", payload={"amount": 650_000.0})
    return InvestmentCaseReport(
        case_id="case-rw", assumptions_hash="0123456789abcdef", npv_at_wacc=npv(rate, cash),
        project_irr_pre_tax=0.11, project_irr_post_tax=0.095, min_dscr=1.25, avg_dscr=1.6,
        lcoe_finance_consistent_eur_per_mwh=71.5, sections=sections,
        completeness={s: sections[s].status for s in IC_REPORT_SECTIONS})


def _build(n, *, report=None, views=(), cfg=None, lost_load=None, **kw) -> bytes:
    return RW.build_results_workbook(RW.WorkbookInputs(
        network=n, cfg=cfg or SolverConfig(), lost_load=lost_load, result_df=_rdf,
        views=list(views), ic_report=report, **kw))


def _wb(blob):
    return load_workbook(io.BytesIO(blob))


def _row(ws, label):
    for row in ws.iter_rows():
        if row[0].value == label:
            return row
    raise AssertionError(f"no row {label!r}")


def _approx(a, b):
    return a == pytest.approx(b, rel=1e-9, abs=1e-12)


# ── the Overview's figures ───────────────────────────────────────────────

def test_overview_matches_the_services_per_period_and_over_the_horizon(solved):
    n = solved
    econ = compute_economics_by_carrier(n, SolverConfig(), None, result_df=_rdf)["by_carrier"]
    cb = compute_cost_breakdown(n, SolverConfig())
    ws = _wb(_build(n))["Overview"]
    assert [c.value for c in ws[4][:4]] == ["Metric", *PERIODS, "Horizon"]

    def check(label, field_):
        row = _row(ws, label)
        for j, p in enumerate(PERIODS, start=1):
            assert _approx(row[j].value, sum(v[field_]["by_period"].get(p, 0.0) for v in econ.values()))
        assert _approx(row[3].value, sum(v[field_]["total"] for v in econ.values()))

    check("Capex, annualised (incl. fixed O&M)", "capex_meur")
    check("Opex", "opex_meur")
    check("  of which variable opex (marginal cost)", "gen_cost_meur")
    total = _row(ws, "Total system cost")
    cb_pp = {str(r["period"]): r["total"] for r in cb["by_period"]}
    for j, p in enumerate(PERIODS, start=1):
        assert _approx(total[j].value, cb_pp[p] / 1e6)
    assert _approx(total[3].value, cb["total"] / 1e6)
    assert _approx(_row(ws, "Capex, overnight (present value of the upfront investment)")[3].value,
                   cb["capex_lifetime"] / 1e6)

    # Energy served, by hand: (50+60+70+55) MWh × 2190 × 10 years per period, in
    # GWh, on the cost columns' weighting (no lost load in this fixture).
    served = _row(ws, "Energy served")
    for j in (1, 2):
        assert _approx(served[j].value, 235.0 * 2190.0 * 10.0 / 1e3)
    assert _approx(served[3].value, 2 * 235.0 * 2190.0 * 10.0 / 1e3)

    # The per-asset economics (Σ VOM == variable opex: generators only here).
    ae = compute_asset_economics(n, SolverConfig(), result_df=_rdf)
    vom = sum(a["vom_cost_eur"] for a in ae["generators"])
    assert _approx(_row(ws, "  of which variable opex (marginal cost)")[3].value, vom / 1e6)

    # System LCOE is a live formula over the cost and energy cells; by hand,
    # undiscounted cost over undiscounted energy: M EUR × 1000 / GWh = EUR/MWh.
    lcoe = _row(ws, "System LCOE")
    for j in (1, 2, 3):
        assert lcoe[j].value == f"={total[j].coordinate}*1000/{served[j].coordinate}"
    hand = cb["total"] / (2 * 235.0 * 2190.0 * 10.0)
    assert _approx(total[3].value * 1000 / served[3].value, hand)

    # Reconciliation: the residual the services' own totals imply.
    rec = _row(ws, "Reconciliation: total system cost − (annualised capex + opex)")
    cap, op = _row(ws, "Capex, annualised (incl. fixed O&M)"), _row(ws, "Opex")
    for j in (1, 2, 3):
        assert rec[j].value == (f"={total[j].coordinate}-({cap[j].coordinate}"
                                f"+{op[j].coordinate})")
    residual = cb["total"] / 1e6 - sum(v["capex_meur"]["total"] + v["opex_meur"]["total"]
                                       for v in econ.values())
    assert _approx(total[3].value - (cap[3].value + op[3].value), residual)

    # Per-carrier LCOE.
    for carrier in ("gas", "solar"):
        row = _row(ws, carrier)
        cell = econ[carrier]["lcoe_eur_per_mwh"]
        for j, p in enumerate(PERIODS, start=1):
            assert _approx(row[j].value, cell["by_period"][p])
        assert _approx(row[3].value, cell["total"])

    # Fuel is not separable in PyPSA: an empty cell and the reason, not a 0.
    fuel = _row(ws, "Fuel")
    assert [fuel[j].value for j in (1, 2, 3)] == [None, None, None]
    assert "not_established: 2030, 2040, Horizon" in fuel[5].value


def _refs(expr: str) -> list[str]:
    """Every cell a formula reads, ranges expanded (same-sheet refs only)."""
    import re

    from openpyxl.utils import range_boundaries
    from openpyxl.utils.cell import get_column_letter as L

    out = []
    for a, b in re.findall(r"\$?([A-Z]{1,3}\$?\d+)(?::\$?([A-Z]{1,3}\$?\d+))?", expr):
        a = a.replace("$", "")
        b = (b or a).replace("$", "")
        c0, r0, c1, r1 = range_boundaries(f"{a}:{b}")
        out += [f"{L(c)}{r}" for c in range(c0, c1 + 1) for r in range(r0, r1 + 1)]
    return out


@pytest.mark.parametrize("with_case", [False, True])
def test_no_overview_formula_reads_an_empty_or_text_cell(solved, with_case):
    ws = _wb(_build(solved, report=_report() if with_case else None))["Overview"]
    formulas = [c for row in ws.iter_rows() for c in row if c.data_type == "f"]
    assert formulas
    for c in formulas:
        for ref in _refs(c.value):
            v = ws[ref].value
            assert v is not None and not (isinstance(v, str) and not v.startswith("=")), \
                f"{c.coordinate} {c.value} reads {ref}={v!r}"


# ── the investment case ──────────────────────────────────────────────────

def test_without_a_case_every_kpi_is_not_established_and_nothing_is_run(solved, monkeypatch):
    import services.finance.engine as engine

    monkeypatch.setattr(engine, "run_case", lambda *a, **k: pytest.fail("export ran the case"))
    wb = _wb(_build(solved, views=["investment"]))
    ws = wb["Overview"]
    for _key, label, _unit, _read in CASE_ROWS:
        row = _row(ws, label)
        assert row[1].value is None and row[3].value == f"not_established: {RUN_THE_CASE}"
    assert not [s for s in wb.sheetnames if s.startswith("Case ")]
    assert len(ws._charts) == 2
    about = {r[0].value: r[2].value for r in wb["About"].iter_rows() if r[0].value}
    assert about["Investment case"] == f"no results: {RUN_THE_CASE}"


def test_with_a_case_the_kpis_equal_the_report_and_the_npv_is_live(solved):
    rep = _report()
    wb = _wb(_build(solved, report=rep, views=["investment"]))
    ws = wb["Overview"]
    rows = {key: _row(ws, label) for key, label, _u, _r in CASE_ROWS}
    for key, _label, _unit, read in CASE_ROWS:
        if key == "npv_project_post_tax":
            continue
        assert rows[key][1].value == read(rep), key
    # NPV: the KPI cell reads the live formula `=CF0+NPV(rate,CF1:CFn)`.
    npv_cell = rows["npv_project_post_tax"][1].value
    assert npv_cell.startswith("=B")
    npv_row = int(npv_cell[2:])
    expr = ws.cell(npv_row, 2).value
    assert expr.startswith("=C") and "+NPV($B$" in expr
    rate_row = int(expr.split("$B$")[1].split(",")[0])
    assert ws.cell(rate_row, 2).value == 0.07
    first = int(expr[2:].split("+")[0])
    cash = [ws.cell(first + i, 3).value for i in range(5)]
    assert cash == rep.sections["project"].payload["cash"]["project_post_tax"]
    # Evaluating the formula by hand gives the report's NPV.
    assert _approx(cash[0] + sum(c / 1.07 ** (i + 1) for i, c in enumerate(cash[1:])),
                   rep.npv_at_wacc)
    assert _approx(_row(ws, "NPV in the stored report")[1].value, rep.npv_at_wacc)
    # Finance sheets come from export_xlsx, prefixed.
    case = [s for s in wb.sheetnames if s.startswith("Case ")]
    assert {"Case About", "Case Summary", "Case Cash flow lines"} <= set(case)
    assert {case_sheet_title(s) for s in IC_REPORT_SECTIONS} <= set(case)
    # Walk 2026-11-17 issue 06: every sheet title in words, never an id.
    assert set(CASE_SHEET_WORDS) >= {"About", "Summary", "CashflowLines", *IC_REPORT_SECTIONS}
    assert "Case Dispatch modes" in case and "Case Tax equity" in case
    assert len(set(wb.sheetnames)) == len(wb.sheetnames)
    assert not [s for s in wb.sheetnames if "_" in s or s.startswith("Case CashflowLines")]
    assert len(ws._charts) == 3


def test_case_sheet_titles_fit_excel_and_never_collide():
    """GK B2 A2: every case title is at most 31 characters, has no character Excel
    refuses, and no two collide, with each other or with the workbook's own sheets
    (openpyxl would rename a duplicate silently)."""
    from services.results_workbook.business_case import SHEET

    titles = [case_sheet_title(s) for s in CASE_SHEET_WORDS]
    assert all(len(t) <= 31 and not set(t) & set(":\\/?*[]") for t in titles)
    assert len(set(titles)) == len(titles)
    assert SHEET not in titles and "Overview" not in titles and "About" not in titles


def test_the_charts_reference_the_overviews_own_cells(solved):
    ws = _wb(_build(solved, report=_report()))["Overview"]
    refs = []
    for chart in ws._charts:
        for plot in [chart, *getattr(chart, "_charts", [])]:
            for s in plot.series:
                refs.append(s.val.numRef.f)
                if s.cat is not None:
                    refs.append((s.cat.numRef or s.cat.strRef).f)
    assert refs and all(r.startswith("'Overview'!") for r in refs), refs
    titles = [c.title.tx.rich.p[0].r[0].t for c in ws._charts]
    assert titles == ["Capex (annualised) vs opex by period", "LCOE by carrier by period",
                      "Project post-tax cash flow and cumulative NPV"]


# ── text, size and views ─────────────────────────────────────────────────

def test_formula_like_text_is_stored_as_text(solved):
    wb = _wb(_build(solved, project=EVIL))
    for name in (EVIL, PLUS):  # economics_by_carrier lower-cases carriers
        row = _row(wb["Overview"], name.lower())
        assert row[0].data_type == "s" and row[0].value == name.lower()
    about = _row(wb["About"], "Project")
    assert about[1].value == EVIL and about[1].data_type == "s"


def test_about_names_the_multi_period_view_apart_from_the_kpi_overview_sheet(solved):
    """Reports issue 08: the view the panel calls "Overview" is "Overview by period" in the workbook."""
    wb = _wb(_build(solved, views=["overview"]))
    names = [r[0].value for r in wb["About"].iter_rows() if r[0].value]
    assert "Overview by period" in names and "Overview" not in names
    assert "Overview" in wb.sheetnames                  # the KPI sheet keeps its name


def test_the_workbook_label_override_is_only_the_overview_view():
    from services.results_workbook.registry import WORKBOOK_LABELS, workbook_label, workbook_views

    assert WORKBOOK_LABELS == {"overview": "Overview by period"}
    assert {workbook_label(v) for v in workbook_views() if v.view_id != "overview"} == {
        v.label for v in workbook_views() if v.view_id != "overview"}


def test_about_takes_the_finish_time_from_the_solve_stamp_when_no_run_record_has_one(solved):
    """Reports issue 07: a normal solve is not "not recorded"; a run record's own time wins."""
    solved.meta["assistant_solve_at"] = "2026-12-10T05:11:09Z"
    assert _row(_wb(_build(solved))["About"], "Run finished at")[1].value == "2026-12-10T05:11:09Z"
    run = {"run_id": "r1", "finished_at": "2026-12-10T05:12:00Z"}
    about = _wb(_build(solved, run=run))["About"]
    assert _row(about, "Run finished at")[1].value == "2026-12-10T05:12:00Z"
    solved.meta.pop("assistant_solve_at")
    assert _row(_wb(_build(solved))["About"], "Run finished at")[1].value == "not recorded"


def test_about_reads_in_words_not_codes_or_hashes(solved):
    """UX 2 (1): no raw fingerprint, no `not_established` token as a state, no "; " in a row's value, an
    undated run is not "not recorded" beside a finish time, and the per-period overview points at its sheet."""
    solved.meta["assistant_solve_input_fingerprint"] = "f4487a8839f01eacbc8e2cdbcd7595d042454057c04c2dcea0e68ac2ef400b93"
    solved.meta["assistant_solve_at"] = "2026-12-10T05:11:09Z"
    wb = _wb(_build(solved, views=["overview"], freshness={}))
    about = wb["About"]
    assert _row(about, "Input fingerprint")[1].value == "recorded at the solve"
    assert "f4487a88" not in str([[c.value for c in r] for r in about.iter_rows()])
    assert _row(about, "Results")[1].value.startswith("Not confirmed")
    legend = next(r[0].value for r in about.iter_rows() if r[0].value and "(in a cell)" in r[0].value)
    assert legend.startswith(NOT_ESTABLISHED) and legend == "not_established (in a cell)"
    assert _row(about, "Run")[1].value.startswith("no saved run record")
    assert _row(about, "Overview by period")[2].value == "its figures are in the Overview sheet"
    solved.meta.pop("assistant_solve_at")
    assert _row(_wb(_build(solved))["About"], "Run")[1].value == "not recorded"
    solved.meta.pop("assistant_solve_input_fingerprint")
    assert _row(_wb(_build(solved))["About"], "Input fingerprint")[1].value == "none recorded for this solve"
    solved.meta["assistant_solve_input_fingerprint"] = "abc"
    scen = RW.scenarios.Scenarios(runs=[], no_access=2, over_cap=3)
    about = _wb(_build(solved, scenarios=scen))["About"]
    from harness.sensitivity_comparison import MAX_CASES

    assert _row(about, "Scenarios not shown")[1].value == (
        f"5 not shown (no access 2, over the {MAX_CASES}-run cap 3). None of them is named.")
    assert all("; " not in str(c.value) for r in about.iter_rows() for c in r)
    run = {"run_id": "r1", "finished_at": "2026-12-10T05:12:00Z"}
    assert _row(_wb(_build(solved, run=run))["About"], "Run")[1].value == "r1"


def test_the_25_mb_cap_holds(solved, monkeypatch):
    monkeypatch.setattr(RW, "MAX_BYTES", 1000)
    with pytest.raises(RW.WorkbookTooLarge):
        _build(solved)


def test_views_resolve_from_the_selected_cards_plus_extras():
    scope = {"groups": ["commercial"], "options": {"commercial": ["investment_case"]}}
    assert registry.resolve_views(scope) == ["investment"]
    assert registry.resolve_views(scope, ["prices", "", "prices"]) == ["prices", "investment"]
    assert registry.resolve_views(None, all_=True) == [v.view_id for v in registry.workbook_views()]
    with pytest.raises(registry.UnknownView):
        registry.resolve_views(scope, ["nope"])
    with pytest.raises(ValueError):
        registry.register("summary")


def test_round_trip_and_libreoffice_recalculates(solved, tmp_path):
    rep = _report()
    blob = _build(solved, report=rep, views=["investment"])
    wb = _wb(blob)
    assert wb.sheetnames[:2] == ["About", "Overview"]
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice is None:
        pytest.skip("LibreOffice is not installed here")
    src = tmp_path / "in" / "wb.xlsx"
    src.parent.mkdir()
    src.write_bytes(blob)
    out = tmp_path / "out"
    subprocess.run([soffice, "--headless", "--norestore", f"-env:UserInstallation=file://{tmp_path}/lo",
                    "--convert-to", "xlsx", "--outdir", str(out), str(src)],
                   check=True, capture_output=True, timeout=180)
    calc = load_workbook(out / "wb.xlsx", data_only=True)["Overview"]
    npv_row = _row(calc, "NPV (live formula)")
    assert _approx(npv_row[1].value, rep.npv_at_wacc)
    total, served = _row(calc, "Total system cost"), _row(calc, "Energy served")
    assert _approx(_row(calc, "System LCOE")[3].value, total[3].value * 1000 / served[3].value)


# ── the route ─────────────────────────────────────────────────────────────

def test_route_says_not_run_yet_before_a_solve(client, install_network):
    n = pypsa.Network()
    n.add("Bus", "A")
    install_network(n)
    r = client.get(URL)
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["error_kind"] == "results_workbook_no_run"
    assert d["message"] == "Not run yet: nothing has been solved."


def _about(r):
    return {row[0].value: row[1].value for row in _wb(r.content)["About"].iter_rows()}


def test_route_refuses_a_stale_run_and_exports_the_stored_one_on_request(client, install_network):
    """Reports 09 (GK B B1): `stored_export` marks exactly the refusals `stored=true` lifts. Each of those
    exports the last run with stored=true, and About names the cause the Exports tab gave (UX 2 (1) c4)."""
    install_network(_network())
    r = client.get(URL)  # no solve fingerprint recorded: not current
    d = r.json()["detail"]
    assert r.status_code == 409 and d["error_kind"] == "results_workbook_stale"
    assert d["message"] == results_router.WORKBOOK_UNCONFIRMED_MESSAGE
    assert d["stored_export"] is True
    r = client.get(URL, params={"stored": "true"})
    assert r.status_code == 200
    assert _about(r)["Results"] == (
        "Not confirmed current: this run recorded no input fingerprint. "
        "These are its stored results, exported on request.")
    with pytest.MonkeyPatch.context() as mp:
        import services.workflow_tools as wt

        mp.setattr(wt, "solve_freshness", lambda ctx=None: {
            "inputs_changed_since_solve": True, "results_current": False})
        r = client.get(URL)
        d = r.json()["detail"]
        assert r.status_code == 409 and d["error_kind"] == "results_workbook_stale"
        assert d["message"] == results_router.WORKBOOK_OUT_OF_DATE_MESSAGE
        assert d["stored_export"] is True
        r = client.get(URL, params={"stored": "true"})
        assert r.status_code == 200
        assert _about(r)["Results"] == (
            "Out of date: the inputs changed after this run. "
            "These are its stored results, exported on request.")
    with pytest.MonkeyPatch.context() as mp:  # a running solve: stored=true is refused too, so no button
        mp.setattr(results_router, "_solver_in_flight", lambda: True)
        for params in ({}, {"stored": "true"}):
            r = client.get(URL, params=params)
            assert r.status_code == 409 and r.json()["detail"]["error_kind"] == "results_workbook_stale"
            assert "stored_export" not in r.json()["detail"]
    with pytest.MonkeyPatch.context() as mp:  # a past run: refused with or without stored, so no button
        from services import run_evidence

        mp.setattr(run_evidence, "get_run_evidence", lambda run_id: {"run_id": run_id})
        for params in ({"run_id": "an-older-run"}, {"run_id": "an-older-run", "stored": "true"}):
            r = client.get(URL, params=params)
            assert r.status_code == 409 and r.json()["detail"]["error_kind"] == "results_workbook_past_run"
            assert "stored_export" not in r.json()["detail"]


def test_route_exports_a_current_run_with_the_stored_case(client, install_network, monkeypatch):
    import services.workflow_tools as wt

    install_network(_network())
    monkeypatch.setattr(wt, "solve_freshness",
                        lambda ctx=None: {"inputs_changed_since_solve": False, "results_current": True})
    results_router._state[IC_REPORT_STORE_KEY] = _report().model_dump(mode="json")
    try:
        r = client.get(URL, params={"views": "investment,prices"})
        assert r.status_code == 200
        wb = _wb(r.content)
        assert "Case Summary" in wb.sheetnames
        assert client.get(URL, params={"views": "bogus"}).json()["detail"]["error_kind"] \
            == "unknown_result_view"
        monkeypatch.setattr(RW, "MAX_BYTES", 1000)
        r = client.get(URL)
        assert r.status_code == 413 and r.json()["detail"]["error_kind"] == "file_too_large"
    finally:
        results_router._state.pop(IC_REPORT_STORE_KEY, None)


def test_the_route_reads_the_case_by_the_rule_its_own_route_reads(
        client, install_network, monkeypatch):
    """GK I1: the case and the business case in the export are out of date whenever the
    investment case's route says so, here on a run an edit has since left."""
    import services.workflow_tools as wt
    from services.finance import investment_case_runner as icr
    from services.provenance_graph import runs

    install_network(_network())
    monkeypatch.setattr(wt, "solve_freshness",
                        lambda ctx=None: {"inputs_changed_since_solve": False, "results_current": True})
    monkeypatch.setattr(results_router, "_dispatch_ready", lambda n: True)
    monkeypatch.setattr(results_router, "_ic_current_assumptions", lambda: (("k", {}), None))
    monkeypatch.setattr(icr, "staleness", lambda stored, current, reason=None: {
        "present": True, "stale": False, "changed": []})
    seen = {}
    real = RW.build_results_workbook
    monkeypatch.setattr(RW, "build_results_workbook",
                        lambda inp: (seen.update(case=inp.case_state, bc=inp.bc_state), real(inp))[1])
    state = results_router._state
    state[IC_REPORT_STORE_KEY] = _report().model_dump(mode="json")
    state["business_case_report"] = {"ic_assumptions_hash": "k", "inputs_digest": None}
    try:
        for kept in (False, True):
            monkeypatch.setattr(runs, "kept_run_stale", lambda ctx=None, kept=kept: kept)
            assert client.get(URL, params={"views": "investment"}).status_code == 200
            assert seen["case"]["stale"] is kept
            assert ("investment_case" in seen["bc"]["changed"]) is kept
        # A business case of another owner's case (GK ask 1): the case itself is current.
        monkeypatch.setattr(runs, "kept_run_stale", lambda ctx=None: False)
        other = _report().model_dump(mode="json")
        other["sections"]["project"] = {"payload": {"provenance": {"finance_case_hash": "another owner's"}}}
        monkeypatch.setattr(results_router, "_ics_stored_report", lambda: other)
        assert client.get(URL, params={"views": "investment"}).status_code == 200
        assert seen["case"]["stale"] is False
        assert "investment_case" in seen["bc"]["changed"]
    finally:
        state.pop(IC_REPORT_STORE_KEY, None)
        state.pop("business_case_report", None)


def test_a_case_without_an_lcoe_says_why_in_one_sentence_everywhere(solved):
    """E5-02: the workbook, the report and the chat repeat the case's own sentence."""
    from services.chat_tools import _ic_summary
    from services.finance.added_energy import ALMOST_NO_ENERGY, NOT_ESTABLISHED, WORDS, not_established_words
    from services.reports import chapters

    assert not_established_words(["x", NOT_ESTABLISHED + ALMOST_NO_ENERGY]) == WORDS[ALMOST_NO_ENERGY]
    assert not_established_words(["lcoe_on_incremental_value"]) is None
    why = WORDS[ALMOST_NO_ENERGY]
    rep = _report().model_copy(update={"lcoe_finance_consistent_eur_per_mwh": None})
    rep.sections["project"].payload["lcoe_not_established"] = why
    ws = _wb(_build(solved, report=rep, views=["investment"]))["Overview"]
    row = _row(ws, next(label for key, label, _u, _r in CASE_ROWS if key == "lcoe_financial"))
    assert row[1].value is None and row[3].value.endswith(f": no LCOE, because {why}")
    stored = rep.model_dump(mode="json")
    assert _ic_summary({}, stored)["lcoe_not_established"] == why
    assert f"Investment case: no LCOE, because {why}." in chapters.investment_disclosures(chapters.investment_payload(stored))


def test_the_overview_names_a_purchase_the_npv_leaves_out(solved):
    """DC study chain 61: a built asset without an owner, under the NPV it is missing from."""
    from services.finance.without_owner import without_owner_flag, without_owner_words

    rep = _report()
    labels = [r[0].value for r in _wb(_build(solved, report=rep, views=["investment"]))["Overview"].iter_rows()]
    assert "Caveat" not in labels
    flags = ["not_built:x", without_owner_flag("scgt_new", "EUR", 5.0)]
    rep.sections["project"].payload["flags"] = flags
    ws = _wb(_build(solved, report=rep, views=["investment"]))["Overview"]
    row = _row(ws, "Caveat")
    assert row[1].value == without_owner_words(flags)
    assert row[0].row == _row(ws, "NPV in the stored report")[0].row + 1


def test_an_irr_that_hangs_on_its_early_income_has_its_note_everywhere(solved):
    """IRR-NOTE-1: the workbook, the report and the chat say the case's own note, and the report's
    summary leaves the IRR out of its headline figures."""
    from services.chat_tools import _ic_summary
    from services.reports import chapters, evidence

    note = "The first payment is 3.0 % of all investment. Without ..."
    rep = _report()
    rep.sections["project"].payload["irr_notes"] = {"project_post_tax": note, "equity_pre_tax": note}
    ws = _wb(_build(solved, report=rep, views=["investment"]))["Overview"]
    noted = {key: str(_row(ws, label)[3].value).endswith(f". {note}")
             for key, label, _u, _r in CASE_ROWS if key.startswith("irr")}
    assert noted == {"irr_project_pre_tax": False, "irr_project_post_tax": True,
                     "irr_equity_pre_tax": True, "irr_equity_post_tax": False}
    stored = rep.model_dump(mode="json")
    said = _ic_summary({}, stored)
    assert set(said["irrs_with_a_note"]) == {"project_post_tax_irr", "equity_pre_tax_irr"}
    assert said["irrs_with_a_note"]["project_post_tax_irr"] == {"value": 0.095, "note": note}
    assert "project_post_tax_irr" not in said["headlines"] and "project_pre_tax_irr" in said["headlines"]
    payload = chapters.investment_payload(stored)
    assert f"Investment case, project IRR after tax: {note}" in chapters.investment_disclosures(payload)
    assert "irr_notes" not in chapters.investment_payload(_report().model_dump(mode="json"))

    def headline(p):
        section = evidence.EvidenceSection(section_id=chapters.INVESTMENT, title="t", kind="investment", status="ok",
                                           payload=p)
        return [r[0] for r in evidence.summary_figures_table({chapters.INVESTMENT: section}).rows]

    assert "Project IRR after tax" not in headline(payload) and "Project IRR before tax" in headline(payload)


@pytest.mark.parametrize("part, words", [("case_rules", "how the app works out this case"),
                                         ("solve_rules", "how the app solves this project")])
def test_a_case_stale_by_the_apps_rules_says_so_in_words(solved, part, words):
    """E5-01, E1-02: the rule is the app's own, so no text prints its key."""
    from services.chat_tools import _ic_summary
    from services.ic_counterfactual import reason_words
    from services.reports.chapters import investment_disclosures

    state = {"present": True, "stale": True, "changed": [part], "reason": "inputs_changed"}
    wb = _wb(_build(solved, report=_report(), case_state=state, views=["investment"]))
    texts = [str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None]
    assert sum(f"changed since: {words}" in t for t in texts) == 2
    assert not any(part in t for t in texts)
    chat = _ic_summary({"report": {"present": True, "stale": True, "changed": ["finance", part]}},
                       {"sections": {}})
    assert chat["report"]["changed"] == ["finance", words]
    assert "its inputs or the app's calculation changed" in investment_disclosures({"stale": True})[0]
    assert reason_words({"reasons": [f"changed:{part}"]}) == \
        f"{words[0].upper()}{words[1:]} changed since the case"


def test_a_stale_case_is_labelled_and_its_figures_not_shown(solved):
    state = {"present": True, "stale": True, "changed": ["dispatch"], "reason": "inputs_changed"}
    wb = _wb(_build(solved, report=_report(), case_state=state, views=["investment"]))
    ws = wb["Overview"]
    assert "investment case from an earlier run (changed since: dispatch)" in \
        _row(ws, "Investment case")[1].value
    for _key, label, _unit, _read in CASE_ROWS:
        row = _row(ws, label)
        assert row[1].value is None and row[3].value.startswith("not_established")
    assert len(ws._charts) == 2  # no cash-flow chart for a case not shown
    assert "from an earlier run" in _row(wb["About"], "Investment case")[1].value


def test_case_sheets_equal_the_standalone_case_export(solved):
    from services.finance.export_xlsx import build_workbook

    rep = _report()
    wb = _wb(_build(solved, report=rep, views=["investment"]))
    alone = _wb(build_workbook(rep))
    assert not wb.defined_names
    titles = set(wb.sheetnames)
    for ws in alone.worksheets:
        copy = wb[case_sheet_title(ws.title)]
        for row in ws.iter_rows():
            for c in row:
                d = copy[c.coordinate]
                if ws.title == "About" and ws.cell(c.row, 1).value == "Generated at":
                    continue  # the build's own clock
                assert (d.value, d.data_type, d.number_format) == \
                    (c.value, c.data_type, c.number_format), (ws.title, c.coordinate)
    # No formula anywhere names a sheet that is not in the workbook.
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if c.data_type == "f" and "!" in c.value:
                    assert c.value.split("!")[0].strip("='") in titles, c.value


# ── energy served: the cost weighting and the lost-load capture (GK B (8)) ──

SERVED = 235.0 * 2190.0 * 10.0 / 1e3          # GWh per period, no lost load


def test_energy_served_and_lcoe_use_the_cost_weighting_not_the_energy_one(split_weights):
    n = split_weights
    cb = compute_cost_breakdown(n, SolverConfig())
    ws = _wb(_build(n))["Overview"]
    served, total = _row(ws, "Energy served"), _row(ws, "Total system cost")
    for j in (1, 2):
        assert _approx(served[j].value, SERVED)              # 2190, not 1000
    assert _approx(served[3].value, 2 * SERVED)
    lcoe = _row(ws, "System LCOE")
    assert lcoe[3].value == f"={total[3].coordinate}*1000/{served[3].coordinate}"
    assert _approx(total[3].value * 1000 / served[3].value, cb["total"] / (2 * 235.0 * 2190.0 * 10.0))


def test_energy_served_is_load_less_the_captured_lost_load(solved):
    lost = pd.DataFrame({"L": [5.0, 0.0, 10.0, 0.0] * 2}, index=solved.snapshots)
    ws = _wb(_build(solved, lost_load={"lost_load_t": lost, "lost_load_total_mwh": 1.0}))["Overview"]
    served = _row(ws, "Energy served")
    for j in (1, 2):
        assert _approx(served[j].value, (235.0 - 15.0) * 2190.0 * 10.0 / 1e3)
    assert _approx(served[3].value, 2 * (235.0 - 15.0) * 2190.0 * 10.0 / 1e3)


@pytest.mark.parametrize("lost_load, voll", [
    ({"lost_load_t": None, "lost_load_total_mwh": None}, 0.0),    # the capture's total unknown
    ({}, 1000.0),                                                  # VOLL on, no capture: it failed
    (None, 1000.0),
])
def test_an_unknown_lost_load_makes_energy_and_lcoe_not_established(solved, lost_load, voll):
    ws = _wb(_build(solved, lost_load=lost_load, cfg=SolverConfig(voll=voll)))["Overview"]
    served, lcoe = _row(ws, "Energy served"), _row(ws, "System LCOE")
    assert [served[j].value for j in (1, 2, 3)] == [None, None, None]
    assert "not_established" in served[5].value
    assert not any(isinstance(lcoe[j].value, str) and lcoe[j].value.startswith("=")
                   for j in (1, 2, 3))


def test_route_calls_a_kept_run_after_an_edit_out_of_date_not_unrun(client, install_network, monkeypatch):
    import services.provenance_graph.runs as runs

    n = pypsa.Network()
    n.add("Bus", "A")
    install_network(n)
    monkeypatch.setattr(runs, "kept_run_stale", lambda ctx=None: True)
    r = client.get(URL)
    assert r.status_code == 409 and r.json()["detail"]["error_kind"] == "results_workbook_stale"
    # No dispatch and no solve snapshot to export: the plain refusal, with stored=true too (RPT-09-SNAP-1).
    for params in ({}, {"stored": "true"}):
        assert client.get(URL, params=params).json()["detail"] == {
            "error_kind": "results_workbook_stale", "message": results_router.WORKBOOK_STALE_MESSAGE}


def test_route_calls_a_shape_stale_dispatch_out_of_date_not_unrun(client, install_network):
    n = _network()
    n.add("Generator", "added_after_the_solve", bus=n.buses.index[0], p_nom=1.0)
    install_network(n)
    r = client.get(URL)
    assert r.status_code == 409 and r.json()["detail"]["error_kind"] == "results_workbook_stale"


def test_chat_tool_keeps_the_stale_kind_for_a_kept_run(install_network, monkeypatch):
    from fastapi import HTTPException
    import services.chat_tools as T
    import services.provenance_graph.runs as runs

    n = pypsa.Network()
    n.add("Bus", "A")
    install_network(n)
    monkeypatch.setattr(runs, "kept_run_stale", lambda ctx=None: True)
    with pytest.raises(HTTPException) as exc:
        T.export_results_workbook()
    assert exc.value.detail["error_kind"] == "results_workbook_stale"


def test_the_case_sheets_say_when_the_case_is_out_of_date(solved):
    """The About sheet copied from the investment case carries the case's own state."""
    rep = _report()

    def line(state):
        sheets = _wb(_build(solved, report=rep, case_state=state, views=["investment"])).worksheets
        # The workbook's own About has a "Results" row too: the case's comes with its copied sheets.
        return [r[1].value for ws in sheets for r in ws.iter_rows(max_col=2)
                if r[0].value == "Results"][1:]

    assert line({"stale": False}) == ["Up to date with the project's inputs when exported"]
    (said,) = line({"stale": True, "changed": ["finance"], "current_hash": "x"})
    assert said.endswith("Run the investment case again.")


def test_the_overview_names_the_tariff_the_solve_charged(solved, monkeypatch):
    """Tariff and contract terms belong to no component, so no carrier's Opex holds them: their own row,
    and nothing of them left in the reconciliation."""
    from services.results import cost_breakdown

    cb = cost_breakdown.compute_cost_breakdown(solved, SolverConfig())
    plain = _wb(_build(solved))["Overview"]
    assert not any("Tariff and contract" in str(r[0].value) for r in plain.iter_rows())
    for block, eur in ((cb, 22.5e6), (cb["by_period"][0], 7.5e6), (cb["by_period"][1], 15.0e6)):
        block["by_component"].append({"component": "Commercial", "capex": 0.0, "opex": eur})
        block["total"] += eur
    monkeypatch.setattr(cost_breakdown, "compute_cost_breakdown", lambda *a, **k: cb)
    ws = _wb(_build(solved))["Overview"]
    terms = _row(ws, "Tariff and contract terms (not in Capex or Opex above)")
    assert [c.value for c in terms[1:4]] == pytest.approx([7.5, 15.0, 22.5])
    rec = _row(ws, "Reconciliation: total system cost − (annualised capex + opex + the terms not in them)")
    total, cap, op = (_row(ws, x) for x in ("Total system cost", "Capex, annualised (incl. fixed O&M)", "Opex"))
    for j in (1, 2, 3):
        assert rec[j].value == (f"={total[j].coordinate}-({cap[j].coordinate}+{op[j].coordinate}"
                                f"+{terms[j].coordinate})")
