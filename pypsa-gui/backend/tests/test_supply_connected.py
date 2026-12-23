"""Which supply an outage study counts, and which loads lie apart (E4-38)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.connected import (
    SeparatedLoads,
    connected,
    critical_reach,
    larger_notes,
    spare_supply,
    supply_notes,
)

HOURS = 24


def hand_case(cable=0.0, *, role=False, rate=0.01, hours=HOURS):
    """A load of 60 MW, a diesel of 50 MW at the site, and 70 MW of wind behind an ordinary cable, then a grid
    import of 40 MW."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    for b in ("windfarm", "grid", "site"):
        n.add("Bus", b, carrier="AC")
    n.add("Load", "load", bus="site", p_set=60.0)
    n.add("Generator", "diesel", bus="site", p_nom=50.0, carrier="diesel")
    n.add("Generator", "wind", bus="windfarm", p_nom=70.0, carrier="wind")
    n.add(
        "Link",
        "cable",
        bus0="windfarm",
        bus1="grid",
        p_nom=70.0,
        p_max_pu=cable,
        carrier="AC",
    )
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=40.0, carrier="AC")
    for comp in ("generators", "links"):
        df = getattr(n, comp)
        df["outage_rate_value"], df["outage_rate_basis"], df["mttr_hours"] = (
            rate,
            "FOR",
            24.0,
        )
    if role:
        n.links["eh_role"] = ["", "grid_import"]
    return n


def _hours(mask):
    return np.flatnonzero(mask).tolist()


def test_a_supply_behind_a_shut_cable_reaches_no_load():
    seen = connected(hand_case())
    assert (
        not seen.at("windfarm").any()
        and seen.at("grid") is None
        and seen.at("site") is None
    )
    assert connected(hand_case(1.0)).at("windfarm") is None


def test_a_cable_shut_for_some_hours_counts_by_the_hour():
    share = np.ones(HOURS)
    share[3:9] = 0.0
    assert _hours(~connected(hand_case(share)).at("windfarm")) == [3, 4, 5, 6, 7, 8]


def test_a_load_counts_only_in_the_hours_it_has_demand():
    """A Load of 0 MW beside the wind would hide that the cable is shut."""
    n = hand_case()
    n.add("Load", "pumps", bus="windfarm", p_set=0.0)
    assert not connected(n).at("windfarm").any()
    n.loads_t.p_set["pumps"] = np.where(np.arange(HOURS) < 5, 1.0, 0.0)
    assert _hours(connected(n).at("windfarm")) == [0, 1, 2, 3, 4]


def test_no_demand_at_all_says_nothing():
    n = hand_case()
    n.loads["p_set"] = 0.0
    assert connected(n) is None


def _apart(n):
    """The parts the joint optimisation refuses (``critical_reach``)."""
    return critical_reach(n, list(n.loads.index), ())[1]


def test_loads_that_no_open_branch_joins_are_named_by_part():
    n = hand_case()
    n.add("Load", "camp", bus="windfarm", p_set=1.0)
    seen = connected(n)
    apart = _apart(n)
    assert apart.hours.all() and apart.parts == (("camp",), ("load",))
    assert seen.at("windfarm") is None  # it does reach a load: its own
    share = np.zeros(HOURS)
    share[:10] = 1.0
    n = hand_case(share)
    n.add("Load", "camp", bus="windfarm", p_set=1.0)
    assert _hours(_apart(n).hours) == list(range(10, 24))


def test_one_way_branches_still_join_the_loads():
    n = hand_case(1.0)
    n.add("Load", "camp", bus="windfarm", p_set=1.0)
    assert _apart(n) is None


