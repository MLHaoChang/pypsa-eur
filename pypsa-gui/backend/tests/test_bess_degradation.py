"""DC chain 45: BESS degradation from cycling sets the battery's replacement
year and cost in the lifecycle cost (`services.finance.degradation`).

Every expected figure is a literal worked by hand, never the module's own
constants (GK A ruling)."""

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
    AssetFinance,
    AssetPart,
    FinanceCase,
    StorageYear,
    Template,
    TemplateLine,
)
from services.study_chain import lifecycle_cost as lc

# A curve with round numbers for the hand computation: N(0.8) = 4000 cycles,
# k = 1.5, 1 %/yr calendar fade, end of life at 20 % fade.
P = dg.DegradationParams(
    cycle_life=4000.0,
    reference_dod=0.8,
    dod_exponent=1.5,
    calendar_fade=0.01,
    eol_fade=0.2,
    source="test curve",
)


def _sy(counts, cycles=None):
    counts = tuple(counts)
    if cycles is None:
        cycles = sum(d * n for d, n in counts)
    return StorageYear(
        1_000.0,
        1_100.0,
        0.0,
        0.0,
        cycles=cycles,
        depth_of_discharge=dg.mean_depth(counts),
        cycle_counts=counts,
    )


# ── counting (C1) ───────────────────────────────────────────────────────────


def test_rainflow_matches_the_astm_e1049_worked_example():
    # ASTM E1049-85 (2017) Fig. 6 / Table 4: the load history
    # -2, 1, -3, 5, -1, 3, -4, 4, -2 counts range 3: 0.5, 4: 1.5, 6: 0.5,
    # 8: 1.0, 9: 0.5 cycles.
    got: dict[float, float] = {}
    for rng, n in dg.rainflow([-2, 1, -3, 5, -1, 3, -4, 4, -2]):
        got[rng] = got.get(rng, 0.0) + n
    assert got == {3.0: 0.5, 4.0: 1.5, 6.0: 0.5, 8.0: 1.0, 9.0: 0.5}


def test_a_small_cycle_inside_a_large_one_is_not_split():
    # 0 → 10 → 6 → 8 → 0 on a 10 MWh battery: one full 0.2 cycle nested in a
    # 1.0 swing (two halves), never two shallow halves of 0.4 and 0.8.
    assert dg.cycle_counts([0, 10, 6, 8, 0], 10.0) == ((0.2, 1.0), (1.0, 1.0))
    # Flat steps and points inside a run are not reversals.
    assert dg.reversals([0, 0, 5, 10, 10, 4, 4]) == [0.0, 10.0, 4.0]


def test_counts_scale_with_the_hours_the_series_represents():
    assert dg.cycle_counts([0, 10, 0], 10.0, scale=30.0) == ((1.0, 30.0),)
    with pytest.raises(ValueError):
        dg.cycle_counts([0, 10, 0], 0.0)


# ── damage (C2) and the year table (C4) ─────────────────────────────────────


def test_a_fixed_cycling_profile_gives_the_hand_computed_fade_and_life():
    # 365 cycles a year at 80 % depth: 0.2 × 365 / 4000 = 0.01825 cycle fade,
    # + 0.01 calendar = 0.02825 a year; 7 years lose 0.19775 < 0.2, the 8th
    # crosses: life 8 years, so a COD-2031 battery is re-bought in 2038.
    life, table = dg.fade_by_year(P, [_sy([(0.8, 365.0)])], 2031)
    assert life == 8
    assert [y.year for y in table] == list(range(2031, 2039))
    assert table[0].cycle_fade == pytest.approx(0.01825, abs=1e-15)
    assert (
        table[0].cycles == pytest.approx(292.0) and table[0].depth_of_discharge == 0.8
    )
    assert table[0].fade == pytest.approx(0.02825, abs=1e-15)
    assert table[0].state_of_health == pytest.approx(0.97175, abs=1e-12)
    assert table[6].state_of_health == pytest.approx(0.80225, abs=1e-12)
    from services.finance.replacements import replacement_year

    assert replacement_year(2031, 1, life) == 2038


def test_the_depth_exponent_is_applied():
    # 100 cycles at 40 %: 0.2 × 100 × (0.4/0.8)^1.5 / 4000 = 0.001767766952966369.
    assert dg.cycle_fade(P, [(0.4, 100.0)]) == pytest.approx(
        0.001767766952966369, rel=1e-12
    )


