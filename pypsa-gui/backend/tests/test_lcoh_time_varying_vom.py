"""
LCOH input VOM priced off a time-varying marginal cost (reports walk 2026-12-09, issue 12).

An electrolyser Link whose VOM is priced by the hour keeps the price in
`links_t.marginal_cost` and 0 in the static `marginal_cost` column. The results
LCOH (`services.results.lcoh`) and the compare economics' per-asset LCOH
(`services.compare.economics`) both read only the static column, so each left
the VOM out. Both must read the same hourly price.

The oracle is the hand sum |p0| x price x objective weight, the LP's own charge.
The objective weight (2) differs from the generators weight (3) and the two
periods span different years, so a missing or swapped weight shows.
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
STATIC_VOM = 10.0
EFF = 0.7
GRID_PRICE = 30.0
OBJECTIVE_W = 2.0
GENERATORS_W = 3.0
PERIODS = [2030, 2040]
PERIOD_YEARS = [10.0, 5.0]


def _result_df(n, accessor, attr, *_a, **_k):
    return getattr(getattr(n, accessor), attr)


def _network(
    hourly=VOM,
    static: float = 0.0,
    *,
    multi: bool = False,
    mixed: bool = False,
    generators_w: float = GENERATORS_W,
) -> pypsa.Network:
    """Grid -> electrolyser -> H2 load; `hourly` is the Link's hourly VOM (None: static only).

    `mixed` adds a second electrolyser, `elz_static`, priced only by the static column
    and feeding its own H2 load, in the same run.
    """
    n = pypsa.Network()
    if multi:
        idx = pd.MultiIndex.from_product(
            [PERIODS, pd.date_range("2030-01-01", periods=2, freq="2h")],
            names=["period", "timestep"],
        )
        idx.name = "snapshot"
        n.set_snapshots(idx)
        n.investment_periods = PERIODS
        n.investment_period_weightings["years"] = PERIOD_YEARS
    else:
        n.set_snapshots(pd.RangeIndex(len(VOM)))
    n.snapshot_weightings["objective"] = OBJECTIVE_W
    n.snapshot_weightings["generators"] = generators_w
    n.snapshot_weightings["stores"] = generators_w
    n.add("Carrier", ["AC", "H2", "grid", "electrolysis"])
    n.add("Bus", "el", carrier="AC")
    n.add(
        "Generator",
        "grid_supply",
        bus="el",
        carrier="grid",
        p_nom=50.0,
        marginal_cost=GRID_PRICE,
    )
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "h2_demand", bus="h2", p_set=H2_LOAD)
    n.add(
        "Link",
        "electrolyser",
        bus0="el",
        bus1="h2",
        carrier="electrolysis",
        p_nom=20.0,
        efficiency=EFF,
        marginal_cost=static,
    )
    if mixed:
        n.add("Bus", "h2b", carrier="H2")
        n.add("Load", "h2b_demand", bus="h2b", p_set=H2_LOAD[::-1])
        n.add(
            "Link",
            "elz_static",
            bus0="el",
            bus1="h2b",
            carrier="electrolysis",
            p_nom=20.0,
            efficiency=EFF,
            marginal_cost=STATIC_VOM,
        )
    if hourly is not None:
        n.links_t.marginal_cost["electrolyser"] = hourly
    n.optimize(solver_name="highs", multi_investment_periods=multi)
    return n


@pytest.fixture(scope="module")
def hourly():
    return _network()


def _hand_vom_eur(
    n, prices, link="electrolyser", sl=slice(None), years: float = 1.0
) -> float:
    p0 = n.links_t.p0[link].abs().tolist()[sl]
    return sum(p * c for p, c in zip(p0, prices[sl])) * OBJECTIVE_W * years


def _lcoh_row(n, link="electrolyser"):
    payload = compute_lcoh(n, SolverConfig(), result_df=_result_df)
    return next(r for r in payload["rows"] if r["name"] == link)


def _econ_entry(n, link="electrolyser", periods=()):
    econ = _compute_economics_summary(
        n, list(periods), bool(periods), True, prices_from_state=False
    )
    return next(e for e in econ.per_asset_lcoh if e.name == link)


def test_the_lcoh_vom_prices_each_hour_at_its_own_marginal_cost(hourly):
    want = _hand_vom_eur(hourly, VOM)
    assert want > 0
    assert _lcoh_row(hourly)["vom_cost_eur"] == pytest.approx(want)


def test_the_economics_per_asset_opex_prices_each_hour_at_its_own_marginal_cost(hourly):
    want = _hand_vom_eur(hourly, VOM)
    assert _econ_entry(hourly).opex_meur.total == pytest.approx(want / 1e6)


def test_the_lcoh_and_the_economics_figure_agree_on_an_hourly_vom(hourly):
    # Unequal weights (objective 2, generators 3): both count output on the same basis (issue 18).
    row, entry = _lcoh_row(hourly), _econ_entry(hourly)
    assert row["vom_cost_eur"] == pytest.approx(entry.opex_meur.total * 1e6)
    assert row["lcoh_eur_per_mwh_h2"] == pytest.approx(entry.lcoh_eur_per_mwh.total)


def test_a_static_vom_is_booked_as_before():
    n = _network(hourly=None, static=STATIC_VOM)
    want = _hand_vom_eur(n, [STATIC_VOM] * len(VOM))
    assert _lcoh_row(n)["vom_cost_eur"] == pytest.approx(want)
    assert _econ_entry(n).opex_meur.total == pytest.approx(want / 1e6)


def test_the_hourly_price_wins_over_a_static_one():
    n = _network(static=99.0)
    want = _hand_vom_eur(n, VOM)
    assert _lcoh_row(n)["vom_cost_eur"] == pytest.approx(want)
    assert _econ_entry(n).opex_meur.total == pytest.approx(want / 1e6)


def test_an_hourly_and_a_static_link_in_one_run_each_read_their_own_price():
    n = _network(mixed=True)
    cases = {"electrolyser": VOM, "elz_static": [STATIC_VOM] * len(VOM)}
    for link, prices in cases.items():
        want = _hand_vom_eur(n, prices, link)
        assert want > 0
        assert _lcoh_row(n, link)["vom_cost_eur"] == pytest.approx(want), link
        assert _econ_entry(n, link).opex_meur.total == pytest.approx(want / 1e6), link


def test_an_all_zero_hourly_price_books_no_vom_in_either_figure():
    n = _network(hourly=[0.0] * len(VOM), static=STATIC_VOM)
    assert _lcoh_row(n)["vom_cost_eur"] == 0.0
    assert _econ_entry(n).opex_meur.total == 0.0


def test_a_nan_hour_is_priced_at_zero_in_both_figures_as_the_dispatch_walk_does():
    # Set after the solve: the LP rejects a NaN cost, a stored network need not.
    n = _network(static=STATIC_VOM)
    n.links_t.marginal_cost.loc[n.snapshots[1], "electrolyser"] = math.nan
    want = _hand_vom_eur(n, [VOM[0], 0.0, VOM[2], VOM[3]])
    row = _lcoh_row(n)
    assert row["vom_cost_eur"] == pytest.approx(want)
    assert math.isfinite(row["lcoh_eur_per_mwh_h2"])
    assert _econ_entry(n).opex_meur.total == pytest.approx(want / 1e6)


def test_an_infinite_hour_books_nothing_for_that_hour_and_the_rest_as_priced():
    # Set after the solve: the LP rejects an infinite cost, a stored network need not.
    # GK B on #2527: one inf hour used to zero the whole link's VOM.
    n = _network(static=STATIC_VOM)
    n.links_t.marginal_cost.loc[n.snapshots[1], "electrolyser"] = math.inf
    want = _hand_vom_eur(n, [VOM[0], 0.0, VOM[2], VOM[3]])
    assert want > 0
    row = _lcoh_row(n)
    assert row["vom_cost_eur"] == pytest.approx(want)
    assert math.isfinite(row["lcoh_eur_per_mwh_h2"])
    assert _econ_entry(n).opex_meur.total == pytest.approx(want / 1e6)


@pytest.mark.parametrize(
    "hourly", [None, [-STATIC_VOM] * len(VOM)], ids=["static", "hourly"]
)
def test_a_negative_vom_is_booked_on_the_static_and_the_hourly_path_alike(hourly):
    # GK B on #2527: the hourly path booked a negative VOM, the static path gated it (> 0).
    # Both book it now, as the LP charges it.
    n = _network(hourly=hourly, static=-STATIC_VOM if hourly is None else 0.0)
    want = _hand_vom_eur(n, [-STATIC_VOM] * len(VOM))
    assert want < 0
    row, entry = _lcoh_row(n), _econ_entry(n)
    assert row["vom_cost_eur"] == pytest.approx(want)
    assert entry.opex_meur.total == pytest.approx(want / 1e6)
    assert entry.lcoh_eur_per_mwh.total == pytest.approx(row["lcoh_eur_per_mwh_h2"])


def test_each_period_prices_its_own_hours_and_both_figures_agree_by_period():
    n = _network(multi=True)
    row, entry = _lcoh_row(n), _econ_entry(n, periods=PERIODS)
    vom_by_period = {r["period"]: r["vom_cost_eur"] for r in row["by_period"]}
    assert vom_by_period[2030] == pytest.approx(
        _hand_vom_eur(n, VOM, sl=slice(0, 2), years=PERIOD_YEARS[0])
    )
    assert vom_by_period[2040] == pytest.approx(
        _hand_vom_eur(n, VOM, sl=slice(2, 4), years=PERIOD_YEARS[1])
    )
    assert sum(vom_by_period.values()) == pytest.approx(row["vom_cost_eur"])
    for period, vom in vom_by_period.items():
        assert entry.opex_meur.by_period[str(period)] * 1e6 == pytest.approx(vom)


def _hand_output_mwh(n, link="electrolyser") -> float:
    """H2 out: forward flow only, x efficiency, on the generators (energy) weight."""
    return sum(max(p, 0.0) for p in n.links_t.p0[link]) * EFF * GENERATORS_W


def test_both_figures_count_output_on_the_generators_weight(hourly):
    # Reports issue 18: Compare counted output on the objective weight, so with objective 2
    # and generators 3 its EUR/MWh was 3/2 of the LCOH view's for the same electrolyser.
    want_mwh = _hand_output_mwh(hourly)
    row, entry = _lcoh_row(hourly), _econ_entry(hourly)
    assert row["h2_produced_mwh"] == pytest.approx(want_mwh)
    assert entry.output_gwh.total * 1000.0 == pytest.approx(want_mwh)
    cost = (
        _hand_vom_eur(hourly, VOM)
        + sum(max(p, 0.0) * GRID_PRICE for p in hourly.links_t.p0["electrolyser"])
        * OBJECTIVE_W
    )
    assert row["lcoh_eur_per_mwh_h2"] == pytest.approx(cost / want_mwh)
    assert entry.lcoh_eur_per_mwh.total == pytest.approx(cost / want_mwh)


def test_a_reverse_flow_hour_is_not_output_in_either_figure():
    # Set after the solve: a stored network may carry a reverse-flow hour (fuel-cell mode).
    n = _network()
    n.links_t.p0.loc[n.snapshots[1], "electrolyser"] = -2.0
    want_mwh = _hand_output_mwh(n)
    assert _lcoh_row(n)["h2_produced_mwh"] == pytest.approx(want_mwh)
    assert _econ_entry(n).output_gwh.total * 1000.0 == pytest.approx(want_mwh)
    assert _econ_entry(n).lcoh_eur_per_mwh.total == pytest.approx(
        _lcoh_row(n)["lcoh_eur_per_mwh_h2"]
    )


def test_each_period_counts_output_on_the_generators_weight_in_both_figures():
    n = _network(multi=True)
    row, entry = _lcoh_row(n), _econ_entry(n, periods=PERIODS)
    p0 = n.links_t.p0["electrolyser"].clip(lower=0).tolist()
    for period, sl, years in (
        (2030, slice(0, 2), PERIOD_YEARS[0]),
        (2040, slice(2, 4), PERIOD_YEARS[1]),
    ):
        want = sum(p0[sl]) * EFF * GENERATORS_W * years
        got_lcoh = next(r for r in row["by_period"] if r["period"] == period)
        assert got_lcoh["h2_produced_mwh"] == pytest.approx(want)
        assert entry.output_gwh.by_period[str(period)] * 1000.0 == pytest.approx(want)
        assert entry.lcoh_eur_per_mwh.by_period[str(period)] == pytest.approx(
            got_lcoh["lcoh_eur_per_mwh_h2"]
        )


def test_a_non_finite_static_vom_books_nothing_in_either_figure():
    n = _network(hourly=None, static=STATIC_VOM)
    n.links.loc["electrolyser", "marginal_cost"] = math.inf
    row, entry = _lcoh_row(n), _econ_entry(n)
    assert row["vom_cost_eur"] == 0.0
    assert entry.opex_meur.total == 0.0
    assert entry.lcoh_eur_per_mwh.total == pytest.approx(row["lcoh_eur_per_mwh_h2"])


@pytest.mark.parametrize("eff", [-EFF, 0.0, math.nan])
def test_an_unusable_efficiency_is_read_the_same_way_in_both_figures(eff):
    # Compare used |eff|, lcoh.py 1.0 for eff <= 0: the two counts differed for such a link.
    # Set after the solve: the LP would not run with it, a stored network may carry it.
    n = _network()
    n.links.loc["electrolyser", "efficiency"] = eff
    row, entry = _lcoh_row(n), _econ_entry(n)
    want_mwh = _hand_output_mwh(n) / EFF  # read as efficiency 1
    assert row["h2_produced_mwh"] == pytest.approx(want_mwh)
    assert entry.output_gwh.total * 1000.0 == pytest.approx(want_mwh)
    assert entry.lcoh_eur_per_mwh.total == pytest.approx(row["lcoh_eur_per_mwh_h2"])


def test_the_output_follows_the_links_hourly_efficiency():
    """E1-06: both LCOH figures count the hydrogen the solve made, at each hour's own efficiency."""
    n = _network()
    n.links_t.efficiency["electrolyser"] = [0.5, 0.8, float("nan"), 0.6]
    p0 = n.links_t.p0["electrolyser"]
    made = float((p0 * [0.5, 0.8, EFF, 0.6]).sum()) * GENERATORS_W
    row, entry = _lcoh_row(n), _econ_entry(n)
    assert row["h2_produced_mwh"] == pytest.approx(made)
    assert row["efficiency"] == pytest.approx(made / float(p0.sum() * GENERATORS_W))
    assert entry.lcoh_eur_per_mwh.total == pytest.approx(row["lcoh_eur_per_mwh_h2"])


def test_an_idle_link_with_an_hourly_efficiency_shows_the_typed_one():
    n = _network()
    n.links_t.efficiency["electrolyser"] = [0.5, 0.8, 0.7, 0.6]
    n.links_t.p0["electrolyser"] = 0.0
    row = _lcoh_row(n)
    assert row["h2_produced_mwh"] == 0.0 and row["efficiency"] == pytest.approx(EFF)
