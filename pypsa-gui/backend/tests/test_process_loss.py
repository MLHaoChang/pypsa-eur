"""
`services.adequacy.process_loss` (grid-to-process ticket 08, design §5): an outage turned into tonnes, then EUR.

Hand-built "solved" networks (dispatch written in, no solve), so each rule is pinned on numbers that can be read
off. The ammonia template's acceptance check (a 12 h grid outage at full Haber-Bosch load) is at the end.
"""
from __future__ import annotations

import math
import pathlib
import re
import sys

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.process_loss import outage_loss
from services.solver.minimum_times import MinimumTime

H = 24
RATE_MWH = 34.44                      # the unit's output at full load, MWh_NH3 per hour
MWH_PER_T = 5.166


def _net(*, output=RATE_MWH, delivery=RATE_MWH, level=100.0, tier="process_critical", weight=1.0,
         value=800.0 / MWH_PER_T, e_min_pu=0.0, min_down=8):
    """One process unit hub → nh3 at a constant output, a tank at a constant level, a delivery Load and a
    shortfall Generator priced at `value` (EUR/MWh_NH3; None: no shortfall Generator)."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2035-01-01", periods=H, freq="h"))
    n.snapshot_weightings.loc[:, "stores"] = weight
    n.add("Bus", "hub", carrier="AC")
    n.add("Bus", "nh3", carrier="NH3", unit="MWh")
    n.buses["mwh_per_t"] = [float("nan"), MWH_PER_T]
    n.add("Link", "hb", bus0="hub", bus1="nh3", p_nom=10.0, efficiency=output / 8.5, min_down_time=min_down)
    n.links["eh_process"] = True
    n.links["criticality_tier"] = tier
    n.add("Store", "tank", bus="nh3", e_nom=1000.0, e_min_pu=e_min_pu)
    n.add("Load", "delivery", bus="nh3", p_set=delivery)
    n.generators["process_role"] = ""
    if value is not None:
        n.add("Generator", "short", bus="nh3", p_nom=100.0, marginal_cost=value)
        n.generators.loc["short", "process_role"] = "shortfall"
    n.links_t.p0["hb"] = pd.Series(8.5, index=n.snapshots)
    n.links_t.p1["hb"] = pd.Series(-output, index=n.snapshots)
    n.stores_t.e["tank"] = pd.Series(level, index=n.snapshots)
    n.loads_t.p["delivery"] = pd.Series(delivery, index=n.snapshots)
    return n


def _one(result, key):
    (row,) = result[key]
    return row


def test_a_process_critical_stop_loses_the_outage_plus_its_restart_less_the_tank():
    r = outage_loss(_net(), None, 5, 12.0)
    u, p = _one(r, "units"), _one(r, "products")
    rate_t = RATE_MWH / MWH_PER_T
    assert u["restart_snapshots"] == 8 and u["restart_h"] == 8.0
    assert u["gross_t"] == pytest.approx(20 * rate_t)
    # Delivery equals the output here, so undelivered = gross − the tank's usable level.
    assert p["undelivered_t"] == pytest.approx(20 * rate_t - 100.0 / MWH_PER_T)
    assert p["covered_t"] == pytest.approx(100.0 / MWH_PER_T)
    assert p["lost_eur"] == pytest.approx(p["undelivered_t"] * 800.0)
    assert p["value_eur_per_t"] == pytest.approx(800.0)


def test_undelivered_tonnes_follow_the_delivery_not_the_production_when_the_tank_fills():
    """The unit makes more than is delivered, so the plan fills the tank by the difference: what the offtake misses is
    the delivery in the window less the tank, not the production lost (gatekeeper)."""
    delivery = 0.75 * RATE_MWH
    n = _net(delivery=delivery)
    n.stores_t.e["tank"] = 100.0 + 0.25 * RATE_MWH * ((np.arange(H) - 4.0) % H)     # 100 when the outage starts at 5
    p = _one(outage_loss(n, None, 5, 12.0), "products")
    assert p["undelivered_t"] == pytest.approx((20 * delivery - 100.0) / MWH_PER_T)
    assert p["undelivered_t"] < 20 * RATE_MWH / MWH_PER_T - 100.0 / MWH_PER_T


def test_a_flexible_unit_loses_the_outage_only_and_a_deferrable_one_nothing():
    rate_t = RATE_MWH / MWH_PER_T
    flex = outage_loss(_net(tier="process_flexible", level=0.0), None, 5, 12.0)
    assert _one(flex, "units")["gross_t"] == pytest.approx(12 * rate_t)
    assert _one(flex, "products")["undelivered_t"] == pytest.approx(12 * rate_t)
    later = outage_loss(_net(tier="deferrable", level=0.0), None, 5, 12.0)
    assert _one(later, "units")["gross_t"] == 0.0 and later["products"] == []


def test_a_safety_unit_is_unserved_electricity_not_tonnes():
    r = outage_loss(_net(tier="safety"), None, 5, 12.0)
    u = _one(r, "units")
    assert u["unserved_mwh"] == pytest.approx(12 * 8.5)
    assert u["gross_t"] == 0.0 and r["products"] == []


def test_a_unit_without_a_tier_is_treated_as_process_critical_and_flagged():
    r = outage_loss(_net(tier=""), None, 5, 12.0)
    assert "tier_unset:hb" in r["flags"]
    assert _one(r, "units")["restart_snapshots"] == 8


def test_the_restart_is_converted_from_snapshots_to_elapsed_hours():
    """min_down_time counts snapshots: on 2-hour snapshots, 8 of them are 16 h, and 12 h is 6 snapshots."""
    r = outage_loss(_net(weight=2.0, level=0.0), None, 0, 12.0)
    u = _one(r, "units")
    assert r["outage_snapshots"] == 6
    assert (u["restart_snapshots"], u["restart_h"], u["down_h"]) == (8, 16.0, 28.0)


@pytest.mark.parametrize(
    ("hours", "words"),
    [(8761, "(8,761 h) is longer than 8,760 hours"), (10**9, "is longer than"), (float("inf"), "is longer than"),
     (float("nan"), "is not a number of hours")],
)
def test_a_minimum_down_time_of_more_than_a_year_has_no_figure(hours, words):
    n = _net()
    n.links["min_down_time"] = hours
    with pytest.raises(MinimumTime, match=re.escape(words)) as said:
        outage_loss(n, None, 0, 12)
    assert "“hb”" in str(said.value) and "Enter at most 8,760." in str(said.value)


def test_a_minimum_down_time_of_a_year_has_its_figure():
    unit = _one(outage_loss(_net(min_down=8760), None, 0, 12), "units")
    assert (unit["restart_snapshots"], unit["restart_h"]) == (8760, 8760.0)


def test_the_tank_counts_from_its_level_at_the_start_and_only_above_its_minimum():
    n = _net(e_min_pu=0.05)
    n.stores_t.e["tank"] = pd.Series(np.arange(H, dtype=float) * 10.0 + 100.0, index=n.snapshots)
    p = _one(outage_loss(n, None, 5, 12.0), "products")
    # e(t) is end-of-snapshot: the level when the outage starts at snapshot 5 is e(4) = 140, less 5 % of 1000.
    assert p["inventory_t"] == pytest.approx((140.0 - 50.0) / MWH_PER_T)
    # At the first snapshot it wraps to the period's last (the week repeats).
    p0 = _one(outage_loss(n, None, 0, 12.0), "products")
    assert p0["inventory_t"] == pytest.approx((100.0 + 23 * 10.0 - 50.0) / MWH_PER_T)


def test_covered_tonnes_never_exceed_what_was_lost():
    p = _one(outage_loss(_net(tier="process_flexible", level=5000.0), None, 5, 2.0), "products")
    assert p["covered_t"] == pytest.approx(2 * RATE_MWH / MWH_PER_T)
    assert p["undelivered_t"] == 0.0 and p["lost_eur"] == 0.0


def test_without_a_lost_production_value_the_eur_is_unavailable_and_flagged():
    p = _one(outage_loss(_net(value=None), None, 5, 12.0), "products")
    assert p["undelivered_t"] > 0
    assert p["lost_eur"] is None and p["flag"] == "lost_production_value_missing"


def test_a_product_without_a_tonne_factor_has_every_field_and_no_figure():
    n = _net()
    whole = _one(outage_loss(n, None, 5, 12.0), "products")
    n.buses.loc["nh3", "mwh_per_t"] = float("nan")
    p = _one(outage_loss(n, None, 5, 12.0), "products")
    known = {"product": "nh3", "window_h": 20.0, "flag": "tonne_factor_missing"}
    assert p == {**dict.fromkeys(whole), **known}


def test_a_product_without_a_tonne_factor_has_every_yearly_field_and_no_figure():
    n = _supplied(_net())

    def row():
        return _one(expected_outage_loss(n, "imp", 12.0, 0.001)["by_period"]["_"], "products")

    whole = row()
    n.buses.loc["nh3", "mwh_per_t"] = float("nan")
    assert row() == {**dict.fromkeys(whole), "product": "nh3", "flag": "tonne_factor_missing"}


def test_a_shortfall_generator_without_a_price_leaves_the_one_that_has_one():
    n = _net()
    n.add("Generator", "a_free", bus="nh3", p_nom=100.0, marginal_cost=0.0)
    n.generators.loc["a_free", "process_role"] = "shortfall"
    n.generators = n.generators.loc[["a_free", "short"]]       # read first
    p = _one(outage_loss(n, None, 5, 12.0), "products")
    assert p["value_eur_per_t"] == pytest.approx(800.0) and p["flag"] is None


def test_units_on_one_tank_are_capped_together():
    n = _net(level=200.0, delivery=2 * RATE_MWH)
    n.add("Link", "hb2", bus0="hub", bus1="nh3", p_nom=10.0, efficiency=RATE_MWH / 8.5, min_down_time=8)
    n.links.loc["hb2", ["eh_process", "criticality_tier"]] = [True, "process_critical"]
    n.links_t.p0["hb2"] = 8.5
    n.links_t.p1["hb2"] = -RATE_MWH
    r = outage_loss(n, None, 5, 12.0)
    (p,) = r["products"]
    assert p["undelivered_t"] == pytest.approx((2 * 20 * RATE_MWH - 200.0) / MWH_PER_T)
    # Only one stops: the other keeps running and its output still reaches the delivery.
    one = _one(outage_loss(n, None, 5, 12.0, units=["hb"]), "products")
    assert one["gross_t"] == pytest.approx(20 * RATE_MWH / MWH_PER_T)
    assert one["undelivered_t"] == pytest.approx((20 * RATE_MWH - 200.0) / MWH_PER_T)


# ── the A template (acceptance, ticket 08) ─────────────────────────────────


@pytest.mark.live_solve
def test_a_12_hour_grid_outage_at_full_haber_bosch_load_in_the_ammonia_template(reset_backend):
    """Lost NH3 = (outage + restart) × rate, less what the NH3 tank covers: the undelivered tonnes the
    shortfall prices, from the solved delivery and the Haber-Bosch rate."""
    tpl = pathlib.Path(__file__).resolve().parents[1] / "project_templates"
    sys.path.insert(0, str(tpl))
    import eh_ammonia as A  # noqa: PLC0415
    import eh_templates as T  # noqa: PLC0415

    from services.adequacy.energization import apply_energization

    n = T.BUILDERS["eh_ammonia_staged"]()
    n.snapshots.name = "snapshot"
    apply_energization(n)
    status, cond = n.optimize(solver_name="highs", multi_investment_periods=True,
                              linearized_unit_commitment=True)
    assert (status, cond) == ("ok", "optimal")
    sns = n.snapshots[n.snapshots.get_level_values(0) == 2035]
    p0 = n.links_t.p0["haber_bosch"].loc[2035].to_numpy()
    full = np.isclose(p0, n.links.at["haber_bosch", "p_nom"], rtol=1e-6)
    # A start with the loop at full load for the whole 20-snapshot window.
    start = next(i for i in range(len(sns)) if all(full[(i + k) % len(sns)] for k in range(20)))
    r = outage_loss(n, 2035, start, 12.0, units=["haber_bosch"])
    u, p = _one(r, "units"), _one(r, "products")
    rate_t = A.HB_TPD / 24.0
    assert u["rate_t_h"] == pytest.approx(rate_t, rel=1e-6)
    assert (u["restart_snapshots"], u["restart_h"]) == (A.HB_MIN_DOWN_H, float(A.HB_MIN_DOWN_H))
    assert u["gross_t"] == pytest.approx((12 + A.HB_MIN_DOWN_H) * rate_t, rel=1e-6)
    window = [(start + k) % len(sns) for k in range(20)]
    delivered_t = float(n.loads_t.p["nh3_delivery"].loc[2035].to_numpy()[window].sum()) / A.MWH_PER_T
    level_t = float(n.stores_t.e["nh3_tank"].loc[2035].to_numpy()[(start - 1) % len(sns)]) / A.MWH_PER_T
    assert p["undelivered_t"] == pytest.approx(max(0.0, delivered_t - level_t), rel=1e-9, abs=1e-9)
    assert p["lost_eur"] == pytest.approx(p["undelivered_t"] * A.LOST_EUR_PER_T, rel=1e-9, abs=1e-6)


# ── the failure-mode sweep's link outages (ticket 08b) ─────────────────────

from services.adequacy.process_loss import (  # noqa: E402
    expected_outage_loss,
    lost_production_summary,
    units_cut_off,
)


def _supplied(n, *, local=False):
    """`_net`'s unit fed through an import Link from a grid Generator; `local` adds a battery on the unit's bus."""
    n.add("Bus", "grid")
    n.add("Generator", "supply", bus="grid", p_nom=100.0)
    n.add("Link", "imp", bus0="grid", bus1="hub", p_nom=100.0)
    n.links.loc["imp", ["eh_process", "criticality_tier"]] = [False, ""]
    if local:
        n.add("StorageUnit", "bess", bus="hub", p_nom=10.0)
    return n


def test_an_import_outage_cuts_off_the_units_with_no_other_source():
    assert units_cut_off(_supplied(_net()), "imp") == ["hb"]
    assert units_cut_off(_supplied(_net(), local=True), "imp") == []      # a path is not a capacity: stated
    assert units_cut_off(_supplied(_net()), "elsewhere") == []


def test_a_process_units_own_outage_stops_that_unit_however_well_its_bus_is_supplied():
    assert units_cut_off(_supplied(_net(), local=True), "hb") == ["hb"]


def _two_step(n, *, tank=False):
    """`n`'s unit also takes N2 (efficiency2 < 0) from an air separation unit, itself a process unit on the hub."""
    n.add("Bus", "n2", carrier="N2")
    n.add("Link", "asu", bus0="hub", bus1="n2", p_nom=1.0)
    n.links.loc["asu", ["eh_process", "criticality_tier"]] = [True, "process_critical"]
    n.links.loc["hb", ["bus2", "efficiency2"]] = ["n2", -0.1]
    if tank:
        n.add("Store", "n2_tank", bus="n2", e_nom=10.0)
    return n


