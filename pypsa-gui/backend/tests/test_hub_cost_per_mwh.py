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
from services.adequacy.report import cost_before_shortfall, old_shortfall_capture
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
        # 1 of the 7 and 5 of the 11 MW go unserved in a year; one period, no years.
        (6.0, None, 6.0 * 4380.0),
        # 2 of the 11 MW go unserved in every period.
        (9.0, DISCOUNTED, 2.0 * 4380.0 * 15.0),
        # Only 2040 is short: 2 x (4 + 3) and 2 x (8 + 3) MW of demand on 11 MW; the typed load grows too (E1-08).
        (
            11.0,
            DISCOUNTED | dict(load_scalers={"2040": 2.0}),
            (3.0 + 11.0) * 4380.0 * 5.0,
        ),
    ],
    ids=["no periods", "every period", "one period"],
)
def test_unserved_energy_is_not_served_in_its_own_period(grid_mw, settings, lost_mwh):
    n = _hub(settings is not None)
    n.generators.loc["grid", "p_nom"] = grid_mw
    tea, lost = _cost_per_mwh(n, **(settings or dict(voll=5000.0)))
    assert lost == pytest.approx(lost_mwh)
    assert tea.lcoe_eur_per_mwh == pytest.approx(PRICE)


@pytest.mark.parametrize("settings", [None, STAGED | dict(voll=5000.0), DISCOUNTED])
def test_load_called_off_for_a_price_is_not_served(settings):
    """8 of the 7 and 11 MW can be bought: 15 MWh at 30 and 3 MWh called off at 100 are 750,
    and 15 are served, in every pair of hours."""
    n = _hub(settings is not None)
    n.generators.loc["grid", "p_nom"] = 8.0
    called = dict(
        dsr_price_eur_per_mwh=100.0, dsr_share_of_load=0.5, dsr_buses=["site"]
    )
    tea, lost = _cost_per_mwh(n, **((settings or dict(voll=5000.0)) | called))
    assert lost == pytest.approx(0.0)
    assert tea.lcoe_eur_per_mwh == pytest.approx(750.0 / 15.0)


def test_curtailed_data_centre_load_is_not_served():
    n = _hub(False)
    whole, _ = R.served_electricity_mwh(n, SolverConfig())
    p = pd.Series([0.0, 3.0], index=n.snapshots)
    capture = {"dc_curtailment": {"p_t": p, "capture_failed": False}}
    served, _ = R.served_electricity_mwh(n, SolverConfig(), captured=capture)
    assert whole - served == pytest.approx(3.0 * 4380.0)
    capture["dc_curtailment"] = {"p_t": None, "capture_failed": True}
    out = R.served_electricity_mwh(n, SolverConfig(), captured=capture)
    assert out == (None, R.UNKNOWN_CURTAILMENT_NOTE)


@pytest.mark.parametrize("carrier", ["DC", "low voltage", ""])
def test_every_name_of_an_electric_bus_is_electricity(carrier):
    n = _hub(False)
    n.buses.loc["site", "carrier"] = carrier
    tea, _ = _cost_per_mwh(n, voll=0.0)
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


def test_a_load_that_is_switched_off_is_not_served():
    n = _hub(True)
    n.add("Load", "later", bus="site", p_set=5.0, active=False)
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "offtake", bus="h2", p_set=1.0, active=False)
    tea, _ = _cost_per_mwh(n, **STAGED)
    assert tea.lcoe_eur_per_mwh == pytest.approx(PRICE)


