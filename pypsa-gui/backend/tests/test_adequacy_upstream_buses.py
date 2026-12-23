"""
E4-29: a bus on the way to a must-stay-on bus counts as supplied only as far
as its own units and the Links that reach it carry what hangs on it. Loads are
constant, so every figure is a probability times 8,760 h.
"""

from __future__ import annotations

import numpy as np
import pytest

from services.adequacy import critical_feeders as cf
from services.adequacy import upstream_buses as ub
from services.adequacy.common_cause import SharedEvent
from services.adequacy.copt import CoptUnit
from services.adequacy.demand import load_by_bus
from services.adequacy.mc import MCInputs
from tests.test_adequacy_feeder_sizes import _second
from tests.test_energy_hub_critical_feeder import (
    _hub_with_one_critical_feeder,
    _pack,
    _run,
)

FEEDER = 0.876  # h/yr: the feeder's own outages, 1e-4


def _gen(n, name, bus, mw, rate=1e-9, **kw):
    n.add(
        "Generator",
        name,
        bus=bus,
        carrier="gas",
        p_nom=mw,
        marginal_cost=5.0,
        outage_rate_value=rate,
        outage_rate_basis="EFORd",
        mttr_hours=8.0,
        **kw,
    )


def _on_the_way(unit=None, *, before=20.0, before_rate=0.05, **kw):
    """island -> mid (Link ``before``, out 5 %) -> crit (10 MW, 1e-4)."""
    n = _hub_with_one_critical_feeder(feeder_rate=1e-4)
    n.add("Bus", "mid", carrier="AC")
    n.links.at["crit_feeder", "bus0"] = "mid"
    _second(n, "before", bus0="island", bus1="mid", p_nom=before, rate=before_rate)
    if unit is not None:
        _gen(n, "local", "mid", unit, **kw)
    return n


def _held(n, target=2.0):
    """``(bound h/yr on the way, its own feeders' h/yr, verdict, note)``"""
    report = _run(n, _pack(target_lole_h=target))
    sec = report.sections["certification"]
    ways = {
        tuple(u["buses"]): u["lole_h"]
        for r in sec.payload["critical_feeders"]
        for u in r.get("upstream", [])
    }
    return ways, sec.payload, sec.note or ""


@pytest.mark.parametrize(
    "unit, kw, hours",
    [
        # A unit of 0.1 MW does not carry 10 MW: as short as without it.
        (0.1, {}, 438.0),
        (10.0, {}, 0.0),
        # Both out: 0.05 x 0.05.
        (10.0, {"rate": 0.05}, 21.9),
        # There in every second hour only.
        (10.0, {"p_max_pu": "half"}, 219.0),
        # A tank for 100 MWh carries no outage of any length.
        (10.0, {"e_sum_max": 100.0}, 438.0),
    ],
)
def test_a_unit_on_the_way_carries_what_its_size_allows(unit, kw, hours):
    kw = dict(kw)
    if kw.get("p_max_pu"):
        kw["p_max_pu"] = [float(i % 2) for i in range(168)]
    ways, payload, note = _held(_on_the_way(unit, **kw))
    assert ways.get(("mid",), 0.0) == pytest.approx(hours, rel=1e-5, abs=1e-4)
    [row] = payload["critical_feeders"]
    assert row["lole_h"] == pytest.approx(FEEDER, rel=1e-6)
    assert payload["verdict"] == ("inconclusive" if hours else "pass"), note
    if hours:
        assert payload["critical_pocket_bound_h_per_year"] == pytest.approx(
            hours, rel=1e-5
        )
        assert (
            f"“mid”, on the way to “crit”, can lack supply for up to {hours:g} h/yr"
            in note.replace(".00 h", " h").replace("21.90", "21.9")
        )
        assert payload["feeder_bound"]["pockets"] == []
        assert "not part of the expected value" in payload["critical_feeder_note"]


def test_what_hangs_on_the_bus_adds_up():
    # Two must-stay-on buses of 10 MW on one unit of 10 MW: neither is safe.
    n = _on_the_way(10.0)
    n.add("Bus", "crit2", carrier="AC")
    n.buses["eh_critical"] = n.buses["eh_critical"].fillna(False).astype(bool)
    n.buses.at["crit2", "eh_critical"] = True
    n.add("Load", "clinic", bus="crit2", p_set=10.0)
    _second(n, "feeder2", bus0="mid", bus1="crit2", rate=1e-4)
    ways, payload, _ = _held(n)
    assert ways[("mid",)] == pytest.approx(438.0, rel=1e-5)
    assert payload["verdict"] == "inconclusive"
    n.generators.at["local", "p_nom"] = 20.0
    assert _held(n)[0].get(("mid",), 0.0) < 1e-4


def test_the_bus_s_own_load_needs_supply_too():
    n = _on_the_way(12.0)
    n.add("Load", "cooling", bus="mid", p_set=3.0)
    assert _held(n)[0][("mid",)] == pytest.approx(438.0, rel=1e-5)
    # Switched off it needs nothing.
    n.loads["active"] = True
    n.loads.at["cooling", "active"] = False
    assert _held(n)[0].get(("mid",), 0.0) < 1e-4


