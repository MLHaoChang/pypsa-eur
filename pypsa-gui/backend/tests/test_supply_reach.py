"""When a branch is open and which buses reach a load, hour by hour (E4-38, E1-31)."""

from __future__ import annotations

import networkx as nx
import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.supply_reach import open_hours, reach, way_mw


def _net(hours=4, buses=("wind", "mid", "site")):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    for b in buses:
        n.add("Bus", b, carrier="AC")
    return n


def _hours(mask):
    return np.flatnonzero(mask).tolist()


def test_a_supply_reaches_the_load_only_while_the_cable_is_open():
    n = _net()
    n.add("Link", "cable", bus0="wind", bus1="mid", p_nom=70, p_max_pu=[1, 0, 0.5, 0])
    n.add("Line", "tie", bus0="mid", bus1="site", s_nom=100, x=0.1)
    got = reach(n, ["site"])
    assert {b: _hours(m) for b, m in got.items()} == {
        "wind": [0, 2],
        "mid": [0, 1, 2, 3],
        "site": [0, 1, 2, 3],
    }


def test_a_target_reaches_itself_with_every_branch_shut():
    n = _net()
    n.add("Link", "cable", bus0="wind", bus1="site", p_nom=70, p_max_pu=0.0)
    got = reach(n, ["site", "wind"])
    assert got["site"].all() and got["wind"].all() and not got["mid"].any()


def test_a_bus_can_be_a_target_in_some_hours_only():
    n = _net()
    n.add("Line", "tie", bus0="wind", bus1="site", s_nom=1, x=0.1)
    got = reach(n, {"site": np.array([True, False, False, True])})
    assert _hours(got["wind"]) == [0, 3]


def test_hours_that_never_meet_make_no_path():
    n = _net()
    n.add("Link", "a", bus0="wind", bus1="mid", p_nom=1, p_max_pu=[1, 1, 0, 0])
    n.add("Link", "b", bus0="mid", bus1="site", p_nom=1, p_max_pu=[0, 0, 1, 1])
    assert not reach(n, ["site"])["wind"].any()


@pytest.mark.parametrize(
    "comp, frame", [("Line", "lines"), ("Transformer", "transformers")]
)
def test_a_line_or_transformer_is_shut_where_its_rating_is_zero(comp, frame):
    n = _net()
    n.add(comp, "t", bus0="wind", bus1="site", s_nom=50, x=0.1, s_max_pu=[1, 0, 1, 1])
    assert {w: _hours(m) for w, m in open_hours(n, frame, "t").items()} == {
        ("wind", "site"): [0, 2, 3],
        ("site", "wind"): [0, 2, 3],
    }
    getattr(n, frame).at["t", "s_nom"] = 0.0
    assert open_hours(n, frame, "t") == {}


@pytest.mark.parametrize(
    "comp, frame, nom",
    [
        ("Line", "lines", "s_nom"),
        ("Transformer", "transformers", "s_nom"),
        ("Link", "links", "p_nom"),
    ],
)
def test_an_extendable_branch_counts_at_its_chosen_size_or_at_the_largest_it_may_get(
    comp, frame, nom
):
    n = _net()
    n.add(
        comp,
        "t",
        bus0="wind",
        bus1="site",
        **{f"{nom}_extendable": True, f"{nom}_max": 30.0},
        **({} if comp == "Link" else {"x": 0.1}),
    )
    df = getattr(n, frame)
    assert (
        way_mw(n, frame, "t")["wind", "site"].tolist() == [30.0] * 4
    )  # not solved yet
    n._objective = 1.0
    getattr(n, f"{frame}_t")["p0"] = pd.DataFrame(0.0, n.snapshots, ["t"])
    df.at["t", f"{nom}_opt"] = 0.0
    assert way_mw(n, frame, "t") == {}  # the solve built none
    assert way_mw(n, frame, "t", planning=True)["wind", "site"][0] == 30.0
    df.at["t", f"{nom}_opt"] = 12.0
    assert way_mw(n, frame, "t")["wind", "site"][0] == 12.0
    df.at["t", f"{nom}_max"] = 0.0
    assert way_mw(n, frame, "t", planning=True) == {}


def test_a_link_runs_back_only_with_a_minimum_below_zero():
    n = _net()
    n.add(
        "Link",
        "l",
        bus0="wind",
        bus1="site",
        p_nom=10,
        efficiency=0.5,
        p_min_pu=[0, -1, -0.5, 0],
    )
    got = way_mw(n, "links", "l")
    assert got["wind", "site"].tolist() == [10.0] * 4
    assert got["site", "wind"].tolist() == [
        0.0,
        5.0,
        2.5,
        0.0,
    ]  # drawn at bus1, PyPSA's reading


