"""
E4-29: the Links inside a hub with must-stay-on buses carry only what they
can. Every connected part of the hub is looked at (``hub_parts``). Loads are
constant unless said, so a figure is a probability times 8,760 h.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pypsa
import pytest

from models.energy_hub import AvailabilityTarget, default_weak_flexible_pack
from services.adequacy import critical_feeders as cf
from services.adequacy import hub_parts as hp
from services.adequacy import rare_outages
from services.adequacy.common_cause import SharedEvent
from services.adequacy.copt import CoptUnit
from services.adequacy.demand import load_by_bus
from services.adequacy.mc import MCInputs
from services.adequacy.mc_zonal import GridArea
from tests.test_adequacy_feeder_sizes import _second
from tests.test_energy_hub_critical_feeder import (
    _hub_with_one_critical_feeder,
    _pack,
    _run,
    _staged,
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
    """From island to mid (Link ``before``, out 5 %) -> crit (10 MW, 1e-4)."""
    n = _hub_with_one_critical_feeder(feeder_rate=1e-4)
    n.add("Bus", "mid", carrier="AC")
    n.links.at["crit_feeder", "bus0"] = "mid"
    _second(n, "before", bus0="island", bus1="mid", p_nom=before, rate=before_rate)
    if unit is not None:
        _gen(n, "local", "mid", unit, **kw)
    return n


def _held(n, target=2.0):
    """``({buses of a part: its h/yr short, from 0.001}, payload, note)``"""
    if len(n.storage_units):
        # Without failure data a battery withholds the pass by itself.
        n.storage_units[["outage_rate_value", "mttr_hours"]] = 1e-9, 8.0
    report = _run(n, _pack(target_lole_h=target))
    sec = report.sections["certification"]
    ways = {
        tuple(x["buses"]): x["lole_h"]
        for x in sec.payload.get("critical_parts", {}).get("short", [])
        if x["lole_h"] >= 1e-3
    }
    return ways, sec.payload, sec.note or ""


@pytest.fixture
def no_joint_line(monkeypatch):
    """A site that lives on its batteries every day takes thousands of runs to
    show that they carry it (E4-39, ``test_adequacy_joint_outages``). These
    tests are about the Links inside the hub, over 200 runs."""
    monkeypatch.setattr(rare_outages, "joint_line", lambda *_a, **_k: None)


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
    # The hours in which the bus's own feeder is out are in its own row.
    hours *= 1 - 1e-4
    assert ways.get(("crit", "mid"), 0.0) == pytest.approx(hours, rel=1e-5, abs=1e-4)
    [row] = payload["critical_feeders"]
    assert row["lole_h"] == pytest.approx(FEEDER, rel=1e-6)
    assert payload["verdict"] == ("inconclusive" if hours else "pass"), note
    if hours:
        assert payload["critical_pocket_bound_h_per_year"] == pytest.approx(
            hours, rel=1e-5
        )
        assert (
            f"“crit” and “mid” together can lack supply for up to {hours:.2f} h/yr"
            in note.replace("21.9 h", "21.90 h")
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
    assert ways == {("crit", "crit2", "mid"): pytest.approx(437.912, rel=1e-5)}
    assert payload["verdict"] == "inconclusive"
    n.generators.at["local", "p_nom"] = 20.0
    assert sum(_held(n)[0].values()) < 1e-4


def test_the_bus_s_own_load_needs_supply_too():
    n = _on_the_way(12.0)
    n.add("Load", "cooling", bus="mid", p_set=3.0)
    assert _held(n)[0][("crit", "mid")] == pytest.approx(437.956, rel=1e-5)
    # Switched off it needs nothing.
    n.loads["active"] = True
    n.loads.at["cooling", "active"] = False
    assert _held(n)[0].get(("crit", "mid"), 0.0) < 1e-4


def test_a_battery_on_the_way_is_no_supply():
    n = _on_the_way(0.1)
    n.add("StorageUnit", "bat", bus="mid", p_nom=5.0, max_hours=10.0)
    ways, _, _ = _held(n)
    assert ways[("crit", "mid")] == pytest.approx(438.0 * (1 - 1e-4), rel=1e-5)


def _night_shift(link):
    """10 MW of load for 8 h a night behind a Link, with a 10 MW battery; the
    hub's units have 60 MW for 60 at night and 40 by day."""
    n = _hub_with_one_critical_feeder(feeder_rate=1e-6)
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = [59.0, 1.0]
    night = [i % 24 < 8 for i in range(168)]
    n.loads_t.p_set["town"] = [50.0 if x else 30.0 for x in night]
    n.add("Bus", "side", carrier="AC")
    n.add("StorageUnit", "bat", bus="side", p_nom=10.0, max_hours=10.0)
    n.add("Load", "shop", bus="side")
    n.loads_t.p_set["shop"] = [10.0 if x else 0.0 for x in night]
    _second(n, "side_link", bus0="island", bus1="side", p_nom=link, rate=1e-9)
    return n


def test_both_reasons_for_no_pass_are_said(monkeypatch):
    """More runs would settle the one and not the other. By default the study
    draws until only the lasting one is left (E4-32)."""
    monkeypatch.setattr("services.adequacy.enough_draws.MAX_LOOP_DRAWS", 500)
    _, payload, note = _held(_night_shift(1.0))
    assert payload["verdict"] == "inconclusive"
    assert "Several units rarely fail together" in note
    link = "over “side_link” only 1 MW reach them. Larger Links would settle it"
    # First the one that more runs do not settle.
    assert note.index(link) < note.index("Several units rarely fail together")
    assert payload["rare_outages_held"]["text"] == note
    _, payload, note = _held(_night_shift(20.0))
    assert "Several units rarely fail together" in note and "side_link" not in note
    assert payload["rare_outages_held"]["text"] == note


