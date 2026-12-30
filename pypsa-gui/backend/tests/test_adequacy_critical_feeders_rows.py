"""``critical_feeders.critical_feeder_rows``: which Links feed a must-stay-on
bus, and how each pocket is modelled (walkthrough 2026-11-17 issue 02; GK A
F5, F6'). Killing the mutants the hub-level tests leave alive."""

from __future__ import annotations

import pytest

from services.adequacy.critical_feeders import (
    COMPOSED,
    NO_OUTAGE_DATA,
    UNSAMPLED,
    certification_note,
    critical_feeder_rows,
)
from tests.test_energy_hub_critical_feeder import (
    _hub_with_one_critical_feeder,
    _with_backup,
)


def _rows(n):
    return critical_feeder_rows(
        n, hub_buses=["island", "crit"], import_links=["import_poc"]
    )


def _by_name(rows):
    return {r["name"]: r for r in rows}


def test_a_composed_feeder_is_neither_bounded_nor_chained():
    (r,) = _rows(_hub_with_one_critical_feeder())
    assert (r["name"], r["model"]) == ("crit_feeder", COMPOSED)
    assert r["chained"] is False and r["upper_bound"] is False
    assert r["q"] == 0.01 and r["mttr_hours"] == 8.0


def test_own_units_bound_the_pocket_and_say_so():
    (r,) = _rows(_with_backup(_hub_with_one_critical_feeder()))
    assert (r["model"], r["chained"], r["upper_bound"]) == (UNSAMPLED, False, True)
    assert "units of its own" in r["reason"]


@pytest.mark.parametrize(
    "p_nom, extendable, model",
    [
        (0.0, False, COMPOSED),  # a 0 MW unit is no supply
        (0.0, True, UNSAMPLED),  # an extendable one may be built
    ],
)
def test_a_unit_counts_as_supply_when_it_has_or_can_get_capacity(
    p_nom, extendable, model
):
    n = _with_backup(_hub_with_one_critical_feeder())
    n.generators.at["crit_backup", "p_nom"] = p_nom
    n.generators.at["crit_backup", "p_nom_extendable"] = extendable
    assert _rows(n)[0]["model"] == model


def test_an_extendable_store_counts_as_supply():
    n = _hub_with_one_critical_feeder()
    n.add("Store", "crit_store", bus="crit", e_nom=0.0, e_nom_extendable=True)
    assert _rows(n)[0]["model"] == UNSAMPLED


def _reversed(n, *, p_min_pu, p_nom=20.0):
    """The feeder drawn from the pocket to the hub: it feeds the pocket only
    when it can run backwards."""
    n.links.at["crit_feeder", "bus0"] = "crit"
    n.links.at["crit_feeder", "bus1"] = "island"
    n.links.at["crit_feeder", "p_min_pu"] = p_min_pu
    n.links.at["crit_feeder", "p_nom"] = p_nom
    return n


def test_a_reversed_link_that_runs_backwards_is_a_feeder():
    rows = _rows(_reversed(_hub_with_one_critical_feeder(), p_min_pu=-1.0))
    assert [r["name"] for r in rows] == ["crit_feeder"]


def test_a_reversed_link_that_cannot_deliver_is_not_a_feeder():
    assert _rows(_reversed(_hub_with_one_critical_feeder(), p_min_pu=0.0)) == []


def test_a_reversed_link_of_0_mw_is_named_as_without_capacity():
    # E4-06: it was left out without a word, and the bus with it.
    n = _reversed(_hub_with_one_critical_feeder(), p_min_pu=-1.0, p_nom=0.0)
    assert [(r["name"], r["model"]) for r in _rows(n)] == [
        ("crit_feeder", "no_capacity")
    ]


@pytest.mark.parametrize(
    "extendable, model", [(False, "no_capacity"), (True, "composed")]
)
def test_a_0_mw_feeder_feeds_only_if_it_can_be_built(extendable, model):
    n = _hub_with_one_critical_feeder()
    n.links.at["crit_feeder", "p_nom"] = 0.0
    n.links.at["crit_feeder", "p_nom_extendable"] = extendable
    assert [r["model"] for r in _rows(n)] == [model]


