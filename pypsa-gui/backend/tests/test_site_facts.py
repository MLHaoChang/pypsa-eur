# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The site facts (package G, G1): what each load of a site is, from the template's own statement, never from a name.

Hand-listed per template, not read from ``SITE_LOADS``.
"""

from __future__ import annotations

import json
import pathlib
import sys
import types

import numpy as np
import pandas as pd
import pypsa
import pytest

from gridspine.ingest import campus
from gridspine.producers.campus import draft_campus
from services import site_facts as S
from services.adequacy import demand
from services.integrated_design import contracts as C

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "project_templates"))
import eh_site  # noqa: E402
import eh_templates as T  # noqa: E402

from tests._year_base import build_for_solve  # noqa: E402

DC = {"it_load": "it", "cooling": "cooling", "offices": "offices"}
ISLAND = {"residential": "residential", "hospital_load": "hospital"}
HUB = {"process_load": "process", "electrolyser": "electrolysis"}
NEW = {f"electrolyser_new_{y}": "electrolysis" for y in (2027, 2030, 2035)}
KINDS = {
    "eh_datacenter": DC,
    "eh_datacenter_staged": DC,
    "eh_microgrid": ISLAND,
    "eh_microgrid_staged": ISLAND,
    "eh_h2_hub": HUB,
    "eh_h2_hub_staged": HUB | NEW,
    "eh_ammonia_staged": HUB | NEW | {"haber_bosch": "process"},
    "eh_concentrator_staged": dict.fromkeys(
        ("crusher", "mill_1", "mill_2", "mill_3", "flotation", "flotation_2035"),
        "process",
    )
    | {"site_services": "other"},
    "eh_ipp_hybrid": {},
}


def _marker(tid):
    return json.loads(
        (HERE / "project_templates" / tid / "eh_template.json").read_text()
    )


def _sized(n):
    """``n`` with a size for every element it would build, so that a draft holds each of them (no solve)."""
    for table, col in (("generators", "p_nom"), ("links", "p_nom"), ("storage_units", "p_nom"), ("stores", "e_nom")):  # fmt: skip
        df = getattr(n, table)
        df[f"{col}_opt"] = df[col].where(df[col] > 0, 5.0)
    return n


@pytest.fixture(scope="module")
def networks():
    return {}


def _network(networks, tid):
    if tid not in networks:
        networks[tid] = _sized(build_for_solve(T, tid))
    return networks[tid]


def test_every_template_is_listed_here():
    assert set(KINDS) == set(T.BUILDERS)


def test_the_kinds_are_the_campus_files():
    assert S.LOAD_KINDS == campus.LOAD_KINDS


@pytest.mark.parametrize("tid", sorted(KINDS))
def test_each_electrical_load_of_a_template_has_its_kind(networks, tid):
    n = _network(networks, tid)
    units = draft_campus(n).spec["campus"]["units"]
    loads = {u: d["pypsa_name"] for u, d in units.items() if d["kind"] == "load"}
    assert set(loads.values()) == set(KINDS[tid])
    assert _kinds(_marker(tid), n, units) == {
        u: KINDS[tid][name] for u, name in loads.items()
    }


@pytest.mark.parametrize("tid", sorted(set(KINDS) - {"eh_ipp_hybrid"}))
def test_a_project_made_before_the_block_reads_its_templates(networks, tid):
    n, marker = _network(networks, tid), _marker(tid)
    old = {k: v for k, v in marker.items() if k != "site"}
    new, before = S.load_facts(marker, n), S.load_facts(old, n)
    assert [(f.name, f.kind, f.critical) for f in before] == [
        (f.name, f.kind, f.critical) for f in new
    ]
    assert {f.kind_source for f in new if f.kind} == {S.PROJECT}
    assert {f.kind_source for f in before if f.kind} == {S.TEMPLATE}
    assert {f.kind_source for f in before if not f.kind} <= {None}


def _net(loads=(), links=(), periods=()):
    n = pypsa.Network()
    n.add("Bus", "b")
    if periods:
        n.set_investment_periods(list(periods))
    for x in loads:
        n.add("Load", x, bus="b")
    for x in links:
        n.add("Link", x, bus0="b", bus1="b")
    return n


def _kinds(marker, n, units):
    return S.kinds_of_units(S.kinds_by_name(marker, n), units)


def _unit(name, **more):
    return {"kind": "load", "pypsa_name": name, **more}


def test_a_load_the_user_renamed_or_added_is_not_stated():
    n = _net(["it_load_2", "server_hall"])
    units = {"A": _unit("it_load_2"), "B": _unit("server_hall")}
    assert _kinds(_marker("eh_datacenter"), n, units) == {}
    assert {f.kind for f in S.load_facts(_marker("eh_datacenter"), n)} == {None}


def test_a_name_that_is_a_load_and_a_link_is_not_stated():
    n = _net(["electrolyser", "process_load"], ["electrolyser"])
    units = {"E": _unit("electrolyser"), "P": _unit("process_load")}
    assert _kinds(_marker("eh_h2_hub"), n, units) == {"P": "process"}


def test_a_load_named_as_a_stated_link_is_not_stated():
    n = _net(["electrolyser"])
    assert _kinds(_marker("eh_h2_hub"), n, {"E": _unit("electrolyser")}) == {}


def test_a_link_named_as_a_stated_load_is_not_stated():
    n = _net(links=["it_load"])
    assert S.load_facts(_marker("eh_datacenter"), n) == ()


def test_every_part_of_a_split_load_gets_its_kind_whatever_the_file_says():
    units = {
        "IT1": _unit("it_load", pypsa_share=0.5),
        "IT2": _unit("it_load", pypsa_share=0.3),
        "IT3": _unit("it_load", pypsa_share=0.2, load_kind="other"),
        "UPS": {"kind": "ups", "pypsa_name": "it_load"},
    }
    assert _kinds(_marker("eh_datacenter"), _net(["it_load"]), units) == {
        "IT1": "it",
        "IT2": "it",
        "IT3": "it",
    }


def test_a_unit_that_names_no_element_gets_no_kind():
    n = _net(["it_load"])
    units = {"A": {"kind": "load"}, "B": _unit(["it_load"]), "C": _unit("gone"), "D": 3}
    assert _kinds(_marker("eh_datacenter"), n, units) == {}


def test_the_year_in_a_name_is_one_of_the_projects_own_periods():
    n = _net(links=["electrolyser_new_2031", "electrolyser_new_2032"], periods=[2031])
    assert S.load_facts(_marker("eh_h2_hub_staged"), n) == (
        S.LoadFact("Link", "electrolyser_new_2031", "electrolysis", S.PROJECT),
    )


def test_the_generic_site_and_an_imported_network_state_nothing():
    p = eh_site.site_params({})
    n = eh_site.build_eh_site(p)
    for marker in (eh_site.template_meta(p), None):
        assert {(f.name, f.kind) for f in S.load_facts(marker, n)} == {
            ("critical_load", None),
            ("general_load", None),
        }


@pytest.mark.parametrize(
    "marker",
    [
        [],
        {},
        {"id": 3},
        {"id": "../eh_datacenter"},
        {"id": "no_such_template"},
        {"id": "eh_datacenter", "site": None, "x": 1} | {"id": "gone"},
        {"id": "eh_datacenter", "site": []},
        {"id": "eh_datacenter", "site": {"loads": 1}},
        {"site": {"loads": [{"component": ["Load"], "name": "it_load", "kind": "it"}]}},
        {
            "site": {
                "loads": [
                    3,
                    {"component": "Load", "name": "it_load", "kind": "server"},
                    {"component": "Bus", "name": "it_load", "kind": "it"},
                    {"component": "Load", "name": 1, "kind": "it"},
                ]
            }
        },
    ],
)
def test_a_marker_that_cannot_be_read_states_nothing(marker):
    assert S.load_facts(marker, _net(["it_load"])) == (
        S.LoadFact("Load", "it_load", None),
    )


def test_the_rows_that_cannot_be_read_are_one_line_in_the_log(caplog):
    rows = [3, 4, {"component": "Load", "name": "it_load", "kind": "it"}]
    (fact,) = S.load_facts({"site": {"loads": rows}}, _net(["it_load"]))
    assert fact.kind == "it"
    (record,) = [r for r in caplog.records if r.name == S.__name__]
    assert record.getMessage().endswith("left out: 2")


def test_the_reader_names_no_template():
    text = (HERE / "services" / "site_facts.py").read_text()
    assert not [tid for tid in KINDS if tid in text]


# --- the facts of the network ------------------------------------------------------------

#: The grid, the critical loads and whether it is a generating plant, hand-listed.
FACTS = {
    "eh_ammonia_staged": ("connected", {"process_load"}, False),
    "eh_concentrator_staged": ("connected", {"site_services"}, False),
    "eh_datacenter": ("connected", {"it_load"}, False),
    "eh_datacenter_staged": ("connected", {"it_load"}, False),
    "eh_h2_hub": ("connected", {"process_load"}, False),
    "eh_h2_hub_staged": ("connected", {"process_load"}, False),
    "eh_ipp_hybrid": ("connected_export", set(), True),
    "eh_microgrid": ("absent", {"hospital_load"}, False),
    "eh_microgrid_staged": ("absent", {"hospital_load"}, False),
    "eh_site": ("connected", {"critical_load"}, False),
}


def _built(networks, tid):
    if tid == "eh_site":
        return eh_site.build_eh_site(eh_site.site_params({}))
    return _network(networks, tid)


@pytest.mark.parametrize("tid", sorted(FACTS))
def test_the_facts_of_each_template(networks, tid):
    n = _built(networks, tid)
    facts = S.read(None, n)
    grid, critical, plant = FACTS[tid]
    assert set(facts.periods) == {str(p) for p in n.investment_periods} or set(
        facts.periods
    ) == {"all"}
    assert {(p.grid.state, p.generating_plant) for p in facts.periods.values()} == {
        (grid, plant)
    }
    assert {f.name for f in facts.loads if f.critical} == critical
    assert {f.critical for f in facts.loads} <= {True, False}


@pytest.mark.parametrize("tid", sorted(FACTS))
def test_the_facts_agree_with_the_readers_that_exist(networks, tid):
    """GK A2 condition 8, on every template."""
    from models.energy_hub import ImportOverlaySpec
    from services.adequacy import archetypes, eh_readiness, eh_study

    n = _built(networks, tid)
    facts = S.read(None, n)
    buses = set(eh_study.critical_buses(n))
    assert {f.name for f in facts.loads if f.critical} == set(
        n.loads.index[n.loads["bus"].isin(buses)]
    )
    imports = archetypes.select_import_links(n, ImportOverlaySpec())
    for period in facts.periods.values():
        assert set(imports) <= set(period.grid.links)
        assert (period.grid.state == S.ABSENT) == all(
            eh_readiness._is_open_tie(n, x) for x in imports
        )
    units = draft_campus(_sized(n)).spec["campus"]["units"].values()
    # the rule of gridspine's is_generating_plant, which is not on master yet
    demand = [u for u in units if u["kind"] == "load" and u["p_mw"]["value"] > 0]
    assert {p.generating_plant for p in facts.periods.values()} == {not demand}


def _site(periods=(), tag=True, load=True, **link):
    """A grid with a supply, a site with a load, and one import link."""
    n = pypsa.Network()
    if periods:
        n.snapshots = pd.MultiIndex.from_product(
            [periods, pd.date_range("2030", periods=3, freq="h")]
        )
        n.investment_periods = list(periods)
    else:
        n.set_snapshots(pd.date_range("2030", periods=3, freq="h"))
    n.add("Bus", ["grid", "site"], carrier="AC")
    if tag:
        n.buses["eh_poc"] = [True, False]
    n.add("Generator", "supply", bus="grid", p_nom=100)
    if load:
        n.add("Load", "load", bus="site", p_set=5)
    n.add("Link", "tie", **{"bus0": "grid", "bus1": "site", "p_nom": 10} | link)
    for column, value in link.items():
        if isinstance(value, float) and np.isnan(value):
            n.links.at["tie", column] = value  # `add` puts the default there
    return n


def _grids(n):
    return [p.grid.state for p in S.read(None, n).periods.values()]


def _imports(n):
    return [p.grid.imports for p in S.read(None, n).periods.values()]


@pytest.mark.parametrize(
    "link, state",
    [
        ({}, "connected"),
        ({"p_nom": 0}, "absent"),
        ({"active": False}, "absent"),
        ({"p_max_pu": 0}, "absent"),
        ({"p_max_pu": [0, 0, 0.5]}, "connected"),  # open in some hours only
        ({"p_max_pu": [0, 0, 0]}, "absent"),
        ({"p_max_pu": [np.nan, 0, 0]}, None),
        ({"p_max_pu": [np.nan, 0, 1]}, "connected"),  # a known hour shows it
        ({"p_max_pu": np.nan, "efficiency": 0}, "absent"),  # nothing arrives either way
        ({"p_max_pu": 0, "efficiency": np.nan}, "absent"),
        ({"efficiency": np.nan}, None),
        ({"p_min_pu": np.nan}, None),  # it may export
        ({"p_min_pu": np.nan, "p_nom": 0}, "absent"),
        ({"p_min_pu": np.nan, "active": False}, "absent"),
        ({"p_min_pu": [np.nan, -1, 0]}, "connected_export"),
        ({"p_min_pu": -1}, "connected_export"),
        ({"p_min_pu": [0, -0.1, 0]}, "connected_export"),
        ({"p_nom": 0, "p_min_pu": -1}, "absent"),
        ({"efficiency": 0}, "absent"),
        ({"p_nom": 0, "p_nom_extendable": True}, "undecided"),
        (
            {"p_nom": 9, "p_nom_extendable": True},
            "undecided",
        ),  # the solve may leave it out
        ({"p_nom": 0, "p_nom_extendable": True, "p_nom_max": 0}, "absent"),
        ({"p_nom": 0, "p_nom_extendable": True, "p_nom_min": 5}, "connected"),
        ({"p_nom": 0, "p_nom_extendable": True, "p_max_pu": 0}, "absent"),
        ({"bus0": "site", "bus1": "grid"}, "connected_export"),
        ({"bus0": "site", "bus1": "grid", "p_max_pu": 0, "p_min_pu": -1}, "connected"),
    ],
)
def test_the_grid_by_what_the_link_can_carry(link, state):
    assert _grids(_site(**link)) == [state]


@pytest.mark.parametrize(
    "extendable, column", [(False, "p_nom"), (True, "p_nom_min"), (True, "p_nom_max")]
)
@pytest.mark.parametrize("value", [np.nan, "ten"])
def test_a_size_that_is_not_a_number_is_unknown(extendable, column, value):
    n = _site(p_nom_extendable=extendable)
    n.links[column] = n.links[column].astype(object)
    n.links.at["tie", column] = value
    grid = S.read(None, n).periods["all"].grid
    assert grid.state is None and "tie" in grid.reason


def test_an_availability_that_is_not_a_number_is_named():
    for column in ("p_max_pu", "p_min_pu", "efficiency"):
        grid = S.read(None, _site(**{column: np.nan})).periods["all"].grid
        assert grid.state is None
        assert "availability or the efficiency of tie" in grid.reason
    # The import is known, the export is not.
    grid = S.read(None, _site(p_min_pu=np.nan)).periods["all"].grid
    assert (grid.state, grid.imports, grid.exports) == (None, "connected", None)


@pytest.mark.parametrize(
    "tie, imports",
    [
        ({}, "connected"),
        ({"p_nom": 0}, "absent"),
        ({"p_nom": 0, "p_nom_extendable": True}, "undecided"),
        ({"p_max_pu": np.nan}, None),
    ],
)
def test_a_site_that_can_deliver_says_whether_it_can_import(tie, imports):
    n = _site(**tie)
    n.add("Link", "out", bus0="site", bus1="grid", p_nom=10)
    grid = S.read(None, n).periods["all"].grid
    assert (grid.state, grid.imports) == ("connected_export", imports)
    assert grid.exports == "connected"
    assert (grid.reason is None) == (imports is not None)


def test_one_link_that_is_there_settles_the_import():
    n = _site(p_max_pu=np.nan)
    n.add("Link", "tie 2", bus0="grid", bus1="site", p_nom=10)
    grid = S.read(None, n).periods["all"].grid
    assert (grid.state, grid.imports, grid.reason) == ("connected", "connected", None)
    n.links.loc["tie 2", ["p_nom", "p_nom_extendable"]] = [0, True]
    assert _grids(n) == [None]  # the first may be there
    n.links.at["tie", "p_max_pu"] = 0
    assert _imports(n) == ["undecided"]


@pytest.mark.parametrize(
    "out, exports",
    [
        ({"p_nom": 0, "p_nom_extendable": True}, "undecided"),
        ({"p_nom": 0}, "absent"),
        (None, "absent"),
    ],
)
def test_a_connected_site_says_whether_it_can_still_get_an_export(out, exports):
    """``connected`` alone looks like a known "no export"."""
    n = _site()
    if out is not None:
        n.add("Link", "out", bus0="site", bus1="grid", **out)
    grid = S.read(None, n).periods["all"].grid
    assert (grid.state, grid.imports, grid.exports) == (
        "connected",
        "connected",
        exports,
    )


def test_closing_the_tie_connects_the_site():
    n = _site(p_max_pu=0)
    assert _grids(n) == ["absent"]
    n.links.at["tie", "p_max_pu"] = 1.0
    assert _grids(n) == ["connected"]


def test_a_second_link_that_can_export_or_is_undecided():
    n = _site()
    n.add("Link", "out", bus0="site", bus1="grid", p_nom=5)
    assert _grids(n) == ["connected_export"]
    n.links.at["out", "p_nom_extendable"] = True
    assert _grids(n) == ["connected"]  # it can import today; the export is not built
    n.links.at["tie", "p_nom"] = 0
    assert _grids(n) == ["undecided"]


def test_the_grid_of_each_period():
    """GK A2 condition 1: a link built in the second period, one that retires, and one energised later."""
    built = _site((2027, 2030), build_year=2030, lifetime=20)
    retired = _site((2027, 2030), build_year=2020, lifetime=9)
    energised = _site((2027, 2030), p_max_pu=[0, 0, 0, 1, 1, 1])
    assert _grids(built) == ["absent", "connected"]
    assert _grids(retired) == ["connected", "absent"]
    assert _grids(energised) == ["absent", "connected"]
    assert list(S.read(None, built).periods) == ["2027", "2030"]


def test_an_unmarked_connection_is_unknown_and_not_absent():
    """GK A2 condition 3, GK app condition 2. The reliability run would take the link by its carrier."""
    n = _site(tag=False, carrier="AC")
    grid = S.read(None, n).periods["all"].grid
    assert (grid.state, grid.links) == (None, ()) and "marked" in grid.reason
    n.links["eh_role"] = "grid_import"  # the role alone is enough
    assert _grids(n) == ["connected"]


def test_a_marked_bus_that_does_not_show_its_side_is_unknown():
    n = _site()
    n.remove("Generator", "supply")
    grid = S.read(None, n).periods["all"].grid
    assert grid.state is None and "supply" in grid.reason


@pytest.mark.parametrize("branch", ["Line", "Transformer"])
def test_a_line_or_transformer_to_the_grid_is_unknown(branch):
    n = _site(p_max_pu=0)
    n.add(branch, "x", bus0="grid", bus1="site", x=0.1, s_nom=10)
    grid = S.read(None, n).periods["all"].grid
    assert grid.state is None and f"the {branch.lower()} x" in grid.reason
    n.links["eh_role"] = "grid_import"
    grid = S.read(None, n).periods["all"].grid
    assert grid.state is None and "line or transformer" in grid.reason


def test_a_marked_bus_without_any_link_is_absent():
    n = _site()
    n.remove("Link", "tie")
    assert _grids(n) == ["absent"]


def test_a_link_from_the_marked_bus_to_itself_is_unknown():
    assert "both marked" in S.read(None, _site(bus1="grid")).periods["all"].grid.reason


def test_no_critical_mark_is_unknown_and_not_no():
    n = _site()
    assert [f.critical for f in S.read(None, n).loads] == [None]
    n.buses["eh_critical"] = False
    assert [f.critical for f in S.read(None, n).loads] == [None]
    n.buses["eh_critical"] = ["true", "false"]  # text, on another bus
    assert [f.critical for f in S.read(None, n).loads] == [False]
    n.buses["eh_critical"] = ["false", "yes"]
    assert [f.critical for f in S.read(None, n).loads] == [True]


def test_only_a_load_is_critical(networks):
    links = [
        f
        for f in S.read(_marker("eh_h2_hub"), _network(networks, "eh_h2_hub")).loads
        if f.component == "Link"
    ]
    assert [(f.name, f.critical) for f in links] == [("electrolyser", None)]


def test_one_physical_connection():
    """GK A2 condition 4: a blank text is unknown, never a connection of its own."""
    n = _site()
    assert S.read(None, n).unknown_connections == ()  # one link is one connection
    n.add("Link", "out", bus0="site", bus1="grid", p_nom=5)
    n.add("Link", "inside", bus0="site", bus1="site", p_nom=5)
    facts = S.read(None, n)
    assert facts.connections == {} and facts.unknown_connections == ("tie", "out")
    n.links["physical_connection"] = [" cable 1 ", "cable 1", np.nan]
    facts = S.read(None, n)
    assert (
        facts.connections == {"cable 1": ("tie", "out")}
        and facts.unknown_connections == ()
    )
    n.links["physical_connection"] = ["cable 1", "  ", 7]
    facts = S.read(None, n)
    assert facts.connections == {"cable 1": ("tie",)} and facts.unknown_connections == (
        "out",
    )


def _plant(n):
    return [p.generating_plant for p in S.read(None, n).periods.values()]


def test_a_generating_plant_has_no_electrical_load_of_its_own():
    assert _plant(_site()) == [False]
    n = _site(load=False)
    n.add("StorageUnit", "battery", bus="site", p_nom=5)
    assert _plant(n) == [True]
    n.add("Load", "spare", bus="site", p_set=0)
    assert _plant(n) == [True]  # rated 0
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "offtake", bus="h2", p_set=5)
    assert _plant(n) == [True]  # not electrical
    n.add("Link", "fuel_cell", bus0="h2", bus1="site", p_nom=5)
    assert _plant(n) == [True]
    n.add(
        "Link", "electrolyser", bus0="site", bus1="h2", p_nom=0, p_nom_extendable=True
    )
    assert _plant(n) == [None]  # the solve may build it
    n.links.at["electrolyser", "p_nom_min"] = 1.0
    assert _plant(n) == [False]


def test_a_load_of_one_period_makes_no_generating_plant_there():
    n = _site((2027, 2030), load=False)
    n.add("Generator", "pv", bus="site", p_nom=5)
    n.add("Load", "later", bus="site", p_set=[0, 0, 0, 0, 4, 0])
    assert _plant(n) == [True, False]
    n.loads.at["later", "active"] = False
    assert _plant(n) == [True, True]


def test_without_a_supply_or_a_size_the_generating_plant_is_unknown():
    assert _plant(_site(load=False)) == [None]  # nothing on the site at all
    n = _site()
    n.add("Generator", "pv", bus="site", p_nom=5)
    n.loads.at["load", "p_set"] = np.nan
    assert _plant(n) == [None]
    n.loads.at["load", "p_set"] = -5.0  # feeds in
    assert _plant(n) == [True]


def test_a_load_on_the_grid_side_is_not_the_sites():
    n = _site(load=False)
    n.links["eh_role"] = "grid_import"
    n.add("Generator", "pv", bus="site", p_nom=5)
    n.add("Load", "neighbour", bus="grid", p_set=5)
    assert _plant(n) == [True]


@pytest.mark.parametrize(
    "efficiency2, plant",
    [
        (-0.1, False),
        (0.0, True),
        (0.1, True),
        ([-0.1, -0.1, -0.1], False),
        ([0, 0, -0.1], False),
        ([0, 0, 0], True),
        (np.nan, None),
        ([np.nan, 0, -0.1], False),
    ],
)
def test_electricity_drawn_at_a_third_end_is_a_load(efficiency2, plant):
    """A compressor takes hydrogen at ``bus0`` and its electricity at ``bus2``."""
    n = _site(load=False)
    n.add("Generator", "pv", bus="site", p_nom=5)
    n.add("Bus", ["h2", "h2_high"], carrier="H2")
    n.add(
        "Link",
        "compressor",
        bus0="h2",
        bus1="h2_high",
        bus2="site",
        efficiency2=efficiency2,
        p_nom=5,
    )
    if isinstance(efficiency2, float):
        n.links.at["compressor", "efficiency2"] = efficiency2  # `add` drops a nan
    assert _plant(n) == [plant]


@pytest.mark.parametrize("draw", [-0.02, [-0.02, -0.02, -0.02]])
def test_an_electrolysers_own_use_reads_the_same_either_way(draw):
    n = _site(load=False)
    n.add("Generator", "pv", bus="site", p_nom=5)
    n.add("Bus", "h2", carrier="H2")
    ends = {"bus0": "site", "bus1": "h2", "bus2": "site"}
    n.add("Link", "electrolyser", **ends, efficiency=0.7, efficiency2=draw, p_nom=5)
    assert _plant(n) == [False]


def test_an_own_use_of_one_period_counts_there():
    n = _site((2027, 2030), load=False)
    n.add("Generator", "pv", bus="site", p_nom=5)
    n.add("Bus", ["h2", "h2_high"], carrier="H2")
    ends = {"bus0": "h2", "bus1": "h2_high", "bus2": "site"}
    n.add("Link", "compressor", **ends, efficiency2=[0, 0, 0, -0.1, 0, 0], p_nom=5)
    assert _plant(n) == [True, False]


def _reason(n):
    grid = S.read(None, n).periods["all"].grid
    assert grid.state is None
    return grid.reason


def test_a_site_on_the_marked_bus_itself_is_unknown():
    n = _site()
    n.remove("Link", "tie")
    n.loads["bus"] = "grid"
    assert "the load load" in _reason(n)
    n.remove("Bus", "site")
    n.remove("Load", "load")
    assert "every bus" in _reason(n)


def test_a_supply_that_only_covers_a_shortfall_is_no_grid():
    n = _site()
    n.generators["carrier"] = "load shedding"
    n.generators.index = ["voll_slack_grid"]
    assert "no supply" in _reason(n)


def test_a_link_between_two_marked_buses_is_unknown():
    n = _site()
    n.add("Bus", "grid2", carrier="AC", eh_poc=True)
    n.add("Generator", "supply2", bus="grid2", p_nom=5)
    n.add("Link", ["tie2", "between"], bus0="grid2", bus1=["site", "grid"], p_nom=5)
    assert "two buses" in _reason(n)


def test_a_switchboard_that_joins_two_parts_is_not_the_grid():
    """A marked bus on the site's side, with its own supply."""
    n = _site(load=False)
    n.buses["eh_poc"] = [False, True]
    n.add("Generator", "pv", bus="site", p_nom=5)
    n.add("Bus", "plant", carrier="AC")
    n.add("Link", "feeder", bus0="site", bus1="plant", p_nom=5)
    assert "nothing else joins" in _reason(n)


