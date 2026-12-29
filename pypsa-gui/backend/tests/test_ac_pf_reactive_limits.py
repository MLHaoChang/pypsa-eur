# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The AC power flow names the machines that give more reactive power than they can (engine check E2-21).

The reactive power that the slack gives on the two-bus line is worked out here from the line's own equation.
"""

import math

import pypsa
import pytest
from fastapi import HTTPException
from routers.io import _matpower_text, _parse_matpower
from services.adequacy.eh_columns import check_reactive_pair
from services.network_crud import _refuse_reversed_grid_strength
from services.results import stored_flow

from tests.test_ac_pf_honest_hours import _solve, _two_buses


def _sent_mvar(p, q=20.0, r=6.0, x=40.0, v=110.0):
    """Mvar that go into a line which delivers p + jq to its far end."""
    b = 2 * (r * p + x * q) - v**2
    v2 = (-b + math.sqrt(b**2 - 4 * (r**2 + x**2) * (p**2 + q**2))) / 2
    return q + x * (p**2 + q**2) / v2


NONE = {"beyond": [], "at_limit": [], "unsettled": 0, "not_stated": []}


def _reactive(n):
    return _solve(n)["ac_pf_notes"]["reactive"]


def test_the_hours_beyond_a_limit_are_counted_with_the_worst_of_them():
    n = _two_buses([60, 90, 110], 3)
    n.generators.loc["g", ["q_min_mvar", "q_max_mvar"]] = [-50.0, 40.0]
    need = [_sent_mvar(p) for p in (60, 90, 110)]
    assert need[0] < 40 < need[1] < need[2]
    got = _reactive(n)
    (row,) = got["beyond"]
    assert row["worst_mvar"] == pytest.approx(need[2], rel=1e-6)
    assert {
        k: row[k] for k in ("bus", "generators", "hours", "limit_mvar", "side")
    } == {
        "bus": "a",
        "generators": ["g"],
        "hours": 2,
        "limit_mvar": 40.0,
        "side": "max",
    }
    assert got["not_stated"] == []


def test_below_the_minimum_counts_too():
    n = _two_buses([60], 1)
    n.generators.loc["g", ["q_min_mvar", "q_max_mvar"]] = [90.0, 200.0]
    (row,) = _reactive(n)["beyond"]
    assert (row["side"], row["limit_mvar"], row["hours"]) == ("min", 90.0, 1)


@pytest.mark.parametrize("stated", [(), ("q_max_mvar",), ("q_min_mvar",)])
def test_a_limit_that_is_not_stated_is_said_and_not_assumed(stated):
    n = _two_buses([100], 1)
    for col in stated:
        n.generators.loc["g", col] = 500.0 if col == "q_max_mvar" else -500.0
    assert _reactive(n) == {**NONE, "not_stated": ["g"]}


def test_two_machines_on_one_bus_are_judged_together():
    """The flow gives the reactive power of both to one of them."""
    n = _two_buses([100], 1)
    n.add("Generator", "h", bus="a", p_nom=50, marginal_cost=2, control="PV")
    need = _sent_mvar(100)
    n.generators["q_min_mvar"], n.generators["q_max_mvar"] = -50.0, 0.6 * need
    assert _reactive(n)["beyond"] == []
    n.generators["q_max_mvar"] = 0.4 * need
    (row,) = _reactive(n)["beyond"]
    assert row["generators"] == ["g", "h"]
    assert row["limit_mvar"] == pytest.approx(0.8 * need)
    assert row["worst_mvar"] == pytest.approx(need, rel=1e-6)


def test_where_none_is_set_to_hold_the_voltage_only_the_one_the_flow_took_counts():
    n = _two_buses([60], 1)
    n.generators["control"] = "PQ"
    n.add("Generator", "sun", bus="a", p_nom=5, marginal_cost=0, control="PQ")
    assert _reactive(n)["not_stated"] == ["g"]


def test_a_machine_that_is_off_or_holds_no_voltage_is_not_named():
    n = _two_buses([60], 1)
    n.add("Generator", "off", bus="b", p_nom=5, control="PV", active=False)
    n.add("Generator", "fixed", bus="b", p_nom=5, marginal_cost=9, control="PQ")
    n.generators.loc["g", ["q_min_mvar", "q_max_mvar"]] = [-500.0, 500.0]
    assert _reactive(n) == NONE


def test_the_stored_notes_come_back_and_an_older_flow_has_none():
    n = _two_buses([100], 1)
    n.generators.loc["g", "q_max_mvar"] = 40.0
    notes = _solve(n)["ac_pf_notes"]
    assert stored_flow.notes(notes)["reactive"] == notes["reactive"]
    old = {k: v for k, v in notes.items() if k != "reactive"}
    assert stored_flow.notes(old) == old
    for damaged in (
        "x",
        {"beyond": []},
        {"beyond": [], "not_stated": []},
        {**NONE, "beyond": [{}]},
        {**NONE, "at_limit": [{}]},
        {**NONE, "unsettled": -1},
        {**NONE, "not_stated": [3]},
    ):
        assert stored_flow.notes(notes | {"reactive": damaged})["reactive"] is None


def test_a_matpower_case_keeps_the_limits_and_invents_none():
    n = _two_buses([60], 1)
    n.add("Generator", "free", bus="b", p_nom=5, control="PV")
    n.generators.loc["g", ["q_min_mvar", "q_max_mvar"]] = [-12.5, 40.0]
    back = pypsa.Network()
    _parse_matpower(back, _matpower_text(n))
    got = back.generators[["q_min_mvar", "q_max_mvar"]]
    assert got.iloc[0].tolist() == [-12.5, 40.0]
    assert got.iloc[1].isna().all()


def test_a_minimum_above_the_maximum_is_refused():
    row = {"q_min_mvar": 5.0, "q_max_mvar": 4.0}
    with pytest.raises(HTTPException, match="Minimum reactive power"):
        _refuse_reversed_grid_strength("Generator", row)
    check_reactive_pair(
        "Generator", row, {"p_nom": 1.0}
    )  # an unrelated edit of an imported pair
    check_reactive_pair("Generator", {"q_min_mvar": -5.0, "q_max_mvar": -4.0})
    check_reactive_pair("Generator", {"q_min_mvar": 5.0, "q_max_mvar": None})