def test_a_battery_on_the_way_is_no_supply():
    n = _on_the_way(0.1)
    n.add("StorageUnit", "bat", bus="mid", p_nom=50.0, max_hours=10.0)
    assert _held(n)[0][("mid",)] == pytest.approx(438.0, rel=1e-5)


def test_a_link_before_it_that_is_too_small_is_short_in_every_hour():
    # 6 MW and 0.1 MW for 10 MW.
    ways, payload, _ = _held(_on_the_way(0.1, before=6.0))
    assert ways[("mid",)] == pytest.approx(8760.0, rel=1e-6)
    assert payload["verdict"] == "inconclusive"


def test_the_bus_before_that_is_judged_as_well():
    # island -> far (5 %, 0.1 MW there) -> mid (never out, 0.1 MW) -> crit
    n = _on_the_way(0.1, before_rate=1e-9)
    n.add("Bus", "far", carrier="AC")
    n.links.at["before", "bus0"] = "far"
    _second(n, "first", bus0="island", bus1="far", rate=0.05)
    _gen(n, "tiny", "far", 0.1)
    ways, payload, _ = _held(n)
    assert ways[("far",)] == pytest.approx(438.0, rel=1e-5)
    assert ways.get(("mid",), 0.0) == pytest.approx(0.0, abs=1e-4)
    assert payload["verdict"] == "inconclusive"


def test_a_fail_stays_a_fail_and_a_goal_that_holds_the_bound_passes():
    assert _held(_on_the_way(0.1), target=500.0)[1]["verdict"] == "pass"
    n = _on_the_way(0.1)
    n.links.at["crit_feeder", "outage_rate_value"] = 0.01
    assert _held(n)[1]["verdict"] == "fail"


def test_too_many_elements_give_no_pass(monkeypatch):
    monkeypatch.setattr(ub, "MAX_FEEDERS", 1)
    ways, payload, note = _held(_on_the_way(10.0))
    assert ways == {} and payload["verdict"] == "inconclusive"
    assert "“mid”, on the way to “crit”, has too many units" in note


def test_the_hub_s_own_shortfall_is_not_counted_again():
    # Load 10 for unit and Link; the hub as a whole has 4 in hour 0.
    prob, missing = ub._short_hours(
        np.array([10.0, 10.0]),
        [("own", 0.1, np.full(2, 10.0)), ("link", 0.2, np.full(2, 10.0))],
        {"own"},
        np.array([4.0, 50.0]),
        np.array([10.0, 10.0]),
        [({"link": np.zeros(2)}, np.full(2, 10.5), np.zeros(2))],
    )
    assert prob == pytest.approx([0.0, 0.02])
    assert missing == pytest.approx([0.0, 0.2])


def _yard(*, link, rate, second=0.0, back=0.0):
    """60 MW of load, 45 MW on the hub's main bus and 14 MW on a yard behind
    ``yard_link``; a 5 MW battery carries the hours in which the load is
    above 59 MW, so the hub as one bus is never short."""
    n = _hub_with_one_critical_feeder(feeder_rate=1e-6)
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = [44.0, 1.0]
    n.loads_t.p_set["town"] = [46.0 if i % 2 else 51.0 for i in range(168)]
    n.add("Bus", "yard", carrier="AC")
    n.add("StorageUnit", "bat", bus="island", p_nom=5.0, max_hours=10.0)
    if second:
        n.add("StorageUnit", "bat2", bus="yard", p_nom=second, max_hours=10.0)
    _gen(n, "yard_gen", "yard", 14.0)
    _second(n, "yard_link", bus0="yard", bus1="island", p_nom=link, rate=rate)
    n.links.at["yard_link", "p_min_pu"] = back
    return n


@pytest.mark.parametrize(
    "kw, hours",
    [
        (dict(link=20.0, rate=1e-9), 0.0),
        # 1 MW too small for the yard's unit: short in every hour above 58 MW.
        (dict(link=13.0, rate=1e-9), 4380.0),
        # Out 5 % of the time, short in every hour then.
        (dict(link=20.0, rate=0.05), 438.0),
        # A second battery on the yard: 45 + 15 MW carry 60 of 61, the main
        # battery the rest, if the Link also charges the one on the yard.
        (dict(link=15.0, rate=1e-9, second=1.0, back=-1.0), 0.0),
        (dict(link=15.0, rate=1e-9, second=1.0), 4380.0),
        (dict(link=15.0, rate=1e-9, second=2.0, back=-1.0), 4380.0),
    ],
)
def test_hours_no_link_holds_back_are_the_simulation_s(kw, hours):
    ways, payload, note = _held(_yard(**kw))
    assert payload["mc_lole_h"] == pytest.approx(0.0, abs=0.05)
    assert ways.get(("island",), 0.0) == pytest.approx(hours, rel=1e-5, abs=1e-3)
    assert payload["verdict"] == ("inconclusive" if hours else "pass"), note


