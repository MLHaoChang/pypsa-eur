"""The hub report's cost per MWh (E1-28): the cost of the study over the electricity it buys,
both with the years, the discounting and the load growth of the solve.

The oracle needs no formula: a hub whose only cost is electricity at 30 EUR/MWh serves it for
30 EUR/MWh, whatever the periods, the discount rate, the growth or the unserved part."""

from __future__ import annotations

import queue
import threading

import pandas as pd
import pypsa
import pytest

from services.adequacy import eh_report as R
from services.adequacy.report import cost_before_shortfall
from services.pypsa_service import PyPSAService
from services.solver_service import SolverConfig, run_simulation

PRICE = 30.0
PERIODS = [2030, 2040]


def _hub(periods: bool) -> pypsa.Network:
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=2, freq="h")
    if periods:
        n.set_snapshots(
            pd.MultiIndex.from_product([PERIODS, hours], names=["period", "timestep"])
        )
        n.investment_periods = PERIODS
        n.investment_period_weightings["years"] = [10.0, 5.0]
        n.investment_period_weightings["objective"] = [10.0, 5.0]
    else:
        n.set_snapshots(hours)
    n.snapshot_weightings.loc[:, :] = 4380.0  # two hours stand for a year
    n.add("Carrier", ["AC", "grid"])
    n.add("Bus", "site", carrier="AC")
    n.add("Generator", "grid", bus="site", carrier="grid", p_nom=20.0)
    n.generators.loc["grid", "marginal_cost"] = PRICE
    n.add("Load", "hall", bus="site")
    n.loads_t.p_set["hall"] = [4.0, 8.0] * (len(n.snapshots) // 2)
    n.add("Load", "services", bus="site", p_set=3.0)  # a constant load beside a profile
    return n


def _cost_per_mwh(n, **settings):
    cfg = SolverConfig(**settings)
    seen: dict = {}
    status, condition = run_simulation(
        cfg,
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: seen.update(kw),
    )
    assert status in ("ok", "optimal"), condition
    lost = seen.get("last_lost_load") or {}
    cost = cost_before_shortfall(n, lost)
    served, why = R.served_electricity_mwh(n, cfg, captured=lost)
    tea = R.compute_tea(
        cost_eur=cost, served_energy_mwh=served, no_energy=why, network=n, cfg=cfg
    )
    return tea, lost.get("lost_load_total_mwh") or 0.0


STAGED = dict(multi_investment_periods=True, investment_periods=PERIODS, voll=0.0)


@pytest.mark.parametrize(
    "periods, settings",
    [
        (False, dict(voll=0.0)),
        (True, STAGED),
        (True, STAGED | dict(auto_discount_periods=True, discount_rate=0.07)),
        (True, STAGED | dict(load_scalers={"2040": 1.5})),
    ],
    ids=["one period", "years", "discounted", "growth"],
)
def test_electricity_at_one_price_costs_that_price(periods, settings):
    tea, _ = _cost_per_mwh(_hub(periods), **settings)
    assert tea.lcoe_eur_per_mwh == pytest.approx(PRICE)
    assert tea.lcoe_note is None and tea.electricity_only


DISCOUNTED = STAGED | dict(voll=5000.0, auto_discount_periods=True, discount_rate=0.07)


@pytest.mark.parametrize(
    "grid_mw, settings, lost_mwh",
    [
        # 2 of the 11 MW go unserved in every period.
        (9.0, DISCOUNTED, 2.0 * 4380.0 * 15.0),
        # Only 2040 is short: 11 and 19 MW of demand on 11 MW (the growth is the profile's).
        (11.0, DISCOUNTED | dict(load_scalers={"2040": 2.0}), 8.0 * 4380.0 * 5.0),
    ],
    ids=["every period", "one period"],
)
def test_unserved_energy_is_not_served_in_its_own_period(grid_mw, settings, lost_mwh):
    n = _hub(True)
    n.generators.loc["grid", "p_nom"] = grid_mw
    tea, lost = _cost_per_mwh(n, **settings)
    assert lost == pytest.approx(lost_mwh)
    assert tea.lcoe_eur_per_mwh == pytest.approx(PRICE)


def test_an_older_solve_with_unserved_energy_has_no_cost_before_shortfall():
    """It kept the cost of unserved energy by the years only, not as the objective holds it."""
    n = _hub(True)
    n._objective = 1000.0
    assert cost_before_shortfall(n, {"lost_load_cost_eur": 100.0}) is None
    assert cost_before_shortfall(n, {"lost_load_cost_eur": 0.0}) == 1000.0
    both = {"lost_load_cost_eur": 100.0, "lost_load_objective_eur": 60.0}
    assert cost_before_shortfall(n, both) == 940.0
    flat = _hub(False)
    flat._objective = 1000.0
    assert cost_before_shortfall(flat, {"lost_load_cost_eur": 100.0}) == 900.0


def test_a_load_named_after_its_use_is_still_electricity():
    n = _hub(False)
    n.add("Carrier", "cooling")
    n.loads.loc["hall", "carrier"] = "cooling"  # on the electricity bus
    tea, _ = _cost_per_mwh(n, voll=0.0)
    assert tea.lcoe_eur_per_mwh == pytest.approx(PRICE)


def test_a_solve_window_by_window_has_no_cost_per_mwh():
    """Its objective is the last window's; the energy would be every window's."""
    cfg = SolverConfig(**STAGED, solve_strategy="myopic")
    assert R.served_electricity_mwh(_hub(True), cfg) == (None, R.WINDOWED_SOLVE_NOTE)


def test_a_hub_that_makes_a_product_has_no_cost_per_mwh():
    n = _hub(False)
    n.add("Carrier", ["H2", "electrolysis"])
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "ely", bus0="site", bus1="h2", carrier="electrolysis", p_nom=9.0)
    n.add("Load", "offtake", bus="h2", p_set=0.0)
    tea, _ = _cost_per_mwh(n, voll=0.0)
    assert tea.lcoe_eur_per_mwh == pytest.approx(PRICE)  # nothing is taken off
    n.loads.loc["offtake", "p_set"] = 1.0
    tea, _ = _cost_per_mwh(n, voll=0.0)
    assert tea.lcoe_eur_per_mwh is None and tea.lcoe_note == R.PRODUCT_HUB_NOTE
    assert tea.lcoh_eur_per_kg is not None


