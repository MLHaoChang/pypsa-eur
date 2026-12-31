# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""What the project states as infinite for the elements of a campus file is named, whether or not a draft can be made."""

import math

import pandas as pd
import pypsa
import pytest

from gridspine.producers.campus import draft_campus, infinite_values

FILE = {
    "campus": {
        "pcc": {"pypsa_name": "grid"},
        "units": {
            "PV": {"pypsa_name": "pv"},
            "PV2": {"pypsa_name": "pv"},  # one unit of the project, drawn twice
            "TANK": {"pypsa_name": "tank"},
            "OTHER": {"pypsa_name": "gone"},
        },
        "transformers": {"T": {"pypsa_names": ["in", "out"]}},
        "cables": {"C": {"pypsa_name": "line"}},
    }
}


@pytest.fixture
def n():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", ["grid", "site"], carrier="AC", v_nom=20.0)
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", ["pv", "slack"], bus="site", p_nom=5.0)
    n.add("Store", "tank", bus="site", e_nom=5.0)
    n.add("Link", ["in", "out"], bus0="grid", bus1="site", p_nom=5.0)
    n.add("Line", "line", bus0="grid", bus1="site", x=1.0, s_nom=5.0)
    n.add("Load", ["mill", "off"], bus="site", p_set=1.0)
    n.add("Load", "gas", bus="h2", p_set=1.0)
    return n


def found(n):
    return [(v["what"], v["name"]) for v in infinite_values(n, FILE)]


def test_only_elements_of_the_file_are_named_and_each_once(n):
    assert found(n) == []
    n.generators["p_nom"] = math.inf  # also the slack, which the file does not hold
    n.stores.loc["tank", "e_nom"] = math.inf
    n.links.loc["out", "p_nom"] = math.inf  # the second Link of one transformer
    n.lines.loc["line", "s_nom"] = math.inf
    assert found(n) == [("size", x) for x in ("pv", "out", "tank", "line")]


def test_each_field_of_a_line_and_the_mw_of_a_load_have_their_own_word(n):
    n.lines.loc["line", ["length", "r", "x", "b"]] = math.inf
    n.loads_t.p_set = pd.DataFrame(
        {"mill": [1.0, math.inf], "gas": math.inf}, index=n.snapshots
    )
    units = {x: {"pypsa_name": x} for x in ("mill", "off", "tank")}
    file = {"campus": {**FILE["campus"], "units": units}}
    assert [(v["what"], v["name"]) for v in infinite_values(n, file)] == [
        ("demand", "mill"),
        *((x, "line") for x in ("length", "resistance", "reactance", "susceptance")),
    ]


def test_one_name_in_two_tables_is_named_once(n):
    n.add("Link", "pv", bus0="grid", bus1="site", p_nom=math.inf)
    n.generators.loc["pv", "p_nom"] = math.inf
    assert found(n) == [("size", "pv")]


def test_the_size_the_solve_chose_counts_not_the_one_before_it(n):
    n.generators.loc["pv", ["p_nom", "p_nom_extendable", "p_nom_opt"]] = [
        math.inf,
        True,
        7.0,
    ]
    assert found(n) == []


def test_one_infinite_hour_of_a_load_in_service_on_an_ac_bus_counts(n):
    n.loads.loc["off", "active"] = False
    n.loads_t.q_set = pd.DataFrame(
        {x: [1.0, -math.inf] for x in n.loads.index}, index=n.snapshots
    )
    assert found(n) == [("reactive_demand", "mill")]


def test_the_grids_fault_level(n):
    n.buses["eh_sk_mva"] = [math.nan, math.inf, math.nan]
    assert found(n) == []
    n.buses.loc["grid", "eh_sk_mva"] = math.inf
    assert found(n) == [("fault_level", "grid")]


def test_only_infinite_storage_hours_count(n):
    n.add(
        "StorageUnit", ["bess", "ups"], bus="site", p_nom=1.0, max_hours=[2.0, math.inf]
    )
    units = {x: {"pypsa_name": x} for x in ("bess", "ups")}
    file = {
        "campus": {"pcc": {"pypsa_name": "grid"}, "units": units}
    }  # a file without cables or transformers
    assert infinite_values(n, file) == [{"what": "hours", "name": "ups"}]


def test_a_file_whose_connection_bus_left_the_project(n):
    n.buses["eh_sk_mva"] = math.inf
    assert infinite_values(n, {"campus": {"pcc": {"pypsa_name": "old"}}}) == []


def test_the_size_a_line_is_entered_with_counts_beside_the_solved_one(n):
    n.lines.loc["line", ["s_nom", "s_nom_extendable", "s_nom_opt"]] = [
        math.inf,
        True,
        6.0,
    ]
    assert found(n) == [("size", "line")]


