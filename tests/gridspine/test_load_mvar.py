# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The Mvar the project's own load flow takes for each load, and from where (LOAD-PF-2, engine check E2-14)."""

import math

import numpy as np
import pandas as pd
import pytest

from gridspine.ingest.load_pf import (
    CAMPUS_FILE,
    DEFAULT,
    STATED,
    campus_load_pf,
    campus_pf_of,
    link_mvar,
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
    file = campus_load_pf(
        spec(
            unit(
                "hall", 10, 0.98, "assumed", load_kind={"value": "it", "source": "user"}
            )
        )
    )
    q, table = load_mvar(net(hall={"p_set": 10.0}), {}, file)
    assert (table.at[0, "source"], table.at[0, "kind"]) == (DEFAULT, "it")
    assert q["hall"].iloc[0] == pytest.approx(10 * tan(0.98))


def test_a_load_that_feeds_in_draws_no_mvar_whatever_its_sign():
    n = net(plant={"p_set": [10.0, -4.0, 0.0], "sign": 1.0})
    q, _ = load_mvar(n)
    assert (-n.loads.at["plant", "sign"] * q["plant"]).tolist() == pytest.approx(
        [0.0, 4 * tan(0.95), 0.0]
    )


def test_a_unit_that_is_no_load_of_the_project_is_left_out():
    assert campus_load_pf(
        spec(unit(None, 10, 0.8, "user"), unit("gen", 10, 0.8, "user", kind="genset"))
    ).empty


def test_the_projects_kind_applies_where_the_campus_file_names_none():
    file = campus_load_pf(spec(unit("hall", 10, 0.9, "user")))
    _, table = load_mvar(net(hall={"p_set": 10.0}), {"hall": "it"}, file)
    assert (table.at[0, "source"], table.at[0, "kind"]) == (CAMPUS_FILE, "it")


def test_a_split_load_of_0_mw_keeps_the_power_factor_of_its_first_unit():
    file = campus_load_pf(spec(unit("a", 0, 0.9, "user"), unit("a", 0, 0.8, "user")))
    assert file.loc["a", "pf"] == 0.9


def linked():
    """20 MW at a power factor of 0.95 draw 6.574 Mvar; at 0.8, 15."""
    n = net()
    n.add("Bus", ["ac", "ac2"], v_nom=20.0)
    n.add("Bus", ["h2", "cells"], carrier=["H2", "battery"])
    return n


def link(n, name, p0, bus0="ac", bus1="h2", **kw):
    n.add("Link", name, bus0=bus0, bus1=bus1, p_nom=100.0, **kw)
    n.links_t.p0[name] = p0


def drawn(n, campus=None):
    q, table = link_mvar(n, campus)
    return {b: [round(x, 3) for x in q[b]] for b in q}, table.set_index("load")[
        ["pf", "source"]
    ].T.to_dict("list")


def test_a_link_into_another_carrier_draws_mvar_with_its_solved_mw():
    n = linked()
    link(n, "electrolyser", [20.0, 0.0, 10.0])
    link(n, "idle", [0.0, 1e-6, 0.0])
    link(n, "tie", [5.0, 5.0, 5.0], bus1="ac2")
    link(n, "charger", [5.0, 0.0, 0.0], bus1="cells")
    link(n, "off", [9.0, 9.0, 9.0], active=False)
    n.stores["charger"] = pd.Series(dtype=object)
    n.add("Store", "pack", bus="cells")
    n.stores["charger"] = "charger"  # a marked storage: a converter, not a load
    assert drawn(n) == (
        {"ac": [6.574, 0.0, 3.287]},
        {"electrolyser": [0.95, "assumed"]},
    )
    n.stores["charger"] = ""
    assert set(drawn(n)[1]) == {"electrolyser", "charger"}


def test_a_link_reads_the_power_factor_typed_in_the_campus_file():
    n = linked()
    link(n, "electrolyser", [20.0, 0.0, 10.0])

    def typed(pf, source="user"):
        return campus_load_pf(spec(unit("electrolyser", 20, pf, source)))

    assert drawn(n, typed(0.8)) == (
        {"ac": [15.0, 0.0, 7.5]},
        {"electrolyser": [0.8, "campus file"]},
    )
    assert drawn(n, typed(1)) == (
        {"ac": [0.0, 0.0, 0.0]},
        {"electrolyser": [1.0, "campus file"]},
    )
    assert drawn(n, typed(0.8, "assumed")) == drawn(n)


def test_only_the_power_a_link_draws_counts_at_whichever_port():
    n = linked()
    link(n, "two-way", [20.0, -30.0, 0.0])
    link(n, "fuel cell", [40.0, 40.0, 40.0], bus0="h2", bus1="ac2", efficiency=0.5)
    assert drawn(n)[0] == {"ac": [6.574, 0.0, 0.0]}
    # run backwards: takes 20 MW from ac2 for 40 MW of hydrogen
    n.links_t.p0["fuel cell"] = [-40.0, 40.0, 0.0]
    assert drawn(n)[0] == {"ac": [6.574, 0.0, 0.0], "ac2": [6.574, 0.0, 0.0]}
    # a compressor on a further port, 0.1 MW for each MW of gas, and one with an hourly share
    n = linked()
    n.add("Bus", "h2b", carrier="H2")
    link(
        n,
        "pipe",
        [200.0, 100.0, 0.0],
        bus0="h2",
        bus1="h2b",
        bus2="ac",
        efficiency2=-0.1,
    )
    link(n, "hvdc", [50.0, 50.0, 50.0], bus1="ac2", bus2="ac", efficiency2=0.0)
    assert drawn(n) == ({"ac": [6.574, 3.287, 0.0]}, {"pipe": [0.95, "assumed"]})
    n.links_t.efficiency2 = pd.DataFrame({"pipe": [-0.1, -0.2, 0.0]}, index=n.snapshots)
    assert drawn(n)[0] == {"ac": [6.574, 6.574, 0.0]}
    # a line between two AC buses that takes 0.4 MW for each MW it carries from a third
    n = linked()
    link(n, "hvdc", [50.0, 0.0, 0.0], bus1="ac2", bus2="ac", efficiency2=-0.4)
    assert drawn(n) == ({"ac": [6.574, 0.0, 0.0]}, {"hvdc": [0.95, "assumed"]})


@pytest.mark.parametrize("pf", [math.nan, 0, -0.9, 1.01, True, "0.9", None])
def test_a_typed_power_factor_no_load_can_have_is_refused_by_name(pf):
    unit = {
        "kind": "load",
        "pypsa_name": "cooling",
        "p_mw": {"value": 5.0},
        "pf": {"value": pf, "source": "user"},
    }
    with pytest.raises(
        ContractError,
        match="power factor of load cooling in the campus file must be above 0",
    ):
        campus_load_pf({"campus": {"units": {"C": unit}}})
    unit["pf"]["source"] = "assumed"  # the draft's own number is not used
    assert campus_load_pf({"campus": {"units": {"C": unit}}}).empty


def _shared(**link):
    """A load and an electrolyser of one name on bus "b": 10 MW and 20 MW, solved."""
    n = net(e={"p_set": 10.0})
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "e", bus0=n.loads.at["e", "bus"], bus1="h2", p_nom=30.0, **link)
    n.links_t.p0 = pd.DataFrame({"e": 20.0}, index=n.snapshots)
    return n