@pytest.mark.live_solve
def test_a_study_without_any_unit_cost_still_says_why():
    """A concentrator: its product has no unit cost either (`eh_concentrator_staged`)."""
    from tests.test_energy_hub_lcoh import _run, certifiable_weak_network

    n = certifiable_weak_network()
    n.add("Carrier", ["ore", "mill"])
    n.add("Bus", "ore", carrier="ore")
    site = n.loads["bus"].iloc[0]
    n.add("Link", "mill", bus0=site, bus1="ore", carrier="mill", p_nom=1.0)
    n.add("Load", "concentrate", bus="ore", p_set=0.01)
    report = _run(n)
    assert report.completeness["tea"] == "not_established"
    assert report.tea is not None
    assert report.tea.lcoe_note == R.PRODUCT_HUB_NOTE


def test_a_hub_that_serves_nothing_says_so():
    n = _hub(False)
    n.remove("Load", ["hall", "services"])
    assert R.served_electricity_mwh(n, SolverConfig()) == (None, R.NO_ELECTRICITY_NOTE)


def test_an_older_report_withholds_its_cost_per_mwh():
    tea, _ = _cost_per_mwh(_hub(False), voll=0.0)
    today = tea.model_dump(mode="json")
    report = {"period_basis": "single_period", "tea": today}
    assert R.mark_legacy_report(report) == report
    old = {k: v for k, v in today.items() if k != "electricity_only"}
    out = R.mark_legacy_report(report | {"tea": old})["tea"]
    assert out["lcoe_eur_per_mwh"] is None
    assert out["lcoe_note"] == out["notes"] == R.OLD_COST_PER_MWH_NOTE
    assert out["lcoe_out_of_date"] is True


def test_an_older_report_with_unserved_energy_withholds_its_cost_at_target():
    section = {"status": "ok", "payload": {"total_system_cost_eur": 5.0}, "note": None}
    old = {
        "period_basis": "npv_multi_period",
        "achieved_ens_permyriad": 3.0,
        "cost_at_target_eur": 5.0,
        "tea": None,
        "sections": {"cost": section},
        "completeness": {"cost": "ok", "tea": "ok"},
    }
    out = R.mark_legacy_report(old)
    assert out["cost_at_target_eur"] is None
    assert out["sections"]["cost"] == {
        "status": "not_established",
        "payload": None,
        "note": R.OLD_COST_AT_TARGET_NOTE,
    }
    assert out["completeness"] == {"cost": "not_established", "tea": "ok"}
    for kept in (
        {"period_basis": "single_period"},
        {"achieved_ens_permyriad": 0.0},
        {"tea": {"electricity_only": True}},
    ):
        assert R.mark_legacy_report(old | kept)["cost_at_target_eur"] == 5.0