def test_a_link_with_a_third_end_at_the_grid_is_unknown():
    n = _site()
    n.links["eh_role"] = "grid_import"
    n.add("Bus", "gas", carrier="gas")
    n.add(
        "Link", "engine", bus0="gas", bus1="site", bus2="grid", efficiency2=0.3, p_nom=5
    )
    n.links.at["engine", "eh_role"] = ""
    assert "more than two ends" in _reason(n)


@pytest.mark.parametrize("column", ["busbar", "tag2", "bus_2"])
def test_a_users_own_column_is_no_end_of_a_link(column):
    n = _site()
    n.links[column] = "grid"
    assert _grids(n) == ["connected"]


@pytest.mark.parametrize("column", ["busbar", "tag2"])
def test_a_users_own_column_does_not_make_a_load_a_plant(column):
    """Only ``bus0`` and up are ends; another column has no efficiency to read."""
    n = _site(load=False)
    n.add("Generator", "pv", bus="site", p_nom=5)
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "electrolyser", bus0="site", bus1="h2", p_nom=5)
    n.links[column] = "site"
    assert _plant(n) == [False]


def test_an_import_link_drawn_from_the_site():
    n = _site(tag=False, bus0="site", bus1="grid", p_max_pu=0, p_min_pu=-1)
    n.links["eh_role"] = "grid_import"
    n.add("Bus", "plant", carrier="AC")
    n.add("Link", "feeder", bus0="site", bus1="plant", p_nom=5)
    grid = S.read(None, n).periods["all"].grid
    assert (grid.state, grid.links) == ("connected", ("tie",))