@pytest.mark.parametrize(
    "rate, mttr",
    [
        (float("nan"), 8.0),
        (1.5, 8.0),
        (-0.1, 8.0),
        (0.01, 0.0),
        (0.01, float("nan")),
        (0.01, float("inf")),
    ],
)
def test_unusable_outage_data_is_named_not_composed(rate, mttr):
    n = _hub_with_one_critical_feeder()
    n.links.at["crit_feeder", "outage_rate_value"] = rate
    n.links.at["crit_feeder", "mttr_hours"] = mttr
    (r,) = _rows(n)
    assert (r["name"], r["model"], r["buses"]) == (
        "crit_feeder",
        NO_OUTAGE_DATA,
        ["crit"],
    )
    # GK R2: an unread rate is taken as 1, so the pocket is a bound of every
    # loaded hour, not a link that never fails.
    assert (r["q"], r["mttr_hours"], r["pocket_unavailability"]) == (None, None, 1.0)
    assert (r["upper_bound"], r["chained"]) == (True, False)
    assert r["feeders"] == ["crit_feeder"] and r["no_data_feeders"] == ["crit_feeder"]
    assert "not known" in r["reason"] and "never" not in r["reason"]


def test_the_import_link_is_never_a_feeder():
    # The import Link with outage data is sampled by the MC, not composed here.
    n = _hub_with_one_critical_feeder()
    n.links.at["import_poc", "outage_rate_value"] = 0.05
    n.links.at["import_poc", "mttr_hours"] = 8.0
    assert set(_by_name(_rows(n))) == {"crit_feeder"}


def test_a_link_leaving_the_hub_is_not_internal():
    n = _hub_with_one_critical_feeder()
    n.add("Bus", "outside", carrier="AC")
    n.add("Link", "export", bus0="crit", bus1="outside", p_nom=5.0)
    n.links.at["export", "outage_rate_value"] = float("nan")
    n.links.at["export", "mttr_hours"] = float("nan")
    assert set(_by_name(_rows(n))) == {"crit_feeder"}


def _second_path(n, *, rate):
    """A second Link from the hub into the pocket, with or without data."""
    n.add("Link", "crit_feeder_2", bus0="island", bus1="crit", p_nom=20.0)
    n.links.at["crit_feeder_2", "outage_rate_value"] = rate
    n.links.at["crit_feeder_2", "mttr_hours"] = 8.0
    return n


def test_a_no_data_link_beside_a_usable_feeder_bounds_the_pocket_naming_both():
    # GK R2: the no-data Link's rate is taken as 1, so the pocket is cut off
    # whenever the usable feeder is out: a bound of u = 0.01 × 1, both named.
    # An unrelated no-data Link elsewhere in the hub is not on the pocket's path.
    n = _second_path(_hub_with_one_critical_feeder(), rate=float("nan"))
    n.add("Bus", "aux", carrier="AC")
    n.add("Link", "aux_link", bus0="island", bus1="aux", p_nom=5.0)
    n.links.at["aux_link", "outage_rate_value"] = float("nan")
    n.links.at["aux_link", "mttr_hours"] = float("nan")
    rows = critical_feeder_rows(
        n, hub_buses=["island", "crit", "aux"], import_links=["import_poc"]
    )
    assert [(r["name"], r["model"]) for r in rows] == [
        ("crit_feeder", UNSAMPLED),
        ("crit_feeder_2", NO_OUTAGE_DATA),
    ]
    a, b = rows
    assert (a["q"], b["q"]) == (0.01, None)
    for r in rows:
        assert r["feeders"] == ["crit_feeder", "crit_feeder_2"]
        assert r["no_data_feeders"] == ["crit_feeder_2"]
        assert r["pocket_unavailability"] == pytest.approx(0.01)
        assert (r["upper_bound"], r["chained"], r["buses"]) == (True, False, ["crit"])


def test_two_no_data_links_in_parallel_bound_every_loaded_hour():
    n = _second_path(_hub_with_one_critical_feeder(), rate=float("nan"))
    n.links.at["crit_feeder", "outage_rate_value"] = float("nan")
    rows = _rows(n)
    assert [(r["name"], r["model"]) for r in rows] == [
        ("crit_feeder", NO_OUTAGE_DATA),
        ("crit_feeder_2", NO_OUTAGE_DATA),
    ]
    assert all(r["pocket_unavailability"] == 1.0 and r["upper_bound"] for r in rows)


