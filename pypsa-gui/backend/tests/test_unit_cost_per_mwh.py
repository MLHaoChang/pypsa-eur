"""E5-11 and E5-14: a unit's cost per MWh holds everything the solve paid to run it, and a plant without
output has none.

Three site types: an isolated site with a genset on a fuel curve (its no-load fuel and its O&M per running hour
are a stand-by cost), a hydrogen site whose electrolyser pays per start and per hour on, and a network with two
investment periods. The routes to each expected figure: by hand, the solver's objective, the cost breakdown.
"""

from __future__ import annotations

import queue
import threading

import pandas as pd
import pypsa
import pytest

from services.asset_results import compute as C
from services.compare.dispatch import _compute_dispatch_summary
from services.compare.economics import _compute_economics_summary
from services.results.asset_economics import compute_asset_economics
from services.results.cost_breakdown import compute_cost_breakdown
from services.results.lcoh import compute_lcoh
from services.results_workbook.overview import overview_figures
from services.solver import process_uc as U
from services.solver_service import SolverConfig, run_simulation
from tests.test_start_cost_weighting import _net, _solve


def _raw(n, accessor, attr, *_a, **_k):
    return getattr(getattr(n, accessor), attr, None)


def _run(n):
    cfg = SolverConfig()
    status, why = run_simulation(
        cfg, n, threading.Lock(), threading.Event(), queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )  # fmt: skip
    assert status in ("ok", "optimal"), why
    return n, cfg


def _site():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    n.snapshot_weightings.loc[:] = 365.0
    n.add("Carrier", ["AC", "H2", "diesel", "standby", "grid", "electrolyser"])
    n.add("Bus", "b", carrier="AC")
    return n


def _gensets():
    n = _site()
    load = [2] * 6 + [0] * 6 + [5] * 8 + [0] * 2 + [3] * 2
    n.add("Load", "l", bus="b", p_set=[float(v) for v in load])
    n.add(
        "Generator", "g", bus="b", carrier="diesel", p_nom=6.0, committable=True,
        p_min_pu=0.2, start_up_cost=100.0,
    )  # fmt: skip
    curve = dict(fuel_curve_slope=2.4, fuel_curve_no_load=0.2, fuel_price=80.0)
    for col, v in {**curve, "om_cost_per_run_hour": 12.0}.items():
        n.generators.loc["g", col] = v
    n.add("Generator", "spare", bus="b", carrier="standby", p_nom=5.0,
          marginal_cost=9000.0, capital_cost=100_000.0)  # fmt: skip
    return _run(n)


#: 58 MWh and 16 running hours a day: fuel, no-load fuel, O&M; the starts of the day the solver counts.
GENSET_FUEL = 58 * 2.4 * 80.0 * 365.0
GENSET_ON = 16 * (0.2 * 6.0 * 80.0 + 12.0) * 365.0


def _hydrogen():
    n = _site()
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "l", bus="h2", p_set=[7.0] * 6 + [0.0] * 6 + [3.5] * 6 + [0.0] * 6)
    n.add("Generator", "grid", bus="b", carrier="grid", p_nom=50.0, marginal_cost=60.0)
    n.add(
        "Link", "ely", bus0="b", bus1="h2", carrier="electrolyser", efficiency=0.7, p_nom=10.0,
        marginal_cost=2.0, committable=True, p_min_pu=0.2, start_up_cost=40.0, shut_down_cost=10.0,
        stand_by_cost=5.0, up_time_before=0,
    )  # fmt: skip
    return _run(n)


#: 90 MWh in at 2 EUR, 12 hours on at 5 EUR, two starts and two stops.
ELECTROLYSER = (90 * 2.0 + 12 * 5.0 + 2 * 40.0 + 2 * 10.0) * 365.0


def _carrier(n, cfg, carrier, periods=()):
    out = _compute_economics_summary(
        n, list(periods), bool(periods), True, prices_from_state=False, cfg=cfg
    )
    return out.by_carrier[carrier]


def _asset(n, cfg, group, name):
    rows = compute_asset_economics(n, cfg, result_df=_raw)
    return next(r for r in rows[group] if r["name"] == name)


def _asset_sum(n, cfg):
    rows = compute_asset_economics(n, cfg, result_df=_raw)
    groups = ("generators", "links", "storage_units", "stores")
    return sum(r["vom_cost_eur"] for g in groups for r in rows.get(g) or [])