def test_an_import_link_of_both_directions_is_not_drawn_from_the_site():
    n = _site(tag=False, p_min_pu=-1)
    n.links["eh_role"] = "grid_import"
    assert _grids(n) == ["connected_export"]
    assert _plant(n) == [False]  # the supply is the grid's, not the site's


def test_an_export_to_a_second_marked_bus_counts():
    n = _site()
    n.links["eh_role"] = "grid_import"
    n.add("Bus", "market", carrier="AC", eh_poc=True)
    n.add("Generator", "sink", bus="market", p_nom=5, p_min_pu=-1, p_max_pu=0)
    n.add("Link", "out", bus0="site", bus1="market", p_nom=5, eh_role="")
    assert _grids(n) == ["connected_export"]


def test_a_second_tie_that_is_closed():
    n = _site()
    n.add("Link", "spare", bus0="grid", bus1="site", p_nom=0)
    assert _grids(n) == ["connected"]
    n.links.at["tie", "p_max_pu"] = 0.0
    assert _grids(n) == ["absent"]


def test_a_network_with_scenarios_is_unknown():
    n = _site()
    n.set_scenarios({"a": 0.5, "b": 0.5})
    facts = S.read(None, n)
    assert "scenarios" in _reason(n)
    assert (facts.loads, facts.periods["all"].generating_plant) == ((), None)


