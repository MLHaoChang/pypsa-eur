"""
A monthly-billed item on a template that represents a year with fewer than 12
billing months (IC U1 follow-up, item g; owner decision).

A week weighted to a year (Σw = 8,760 h) passes the C3 annual check with
factor 1, yet a demand charge is billed only for the month(s) the week
touches: the ledger's `per_item_sampled` is that month's charge. The rule:

1. f == 1 and fewer than 12 billing months present → each monthly item's line
   is None, flagged `monthly_item_months_missing:<item>:<months present>`, on
   the actual and the counterfactual side; the operating cash is then not
   established (plan C12).
2. With `FinanceInputs.annualise` the modelled months share twelve by how much of
   each is covered, as in the solve (E1-07), flagged `template_annualised_monthly:<item>:<factor>` (the unweighted-week
   path's flag); an item restricted to some months stays None.
3. Twelve weeks, one per month, weighted to their months: no change, no flag.

Hand numbers: the site's load peaks at 45 MW every evening, so the
counterfactual (the site without the PV and BESS) bills 45,000 kW × 9 €/kW =
405,000 € a month: × 12 = 4,860,000 € a year. The BESS shaves the actual peak
to 35.5 MW: 319,500 € a month, × 12 = 3,834,000 €.

The network is the probe's (`edge_hourly_year` cut to hourly weeks, the SOC
weighted by the 1 h step — the representative-period convention).
"""
from __future__ import annotations

import copy

import numpy as np
import pandas as pd
import pypsa
import pytest

from tests.fixtures.investment_case import edge_hourly_year as EY
from tests.test_finance_case_adapter import OWNED, _case, _fin
from tests.test_value_flow_reconciliation import DEMAND, FIXED, REF, TOU, _solve

CF_YEAR = 45_000.0 * 9.0 * 12                  # 4,860,000
ACT_YEAR = 35_500.0 * 9.0 * 12                 # 3,834,000


def _m12_index():
    parts = []
    for m in range(1, 13):
        d = pd.Timestamp(2030, m, 1)
        d += pd.Timedelta(days=(7 - d.weekday()) % 7)
        parts.append(pd.date_range(d, periods=168, freq="h"))
    return parts[0].append(parts[1:])


def _build(start: str):
    import pypsa

    n = pypsa.Network()
    if isinstance(start, str) and start == "M12":
        idx = _m12_index()
        weight = np.array([pd.Period(f"2030-{m:02d}", freq="M").days_in_month * 24.0 / 168
                           for m in idx.month])
    else:
        idx = start if isinstance(start, pd.DatetimeIndex) else \
            pd.date_range(start, periods=168, freq="h")
        weight = 8760.0 / len(idx)
    n.set_snapshots(idx)
    n.snapshot_weightings.loc[:, "objective"] = weight
    n.snapshot_weightings.loc[:, "generators"] = weight
    n.snapshot_weightings.loc[:, "stores"] = 1.0
    for b in ("grid", "poc", "site"):
        n.add("Bus", b, carrier="AC")
    for c in ("AC", "grid", "solar", "battery"):
        n.add("Carrier", c)
    n.add("Generator", "grid_supply", bus="grid", carrier="grid", p_nom=200.0, marginal_cost=60.0)
    n.add("Generator", "grid_sink", bus="grid", carrier="grid", p_nom=200.0, p_max_pu=0.0,
          p_min_pu=-1.0, marginal_cost=0.0)
    n.add("Link", "import", bus0="grid", bus1="poc", p_nom=80.0, eh_role="grid_import",
          carrier="AC")
    n.add("Link", "export", bus0="poc", bus1="grid", p_nom=80.0, carrier="AC", marginal_cost=0.0)
    n.add("Link", "poc_site", bus0="poc", bus1="site", p_nom=200.0, p_min_pu=-1.0, carrier="AC")
    pv, load = EY._profiles(idx)
    n.add("Generator", "pv", bus="site", carrier="solar", p_nom=40.0, p_max_pu=pv,
          marginal_cost=0.0, overnight_cost=EY.PV_OVERNIGHT_PER_MW,
          discount_rate=EY.DISCOUNT_RATE, lifetime=EY.PV_LIFETIME)
    n.add("StorageUnit", "bess", bus="site", carrier="battery", p_nom=10.0, max_hours=4.0,
          efficiency_store=0.95, efficiency_dispatch=0.95, cyclic_state_of_charge=True,
          marginal_cost=0.5, overnight_cost=EY.BESS_OVERNIGHT_PER_MW,
          discount_rate=EY.DISCOUNT_RATE, lifetime=EY.BESS_LIFETIME)
    n.add("Load", "site_load", bus="site", p_set=load)
    n.links_t["ic_export_price"] = pd.DataFrame({"export": np.full(len(idx), 30.0)}, index=idx)
    return n