def test_a_unit_that_stops_starves_the_unit_its_product_feeds():
    """A feedstock with no producer left stops its consumer, to a fixed point; its tank is not credited, flagged."""
    from services.adequacy.process_loss import FEEDSTOCK_INVENTORY_NOT_CREDITED, _cut_off

    n = _two_step(_supplied(_net(), local=True))
    assert units_cut_off(n, "asu") == ["hb", "asu"]
    assert units_cut_off(n, "imp") == []
    assert _cut_off(n, "asu")[1] == []
    assert _cut_off(_two_step(_supplied(_net(), local=True), tank=True), "asu") == (
        ["hb", "asu"], [FEEDSTOCK_INVENTORY_NOT_CREDITED])


def test_an_electrolyser_outage_stops_the_haber_bosch_it_feeds():
    """The staged ammonia template in its first period: the fixed electrolyser is Haber-Bosch's only H2 source
    (the 2027 build is extendable and unbuilt), so its outage stops the loop; a built H2 tank is not credited."""
    tpl = pathlib.Path(__file__).resolve().parents[1] / "project_templates"
    sys.path.insert(0, str(tpl))
    import eh_templates as T  # noqa: PLC0415

    from services.adequacy.process_loss import FEEDSTOCK_INVENTORY_NOT_CREDITED, _cut_off

    n = T.BUILDERS["eh_ammonia_staged"]()
    first = int(n.investment_periods[0])
    assert _cut_off(n, "electrolyser", first) == (["haber_bosch"], [])      # the H2 tank is not built yet
    n.stores.loc["h2_storage", "e_nom_opt"] = 100.0
    assert _cut_off(n, "electrolyser", first) == (["haber_bosch"], [FEEDSTOCK_INVENTORY_NOT_CREDITED])
    assert units_cut_off(n, "grid_import", first) == []         # wind, solar and the battery stay on the hub
    n.links.loc["electrolyser_new_2027", "p_nom_opt"] = 10.0    # once a second electrolyser is built: supplied
    assert units_cut_off(n, "electrolyser", first) == []