def test_reading_the_facts_changes_nothing_in_the_network(networks):
    n = _network(networks, "eh_h2_hub")
    before = n.copy()
    S.read(_marker("eh_h2_hub"), n)
    assert n.equals(before)


# ── products and proposed goals ──────────────────────────────────────────────

HYDROGEN = ("h2_offtake", "Hydrogen", "MWh")
#: The load, its name and unit, and the contract of each period, by hand from the builders' delivery rates.
PRODUCTS = {
    "eh_h2_hub": (*HYDROGEN, {"all": 25 * 8760}),
    "eh_h2_hub_staged": (
        *HYDROGEN,
        {"2027": 10 * 8760, "2030": 18 * 8760, "2035": 25 * 8760},
    ),
    "eh_ammonia_staged": (
        "nh3_delivery",
        "Ammonia",
        "MWh",
        {"2027": 94279.5, "2030": 188559, "2035": 282838.5},
    ),
    "eh_concentrator_staged": (
        "shipments",
        "Concentrate",
        "t",
        {"2027": 132226.32879},
    ),
}


def _goals(tid):
    if tid == "eh_ipp_hybrid":
        return [("share_delivered", "export", ">=", 0.97, "share", None, "no_failures")]
    if tid.startswith("eh_microgrid"):  # the hospital
        return [("lole", "critical_load", "<=", 3.0, "h/yr", None, None)]
    if tid not in PRODUCTS:
        return []
    load = PRODUCTS[tid][0]
    return [("share_delivered", "product", ">=", 0.99, "share", load, "contract")]