def _commercial(items=(TOU, DEMAND, FIXED)) -> dict:
    return {"poc_link": "import", "export_link": "export", "export_price_ref": REF,
            "import_tariff": {"id": "t", "name": "t", "jurisdiction": "US",
                              "valid_from": "2029-01-01", "items": copy.deepcopy(list(items))},
            "contracts": [], "value_flows": copy.deepcopy(OWNED)}


def _lines(t) -> dict:
    return {ln.key: ln for ln in t.lines}


def _solved(start, items=(TOU, DEMAND, FIXED)):
    return _solve(_build(start), _commercial(items))


@pytest.mark.live_solve
def test_a_weighted_january_week_makes_the_demand_line_none_with_the_flag(reset_backend):
    from services.finance.engine import run_case

    n, cfg = _solved("2030-01-07 00:00")
    assert float(n.snapshot_weightings.objective.sum()) == pytest.approx(8760.0)
    case = _case(n, cfg)
    (t,), (cf,) = case.templates, case.counterfactual
    act, cfl = _lines(t), _lines(cf)
    assert act["bill:demand"].amount is None and cfl["bill:demand"].amount is None
    assert "monthly_item_months_missing:demand:1" in case.flags
    assert not any(f.startswith("template_annualised") for f in case.flags)
    # Energy and the fixed charge are a represented year already: unchanged.
    assert act["bill:standing"].amount == pytest.approx(-1_800.0)
    assert act["bill:energy"].amount is not None
    r = run_case(case)
    assert r.op_incremental["net"] is None
    assert "line_not_established:bill:demand" in r.op.reasons["operating"]


@pytest.mark.live_solve
def test_the_same_week_with_annualise_scales_by_twelve(reset_backend):
    n, cfg = _solved("2030-01-07 00:00")
    case = _case(n, cfg, _fin(annualise=True))
    (t,), (cf,) = case.templates, case.counterfactual
    assert _lines(cf)["bill:demand"].amount == pytest.approx(-CF_YEAR, abs=0.01)
    assert _lines(t)["bill:demand"].amount == pytest.approx(-ACT_YEAR, abs=0.01)
    assert "template_annualised_monthly:demand:12" in case.flags
    assert not any(f.startswith("monthly_item_months_missing") for f in case.flags)
    # f == 1: nothing but the monthly item is scaled.
    assert _lines(t)["bill:standing"].amount == pytest.approx(-1_800.0)
    assert not any(f.startswith("template_annualised:") for f in case.flags)


@pytest.mark.live_solve
def test_a_week_straddling_two_months_with_annualise_shares_twelve(reset_backend):
    n, cfg = _solved("2030-01-28 00:00")
    case = _case(n, cfg, _fin(annualise=True))
    (t,), (cf,) = case.templates, case.counterfactual
    # Two months billed at 405,000 each: four days of 31 and three of 28 share twelve.
    assert _lines(cf)["bill:demand"].amount == pytest.approx(-CF_YEAR, abs=0.01)
    assert _lines(t)["bill:demand"].amount == pytest.approx(-ACT_YEAR, abs=0.01)
    assert "template_annualised_monthly:demand:2030-01=6.56,2030-02=5.44" in case.flags
    no_ann = _case(n, cfg)
    assert _lines(no_ann.templates[0])["bill:demand"].amount is None
    assert "monthly_item_months_missing:demand:2" in no_ann.flags