def test_reachability_reads_each_periods_own_components():
    """A second feeder built after the first period: the import outage cuts the unit off in the first period only."""
    n = pypsa.Network()
    idx = pd.MultiIndex.from_product([[2030, 2035], range(2)], names=["period", "timestep"])
    n.set_snapshots(idx)
    n.investment_periods = [2030, 2035]
    for b in ("grid", "hub"):
        n.add("Bus", b, carrier="AC")
    n.add("Bus", "nh3", carrier="NH3", unit="MWh")
    n.add("Generator", "supply", bus="grid", p_nom=100.0)
    n.add("Link", "imp", bus0="grid", bus1="hub", p_nom=100.0)
    n.add("Link", "feeder2", bus0="grid", bus1="hub", p_nom=100.0, build_year=2035, lifetime=30)
    n.add("Link", "hb", bus0="hub", bus1="nh3", p_nom=10.0)
    n.links["eh_process"] = n.links.index == "hb"
    assert units_cut_off(n, "imp", 2030) == ["hb"]
    assert units_cut_off(n, "imp", 2035) == []


def _period_net(year, **kw):
    """`_net` as one investment period `year` (a MultiIndex), the dispatch carried over."""
    n = _net(**kw)
    p1, p0, e, lp = (n.links_t.p1.copy(), n.links_t.p0.copy(), n.stores_t.e.copy(), n.loads_t.p.copy())
    idx = pd.MultiIndex.from_arrays([[year] * H, n.snapshots], names=["period", "timestep"])
    n.set_snapshots(idx)
    n.investment_periods = [year]
    for frame, src in ((n.links_t.p1, p1), (n.links_t.p0, p0), (n.stores_t.e, e), (n.loads_t.p, lp)):
        for c in src.columns:
            frame[c] = src[c].to_numpy()
    return n


def test_the_expected_loss_is_the_mean_event_times_the_occurrence_on_the_years_own_hours():
    """Constant dispatch: every start gives the same event, so the mean is that event; occurrence = the year's
    hours × q / MTTR (8784 in a leap year, never a literal 8760)."""
    n = _supplied(_period_net(2028))
    out = expected_outage_loss(n, "imp", 12.0, 0.001)
    assert out["stopped_units"] == ["hb"]
    (row,) = out["by_period"]["2028"]["products"]
    event = outage_loss(n, 2028, 5, 12.0, units=["hb"])["products"][0]["undelivered_t"]
    occ = 8784.0 * 0.001 / 12.0
    assert out["by_period"]["2028"]["occurrence_per_year"] == pytest.approx(occ)
    assert row["undelivered_t_per_event"] == pytest.approx(event)
    assert row["lost_t_per_year"] == pytest.approx(occ * event)
    assert row["lost_eur_per_year"] == pytest.approx(occ * event * 800.0)
    assert "supplied" not in out["source_set"] and "StorageUnits" in out["source_set"]


def test_an_outage_longer_than_the_period_runs_on_into_the_next_one():
    """100 h on a period of 24 h: the week repeats, so every hour of it counts (E4-16; it was cut to one cycle)."""
    n = _supplied(_period_net(2027))
    p = expected_outage_loss(n, "imp", 100.0, 0.001)["by_period"]["2027"]
    assert p["outage_hours"] == 100.0 and p["flags"] == []
    (row,) = p["products"]
    occ = 8760.0 * 0.001 / 100.0
    fixed = (108 * RATE_MWH - 100.0) / MWH_PER_T                                  # 100 h, then the 8 h restart
    assert row["lost_t_per_year_at_mean_length"] == pytest.approx(occ * fixed)
    assert row["gross_t_per_year"] == pytest.approx(occ * 108 * RATE_MWH / MWH_PER_T)