@pytest.mark.parametrize("periods", [False, True])
@pytest.mark.parametrize("grid_mw", [20.0, 9.0])
def test_the_energy_takes_the_weights_of_the_cost(periods, grid_mw):
    """The three snapshot weights can be uploaded apart; the solve prices energy by `objective`."""
    n = _hub(periods)
    n.generators.loc["grid", "p_nom"] = grid_mw  # at 9 MW some goes unserved
    n.snapshot_weightings["objective"] = [6000.0, 2000.0] * (len(n.snapshots) // 2)
    settings = DISCOUNTED if periods else dict(voll=5000.0)
    tea, lost = _cost_per_mwh(n, **settings)
    assert (lost > 0) == (grid_mw < 11.0)
    assert tea.lcoe_eur_per_mwh == pytest.approx(PRICE)


@pytest.mark.parametrize(
    ("carrier", "income", "product"),
    [
        ("H2", 50.0, True),
        ("H2", 0.0, True),
        ("heat", 50.0, True),
        ("heat", 0.0, False),  # heat let go for nothing
        ("AC", 50.0, False),  # exported electricity
    ],
)
@pytest.mark.parametrize("sign", [-1.0, 1.0])
def test_a_product_sold_without_a_load_is_a_product(carrier, income, product, sign):
    n = _hub(False)
    n.add("Carrier", "making")
    n.add("Bus", "out", carrier=carrier)
    n.add(
        "Link",
        "maker",
        bus0="site",
        bus1="out",
        carrier="making",
        p_nom=2.0,
        p_min_pu=1.0,
    )
    taken = {
        -1.0: {"p_min_pu": 0.0, "p_max_pu": 1.0},
        1.0: {"p_min_pu": -1.0, "p_max_pu": 0.0},
    }
    n.add("Generator", "buyer", bus="out", p_nom=9.0, sign=sign, **taken[sign])
    n.generators.loc["buyer", "marginal_cost"] = sign * income
    tea, _ = _cost_per_mwh(n, voll=0.0)
    assert (tea.lcoe_note == R.PRODUCT_HUB_NOTE) is product


def test_hydrogen_kept_only_as_storage_leaves_the_figure():
    """Made in the cheap hour and burnt in the dear one: the hub still serves only electricity."""
    n = _hub(False)
    n.add("Carrier", ["electrolysis", "fuel cell"])
    n.add("Bus", "h2", carrier="H2")
    n.generators_t.marginal_cost["grid"] = [30.0, 300.0]
    n.add("Link", "ely", bus0="site", bus1="h2", carrier="electrolysis", p_nom=4.0)
    n.add("Store", "tank", bus="h2", e_nom=1e6, e_cyclic=True)
    n.add("Link", "fc", bus0="h2", bus1="site", carrier="fuel cell", p_nom=4.0)
    tea, _ = _cost_per_mwh(n, voll=0.0)
    assert n.links_t.p0["fc"].max() > 0
    assert tea.lcoe_eur_per_mwh is not None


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
    assert out["cost_note"] == R.OLD_COST_AT_TARGET_NOTE
    assert out["sections"]["cost"] == {
        "status": "not_established",
        "payload": None,
        "note": R.OLD_COST_AT_TARGET_NOTE,
    }
    assert out["completeness"] == {"cost": "not_established", "tea": "ok"}
    unknown = R.mark_legacy_report(old | {"achieved_ens_permyriad": None})
    assert unknown["cost_at_target_eur"] is None
    for kept in (
        {"period_basis": "single_period"},
        {"achieved_ens_permyriad": 0.0},
        {"tea": {"electricity_only": True}},
    ):
        out = R.mark_legacy_report(old | kept)
        assert out["cost_at_target_eur"] == 5.0 and "cost_note" not in out


@pytest.mark.parametrize(
    ("note", "words"),
    [
        (
            R.PRODUCT_HUB_NOTE,
            "not established: the hub also makes something other than",
        ),
        (
            R.OLD_COST_PER_MWH_NOTE,
            "out of date: the study worked it out by an older rule,",
        ),
    ],
)
def test_the_word_report_says_once_why_there_is_no_figure(note, words):
    from services.reports.evidence import _t_headline, _t_tea

    tea = {"lcoe_eur_per_mwh": None, "lcoe_note": note}
    for table in (_t_tea(tea), _t_headline({"tea": tea})):
        row = dict(table.rows)["Cost per MWh served (study)"]
        assert row.startswith(words) and row.count("established") <= 1
    withheld = {"cost_at_target_eur": None, "cost_note": R.OLD_COST_AT_TARGET_NOTE}
    row = dict(_t_headline(withheld).rows)["Cost at target"]
    assert row.startswith("out of date: the study took too much off it")


@pytest.mark.parametrize("odd", [3, "x", ["x"], True])
def test_an_odd_value_in_a_stored_report_counts_as_absent(odd):
    from services.reports.evidence import _headline, _t_headline, _t_tea

    base = {"period_basis": "npv_multi_period", "achieved_ens_permyriad": 3.0}
    assert R.old_shortfall_cost(base | {"tea": odd}) is True
    section = {"tea": {"status": "ok", "payload": odd}}
    out = R.mark_legacy_report(base | {"tea": odd, "sections": section})
    assert out["tea"] is None and out["sections"]["tea"]["payload"] is None
    _t_headline(_headline({"tea": odd}))

    note = odd if not isinstance(odd, str) else {"x": 1}
    names = odd if odd != ["x"] else ["x", 3]
    tea = {"lcoe_note": note, "idle_electrolysers": names, "lcoh_eur_per_kg": 4.0}
    stored = {"period_basis": "single_period", "cost_note": note, "tea": tea}
    out = R.mark_legacy_report(stored)
    assert out["cost_note"] is None and out["tea"]["lcoe_note"] is None
    assert out["tea"]["idle_electrolysers"] is None
    assert out["tea"]["lcoh_note"] == R.OLD_IDLE_NOTE  # as a study that names none
    rows = dict(_t_headline(_headline(stored)).rows)
    assert rows["Cost at target"] == rows["Cost per MWh served (study)"]
    assert (
        dict(_t_tea(tea).rows)["Cost per MWh served (study)"] == rows["Cost at target"]
    )


def test_the_results_summary_is_told_why_the_cost_is_missing():
    n = _hub(True)
    assert old_shortfall_capture(n, {"lost_load_cost_eur": 100.0}) is True
    for capture in (None, {}, {"lost_load_cost_eur": 0.0}):
        assert old_shortfall_capture(n, capture) is False
    both = {"lost_load_cost_eur": 100.0, "lost_load_objective_eur": 60.0}
    assert old_shortfall_capture(n, both) is False
    assert old_shortfall_capture(_hub(False), {"lost_load_cost_eur": 100.0}) is False