def _subjects(tid):
    if tid == "eh_ipp_hybrid":
        return {"site", "export"}
    return {"site", "all_load", "critical_load"} | ({"product"} & {"product" if tid in PRODUCTS else ""})  # fmt: skip


@pytest.mark.parametrize("tid", sorted(KINDS))
def test_the_products_and_goals_of_each_template(networks, tid):
    n, marker = _network(networks, tid), _marker(tid)
    old = {**marker, "site": {"loads": marker["site"]["loads"]}}  # before this block
    for m in (marker, old, {k: v for k, v in marker.items() if k != "site"}):
        found = S.products(m, n)
        assert len(found) == (tid in PRODUCTS)
        for p in found:
            load, label, unit, contract = PRODUCTS[tid]
            assert (p.id, p.label, p.unit) == (load, label, unit)
            assert (p.contract_unit, p.store_may_bridge) == (f"{unit}/yr", True)
            assert not p.bought_in_counts and p.source.kind == "calculated"
            by_period = p.contract_by_period or {"all": p.contract}
            assert by_period == pytest.approx(contract)
            assert p.contract == next(iter(by_period.values()))
        targets = S.proposed_targets(m, n)
        assert [
            (t.index, t.subject, t.rule, t.limit, t.unit, t.product, t.share_of)
            for t in targets
        ] == _goals(tid)
        assert {t.source.kind for t in targets} <= {"assumed"}
        assert S.subjects(m, n) == _subjects(tid)
        C.Goal(C.CAPEX, targets, found)  # they fit together


