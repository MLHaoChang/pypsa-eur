# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""What the project states as infinite for the elements of a campus file is named, whether or not a draft can be made."""

import math

import pandas as pd
import pypsa
import pytest

from gridspine.producers.campus import infinite_values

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
