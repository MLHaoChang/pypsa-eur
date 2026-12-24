"""What cables and transformers lose inside a site (E4-41): the shares. GK A2 (14)'s hand cases."""

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.losses import resistance, site_losses

HOURS = 24


def _site(*links, loads=(("it", 10.0),), **more):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    n.add("Bus", ["mv", "it", "far"], carrier="AC", v_nom=10.0)
    n.add("Bus", "warm", carrier="heat")
    n.add("Generator", "set", bus="mv", p_nom=20.0, carrier="diesel")
    for bus, mw in loads:
        n.add("Load", f"load {bus}", bus=bus, p_set=mw)
    for name, b0, b1, kw in links:
        n.add("Link", name, bus0=b0, bus1=b1, p_nom=20.0, **kw)
    return n


def _losses(n, supply=None, stores=None):
    demand = n.loads.groupby("bus")["p_set"].sum().to_dict()
    return site_losses(
        n, ["mv", "it", "far"], supply or {"mv": 20.0}, demand, stores or {}
    )


def test_a_feeder_of_95_percent_and_its_way_back():
    n = _site(("feeder", "mv", "it", {"efficiency": 0.95}))
    [part] = _losses(n).parts
    assert part.buses == {"it"} and _losses(n).reference == {"mv"}
    assert np.all(part.into == 0.95) and np.all(part.back == 0.0)
    n.links["p_min_pu"] = -1.0
    assert np.all(_losses(n).parts[0].back == 0.95)


def test_two_feeders_in_a_row_multiply():
    n = _site(
        ("a", "mv", "it", {"efficiency": 0.95}),
        ("b", "it", "far", {"efficiency": 0.9}),
        loads=(("it", 4.0), ("far", 2.0)),
    )
    into = {min(p.buses): p.into[0] for p in _losses(n).parts}
    assert into == pytest.approx({"it": 0.95, "far": 0.855})


def test_what_loses_nothing_leaves_the_study_as_it_is():
    assert _losses(_site(("feeder", "mv", "it", {}))) is None


def test_a_link_that_makes_something_else_of_the_power_is_no_loss():
    n = _site(
        ("feeder", "mv", "it", {}), ("heat pump", "it", "warm", {"efficiency": 0.6})
    )
    assert _losses(n) is None


def test_a_shut_way_gives_nothing_and_another_takes_over():
    n = _site(
        ("good", "mv", "it", {"efficiency": 0.98}),
        ("poor", "mv", "it", {"efficiency": 0.9}),
    )
    n.links_t.p_max_pu["good"] = np.r_[np.ones(20), np.zeros(4)]
    [part] = _losses(n).parts
    assert np.allclose(part.into, np.r_[np.full(20, 0.98), np.full(4, 0.9)])


def test_a_cable_loses_what_the_demand_behind_it_needs_not_its_rating():
    n = _site()
    n.add("Line", "cable", bus0="mv", bus1="it", s_nom=50.0, r=0.5, x=0.1)
    # 0.5 ohm at 10 kV: 0.5 / 100 of a MW per MW²; 10 MW lose 5 %.
    assert resistance(n, "lines", "cable") == pytest.approx(0.005)
    [part] = _losses(n, {"mv": 20.0}).parts
    assert part.into[0] == pytest.approx(0.95)
    n.lines["s_nom"] = 4.0
    assert _losses(n).parts[0].into[0] == pytest.approx(0.98)
    assert _losses(n).resistive == ("cable",)


def test_a_cable_back_loses_what_can_be_given_there():
    n = _site(loads=(("it", 2.0), ("mv", 30.0)))
    n.add("Line", "cable", bus0="mv", bus1="it", s_nom=50.0, r=0.5, x=0.1)
    [part] = _losses(n, {"mv": 20.0, "it": 6.0}, {"it": 2.0}).parts
    assert part.into[0] == pytest.approx(1 - 0.005 * 2)
    assert part.back[0] == pytest.approx(1 - 0.005 * 8)


def test_resistances_of_types_and_transformers():
    n = _site()
    kind = "149-AL1/24-ST1A 110.0"
    n.add("Line", "typed", bus0="mv", bus1="it", type=kind, length=10.0, s_nom=5.0)
    per_km = n.line_types.at[kind, "r_per_length"]
    assert resistance(n, "lines", "typed") == pytest.approx(per_km * 10 / 100)
    n.add("Transformer", "own", bus0="mv", bus1="it", s_nom=20.0, r=0.01, x=0.1)
    assert resistance(n, "transformers", "own") == pytest.approx(0.0005)
    kind = "63 MVA 110/20 kV"
    n.add("Transformer", "typed", bus0="mv", bus1="it", type=kind, s_nom=63.0)
    vscr = n.transformer_types.at[kind, "vscr"]
    assert resistance(n, "transformers", "typed") == pytest.approx(vscr / 100 / 63)


def test_the_reference_is_the_part_with_the_most_supply():
    n = _site(("feeder", "mv", "it", {"efficiency": 0.95, "p_min_pu": -1.0}))
    assert _losses(n, {"mv": 5.0, "it": 9.0}).reference == {"it"}
    assert _losses(n, {"mv": 9.0, "it": 9.0}).reference == {"it"}


def test_two_ways_give_two_ends():
    n = _site(
        ("good", "mv", "it", {"efficiency": 0.98}),
        ("poor", "mv", "it", {"efficiency": 0.9}),
    )
    [part] = _losses(n).parts
    assert np.all(part.into == 0.98) and np.allclose(part.worst[0], 0.9)
    assert np.all(part.worst[1] == 0.0)
    n.links["p_min_pu"] = -1.0
    assert np.allclose(_losses(n).parts[0].worst[1], 0.9)
    n.links["efficiency"] = 0.98
    assert _losses(n).parts[0].worst is None


def test_a_ring_of_three_goes_the_long_way_round_at_worst():
    two_way = {"efficiency": 0.95, "p_min_pu": -1.0}
    n = _site(
        ("a", "mv", "it", two_way),
        ("b", "it", "far", two_way),
        ("c", "far", "mv", two_way),
        loads=(("it", 4.0), ("far", 2.0)),
    )
    for part in _losses(n).parts:
        assert np.allclose(part.into, 0.95) and np.allclose(part.worst[0], 0.95**2)
        assert np.allclose(part.worst[1], 0.95**2)


def test_a_large_mesh_is_one_part_and_says_so():
    n = _site(("feeder", "mv", "it", {"efficiency": 0.95}))
    ring = [f"r{k}" for k in range(10)]
    n.add("Bus", ring, carrier="AC", v_nom=10.0)
    n.add("Load", "r5", bus="r5", p_set=1.0)
    for k in range(10):
        n.add("Line", f"l{k}", bus0=ring[k], bus1=ring[k - 1], s_nom=50, r=0.5, x=0.1)
    n.add("Line", "tie", bus0="mv", bus1="r0", s_nom=50, r=0.0, x=0.1)
    found = site_losses(
        n, ["mv", "it", "far", *ring], {"mv": 20.0}, {"it": 10.0, "r5": 1.0}
    )
    assert found.meshes == (10,) and [p.buses for p in found.parts] == [{"it"}]
    assert np.allclose(found.parts[0].into, 0.95) and found.parts[0].worst is None
