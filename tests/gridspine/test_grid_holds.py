# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""How far the grid holds an outage without a load flow solution (engine check E2-18)."""

import cmath
import math

import pandapower as pp
import pytest

from gridspine.static import capacity
from gridspine.static.capacity import (
    _evaluate,
    _left_out,
    _State,
    capacity_ac,
    grid_holds,
)
from tests.gridspine.test_loading_both_ends import _branch_set, _connection, _weak


def _limit_of_one_line(p, q, km=80.0, z=0.06 + 0.35j, c_nf=10.0, kv=110.0):
    """
    The largest multiple of p + jq (MVA) that one line from a stiff source carries, and the voltage there (pu):
    the discriminant of V^4 + (2(RP + XQ) - E^2) V^2 + |Z|^2 |S|^2 = 0, with the line's end charging in E and Z.
    """
    y = 2j * math.pi * 50 * c_nf * 1e-9 * km / 2
    zl = z * km
    e, zt = kv / (1 + y * zl), zl / (1 + y * zl)
    s = math.hypot(p, q)
    along = zt.real * p + zt.imag * q
    k = abs(e) ** 2 / (2 * (abs(zt) * s + along))
    return k, math.sqrt(abs(e) ** 2 / 2 - k * along) / kv


def _outage(net, cid):
    cset = _branch_set(net)
    return next(cset[cset["contingency_id"] == cid].itertuples(index=False))


@pytest.mark.parametrize("load", [190.0, 175.0])
def test_the_share_of_the_load_is_the_limit_of_the_line_that_is_left(load):
    net = _weak(load)
    k, v = _limit_of_one_line(load, 10.0)
    assert k < 1
    share, vm, bus = grid_holds(net, _outage(net, "A-B-1"))
    assert share == math.floor(100 * k) and bus == "B"
    # the voltage at a share just below the limit lies above the limit's own
    assert v - 0.005 < vm < v + 0.12


def test_the_grid_is_left_as_it_was():
    net = _weak()
    pp.runpp(net)
    before = net.line["in_service"].copy(), net.load.copy(), net.res_bus.copy()
    grid_holds(net, _outage(net, "A-B-1"))
    assert net.line["in_service"].equals(before[0]) and net.load.equals(before[1])
    assert net.res_bus.equals(before[2])


def _with_units(load):
    """One line left, and at the load's bus a static generator S1 (40 MW, 30 Mvar)."""
    net = _weak(load)
    net.line.loc[net.line["name"] == "W2", "in_service"] = False
    b = net.bus.index[net.bus["name"] == "B"][0]
    pp.create_sgen(net, b, 40.0, 30.0, name="S1")
    return net, b


def _unit(net, name):
    unit = _branch_set(net).iloc[0].copy()
    unit["contingency_id"], unit["kind"], unit["element_ids"] = name, "unit", (name,)
    return unit


def test_a_static_generator_is_scaled_with_the_load_and_can_be_the_outage():
    net, b = _with_units(270.0)
    pp.create_gen(net, b, 60.0, vm_pu=1.0, name="G1", min_p_mw=0.0, max_p_mw=80.0)
    k, _ = _limit_of_one_line(270.0 - 40.0, 10.0 - 30.0)
    assert k < 1 and grid_holds(net, _unit(net, "G1"))[0] == math.floor(100 * k)
    net, _ = _with_units(230.0)
    k, _ = _limit_of_one_line(230.0, 10.0)
    assert grid_holds(net, _unit(net, "S1"))[0] == math.floor(100 * k)


def test_a_generator_that_stays_in_service_is_scaled_with_the_load():
    """It holds the voltage at 1 pu, so the line's limit is that between two fixed voltages."""
    net, b = _with_units(500.0)
    pp.create_gen(net, b, 80.0, vm_pu=1.0, name="G1", min_p_mw=0.0, max_p_mw=90.0)
    z = (0.06 + 0.35j) * 80
    most = 110**2 / abs(z) * (1 - z.real / abs(z))
    share, vm, _ = grid_holds(net, _unit(net, "S1"))
    assert share == math.floor(100 * most / (500.0 - 80.0)) and vm == pytest.approx(1.0)


def test_a_share_is_found_where_a_lower_one_has_no_solution(monkeypatch):
    """With little load a generator's lowest reactive power can be too much."""
    net = _weak(100.0)
    full = float(net.load["p_mw"].sum())

    def solve(work):
        pp.runpp(work)
        return True if 0.62 <= float(work.load["p_mw"].sum()) / full < 0.975 else None

    monkeypatch.setattr(capacity.QL, "solve", solve)
    assert grid_holds(net, _outage(net, "A-B-1"))[0] == 97


