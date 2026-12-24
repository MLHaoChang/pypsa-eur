# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A plant whose unit size nobody entered counts as one unit, and the verdict says so (E4-56)."""

import pypsa
import pytest

from services.adequacy.link_supply import sampled_fleet
from services.adequacy.mc import mc_adequacy
from services.adequacy.one_unit import assumed_rows, assumed_text
from services.adequacy.run_assumptions import run_assumptions
from services.solver_service import SolverConfig


def _net(**plants):
    n = pypsa.Network()
    n.set_snapshots(range(24))
    n.add("Bus", "site", carrier="AC")
    n.add("Load", "load", bus="site", p_set=30.0)
    for name, more in plants.items():
        n.add(
            "Generator", name, bus="site", carrier="gas",
            **{"p_nom": 40.0, "outage_rate_value": 0.1, "outage_rate_basis": "FOR", "mttr_hours": 50.0} | more,
        )  # fmt: skip
    return n


def _result(n, **kw):
    return mc_adequacy(sampled_fleet(n, **kw), draws=500, seed=1, max_draws=500)


def test_the_result_names_the_plant_that_counts_as_one_unit():
    found = _result(
        _net(big={}, split={"p_nom_mod": 10.0}, safe={"outage_rate_value": 0.0})
    )["one_unit"]
    assert found == {
        "rows": [{"name": "big", "mw": 40.0, "units": 1, "sizes": ""}],
        "text": ", if the 40 MW of “big” are one unit (assumed)",
    }


def test_a_plant_without_capacity_yet_is_not_named():
    fleet = sampled_fleet(_net(big={}, none={"p_nom": 0.0}), keep_zero_capacity=True)
    assert {u.name for u in fleet.units} == {"big", "none"}
    assert [row["name"] for row in assumed_rows(fleet.units)] == ["big"]


def test_a_size_that_was_entered_says_nothing():
    assert "one_unit" not in _result(_net(big={"p_nom_mod": 40.0}))
    cfg = SolverConfig(firm_power_unit_mw={"big": 20.0})
    assert "one_unit" not in _result(_net(big={}), cfg=cfg)


@pytest.mark.parametrize(
    "count, text",
    [
        (2, ", if the 1 MW of “a” and the 2 MW of “b” are one unit each (assumed)"),
        (
            3,
            ", if the 1 MW of “a”, the 2 MW of “b” and the 3 MW of “c” are one unit each (assumed)",
        ),
        (
            5,
            ", if the 1 MW of “a”, the 2 MW of “b” and 3 more are one unit each (assumed)",
        ),
    ],
)
def test_several_plants_are_named_up_to_a_few(count, text):
    assert (
        assumed_text(
            [
                {"name": "abcde"[i], "mw": i + 1.0, "units": 1, "sizes": ""}
                for i in range(count)
            ]
        )
        == text
    )


def test_a_size_the_app_assumed_itself_is_said_as_it_is():
    n = _net(big={}, sized={"p_nom": 36.67})
    island = {"units": {"sized": {"unit_mw": {"value": 10.0, "source": "assumed"}}}}
    assert _result(n, island=island)["one_unit"]["text"] == (
        ", if the 40 MW of “big” are one unit and the 36.67 MW of “sized” are 4 units: 3 × 10 MW and 1 × 6.67 MW (assumed)"
    )
    rows = [
        r
        for r in run_assumptions(n, None, None, island)
        if r["label"].startswith("Unit size")
    ]
    assert [(r["entity"], r["shown"]) for r in rows] == [
        ("big", "one unit"),
        ("sized", "10 MW from the island settings"),
    ]


def _rows(n, cfg=None, island=None):
    return [
        r
        for r in run_assumptions(n, cfg, None, island)
        if r["key"].startswith("unit_size")
    ]


def test_the_open_item_goes_when_a_size_is_entered():
    n = _net(
        big={},
        unsolved={"p_nom": 0.0, "p_nom_extendable": True},
        split={"p_nom_mod": 10.0},
    )
    rows = _rows(n)
    assert [(r["component"], r["entity"], r["field"], r["shown"]) for r in rows] == [
        ("Generator", "big", "unit_size_mw", "one unit"),
        ("Generator", "unsolved", "unit_size_mw", "one unit"),
    ]
    (row,) = _rows(n, {"firm_power_unit_mw": {"big": 10.0}})
    assert row["entity"] == "unsolved"
    island = {"units": {"unsolved": {"unit_mw": {"value": 10.0, "source": "user"}}}}
    assert _rows(n, {"firm_power_unit_mw": {"big": 10.0}}, island) == []


def test_many_plants_end_in_one_row():
    rows = _rows(_net(**{f"g{i:02}": {} for i in range(15)}))
    assert len(rows) == 13
    assert rows[-1]["label"] == "Unit size (3 more plants)"
    assert rows[-1]["entity"] == ""


def test_a_supplying_link_is_an_open_item_too():
    n = _net()
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "h2 supply", bus="h2", carrier="H2", p_nom=100.0)
    n.add(
        "Link", "fuel cell", bus0="h2", bus1="site", p_nom=40.0, efficiency=0.5,
        outage_rate_value=0.1, outage_rate_basis="FOR", mttr_hours=50.0,
    )  # fmt: skip
    assert [(r["component"], r["entity"]) for r in _rows(n)] == [("Link", "fuel cell")]


def test_the_study_review_carries_the_words():
    from services.adequacy.eh_review import _one_unit

    text = ", if the 40 MW of “big” are one unit (assumed)"
    assert _one_unit({"one_unit": {"rows": [], "text": text}}) == text
    assert _one_unit({"one_unit": "?"}) == _one_unit({}) == ""