def test_a_battery_its_links_charge_too_slowly_gives_no_pass(no_joint_line):
    # 1 MW charges 16 of the 80 MWh a night needs.
    ways, payload, note = _held(_night_shift(1.0))
    assert ways == {} and payload["verdict"] == "inconclusive"
    assert (
        "the batteries at “side” can be emptier than the simulation takes them to be. "
        "It charges them with up to 10 MW from the rest of the hub, but over "
        "“side_link” only 1 MW reach them. Larger Links would settle it"
    ) in note
    assert _held(_night_shift(20.0))[1]["verdict"] == "pass"


@pytest.mark.parametrize("back, verdict", [(0.0, "fail"), (-1.0, "pass")])
def test_a_battery_that_can_only_give_gives_no_pass(back, verdict, no_joint_line):
    # 58 MW of units and a battery of 5 MW for 60 MW every other hour.
    n = _hub_with_one_critical_feeder(feeder_rate=1e-6)
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = [57.0, 1.0]
    n.loads_t.p_set["town"] = [50.0 if i % 2 else 44.0 for i in range(168)]
    n.add("Bus", "yard", carrier="AC")
    n.add("StorageUnit", "bat", bus="yard", p_nom=5.0, max_hours=4.0)
    _second(n, "yard_link", bus0="yard", bus1="island", p_nom=20.0, rate=1e-9)
    n.links.at["yard_link", "p_min_pu"] = back
    _, payload, note = _held(n)
    assert payload["verdict"] == verdict
    # E4-38: nothing fills it again, so in a week that stands for the year (E4-35) all 84 h lack 2 MW.
    short = 84 if back == 0.0 else 0
    assert payload["lole_h_per_year"] == pytest.approx(short * 8760 / 168, abs=0.1), (
        note
    )


@pytest.mark.parametrize("name", ["local", "before"])
def test_a_unit_named_like_a_link_keeps_its_own_outage_rate(name):
    n = _on_the_way(None, before=5.0, before_rate=1e-9)
    _gen(n, name, "mid", 10.0, rate=0.05)
    ways, payload, _ = _held(n)
    assert ways[("crit", "mid")] == pytest.approx(438.0 * (1 - 1e-4), rel=1e-5)
    assert payload["verdict"] == "inconclusive"


@pytest.mark.parametrize("data", [True, False])
def test_a_link_to_a_load_alone_has_its_size_without_outage_data_too(data):
    n = _hub_with_one_critical_feeder(feeder_rate=1e-6)
    n.add("Bus", "annex", carrier="AC")
    n.add("Load", "shed", bus="annex", p_set=5.0)
    _second(n, "to_annex", bus0="island", bus1="annex", p_nom=1.0, rate=1e-9)
    if not data:
        n.links.loc["to_annex", ["outage_rate_value", "mttr_hours"]] = np.nan
    ways, payload, _ = _held(n)
    assert ways[("annex",)] == pytest.approx(8760.0, rel=1e-5)
    assert payload["verdict"] == "inconclusive"
    n.links.at["to_annex", "p_nom"] = 6.0
    _, payload, _ = _held(n)
    assert payload["verdict"] == "pass"
    said = "No outage data for “to_annex”, taken as never failing: it leads to no"
    assert (said in payload["critical_feeder_note"]) is not data


def test_hours_too_few_to_name_still_count_towards_the_goal():
    n = _on_the_way(0.1, before_rate=4e-7)
    n.links.at["crit_feeder", "outage_rate_value"] = 2e-4
    n.generators["start_failure_rate"] = 0.0  # the goal is for the Links alone (E4-40)
    assert _held(n, target=1.76)[1]["verdict"] == "pass"
    _, payload, note = _held(n, target=1.754)  # 1.752 + 0.0035
    assert payload["verdict"] == "inconclusive"
    assert "Parts of the hub can lack supply for up to 0.0035 h/yr together" in note
    assert "The largest is “crit” and “mid” together" in note


def test_a_link_without_outage_data_is_said_to_be_taken_as_out():
    n = _on_the_way(0.1)
    n.links.loc["before", ["outage_rate_value", "mttr_hours"]] = np.nan
    _, payload, note = _held(n)
    assert payload["critical_parts"]["short"][0]["no_data"] == ["before"]
    assert "Without outage data “before” is taken as out. Outage data for it, a" in note
    assert "crit behind" not in note  # its own 0.9 h/yr do not break the goal


def test_links_that_bring_nothing_do_not_count_towards_the_limit():
    # 9 units, and a bus with two Links and no unit that can fail: 11.
    n = _hub_with_one_critical_feeder(feeder_rate=1e-6)
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = 10.0
    for i in range(7):
        _gen(n, f"set{i}", "island", 10.0, rate=1e-3)
    n.add("Bus", "pv", carrier="AC")
    n.add("Carrier", "solar")
    n.add("Generator", "sun", bus="pv", p_nom=30.0, carrier="solar", p_max_pu=0.5)
    for x in ("pv1", "pv2"):
        _second(n, x, bus0="pv", bus1="island", p_nom=10.0, rate=0.01)
    _second(n, "crit_feeder_2", bus0="island", bus1="crit", rate=1e-6)
    _, payload, _ = _held(n)
    assert payload["critical_parts"].get("not_checked") is None