@pytest.mark.live_solve
def test_a_month_restricted_item_stays_none_with_annualise(reset_backend):
    """…and without it: annualising would not help, so its flag does not say so."""
    winter = {**DEMAND, "id": "winter", "periods": [{"name": "w", "rate": 9.0,
                                                     "months": [1, 2, 12]}]}
    n, cfg = _solved("2030-01-07 00:00", items=(TOU, winter, FIXED))
    case = _case(n, cfg, _fin(annualise=True))
    assert _lines(case.templates[0])["bill:winter"].amount is None
    assert _lines(case.counterfactual[0])["bill:winter"].amount is None
    assert "annualise_monthly_item_not_established:winter" in case.flags
    plain = _case(n, cfg)
    assert _lines(plain.templates[0])["bill:winter"].amount is None
    assert "annualise_monthly_item_not_established:winter" in plain.flags
    assert not any(f.startswith("monthly_item_months_missing") for f in plain.flags)


@pytest.mark.live_solve
def test_an_item_that_lists_all_twelve_months_is_billed_all_year(reset_backend):
    """It had no figure for a week, so such a stored case reads out of date."""
    listed = {**DEMAND, "periods": [{"name": "all", "rate": 9.0, "months": list(range(1, 13))}]}
    n, cfg = _solved("2030-01-07 00:00", items=(TOU, listed, FIXED))
    case = _case(n, cfg, _fin(annualise=True))
    assert _lines(case.templates[0])["bill:demand"].amount == pytest.approx(-ACT_YEAR, abs=0.01)
    assert _marked(n, cfg, annualise=True) and not _marked(n, cfg)
    n, cfg = _solved("2030-01-07 00:00")
    assert not _marked(n, cfg, annualise=True)


@pytest.mark.live_solve
def test_twelve_weighted_weeks_one_per_month_change_nothing(reset_backend):
    n, cfg = _solved("M12")
    for fin in (_fin(), _fin(annualise=True)):
        case = _case(n, cfg, fin)
        (t,), (cf,) = case.templates, case.counterfactual
        assert _lines(cf)["bill:demand"].amount == pytest.approx(-CF_YEAR, abs=0.01)
        assert _lines(t)["bill:demand"].amount is not None
        assert not any(f.startswith(("monthly_item_months_missing", "template_annualised"))
                       for f in case.flags)


def _flat_site(idx, load, tz):
    """The site with a PV unit and a battery that do nothing: both sides of
    the case bill the same load, at 12 €/kW."""
    n = _build(idx)
    n.storage_units.loc["bess", ["p_min_pu", "p_max_pu"]] = 0.0
    n.generators_t.p_max_pu["pv"] = 0.0
    n.loads_t.p_set["site_load"] = load
    demand = {**DEMAND, "periods": [{"name": "all", "rate": 12.0}]}
    return _solve(n, {**_commercial((TOU, demand, FIXED)), "timezone": tz})


def _charges(n, cfg, **fin):
    """(the solve's demand charge, the case's flags); both sides of the case bill the first."""
    from services.commercial.cost_rows import commercial_cost_terms

    case = _case(n, cfg, _fin(**fin))
    (t,), (cf,) = case.templates, case.counterfactual
    solve = commercial_cost_terms(n, cfg.commercial)["block"]["demand_charge"]
    assert -_lines(t)["bill:demand"].amount == pytest.approx(solve)
    assert -_lines(cf)["bill:demand"].amount == pytest.approx(solve)
    return solve, case.flags


def _marked(n, cfg, **fin) -> bool:
    from services.results.finance_case import network_rules

    # No ageing rate is stated: the `ageing` rule (E5-21) has its own tests.
    rules = network_rules(n, cfg.commercial, _fin(degradation_by_asset={}, **fin).model_dump(mode="json"))
    assert rules in ({}, {"demand_months": 1})
    return bool(rules)