def test_damage_is_summed_per_cycle_not_at_the_mean_depth():
    # Two cycles each: 0.5 and 0.5, or 0.25 and 0.75 — the same mean depth.
    # Σ d^1.5: 2 × 0.353553 = 0.707107 < 0.125 + 0.649519 = 0.774519.
    narrow = dg.cycle_fade(P, [(0.5, 2.0)])
    wide = dg.cycle_fade(P, [(0.25, 1.0), (0.75, 1.0)])
    assert narrow == pytest.approx(
        0.2 * 0.7071067811865476 / 4000 / 0.8**1.5, rel=1e-12
    )
    assert wide == pytest.approx(0.2 * 0.7745190528383290 / 4000 / 0.8**1.5, rel=1e-12)
    assert wide > narrow


@pytest.mark.parametrize("cycles", [200.0, 500.0])
def test_deeper_cycling_shortens_life_and_shallower_lengthens_it(cycles):
    lives = [
        dg.fade_by_year(P, [_sy([(d, cycles)])], 2031)[0] for d in (0.2, 0.5, 0.8, 1.0)
    ]
    assert lives == sorted(lives, reverse=True) and len(set(lives)) == 4


def test_the_life_is_the_first_year_whose_fade_reaches_end_of_life():
    # 0.0625 a year (exact in binary) reaches 0.25 in year 4 exactly: life 4.
    q = dataclasses.replace(P, calendar_fade=0.0625, eol_fade=0.25)
    life, table = dg.fade_by_year(q, [_sy([], cycles=0.0)], 2031)
    assert life == 4 and table[-1].state_of_health == 0.75


def test_no_cycles_is_calendar_fade_only():
    life, _ = dg.fade_by_year(P, [_sy([], cycles=0.0)], 2031)
    assert life == 20


@pytest.mark.parametrize(
    "bad",
    [
        dict(cycle_life=0.0),
        dict(reference_dod=1.5),
        dict(eol_fade=0.0),
        dict(calendar_fade=float("nan")),
        dict(source=""),
        dict(eol_fade=1.0),
        dict(dod_exponent=0.0),
        dict(cycle_life=float("nan")),
        dict(calendar_fade=-0.01),
        dict(reference_dod=0.0),
        dict(dod_exponent="1"),
    ],
)
def test_bad_parameters_are_refused(bad):
    with pytest.raises(ValueError):
        dataclasses.replace(P, **bad)


def test_the_default_curve_is_assumed_and_states_its_public_source():
    d = dg.GENERIC_LFP.to_dict()
    assert d["status"] == "assumed"
    assert "Xu et al." in d["source"] and "80 % state of health" in d["source"]


# ── through the finance case and the lifecycle cost (C5, C8) ────────────────


def _case(
    sy: StorageYear | None, *, rule="part_lifetimes", life=15.0, energy_life=None
):
    from models.finance import FinanceInputs

    fin = FinanceInputs(
        currency="EUR",
        financial_close=date(2030, 1, 1),
        cod_by_asset={"bess": date(2031, 1, 1)},
        capex_phasing=[1.0],
        contingency_share=0.0,
        analysis_years=12,
        escalation={"opex": 0.0, "tariff": 0.0, "export": 0.0, "capex": 0.0},
        degradation_by_asset={
            "bess": [0.0]
        },  # no capacity lost: these tests are about the life
        tax_losses="offset_other_income",
        financing_fee_tax="not_deducted",
        wacc_nominal=0.07,
        cost_of_equity=0.09,
        inflation=0.02,
        replacement_rule=rule,
    )
    parts = (
        AssetPart("power", 20_000.0, 20.0),
        AssetPart("energy", 80_000.0, energy_life or life),
    )
    asset = AssetFinance("bess", "StorageUnit", 100_000.0, 20.0, parts=parts)
    t = Template(
        first_year=2031,
        lines=(TemplateLine("bess_fom", "fom", -1_000.0, "opex", source="asset"),),
        energy_mwh={"bess": 1_000.0},
        storage={"bess": sy or StorageYear(1_000.0, 1_100.0, 0.0, 0.0)},
    )
    return FinanceCase(
        inputs=fin,
        owner="o",
        base_year=2031,
        cod=date(2031, 1, 1),
        templates=(t,),
        assets=(asset,),
    )