# ── the spread of the outage's length over the tank (E4-16) ────────────────


def _units_net(units, *, tank, deliver=5.0, buy_in=False):
    """`units` = {name: its restart in hours}, each making 5 t/h (a product counted in tonnes) behind the import, with
    a level tank of `tank` tonnes."""
    n = _supplied(_net(output=5.0, delivery=deliver, level=tank))
    n.buses.loc["nh3", ["unit", "mwh_per_t"]] = ["t", float("nan")]
    n.links.loc["hb", ["criticality_tier", "min_down_time"]] = ["process_critical", units.pop("hb")]
    for u, restart in units.items():
        n.add("Link", u, bus0="hub", bus1="nh3", p_nom=10.0, min_down_time=restart)
        n.links.loc[u, ["eh_process", "criticality_tier"]] = [True, "process_critical"]
        n.links_t.p1[u] = -5.0
    if buy_in:
        n.add("Generator", "bought", bus="nh3", p_nom=5.0)
        n.generators.loc["bought", "process_role"] = "buy_in"
        n.generators_t.p["bought"] = 5.0
    return n


def _event(n, mttr=24.0):
    out = expected_outage_loss(n, "imp", mttr, 0.01)
    (row,) = out["by_period"]["_"]["products"]
    occ = out["by_period"]["_"]["occurrence_per_year"]
    return row["undelivered_t_per_event"], row["lost_t_per_year_at_mean_length"] / occ, row["gross_t_per_year"] / occ


@pytest.mark.parametrize("restart, spread, fixed", [
    (0, 120.0 * np.exp(-1.0), 0.0),        # 5 t/h x 24 h x exp(-24 / 24): 44.1 t
    (6, 120.0 * np.exp(-0.75), 30.0),      # empty after 24 h, so 18 h of outage and the 6 h restart: 56.7 t
])
def test_a_tank_of_one_mean_repair_time_does_not_cover_every_outage(restart, spread, fixed):
    """GK: one unit of 5 t/h, a tank of 120 t, repair time 24 h. The average outage just empties the tank, the longer
    ones lose what comes after."""
    lost, at_mean, gross = _event(_units_net({"hb": restart}, tank=120.0))
    assert lost == pytest.approx(spread, rel=1e-5)
    assert at_mean == pytest.approx(fixed, abs=1e-9)
    assert gross == pytest.approx(5.0 * (24.0 + restart))


@pytest.mark.parametrize("second, lost", [(12, 240.0), (0, None)])
def test_units_that_come_back_at_different_times_share_the_tank_until_the_last(second, lost):
    """GK: two units of 5 t/h, a tank of 60 t. With one back after the repair and one 12 h later, 24 h x 10 t/h + 12 h
    x 5 t/h less the tank is 240 t. It is the same on average: 12 h at 5 t/h empty the tank after the shortest
    outage too."""
    lost_, at_mean, gross = _event(_units_net({"hb": 0, "hb2": second}, tank=60.0, deliver=10.0))
    if lost is not None:
        assert (lost_, at_mean, gross) == (pytest.approx(lost), pytest.approx(lost), pytest.approx(300.0))
    else:                                  # both back at the repair: the tank covers the first 6 h
        assert lost_ == pytest.approx(240.0 * np.exp(-6.0 / 24.0), rel=1e-5)
        assert at_mean == pytest.approx(180.0)


def test_two_units_that_both_restart_lose_the_restart_of_both():
    assert _event(_units_net({"hb": 12, "hb2": 12}, tank=60.0, deliver=10.0))[0] == pytest.approx(300.0)


def test_what_is_bought_in_still_arrives():
    """A buy-in on the product delivers 5 of the 10 t/h: the outage loses the unit's own 5 t/h, not the whole."""
    lost, at_mean, _ = _event(_units_net({"hb": 0}, tank=0.0, deliver=10.0, buy_in=True))
    assert (lost, at_mean) == (pytest.approx(120.0), pytest.approx(120.0))


def _step_by_step(output, restart, level, w, start, hours, dt=0.01):
    """The tank's lag in small steps, written out without the code's own formula."""
    T, hour, k, down = len(w), 0.0, 0, []
    ends = 0.0
    while ends < hours - 1e-9:
        ends += w[(start + k) % T]
        k += 1
    for r in restart:
        down.append(hours + sum(w[(start + k + i) % T] for i in range(r)))
    lag = lost = 0.0
    at, before = 0, level[(start - 1) % T]
    while hour < max(down) - 1e-9:
        width, after = w[(start + at) % T], level[(start + at) % T]
        for i in range(round(width / dt)):
            now = hour + (i + 0.5) * dt
            lag += sum(o[(start + at) % T] * dt for o, d in zip(output, down) if now < d)
            planned = before + (after - before) * (i + 1) * dt / width
            if lag > planned and now < max(down):
                lost, lag = lost + lag - planned, planned
        hour, before, at = hour + width, after, at + 1
    return lost


def test_the_loss_follows_the_tank_step_by_step_on_an_uneven_plan():
    from services.adequacy.process_loss import _Lag

    rng = np.random.default_rng(4)
    w = rng.choice([1.0, 2.0, 3.0], 10)
    output, level = rng.uniform(0.0, 5.0, (2, 10)), rng.uniform(0.0, 40.0, 10)
    lag = _Lag(output, [0, 3], level, w)
    cases = [(s, h) for s in (0, 4, 9) for h in (0.5, 7.0, 26.0, 70.0)]
    got = [lag.of(s, h)[0] for s, h in cases]
    assert got == pytest.approx([_step_by_step(output, [0, 3], level, w, s, h) for s, h in cases], abs=0.06)
    assert min(got) < 10.0 < 100.0 < max(got)
    # The mean over the lengths, against the lengths themselves at 4,000 even shares of the chance.
    lengths = -30.0 * np.log1p(-(np.arange(4000) + 0.5) / 4000)
    for s in (0, 4):
        assert lag.mean(s, 30.0)[0] == pytest.approx(np.mean([lag.of(s, h)[0] for h in lengths]), rel=2e-3)


def test_a_long_repair_beyond_every_cycle_looked_at_is_counted_to_its_end():
    """Repair 500 h on a day that repeats, a tank of 24 h: 5 t/h x 500 h x exp(-24 / 500)."""
    lost = _event(_units_net({"hb": 0}, tank=120.0), mttr=500.0)[0]
    assert lost == pytest.approx(2500.0 * np.exp(-24.0 / 500.0), rel=1e-5)


def test_a_very_short_repair_works():
    assert _event(_units_net({"hb": 0}, tank=0.0), mttr=0.02)[0] == pytest.approx(0.1, rel=1e-5)