@pytest.mark.parametrize(
    "grid, link, together",
    [
        (0.05, 1e-9, 0.0),
        (1e-9, 0.05, 0.0),
        (1e-9, 1e-9, 0.05),
    ],
)
def test_an_import_has_the_outages_of_its_grid(grid, link, together):
    n = _on_the_way(None, before=0.1, before_rate=1e-9)
    n.links.at["import_poc", "bus1"] = "mid"
    n.links.loc["import_poc", ["outage_rate_value", "mttr_hours"]] = [link, 8.0]
    _gen(n, "gridgen", "grid", 500.0, rate=grid)
    n.links["common_mode_rate"] = 0.0
    n.links["common_mode_mttr_hours"] = 8.0
    n.links.at["import_poc", "common_mode_rate"] = together
    pack = default_weak_flexible_pack()
    pack = pack.model_copy(
        update={
            "availability": AvailabilityTarget(
                ens_cap_permyriad=2000.0,
                target_lole_h=2.0,
                certification_metric="mc_lole",
            ),
            "levers": pack.levers.model_copy(update={"storage_duration": False}),
            "mc_draws": 200,
        }
    )
    payload = _run(n, pack).sections["certification"].payload
    [x] = [x for x in payload["critical_parts"]["short"] if x["lole_h"] > 1e-3]
    assert x["buses"] == ["crit", "mid"]
    assert x["lole_h"] == pytest.approx(438.0 * (1 - 1e-4), rel=1e-5)
    assert payload["verdict"] == "inconclusive"


def test_a_link_before_it_that_is_too_small_is_short_in_every_hour():
    # 6 MW and 0.1 MW for 10 MW.
    ways, payload, _ = _held(_on_the_way(0.1, before=6.0))
    assert ways[("crit", "mid")] == pytest.approx(8760.0 * (1 - 1e-4), rel=1e-6)
    assert payload["verdict"] == "inconclusive"


def test_the_bus_before_that_is_judged_as_well():
    # island -> far (5 %, 0.1 MW there) -> mid (never out, 0.1 MW) -> crit
    n = _on_the_way(0.1, before_rate=1e-9)
    n.add("Bus", "far", carrier="AC")
    n.links.at["before", "bus0"] = "far"
    _second(n, "first", bus0="island", bus1="far", rate=0.05)
    _gen(n, "tiny", "far", 0.1)
    ways, payload, _ = _held(n)
    assert ways[("crit", "far", "mid")] == pytest.approx(438.0 * (1 - 1e-4), rel=1e-5)
    assert ways.get(("crit", "mid"), 0.0) == pytest.approx(0.0, abs=1e-4)
    assert payload["verdict"] == "inconclusive"


def test_a_fail_stays_a_fail_and_a_goal_that_holds_the_bound_passes():
    assert _held(_on_the_way(0.1), target=500.0)[1]["verdict"] == "pass"
    n = _on_the_way(0.1)
    n.links.at["crit_feeder", "outage_rate_value"] = 0.01
    assert _held(n)[1]["verdict"] == "fail"


def test_too_many_elements_give_no_pass(monkeypatch):
    monkeypatch.setattr(hp, "MAX_FEEDERS", 1)
    ways, payload, note = _held(_on_the_way(10.0))
    assert ways == {} and payload["verdict"] == "inconclusive"
    assert "more than 1 units and Links inside the hub can fail and matter here" in note
    assert "Fewer of them would settle it" in note


def test_too_much_work_gives_no_pass(monkeypatch):
    monkeypatch.setattr(hp, "MAX_CELLS", 100)
    ways, payload, note = _held(_on_the_way(10.0))
    assert ways == {} and payload["verdict"] == "inconclusive"
    assert "too many parts of the hub can be short" in note
    assert "Fewer Links between its buses would settle it" in note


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
        # Out 5 % of the time, short in every hour then.
        (dict(link=20.0, rate=0.05), 438.0),
        # A second battery on the yard: 45 + 15 MW carry 60 of 61, the main
        # battery the rest, if the Link also charges the one on the yard.
        (dict(link=15.0, rate=1e-9, second=1.0, back=-1.0), 0.0),
        (dict(link=15.0, rate=1e-9, second=1.0), 4380.0),
        (dict(link=15.0, rate=1e-9, second=2.0, back=-1.0), 4380.0),
    ],
)
def test_hours_no_link_holds_back_are_the_simulation_s(kw, hours, no_joint_line):
    ways, payload, note = _held(_yard(**kw))
    assert payload["mc_lole_h"] == pytest.approx(0.0, abs=0.05)
    assert sum(ways.values()) == pytest.approx(hours, rel=1e-5, abs=1e-3)
    assert payload["verdict"] == ("inconclusive" if hours else "pass"), note


def test_a_battery_that_lives_on_a_link_too_small_gives_no_pass(no_joint_line):
    # As above with 13 MW: the main battery is charged 2 MW slower.
    ways, payload, note = _held(_yard(link=13.0, rate=1e-9))
    assert ways == {} and payload["verdict"] == "inconclusive"
    assert "can be emptier than the simulation takes them to be" in note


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
    found, unknown = hp.short_parts(n, net, pockets, inputs, load_by_bus(n, None))
    assert unknown is None
    got = {tuple(p.buses): cf.pocket_terms([p], inputs.weights) for p in found}
    assert set(got) == {("yard",)}
    # Two ways, only the Link's own outages (1e-9) are left.
    assert got[("yard",)] == pytest.approx((hours, 0.0), rel=1e-5, abs=1e-3)


def test_a_battery_behind_the_link_is_held_back_with_it():
    # 60 MW of load, 58 MW of units on the main bus; the 5 MW battery stands
    # behind a Link of 3 MW that is out 5 % of the time. The simulation gives
    # the hub the battery's 5 MW, the Link only 3.
    n = _hub_with_one_critical_feeder(feeder_rate=1e-4)
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = [55.0, 1.0]
    n.add("Bus", "yard", carrier="AC")
    n.add("StorageUnit", "bat", bus="yard", p_nom=5.0, max_hours=10.0)
    _second(n, "yard_link", bus0="yard", bus1="island", p_nom=3.0, rate=0.05)
    # Less what the bus's own feeder takes (1e-4), which its row has.
    assert _held(n)[0] == {("crit", "island"): pytest.approx(8759.124, rel=1e-6)}


