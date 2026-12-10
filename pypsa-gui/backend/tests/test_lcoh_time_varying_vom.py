"""
LCOH input VOM priced off a time-varying marginal cost (reports walk 2026-12-09, issue 12).

An electrolyser Link whose VOM is priced by the hour keeps the price in
`links_t.marginal_cost` and 0 in the static `marginal_cost` column. The results
LCOH (`services.results.lcoh`) and the compare economics' per-asset LCOH
(`services.compare.economics`) both read only the static column, so each left
the VOM out. Both must read the same hourly price.

The oracle is the hand sum |p0| x price x weight, the LP's own charge. Each
snapshot stands for 2 hours, so a missing weight shows.
"""

from __future__ import annotations

import math

import pandas as pd
import pypsa
import pytest

from services.compare.economics import _compute_economics_summary
from services.results.lcoh import compute_lcoh
from services.solver_service import SolverConfig

VOM = [5.0, 20.0, 12.0, 40.0]
H2_LOAD = [3.0, 6.0, 4.0, 2.0]
EFF = 0.7
GRID_PRICE = 30.0
HOURS = 2.0
PERIODS = [2030, 2040]
PERIOD_YEARS = 10.0


def _result_df(n, accessor, attr, *_a, **_k):
    return getattr(getattr(n, accessor), attr)


def _network(hourly=VOM, static: float = 0.0, *, multi: bool = False) -> pypsa.Network:
    """Grid -> electrolyser -> H2 load; `hourly` is the Link's hourly VOM (None: static only)."""
    n = pypsa.Network()
    if multi:
        idx = pd.MultiIndex.from_product(
            [PERIODS, pd.date_range("2030-01-01", periods=2, freq="2h")],
            names=["period", "timestep"],
        )
        idx.name = "snapshot"
        n.set_snapshots(idx)
        n.investment_periods = PERIODS
        n.investment_period_weightings["years"] = [PERIOD_YEARS] * len(PERIODS)
    else:
        n.set_snapshots(pd.RangeIndex(len(VOM)))
    n.snapshot_weightings.loc[:, :] = HOURS
    n.add("Carrier", ["AC", "H2", "grid", "electrolysis"])
    n.add("Bus", "el", carrier="AC")
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "grid_supply", bus="el", carrier="grid", p_nom=50.0,
          marginal_cost=GRID_PRICE)
    n.add("Load", "h2_demand", bus="h2", p_set=H2_LOAD)
    n.add("Link", "electrolyser", bus0="el", bus1="h2", carrier="electrolysis",
          p_nom=20.0, efficiency=EFF, marginal_cost=static)
    if hourly is not None:
        n.links_t.marginal_cost["electrolyser"] = hourly
    n.optimize(solver_name="highs", multi_investment_periods=multi)
    return n


@pytest.fixture(scope="module")
def hourly():
    return _network()


def _hand_vom_eur(n, prices, sl=slice(None), years: float = 1.0) -> float:
    p0 = n.links_t.p0["electrolyser"].abs().tolist()[sl]
    return sum(p * c for p, c in zip(p0, prices[sl])) * HOURS * years


def _lcoh_row(n):
    payload = compute_lcoh(n, SolverConfig(), result_df=_result_df)
    return next(r for r in payload["rows"] if r["name"] == "electrolyser")


def _econ_entry(n, periods=()):
    econ = _compute_economics_summary(n, list(periods), bool(periods), True, prices_from_state=False)
    return next(e for e in econ.per_asset_lcoh if e.name == "electrolyser")


def test_the_lcoh_vom_prices_each_hour_at_its_own_marginal_cost(hourly):
    want = _hand_vom_eur(hourly, VOM)
    assert want > 0
    assert _lcoh_row(hourly)["vom_cost_eur"] == pytest.approx(want)


def test_the_economics_per_asset_opex_prices_each_hour_at_its_own_marginal_cost(hourly):
    want = _hand_vom_eur(hourly, VOM)
    assert _econ_entry(hourly).opex_meur.total == pytest.approx(want / 1e6)


def test_the_lcoh_and_the_economics_figure_agree_on_an_hourly_vom(hourly):
    row, entry = _lcoh_row(hourly), _econ_entry(hourly)
    assert row["vom_cost_eur"] == pytest.approx(entry.opex_meur.total * 1e6)
    assert row["lcoh_eur_per_mwh_h2"] == pytest.approx(entry.lcoh_eur_per_mwh.total)


def test_a_static_vom_is_booked_as_before():
    n = _network(hourly=None, static=10.0)
    want = _hand_vom_eur(n, [10.0] * len(VOM))
    assert _lcoh_row(n)["vom_cost_eur"] == pytest.approx(want)
    assert _econ_entry(n).opex_meur.total == pytest.approx(want / 1e6)


def test_the_hourly_price_wins_over_a_static_one():
    n = _network(static=99.0)
    want = _hand_vom_eur(n, VOM)
    assert _lcoh_row(n)["vom_cost_eur"] == pytest.approx(want)
    assert _econ_entry(n).opex_meur.total == pytest.approx(want / 1e6)


def test_an_all_zero_hourly_price_books_no_vom_in_either_figure():
    n = _network(hourly=[0.0] * len(VOM), static=10.0)
    assert _lcoh_row(n)["vom_cost_eur"] == 0.0
    assert _econ_entry(n).opex_meur.total == 0.0


def test_a_non_finite_hourly_price_books_no_vom_in_either_figure():
    # Set after the solve: the LP rejects an infinite cost, a stored network need not.
    n = _network()
    n.links_t.marginal_cost.loc[n.snapshots[1], "electrolyser"] = math.inf
    row = _lcoh_row(n)
    assert row["vom_cost_eur"] == 0.0
    assert math.isfinite(row["lcoh_eur_per_mwh_h2"])
    assert _econ_entry(n).opex_meur.total == 0.0


def test_each_period_prices_its_own_hours_and_both_figures_agree_by_period():
    n = _network(multi=True)
    row, entry = _lcoh_row(n), _econ_entry(n, PERIODS)
    vom_by_period = {r["period"]: r["vom_cost_eur"] for r in row["by_period"]}
    assert vom_by_period[2030] == pytest.approx(_hand_vom_eur(n, VOM, slice(0, 2), PERIOD_YEARS))
    assert vom_by_period[2040] == pytest.approx(_hand_vom_eur(n, VOM, slice(2, 4), PERIOD_YEARS))
    assert sum(vom_by_period.values()) == pytest.approx(row["vom_cost_eur"])
    for period, vom in vom_by_period.items():
        assert entry.opex_meur.by_period[str(period)] * 1e6 == pytest.approx(vom)
