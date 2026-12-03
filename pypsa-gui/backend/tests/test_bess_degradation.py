"""DC chain 45: BESS degradation from cycling sets the battery's replacement
year and cost in the lifecycle cost (`services.finance.degradation`)."""
from __future__ import annotations

import dataclasses
import math
from datetime import date

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.finance import degradation as dg
from services.finance.case import (
    AssetFinance, AssetPart, FinanceCase, StorageYear, Template, TemplateLine,
)
from services.study_chain import lifecycle_cost as lc

# A curve with round numbers for the hand computation: N(0.8) = 4000 cycles,
# 1 %/yr calendar fade, end of life at 20 % fade.
P = dg.DegradationParams(cycle_life=4000.0, reference_dod=0.8, dod_exponent=1.5,
                         calendar_fade=0.01, eol_fade=0.2, source="test curve")


def test_a_fixed_cycling_profile_gives_the_hand_computed_fade_and_life():
    # 365 EFC a year at 80 % DoD: 0.2 × 365 / 4000 = 0.01825 cycling fade,
    # + 0.01 calendar = 0.02825 a year; 7 years lose 0.19775 < 0.2, the 8th
    # crosses: life 8 years, so a COD-2031 battery is re-bought in 2038.
    life, table = dg.fade_by_year(P, [(365.0, 0.8)], 2031)
    assert life == 8
    assert [y.year for y in table] == list(range(2031, 2039))
    assert table[0].fade == pytest.approx(0.02825, abs=1e-15)
    assert table[0].state_of_health == pytest.approx(0.97175, abs=1e-12)
    assert table[6].state_of_health == pytest.approx(1 - 7 * 0.02825, abs=1e-12)
    from services.finance.replacements import replacement_year
    assert replacement_year(2031, 1, life) == 2038


@pytest.mark.parametrize("dod", [0.2, 0.5, 0.8, 1.0])
def test_deeper_cycling_shortens_life_and_shallower_lengthens_it(dod):
    lives = [dg.fade_by_year(P, [(365.0, d)], 2031)[0] for d in (0.2, 0.5, 0.8, 1.0)]
    assert lives == sorted(lives, reverse=True) and len(set(lives)) == 4
    # And at a fixed depth, more cycles a year shorten it.
    assert dg.fade_by_year(P, [(500.0, dod)], 2031)[0] < dg.fade_by_year(P, [(200.0, dod)], 2031)[0]


def test_no_cycling_is_calendar_fade_only():
    life, table = dg.fade_by_year(P, [(0.0, None)], 2031)
    assert life == 20 and table[-1].state_of_health == pytest.approx(0.8)


def test_the_depth_is_read_from_the_state_of_charge():
    # Two days on a 10 MWh battery: a full 0→100→0 swing, then a 50 % one.
    soc = [0, 10, 10, 5, 0, 5, 10, 5]
    assert dg.discharge_depths(soc, 10.0) == [1.0, 0.5]
    efc, dod = dg.cycling(15.0, soc, 10.0)
    assert efc == 1.5
    assert dod == pytest.approx((1.0 + 0.25) / 1.5)
    assert dg.cycling(0.0, [5, 5, 5], 10.0) == (0.0, None)


@pytest.mark.parametrize("bad", [
    dict(cycle_life=0.0), dict(reference_dod=1.5), dict(eol_fade=0.0),
    dict(calendar_fade=float("nan")), dict(source=""),
])
def test_bad_parameters_are_refused(bad):
    with pytest.raises(ValueError):
        dataclasses.replace(P, **bad)


def test_the_default_curve_states_its_source():
    assert "placeholder" in dg.GENERIC_LFP.source and "Xu" in dg.GENERIC_LFP.source


# ── through the finance case and the lifecycle cost ─────────────────────────

def _case(cycles: float | None, dod: float | None, *, rule="part_lifetimes", life=15.0):
    from models.finance import FinanceInputs

    fin = FinanceInputs(
        currency="EUR", financial_close=date(2030, 1, 1),
        cod_by_asset={"bess": date(2031, 1, 1)}, capex_phasing=[1.0],
        contingency_share=0.0, analysis_years=12,
        escalation={"opex": 0.0, "tariff": 0.0, "export": 0.0, "capex": 0.0},
        degradation_by_asset={"bess": 0.0}, tax_losses="offset_other_income",
        financing_fee_tax="not_deducted", wacc_nominal=0.07, cost_of_equity=0.09,
        inflation=0.02, replacement_rule=rule)
    parts = (AssetPart("power", 20_000.0, 20.0), AssetPart("energy", 80_000.0, life))
    asset = AssetFinance("bess", "StorageUnit", 100_000.0, 20.0, parts=parts)
    sy = StorageYear(1_000.0, 1_100.0, 0.0, 0.0, cycles=cycles, depth_of_discharge=dod)
    t = Template(first_year=2031,
                 lines=(TemplateLine("bess_fom", "fom", -1_000.0, "opex", source="asset"),),
                 energy_mwh={"bess": 1_000.0}, storage={"bess": sy})
    return FinanceCase(inputs=fin, owner="o", base_year=2031, cod=date(2031, 1, 1),
                       templates=(t,), assets=(asset,))


