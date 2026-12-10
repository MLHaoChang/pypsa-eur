"""
Opex priced off a time-varying marginal cost (reports walk 2026-12-09, issue 01).

A grid supply priced by the hour keeps its price in `generators_t.marginal_cost`
and 0 in the static `marginal_cost` column, as the hub templates' `grid_supply`
does. The per-carrier economics read only the static column, so the Overview's
opex left out every grid purchase (H2 hub 0.1 vs 1.3 M EUR, data centre 6.0 vs
42.2 M EUR) and the `grid` carrier showed LCOE 0.

The oracle is the hand sum p x price x weight, which is also the LP's own opex
(`cost_breakdown.opex`, from n.statistics).
"""

from __future__ import annotations

import math

import pandas as pd
import pypsa
import pytest

from services.results.cost_breakdown import compute_cost_breakdown
from services.results.economics_by_carrier import compute_economics_by_carrier
from services.results_workbook.overview import overview_figures
from services.solver_service import SolverConfig

PRICES = [10.0, 40.0, 25.0, 80.0]
LOAD = [5.0, 7.0, 6.0, 4.0]


def _result_df(n, accessor, attr, *_a, **_k):
    return getattr(getattr(n, accessor), attr)


def solved_network() -> pypsa.Network:
    """One bus, one load, a grid supply priced by the hour (static price 0), solved."""
    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(len(PRICES)))
    n.add("Carrier", ["grid", "electricity"])
    n.add("Bus", "site", carrier="electricity")
    n.add("Load", "demand", bus="site", p_set=LOAD)
    n.add(
        "Generator",
        "grid_supply",
        bus="site",
        carrier="grid",
        p_nom=20.0,
        marginal_cost=0.0,
    )
    n.generators_t.marginal_cost["grid_supply"] = PRICES
    n.optimize(solver_name="highs")
    return n


@pytest.fixture(scope="module")
def solved():
    return solved_network()


def _hand_opex_eur() -> float:
    return sum(p * c for p, c in zip(LOAD, PRICES))  # weights are 1


def test_the_grid_carrier_opex_prices_each_hour_at_its_own_marginal_cost(solved):
    econ = compute_economics_by_carrier(
        solved, SolverConfig(), None, result_df=_result_df
    )
    grid = econ["by_carrier"]["grid"]
    assert grid["opex_meur"]["total"] == pytest.approx(_hand_opex_eur() / 1e6, rel=1e-9)
    assert grid["gen_cost_meur"]["total"] == pytest.approx(
        _hand_opex_eur() / 1e6, rel=1e-9
    )
    # LCOE = opex / energy = the load-weighted price, not 0.
    assert grid["lcoe_eur_per_mwh"]["total"] == pytest.approx(
        _hand_opex_eur() / sum(LOAD), rel=1e-9
    )


def test_the_overview_opex_equals_the_lp_opex_with_no_storage_curtailment_or_lost_load(
    solved,
):
    cfg = SolverConfig()
    figs = {
        line.key: line for line in overview_figures(solved, cfg, None, _result_df).lines
    }
    lp_opex = compute_cost_breakdown(solved, cfg)["opex"]
    assert lp_opex == pytest.approx(_hand_opex_eur(), rel=1e-9)
    assert figs["opex"].total == pytest.approx(lp_opex / 1e6, rel=1e-9)
    # The reconciliation residual (total − (annualised capex + opex)) is 0 here.
    assert figs["system_cost"].total == pytest.approx(
        figs["capex_annualised"].total + figs["opex"].total, rel=1e-9, abs=1e-12
    )


def test_the_opex_by_carrier_agrees_with_pypsa_statistics(solved):
    """GK B E1: the parity with the LP's own operational expenditure, carrier by carrier."""
    econ = compute_economics_by_carrier(
        solved, SolverConfig(), None, result_df=_result_df
    )
    stats = solved.statistics.opex(groupby="carrier").groupby(level="carrier").sum()
    for carrier, eur in stats.items():
        assert econ["by_carrier"][carrier.lower()]["opex_meur"][
            "total"
        ] == pytest.approx(eur / 1e6, rel=1e-9)


def test_a_static_price_is_booked_as_before():
    """A row with no time-varying price keeps the static path (GK B E4)."""
    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(len(PRICES)))
    n.add("Carrier", ["gas", "electricity"])
    n.add("Bus", "site", carrier="electricity")
    n.add("Load", "demand", bus="site", p_set=LOAD)
    n.add("Generator", "gas", bus="site", carrier="gas", p_nom=20.0, marginal_cost=30.0)
    n.optimize(solver_name="highs")
    econ = compute_economics_by_carrier(n, SolverConfig(), None, result_df=_result_df)
    assert econ["by_carrier"]["gas"]["opex_meur"]["total"] == pytest.approx(
        30.0 * sum(LOAD) / 1e6, rel=1e-9
    )