def test_a_port_with_a_negative_efficiency_draws_power_in():
    n = _net()
    n.add(
        "Link",
        "l",
        bus0="wind",
        bus1="site",
        bus2="mid",
        p_nom=10,
        efficiency=1.0,
        efficiency2=-0.2,
    )
    assert {w: mw[0] for w, mw in way_mw(n, "links", "l").items()} == {
        ("wind", "site"): 10.0,
        ("mid", "site"): 2.0,
    }


def test_a_way_with_an_unlimited_size_is_shut_where_its_limit_is_zero():
    n = _net()
    n.add(
        "Link",
        "l",
        bus0="wind",
        bus1="site",
        p_nom_extendable=True,
        p_nom_max=np.inf,
        p_max_pu=[1, 0, 1, 0],
    )
    assert _hours(open_hours(n, "links", "l")["wind", "site"]) == [0, 2]


def test_a_links_energization_schedule_shuts_it(monkeypatch):
    from services.adequacy import energization

    n = _net()
    n.add("Link", "l", bus0="wind", bus1="site", p_nom=10)
    monkeypatch.setattr(
        energization,
        "energization_mw",
        lambda n, link: np.array([0.0, 4.0, np.nan, 20.0]),
    )
    assert way_mw(n, "links", "l")["wind", "site"].tolist() == [0.0, 4.0, 10.0, 10.0]
    n.links.at["l", "p_nom"] = 0.0
    n.links.at["l", "p_nom_extendable"] = True
    n.links.at["l", "p_nom_max"] = 10.0
    assert (
        way_mw(n, "links", "l")["wind", "site"].tolist() == [10.0] * 4
    )  # the solve does not read it then


def test_a_branch_counts_from_the_period_it_is_built_in():
    n = pypsa.Network()
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [[2030, 2040], pd.date_range("2030-01-01", periods=2, freq="h")]
        )
    )
    n.investment_periods = [2030, 2040]
    for b in ("wind", "site"):
        n.add("Bus", b, carrier="AC")
    n.add(
        "Line",
        "tie",
        bus0="wind",
        bus1="site",
        s_nom=1,
        x=0.1,
        build_year=2040,
        lifetime=30,
    )
    assert _hours(reach(n, ["site"])["wind"]) == [2, 3]
    n.lines.at["tie", "active"] = False
    assert not reach(n, ["site"])["wind"].any()


def test_any_branch_can_be_left_out_by_component_and_name():
    n = _net()
    n.add("Link", "x", bus0="wind", bus1="site", p_nom=1)
    n.add("Line", "x", bus0="mid", bus1="site", s_nom=1, x=0.1)
    got = reach(n, ["site"], without=[("links", "x")])
    assert not got["wind"].any() and got["mid"].all()
    got = reach(n, ["site"], without=[("lines", "x")])
    assert got["wind"].all() and not got["mid"].any()


def test_a_path_may_cross_buses_of_any_carrier():
    n = _net()
    n.buses.at["mid", "carrier"] = "H2"
    n.add("Link", "electrolyser", bus0="wind", bus1="mid", p_nom=1, efficiency=0.7)
    n.add("Link", "cell", bus0="mid", bus1="site", p_nom=1, efficiency=0.5)
    assert reach(n, ["site"])["wind"].all()


@pytest.mark.parametrize("seed", range(30))
def test_random_networks_agree_with_a_graph_built_for_each_hour(seed):
    rng = np.random.default_rng(seed)
    buses = [f"b{i}" for i in range(int(rng.integers(2, 7)))]
    n = _net(6, buses)
    plain = {}
    for i in range(int(rng.integers(1, 9))):
        a, b = rng.choice(buses, 2, replace=False)
        limit = rng.integers(0, 2, 6).astype(float)
        if rng.random() < 0.5:
            n.add("Link", f"k{i}", bus0=a, bus1=b, p_nom=1, p_max_pu=limit)
            plain[f"k{i}"] = ([(a, b)], limit)
        else:
            n.add("Line", f"k{i}", bus0=a, bus1=b, s_nom=1, x=0.1, s_max_pu=limit)
            plain[f"k{i}"] = ([(a, b), (b, a)], limit)
    targets = set(rng.choice(buses, int(rng.integers(1, len(buses))), replace=False))
    got = reach(n, targets)
    for h in range(6):
        g = nx.DiGraph()
        g.add_nodes_from(buses)
        for edges, limit in plain.values():
            if limit[h]:
                g.add_edges_from(edges)
        want = {b for b in buses if b in targets or nx.descendants(g, b) & targets}
        assert {b for b in buses if got[b][h]} == want