def _chain_net(h2_load=0.0, h2_tank=0.0, restart=0):
    """The ammonia unit makes 10 t/h from 10 t/h of H2 that an electrolyser behind the same import makes, which also
    delivers `h2_load` t/h of H2."""
    n = _units_net({"hb": restart}, tank=0.0, deliver=10.0)
    n.links_t.p1["hb"] = -10.0
    n.add("Bus", "h2", carrier="H2", unit="t")
    n.add("Link", "ely", bus0="hub", bus1="h2", p_nom=10.0)
    n.links.loc["ely", ["eh_process", "criticality_tier"]] = [True, "process_flexible"]
    n.links.loc["hb", ["bus2", "efficiency2"]] = ["h2", -1.0]
    n.links_t.p1["ely"] = -(10.0 + h2_load)
    n.links_t["p2"] = pd.DataFrame({"hb": 10.0}, index=n.snapshots)
    n.add("Load", "h2_sold", bus="h2", p_set=h2_load)
    n.loads_t.p["h2_sold"] = h2_load
    n.add("Store", "h2_tank", bus="h2", e_nom=1000.0)
    n.stores_t.e["h2_tank"] = h2_tank
    return n


def _chain(**kw):
    n = _chain_net(**kw)
    out = expected_outage_loss(n, "imp", 24.0, 0.01)["by_period"]["_"]
    return {p["product"]: p["undelivered_t_per_event"] for p in out["products"]}


def test_a_product_that_feeds_the_next_unit_is_not_counted_twice():
    """All the H2 goes into the ammonia unit, which stops too: only the ammonia is missed, 24 h x 10 t/h."""
    assert _chain() == {"h2": 0.0, "nh3": pytest.approx(240.0)}
    assert _chain(restart=8) == {"h2": 0.0, "nh3": pytest.approx(320.0)}


def test_only_what_the_loads_miss_of_a_product_in_between_counts():
    """2 t/h of the H2 are sold: 48 t, and a tank of 48 t (24 h of it) leaves 48 x exp(-1)."""
    assert _chain(h2_load=2.0)["h2"] == pytest.approx(48.0)
    assert _chain(h2_load=2.0, h2_tank=48.0)["h2"] == pytest.approx(48.0 * np.exp(-1.0), rel=1e-5)


@pytest.mark.parametrize("mttr", [5.0, 60.0])
def test_the_loads_demand_caps_the_loss_however_long_the_outage(mttr):
    """A unit that makes 5 t/h of which the loads take 1 t/h (the rest leaves on another way): 1 t/h is missed."""
    lost, at_mean, gross = _event(_units_net({"hb": 0}, tank=0.0, deliver=1.0), mttr=mttr)
    assert (lost, at_mean, gross) == (pytest.approx(mttr), pytest.approx(mttr), pytest.approx(5 * mttr))


def test_the_loads_demand_caps_a_loss_that_only_a_long_outage_reaches():
    """5 t/h made, 4.5 t/h wanted, a tank of 120 t: nothing for 24 h, then 5 t/h, and from hour 240 on 4.5 t/h."""
    lost = _event(_units_net({"hb": 0}, tank=120.0, deliver=4.5), mttr=500.0)[0]
    late = np.exp(-240.0 / 500.0)
    assert lost == pytest.approx(
        500.0 * (5.0 * (np.exp(-24.0 / 500.0) - late) + 4.5 * late), rel=1e-5
    )


def test_a_unit_that_is_in_no_dispatch_table_draws_nothing():
    """`p2` can lack a Link, or be missing, on a network that was read from a file."""
    from services.adequacy.process_loss import _drawn

    n = _units_net({"hb": 0}, tank=0.0)
    n.links.loc["hb", ["bus2", "efficiency2"]] = ["nh3", -1.0]
    n.links["busbar"] = "nh3"
    assert not _drawn(n, "hb", "nh3", n.snapshots).any()
    n.links_t["p2"] = pd.DataFrame(index=n.snapshots)
    assert not _drawn(n, "hb", "nh3", n.snapshots).any()
    del n.links_t["p2"]
    assert not _drawn(n, "hb", "nh3", n.snapshots).any()


def test_each_product_has_its_own_value_and_a_flag_is_given_once():
    n = _chain_net(h2_load=2.0)
    n.add("Generator", "short_h2", bus="h2", p_nom=100.0, marginal_cost=50.0)
    n.generators.loc["short_h2", "process_role"] = "shortfall"
    n.stores.loc[["tank", "h2_tank"], "standing_loss"] = 0.01
    n.stores_t.e.loc[n.snapshots[0], ["tank", "h2_tank"]] = 50.0       # both tanks end lower than they start
    out = expected_outage_loss(n, "imp", 24.0, 0.01)["by_period"]["_"]
    value = {p["product"]: p["lost_eur_per_year"] / p["lost_t_per_year"] for p in out["products"]}
    assert value["h2"] == pytest.approx(50.0) and value["nh3"] == pytest.approx(
        n.generators.at["short", "marginal_cost"]  # EUR per tonne: the bus counts tonnes
    )
    assert sorted(out["flags"]) == sorted(set(out["flags"])) and len(out["flags"]) == 3


@pytest.mark.parametrize("step", [0.5, 1.0, 3.0])
def test_a_tank_of_more_than_two_periods_at_any_step(step):
    """5 t/h and a tank of 2.3 modelled periods, the repair time as long: 5 x that time x exp(-1)."""
    long = 2.3 * H * step
    n = _units_net({"hb": 0}, tank=5.0 * long)
    n.snapshot_weightings["stores"] = step
    assert _event(n, mttr=long)[0] == pytest.approx(5.0 * long * np.exp(-1.0), rel=1e-5)


@pytest.mark.parametrize("step", [0.5, 3.0])
def test_a_tank_of_many_periods_and_the_demands_cap_hold_at_any_step(step):
    """The two tests above that need several periods, with steps of half an hour and of three."""
    long = 4.3 * H * step
    n = _units_net({"hb": 0}, tank=5.0 * long)
    n.snapshot_weightings["stores"] = step
    assert _event(n, mttr=long)[0] == pytest.approx(5.0 * long * np.exp(-1.0), rel=1e-5)
    # 0.8 t/h made and 0.72 wanted, a tank of 24 h: from hour 240 on the demand caps it.
    n = _units_net({"hb": 0}, tank=19.2, deliver=0.72)
    n.links_t.p1["hb"] = -0.8
    n.snapshot_weightings["stores"] = step
    late = np.exp(-240.0 / 500.0)
    assert _event(n, mttr=500.0)[0] == pytest.approx(
        500.0 * (0.8 * (np.exp(-24.0 / 500.0) - late) + 0.72 * late), rel=1e-5
    )