@pytest.mark.parametrize("tid", sorted(KINDS))
def test_the_shipped_site_block_is_what_the_builder_writes(tid):
    """The other tests read the shipped file; a project with its own years gets the builder's block."""
    assert T.template_meta(tid)["site"] == _marker(tid)["site"]


@pytest.mark.parametrize("tid", sorted(KINDS))
def test_the_site_of_each_template(networks, tid):
    n = _network(networks, tid)
    facts, site = S.read(_marker(tid), n), S.site(_marker(tid), n)
    grids = {p.grid.state for p in facts.periods.values()}
    if grids <= set(C.GRIDS) and len(grids) == 1:
        assert {site.grid} == grids
        assert [p.name for p in site.periods] == list(facts.periods)
        assert site.critical_loads == tuple(f.name for f in facts.loads if f.critical)
        weights = n.investment_period_weightings["years"]
        assert [p.years for p in site.periods] == (list(weights) or [1.0])
    else:
        assert site is None


def _hub(**load):
    n = _site()
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "offtake", **{"bus": "h2", "p_set": 2.0} | load)
    return n


ROW = {"load": "offtake", "label": "Hydrogen", "unit": "t", "store_may_bridge": True}
SHARE = {
    "index": "share_delivered",
    "subject": "product",
    "product": "offtake",
    "limit": 0.99,
    "share_of": "contract",
    "why": "a default",
}
HOURS = {"index": "lole", "subject": "critical_load", "limit": 3.0, "why": "a default"}


def _block(products=(ROW,), goals=(SHARE,)):
    return {"site": {"products": list(products), "goals": list(goals)}}


def test_a_product_is_the_yearly_amount_of_its_load():
    n = _hub()
    (p,) = S.products(_block(), n)
    assert (p.contract, p.contract_by_period) == (pytest.approx(2 * 8760), None)
    assert not S.products({"site": {}}, n) and not S.products(None, n)


@pytest.mark.parametrize(
    "load",
    [
        {"p_set": 0.0},
        {"p_set": -2.0},
        {"p_set": np.nan},
        {"sign": 1.0},
        {"active": False},
        {"bus": "site"},
    ],
    ids=str,
)
def test_a_load_without_an_amount_or_on_electricity_is_no_product(load):
    n = _hub(**load)
    assert S.products(_block(), n) == ()
    assert S.proposed_targets(_block(), n) == ()  # nor has it a goal


def test_each_periods_hours_stand_for_their_own_share_of_the_year():
    n = _hub()
    n.set_investment_periods([2030, 2035])
    n.loads_t.p_set["offtake"] = [1.0, 2.0, 6.0] * 2
    n.snapshot_weightings["generators"] = [2.0, 1.0, 1.0, 1.0, 1.0, 2.0]
    (p,) = S.products(_block(), n)
    # (2·1 + 2 + 6) / 4 and (1 + 2 + 2·6) / 4 t/h, over 8760 hours.
    assert p.contract_by_period == {
        "2030": pytest.approx(21900),
        "2035": pytest.approx(32850),
    }


def test_a_product_that_starts_later_is_left_out():
    n = _hub()
    n.set_investment_periods([2030, 2035])
    (p,) = S.products(_block(), n)
    assert list(p.contract_by_period) == ["2030", "2035"]
    n.loads_t.p_set["offtake"] = [
        0.0 if y == 2030 else 2.0 for y in n.snapshots.get_level_values(0)
    ]
    assert S.products(_block(), n) == ()


@pytest.mark.parametrize(
    "row",
    [
        None,
        3,
        {},
        ROW | {"load": ["x"]},
        ROW | {"load": "gone"},
        ROW | {"unit": ""},
        ROW | {"label": None},
    ],
    ids=str,
)
def test_a_product_row_that_cannot_be_read_is_left_out(row, caplog):
    assert [p.id for p in S.products(_block([row, ROW, ROW]), _hub())] == ["offtake"]
    assert "product rows" in caplog.text


def test_the_first_row_of_a_load_wins():
    twice = _block([ROW, ROW | {"label": "Other", "unit": "MWh"}])
    assert [(p.label, p.unit) for p in S.products(twice, _hub())] == [("Hydrogen", "t")]


def test_only_a_stated_store_bridges():
    row = {k: v for k, v in ROW.items() if k != "store_may_bridge"}
    for r in (row, row | {"store_may_bridge": "false"}):
        (p,) = S.products(_block([r]), _hub())
        assert p.store_may_bridge is False


@pytest.mark.parametrize(
    "row",
    [
        None,
        3,
        {},
        HOURS | {"index": "new"},
        HOURS | {"index": []},
        HOURS | {"subject": "x"},
        HOURS | {"limit": "3"},
        HOURS | {"limit": float("nan")},
        HOURS | {"why": ""},
        HOURS | {"subject": "all_load"},
        SHARE | {"share_of": None},
        SHARE | {"product": ["offtake"]},
        SHARE | {"product": {}},
        SHARE | {"subject": ["product"]},
    ],
    ids=str,
)
def test_a_goal_row_that_cannot_be_read_is_left_out(row, caplog):
    (t,) = S.proposed_targets(_block(goals=[row, SHARE, SHARE]), _hub())
    assert t.product == "offtake"
    assert "goal rows" in caplog.text


