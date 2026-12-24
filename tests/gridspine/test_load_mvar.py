# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The Mvar the project's own load flow takes for each load, and from where (LOAD-PF-2, engine check E2-14)."""

import math

import numpy as np
import pytest

from gridspine.ingest.load_pf import (
    CAMPUS_FILE,
    DEFAULT,
    STATED,
    campus_load_pf,
    links_at_pf_one,
    load_mvar,
    stated_loads,
)
from gridspine.producers.campus import campus_hourly, draft_campus
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_campus_hourly import solved_hub
from tests.gridspine.test_load_pf_stated import net


def tan(pf):
    return math.tan(math.acos(pf))


def unit(name, p, pf, source, **over):
    return {
        "kind": "load",
        "pypsa_name": name,
        "p_mw": {"value": p, "source": "project"},
        "pf": {"value": pf, "source": source},
        **over,
    }


def spec(*units):
    return {"campus": {"units": {f"U{i}": u for i, u in enumerate(units)}}}


def row(table, name):
    return table.set_index("load").loc[name]


def test_the_projects_number_then_the_campus_files_then_the_default_of_the_kind():
    n = net(
        own={"p_set": 10.0, "q_set": 7.5},
        typed={"p_set": 10.0},
        it={"p_set": 10.0},
        other={"p_set": [10.0, 5.0, 0.0]},
    )
    file = campus_load_pf(
        spec(
            unit("own", 10, 0.9, "user"),
            unit("typed", 10, 0.85, "measured"),
            unit("it", 10, 0.7, "assumed"),
        )
    )
    before = n.loads.copy(), n.loads_t.q_set.copy()
    q, table = load_mvar(n, {"it": "it"}, file)
    assert q["own"].tolist() == [7.5] * 3
    assert q["typed"].iloc[0] == pytest.approx(10 * tan(0.85))
    assert q["it"].iloc[0] == pytest.approx(10 * tan(0.98))
    assert q["other"].tolist() == pytest.approx([10 * tan(0.95), 5 * tan(0.95), 0.0])
    assert table["source"].tolist() == [STATED, CAMPUS_FILE, DEFAULT, DEFAULT]
    own = row(table, "own")
    assert (own["pf"], own["pf_campus_file"]) == (
        pytest.approx(0.8),
        0.9,
    )  # both, where they disagree
    assert table["pf_campus_file"].notna().sum() == 1
    assert n.loads.equals(before[0]) and n.loads_t.q_set.equals(before[1])


@pytest.mark.parametrize(
    "source", ["project", "calculated", "result", "assumed", None, "a word of tomorrow"]
)
def test_only_a_number_somebody_typed_in_the_campus_file_counts(source):
    assert campus_load_pf(spec(unit("a", 10, 0.8, source))).empty


def test_a_split_load_adds_its_units_up_and_is_assumed_unless_all_are_typed():
    both = campus_load_pf(
        spec(unit("a", 30, 0.9, "user"), unit("a", 10, 0.8, "user"))
    ).loc["a"]
    q = 30 * tan(0.9) + 10 * tan(0.8)
    assert both["pf"] == pytest.approx(40 / math.hypot(40, q)) and bool(both["typed"])
    one = campus_load_pf(
        spec(
            unit("a", 30, 0.9, "user"),
            unit("a", 10, 0.8, "assumed", load_kind={"value": "it", "source": "user"}),
        )
    )
    q = 30 * tan(0.9) + 10 * tan(0.98)
    assert (
        one.loc["a", "pf"] == pytest.approx(40 / math.hypot(40, q))
        and not one.loc["a", "typed"]
    )
    _, table = load_mvar(net(a={"p_set": 40.0}), campus=one)
    assert table.at[0, "source"] == DEFAULT


def test_a_typed_power_factor_of_one_counts():
    file = campus_load_pf(spec(unit("a", 10, 1, "user")))
    assert file.loc["a", ["pf", "typed"]].tolist() == [1.0, True]


def test_a_zero_counts_only_with_a_proof():
    n = net(
        typed={"p_set": 1.0},
        raw={"p_set": 1.0},
        dgs={"p_set": 1.0},
        nobody={"p_set": 1.0},
    )
    n.loads["q_set_source"] = ["user", "", "", ""]
    n.loads["p_constant_power_mw"] = [np.nan, 1.0, np.nan, np.nan]
    assert stated_loads(n, ["dgs", "gone"]).to_dict() == {
        "typed": True,
        "raw": True,
        "dgs": True,
        "nobody": False,
    }
    file = campus_load_pf(spec(unit("dgs", 1, 0.8, "user")))
    q, table = load_mvar(n, campus=file, imported=["dgs"])
    assert (
        q[["typed", "raw", "dgs"]].to_numpy().max() == 0.0 and q["nobody"].iloc[0] > 0
    )
    assert (
        row(table, "dgs")["source"] == STATED
        and row(table, "dgs")["pf_campus_file"] == 0.8
    )