def test_steps_of_different_lengths_give_what_the_same_hours_one_by_one_give():
    from services.adequacy.process_loss import _Lag

    rng = np.random.default_rng(7)
    w = np.array([3, 1, 2, 6, 1, 4, 3, 4])
    output, taken = rng.uniform(1.0, 5.0, (2, 8)), rng.uniform(0.0, 0.8, (2, 8))
    level, demand = rng.uniform(0.0, 30.0, 8), rng.uniform(2.0, 6.0, 8)
    ends = np.cumsum(w)
    hourly = np.interp(np.arange(1, ends[-1] + 1), [0, *ends], [level[-1], *level])

    def each(x):
        return np.repeat(x, w, axis=-1)

    steps = _Lag(output, [0, 0], level, w, taken, demand)
    hours = _Lag(each(output), [0, 0], hourly, np.ones(ends[-1]), each(taken), each(demand))
    for k, first in enumerate(ends - w):
        for mttr in (4.0, 60.0):
            assert steps.mean(k, mttr) == pytest.approx(hours.mean(first, mttr), rel=1e-3, abs=1e-3)
        assert steps.of(k, 31.0) == pytest.approx(hours.of(first, 31.0))


def test_a_snapshot_without_weight_adds_nothing():
    n = _units_net({"hb": 0}, tank=120.0)
    n.snapshot_weightings.loc[n.snapshots[7], "stores"] = 0.0
    assert _event(n)[0] == pytest.approx(120.0 * np.exp(-1.0), rel=1e-5)


def test_a_tank_that_does_not_end_where_it_starts_is_named():
    from services.adequacy.process_loss import TANK_LOSES, TANK_NOT_REPEATING

    n = _units_net({"hb": 0}, tank=120.0)
    def flags():
        return expected_outage_loss(n, "imp", 24.0, 0.01)["by_period"]["_"]["flags"]

    assert flags() == []
    # Filled from 0 to 120 t in the first hour, and 120 t at the end.
    n.stores_t.p["tank"] = [-120.0] + [0.0] * (H - 1)
    assert flags() == [TANK_NOT_REPEATING]
    # 0.1 t of 120 t, below a thousandth of the level: the solver's own rounding.
    n.stores_t.p["tank"] = [-0.1] + [0.0] * (H - 1)
    assert flags() == []
    # In steps of three hours the same 0.1 t/h are 0.3 t, above that thousandth.
    n.snapshot_weightings["stores"] = 3.0
    n.stores_t.p["tank"] = [-0.1] + [0.0] * (H - 1)
    assert flags() == [TANK_NOT_REPEATING]
    n.snapshot_weightings["stores"] = 1.0
    # 1 % an hour is lost and made up for: it starts from 120 t as well.
    n.stores.loc["tank", "standing_loss"] = 0.01
    n.stores_t.p["tank"] = -1.2
    assert flags() == [TANK_LOSES]          # what it loses less once it is lower is not credited


def test_a_link_the_solver_left_a_trace_of_is_no_path():
    """The sweep's frozen solve may put 1e-6 MW on a link that was never built: not a second supply."""
    n = _supplied(_net())
    n.add("Link", "imp2", bus0="grid", bus1="hub", p_nom_extendable=True)
    n.links.loc["imp2", ["eh_process", "criticality_tier", "p_nom_opt"]] = [False, "", 1e-6]
    assert units_cut_off(n, "imp") == ["hb"]
    n.links.loc["imp2", "p_nom_opt"] = 1.0
    assert units_cut_off(n, "imp") == []


def test_no_unit_cut_off_gives_no_period_rows():
    out = expected_outage_loss(_supplied(_net(), local=True), "imp", 12.0, 0.001)
    assert out["stopped_units"] == [] and out["by_period"] == {}


def test_a_solves_own_lost_production_per_product():
    n = _net()
    n.generators_t.p["short"] = pd.Series(2.0, index=n.snapshots)
    (row,) = lost_production_summary(n)
    assert row["lost_t"] == pytest.approx(2.0 * H / MWH_PER_T)
    assert row["lost_eur"] == pytest.approx(2.0 * H * 800.0 / MWH_PER_T)
    assert lost_production_summary(_net(value=None)) == []     # no shortfall, no bus value: nothing to report


@pytest.mark.live_solve
@pytest.mark.parametrize("order", [("1", "2"), ("2", "1")])
def test_the_sweeps_lost_production_reads_the_base_dispatch_whatever_the_order(reset_backend, order):
    """E4-16: two units of 2.5 t/h, each behind its own transformer (out 1 % of the time), delivery 5 t/h. Either
    transformer loses its own unit: 0.01 x 8760 h x 2.5 t/h = 219 t/yr at 800 EUR/t. The app sweeps a private copy
    (`restore_base=False`), so after the sweep the network holds the last outage's dispatch."""
    import threading

    from services.adequacy.sweep import run_class_b_sweep
    from services.solver_service import SolverConfig

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2035-01-01", periods=H, freq="h"))
    n.add("Bus", "grid", carrier="AC")
    n.add("Bus", "nh3", carrier="NH3", unit="MWh")
    n.add("Generator", "supply", bus="grid", p_nom=100.0, marginal_cost=50.0)
    for k in order:
        n.add("Bus", "hub" + k, carrier="AC")
        n.add("Link", "xfmr" + k, bus0="grid", bus1="hub" + k, p_nom=20.0)
    for k in order:
        n.add("Link", "unit" + k, bus0="hub" + k, bus1="nh3", p_nom=5.0, efficiency=2.5)
    feeds = n.links.index.str.startswith("xfmr")
    n.links["outage_rate_value"] = np.where(feeds, 0.01, np.nan)
    n.links["mttr_hours"] = np.where(feeds, 24.0, np.nan)
    n.links["eh_process"] = ~feeds
    n.links["criticality_tier"] = np.where(feeds, "", "process_flexible")
    n.buses["mwh_per_t"] = [5.0 if b == "nh3" else float("nan") for b in n.buses.index]
    n.add("Load", "delivery", bus="nh3", p_set=25.0)
    n.add("Generator", "short", bus="nh3", p_nom=1000.0, marginal_cost=160.0)
    n.generators["process_role"] = ["", "shortfall"]
    rows, restore = run_class_b_sweep(n, threading.Lock(), SolverConfig(voll=3000.0), restore_base=False)
    assert restore["base_restored"] is None
    got = {r["meta"]["name"]: r["process_loss"]["by_period"]["_"]["products"][0] for r in rows}
    assert set(got) == {"xfmr1", "xfmr2"}
    for row in got.values():
        assert row["lost_t_per_year"] == pytest.approx(219.0, rel=1e-6)
        assert row["lost_eur_per_year"] == pytest.approx(219.0 * 800.0, rel=1e-6)


def test_a_restart_time_that_cannot_be_used_is_named_on_the_sweep_row():
    from services.adequacy.sweep import _process_losses

    n = _supplied(_net())
    outages = [{"id": "imp", "meta": {"name": "imp", "mttr_hours": 12.0, "q": 0.001}}]
    got = _process_losses(n, outages)["imp"]
    assert got["status"] == "ok" and got["stopped_units"] == ["hb"]
    n.links["min_down_time"] = 8761
    got = _process_losses(n, outages)["imp"]
    assert got["status"] == "not_established" and "Enter at most 8,760." in got["reason"]