def _run(case):
    from services.finance.engine import run_case
    from services.finance.tax import DepreciationClass, TaxLayer, sl_half_year

    layer = (TaxLayer(name="corp", rate=0.25,
                      depreciation=(DepreciationClass("all", 1.0, sl_half_year(10)),)),)
    return run_case(case, layers=layer)


def test_the_cycling_life_sets_the_replacement_and_its_cost_reaches_the_total():
    case, flags = dg.apply(_case(365.0, 0.8), P)
    assert flags == []
    [d] = case.degradation
    assert (d.part, d.cycling_life_years, d.life_years, d.binding) == ("energy", 8, 8.0, "cycling")
    assert d.first_replacement_year == 2038
    energy = [p for p in case.assets[0].parts if p.name == "energy"][0]
    assert energy.lifetime_years == 8.0
    res = _run(case)
    assert [(x.year, x.part) for x, _v in res.op.replacement_items] == [(2038, "energy")]
    r = lc.from_finance_result(res)
    rep = [row for row in r.rows if row.term == lc.REPLACEMENT]
    assert rep and {row.year for row in rep} == set(range(2039, 2043))
    assert r.by_term[lc.REPLACEMENT] > 0
    assert r.total == math.fsum(r.by_term.values())
    # The stated 15-year life would buy nothing inside the 12-year case.
    base = lc.from_finance_result(_run(_case(None, None)))
    assert base.by_term[lc.REPLACEMENT] == 0.0
    assert r.total > base.total
    out = r.to_dict()["degradation"]
    assert out["guided"] == ["bess: battery replaced in year 2038"]
    [x] = out["expert"]
    assert x["params"]["source"] == "test curve" and x["params"]["cycle_life"] == 4000.0
    assert [y["year"] for y in x["by_year"]] == list(range(2031, 2039))
    assert {"cycles", "depth_of_discharge", "fade", "state_of_health"} <= set(x["by_year"][0])


def test_shallow_cycling_leaves_the_stated_life_binding():
    case, _ = dg.apply(_case(50.0, 0.3), P)
    [d] = case.degradation
    assert d.binding == "stated" and d.life_years == 15.0 and d.cycling_life_years > 15
    assert case.assets[0].parts[1].lifetime_years == 15.0
    assert lc.from_finance_result(_run(case)).to_dict()["degradation"]["guided"] == [
        "bess: battery not replaced within the study"]


def test_no_cycling_leaves_the_case_unchanged():
    case = _case(None, None)
    out, flags = dg.apply(case, P)
    assert out == case and flags == []
    assert lc.from_finance_result(_run(case)).to_dict()["degradation"] == {
        "guided": [], "expert": []}


def test_under_the_fixed_rule_the_life_is_reported_not_scheduled():
    case, flags = dg.apply(_case(365.0, 0.8, rule="fixed"), P)
    assert flags == ["degradation_not_scheduled:bess"]
    assert case.assets[0].parts[1].lifetime_years == 15.0
    assert case.degradation[0].life_years == 8.0


def test_the_case_hash_is_unchanged_without_cycling():
    from services.results.finance_case import finance_case_hash

    a = _case(None, None)
    b = dataclasses.replace(a, templates=tuple(
        dataclasses.replace(t, storage={k: StorageYear(1_000.0, 1_100.0, 0.0, 0.0)
                                        for k in t.storage}) for t in a.templates))
    assert finance_case_hash(a) == finance_case_hash(b)
    assert finance_case_hash(dg.apply(_case(365.0, 0.8), P)[0]) != finance_case_hash(a)


# ── the dispatch side ───────────────────────────────────────────────────────

def test_the_energy_state_of_a_solved_storage_unit_and_store():
    from services.solver.storage_inventory import energy_state

    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(4))
    n.add("Bus", "b")
    n.add("StorageUnit", "su", bus="b", p_nom=2.0, max_hours=4.0, efficiency_dispatch=0.9)
    n.add("Store", "st", bus="b", e_nom=5.0)
    assert energy_state(n, "StorageUnit", "su") is None or \
        energy_state(n, "StorageUnit", "su").soc_mwh.eq(0).all()
    n.storage_units_t.state_of_charge = pd.DataFrame({"su": [0.0, 8.0, 4.0, 0.0]},
                                                     index=n.snapshots)
    n.stores_t.e = pd.DataFrame({"st": [5.0, 0.0, 5.0, 0.0]}, index=n.snapshots)
    su = energy_state(n, "StorageUnit", "su")
    assert (su.e_nom_mwh, su.eff_dispatch) == (8.0, 0.9)
    assert list(su.soc_mwh) == [0.0, 8.0, 4.0, 0.0]
    st = energy_state(n, "Store", "st")
    assert (st.e_nom_mwh, st.eff_dispatch) == (5.0, 1.0)
    assert dg.discharge_depths(np.asarray(st.soc_mwh), st.e_nom_mwh) == [1.0, 1.0]