def test_only_loads_on_ac_buses_and_no_mvar_for_a_load_that_feeds_in():
    n = net(a={"p_set": [-4.0, 4.0, 0.0]})
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "gas", bus="h2", p_set=5.0)
    q, table = load_mvar(n)
    assert list(q) == ["a"] == table["load"].tolist()
    assert q["a"].tolist() == pytest.approx([0.0, 4 * tan(0.95), 0.0])


@pytest.mark.parametrize("pf", [None, 0.9])
def test_the_project_and_the_campus_study_take_the_same_mvar(pf):
    """GK's condition 7: one load, one hour, one figure."""
    n = solved_hub()
    drafted = draft_campus(n).spec
    units = {
        u: v
        for u, v in drafted["campus"]["units"].items()
        if v["kind"] == "load" and v["pypsa_name"] in n.loads.index
    }
    if pf:
        for v in units.values():
            v["pf"] = {"value": pf, "source": "user"}
    hourly, _ = campus_hourly(n, drafted)
    q, _ = load_mvar(n, campus=campus_load_pf(drafted))
    assert units
    for uid, v in units.items():
        name, mw = (
            v["pypsa_name"],
            hourly[hourly["unit_id"] == uid]["p_mw"].abs().to_numpy(),
        )
        assert mw * tan(v["pf"]["value"]) == pytest.approx(q[name].to_numpy())


def test_the_kind_the_campus_file_names_sets_the_default():
    """The campus study takes it too, so the two load flows stay on one figure."""
    file = campus_load_pf(spec(unit("hall", 10, 0.98, "assumed", load_kind={"value": "it", "source": "user"})))
    q, table = load_mvar(net(hall={"p_set": 10.0}), {}, file)
    assert (table.at[0, "source"], table.at[0, "kind"]) == (DEFAULT, "it")
    assert q["hall"].iloc[0] == pytest.approx(10 * tan(0.98))


def test_a_load_that_feeds_in_draws_no_mvar_whatever_its_sign():
    n = net(plant={"p_set": [10.0, -4.0, 0.0], "sign": 1.0})
    q, _ = load_mvar(n)
    assert (-n.loads.at["plant", "sign"] * q["plant"]).tolist() == pytest.approx([0.0, 4 * tan(0.95), 0.0])


def test_a_unit_that_is_no_load_of_the_project_is_left_out():
    assert campus_load_pf(spec(unit(None, 10, 0.8, "user"), unit("gen", 10, 0.8, "user", kind="genset"))).empty


def test_the_projects_kind_applies_where_the_campus_file_names_none():
    file = campus_load_pf(spec(unit("hall", 10, 0.9, "user")))
    _, table = load_mvar(net(hall={"p_set": 10.0}), {"hall": "it"}, file)
    assert (table.at[0, "source"], table.at[0, "kind"]) == (CAMPUS_FILE, "it")


def test_a_split_load_of_0_mw_keeps_the_power_factor_of_its_first_unit():
    file = campus_load_pf(spec(unit("a", 0, 0.9, "user"), unit("a", 0, 0.8, "user")))
    assert file.loc["a", "pf"] == 0.9


def test_a_link_that_draws_power_into_another_carrier_is_named():
    n = net(a={"p_set": 1.0})
    bus = n.loads.at["a", "bus"]
    n.add("Bus", ["h2", "cells"], carrier=["H2", "battery"])
    n.add("Bus", "lv", carrier="AC")
    n.add("Link", ["electrolyser", "idle", "tie", "charger", "fuel cell"], bus0=[bus, bus, bus, bus, "h2"],
          bus1=["h2", "h2", "lv", "cells", bus])
    n.add("Store", "pack", bus="cells")
    assert links_at_pf_one(n) == []                                       # not solved: nothing drawn
    for name, mw in (("electrolyser", 5.0), ("idle", 1e-6), ("tie", 5.0), ("charger", 5.0), ("fuel cell", 5.0)):
        n.links_t.p0[name] = [0.0, mw, 0.0]
    assert links_at_pf_one(n) == ["electrolyser", "charger"]
    n.stores["charger"] = "charger"                                       # a marked storage: a converter, not a load
    assert links_at_pf_one(n) == ["electrolyser"]


@pytest.mark.parametrize("pf", [math.nan, 0, -0.9, 1.01, True, "0.9", None])
def test_a_typed_power_factor_no_load_can_have_is_refused_by_name(pf):
    unit = {"kind": "load", "pypsa_name": "cooling", "p_mw": {"value": 5.0}, "pf": {"value": pf, "source": "user"}}
    with pytest.raises(ContractError, match="power factor of load cooling in the campus file must be above 0"):
        campus_load_pf({"campus": {"units": {"C": unit}}})
    unit["pf"]["source"] = "assumed"  # the draft's own number is not used
    assert campus_load_pf({"campus": {"units": {"C": unit}}}).empty
