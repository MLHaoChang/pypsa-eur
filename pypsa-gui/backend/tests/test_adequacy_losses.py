"""What cables and transformers lose inside a site (E4-41): the shares. GK A2 (14)'s hand cases."""

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.losses import resistance, site_losses
from services.adequacy.lossy_run import crossed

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
    far, it = _losses(n).parts
    assert (far.buses, far.into[0], far.parent) == ({"far"}, 0.9, 1)
    assert (it.buses, it.into[0], it.parent) == ({"it"}, 0.95, None)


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


@pytest.mark.parametrize("beside, most", [(10.0, 10.0), (4.0, 4.0), (1.0, 2.0)])
def test_a_cable_counts_at_the_larger_of_what_goes_in_and_out(beside, most):
    """12 MW of sets with 2 MW of load behind a cable send out what the rest of the site can use."""
    n = _site(loads=(("it", 2.0), ("mv", beside)))
    n.add("Line", "cable", bus0="mv", bus1="it", s_nom=50.0, r=0.5, x=0.1)
    [part] = _losses(n, {"mv": 20.0, "it": 12.0}).parts
    assert part.into[0] == part.back[0] == pytest.approx(1 - 0.005 * most)
    # A store behind it is charged over the cable, on top of the load.
    [part] = _losses(n, {"mv": 20.0}, {"it": 3.0}).parts
    assert part.into[0] == pytest.approx(1 - 0.005 * 5)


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


def test_a_large_mesh_has_two_ends():
    """No loss at the lower end; at the upper one the best way with any one line out."""
    n = _site(("feeder", "mv", "it", {"efficiency": 0.95}))
    ring = [f"r{k}" for k in range(10)]
    n.add("Bus", ring, carrier="AC", v_nom=10.0)
    n.add("Load", "r5", bus="r5", p_set=1.0)
    for k in range(10):
        n.add("Line", f"l{k}", bus0=ring[k], bus1=ring[k - 1], s_nom=50, r=2.0, x=0.1)
    n.add("Line", "tie", bus0="mv", bus1="r3", s_nom=50, r=0.0, x=0.1)
    found = site_losses(
        n, ["mv", "it", "far", *ring], {"mv": 20.0}, {"it": 10.0, "r5": 1.0}
    )
    assert found.meshes == (11,)  # with the bus that is joined to it without loss
    parts = {min(p.buses): p for p in found.parts}
    assert set(parts) == {"it", "r5"}
    assert np.all(parts["r5"].into == 1.0) and np.all(parts["it"].into == 0.95)
    # Two lines the short way, eight the long one; each loses 2 % of 1 MW.
    assert np.allclose(parts["r5"].worst[0], 0.98**8) and parts["it"].worst is None


@pytest.mark.parametrize("hub", [1.0, 50.0])
def test_two_buses_behind_one_transformer_help_each_other_past_it(hub):
    """GK A2 (14): 10 MW of sets on one bus, 10 MW of load on another, whichever part is the reference."""
    for eff, need in ((1.0, 10.0), (0.98, 10 / 0.98**2)):
        n = _site(loads=(("far", 10.0),))
        n.add("Bus", ["below", "sets"], carrier="AC", v_nom=10.0)
        for name, a, b, e in (
            ("transformer", "mv", "below", 0.98),
            ("to sets", "below", "sets", eff),
            ("to load", "below", "far", eff),
        ):
            n.add("Link", name, bus0=a, bus1=b, p_nom=50.0, efficiency=e, p_min_pu=-1.0)
        buses = ["mv", "below", "sets", "far", "it"]
        for sets, short in ((need + 0.001, 0.0), (need - 0.01, 0.01)):
            found = site_losses(n, buses, {"mv": hub, "sets": sets}, {"far": 10.0})
            own = {"sets": -sets, "far": 10.0}
            nets = [sum(own.get(b, 0.0) for b in p.buses) for p in found.parts]
            left = sum(own.get(b, 0.0) for b in found.reference)
            for k, p in enumerate(found.parts):
                here = float(crossed(nets[k], p.into[0], p.back[0]))
                if p.parent is None:
                    left += here
                else:
                    nets[p.parent] += here
            assert max(left, 0.0) == pytest.approx(short, abs=1e-3)


def _two_ways(kind, *, rate):
    """From "mv" to "it" without a loss, and beside it a Link of 90 %."""
    n = _site(("poor", "mv", "it", {"efficiency": 0.9}))
    if kind == "link":
        n.add(
            "Link",
            "good",
            bus0="mv",
            bus1="it",
            p_nom=30.0,
            p_min_pu=-1.0,
            carrier="AC",
        )
        n.links["outage_rate_value"] = [float("nan"), rate]
        n.links["mttr_hours"] = 8.0
    else:
        n.add("Line", "good", bus0="mv", bus1="it", s_nom=30.0, x=0.1, r=0.0)
    return n