@pytest.mark.live_solve
def test_a_week_with_one_hour_in_a_second_month_costs_what_the_solve_says(reset_backend):
    """10 MW in January, 2 MW in the one hour that Berlin reads as February.
    Shared equally the case said 6 × (120,000 + 24,000) = 864,000."""
    idx = pd.date_range("2030-01-25", periods=168, freq="h")
    n, cfg = _flat_site(idx, np.array([10.0] * 167 + [2.0]), "Europe/Berlin")
    solve, flags = _charges(n, cfg, annualise=True)
    assert solve == pytest.approx(1_432_400, abs=100)
    assert any(f.startswith("template_annualised_monthly:demand:2030-01=11.92") for f in flags)
    assert _marked(n, cfg, annualise=True) and not _marked(n, cfg)
    plain = _case(n, cfg)
    assert _lines(plain.templates[0])["bill:demand"].amount is None


@pytest.mark.live_solve
@pytest.mark.parametrize("tz, moved", [("Europe/Berlin", True), ("UTC", False)])
def test_a_full_year_pays_twelve_demand_charges_on_any_clock(reset_backend, tz, moved):
    """Berlin reads the last hour of the year as a thirteenth month."""
    idx = pd.date_range("2030-01-01", periods=8760, freq="h")
    n, cfg = _flat_site(idx, np.full(8760, 10.0), tz)
    for annualise in (False, True):
        solve, flags = _charges(n, cfg, annualise=annualise)
        assert solve == pytest.approx(12 * 120_000.0)
        assert not any("template_annualised" in f or "months_missing" in f for f in flags)
        assert _marked(n, cfg, annualise=annualise) is moved


@pytest.mark.live_solve
def test_only_a_case_whose_charge_changes_reads_out_of_date(reset_backend):
    n, cfg = _solved("2030-01-07 00:00")
    assert not _marked(n, cfg, annualise=True)  # one month: twelve, as before
    n, cfg = _solved("2030-01-28 00:00")
    assert _marked(n, cfg, annualise=True) and not _marked(n, cfg)
    n, cfg = _solved("2030-01-28 00:00", items=(TOU, FIXED))
    assert not _marked(n, cfg, annualise=True)
    winter = {**DEMAND, "periods": [{"name": "w", "rate": 9.0, "months": [1, 2]}]}
    n, cfg = _solved("2030-01-28 00:00", items=(TOU, winter, FIXED))
    assert not _marked(n, cfg, annualise=True)  # no figure before, none now
    n, cfg = _solved("M12")
    assert not _marked(n, cfg, annualise=True)
    free = {**DEMAND, "periods": [{"name": "all", "rate": 0.0}]}
    n, cfg = _solved("2030-01-28 00:00", items=(TOU, free, FIXED))
    assert not _marked(n, cfg, annualise=True)  # charges nothing, then as now


def test_the_key_names_the_rule_only_for_such_a_case():
    from services.finance.investment_case_runner import assumptions_digest
    from services.results.finance_case import network_rules

    base = dict(finance=None, commercial={"poc_link": "x"}, dispatch=None, packs={})
    key, parts = assumptions_digest(**base)
    assert assumptions_digest(**base, network_rules={}) == (key, parts)
    new, marked = assumptions_digest(**base, network_rules={"demand_months": 1})
    assert new != key and marked["case_rules"] == {**parts["case_rules"], "demand_months": 1}
    empty = pypsa.Network()
    assert network_rules(empty) == {}
    # Unreadable: never as it was (`site_boundary` reads the same settings, so it says 0 beside it).
    assert network_rules(empty, {"import_tariff": 3}, {}) == {"site_boundary": 0, "demand_months": 0}
    # A network that cannot be read is each rule's own version 0 (#3131's `running_costs` beside it).
    assert network_rules(None, {"import_tariff": 3}, {}) == {
            "switched_off_beside": 0, "site_boundary": 0, "running_costs": 0, "demand_months": 0}