@pytest.mark.parametrize("back, hours", [(0.0, 8760.0), (-1.0, 0.0)])
def test_a_load_behind_the_link_that_the_bus_cannot_reach_is_short(back, hours):
    # Yard: 25 MW of units, 40 MW of load. Bus: 30 MW of units, 10 MW of load,
    # all of it must-stay-on. 55 MW for 50, but the Link runs from the yard only.
    n = _hub_with_one_critical_feeder(feeder_rate=1e-6)
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = [29.0, 1.0]
    n.loads.at["town", "bus"] = "yard"
    n.loads.at["town", "p_set"] = 40.0
    n.add("Bus", "yard", carrier="AC")
    _gen(n, "yard_gen", "yard", 25.0)
    _second(n, "yard_link", bus0="yard", bus1="island", p_nom=50.0, rate=1e-9)
    n.links.at["yard_link", "p_min_pu"] = back
    # No plan exists for the one-way case, so the check itself is asked.
    rows, mw, _, net = cf.critical_feeders(
        n, hub_buses=["island", "crit", "yard"], import_links=["import_poc"]
    )
    inputs = MCInputs(
        units=tuple(
            CoptUnit(name=x, capacity_mw=p, q=0.0, mttr_hours=1.0)
            for x, p in (("gen_a", 29.0), ("gen_b", 1.0), ("yard_gen", 25.0))
        ),
        residual=np.full(168, 50.0),
        weights=np.full(168, 8760 / 168),
        periods=(("ALL", 0, 168),),
    )
    pockets = cf.pocket_series(n, rows, feeder_mw=mw)
    found, unknown = ub.upstream_pockets(n, net, pockets, inputs, load_by_bus(n, None))
    assert unknown == []
    got = {tuple(p.buses): cf.pocket_terms([p], inputs.weights) for p in found}
    assert set(got) == {("yard",)}
    # Two ways, only the Link's own outages (1e-9) are left.
    assert got[("yard",)] == pytest.approx((hours, hours * 15.0), rel=1e-5, abs=1e-3)


def test_hours_and_energy_of_a_bus_on_the_way():
    p = cf.Pocket(
        buses=["mid"],
        feeders=["a"],
        u=float("nan"),
        load=np.full(3, 10.0),
        bound=True,
        unmet=(np.array([0.0, 0.5, 1.0]), np.array([0.0, 2.0, 6.0])),
    )
    assert cf.pocket_terms([p], np.array([1.0, 2.0, 4.0])) == pytest.approx((5.0, 28.0))
    assert cf.pocket_terms([p], np.ones(3), slice(1, 2)) == pytest.approx((0.5, 2.0))


def _found(n, units, **kw):
    inputs = MCInputs(
        units=tuple(
            CoptUnit(name=x, capacity_mw=mw, q=0.01, mttr_hours=8.0) for x, mw in units
        ),
        residual=np.zeros(168),
        weights=np.ones(168),
        periods=(("ALL", 0, 168),),
        **kw,
    )
    return {x: (q, mw.tolist()) for x, q, mw in ub._own_units(n, inputs, {"mid"}, 168)}


def test_the_supply_of_a_bus_on_the_way_is_its_generators_and_imports():
    n = _on_the_way(10.0)
    if "e_sum_max" in n.generators.columns:  # an older file has no such column
        n.generators = n.generators.drop(columns="e_sum_max")
    n.add("Link", "poc", bus0="grid", bus1="mid", p_nom=7.0)
    n.add("StorageUnit", "bat", bus="mid", p_nom=5.0)
    units = [("gen_a", 500.0), ("local", 10.0), ("link:poc", 7.0), ("bat", 5.0)]
    units.append(("link:import_poc", 50.0))
    assert _found(n, units) == {
        "local": (0.01, [10.0] * 168),
        "link:poc": (0.01, [7.0] * 168),
    }


def test_a_unit_in_maintenance_or_in_a_shared_outage_is_no_certain_supply():
    n = _on_the_way(10.0)
    away = np.arange(168) < 100
    units = [("gen_a", 500.0), ("local", 10.0)]
    got = _found(n, units, planned_out=((1, away),))
    assert got["local"][1] == [0.0] * 100 + [10.0] * 68
    event = SharedEvent(name="cc", q=0.01, mttr_hours=8.0, members=(0, 1))
    assert _found(n, units, common_cause=(event,)) == {}


def test_a_battery_behind_the_link_is_held_back_with_it():
    # 60 MW of load, 58 MW of units on the main bus; the 5 MW battery stands
    # behind a Link of 3 MW that is out 5 % of the time. The simulation gives
    # the hub the battery's 5 MW, the Link only 3.
    n = _hub_with_one_critical_feeder(feeder_rate=1e-4)
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = [55.0, 1.0]
    n.add("Bus", "yard", carrier="AC")
    n.add("StorageUnit", "bat", bus="yard", p_nom=5.0, max_hours=10.0)
    _second(n, "yard_link", bus0="yard", bus1="island", p_nom=3.0, rate=0.05)
    assert _held(n)[0][("island",)] == pytest.approx(8760.0, rel=1e-5)