def _run(case):
    from services.finance.engine import run_case
    from services.finance.tax import DepreciationClass, TaxLayer, sl_half_year

    layer = (
        TaxLayer(
            name="corp",
            rate=0.25,
            depreciation=(DepreciationClass("all", 1.0, sl_half_year(10)),),
        ),
    )
    return run_case(case, layers=layer)


CYCLING = _sy([(0.8, 365.0)])


def test_the_cycling_life_sets_the_replacement_and_its_cost_reaches_the_total():
    case, flags = dg.apply(_case(CYCLING), P)
    assert flags == []
    [d] = case.degradation
    assert (d.part, d.cycling_life_years, d.life_years, d.binding) == (
        "energy",
        8,
        8.0,
        "degradation",
    )
    assert (d.first_replacement_year, d.cycling_repeats_from) == (2038, 2032)
    assert [p.lifetime_years for p in case.assets[0].parts] == [20.0, 8.0]
    res = _run(case)
    assert [(x.year, x.part) for x, _v in res.op.replacement_items] == [
        (2038, "energy")
    ]
    r = lc.from_finance_result(res)
    rep = [row for row in r.rows if row.term == lc.REPLACEMENT]
    assert {row.year for row in rep} == {2039, 2040, 2041, 2042}
    # 80 000 annualised over 8 years at 7 %, four years from 2039, seen from 2030.
    crf = 0.07 / (1 - 1.07**-8)
    assert r.by_term[lc.REPLACEMENT] == pytest.approx(
        80_000.0 * crf * sum(1.07**-k for k in range(9, 13)), rel=1e-12
    )
    assert r.total == math.fsum(r.by_term.values())
    # The stated 15-year life buys nothing inside the 12-year case.
    base = lc.from_finance_result(_run(_case(None)))
    assert base.by_term[lc.REPLACEMENT] == 0.0
    assert r.total > base.total
    out = r.to_dict()["degradation"]
    assert out["guided"] == ["bess: battery replaced in year 2038"]
    [x] = out["expert"]
    assert x["params"]["source"] == "test curve" and x["params"]["cycle_life"] == 4000.0
    assert x["params"]["status"] == "assumed"
    assert [y["year"] for y in x["by_year"]] == list(range(2031, 2039))
    assert {"cycles", "depth_of_discharge", "fade", "state_of_health"} <= set(
        x["by_year"][0]
    )
    assert out["disclosed_as_ignored"] == [
        "capacity fade scales everything the battery changes in the site's cash, on "
        "the same schedule: its dispatch is not chosen again for the capacity left"
    ]


def test_apply_is_the_same_case_as_the_life_set_by_hand():
    """One reader: the finance outputs of `apply` equal those of the same case
    with the energy part's life typed in as 8 years."""
    applied, _ = dg.apply(_case(CYCLING), P)
    by_hand = _case(CYCLING, energy_life=8.0)
    a, b = _run(applied), _run(by_hand)
    assert a.metrics == b.metrics
    assert a.op.replacement_items == b.op.replacement_items
    assert {k: list(v) for k, v in a.cash.items() if v is not None} == {
        k: list(v) for k, v in b.cash.items() if v is not None
    }
    la, lb = lc.from_finance_result(a).to_dict(), lc.from_finance_result(b).to_dict()
    la.pop("degradation"), lb.pop("degradation")
    assert la == lb


def test_shallow_cycling_leaves_the_stated_life_binding():
    case, _ = dg.apply(_case(_sy([(0.3, 50.0)])), P)
    [d] = case.degradation
    assert d.binding == "stated" and d.life_years == 15.0 and d.cycling_life_years > 15
    assert [p.lifetime_years for p in case.assets[0].parts] == [20.0, 15.0]
    assert lc.from_finance_result(_run(case)).to_dict()["degradation"]["guided"] == [
        "bess: battery not replaced within the study"
    ]


def test_a_cycling_life_equal_to_the_stated_one_binds_as_cycling():
    case, _ = dg.apply(_case(CYCLING, life=8.0), P)
    assert case.degradation[0].binding == "degradation"