def test_a_genset_on_a_fuel_curve_costs_what_the_solve_paid():
    n, cfg = _gensets()
    starts = float(n.generators_t.start_up["g"].sum())
    want = GENSET_FUEL + GENSET_ON + starts * 100.0 * 365.0
    assert want == pytest.approx(4_768_360.0) == pytest.approx(n.objective)

    row = _asset(n, cfg, "generators", "g")
    assert row["vom_cost_eur"] == pytest.approx(want)
    assert row["lcoe_eur_per_mwh"] == pytest.approx(225.24, abs=0.01)
    carrier = _carrier(n, cfg, "diesel")
    assert carrier.opex_meur.total * 1e6 == pytest.approx(want)
    assert carrier.gen_cost_meur.total * 1e6 == pytest.approx(want)
    assert carrier.lcoe_eur_per_mwh.total == pytest.approx(225.24, abs=0.01)
    ctx = C.build_ctx(n, "Generator", "g", source="lopf", sns=n.snapshots)
    assert C.gen_vom(ctx) == pytest.approx(want)
    assert C.gen_lcoe(ctx) == pytest.approx(225.24, abs=0.01)
    assert _compute_dispatch_summary(n, [], False, True, cfg=cfg).opex_meur.total * 1e6 == pytest.approx(want)  # fmt: skip


def test_an_electrolyser_pays_its_starts_stops_and_hours_on():
    n, cfg = _hydrogen()
    supply = 90 * 60.0 * 365.0
    assert n.links_t.start_up["ely"].sum() == n.links_t.shut_down["ely"].sum() == 2.0
    assert n.objective == pytest.approx(ELECTROLYSER + supply)

    assert _asset(n, cfg, "links", "ely")["vom_cost_eur"] == pytest.approx(ELECTROLYSER)
    assert _carrier(n, cfg, "electrolyser").opex_meur.total * 1e6 == pytest.approx(
        ELECTROLYSER
    )
    out = _compute_economics_summary(
        n, [], False, True, prices_from_state=False, cfg=cfg
    )
    (entry,) = out.per_asset_lcoh
    assert entry.opex_meur.total * 1e6 == pytest.approx(ELECTROLYSER)
    (row,) = compute_lcoh(n, cfg, result_df=_raw, price_limit=None)["rows"]
    assert row["vom_cost_eur"] == pytest.approx(ELECTROLYSER)
    ctx = C.build_ctx(n, "Link", "ely", source="lopf", sns=n.snapshots)
    assert C.link_vom(ctx) == pytest.approx(ELECTROLYSER)
    dispatch = _compute_dispatch_summary(n, [], False, True, cfg=cfg)
    assert dispatch.opex_meur.total * 1e6 == pytest.approx(ELECTROLYSER + supply)


@pytest.mark.parametrize("site", [_gensets, _hydrogen])
def test_the_assets_add_up_to_the_cost_breakdown_and_the_objective(site):
    n, cfg = site()
    capex = 5.0 * 100_000.0 if "spare" in n.generators.index else 0.0
    assert _asset_sum(n, cfg) == pytest.approx(compute_cost_breakdown(n, cfg)["opex"])
    assert _asset_sum(n, cfg) == pytest.approx(
        n.objective
    )  # a fixed plant is no term of the LP
    fixed = sum(
        r["fixed_cost_eur"]
        for r in compute_asset_economics(n, cfg, result_df=_raw)["generators"]
    )
    assert fixed == pytest.approx(capex)


def test_each_period_holds_its_own_starts():
    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0, multi=True)
    n.investment_period_weightings["years"] = [10.0, 5.0]
    _solve(n)
    cfg = SolverConfig()
    want = 5 * 3 * (100.0 + 10.0)
    row = _asset(n, cfg, "generators", "g")
    assert row["vom_cost_eur"] == pytest.approx(want)
    assert {r["period"]: r["vom_cost_eur"] for r in row["by_period"]} == pytest.approx(
        {2030: 0.0, 2040: want}
    )
    assert row["vom_cost_eur"] == pytest.approx(compute_cost_breakdown(n, cfg)["opex"])


def test_a_period_without_output_has_no_cost_per_mwh():
    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0, multi=True)
    n.investment_period_weightings["years"] = [10.0, 5.0]
    _solve(n)
    n.generators["carrier"] = "gas"
    n.generators["capital_cost"] = 50.0
    n.generators["p_nom_opt"] = n.generators["p_nom"]
    carrier = _carrier(n, SolverConfig(), "gas", periods=(2030, 2040))
    assert carrier.capex_meur.by_period["2030"] > 0.0
    assert set(carrier.lcoe_eur_per_mwh.by_period) == {"2040"}