def _critical(n, bus, mw=10.0):
    n.add("Bus", bus, carrier="AC")
    n.buses["eh_critical"] = n.buses["eh_critical"].fillna(False).astype(bool)
    n.buses.at[bus, "eh_critical"] = True
    n.add("Load", f"load_{bus}", bus=bus, p_set=mw)


def _two_branches(*, own):
    """From mid -> A -> crit and mid -> B -> crit2: 20 MW hang on mid's 10 MW, or
    with ``own`` each branch has 10 MW there and a 1 % Link from the island."""
    n = (
        _on_the_way(10.0)
        if not own
        else _hub_with_one_critical_feeder(feeder_rate=1e-4)
    )
    _critical(n, "crit2")
    for i, b in enumerate("AB"):
        n.add("Bus", b, carrier="AC")
        _gen(n, f"gen_{b}", b, 10.0 if own else 0.1)
        far, rate = ("island", 0.01) if own else ("mid", 1e-9)
        _second(n, f"to_{b}", bus0=far, bus1=b, rate=rate)
    n.links.at["crit_feeder", "bus0"] = "A"
    _second(n, "feeder2", bus0="B", bus1="crit2", rate=1e-4)
    return n


def test_the_needs_of_two_branches_add_up():
    ways, payload, _ = _held(_two_branches(own=False), target=10.0)
    assert sum(ways.values()) == pytest.approx(437.912, rel=1e-5)
    assert payload["verdict"] == "inconclusive"


def test_two_must_stay_on_buses_do_not_hang_on_each_other():
    ways, payload, note = _held(_two_branches(own=True))
    assert payload["mc_lole_h"] == pytest.approx(2 * FEEDER, rel=1e-3)
    assert sum(ways.values()) < 1e-4
    assert payload["verdict"] == "pass", note


def test_a_bus_reached_by_two_ways_counts_once():
    n = _on_the_way(0.1)
    for b in "AB":
        n.add("Bus", b, carrier="AC")
        _gen(n, f"gen_{b}", b, 0.1)
        _second(n, f"to_{b}", bus0="mid", bus1=b, rate=1e-9)
    n.links.at["crit_feeder", "bus0"] = "A"
    _second(n, "feeder2", bus0="B", bus1="crit", rate=1e-4)
    ways, payload, _ = _held(n)
    assert sum(ways.values()) == pytest.approx(438.0, rel=1e-5)
    assert payload["critical_pocket_bound_h_per_year"] == pytest.approx(438, rel=1e-5)


@pytest.mark.parametrize("at", ["mid", "crit"])
def test_a_load_beside_or_behind_the_bus_hangs_on_it_too(at):
    n = _on_the_way(10.0)
    n.add("Bus", "side", carrier="AC")
    n.add("Load", "shop", bus="side", p_set=10.0)
    _second(n, "to_side", bus0=at, bus1="side", rate=1e-9)
    ways, payload, _ = _held(n)
    assert sum(ways.values()) == pytest.approx(438.0, rel=2e-4)
    assert payload["verdict"] == "inconclusive"


@pytest.mark.parametrize("data", [True, False])
def test_a_unit_without_outage_data_behind_the_link_is_held_back_too(data):
    # 20 MW behind a Link of 5 MW; the 10 MW unit on the way is out 5 %.
    n = _on_the_way(10.0, before=5.0, before_rate=1e-9, rate=0.05)
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = 1.0
    n.loads.at["town", "p_set"] = 2.0
    n.add("Carrier", "waste")
    n.add("Generator", "plant", bus="island", p_nom=20.0, carrier="waste")
    if data:
        n.generators.loc["plant", ["outage_rate_value", "mttr_hours"]] = [1e-9, 8.0]
        n.generators.at["plant", "outage_rate_basis"] = "EFORd"
    ways, payload, _ = _held(n)
    assert ways == {("crit", "mid"): pytest.approx(438.0 * (1 - 1e-4), rel=1e-5)}
    assert payload["verdict"] == "inconclusive"


def _unit_behind_the_feeder(**feeder):
    """5 MW of load on the island, whose 30 MW unit is out 5 %, and a unit of
    50 MW at the must-stay-on bus."""
    n = _hub_with_one_critical_feeder(feeder_rate=1e-6)
    n.loads.at["town", "p_set"] = 5.0
    n.generators.loc[["gen_a", "gen_b"], "p_nom"] = [30.0, 0.1]
    n.generators.at["gen_a", "outage_rate_value"] = 0.05
    _gen(n, "own", "crit", 50.0)
    for k, v in feeder.items():
        n.links.at["crit_feeder", k] = v
    return n


def test_what_the_bus_sends_back_has_to_pass_the_bus_on_the_way():
    # crit -> mid carries 20 MW back, mid -> island 2 MW of the 4.9 missing.
    n = _unit_behind_the_feeder(bus0="mid", p_min_pu=-1.0)
    n.add("Bus", "mid", carrier="AC")
    _gen(n, "local", "mid", 1.0)
    _second(n, "before", bus0="island", bus1="mid", rate=1e-9)
    n.links.at["before", "p_min_pu"] = -0.1
    ways, payload, _ = _held(n, target=20.0)
    assert ways == {("island",): pytest.approx(438.0, rel=1e-5)}
    assert payload["verdict"] == "inconclusive"


def test_what_the_simulation_limits_itself_is_not_counted_again():
    # The feeder takes 2 MW back of the 4.9 missing: the simulation's hours.
    n = _unit_behind_the_feeder(p_min_pu=-0.1)
    ways, payload, _ = _held(n, target=20.0)
    assert ways == {} and payload["critical_pocket_bound_h_per_year"] is None
    assert payload["mc_lole_h"] == pytest.approx(438.0, rel=0.2)