def test_under_the_fixed_rule_the_life_is_reported_not_scheduled():
    case, flags = dg.apply(_case(CYCLING, rule="fixed"), P)
    assert flags == ["degradation_not_scheduled:bess"]
    assert [p.lifetime_years for p in case.assets[0].parts] == [20.0, 15.0]
    assert (
        case.degradation[0].life_years == 8.0 and case.degradation[0].scheduled is False
    )
    # Guided never says a battery is replaced in a year the cost does not pay.
    assert lc.from_finance_result(_run(case)).to_dict()["degradation"]["guided"] == [
        "bess: battery reaches end of life in year 2038, not scheduled (the stated "
        "replacement entries govern)"
    ]


def test_a_case_without_cycling_is_unchanged_and_hashes_as_on_master():
    from services.finance.case import StorageYear as SY
    from services.results.finance_case import finance_case_hash

    case = _case(None)
    stated = case.inputs.model_copy(update={"degradation_by_asset": {"bess": 0.0}})
    case = dataclasses.replace(case, inputs=stated)
    out, flags = dg.apply(case, P)
    assert out is case and flags == []
    # Literals from master f9b4341a (before DC chain 45) for the same case.
    assert finance_case_hash(case) == HAND_CASE_HASH
    r = lc.from_finance_result(_run(case))
    assert r.total == pytest.approx(HAND_CASE_TOTAL, rel=1e-12)
    assert r.to_dict()["degradation"] == {
        "guided": [],
        "expert": [],
        "disclosed_as_ignored": [],
    }
    assert SY(1.0, 1.0, None, None).cycle_counts == ()
    assert finance_case_hash(dg.apply(_case(CYCLING), P)[0]) != HAND_CASE_HASH


HAND_CASE_HASH = "cf4b534c52763436"
HAND_CASE_TOTAL = 92702.49513632458


# ── the dispatch side (C3) ──────────────────────────────────────────────────


def _net(snapshots: int, soc, objective: float, stores: float, *, e=10.0):
    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(snapshots))
    n.snapshot_weightings.loc[:, "objective"] = objective
    n.snapshot_weightings.loc[:, "generators"] = objective
    n.snapshot_weightings.loc[:, "stores"] = stores
    n.add("Bus", "b")
    n.add(
        "StorageUnit",
        "su",
        bus="b",
        p_nom=e / 4,
        max_hours=4.0,
        efficiency_dispatch=0.9,
    )
    n.storage_units_t.state_of_charge = pd.DataFrame({"su": soc}, index=n.snapshots)
    return n


DAY = [0.0] * 6 + [2.5, 5.0, 7.5, 10.0] + [10.0] * 8 + [7.5, 5.0, 2.5, 0.0] + [0.0] * 2


def test_a_weighted_day_and_the_hourly_month_give_the_same_cycling():
    from services.results.finance_case import _cycling

    flags: list[str] = []
    one = _net(24, DAY, 30.0, 1.0)
    month = _net(720, DAY * 30, 1.0, 1.0)
    # 10 MWh out each day at the store side, 9 at the bus; 30 days.
    a = _cycling(one, "StorageUnit", "su", np.ones(24, bool), 30 * 9.0, flags)
    b = _cycling(month, "StorageUnit", "su", np.ones(720, bool), 30 * 9.0, flags)
    assert a == b == (30.0, ((1.0, 30.0),))
    # Quarter-hour steps span what they represent: no scale.
    quarter = _net(96, [x for x in DAY for _ in range(4)], 0.25, 0.25)
    assert _cycling(quarter, "StorageUnit", "su", np.ones(96, bool), 9.0, flags)[1] == (
        (1.0, 1.0),
    )
    assert flags == []


@pytest.mark.parametrize("break_it", ["no_soc", "zero_e", "nan_soc"])
def test_no_state_of_charge_or_no_capacity_is_flagged_never_zero(break_it):
    from services.results.finance_case import _cycling

    n = _net(24, DAY, 1.0, 1.0)
    if break_it == "no_soc":
        n.storage_units_t.state_of_charge = n.storage_units_t.state_of_charge.drop(
            columns="su"
        )
    elif break_it == "zero_e":
        n.storage_units.loc["su", "max_hours"] = 0.0
    else:
        n.storage_units_t.state_of_charge.iloc[3, 0] = float("nan")
    flags: list[str] = []
    assert _cycling(n, "StorageUnit", "su", np.ones(24, bool), 9.0, flags) == (None, ())
    assert flags == ["degradation_dispatch_not_established:su"]