def test_hourly_prices_on_a_split_storage_and_a_weighted_import_are_priced_hour_by_hour():
    """GK B E1 on the other walks: the split storage's Link and Store VOM read their hourly
    marginal cost, and every term carries the snapshot weight (3 h per snapshot here)."""
    import numpy as np

    from services.solver.split_storage import add_split_storage
    from services.solver.storage_inventory import results_splits
    from tests.test_split_storage_results_readers import W, _econ, _price, _solve

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2025-01-06", periods=24, freq="h"))
    n.snapshot_weightings.loc[:, :] = W
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "load", bus="ac", p_set=20.0)
    n.add(
        "Generator", "import", bus="ac", carrier="import", p_nom=1e3, marginal_cost=0.0
    )
    n.generators_t.marginal_cost["import"] = _price(24)
    add_split_storage(
        n,
        "bat",
        "ac",
        "energy_bess",
        carrier="battery",
        p_nom=10.0,
        efficiency_charge=0.93,
        efficiency_discharge=0.92,
        marginal_cost=0.0,
    )
    vom = np.linspace(0.5, 3.0, 24)
    n.links_t.marginal_cost["bat discharger"] = vom
    n.stores_t.marginal_cost["bat"] = vom[::-1]
    _solve(n)
    (e,) = results_splits(n)
    econ = _econ(n)
    w = n.snapshot_weightings.objective
    imp = (n.generators_t.p["import"] * _price(24) * w).sum()
    assert econ["import"]["opex_meur"]["total"] == pytest.approx(imp / 1e6, rel=1e-6)
    dis = (n.links_t.p0["bat discharger"] * vom * w).sum()
    store = (n.stores_t.p["bat"] * vom[::-1] * w).sum()
    assert dis != 0 and store != 0
    assert econ[e.carrier.lower()]["gen_cost_meur"]["total"] == pytest.approx(
        (dis + store) / 1e6, rel=1e-6
    )


def _gen_cost_meur(n, carrier="grid") -> float:
    econ = compute_economics_by_carrier(n, SolverConfig(), None, result_df=_result_df)
    return econ["by_carrier"][carrier]["gen_cost_meur"]["total"]


def test_an_infinite_hour_books_nothing_for_that_hour_and_the_rest_as_priced():
    """An hour priced inf books nothing; the other hours book as priced (GK B on #2527: one inf
    hour used to zero the whole row, understating it silently)."""
    n = solved_network()
    prices = [10.0, float("inf"), 25.0, 80.0]
    n.generators_t.marginal_cost["grid_supply"] = prices
    p = n.generators_t.p["grid_supply"].tolist()
    w = n.snapshot_weightings["objective"].tolist()
    want = sum(pi * c * wi for pi, c, wi in zip(p, prices, w) if math.isfinite(c))
    assert want > 0
    assert _gen_cost_meur(n) == pytest.approx(want / 1e6, rel=1e-9)


def test_an_all_zero_hourly_price_books_no_opex():
    n = solved_network()
    n.generators_t.marginal_cost["grid_supply"] = [0.0] * len(PRICES)
    assert _gen_cost_meur(n) == 0.0


def test_a_static_price_is_booked_when_finite_negative_included():
    """No hourly series: a finite static price is booked as the LP charges it, a negative one too
    (GK B on #2527: the hourly path booked a negative price, the static path gated it at > 0);
    an infinite one books nothing."""
    n = solved_network()
    n.generators_t.marginal_cost.drop(columns="grid_supply", inplace=True)
    dispatch = float(
        (n.generators_t.p["grid_supply"] * n.snapshot_weightings["objective"]).sum()
    )
    assert dispatch > 0
    n.generators.loc["grid_supply", "marginal_cost"] = float("inf")
    assert _gen_cost_meur(n) == 0.0
    for price in (-5.0, 7.0):
        n.generators.loc["grid_supply", "marginal_cost"] = price
        assert _gen_cost_meur(n) == pytest.approx(price * dispatch / 1e6, rel=1e-9)


def _split_storage_network():
    import numpy as np

    from services.solver.split_storage import add_split_storage
    from tests.test_split_storage_results_readers import W, _price, _solve

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2025-01-06", periods=24, freq="h"))
    n.snapshot_weightings.loc[:, :] = W
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "load", bus="ac", p_set=20.0)
    n.add(
        "Generator", "import", bus="ac", carrier="import", p_nom=1e3, marginal_cost=0.0
    )
    n.generators_t.marginal_cost["import"] = _price(24)
    add_split_storage(
        n,
        "bat",
        "ac",
        "energy_bess",
        carrier="battery",
        p_nom=10.0,
        efficiency_charge=0.93,
        efficiency_discharge=0.92,
        marginal_cost=0.0,
    )
    vom = np.linspace(0.5, 3.0, 24)
    n.links_t.marginal_cost["bat discharger"] = vom
    n.stores_t.marginal_cost["bat"] = vom[::-1]
    _solve(n)
    w = n.snapshot_weightings.objective
    dis = (n.links_t.p0["bat discharger"] * vom * w).sum()
    store = (n.stores_t.p["bat"] * vom[::-1] * w).sum()
    assert dis != 0 and store != 0
    return n, dis, store