def test_a_dead_end_no_data_link_at_the_pocket_does_not_chain_it():
    # A two-way no-data Link from the critical bus to a bus with no supply
    # cuts nothing off: the pocket stays composed on its one usable feeder.
    n = _hub_with_one_critical_feeder()
    n.add("Bus", "aux", carrier="AC")
    n.add("Load", "aux_load", bus="aux", p_set=1.0)
    n.add("Link", "aux_link", bus0="crit", bus1="aux", p_nom=5.0, p_min_pu=-1.0)
    n.links.at["aux_link", "outage_rate_value"] = float("nan")
    n.links.at["aux_link", "mttr_hours"] = float("nan")
    rows = critical_feeder_rows(
        n, hub_buses=["island", "crit", "aux"], import_links=["import_poc"]
    )
    assert [(r["name"], r["model"], r["chained"]) for r in rows] == [
        ("crit_feeder", COMPOSED, False)
    ]


def test_a_no_data_link_behind_a_usable_one_on_a_supply_path_is_named():
    # GK R2': lk (island -> X) is on the path island-X-Y-crit; X and Y have
    # no supply once lk is taken as out, so o2 feeds nothing: u = 0.01 × 1 × 1.
    from tests.test_energy_hub_critical_feeder import _mixed_paths

    n = _mixed_paths(_hub_with_one_critical_feeder())
    rows = critical_feeder_rows(
        n, hub_buses=["island", "crit", "X", "Y"], import_links=["import_poc"]
    )
    assert [(r["name"], r["model"]) for r in rows] == [
        ("crit_feeder", UNSAMPLED),
        ("lk", NO_OUTAGE_DATA),
        ("o1", NO_OUTAGE_DATA),
        ("o2", NO_OUTAGE_DATA),
    ]
    for r in rows:
        assert r["pocket_buses"] == ["crit"] and r["chained"] is False
        assert r["upper_bound"] is True
        assert r["no_data_feeders"] == ["lk", "o1", "o2"]
        assert r["pocket_unavailability"] == pytest.approx(0.01)


def test_a_dead_end_no_data_link_off_a_supplied_bus_is_not_cut():
    # A two-way no-data spur from the island to a bus with no supply and no
    # critical bus beyond it lies on no supply-to-critical path.
    n = _hub_with_one_critical_feeder()
    n.add("Bus", "aux", carrier="AC")
    n.add("Link", "spur", bus0="island", bus1="aux", p_nom=5.0, p_min_pu=-1.0)
    n.links.at["spur", "outage_rate_value"] = float("nan")
    n.links.at["spur", "mttr_hours"] = float("nan")
    rows = critical_feeder_rows(
        n, hub_buses=["island", "crit", "aux"], import_links=["import_poc"]
    )
    assert [(r["name"], r["model"]) for r in rows] == [("crit_feeder", COMPOSED)]


def test_a_no_data_link_inside_a_pocket_is_cut_too():
    # island -> crit (usable) -> crit_b (no data): crit_b is lost whenever the
    # no-data Link is out, so it is not merged into crit's composed pocket.
    n = _hub_with_one_critical_feeder()
    n.add("Bus", "crit_b", carrier="AC")
    n.buses.at["crit_b", "eh_critical"] = True
    n.add("Load", "crit_b_load", bus="crit_b", p_set=1.0)
    n.add("Link", "crit_b_link", bus0="crit", bus1="crit_b", p_nom=5.0)
    n.links.at["crit_b_link", "outage_rate_value"] = float("nan")
    n.links.at["crit_b_link", "mttr_hours"] = float("nan")
    rows = _by_name(
        critical_feeder_rows(
            n, hub_buses=["island", "crit", "crit_b"], import_links=["import_poc"]
        )
    )
    assert rows["crit_feeder"]["model"] == COMPOSED
    assert rows["crit_feeder"]["pocket_buses"] == ["crit"]
    assert rows["crit_b_link"]["model"] == NO_OUTAGE_DATA
    assert rows["crit_b_link"]["buses"] == ["crit_b"]


def test_a_no_data_link_elsewhere_is_not_named():
    # An unrelated internal Link without data cuts nothing off.
    n = _hub_with_one_critical_feeder()
    n.add("Bus", "aux", carrier="AC")
    n.add("Load", "aux_load", bus="aux", p_set=1.0)
    n.add("Link", "aux_link", bus0="island", bus1="aux", p_nom=5.0)
    n.links.at["aux_link", "outage_rate_value"] = float("nan")
    n.links.at["aux_link", "mttr_hours"] = float("nan")
    rows = critical_feeder_rows(
        n, hub_buses=["island", "crit", "aux"], import_links=["import_poc"]
    )
    assert set(_by_name(rows)) == {"crit_feeder"}