@pytest.mark.parametrize(
    "closed, said",
    [
        (
            0.0,
            "Supply “wind” is not counted in any time step: no open connection leads from it to a load (“cable” is shut). "
            "If it should count, open the connection in those time steps.",
        ),
        (
            [0.0] * 6 + [1.0] * 18,
            "Supply “wind” is not counted in 6 of 24 time steps: no open connection leads from it to a load (“cable” is "
            "shut). If it should count, open the connection in those time steps.",
        ),
    ],
)
def test_the_note_names_the_supply_and_the_shut_branch(closed, said):
    n = hand_case(closed)
    assert supply_notes(
        n, connected(n), [("wind", "windfarm", 70.0), ("diesel", "site", 50.0)]
    )[:1] == [said]


def test_a_rating_of_zero_is_named_too():
    n = hand_case(1.0)
    n.links.at["cable", "p_nom"] = 0.0  # a typing error
    (said,) = supply_notes(n, connected(n), [("wind", "windfarm", 70.0)])
    assert (
        "(“cable” is rated 0). If it should count, give the connection a rating above 0."
        in said
    )


def test_conversions_open_in_different_hours_are_both_named():
    n = hand_case(1.0)
    n.links_t.p_max_pu = pd.DataFrame(
        {"cable": np.arange(HOURS) < 12, "import": np.arange(HOURS) >= 12},
        index=n.snapshots,
        dtype=float,
    )
    seen = connected(n)
    assert not seen.at("windfarm").any()
    assert (
        "(“cable” and “import” are shut)"
        in supply_notes(n, seen, [("wind", "windfarm", 70.0)])[0]
    )


def test_a_supply_with_no_branch_at_all():
    n = hand_case()
    n.remove("Link", "cable")
    assert supply_notes(n, connected(n), [("wind", "windfarm", 70.0)]) == [
        "Supply “wind” is not counted in any time step: no connection leads from it to a load. If it should count, "
        "connect it to a load."
    ]


def test_a_supply_larger_than_its_branches_is_named():
    n = hand_case(1.0)
    n.links.at["cable", "p_nom"] = 1.0
    assert larger_notes(n, connected(n), [("wind", "windfarm", 70.0)]) == [
        "Supply “wind” (70 MW) is counted in full, although its open connections carry 1 MW at most. The real "
        "shortfall can be higher than the one shown."
    ]
    assert larger_notes(n, connected(n), [("diesel", "site", 50.0)]) == []


def test_a_port_stands_in_for_the_loads_of_the_area_it_feeds():
    n = hand_case(1.0)
    n.add("Bus", "far", carrier="AC")
    n.add("Load", "town", bus="far", p_set=5.0)
    full = np.full(HOURS, 40.0)
    seen = connected(n, ports={"import": ("grid", full)})
    assert seen.joined["grid"].all() and not seen.joined["far"].any()
    two = connected(n, ports={"import": ("grid", full), "second": ("far", full)})
    # 170 MW of wind, more than the hub's Link and the load beside it take, don't
    # reach the second Link.
    spare, _charged = spare_supply(n, two, (), {"wind": np.full(HOURS, 170.0)})
    assert spare.hidden().phrase == "joins “import” and “load” with “second” and “town”"
    assert (
        seen.at("windfarm") is None
        and not seen.at("far").any()
        and not spare_supply(n, seen, (), {"wind": np.full(HOURS, 70.0)})[0].hidden()
    )


def test_supplies_with_one_cause_share_a_sentence():
    n = hand_case()
    (said,) = supply_notes(
        n, connected(n), [(x, "windfarm", 10.0) for x in ("a", "b", "c")]
    )
    assert said == (
        "Supplies “a”, “b” and “c” are not counted in any time step: no open connection leads from them to a load "
        "(“cable” is shut). If they should count, open the connection in those time steps."
    )


def test_the_parts_read_as_separate_names():
    when = np.arange(24) < 6
    two = SeparatedLoads(when, (("camp",), ("hall", "offices")))
    assert two.name == "“camp” with “hall” and “offices”"
    three = SeparatedLoads(when, (("camp",), ("hall", "offices"), ("pump",)))
    assert three.name == "these parts: “camp”; “hall” and “offices”; “pump”"
    many = SeparatedLoads(when, tuple((f"l{k}",) for k in range(7)))
    assert many.name.endswith("“l4”; 2 more")