def test_a_way_without_loss_that_can_fail_does_not_hide_the_poorer_one():
    """GK A2 (14)."""
    [part] = _losses(_two_ways("link", rate=0.01)).parts
    assert np.allclose(part.into, 1.0) and np.allclose(part.worst[0], 0.9)
    # What can't fail in the study joins its ends.
    assert _losses(_two_ways("link", rate=0.0)) is None
    assert _losses(_two_ways("link", rate=float("nan"))) is None
    assert _losses(_two_ways("line", rate=None)) is None
    # As a feeder of a section that must stay on it counts as out without data.
    n = _two_ways("link", rate=float("nan"))
    n.buses["eh_critical"] = n.buses.index == "it"
    assert _losses(n).parts[0].worst is not None


def test_a_way_without_loss_that_can_fail_joins_where_no_poorer_one_stands_beside_it():
    n = _site(("feeder", "mv", "it", {"efficiency": 0.95}))
    n.add("Bus", "far", carrier="AC")
    n.add(
        "Link", "good", bus0="it", bus1="far", p_nom=30.0, p_min_pu=-1.0, carrier="AC"
    )
    n.links["outage_rate_value"], n.links["mttr_hours"] = [float("nan"), 0.01], 8.0
    [part] = _losses(n).parts
    assert part.buses == {"it", "far"} and part.worst is None


@pytest.mark.parametrize("mw, hides", [(2.0, True), (10.0, True), (10.6, False)])
def test_a_way_without_loss_that_is_too_small_does_not_hide_the_poorer_one(mw, hides):
    """Second pass (18). The load of 10 MW stands behind another feeder of 95 %, so 10.53 MW have to come in."""
    n = _site(
        ("poor", "mv", "it", {"efficiency": 0.9}),
        ("next", "it", "far", {"efficiency": 0.95}),
        loads=(("far", 10.0),),
    )
    n.add("Line", "good", bus0="mv", bus1="it", s_nom=mw, x=0.1, r=0.0)
    parts = _losses(n).parts
    assert any(p.worst is not None for p in parts) is hides
    if hides:
        assert np.allclose(parts[-1].worst[0], 0.9)


def _grid(side, hours, changing=False):
    """``side`` x ``side`` buses, each joined to its neighbours; supply and load in opposite corners."""
    n = pypsa.Network(snapshots=pd.date_range("2030-01-01", periods=hours, freq="h"))
    at = [(i, j) for i in range(side) for j in range(side)]
    n.add("Bus", [f"{i}/{j}" for i, j in at], carrier="AC", v_nom=10.0)
    ends = [(f"{i}/{j}", f"{i + 1}/{j}") for i, j in at if i + 1 < side]
    ends += [(f"{i}/{j}", f"{i}/{j + 1}") for i, j in at if j + 1 < side]
    names = [f"w{k}" for k in range(len(ends))]
    a, b = zip(*ends)
    if changing:
        n.add("Link", names, bus0=a, bus1=b, p_nom=100.0, p_min_pu=-1.0)
        eff = np.random.default_rng(1).uniform(0.97, 0.99, (hours, len(names)))
        n.links_t["efficiency"] = pd.DataFrame(eff, n.snapshots, names)
    else:
        n.add("Line", names, bus0=a, bus1=b, s_nom=100.0, r=0.01, x=0.1)
    return n, {"0/0": 10.0}, {f"{side - 1}/{side - 1}": 5.0}


@pytest.mark.parametrize("changing", [False, True])
def test_a_grid_of_400_buses_with_a_year_of_hours_takes_seconds(changing):
    """The figures are read under the lock on the network. Before, this took hours."""
    import time

    n, supply, demand = _grid(20, 8760, changing)
    start = time.perf_counter()
    found = site_losses(n, list(n.buses.index), supply, demand)
    assert time.perf_counter() - start < 30.0  # 3 s here; room for a busy machine
    assert (found.meshes, found.wide) == (((), (400,)) if changing else ((400,), ()))


def test_past_the_limit_the_upper_end_counts_at_least_as_much(monkeypatch):
    from services.adequacy import losses
    from services.adequacy.lossy_run import loss_notes

    n, supply, demand = _grid(4, 6, changing=True)
    [exact] = site_losses(n, list(n.buses.index), supply, demand).parts
    monkeypatch.setattr(losses, "MOST_EFFORT", 0.0)
    found = site_losses(n, list(n.buses.index), supply, demand)
    [bound] = found.parts
    assert (found.meshes, found.wide) == ((), (16,))
    for less, more in zip(bound.worst, exact.worst):
        assert np.all((0.0 < less) & (less < more))
    [said] = [x for x in loss_notes(found, None) if "a grid of 16 buses" in x]
    assert "at least as much as any way can lose" in said


@pytest.mark.parametrize("seed", range(20))
def test_both_ways_through_a_grid_find_the_same(seed):
    from services.adequacy.losses import _walk, _walk_by_step

    rng = np.random.default_rng(seed)
    parts = [f"p{k}" for k in range(12)]
    ways = [(a, b) for a in parts for b in parts if a != b and rng.random() < 0.3]
    share = rng.uniform(0.9, 1.0, (len(ways), 5)) * (rng.random((len(ways), 5)) < 0.7)
    one = _walk(parts, ways, share, "p0")
    other = _walk_by_step(parts, ways, share, "p0")
    assert all(np.allclose(one[b], other[b], atol=1e-12) for b in parts)