def test_a_chained_pocket_is_flagged_and_not_bounded():
    n = _hub_with_one_critical_feeder()
    n.add("Bus", "mid", carrier="AC")
    n.links.at["crit_feeder", "bus0"] = "mid"
    n.add("Link", "mid_feeder", bus0="island", bus1="mid", p_nom=20.0)
    n.links.at["mid_feeder", "outage_rate_value"] = 0.01
    n.links.at["mid_feeder", "mttr_hours"] = 8.0
    _with_backup(n)  # units of its own do not make a chained pocket bounded
    rows = critical_feeder_rows(
        n, hub_buses=["island", "mid", "crit"], import_links=["import_poc"]
    )
    r = _by_name(rows)["crit_feeder"]
    assert (r["model"], r["chained"], r["upper_bound"]) == (UNSAMPLED, True, False)
    assert "chained" in r["reason"]


def test_the_certification_note_states_a_bound_only_once_it_is_computed():
    row = {"name": "f", "model": UNSAMPLED, "buses": ["h"], "upper_bound": True}
    assert "at most" not in certification_note([{**row, "lole_h": None}])
    assert "f at most 43.8 h/yr" in certification_note([{**row, "lole_h": 43.8}])
    composed = {**row, "name": "c", "model": COMPOSED, "upper_bound": False}
    chained = {**row, "name": "g", "upper_bound": False, "lole_h": None}
    note = certification_note([{**composed, "lole_h": 87.6}, chained])
    assert "not simulated for g" in note and "at most" not in note


def test_the_note_says_a_no_data_rate_is_unknown_not_never_failing():
    row = {
        "name": "nd",
        "model": NO_OUTAGE_DATA,
        "buses": ["h"],
        "upper_bound": True,
        "lole_h": 8760.0,
    }
    note = certification_note([row])
    assert "nd" in note and "outage rate is not known" in note
    assert "8.76e+03 h/yr" in note or "8760 h/yr" in note
    assert "never failing" not in note and "only path" not in note


def test_each_bounded_row_states_its_own_reason():
    # The note's reason follows the row's model: an unread rate is taken as
    # certain, a bus with its own units has them left out.
    nd = {
        "name": "nd",
        "model": NO_OUTAGE_DATA,
        "buses": ["h"],
        "upper_bound": True,
        "lole_h": 1.0,
    }
    un = {**nd, "name": "un", "model": UNSAMPLED}
    assert "nd at most 1 h/yr (upper bound: its outage rate taken as certain)" in (
        certification_note([nd])
    )
    assert "un at most 1 h/yr (upper bound: h's own units not counted)" in (
        certification_note([un])
    )


def test_a_pocket_with_own_units_and_an_unread_feeder_names_both_reasons():
    from services.adequacy.critical_feeders import Pocket, _why_bound

    both = Pocket(
        buses=["h"], feeders=["f"], u=1.0, bound=True, no_data=["f"], own_units=True
    )
    assert _why_bound(both) == (
        "upper bound: f's outage rate is not known and is taken as certain; "
        "h's own units not counted"
    )
    unread = Pocket(buses=["h"], feeders=["f"], u=1.0, bound=True, no_data=["f"])
    assert "own units" not in _why_bound(unread)


def test_the_loop_note_names_a_no_data_feeder_of_a_bounded_pocket():
    from services.adequacy.critical_feeders import loop_note

    n = _second_path(_hub_with_one_critical_feeder(), rate=float("nan"))
    note = loop_note(_rows(n))
    assert "crit_feeder, crit_feeder_2" in note


def test_the_loop_note_names_an_unread_feeder_of_a_chained_pocket():
    # A chained pocket's unread feeder is neither composed, unsampled nor
    # bounded; only ``chained`` puts it in the copper-plate caveat.
    from services.adequacy.critical_feeders import loop_note

    row = {"name": "nd", "model": NO_OUTAGE_DATA, "chained": True, "upper_bound": False}
    assert "nd" in loop_note([row])