def test_the_state_of_charge_of_a_store():
    from services.solver.storage_inventory import state_of_charge

    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(4))
    n.add("Bus", "b")
    n.add("Store", "st", bus="b", e_nom=5.0)
    n.stores_t.e = pd.DataFrame({"st": [5.0, 0.0, 5.0, 0.0]}, index=n.snapshots)
    st = state_of_charge(n, "Store", "st")
    assert (st.e_nom_mwh, st.eff_dispatch, list(st.soc_mwh)) == (
        5.0,
        1.0,
        [5.0, 0.0, 5.0, 0.0],
    )


# ── digests (C6) ────────────────────────────────────────────────────────────


#: The storage asset `_net` builds, owned in the raw commercial config.
OWNS_SU = {
    "value_flows": {"asset_owners": [{"component": "StorageUnit", "asset_id": "su"}]}
}


def _ic_key(degradation):
    from services.finance import investment_case_runner as icr

    return icr.assumptions_digest(
        finance=None, commercial=None, dispatch=None, packs={}, degradation=degradation
    )


def test_a_cycling_battery_keys_the_curve_and_a_new_curve_moves_the_key(monkeypatch):
    """C6 (GK A): the curve and its source enter the key of a case the curve can reach."""
    from services.results.finance_case import can_degrade, degradation_digest

    n = _net(24, DAY, 1.0, 1.0)
    assert can_degrade(n, "StorageUnit", "su")
    d = degradation_digest(n, OWNS_SU)
    assert d == DEFAULT_CURVE_DIGEST
    h, parts = _ic_key(d)
    assert parts["degradation"] == DEFAULT_CURVE_DIGEST
    monkeypatch.setattr(
        dg, "GENERIC_LFP", dataclasses.replace(dg.GENERIC_LFP, source="other")
    )
    d2 = degradation_digest(n, OWNS_SU)
    assert d2 != DEFAULT_CURVE_DIGEST and _ic_key(d2)[0] != h


def test_a_case_the_curve_cannot_reach_keeps_the_key_from_before_the_chain():
    """C8 (GK A): a hand or SAM case (no commercial config), a network whose owned
    assets hold no storage, and storage nobody owns get no `degradation` part:
    the key is master's, pinned as a literal."""
    from services.results.finance_case import degradation_digest

    n = _net(24, DAY, 1.0, 1.0)
    assert degradation_digest(n, None) is None
    assert degradation_digest(n, {"value_flows": {"asset_owners": []}}) is None
    gen = {
        "value_flows": {"asset_owners": [{"component": "Generator", "asset_id": "su"}]}
    }
    assert degradation_digest(n, gen) is None
    gone = {
        "value_flows": {"asset_owners": [{"component": "StorageUnit", "asset_id": "x"}]}
    }
    assert degradation_digest(n, gone) is None
    h, parts = _ic_key(None)
    assert "degradation" not in parts
    assert h == "00afe5571ec4fde80ae00a32122e2492"  # master's key for these inputs


@pytest.mark.parametrize("break_it", ["no_soc", "zero_e"])
def test_storage_without_a_solved_state_of_charge_cannot_degrade_so_has_no_part(
    break_it,
):
    """(c): storage the solve wrote no state of charge for (or with no energy
    capacity) gets no cycles, so `apply` leaves it at its stated life, and the
    shared predicate gives its case no `degradation` part either."""
    from services.results.finance_case import _cycling, can_degrade, degradation_digest

    n = _net(24, DAY, 1.0, 1.0)
    if break_it == "no_soc":
        n.storage_units_t.state_of_charge = n.storage_units_t.state_of_charge.drop(
            columns="su"
        )
    else:
        n.storage_units.loc["su", "max_hours"] = 0.0
    assert not can_degrade(n, "StorageUnit", "su")
    assert _cycling(n, "StorageUnit", "su", np.ones(24, bool), 9.0, []) == (None, ())
    assert degradation_digest(n, OWNS_SU) is None


DEFAULT_CURVE_DIGEST = "b6c5fa6a21d94def95acbe91adfda3f9"