@pytest.mark.live_solve
def test_the_class_b_sweep_reports_the_lost_production_of_an_import_outage(reset_backend):
    """A site whose only supply is its import Link (FOR 0.001, MTTR 12 h): the sweep's row for that outage carries
    the unit it cuts off and its lost NH3 per year at the lost-production value, beside the electrical figures."""
    import threading

    from services.adequacy.sweep import run_class_b_sweep
    from services.solver_service import SolverConfig

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2035-01-01", periods=H, freq="h"))
    for b in ("grid", "hub"):
        n.add("Bus", b, carrier="AC")
    n.add("Bus", "nh3", carrier="NH3", unit="MWh")
    n.buses["mwh_per_t"] = [float("nan"), float("nan"), MWH_PER_T]
    n.add("Generator", "supply", bus="grid", p_nom=100.0, marginal_cost=50.0)
    n.add("Link", "imp", bus0="grid", bus1="hub", p_nom=100.0)
    n.links["outage_rate_value"] = float("nan")
    n.links["mttr_hours"] = float("nan")
    n.links.loc["imp", ["outage_rate_value", "mttr_hours"]] = [0.001, 12.0]
    n.add("Link", "hb", bus0="hub", bus1="nh3", p_nom=10.0, efficiency=RATE_MWH / 8.5, min_down_time=8)
    n.links["eh_process"] = n.links.index == "hb"
    n.links["criticality_tier"] = ["", "process_critical"]
    n.add("Load", "delivery", bus="nh3", p_set=0.5 * RATE_MWH)
    n.add("Generator", "short", bus="nh3", p_nom=100.0, marginal_cost=800.0 / MWH_PER_T)
    n.generators["process_role"] = ["", "shortfall"]
    rows, restore = run_class_b_sweep(n, threading.Lock(), SolverConfig(voll=1000.0))
    (row,) = [r for r in rows if r["meta"]["name"] == "imp"]
    pl = row["process_loss"]
    assert pl["status"] == "ok" and pl["stopped_units"] == ["hb"]
    (prod,) = pl["by_period"]["_"]["products"]
    occ = 8760.0 * 0.001 / 12.0
    # No tank: the 12 h outage plus the 8 h restart leaves 20 h of the delivery undelivered, whatever the start.
    assert prod["undelivered_t_per_event"] == pytest.approx(20 * 0.5 * RATE_MWH / MWH_PER_T, rel=1e-6)
    assert prod["lost_eur_per_year"] == pytest.approx(occ * prod["undelivered_t_per_event"] * 800.0, rel=1e-6)


@pytest.mark.live_solve
def test_the_dtc_stress_row_carries_its_own_re_solves_lost_production(reset_backend):
    """Islanding a site whose process unit needs more than the local generator gives: the stress re-solve curtails
    the unit, and the row reports that solve's own lost tonnes and EUR (never a feed-forward on top)."""
    import queue
    import threading

    from models.energy_hub import DtcConfig
    from services.adequacy import dtc as D
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2035-01-01", periods=4, freq="h"))
    for b in ("grid", "hub"):
        n.add("Bus", b, carrier="AC")
    n.add("Bus", "nh3", carrier="NH3", unit="MWh")
    n.buses["mwh_per_t"] = [float("nan"), float("nan"), MWH_PER_T]
    n.buses["eh_poc"] = n.buses.index == "grid"
    n.buses["eh_critical"] = False
    n.add("Generator", "remote", bus="grid", p_nom=100.0, marginal_cost=10.0)
    n.add("Generator", "local", bus="hub", p_nom=4.0, marginal_cost=20.0)
    n.add("Link", "import_poc", bus0="grid", bus1="hub", p_nom=100.0)
    n.add("Link", "hb", bus0="hub", bus1="nh3", p_nom=10.0, efficiency=0.5)
    n.links["eh_role"] = ["grid_import", ""]
    n.links["eh_process"] = n.links.index == "hb"
    n.links["criticality_tier"] = ["", "process_critical"]
    n.add("Load", "delivery", bus="nh3", p_set=4.0)
    n.add("Generator", "short", bus="nh3", p_nom=100.0, marginal_cost=800.0 / MWH_PER_T)
    n.generators["process_role"] = ["", "", "shortfall"]
    PyPSAService.set_network(n)
    table = D.run_dtc_stress(
        n, SolverConfig(voll=1000.0), lock=PyPSAService.get_lock(), stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        dtc=DtcConfig(critical_bus_ids=["hub"], islanding_contingencies=["import_poc"]))
    (row,) = [r for r in table["contingencies"] if r["status"] in ("ok", "optimal")]
    (lost,) = row["lost_production"]
    # 4 MW local → at most 2 MW of NH3 out of the 4 MW delivered: 2 MW short for 4 h.
    assert lost["product"] == "nh3" and lost["source"] == "generator"
    assert lost["lost_t"] == pytest.approx(2.0 * 4 / MWH_PER_T, rel=1e-6)
    assert lost["lost_eur"] == pytest.approx(lost["lost_t"] * 800.0, rel=1e-6)


def _surplus(steps, **kw):
    """A unit of 5 an hour with a restart of 2 steps, a tank at 60 and Loads that take 3: more is made than taken."""
    from services.adequacy.process_loss import _Lag

    w = np.ones(steps)
    lag = _Lag([np.full(steps, 5.0)], [2], np.full(steps, 60.0), w, demand=np.full(steps, 3.0))
    for name, value in kw.items():
        setattr(lag, name, value)
    return lag


@pytest.mark.parametrize("mttr", [1e6, 1e8, 1e-6])
def test_a_repair_time_without_measure_builds_nothing_and_says_so(mttr):
    """A unit that makes more than its Loads take never empties the tank for good, so every length had to be looked
    at: 40 mean repair times of them, and 192 pieces of a step for a short one. Beyond `_Lag.MOST` nothing is built."""
    import time

    from services.adequacy.process_loss import REPAIR_TOO_LONG, REPAIR_TOO_SHORT

    lag = _surplus(24)
    began = time.monotonic()
    undelivered, gross = lag.mean(0, mttr)
    assert time.monotonic() - began < 5.0
    assert lag.limited == (REPAIR_TOO_LONG if mttr > 1 else REPAIR_TOO_SHORT)
    # The outage's own hours, the restart of 2 steps and one step more, at the largest output; the demand caps it.
    assert gross == pytest.approx(5.0 * (mttr + 3.0)) and undelivered == pytest.approx(3.0 * (mttr + 3.0))
    fixed = _surplus(24)
    got = fixed.of(0, mttr)
    if mttr == 1e8:  # 4 million days rolled out: not built either
        assert got == pytest.approx((3.0 * (mttr + 3.0), 5.0 * (mttr + 3.0))) and fixed.limited == REPAIR_TOO_LONG
    else:  # one outage of a fixed length is followed as far as a million steps
        assert fixed.limited is None and got[1] == pytest.approx(5.0 * (mttr + 2.0), rel=1e-6)