def test_a_split_storage_term_with_no_flow_column_is_skipped_not_a_crash():
    """An hourly price whose flow column is missing contributes nothing; the other terms still book."""
    n, _dis, store = _split_storage_network()
    n.links_t.p0 = n.links_t.p0.drop(columns="bat discharger")
    assert _gen_cost_meur(n, "battery") == pytest.approx(store / 1e6, rel=1e-6)


def test_a_split_storage_term_with_no_flow_frame_is_skipped_not_a_crash():
    n, dis, _store = _split_storage_network()
    n.stores_t["p"] = None
    assert _gen_cost_meur(n, "battery") == pytest.approx(dis / 1e6, rel=1e-6)


def _multi_period_grid_network(hourly_zero: bool) -> pypsa.Network:
    periods = [2030, 2040]
    n = pypsa.Network()
    idx = pd.MultiIndex.from_product(
        [periods, pd.date_range("2030-01-01", periods=4, freq="h")],
        names=["period", "timestep"],
    )
    idx.name = "snapshot"
    n.set_snapshots(idx)
    n.investment_periods = periods
    n.investment_period_weightings["years"] = [10, 10]
    n.add("Carrier", ["grid", "electricity"])
    n.add("Bus", "site", carrier="electricity")
    n.add("Load", "demand", bus="site", p_set=5.0)
    n.add(
        "Generator",
        "grid_supply",
        bus="site",
        carrier="grid",
        p_nom=20.0,
        marginal_cost=0.0,
    )
    # An unused priced unit, so the LP has an objective at all.
    n.add(
        "Generator",
        "spare",
        bus="site",
        carrier="electricity",
        p_nom=20.0,
        marginal_cost=50.0,
    )
    if hourly_zero:
        n.generators_t.marginal_cost["grid_supply"] = 0.0
    n.optimize(solver_name="highs", multi_investment_periods=True)
    return n


def test_an_all_zero_hourly_price_on_a_multi_period_network_books_exactly_what_no_series_books():
    """The `> 0` guard: a zero hourly series adds no 0.0 per-period keys, nothing differs from no series."""
    with_zero = _multi_period_grid_network(hourly_zero=True)
    assert "grid_supply" in with_zero.generators_t.marginal_cost.columns
    without = _multi_period_grid_network(hourly_zero=False)
    assert "grid_supply" not in without.generators_t.marginal_cost.columns
    cfg = SolverConfig()
    a = compute_economics_by_carrier(with_zero, cfg, None, result_df=_result_df)
    b = compute_economics_by_carrier(without, cfg, None, result_df=_result_df)
    for key in ("opex_meur", "gen_cost_meur"):
        assert a["by_carrier"]["grid"][key] == b["by_carrier"]["grid"][key]


def test_compare_opex_reconciles_to_the_lp_objective_with_negative_static_and_hourly_prices():
    """GK B W1: the LP objective is the oracle. With no capex, the objective is the variable
    cost alone, so the per-carrier opex must sum to it. One generator has a negative static
    price and another a negative-in-some-hours hourly price; the LP books both as charged."""
    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(len(PRICES)))
    n.snapshot_weightings["objective"] = 2.0
    n.snapshot_weightings["generators"] = 3.0
    n.add("Carrier", ["grid", "electricity", "subsidised", "tariff"])
    n.add("Bus", "site", carrier="electricity")
    n.add("Load", "demand", bus="site", p_set=[p + 4.0 for p in LOAD])
    n.add(
        "Generator",
        "grid_supply",
        bus="site",
        carrier="grid",
        p_nom=20.0,
        marginal_cost=30.0,
    )
    n.add(
        "Generator",
        "subsidy",
        bus="site",
        carrier="subsidised",
        p_nom=2.0,
        marginal_cost=-3.0,
    )
    n.add(
        "Generator", "tou", bus="site", carrier="tariff", p_nom=2.0, marginal_cost=0.0
    )
    n.generators_t.marginal_cost["tou"] = [-2.0, 5.0, -1.0, 6.0]
    n.optimize(solver_name="highs")
    econ = compute_economics_by_carrier(n, SolverConfig(), None, result_df=_result_df)
    opex = sum(c["opex_meur"]["total"] for c in econ["by_carrier"].values())
    assert econ["by_carrier"]["subsidised"]["opex_meur"]["total"] < 0
    assert opex == pytest.approx(float(n.objective) / 1e6, rel=1e-9)


def test_an_infinite_hour_on_a_split_storage_books_only_that_hour_as_nothing():
    """The split-storage walk follows the shared VOM rule too: one inf hour on the discharger
    drops that hour, not the whole group (GK B on #2527)."""
    n, _dis, store = _split_storage_network()
    p0 = n.links_t.p0["bat discharger"]
    hour = p0.abs().idxmax()
    assert p0[hour] != 0
    vom = n.links_t.marginal_cost["bat discharger"].copy()
    n.links_t.marginal_cost.loc[hour, "bat discharger"] = float("inf")
    w = n.snapshot_weightings.objective
    dis = (p0 * vom * w).drop(hour).sum()
    assert _gen_cost_meur(n, "battery") == pytest.approx((dis + store) / 1e6, rel=1e-6)