def test_a_link_to_a_dead_end_is_no_way_to_the_hub():
    n = _unit_behind_the_feeder()
    n.add("Bus", "annex", carrier="AC")
    n.add("Load", "shed", bus="annex", p_set=1.0)
    _second(n, "to_annex", bus0="crit", bus1="annex", p_nom=80.0, rate=1e-9)
    ways, payload, _ = _held(n, target=20.0)
    assert ways == {("island",): pytest.approx(438.0, rel=1e-5)}
    assert payload["verdict"] == "inconclusive"


def test_a_must_stay_on_bus_without_a_row_is_looked_at_as_well():
    # Only a Link of 1 MW leading out: no feeder, so no row.
    only_out = _unit_behind_the_feeder(bus0="crit", bus1="island", p_nom=1.0)
    # Its load switched off: a row, but no figure.
    dark = _unit_behind_the_feeder()
    dark.loads["active"] = True
    dark.loads.at["hospital", "active"] = False
    for n in (only_out, dark):
        ways, payload, _ = _held(n, target=20.0)
        assert ways == {("island",): pytest.approx(438.0, rel=1e-5)}
        assert payload["verdict"] == "inconclusive"
        note = payload["critical_feeder_note"]
        assert "“island” can lack supply for up to 438" in note


def test_links_on_the_way_that_fail_together_give_no_pass():
    n = _on_the_way(0.1, before_rate=1e-4)
    _second(n, "before2", bus0="island", bus1="mid", rate=1e-4)
    n.links["common_mode_rate"] = 0.0
    n.links["common_mode_mttr_hours"] = 8.0
    assert _held(n)[1]["verdict"] == "pass"
    # One alone has nothing to fail with.
    n.links.at["before", "common_mode_rate"] = 0.05
    assert _held(n)[1]["verdict"] == "pass"
    n.links.loc[["before", "before2"], "common_mode_rate"] = 0.05
    ways, payload, note = _held(n)
    assert ways == {} and payload["verdict"] == "inconclusive"
    assert "“before” and “before2” can fail together" in note
    assert "Links inside the hub. Links without a shared cause would settle it" in note


def test_links_that_fail_together_elsewhere_do_not_matter():
    n = _hub()
    n.add("Bus", "c")
    none, wide = np.zeros(2), np.full(2, 20.0)
    links = {"l": ("a", "b", 0.1, none, wide)}
    links |= {x: ("a", "c", 0.1, none, wide) for x in ("t1", "t2")}
    inputs = MCInputs(
        units=(CoptUnit(name="g", capacity_mw=50.0, q=0.0, mttr_hours=8.0),),
        residual=np.full(2, 5.0),
        weights=np.ones(2),
        periods=(("ALL", 0, 2),),
    )
    net, load = _net(n, links, together=("t1", "t2")), np.full(2, 5.0)
    [part], why_not = hp.short_parts(n, net, [], inputs, {"b": load})
    assert why_not is None and part.unmet == pytest.approx([0.1, 0.1])
    assert "can fail together" in hp.short_parts(n, net, [], inputs, {"c": load})[1]


def test_a_link_taken_as_never_failing_is_named_without_any_row():
    assert cf.certification_note([], {"short": [], "never_out": []}) is None
    said = cf.certification_note([], {"short": [], "never_out": ["to_annex"]})
    assert "No outage data for “to_annex”, taken as never failing" in said


def _net(n, links, together=()):
    """A ``HubNet`` with every bus a group: ``{Link: (bus0, bus1, outage rate,
    MW into bus0, MW into bus1)}``."""
    return cf.HubNet(
        group={b: (b,) for b in n.buses.index},
        ends={x: v[:2] for x, v in links.items()},
        rate={x: v[2] for x, v in links.items()},
        into={
            (x, end): np.asarray(v[3 + i], dtype=float)
            for x, v in links.items()
            for i, end in enumerate(("bus0", "bus1"))
        },
        lost=lambda lk: np.zeros(len(n.snapshots)),
        together=list(together),
        unread=set(),
    )


def _random_hub(rng):
    """3 to 6 buses over 4 hours, sizes in whole MW, no losses."""
    n = pypsa.Network(snapshots=range(4))
    buses = [f"b{i}" for i in range(rng.integers(3, 7))]
    for b in buses:
        n.add("Bus", b)
    loads = {
        b: rng.integers(0, 8, 4).astype(float) for b in buses if rng.random() < 0.8
    }
    units = []
    for i in range(rng.integers(1, 5)):
        n.add("Generator", f"g{i}", bus=str(rng.choice(buses)))
        sure = rng.random() < 0.4
        units.append(
            CoptUnit(
                name=f"g{i}",
                capacity_mw=float(rng.integers(1, 16)),
                q=0.0 if sure else float(rng.uniform(0.01, 0.5)),
                mttr_hours=8.0,
            )
        )
    links, want = {}, len(buses) + rng.integers(-1, 2)
    for i in range(want):
        # A tree first, so that the hub hangs together, then some more.
        a = buses[i + 1] if i + 1 < len(buses) else str(rng.choice(buses))
        b = str(rng.choice([x for x in buses[: max(i + 1, 1)] if x != a] or buses[:1]))
        if a == b:
            continue
        ways = [rng.integers(1, 12, 4) * (rng.random() < p) for p in (0.7, 0.7)]
        links[f"l{i}"] = (a, b, float(rng.choice([0.0, 0.1, 0.3])), *ways)
    return n, loads, units, links