def test_a_goal_needs_what_it_is_for():
    n = _hub()
    export = {
        "index": "share_delivered",
        "subject": "export",
        "limit": 0.97,
        "share_of": "no_failures",
        "why": "a default",
    }
    goals = _block((), [HOURS, export, SHARE])
    n.links["p_min_pu"] = 0.0
    assert S.proposed_targets(goals, n) == ()
    n.buses["eh_critical"] = n.buses.index == "site"
    n.links["p_min_pu"] = -1.0
    assert [t.subject for t in S.proposed_targets(goals, n)] == [
        "critical_load",
        "export",
    ]
    n.loads.loc["load", "active"] = False
    assert [t.subject for t in S.proposed_targets(goals, n)] == ["export"]
    # Unknown is not "can export".
    n.buses["eh_poc"] = False
    assert S.read(goals, n).periods["all"].grid.exports is None
    assert S.proposed_targets(goals, n) == ()


def test_an_export_that_the_solve_may_still_build_can_have_a_goal():
    n = _hub()
    n.links["p_min_pu"] = -1.0
    n.links["p_nom_extendable"], n.links["p_nom"] = True, 0.0
    assert S.read(None, n).periods["all"].grid.exports == S.UNDECIDED
    assert "export" in S.subjects(None, n)


def test_a_load_that_is_not_there_is_no_subject():
    n = _hub()
    n.set_investment_periods([2030, 2035])
    assert S.subjects(None, n) >= {"all_load"} and "product" not in S.subjects(None, n)
    n.loads.loc["load", "active"] = False
    assert "all_load" not in S.subjects(None, n)


@pytest.mark.parametrize("is_set", [True, False])
def test_a_placeholder_is_no_contract(is_set):
    n = _hub()
    n.loads.index = n.loads.index.str.replace("offtake", "h2_offtake")
    rows = [3, {"set": False, "kind": ["x"]}, {"set": False, "kind": "energized_mw"},
            {"set": is_set, "kind": "h2_offtake_mw", "year": 2030, "value": 2.0}]  # fmt: skip
    block = _block([ROW | {"load": "h2_offtake"}]) | {"growth_inputs": rows}
    assert len(S.products(block, n)) == is_set
    scaled = {"set": is_set, "kind": "load_scale", "value": {"h2_offtake": 1.5}}
    assert len(S.products(block | {"growth_inputs": [scaled]}, n)) == is_set
    assert len(S.products(block | {"growth_inputs": 3}, n)) == 1


def test_a_product_keeps_the_unit_of_its_bus():
    n = _hub()
    n.buses.loc["h2", "unit"] = "MWh"
    assert S.products(_block(), n) == ()
    (p,) = S.products(_block([ROW | {"unit": "MWh"}]), n)
    assert p.source.text.endswith("name and unit as the project states them")


def test_a_goal_that_is_left_out_says_why():
    export = SHARE | {"subject": "export", "product": None, "share_of": "no_failures"}
    block = _block((), (HOURS, export, export, 3))
    assert S.goals_left_out(None, _site()) == ()
    n = _site()
    assert S.proposed_targets(block, n) == ()
    assert S.goals_left_out(block, n) == (
        (
            "critical_load",
            "no load in the network is known to be critical. Select the bus of a critical load on the map and tick “Critical bus” in its properties",
        ),
        ("export", "the site cannot export"),
    )
    unmarked = _site(tag=False)
    reason = S.read(None, unmarked).periods["all"].grid.reason
    why = dict(S.goals_left_out(block, unmarked))["export"]
    assert reason and why == f"it is not known whether the site can export ({reason})"
    assert "export" not in dict(S.goals_left_out(block, _site(p_min_pu=-1.0)))


def test_the_first_of_two_rows_for_one_goal_wins():
    (goal,) = S.proposed_targets(_block(goals=[SHARE, SHARE | {"limit": 0.5}]), _hub())
    assert goal.limit == 0.99


def test_a_product_that_is_left_out_says_why():
    def why(block, n=None):
        n = _hub() if n is None else n
        assert S.products(block, n) == ()
        ((name, reason),) = S.read_products(block, n)[1]
        return name, reason

    assert S.read_products(_block(), _hub())[1] == ()
    assert why(_block([ROW | {"load": "x"}]))[1] == "its load is not in the network"
    assert why(_block([ROW | {"load": "load"}])) == ("Hydrogen", "its load takes electricity, so it already counts as load")  # fmt: skip
    assert why(_block(), _hub(p_set=0.0))[1] == "it has no amount. Set the yearly amount of its load"  # fmt: skip
    n = _hub()
    n.set_investment_periods([2030, 2035])
    n.loads_t.p_set["offtake"] = [2.0 * (p == 2030) for p, _ in n.snapshots]
    assert why(_block(), n)[1] == "it has no amount in 2035. Set the yearly amount of its load for 2035"  # fmt: skip
    n = _hub()
    n.buses.loc["h2", "unit"] = "MWh"
    assert why(_block(), n)[1] == "the network counts it in MWh, not in t. Set the unit of its bus to t"  # fmt: skip
    rows = [{"set": False, "kind": "load_scale", "value": {"offtake": 1.5}}]
    unset = "its amount is not set yet for the years of this project. Set the yearly amount of its load"
    assert why(_block() | {"growth_inputs": rows})[1] == unset
    n = _hub()
    n.set_investment_periods([2027, 2030, 2035])
    assert why(_block() | {"growth_inputs": rows}, n)[1] == f"{unset} for 2027, 2030 and 2035"  # fmt: skip
    assert why(_block([ROW, ROW]), _hub(p_set=0.0))[1].startswith(
        "it has no amount."
    )  # once
    for label in (3, "", None):
        assert why(_block([ROW | {"load": "x", "label": label}]))[0] == "A product"
    assert why(_block([3])) == ("A product", "what the project states about it cannot be read")  # fmt: skip
    n = _hub()
    n.set_scenarios({"a": 0.5, "b": 0.5})
    assert why(_block(), n)[1] == "the network has several scenarios"