def test_the_curve_is_in_no_network_fingerprint(
    session_ctx, client, install_network, monkeypatch
):
    from services.solver_service import SolverConfig
    from services.workflow_tools import _network_input_fingerprint
    from tests.conftest import build_network

    install_network(build_network())
    ctx = session_ctx(client)
    ctx.solver_state["solver_config"] = SolverConfig()
    before = (
        _network_input_fingerprint(ctx),
        _network_input_fingerprint(ctx, exact=True),
    )
    monkeypatch.setattr(
        dg, "GENERIC_LFP", dataclasses.replace(dg.GENERIC_LFP, cycle_life=1.0)
    )
    assert (
        _network_input_fingerprint(ctx),
        _network_input_fingerprint(ctx, exact=True),
    ) == before


# ── edges (C9 survivors) ────────────────────────────────────────────────────


def test_edge_parameters_on_the_bounds_are_accepted():
    dataclasses.replace(P, reference_dod=1.0, calendar_fade=0.0)


@pytest.mark.parametrize(
    "e,scale",
    [
        (float("inf"), 1.0),
        (10.0, 0.0),
        (10.0, -1.0),
        (10.0, float("nan")),
        (10.0, float("inf")),
    ],
)
def test_counting_refuses_a_bad_capacity_or_scale(e, scale):
    with pytest.raises(ValueError):
        dg.cycle_counts([0, 10, 0], e, scale)


def test_a_non_finite_state_of_charge_or_no_years_is_refused():
    with pytest.raises(ValueError):
        dg.rainflow([0.0, float("nan"), 1.0])
    with pytest.raises(ValueError):
        dg.fade_by_year(P, [], 2031)


def test_a_tie_in_rainflow_counts_as_the_standard_does():
    # 0, 3, 1, 3, 0: the inner 3→1→3 (range 2) closes as a full cycle once the
    # next range (2) equals it; the residue 0→3→0 is two half cycles of 3.
    assert dg.rainflow([0, 3, 1, 3, 0]) == [(2.0, 1.0), (3.0, 0.5), (3.0, 0.5)]


def test_the_mean_depth_is_throughput_weighted():
    # Σ n d² / Σ n d = (0.04 + 3 × 0.64) / (0.2 + 3 × 0.8) = 1.96 / 2.6.
    assert dg.mean_depth(((0.2, 1.0), (0.8, 3.0))) == pytest.approx(
        1.96 / 2.6, rel=1e-15
    )
    assert dg.mean_depth(x for x in ((0.2, 1.0), (0.8, 3.0))) == pytest.approx(
        1.96 / 2.6
    )
    assert dg.mean_depth(()) is None


def test_a_later_end_of_life_fade_gives_a_longer_life():
    # At 0.3: 0.3 × 365 / 4000 + 0.01 = 0.037375 a year; 8 years lose 0.299,
    # the 9th crosses (at 0.2 it was the 8th).
    assert (
        dg.fade_by_year(dataclasses.replace(P, eol_fade=0.3), [CYCLING], 2031)[0] == 9
    )


def test_end_of_life_not_reached_leaves_the_stated_life():
    q = dataclasses.replace(P, calendar_fade=0.0)
    case, _ = dg.apply(_case(_sy([], cycles=0.0)), q)
    [d] = case.degradation
    assert (d.cycling_life_years, d.life_years, d.binding) == (None, 15.0, "stated")
    assert d.first_replacement_year == 2045 and len(d.by_year) == 15


def test_an_infinite_stated_life_and_no_end_of_life_has_no_replacement():
    q = dataclasses.replace(P, calendar_fade=0.0)
    case, _ = dg.apply(_case(_sy([], cycles=0.0), life=math.inf), q)
    [d] = case.degradation
    assert (d.life_years, d.first_replacement_year, len(d.by_year)) == (
        math.inf,
        None,
        100,
    )


def test_no_stated_life_takes_the_degradation_life():
    case, _ = dg.apply(_case(CYCLING, life=None, energy_life=None), P)
    assert case.degradation[0].binding == "degradation"
    assert [p.lifetime_years for p in case.assets[0].parts] == [20.0, 8.0]