def _by_maximum_flow(n, loads, units, links):
    """``(P that the network cannot serve every load though the hub as one bus
    could, P that it cannot)`` per hour, every combination of outages."""
    import itertools

    import networkx as nx

    risky = [u for u in units if u.q > 0] + [x for x, v in links.items() if v[2] > 0]
    only_net, short = np.zeros(4), np.zeros(4)
    for out in itertools.product([False, True], repeat=len(risky)):
        down = {getattr(x, "name", x) for x, o in zip(risky, out) if o}
        p = 1.0
        for x, o in zip(risky, out):
            q = links[x][2] if isinstance(x, str) else x.q
            p *= q if o else 1.0 - q
        for h in range(4):
            g = nx.DiGraph()
            g.add_nodes_from(["from", "to"])
            for u in units:
                if u.name not in down:
                    bus = n.generators.at[u.name, "bus"]
                    had = g.get_edge_data("from", bus, {"capacity": 0.0})["capacity"]
                    g.add_edge("from", bus, capacity=had + u.capacity_mw)
            for b, mw in loads.items():
                g.add_edge(b, "to", capacity=mw[h])
            for x, (a, b, _, back, forth) in links.items():
                for u, v, mw in ((a, b, forth[h]), (b, a, back[h])):
                    if x not in down and mw:
                        had = g.get_edge_data(u, v, {"capacity": 0.0})["capacity"]
                        g.add_edge(u, v, capacity=had + float(mw))
            need = sum(mw[h] for mw in loads.values())
            has = sum(u.capacity_mw for u in units if u.name not in down)
            lacks = nx.maximum_flow_value(g, "from", "to") < need - 1e-6
            short[h] += p * lacks
            only_net[h] += p * (lacks and has >= need)
    return only_net, short


def test_every_shortfall_of_a_random_network_is_found():
    """300 networks without losses against a maximum-flow calculation: never
    fewer hours than the network alone causes, never more than the network and
    the hub together, and equal where only the Links can fail."""
    rng = np.random.default_rng(29)
    exact = found_some = 0
    for case in range(300):
        n, loads, units, links = _random_hub(rng)
        inputs = MCInputs(
            units=tuple(units),
            residual=sum(loads.values(), np.zeros(4)),
            weights=np.ones(4),
            periods=(("ALL", 0, 4),),
        )
        found, why_not = hp.short_parts(n, _net(n, links), [], inputs, loads)
        assert why_not is None
        got = sum((p.unmet for p in found), np.zeros(4))
        only_net, short = _by_maximum_flow(n, loads, units, links)
        assert (got >= only_net - 1e-9).all(), (case, got, only_net)
        assert (got <= short + 1e-9).all(), (case, got, short)
        if all(u.q == 0.0 for u in units):
            exact += 1
            assert got == pytest.approx(only_net, abs=1e-9), case
        found_some += bool(only_net.any())
    assert exact > 20 and found_some > 100


def _hub(**kw):
    n = pypsa.Network(snapshots=range(2))
    for b in ("a", "b"):
        n.add("Bus", b)
    n.add("Generator", "g", bus="a")
    n.add("Generator", "local", bus="b", **kw)
    n.add("StorageUnit", "bat", bus="b", p_nom=5.0)
    return n


@pytest.mark.parametrize(
    "gen, more, hours",
    [
        ({}, {}, [0.0, 0.0]),
        ({"e_sum_max": 100.0}, {}, [0.1, 0.1]),
        # Away for maintenance in the first hour.
        ({}, {"planned_out": ((1, np.array([True, False])),)}, [0.1, 0.0]),
        (
            {},
            {
                "common_cause": (
                    SharedEvent("cc", q=0.1, mttr_hours=8.0, members=(0, 1)),
                )
            },
            [0.1, 0.1],
        ),
    ],
)
def test_what_counts_as_supply_of_a_part(gen, more, hours):
    # 5 MW at b with its own 5 MW; the Link that could bring them is out 10 %.
    n = _hub(**gen)
    if "e_sum_max" in n.generators.columns and not gen:
        n.generators = n.generators.drop(columns="e_sum_max")  # an older file
    inputs = MCInputs(
        units=tuple(
            CoptUnit(name=x, capacity_mw=mw, q=0.0, mttr_hours=8.0)
            for x, mw in (("g", 50.0), ("local", 5.0))
        ),
        residual=np.full(2, 5.0),
        weights=np.ones(2),
        periods=(("ALL", 0, 2),),
        **more,
    )
    net = _net(n, {"l": ("a", "b", 0.1, np.zeros(2), np.full(2, 20.0))})
    found, _ = hp.short_parts(n, net, [], inputs, {"b": np.full(2, 5.0)})
    assert sum((p.unmet for p in found), np.zeros(2)) == pytest.approx(hours)


@pytest.mark.parametrize("laid", [("grid", "b"), ("b", "grid")])
@pytest.mark.parametrize("firm", [True, False])
def test_an_import_link_supplies_the_part_it_ends_in(laid, firm):
    n = _hub()
    n.add("Bus", "grid")
    n.add("Link", "poc", bus0=laid[0], bus1=laid[1])
    five = np.full(2, 5.0)
    units = [CoptUnit(name="g", capacity_mw=50.0, q=0.0, mttr_hours=8.0)]
    if not firm:
        units.append(CoptUnit(name="link:poc", capacity_mw=5.0, q=0.0, mttr_hours=8.0))
    inputs = MCInputs(
        units=tuple(units),
        residual=five - five * firm,
        weights=np.ones(2),
        periods=(("ALL", 0, 2),),
    )
    net = _net(n, {"l": ("a", "b", 0.1, np.zeros(2), np.full(2, 20.0))})
    net.group.pop("grid")
    more = {"poc": five} if firm else {}
    assert hp.short_parts(n, net, [], inputs, {"b": five}, firm=more) == ([], None)
    # Without it b hangs on the Link alone.
    inputs = dataclasses.replace(inputs, units=tuple(units[:1]), residual=five)
    [part] = hp.short_parts(n, net, [], inputs, {"b": five})[0]
    assert part.unmet == pytest.approx([0.1, 0.1])