def test_a_plant_that_never_runs_has_no_cost_per_mwh():
    n, cfg = _gensets()
    spare = _carrier(n, cfg, "standby")
    assert spare.capex_meur.total == pytest.approx(0.5)
    assert spare.dispatch_gwh.total == pytest.approx(0.0)
    assert spare.lcoe_eur_per_mwh is None
    assert _asset(n, cfg, "generators", "spare")["lcoe_eur_per_mwh"] is None
    lcoe = overview_figures(n, cfg, None, _raw).lcoe_by_carrier
    assert lcoe["standby"] == (None, {})
    assert lcoe["diesel"][0] == pytest.approx(225.24, abs=0.01)


def test_commitment_costs_are_priced_as_the_objective_prices_them():
    """A process unit's start is not covered by the solve's weight, so it counts once; stand-by per hour on."""
    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0, process=True)
    n.links_t.start_up = pd.DataFrame({"unit": [0.0, 1.0]}, index=n.snapshots)
    n.links_t.status = pd.DataFrame({"unit": [0.0, 1.0]}, index=n.snapshots)
    n.links["stand_by_cost"] = 4.0
    w = n.snapshot_weightings["objective"]
    paid = U.commitment_cost_t(n, "Link", "unit") * w
    assert paid.tolist() == pytest.approx([0.0, 5.0 + 3 * 4.0])
    n.links_t.stand_by_cost = pd.DataFrame({"unit": [1.0, 2.0]}, index=n.snapshots)
    assert (U.commitment_cost_t(n, "Link", "unit") * w).sum() == pytest.approx(
        5.0 + 3 * 2.0
    )


def test_a_unit_that_is_not_committed_has_no_commitment_cost():
    n = _net([0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0)
    assert U.commitment_cost_t(n, "Generator", "g") is None  # not solved yet
    _solve(n)
    assert U.commitment_cost_t(n, "Generator", "g").tolist() == [0.0, 100.0]
    n.generators["committable"] = False
    assert U.commitment_cost_t(n, "Generator", "g") is None


def test_an_ammonia_loop_pays_its_start_and_hours_on():
    from tests.test_energy_hub_lcoa import VOM, _hb_network, _lcoa

    n = _hb_network(dispatch=(0.0, 5.0))
    # The prices of a relaxed solve: an integer one has none, and no cost per tonne.
    before = _lcoa(n, price_limit=None)["rows"][0]["vom_eur"]
    assert before == pytest.approx(VOM)
    n.links.loc["hb", ["committable", "start_up_cost", "stand_by_cost"]] = [
        True,
        30.0,
        4.0,
    ]
    on = pd.DataFrame({"hb": [0.0, 1.0]}, index=n.snapshots)
    n.links_t.status = on
    n.links_t.start_up = on
    assert _lcoa(n, price_limit=None)["rows"][0]["vom_eur"] == pytest.approx(
        VOM + 30.0 + 4.0
    )


def test_a_split_storage_pays_the_starts_of_its_links():
    from tests.test_economics_time_varying_marginal_cost import _split_storage_network

    n, discharge, store = _split_storage_network()
    w = n.snapshot_weightings["objective"]
    before = _carrier(n, SolverConfig(), "battery").gen_cost_meur.total * 1e6
    assert before == pytest.approx(discharge + store)
    n.links.loc["bat discharger", ["committable", "start_up_cost"]] = [True, 70.0]
    starts = pd.Series(0.0, index=n.snapshots)
    starts.iloc[5] = 1.0
    n.links_t.start_up = starts.to_frame("bat discharger")
    after = _carrier(n, SolverConfig(), "battery").gen_cost_meur.total * 1e6
    assert after - before == pytest.approx(70.0 * w.iloc[5])


def test_a_link_has_no_cost_per_mwh_in_a_period_without_output():
    from tests.test_lcoh_time_varying_vom import PERIODS, _econ_entry, _network

    n = _network(multi=True)
    n.links_t.p0.loc[PERIODS[0], "electrolyser"] = 0.0
    entry = _econ_entry(n, periods=PERIODS)
    assert set(entry.lcoh_eur_per_mwh.by_period) == {str(PERIODS[1])}


def test_a_plant_that_only_idles_still_has_a_row_in_the_overview():
    """Kept on without output and without a capital cost: 24 hours at 9 EUR, and no cost per MWh."""
    n, cfg = _gensets()
    n.generators.loc["spare", ["committable", "capital_cost"]] = [True, 0.0]
    n.generators.loc["spare", "stand_by_cost"] = 9.0
    n.generators_t.status["spare"] = 1.0
    spare = _carrier(n, cfg, "standby")
    assert spare.capex_meur.total == 0.0
    assert spare.gen_cost_meur.total * 1e6 == pytest.approx(24 * 9.0 * 365.0)
    assert overview_figures(n, cfg, None, _raw).lcoe_by_carrier["standby"] == (None, {})