def _pf_of(n, *units):
    """The power factors of the load and the Link, and the names whose number was not used."""
    campus, names = campus_pf_of(n, campus_load_pf(spec(*units)))
    loads, links = load_mvar(n, campus=campus)[1], link_mvar(n, campus)[1]
    return row(loads, "e")["pf"], None if links.empty else row(links, "e")["pf"], names


@pytest.mark.parametrize(
    ("load", "link", "names"),
    [
        ((0.95, "assumed"), (0.8, "user"), ["e"]),
        ((0.8, "user"), (0.95, "assumed"), ["e"]),
        ((0.9, "user"), (0.8, "user"), ["e"]),
        ((0.95, "assumed"), (0.95, "assumed"), []),
    ],
)
def test_a_load_and_a_link_of_one_name_take_nothing_from_the_file(load, link, names):
    units = unit("e", 10, *load), unit("e", 20, *link)
    n = _shared()
    assert _pf_of(n, *units) == (0.95, 0.95, names)
    # also from a file that has only one of the two
    assert _pf_of(n, units[1]) == (0.95, 0.95, names if link[1] == "user" else [])


def test_after_the_link_has_another_name_each_has_its_own_number():
    n = _shared()
    n.links, n.links_t.p0 = (
        n.links.rename(index={"e": "ely"}),
        n.links_t.p0.rename(columns={"e": "ely"}),
    )
    campus, names = campus_pf_of(
        n,
        campus_load_pf(spec(unit("e", 10, 0.9, "user"), unit("ely", 20, 0.8, "user"))),
    )
    assert names == []
    assert row(load_mvar(n, campus=campus)[1], "e")["pf"] == 0.9
    assert row(link_mvar(n, campus)[1], "ely")["pf"] == 0.8