def test_without_a_solution_at_any_load_there_is_no_share():
    net = _weak()
    net.line["x_ohm_per_km"] = 1e5
    assert grid_holds(net, _outage(net, "A-B-1")) is None


def test_the_connection_and_the_capacity_say_how_far_the_grid_holds():
    net = _weak()
    share, vm, _ = grid_holds(net, _outage(net, "A-B-1"))
    says = (
        "The grid itself does not hold this hour's full load and generation there: "
        f"up to {share} % with A-B-1 out (lowest voltage then {vm:.2f} pu, at B), "
        f"up to {share} % with A-B-2 out (lowest voltage then {vm:.2f} pu, at B). "
        "Check the grid's data and the generators' reactive power limits for these outages, or choose another hour"
    )
    row = _connection(net, 5.0)
    assert row["status"] == "not_judged" and f". {says}. No new" in row["detail"]
    assert f". {says}." in _connection(net, 600.0)["detail"]
    got = capacity_ac(net, "C", "load", _branch_set(net))
    assert math.isnan(got["capacity_mw"]) and got["not_evaluated"].endswith(f". {says}")


def test_a_calculation_without_a_solution_at_any_load_says_that_instead(monkeypatch):
    net = _weak()
    monkeypatch.setattr(capacity, "grid_holds", lambda *_a: None)
    unsolved = _left_out(
        net, _branch_set(net), _evaluate(net, _branch_set(net)), "now"
    )[0]
    assert unsolved.endswith(
        "(A-B-1, A-B-2). No solution was found at a lower load either: A-B-1, A-B-2. "
        "Check the grid's data and the generators' reactive power limits for these outages, or choose another hour"
    )


@pytest.mark.parametrize("both", [False, True])
def test_an_outage_that_solves_at_full_load_from_another_start_is_not_said_to_fail_there(
    monkeypatch, both
):
    net = _weak()
    monkeypatch.setattr(
        capacity,
        "grid_holds",
        lambda net, o, _s: (
            100 if both or o.contingency_id == "A-B-1" else 94,
            0.81,
            "B",
        ),
    )
    text = _left_out(net, _branch_set(net), _evaluate(net, _branch_set(net)), "now")[0]
    start = "At full load and generation a solution was found only from another starting point: with A-B-1 out "
    if both:
        assert "does not hold" not in text
        assert (
            f"{start}(lowest voltage 0.81 pu at B), with A-B-2 out (lowest voltage 0.81 pu at B). "
            "Treat these outages as close to the grid's limit. Check" in text
        )
    else:
        assert (
            "there: up to 94 % with A-B-2 out (lowest voltage then 0.81 pu, at B). "
            + start
            in text
        )
        assert "(lowest voltage 0.81 pu at B). Treat this outage as close" in text


def test_only_the_named_outages_are_looked_at(monkeypatch):
    net, asked = _weak(), []
    monkeypatch.setattr(
        capacity, "grid_holds", lambda n, o, _s: asked.append(o.contingency_id)
    )
    state = _State(None, None, {str(i): (False, False, None, None) for i in range(5)})
    cset = _branch_set(net).iloc[[0] * 5].assign(contingency_id=[*"01234"])
    text = _left_out(net, cset, state, "now")[0]
    assert asked == ["0", "1", "2"] and "(0, 1, 2 and 2 more)" in text


def test_the_limit_formula_against_a_search():
    """The formula above, held against the quartic itself."""
    k, v = _limit_of_one_line(190.0, 10.0)
    y = 2j * math.pi * 50 * 10e-9 * 80 / 2
    zl = (0.06 + 0.35j) * 80
    e, zt = 110 / (1 + y * zl), zl / (1 + y * zl)

    def solves(m):
        p, q = 190 * m, 10 * m
        b = 2 * (zt.real * p + zt.imag * q) - abs(e) ** 2
        return b * b - 4 * abs(zt) ** 2 * (p * p + q * q) >= 0

    assert solves(k * 0.9999) and not solves(k * 1.0001)
    assert 0.4 < v < 0.7 and cmath.isfinite(e)


def test_one_outage_is_said_in_the_singular():
    net = _weak()
    cset = _branch_set(net)
    cset = cset[cset["contingency_id"] != "A-B-2"]
    text = _left_out(net, cset, _evaluate(net, cset), "now")[0]
    assert "there: up to" in text and "limits for this outage, or" in text