def test_the_voltage_of_the_connection_bus_and_of_the_buses_of_the_file(n):
    n.buses["v_nom"] = math.inf  # also the hydrogen bus, which the file does not hold
    buses = {"SITE": {"pypsa_name": "site"}, "OLD": {"pypsa_name": "gone"}, "X": None}
    file = {"campus": {**FILE["campus"], "buses": buses}}
    assert infinite_values(n, file) == [
        {"what": "voltage", "name": x} for x in ("grid", "site")
    ]


def test_the_efficiency_counts_for_a_link_from_another_carrier_only(n):
    n.add("Link", "fc", bus0="h2", bus1="site", p_nom=1.0)
    n.add("Link", "ely", bus0="site", bus1="h2", p_nom=1.0)
    n.add("Link", "tank_to_tank", bus0="h2", bus1="h2", p_nom=1.0)
    n.links["efficiency"] = math.inf
    units = {x: {"pypsa_name": x} for x in ("fc", "ely", "tank_to_tank")}
    file = {"campus": {**FILE["campus"], "units": units}}
    assert infinite_values(n, file) == [{"what": "efficiency", "name": "fc"}]


@pytest.mark.parametrize("series", [False, True])
def test_the_lowest_limit_counts_for_links_drawn_as_one(n, series):
    if series:
        n.links_t.p_min_pu = pd.DataFrame(
            {"out": [0.0, -math.inf], "in": [0.0, math.inf]}, index=n.snapshots
        )
    else:
        n.links.loc["out", "p_min_pu"] = -math.inf
    assert found(n) == [("lowest_limit", "out")]
    drawn = {"T": {"pypsa_names": ["in", "out", "left the project"]}}
    file = {"campus": {**FILE["campus"], "transformers": drawn}}
    assert infinite_values(n, file) == [{"what": "lowest_limit", "name": "out"}]
    alone = {"campus": {**FILE["campus"], "transformers": {"T": {"pypsa_name": "out"}}}}
    assert infinite_values(n, alone) == []


@pytest.fixture
def site():
    """A site with one element of each kind that a draft reads."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "grid", carrier="AC", v_nom=110.0)
    n.add("Bus", ["site", "far"], carrier="AC", v_nom=20.0)
    n.add("Bus", "h2", carrier="H2")
    n.buses["eh_poc"] = [True, False, False, False]
    n.buses["eh_sk_mva"] = [2000.0, math.nan, math.nan, math.nan]
    n.add("Link", ["in", "out"], bus0=["grid", "site"], bus1=["site", "grid"], p_nom=9)
    n.add("Link", "tie", bus0="site", bus1="far", p_nom=5.0)
    n.add("Link", "fc", bus0="h2", bus1="site", carrier="fuel cell", p_nom=4.0)
    n.links["efficiency"] = [1.0, 1.0, 1.0, 0.5]
    n.links["eh_role"] = [None, None, None, "fuel_cell"]
    n.links["physical_connection"] = ["T1", "T1", "", ""]
    n.add("Link", "ely", bus0="site", bus1="h2", carrier="ely", p_nom=3.0)
    n.add("Line", "line", bus0="site", bus1="far", s_nom=5.0, length=2.0)
    n.lines[["r", "x", "b"]] = [0.1, 0.2, 1e-5]
    n.add("Line", "solved", bus0="site", bus1="far", s_nom=5.0, length=2.0)
    n.lines.loc["solved", ["r", "x", "b"]] = [0.1, 0.2, 1e-5]
    n.lines.loc["solved", ["s_nom_extendable", "s_nom_opt"]] = [True, 6.0]
    n.add("Generator", "pv", bus="site", carrier="solar", p_nom=5.0)
    n.add("StorageUnit", "bess", bus="site", carrier="battery", p_nom=2, max_hours=2)
    n.add("Load", "mill", bus="far", p_set=3.0, q_set=1.0)
    return n


TABLES = ("buses", "links", "lines", "generators", "storage_units", "loads")


def test_an_infinite_number_is_named_or_leaves_the_draft_as_it_was(site):
    """Each number of each element in turn, so a number that a draft starts to read cannot be forgotten."""
    file = draft_campus(site)
    assert infinite_values(site, file.spec) == []
    missed, named = [], set()
    for table in TABLES:
        df = getattr(site, table)
        for col in df.select_dtypes("float").columns:
            for name in df.index:
                for value in (math.inf, -math.inf):
                    before = df.at[name, col]
                    df.at[name, col] = value
                    if any(v["name"] == name for v in infinite_values(site, file.spec)):
                        named.add((table, col))
                    else:
                        try:
                            same = draft_campus(site).spec == file.spec
                        except (ArithmeticError, ValueError):
                            same = False
                        if not same:
                            missed.append((table, name, col, value))
                    df.at[name, col] = before
    # a fault level that is not above 0 counts as not stated, so the draft takes a typical one and says so
    assert missed == [("buses", "grid", "eh_sk_mva", -math.inf)]
    assert {
        ("buses", "v_nom"),
        ("lines", "s_nom"),
        ("links", "efficiency"),
        ("links", "p_min_pu"),
    } <= named