def _stage_rows(monkeypatch, nyears):
    """``eh_stages._critical_pockets`` on two pockets of its own, a no-data
    feeder of the bounded one, and a no-data row in no pocket: each row gets
    its own pocket's figures per year."""
    from types import SimpleNamespace

    import numpy as np

    from services.adequacy import critical_feeders as cf
    from services.adequacy import eh_stages

    pockets = [
        cf.Pocket(["a"], ["fa"], 0.1, np.ones(10)),
        cf.Pocket(["b"], ["fb", "fc"], 0.2, np.full(10, 2.0), bound=True),
    ]
    monkeypatch.setattr(cf, "pocket_series", lambda *a, **k: pockets)
    rows = [
        {"name": "fa", "model": COMPOSED, "lole_h": None, "eue_mwh": None},
        {"name": "fb", "model": UNSAMPLED, "lole_h": None, "eue_mwh": None},
        {"name": "fc", "model": NO_OUTAGE_DATA, "lole_h": None, "eue_mwh": None},
        {"name": "fd", "model": NO_OUTAGE_DATA, "lole_h": None, "eue_mwh": None},
    ]
    scope = SimpleNamespace(
        critical_feeders=rows,
        critical_feeder_mw={},
        critical_back_mw={},
        critical_net=None,
    )
    inputs = SimpleNamespace(nyears=nyears, weights=np.ones(10))
    assert eh_stages._critical_pockets(None, scope, inputs, cfg=None) == pockets
    return _by_name(rows)


def test_each_feeder_row_gets_its_own_pockets_figures_per_year(monkeypatch):
    r = _stage_rows(monkeypatch, 2.0)
    assert (r["fa"]["lole_h"], r["fa"]["eue_mwh"]) == pytest.approx((0.5, 0.5))
    assert (r["fb"]["lole_h"], r["fb"]["eue_mwh"]) == pytest.approx((1.0, 2.0))
    assert (r["fc"]["lole_h"], r["fc"]["eue_mwh"]) == pytest.approx((1.0, 2.0))
    assert (r["fd"]["lole_h"], r["fd"]["eue_mwh"]) == (None, None)


@pytest.mark.parametrize("nyears", [0.0, None])
def test_no_horizon_leaves_the_figures_unstated(monkeypatch, nyears):
    r = _stage_rows(monkeypatch, nyears)
    assert all(v["lole_h"] is None and v["eue_mwh"] is None for v in r.values())


def test_a_pocket_reads_its_load_per_snapshot_not_its_flat_set_point():
    # Load only in the first half of the hours: the pocket can be short only
    # then. The flat p_set (10 MW) would claim every hour.
    from services.adequacy.critical_feeders import pocket_series

    n = _hub_with_one_critical_feeder()
    half = len(n.snapshots) // 2
    series = [10.0] * half + [0.0] * (len(n.snapshots) - half)
    n.loads_t.p_set["hospital"] = series
    (p,) = pocket_series(n, _rows(n), demand_scaled_in_place=True)
    assert list(p.load) == series


def test_a_link_without_data_is_on_a_path_where_a_walk_over_every_path_finds_it():
    """Against every simple path of 300 random small sites, some buses supplied and critical at once."""
    import itertools
    import random
    from types import SimpleNamespace

    import networkx as nx
    import pandas as pd

    from services.adequacy.critical_feeders import _on_supply_paths

    draw = random.Random(1)
    buses = [f"b{i}" for i in range(6)]
    hits = 0
    for _ in range(300):
        pairs = draw.choices(
            list(itertools.combinations_with_replacement(buses, 2)), k=8
        )
        links = pd.DataFrame(
            pairs, columns=["bus0", "bus1"], index=[f"l{i}" for i in range(8)]
        )
        no_data = draw.sample(list(links.index), 3)
        supplied, crit = (set(draw.sample(buses, draw.randint(0, 2))) for _ in range(2))
        g = nx.MultiGraph()
        g.add_nodes_from(buses)
        for name, (a, b) in zip(links.index, pairs):
            g.add_edge(a, b, key=name)
        want = {
            lk: {
                c
                for c in crit
                for s in supplied - {c}
                for path in nx.all_simple_edge_paths(g, s, c)
                if lk in {key for _a, _b, key in path}
            }
            for lk in no_data
        }
        n = SimpleNamespace(links=links, lines=None, transformers=None)
        assert _on_supply_paths(n, buses, set(), no_data, supplied, crit) == want
        hits += sum(map(len, want.values()))
    assert hits > 50
    assert _on_supply_paths(n, buses, set(), [], supplied, crit) == {}