def test_a_bill_counts_its_months_and_only_those_of_the_named_items():
    from services.commercial.billing import SiteBill, count_months
    from services.commercial.tariff_engine import RatingResult

    monthly = pd.DataFrame({"demand": [100.0, 10.0], "late": [np.nan, 10.0],
                            "energy": [5.0, 5.0]}, index=["2030-01", "2030-02"])
    lines = pd.DataFrame({"month": ["2030-01", "2030-02", "2030-02"],
                          "tariff_item": ["demand", "demand", "other"], "amount": [100.0, 10.0, 7.0]})
    res = RatingResult(lines=None, fixed_lines=None, monthly=monthly, annual=None, per_item={},
                       total=1.0, total_supported=1.0, demand_lines=lines,
                       per_item_sampled={"demand": 110.0, "late": 10.0, "energy": 10.0, "none": None})
    bill = SiteBill({None: res, 2040: None, 2050: res})
    got = count_months(bill, {None: {"2030-01": 11.0, "2030-02": 1.0}}, ["demand", "late", "none"])
    assert got.per_period[None].per_item_sampled == {"demand": 1110.0, "late": 10.0,
                                                     "energy": 10.0, "none": None}
    assert list(got.per_period[None].demand_lines["amount"]) == [1100.0, 10.0, 7.0]
    assert got.per_period[2040] is None and got.per_period[2050] is res
    assert list(res.demand_lines["amount"]) == [100.0, 10.0, 7.0]  # the bill itself is untouched


@pytest.mark.live_solve
def test_twelve_labels_with_january_twice_and_no_december_state_no_figure(reset_backend):
    """The case took them for a year; its stored figure goes, so it reads out of date."""
    days = [pd.date_range(f"2030-{m:02d}-08", periods=24, freq="h") for m in range(1, 12)]
    idx = days[0].append([*days[1:], pd.date_range("2031-01-08", periods=24, freq="h")])
    n, cfg = _flat_site(idx, np.full(288, 10.0), "UTC")
    assert _lines(_case(n, cfg).templates[0])["bill:demand"].amount is None
    assert _marked(n, cfg) and _marked(n, cfg, annualise=True)


@pytest.mark.live_solve
def test_the_aged_solves_of_both_sides_count_the_months_by_the_same_shares(
        reset_backend, monkeypatch):
    """A sampled week over two months, solar that stands today and ages, a new
    battery, a monthly demand charge (E1-07 with E5-21): every case built from
    an aged solve bills each side's own peak of a month times 9 €/kW times the
    months that month stands for: 12 × (4/31, 3/28) / (4/31 + 3/28)."""
    import routers.results as R
    from datetime import date

    from services.results import ageing as A
    from services.results import baseline as B
    from services.results import finance_case as FC

    A.clear_cache()
    n = _build("2030-01-28 00:00")
    n.generators.loc["pv", "overnight_cost"] = 0.0      # stands today, on both sides
    state: dict = {}
    n, cfg = _solve(n, _commercial(), state=state)
    fin = _fin(annualise=True, analysis_years=10, cod_by_asset=dict.fromkeys(("pv", "bess"), date(2030, 1, 1)),
               degradation_by_asset={"pv": 0.02})
    plan = FC.baseline_plan(n, cfg, None)
    base = B.solve_baseline(n, cfg, plan)

    built, real = [], FC._build_finance_case

    def spy(network, *a, **kw):
        out = real(network, *a, **kw)
        built.append((network, kw.get("baseline"), out))
        return out

    monkeypatch.setattr(FC, "_build_finance_case", spy)
    case = FC.build_finance_case(n, cfg, fin, result_df=R._result_df, baseline=base,
                                 lost_load=state.get("last_lost_load"))
    assert "ageing_on_both_sides" in case.flags
    cover = np.array([4 / 31, 3 / 28])
    shares = dict(zip(("2030-01", "2030-02"), 12 * cover / cover.sum()))

    def year_of_charges(network) -> float:
        kw = network.links_t.p0["import"] * 1000.0
        return sum(f * 9.0 * kw[kw.index.strftime("%Y-%m") == m].max() for m, f in shares.items())

    aged = [(net, other, out) for net, other, out in built if net is not n and other]
    assert len(aged) >= 2                               # one per loss point
    for net, other, out in aged:
        assert other.network is not base.network        # the comparison side was aged too
        (t,), (cf,) = out.templates, out.counterfactual
        assert _lines(t)["bill:demand"].amount == pytest.approx(-year_of_charges(net), abs=0.01)
        assert _lines(cf)["bill:demand"].amount == pytest.approx(
            -year_of_charges(other.network), abs=0.01)
        assert "template_annualised_monthly:demand:2030-01=6.56,2030-02=5.44" in out.flags