def _behind_a_grid(ratio, *, firm=False, more=()):
    """5 MW at b on an import Link alone, whose grid has two units of 6 MW,
    each out 10 %; 8 MW at a, of which 1 MW can get there."""
    n = _hub()
    n.add("Bus", "grid")
    n.add("Link", "poc", bus0="grid", bus1="b")
    five = np.full(2, 5.0)
    base = {"weights": np.ones(2), "periods": (("ALL", 0, 2),)}
    units = [CoptUnit(name="g", capacity_mw=8.0, q=0.0, mttr_hours=8.0), *more]
    if not firm:
        units.append(CoptUnit(name="link:poc", capacity_mw=5.0, q=0.0, mttr_hours=8.0))
    grid = MCInputs(
        units=tuple(
            CoptUnit(name=x, capacity_mw=6.0, q=0.1, mttr_hours=8.0) for x in "xy"
        ),
        residual=np.zeros(2),
        **base,
    )
    area = GridArea(
        grid=grid,
        import_idx=() if firm else (len(units) - 1,),
        firm_import_mw=five * firm,
        delivery_ratio=np.full(2, ratio),
    )
    inputs = MCInputs(units=tuple(units), residual=five - five * firm, **base)
    net = _net(n, {"l": ("a", "b", 0.0, np.zeros(2), np.ones(2))})
    net.group.pop("grid")
    found, why = hp.short_parts(
        n,
        net,
        [],
        inputs,
        {"b": five},
        firm={"poc": five} if firm else {},
        zonal=[(area, ["poc"], five)],
    )
    assert why is None
    return sum((p.unmet for p in found), np.zeros(2))


@pytest.mark.parametrize("firm", [True, False])
@pytest.mark.parametrize(
    "ratio, share",
    [
        (1.0, 0.1 * 0.1),  # one of the two units brings the 5 MW
        (0.5, 1 - 0.9 * 0.9),  # half is lost on the way: it takes both
        # It would take 16.7 MW. Both send 11: 3.3 MW, and 1 MW comes from a.
        (0.3, 1.0),
    ],
)
def test_the_grid_behind_an_import_has_to_supply_its_losses_too(ratio, share, firm):
    assert _behind_a_grid(ratio, firm=firm) == pytest.approx([share, share])


def test_a_unit_at_no_known_bus_supplies_no_part():
    far = CoptUnit(name="nowhere", capacity_mw=50.0, q=0.0, mttr_hours=8.0)
    assert _behind_a_grid(1.0, more=(far,)) == pytest.approx([0.01, 0.01])


@pytest.mark.parametrize(
    "kw, share",
    [
        # Its own row has the hours in which the feeder is out (20 %).
        ({}, 0.1 * 0.8),
        # The simulation has them, or nothing has: all hours count here.
        ({"sampled": True}, 0.1),
        ({"feeder_mw": {}}, 0.1),
    ],
)
def test_only_hours_a_row_of_its_own_has_are_left_out(kw, share):
    n = pypsa.Network(snapshots=range(2))
    for b in ("a", "mid", "crit"):
        n.add("Bus", b)
    n.add("Generator", "g", bus="a")
    five, none, most = np.full(2, 5.0), np.zeros(2), np.full(2, 20.0)
    inputs = MCInputs(
        units=(CoptUnit(name="g", capacity_mw=50.0, q=0.0, mttr_hours=8.0),),
        residual=five,
        weights=np.ones(2),
        periods=(("ALL", 0, 2),),
    )
    net = _net(
        n, {"l": ("a", "mid", 0.1, none, most), "f": ("mid", "crit", 0.2, none, most)}
    )
    row = {
        "buses": ["crit"],
        "feeders": ["f"],
        "u": 0.2,
        "load": five,
        "pocket_buses": ["crit"],
    }
    pocket = cf.Pocket(**(row | {"feeder_mw": {"f": most}} | kw))
    found, _ = hp.short_parts(n, net, [pocket], inputs, {"crit": five})
    assert [p.buses for p in found if p.unmet.any()] == [["crit", "mid"]]
    assert sum(p.unmet for p in found) == pytest.approx([share, share])


def test_a_load_behind_the_must_stay_on_bus_is_no_part_of_its_row():
    # The row has the hours of “crit”, not those of “shed” on its own Link.
    n = pypsa.Network(snapshots=range(2))
    for b in ("a", "crit", "shed"):
        n.add("Bus", b)
    n.add("Generator", "g", bus="a")
    five, none, most = np.full(2, 5.0), np.zeros(2), np.full(2, 20.0)
    inputs = MCInputs(
        units=(CoptUnit(name="g", capacity_mw=50.0, q=0.0, mttr_hours=8.0),),
        residual=2 * five,
        weights=np.ones(2),
        periods=(("ALL", 0, 2),),
    )
    net = _net(
        n,
        {"f": ("a", "crit", 0.0, none, most), "s": ("crit", "shed", 0.1, none, most)},
    )
    pocket = cf.Pocket(
        buses=["crit"],
        feeders=["f"],
        u=0.0,
        load=2 * five,
        feeder_mw={"f": most},
        pocket_buses=["crit", "shed"],
    )
    found, _ = hp.short_parts(n, net, [pocket], inputs, {"crit": five, "shed": five})
    [part] = [p for p in found if p.unmet.any()]
    assert part.buses == ["shed"] and part.unmet == pytest.approx([0.1, 0.1])