def test_a_one_year_life_repeats_nothing():
    q = dataclasses.replace(P, calendar_fade=0.5)
    case, _ = dg.apply(_case(CYCLING), q)
    d = case.degradation[0]
    assert (d.life_years, d.cycling_repeats_from, d.first_replacement_year) == (
        1.0,
        None,
        2031,
    )
    # Two years: the second repeats the 2031 template, and the report says so.
    q = dataclasses.replace(P, calendar_fade=0.15)
    assert dg.apply(_case(CYCLING), q)[0].degradation[0].cycling_repeats_from == 2032


def test_each_year_takes_the_template_in_force():
    """COD 2031; a 2033 template cycles twice as hard. Years 2031-2032 use the
    first template, 2033 on the second; a COD before the first template's
    year uses the first."""
    base = _case(CYCLING)
    hard = _sy([(0.8, 730.0)])
    t2 = dataclasses.replace(base.templates[0], first_year=2033, storage={"bess": hard})
    case, _ = dg.apply(dataclasses.replace(base, templates=(*base.templates, t2)), P)
    fades = [round(y.cycle_fade, 5) for y in case.degradation[0].by_year]
    assert fades[:3] == [0.01825, 0.01825, 0.0365]
    assert case.degradation[0].cycling_repeats_from == 2034
    early = dataclasses.replace(
        base, templates=(dataclasses.replace(base.templates[0], first_year=2032),)
    )
    early = dataclasses.replace(
        early, cod=date(2030, 1, 1), asset_cod={"bess": date(2030, 1, 1)}
    )
    d = dg.apply(early, P)[0].degradation[0]
    assert d.by_year[0].year == 2030 and d.by_year[0].cycle_fade == pytest.approx(
        0.01825
    )


def test_a_year_in_force_without_cycling_is_not_established():
    base = _case(CYCLING)
    t2 = dataclasses.replace(
        base.templates[0],
        first_year=2033,
        storage={"bess": StorageYear(1.0, 1.0, 0.0, 0.0)},
    )
    case, flags = dg.apply(
        dataclasses.replace(base, templates=(*base.templates, t2)), P
    )
    assert flags == ["degradation_not_established:bess"]
    assert case.degradation == () and case.assets[0].parts[1].lifetime_years == 15.0


def test_only_the_fading_part_of_a_storage_asset_is_degraded():
    base = _case(CYCLING)
    pv = AssetFinance(
        "pv",
        "Generator",
        50_000.0,
        25.0,
        parts=(AssetPart("investment", 50_000.0, 25.0),),
    )
    two = AssetFinance(
        "bess",
        "StorageUnit",
        100_000.0,
        20.0,
        parts=(AssetPart("cells", 80_000.0, 15.0), AssetPart("pcs", 20_000.0, 20.0)),
    )
    case, flags = dg.apply(dataclasses.replace(base, assets=(pv, two)), P)
    assert flags == ["degradation_part_ambiguous:bess"] and case.assets == (pv, two)
    # A sole part is the fading part; one without parts fades on its own life.
    one = AssetFinance("bess", "StorageUnit", 100_000.0, 15.0)
    case, flags = dg.apply(dataclasses.replace(base, assets=(pv, one)), P)
    assert flags == [] and case.assets[0] == pv and case.assets[1].lifetime_years == 8.0
    assert case.degradation[0].part == "investment"


def test_a_sunk_battery_keeps_its_life_and_discloses_its_end_of_life():
    base = _case(CYCLING)
    sunk = AssetFinance(
        "bess",
        "StorageUnit",
        0.0,
        math.inf,
        parts=(AssetPart("investment", 0.0, math.inf),),
    )
    case, flags = dg.apply(dataclasses.replace(base, assets=(sunk,)), P)
    assert flags == ["degradation_sunk_part:bess"]
    assert case.assets == (sunk,)
    [d] = case.degradation
    assert (d.life_years, d.first_replacement_year, d.scheduled, d.not_scheduled) == (
        8.0,
        2038,
        False,
        "sunk",
    )
    res = _run(case)
    assert res.op.replacement_items == ()
    out = lc.from_finance_result(res).to_dict()["degradation"]
    assert out["guided"] == [
        "bess: end of life in year 2038; re-buy not costed (existing battery at zero cost)"
    ]
    assert (
        "an existing battery's re-buy at its end of life is not costed (it is in the "
        "case at zero cost)" in out["disclosed_as_ignored"]
    )
    # Past the horizon it says so.
    slow = dataclasses.replace(P, calendar_fade=0.0, cycle_life=40000.0)
    late = dg.apply(dataclasses.replace(base, assets=(sunk,)), slow)[0]
    assert lc.from_finance_result(_run(late)).to_dict()["degradation"]["guided"] == [
        "bess: existing battery does not reach end of life within the study"
    ]