def test_the_contract_is_what_the_solve_has_to_deliver():
    n = _hub()
    n.set_investment_periods([2030, 2035])
    n.loads_t.p_set["offtake"] = 2.0
    cfg = types.SimpleNamespace(multi_investment_periods=True, load_scalers={"2035": 2.0})  # fmt: skip
    (typed,), (p,) = S.products(_block(), n), S.products(_block(), n, cfg)
    assert typed.contract_by_period == {"2030": 17520.0, "2035": 17520.0}
    assert p.contract_by_period == {"2030": 17520.0, "2035": 35040.0}
    assert "growth factors" in p.source.text and "growth" not in typed.source.text
    cfg.load_scalers = {"2035": 0.0}
    assert S.products(_block(), n, cfg) == S.proposed_targets(_block(), n, cfg) == ()
    assert "product" not in S.subjects(_block(), n, cfg)
    ((_, why),) = S.read_products(_block(), n, cfg)[1]
    assert why == "its growth factor leaves no amount in a period. Set one above 0"


def test_a_project_has_at_most_as_many_products_as_a_goal():
    most = C.MAX_PRODUCTS
    n = _hub()
    loads = [f"offtake_{i}" for i in range(most + 2)]
    n.add("Load", loads, bus="h2", p_set=2.0)
    rows = [ROW | {"load": x} for x in loads]
    assert S.read_products(_block(rows[:most]), n)[1] == ()
    for more, name in ((1, "1 more product"), (2, "2 more products")):
        found, left = S.read_products(_block(rows[: most + more]), n)
        assert [p.id for p in found] == loads[:most]
        assert left == ((name, "a project can have at most 50"),)


def test_growth_factors_that_cannot_be_read_leave_every_product_out(monkeypatch):
    def fails(*_):
        raise ValueError("no factors")

    monkeypatch.setattr(demand, "load_scale_factors", fails)
    unread = "what the project states about it cannot be read"
    assert S.read_products(_block(), _hub()) == ((), (("Hydrogen", unread),))


def test_the_facts_of_a_goal_take_products_that_are_known_already(monkeypatch):
    n, block = _hub(), _block()
    known = S.products(block, n)
    of = (S.subjects, S.proposed_targets, S.goals_left_out)
    fresh = [f(block, n) for f in of]
    monkeypatch.setattr(S, "read_products", None)
    assert [f(block, n, None, known) for f in of] == fresh
    assert S.proposed_targets(block, n, None, ()) == ()


def test_what_a_project_states_wins_fact_by_fact(networks):
    n, marker = _network(networks, "eh_h2_hub"), _marker("eh_h2_hub")
    none = {**marker, "site": {**marker["site"], "goals": []}}
    assert S.proposed_targets(none, n) == () and len(S.products(none, n)) == 1
    only = {**marker, "site": {"goals": marker["site"]["goals"][:1]}}
    assert len(S.proposed_targets(only, n)) == 1 and len(S.products(only, n)) == 1
    assert {f.kind_source for f in S.load_facts(only, n) if f.kind} == {S.TEMPLATE}


def test_a_site_without_one_word_for_its_grid_is_none():
    assert S.site(None, _site(tag=False)) is None
    assert S.site(None, _site(p_nom_extendable=True, p_nom=0)) is None
    n = _site()
    n.set_scenarios({"a": 0.5, "b": 0.5})
    assert S.site(None, n) is None
    changes = _site((2027, 2030), build_year=2030, lifetime=20)
    assert _grids(changes) == ["absent", "connected"] and S.site(None, changes) is None
    assert S.site(None, _site()) == C.Site(None, "connected")
    staged = _site((2027, 2030))
    assert len(S.site(None, staged).periods) == 2
    for years in (0, -1, np.nan):
        staged.investment_period_weightings["years"] = [years, 5]
        assert S.site(None, staged) is None


def test_a_network_with_scenarios_states_no_product():
    n = _hub()
    assert len(S.products(_block(), n)) == 1
    n.set_scenarios({"a": 0.5, "b": 0.5})
    assert S.products(_block(), n) == ()


def test_the_products_and_goals_change_nothing_in_the_network(networks):
    n, marker = _network(networks, "eh_ammonia_staged"), _marker("eh_ammonia_staged")
    before = n.copy()
    S.products(marker, n), S.proposed_targets(marker, n), S.site(marker, n)
    assert n.equals(before)


@pytest.mark.parametrize("tid", KINDS)
def test_only_the_data_centre_templates_have_a_data_centre_load(networks, tid):
    assert S.has_data_centre(_marker(tid), _network(networks, tid)) is (
        tid in ("eh_datacenter", "eh_datacenter_staged")
    )


def _own(*loads):
    n = pypsa.Network()
    n.add("Bus", "b", v_nom=20.0)
    for name in loads:
        n.add("Load", name, bus="b", p_set=1.0)
    return n


def _states(**kinds):
    return {
        "site": {
            "loads": [
                {"component": "Load", "name": k, "kind": v} for k, v in kinds.items()
            ]
        }
    }


@pytest.mark.parametrize(
    "marker, loads, has",
    [
        (None, ["plant"], None),  # an own network: nobody said what the load is
        (None, [], False),  # nothing that could be one
        (_states(plant="process"), ["plant"], False),
        (_states(plant="process"), ["plant", "hall"], None),  # one load is not stated
        (_states(hall="it"), ["plant", "hall"], True),
        (
            {"dc_load": {"spec": {}}},
            ["plant"],
            True,
        ),  # its set-up is there, readable or not
        (
            {"site": {"loads": [], "products": [{"load": "h2"}]}},
            ["h2"],
            False,  # the Load takes the site's product
        ),
        (
            {"site": {"loads": [], "products": [{"load": ["h2"]}, {"load": {}}, 3]}},
            ["h2"],
            None,  # rows that cannot be read sell nothing
        ),
    ],
)
def test_a_data_centre_load_is_known_there_known_absent_or_not_known(
    marker, loads, has
):
    assert S.has_data_centre(marker, _own(*loads)) is has


def test_the_periods_of_the_swinging_load():
    n = _net(loads=("it_load", "offices"), periods=(2030, 2035))
    n.loads_t.p_set["offices"] = 5.0
    n.loads_t.p_set["it_load"] = 0.0
    assert S.swing_periods(n) is None  # it takes none in any period
    n.loads_t.p_set.loc[(2035, n.snapshots[0][1]), "it_load"] = 20.0
    assert S.swing_periods(n) == [2035]
    n.loads.at["it_load", "active"] = False
    assert S.swing_periods(n) is None
    assert S.swing_periods(_net(loads=("offices",), periods=(2030, 2035))) is None
    assert S.swing_periods(_net(loads=("it_load",))) is None