@pytest.mark.parametrize("before_rate, named", [(0.05, True), (4e-7, False)])
def test_a_feeder_and_a_part_that_break_the_goal_are_both_named(before_rate, named):
    # Beside the part a second must-stay-on bus, on a feeder without outage data
    # and one that is out 5 %.
    n = _on_the_way(0.1, before_rate=before_rate)
    _critical(n, "crit2")
    _second(n, "feeder2", bus0="island", bus1="crit2")
    n.links.loc["feeder2", ["outage_rate_value", "mttr_hours"]] = np.nan
    _second(n, "feeder3", bus0="island", bus1="crit2", rate=0.05)
    _, payload, note = _held(n)
    assert payload["verdict"] == "inconclusive"
    assert [p["buses"] for p in payload["feeder_bound"]["pockets"]] == [["crit2"]]
    assert ("“crit” and “mid” together can lack supply" in note) is named
    # The sum of the small ones is only said where nothing else is.
    assert "Parts of the hub can lack supply" not in note


def test_what_the_links_inside_a_part_lose_has_to_come_in_as_well():
    # a -> b (12 MW, never out) -> c (half is lost) with 7 MW of load: 14 needed.
    n = pypsa.Network(snapshots=range(1))
    for b in "abc":
        n.add("Bus", b)
    n.add("Generator", "g", bus="a")
    net = _net(
        n,
        {"l": ("a", "b", 0.0, [0.0], [12.0]), "m": ("b", "c", 0.0, [0.0], [10.0])},
    )
    inputs = MCInputs(
        units=(CoptUnit(name="g", capacity_mw=50.0, q=0.0, mttr_hours=8.0),),
        residual=np.full(1, 7.0),
        weights=np.ones(1),
        periods=(("ALL", 0, 1),),
    )
    loads = {"c": np.full(1, 7.0)}
    assert hp.short_parts(n, net, [], inputs, loads) == ([], None)
    net.lost = lambda lk: np.full(1, float(lk == "m"))
    [part] = hp.short_parts(n, net, [], inputs, loads)[0]
    assert part.buses == ["b", "c"] and part.unmet == pytest.approx([1.0])


def test_two_parts_are_never_short_together_so_their_hours_add_up():
    parts = [
        cf.Pocket(
            buses=[b],
            feeders=[],
            u=float("nan"),
            load=np.full(3, 10.0),
            bound=True,
            unmet=np.array(u),
        )
        for b, u in (("a", [0.0, 0.5, 0.6]), ("b", [0.0, 0.5, 0.4]))
    ]
    w = np.array([1.0, 2.0, 4.0])
    assert cf.pocket_terms(parts, w) == pytest.approx((6.0, 0.0))
    assert cf.pocket_terms(parts[:1], w, slice(1, 2)) == pytest.approx((1.0, 0.0))


def test_too_many_groups_of_buses_give_no_figure():
    n = pypsa.Network(snapshots=range(1))
    links = {}
    for i in range(hp.MAX_GROUPS + 1):
        n.add("Bus", f"b{i}")
        if i:
            links[f"l{i}"] = ("b0", f"b{i}", 0.1, [0.0], [1.0])
    inputs = MCInputs(
        units=(), residual=np.zeros(1), weights=np.ones(1), periods=(("ALL", 0, 1),)
    )
    found, why_not = hp.short_parts(n, _net(n, links), [], inputs, {})
    assert (
        found == []
        and f"the hub has more than {hp.MAX_GROUPS} groups of buses joined" in why_not
    )
    n.remove("Bus", f"b{hp.MAX_GROUPS}")
    del links[f"l{hp.MAX_GROUPS}"]
    assert hp.short_parts(n, _net(n, links), [], inputs, {}) == ([], None)


def test_a_part_over_several_years_gives_its_hours_per_year():
    ways, payload, _ = _held(_staged(_on_the_way(0.1)))
    assert payload["horizon_years"] == pytest.approx(15.0)
    assert ways[("crit", "mid")] == pytest.approx(438.0 * (1 - 1e-4), rel=1e-5)


def test_a_part_needs_what_its_load_grows_to(monkeypatch):
    """10 MW on the way carry the 10 MW of 2030, not the 15 MW of 2035, which is
    10 of the 15 years. No MW more: a surplus there that can't reach the town
    leaves 2030 undecided as well (E4-38)."""
    from tests import test_energy_hub_critical_feeder as hub

    n = _staged(_on_the_way(10.0))
    n.links["p_nom"] = 60.0
    for x in n.loads.index:
        n.loads_t.p_set[x] = n.get_switchable_as_dense("Load", "p_set")[x]
    assert _held(n)[0] == {}
    config = hub.SolverConfig
    monkeypatch.setattr(
        hub,
        "SolverConfig",
        lambda **kw: config(
            multi_investment_periods=True, load_scalers={"2035": 1.5}, **kw
        ),
    )
    ways, payload, note = _held(n)
    hours = 438.0 * (1 - 1e-4) * 10 / 15
    assert ways.get(("crit", "mid")) == pytest.approx(hours, rel=1e-5), note
    # E4-11: the stage that misses the goal is judged and said with its own
    # hours, not with the average of the 15 years.
    assert payload["verdict"] == "inconclusive"
    assert note.startswith("In the 2035 period: ")
    assert "up to 437.96 h/yr" in note and "292" not in note


def test_the_largest_of_the_small_parts_is_named():
    short = {
        "short": [
            {"buses": [x], "links": [], "no_data": [], "lole_h": h}
            for x, h in (("a", 0.001), ("b", 0.004), ("c", 0.002))
        ]
    }
    parts = [
        cf.Pocket(
            buses=["b"],
            feeders=[],
            u=float("nan"),
            load=np.zeros(1),
            bound=True,
            unmet=np.array([0.007]),
        )
    ]
    _, note, _ = cf.bounded_verdict(
        "pass",
        "",
        hi=1.999,
        pockets=parts,
        rows=[],
        weights=np.ones(1),
        target_h=2.0,
        years=1.0,
        short=short,
    )
    assert "The largest is “b”." in note
