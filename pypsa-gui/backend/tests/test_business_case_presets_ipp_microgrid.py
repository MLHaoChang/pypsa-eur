# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""BC-ALL slice 12: the IPP hybrid and microgrid presets (spec §6.6, §6.7).

Locked ledger streams are never lines (G2); unserved microgrid load earns no tariff and no
VoLL appears (B4); GK B ruling C3 puts the EaaS-fee help in the preset."""

from __future__ import annotations

import dataclasses

import pytest

from models.business_case import LineItem
from services.business_case import linked_outputs as L
from services.business_case import presets as P
from services.finance.business_case import DoubleCount, build_business_case, pnl
from models.finance import TerminalValueRule
from services.finance.case import LpBasis, TemplateLine
from services.finance.engine import run_case
from tests.test_business_case_engine import PACK, _ic, _inputs, _line
from tests.test_business_case_guards import OPS, _by_year
from tests.test_business_case_linked_outputs import _built

IPP = "eh_ipp_hybrid"
MG = ("eh_microgrid", "eh_microgrid_staged")
CASES = {IPP: "ipp_hybrid", MG[0]: "microgrid", MG[1]: "microgrid"}


def _ids(template: str) -> set[str]:
    n, solve = _built(template)
    return {s.id for s in L.catalogue(n, solve)}


def _linked_ids(template: str) -> set[str]:
    rows = P.preset(template, CASES[template], currency="EUR").lines + [
        o.line for o in P.offered_rows(template)
    ]
    return {
        ln.quantity_source.removeprefix("linked:").rpartition("@")[0]
        for ln in rows
        if ln.quantity_source.startswith("linked:")
    }


def test_the_ipp_rows_are_spec_6_6():
    case = P.preset(IPP, "ipp_hybrid", currency="EUR")
    by = {ln.name: ln for ln in case.lines}
    assert case.preset == "eh_ipp_hybrid.ipp_hybrid@1"
    cap = by["Capacity payment (BESS, firm capacity)"]
    assert (cap.kind, cap.category, cap.unit) == (
        "revenue",
        "capacity_payment",
        "kW_year",
    )
    assert cap.quantity_source == "linked:capacity.StorageUnit.bess@1"
    # linked_share is the contracted share only (#1430 F2); the de-rating is its own
    # typed field, empty until the user sets it (walk 04, GK B2 Q1/Q2).
    assert cap.linked_share is None and cap.derating is None
    assert "de-rating" in cap.note and "Per de-rated kW" in cap.hint.note
    goo = by["Guarantees of origin"]
    assert goo.quantity_source == "typed" and goo.unit == "MWh"
    assert "never above the renewable generation" in goo.note
    assert (goo.hint.low, goo.hint.high, goo.hint.unit) == (0.3, 2.0, "EUR/MWh")
    assert (cap.hint.low, cap.hint.high, cap.hint.unit) == (20.0, 60.0, "GBP/kW_year")
    leases = [ln for ln in case.lines if ln.category == "land"]
    assert {ln.quantity_source for ln in leases} == {
        "linked:capacity.Generator.wind_farm@1",
        "linked:capacity.Generator.pv_plant@1",
    }
    assert all(ln.unit == "MW_year" and ln.price is None for ln in leases)
    assert by["Insurance"].quantity_source == "share_of:capex"
    # Revenue prices are never a default; PPAs, export and CfD are not lines (G2).
    assert all(ln.price is None for ln in case.lines if ln.kind == "revenue")
    assert not [
        ln for ln in case.lines if "ppa" in ln.name.lower() or "cfd" in ln.name.lower()
    ]
    assert not [
        ln for ln in case.lines if ln.quantity_source.startswith("linked:export")
    ]
    # Only the plant capex life is a pack default, recorded `assumed` with its source (#21).
    assert [(ln.name, sorted(ln.assumed)) for ln in case.lines if ln.assumed] == [
        ("Plant capex", ["life_years"])
    ]
    assert not any(ln.price is not None for ln in case.lines if ln.kind == "revenue")


@pytest.mark.parametrize("template", MG)
def test_the_microgrid_rows_are_spec_6_7(template):
    case = P.preset(template, "microgrid", currency="EUR")
    by = {ln.name: ln for ln in case.lines}
    assert case.preset == "eh_microgrid.microgrid@1"
    for name, load in (
        ("Energy tariff, residential", "residential"),
        ("Energy tariff, hospital", "hospital_load"),
    ):
        ln = by[name]
        assert (ln.kind, ln.category, ln.unit) == ("revenue", "tariff", "MWh")
        assert ln.quantity_source == f"linked:served_load.{load}@1"
        assert ln.price is None
    # The EaaS fee is off by default: an offered row, typed, never a line.
    assert not [ln for ln in case.lines if ln.category == "service_fee"]
    (eaas,) = [o for o in P.offered_rows(template) if o.line.category == "service_fee"]
    assert (eaas.line.unit, eaas.line.quantity_source) == ("unit_month", "typed")
    # GK B ruling C3: the help names the locked rows and says they stop duplication.
    assert (
        "from the energy model" in eaas.line.note
        and "stop duplication" in eaas.line.note
    )
    assert {ln.category for ln in case.lines if ln.kind == "opex"} == {
        "staff",
        "maintenance",
        "insurance",
    }


@pytest.mark.parametrize("template", CASES)
def test_every_linked_id_exists_on_the_built_template(template):
    ids = _linked_ids(template)
    assert ids and ids <= _ids(template)


def test_g2_a_linked_export_line_on_the_ipp_is_refused_double_count():
    assert "export.grid_export" in _ids(
        IPP
    )  # the catalogue offers it; the ledger prices it
    ic = _ic(lines=(TemplateLine("export", "energy_export", 120.0, "export"),))
    ln = _line(
        name="GOs on export",
        category="other",
        unit="MWh",
        quantity=None,
        quantity_source="linked:export.grid_export@1",
    )
    s = L.Series("export.grid_export", "MWh", {None: 10.0}, {})
    with pytest.raises(DoubleCount) as e:
        build_business_case(ic, _inputs(ln), {ln.name: s})
    assert e.value.stream == "energy_export"


def _ipp_filled() -> list[LineItem]:
    rows = []
    for ln in P.preset(IPP, "ipp_hybrid", currency="USD").lines:
        d = ln.model_dump()
        if ln.kind == "revenue":
            d.update(price=10.0, indexation=0.0)
            if ln.category == "capacity_payment":
                d.update(derating=1.0)  # the whole capacity: the hand check below
            if ln.quantity_source == "typed":
                d.update(quantity=100.0)
        elif ln.kind == "capex":
            d.update(quantity=1.0, price=1000.0, life_years=ln.life_years or 10.0)
        elif ln.category == "insurance":
            d.update(quantity=0.01)
        else:
            d.update(price=5.0)
        rows.append(LineItem.model_validate(d))
    return rows


def test_the_ipp_business_case_revenue_includes_the_ppa_exactly_once():
    ppa = TemplateLine("asset:ppa_wind", "ppa_settlement", 5000.0, "ppa")
    ic = _ic(lines=(ppa, TemplateLine("fom", "fom", -20.0, "opex")), analysis_years=8)
    base = build_business_case(ic, _inputs(), {})
    rows = _ipp_filled()
    series = {
        "Capacity payment (BESS, firm capacity)": L.Series(
            "capacity.StorageUnit.bess", "kW_year", {None: 10000.0}, {}
        ),
        "Land lease, wind farm": L.Series(
            "capacity.Generator.wind_farm", "MW_year", {None: 40.0}, {}
        ),
        "Land lease, PV plant": L.Series(
            "capacity.Generator.pv_plant", "MW_year", {None: 60.0}, {}
        ),
    }
    bc = build_business_case(ic, _inputs(*rows), series)
    r, r0 = run_case(bc.case, PACK), run_case(base.case, PACK)
    for y in OPS:
        keys = _by_year(bc)[y]
        assert [k for k, v in keys.items() if v.stream == "ppa_settlement"] == [
            "asset:ppa_wind"
        ]
        assert (
            keys["asset:ppa_wind"].amount == _by_year(base)[y]["asset:ppa_wind"].amount
        )
    typed = {ln.name: ln for ln in rows}
    # Revenue = the locked PPA + the two preset revenue lines; the PPA is not added again.
    i = [int(v) for v in r.tl.years].index(2031)
    added = pnl(r).rows["revenue"][i] - pnl(r0).rows["revenue"][i]
    assert added > 0
    gos = typed["Guarantees of origin"]
    cap = typed["Capacity payment (BESS, firm capacity)"]
    assert added == pytest.approx(
        cap.price * 10000.0 + gos.price * gos.quantity, rel=0.05
    )


def test_b4_unserved_microgrid_load_earns_no_tariff_and_no_voll_appears():
    case = P.preset("eh_microgrid", "microgrid", currency="USD")
    rows = []
    for ln in case.lines:
        d = ln.model_dump()
        if ln.kind == "revenue":
            d.update(price=100.0, indexation=0.0)
        rows.append(LineItem.model_validate(d))
    revenue = [r for r in rows if r.kind == "revenue"]
    full = {
        r.name: L.Series(r.quantity_source[7:-2], "MWh", {None: 1000.0}, {})
        for r in revenue
    }
    short = {
        r.name: L.Series(r.quantity_source[7:-2], "MWh", {None: 600.0}, {})
        for r in revenue
    }
    ic = _ic(lines=(TemplateLine("fom", "fom", -20.0, "opex"),), analysis_years=8)
    a = build_business_case(ic, _inputs(*revenue), full)
    b = build_business_case(ic, _inputs(*revenue), short)
    for y in OPS:
        for name in full:
            assert _by_year(b)[y][name].amount == pytest.approx(
                _by_year(a)[y][name].amount * 0.6
            )
        # The 400 MWh unserved is priced by no line: no VoLL, shed or lost-load row.
        assert not [
            k
            for k in _by_year(b)[y]
            if any(w in k.lower() for w in ("voll", "lost_load", "shed", "lost_"))
        ]


def test_c3_a_served_load_line_against_a_valued_eaas_fee_is_refused():
    ic = _ic(lines=(TemplateLine("eaas", "eaas_fee", 100.0, "tariff"),))
    ln = _line(
        name="Tariff",
        category="tariff",
        unit="MWh",
        quantity=None,
        quantity_source="linked:served_load.residential@1",
    )
    s = L.Series("served_load.residential", "MWh", {None: 10.0}, {})
    with pytest.raises(DoubleCount) as e:
        build_business_case(ic, _inputs(ln), {ln.name: s})
    assert e.value.stream == "eaas_fee"


def _filled(template: str) -> list[LineItem]:
    if template == IPP:
        return _ipp_filled()
    rows = []
    for ln in P.preset(template, "microgrid", currency="USD").lines:
        d = ln.model_dump()
        if ln.kind == "revenue":
            d.update(price=100.0, indexation=0.0)
        elif ln.kind == "capex":
            d.update(quantity=1.0, price=1000.0, life_years=ln.life_years or 10.0)
        elif ln.category in ("insurance", "maintenance"):
            d.update(quantity=0.01)
        elif ln.category == "staff":
            d.update(quantity=2.0, price=50.0)
        rows.append(LineItem.model_validate(d))
    return rows


@pytest.mark.parametrize("template", CASES)
def test_f3_every_share_has_a_plant_capex_base_that_is_not_a_replacement_lump(template):
    lines = _filled(template)
    shares = [ln for ln in lines if ln.source == "share_of"]
    assert shares
    for ln in shares:
        kind, _, cat = ln.quantity_source.split(":", 1)[1].partition("/")
        base = [b for b in lines if b.kind == kind and (not cat or b.category == cat)]
        assert [
            b
            for b in base
            if b.refresh_years is None and "replacement" not in b.name.lower()
        ], ln.name


@pytest.mark.parametrize("template", CASES)
def test_g2_each_capex_line_is_in_at_most_one_maintenance_share_base(template):
    lines = _filled(template)
    shares = [
        ln for ln in lines if ln.source == "share_of" and ln.category == "maintenance"
    ]
    for cap in (ln for ln in lines if ln.kind == "capex"):
        bases = []
        for sh in shares:
            kind, _, cat = sh.quantity_source.split(":", 1)[1].partition("/")
            if kind == "capex" and (not cat or cap.category == cat):
                bases.append(sh.name)
        assert len(bases) <= 1, (cap.name, bases)


def test_21_the_ipp_preset_runs_once_only_prices_are_typed():
    """Prices (and the plant capex quantity) are all a user types: no indexation, life or
    terminal-value refusal remains, and NPV, IRR and payback are established."""
    ppa = TemplateLine("asset:ppa_wind", "ppa_settlement", 5000.0, "ppa")
    ppa = TemplateLine("asset:ppa_wind", "ppa_settlement", 5000.0, "ppa")
    # The IPP template's own method: the remaining life (its replacement rule is
    # `part_lifetimes`); `_rla_ic` is IB-B PR C's fixture for it, with an LP rate.
    ic = dataclasses.replace(
        _ic(
            lines=(ppa, TemplateLine("fom", "fom", -20.0, "opex")),
            analysis_years=8,
            terminal_value=TerminalValueRule(method="remaining_life_annuity"),
            replacement_rule="part_lifetimes",
        ),
        lp_basis=LpBasis(discount_rate=0.06),
    )
    rows = []
    for ln in P.preset(IPP, "ipp_hybrid", currency="USD").lines:
        d = ln.model_dump()
        if ln.kind == "revenue":
            # Prices, and the capacity payment's de-rating (a typed input since IB-B PR B).
            # Indexation: the apply reads the finance inputs' rate (walk 05); 0.0 stands in.
            d.update(price=10.0, indexation=0.0)
            if d.get("category") == "capacity_payment":
                d.update(derating=0.9)
            if ln.quantity_source == "typed":
                d.update(quantity=100.0)
        elif ln.kind == "capex":
            d.update(quantity=1.0, price=600000.0)
        elif ln.category == "insurance":
            d.update(quantity=0.01)
        else:
            d.update(price=5.0)
        rows.append(LineItem.model_validate(d))
    inputs = _inputs(*rows)
    assert not inputs.refusals(horizon=(2030, 2037), base_year=2030)
    series = {
        "Capacity payment (BESS, firm capacity)": L.Series(
            "capacity.StorageUnit.bess", "kW_year", {None: 10000.0}, {}
        ),
        "Land lease, wind farm": L.Series(
            "capacity.Generator.wind_farm", "MW_year", {None: 40.0}, {}
        ),
        "Land lease, PV plant": L.Series(
            "capacity.Generator.pv_plant", "MW_year", {None: 60.0}, {}
        ),
    }
    r = run_case(build_business_case(ic, inputs, series).case, PACK)
    for k in ("project_post_tax_npv", "project_post_tax_irr", "payback_years"):
        assert r.metrics.get(k) is not None, (k, r.op.reasons)
    # The three figures against arithmetic written here, on the case's own cash series
    # (not the engine's npv/irr/payback functions): end-of-year discounting at the WACC,
    # the rate that zeroes it by bisection, and the cumulative equity cash's first crossing.
    cash_p = [float(x) for x in r.cash["project_post_tax"]]
    cash_e = [float(x) for x in r.cash["equity_post_tax"]]

    def pv(rate):
        return sum(c / (1.0 + rate) ** t for t, c in enumerate(cash_p))

    lo, hi = -0.5, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2.0
        lo, hi = (mid, hi) if pv(mid) > 0.0 else (lo, mid)
    cum, back = 0.0, None
    for t, c in enumerate(cash_e):
        prev, cum = cum, cum + c
        if t > 0 and prev < 0.0 <= cum:
            back = (t - 1) + (-prev) / c
            break
    assert r.metrics["project_post_tax_npv"] == pytest.approx(
        pv(ic.inputs.wacc_nominal), rel=1e-9
    )
    assert r.metrics["project_post_tax_irr"] == pytest.approx(lo, abs=1e-6)
    assert back is not None
    assert r.metrics["payback_years"] == pytest.approx(back, abs=1e-9)
    # Hand computation: the plant capex (600 000, life 30 y from the pack) is valued at the
    # horizon on the annuity of its purchase over the years still to run: in the prices of the
    # last of the 8 years (2 % a year), at the real rate (END-VALUE-1).
    (term,) = [x for x in r.op.terminal_terms if x.asset == "Plant capex"]
    rate, life, left = 1.06 / 1.02 - 1.0, 30.0, term.remaining_years
    crf = rate / (1.0 - (1.0 + rate) ** -life)
    apf = (1.0 - (1.0 + rate) ** -left) / rate
    assert term.lifetime_years == 30.0 and 0.0 < left < life
    assert term.value == pytest.approx(600000.0 * 1.02**7 * crf * apf)


def test_21_a_stated_plant_capex_life_is_never_overwritten_by_the_default():
    f = P._for_template(IPP, P.PRESETS_DIR)
    lines = [ln.model_copy(deep=True) for ln in f.variants["ipp_hybrid"].lines]
    plant = next(ln for ln in lines if ln.name == "Plant capex")
    plant.life_years = 12.0
    out = _inputs(*lines).with_cost_defaults(P._pack(f), currency="GBP")
    got = next(ln for ln in out.lines if ln.name == "Plant capex")
    assert got.life_years == 12.0 and "life_years" not in got.assumed
    # Unstated, the same fill writes the pack's 30 years and records its source.
    fresh = P.preset(IPP, "ipp_hybrid", currency="GBP")
    p0 = next(ln for ln in fresh.lines if ln.name == "Plant capex")
    assert p0.life_years == 30.0 and p0.assumed["life_years"].source


def test_21_opex_prices_left_unset_refuse_the_run_so_no_margin_is_read_as_100_percent():
    """The EBITDA margin cannot read 100 % from opex lines that are zero only because
    they are unset: the lines are refused `cost_not_established` and the run is blocked,
    so no report (and no margin) exists."""
    rows = []
    for ln in P.preset(IPP, "ipp_hybrid", currency="USD").lines:
        d = ln.model_dump()
        if ln.kind == "revenue":
            d.update(price=10.0, indexation=0.0)
            if ln.quantity_source == "typed":
                d.update(quantity=100.0)
            if ln.category == "capacity_payment":
                d.update(derating=0.9)
        elif ln.kind == "capex":
            d.update(quantity=1.0, price=600000.0)
        rows.append(LineItem.model_validate(d))  # land leases and insurance left unset
    refused = _inputs(*rows).refusals(horizon=(2030, 2037), base_year=2030)
    unset = {
        r.args[0] if r.args else str(r)
        for r in refused
        if r.kind == "cost_not_established"
    }
    assert any("lines[2]" in x for x in unset) and any(
        "lines[3]" in x for x in unset
    ), refused