@pytest.mark.parametrize("mttr", [1e-310, 1e-30, 1e30, 1e307])
def test_a_repair_time_at_the_end_of_the_numbers_raises_nothing(mttr):
    lag = _surplus(24)
    assert lag.mean(0, mttr)[1] >= 0.0 and lag.of(0, mttr)[1] >= 0.0
    assert lag.limited


@pytest.mark.parametrize("mttr, lost", [(1.0, 10.0), (2.0, 20.0), (2.5, 25.0), (4.0, 40.0)])
def test_an_hourly_year_with_a_short_repair_is_followed_length_by_length(mttr, lost):
    """10 an hour through 8,760 hourly steps, no tank: an outage of `mttr` hours on average loses 10 x mttr. The
    lengths looked at are 40 mean repair times in 192 pieces of a step each, 7,680 points, whatever the year's length."""
    from services.adequacy.process_loss import _Lag

    lag = _Lag([np.full(8760, 10.0)], [0], np.zeros(8760), np.ones(8760))
    assert lag.mean(0, mttr) == pytest.approx((lost, lost), rel=1e-4)
    assert lag.of(0, mttr) == pytest.approx((lost, lost))
    assert lag.limited is None


@pytest.mark.parametrize("steps", [24, 168, 8760])
@pytest.mark.parametrize("mttr", [0.1, 1.0, 2.5, 24.0, 720.0, 8760.0])
def test_every_usual_repair_time_is_followed_on_a_day_a_week_and_a_year(steps, mttr):
    lag = _surplus(steps)
    undelivered, gross = lag.mean(0, mttr)
    assert lag.limited is None and 0.0 <= undelivered <= gross
    assert gross == pytest.approx(5.0 * (mttr + 2.0), rel=1e-3)  # the outage and the restart of 2 h
    lag.of(0, mttr)
    assert lag.limited is None


def test_the_figure_at_the_limit_is_never_below_the_one_followed_length_by_length():
    from services.adequacy.process_loss import _Lag

    rng = np.random.default_rng(7)
    for _ in range(200):
        steps = int(rng.integers(2, 13))
        w = rng.choice([1.0, 2.0, 3.0], size=steps)
        args = ([rng.uniform(0.0, 6.0, steps)], [int(rng.integers(0, 4))], rng.uniform(0.0, 80.0, steps), w)
        demand = rng.uniform(0.0, 6.0, steps) if rng.random() < 0.7 else None
        mttr, start = float(rng.uniform(0.5, 60.0)), int(rng.integers(0, steps))
        exact = _Lag(*args, demand=demand)
        followed = exact.mean(start, mttr), exact.of(start, mttr)
        assert exact.limited is None
        capped = _Lag(*args, demand=demand)
        capped.MOST = 0
        at_limit = capped.mean(start, mttr), capped.of(start, mttr)
        assert capped.limited
        for got, least in zip(at_limit, followed):
            assert got[0] >= least[0] - 1e-9 and got[1] >= least[1] - 1e-9
        # And it follows the outage's own length: never more than its hours, the restart and a step at the most.
        most = (mttr + (args[1][0] + 1) * w.max()) * args[0][0].max()
        assert at_limit[0][1] == pytest.approx(most) and at_limit[1][1] == pytest.approx(most)


def test_the_sweep_names_a_repair_time_it_could_not_follow():
    from services.adequacy.process_loss import REPAIR_TOO_LONG, expected_outage_loss

    n = _supplied(_net())
    got = expected_outage_loss(n, "imp", 1e9, 0.001)
    (period,) = got["by_period"].values()
    assert REPAIR_TOO_LONG in period["flags"]
    assert all(math.isfinite(p["lost_t_per_year"]) for p in period["products"])
    usual = expected_outage_loss(n, "imp", 12.0, 0.001)
    assert not any("repair_time" in f for p in usual["by_period"].values() for f in p["flags"])


def _hourly_year(monkeypatch):
    """`_net` on 8,760 hourly snapshots, the unit making more than its Load takes."""
    import sys

    monkeypatch.setattr(sys.modules[__name__], "H", 8760)
    return _supplied(_net(delivery=RATE_MWH * 0.6, min_down=2))


def test_all_starts_of_a_year_with_a_repair_of_a_year_are_not_worked_out_one_by_one(monkeypatch):
    """Each of the 8,760 starts would roll out 40 years: ten minutes on one read of the page. Counted together
    beforehand (`_Lag.ALL`), every start gets the figure of the outage's own length instead."""
    import time

    from services.adequacy.process_loss import REPAIR_TOO_LONG

    n = _hourly_year(monkeypatch)
    began = time.monotonic()
    got = expected_outage_loss(n, "imp", 8760.0, 0.001)
    assert time.monotonic() - began < 20.0
    (period,) = got["by_period"].values()
    assert REPAIR_TOO_LONG in period["flags"]
    row = _one(period, "products")
    # 8,760 h, the restart of 2 h and one step more, at the output; the Load of 0.6 of it caps what is undelivered.
    assert row["gross_t_per_year"] == pytest.approx(period["occurrence_per_year"] * 8763.0 * RATE_MWH / MWH_PER_T)
    assert row["lost_t_per_year"] == pytest.approx(0.6 * row["gross_t_per_year"])
    assert row["lost_t_per_year"] <= 0.6 * 8760.0 * RATE_MWH / MWH_PER_T  # never more than the year's deliveries


@pytest.mark.parametrize("mttr", [0.1, 2.0, 24.0, 168.0, 438.0])
def test_all_starts_of_a_year_with_a_usual_repair_stay_below_the_limit(mttr):
    from services.adequacy.process_loss import _Lag

    for lag in (_surplus(8760), _Lag([np.full(8760, 5.0)], [2], np.full(8760, 60.0), np.ones(8760))):
        assert 0.0 < lag.points(mttr) * 8760 <= lag.ALL
    assert _surplus(672).points(1000.0) * 672 <= _Lag.ALL  # four weeks, a repair of six weeks


@pytest.mark.parametrize("mttr", [1e308, 1.7e308])
def test_a_figure_beyond_the_largest_number_is_left_empty_and_can_be_written(mttr):
    import json

    from services.adequacy.process_loss import REPAIR_TOO_LONG

    got = expected_outage_loss(_supplied(_net()), "imp", mttr, 0.001)
    (period,) = got["by_period"].values()
    row = _one(period, "products")
    assert REPAIR_TOO_LONG in period["flags"]
    assert [row[k] for k in ("undelivered_t_per_event", "lost_t_per_year", "lost_t_per_year_at_mean_length",
                             "gross_t_per_year", "lost_eur_per_year")] == [None] * 5
    json.dumps(got, allow_nan=False)