@pytest.mark.parametrize("why", ["off", "hydrogen", "fuel cell", "backwards"])
def test_a_link_that_does_not_draw_leaves_the_load_its_number(why):
    n = _shared(active=why != "off")
    if why == "hydrogen":
        n.links.loc["e", "bus0"] = "h2"
    if why == "backwards":  # its limits let it deliver only
        n.links.loc["e", ["p_min_pu", "p_max_pu"]] = [-1.0, 0.0]
    if why == "fuel cell":
        n.links.loc["e", ["bus0", "bus1"]] = n.links.loc[
            "e", ["bus1", "bus0"]
        ].to_numpy()
    assert _pf_of(n, unit("e", 10, 0.8, "user"))[::2] == (0.8, [])
    # two loads of the name: one of them can be the Link, from a draft before the change
    two = unit("e", 10, 0.8, "user"), unit("e", 20, 0.8, "user")
    assert _pf_of(n, *two)[::2] == (0.95, ["e"])
    # with shares they are the parts of one load
    parts = [{**u, "pypsa_share": 0.5} for u in two]
    assert _pf_of(n, *parts)[::2] == (pytest.approx(0.8), [])


@pytest.mark.parametrize("off", [True, False])
def test_a_load_that_does_not_count_leaves_the_link_its_number(off):
    n = _shared()
    if off:
        n.loads.loc["e", "active"] = False
    else:
        n.loads.loc["e", "bus"] = "h2"
    campus, names = campus_pf_of(n, campus_load_pf(spec(unit("e", 20, 0.8, "user"))))
    assert names == [] and row(link_mvar(n, campus)[1], "e")["pf"] == 0.8


def test_a_split_load_whose_name_no_link_has_counts_as_before():
    n = net(a={"p_set": 10.0})
    file = campus_load_pf(spec(unit("a", 10, 0.8, "user"), unit("a", 20, 0.8, "user")))
    campus, names = campus_pf_of(n, file)
    assert campus is file and names == []
    assert campus_pf_of(n, None) == (None, [])


def test_the_draft_says_that_two_elements_have_one_name():
    n = solved_hub()
    before = draft_campus(n)
    assert not any("cannot tell them apart" in x for x in before.skipped)
    load = n.loads.index[0]
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", load, bus0=n.loads.at[load, "bus"], bus1="h2", p_nom=5.0)
    draft = draft_campus(n)
    ids = [
        k for k, u in draft.spec["campus"]["units"].items() if u["pypsa_name"] == load
    ]
    assert len(ids) == 2
    (line,) = [x for x in draft.skipped if "cannot tell them apart" in x]
    assert line == (
        f"units {ids[0]} and {ids[1]} are both called “{load}” in the project, so the study cannot tell them "
        "apart. Rename one of them there and draft again"
    )
    n.add("StorageUnit", load, bus=n.loads.at[load, "bus"], p_nom=5.0, max_hours=2.0)
    (line,) = [x for x in draft_campus(n).skipped if "cannot tell them apart" in x]
    assert line.endswith(
        f" are all called “{load}” in the project, so the study cannot tell them apart. "
        "Give each its own name there and draft again"
    )
    assert line.count(",") == 2 and line.count(" and ") == 2