def test_the_guided_line_at_the_horizon_and_without_one():
    row = {"asset": "b", "first_replacement_year": 2040}

    def guided(horizon):
        return lc.LifecycleCost(
            0.0, "real", 2030, None, horizon, (), {}, 0.0, "s", (), degradation=(row,)
        ).degradation_guided()

    assert guided(10) == [
        "b: battery not replaced within the study"
    ]  # 2040 is past 2039
    assert guided(11) == ["b: battery replaced in year 2040"]
    assert guided(None) == ["b: battery replaced in year 2040"]


def test_scaling_a_storage_year_scales_its_cycles():
    from services.results.finance_case import _scale_storage

    out = _scale_storage({"b": _sy([(0.5, 10.0)], cycles=5.0)}, 3.0, 2031)["b"]
    assert (out.cycles, out.cycle_counts, out.depth_of_discharge) == (
        15.0,
        ((0.5, 30.0),),
        0.5,
    )


def test_zero_weightings_are_flagged_not_counted():
    from services.results.finance_case import _cycling

    n = _net(24, DAY, 0.0, 1.0)
    flags: list[str] = []
    assert _cycling(n, "StorageUnit", "su", np.ones(24, bool), 0.0, flags) == (None, ())
    assert flags == ["degradation_dispatch_not_established:su"]


def test_the_state_of_charge_refusals():
    from services.solver.storage_inventory import state_of_charge

    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(2))
    n.add("Bus", "b")
    n.add("Store", "st", bus="b", e_nom=5.0)
    n.add("Generator", "g", bus="b")
    with pytest.raises(ValueError):
        state_of_charge(n, "Generator", "g")
    assert state_of_charge(n, "Store", "st") is None  # no solved e
    n.stores_t.e = pd.DataFrame({"st": [5.0, 0.0]}, index=n.snapshots)
    n.stores.loc["st", "e_nom"] = math.inf
    assert state_of_charge(n, "Store", "st") is None  # no finite capacity


# ── the adapter end to end ──────────────────────────────────────────────────

from tests.test_finance_case_storage_and_meters import _build, solved  # noqa: E402,F401


@pytest.mark.live_solve
def test_the_built_case_carries_the_cycling_and_its_flags(solved, monkeypatch):  # noqa: F811
    import services.results.finance_case as F

    n, cfg = solved
    case = _build(n, cfg)
    sy = case.templates[0].storage["bess"]
    assert sy.cycles > 0 and sy.cycle_counts and 0 < sy.depth_of_discharge <= 1
    [d] = case.degradation
    assert d.asset == "bess" and d.params.source.startswith("assumed generic LFP")
    # `apply`'s flags reach the case's flags.
    monkeypatch.setattr(
        F, "apply_degradation", lambda c, *_: (c, ["degradation_probe:bess"])
    )
    assert "degradation_probe:bess" in _build(n, cfg).flags


@pytest.mark.parametrize(
    "component, carrier, wears",
    [
        ("Store", "battery", True),
        ("Store", "Li-ion", True),
        ("Store", "H2", False),
        ("Store", "", False),
        ("StorageUnit", "", True),
        ("StorageUnit", None, True),
        ("StorageUnit", float("nan"), True),
        ("StorageUnit", "PHS", False),
        ("StorageUnit", "H2", False),
        ("StorageUnit", "Lithium", True),
    ],
)
def test_only_cells_wear_out(component, carrier, wears):
    from services.solver.bess_roles import cells_wear

    assert cells_wear(component, carrier) is wears


def test_a_tank_has_no_cycling_life_and_no_flag():
    import types

    from services.results.finance_case import _cycling, can_degrade

    n = types.SimpleNamespace(stores=pd.DataFrame({"carrier": ["H2"]}, index=["tank"]))
    flags: list[str] = []
    assert not can_degrade(n, "Store", "tank")
    assert _cycling(n, "Store", "tank", None, 1.0, flags) == (None, ()) and flags == []
