# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A machine at its reactive limit lets the voltage go in the AC power flow (engine check E2-21).

On the two-bus line the voltage of the far end is worked out here from the line's own equation.
"""

import math

import numpy as np
import pandas as pd
import pytest

from services.results import stored_flow
from services.solver import pf_reactive
from tests.test_ac_pf_honest_hours import _flow, _solve, _two_buses


def _far_volts(p, q, r=6.0, x=40.0, v=110.0):
    """p.u. at the far end of a line that delivers p + jq there."""
    b = 2 * (r * p + x * q) - v**2
    v2 = (-b + math.sqrt(b**2 - 4 * (r**2 + x**2) * (p**2 + q**2))) / 2
    return math.sqrt(v2) / v


def _held(loads, q_max=None, q_min=None, volts=1.0):
    """The load's bus holds ``volts`` with a machine that gives reactive power only."""
    n = _two_buses(loads, len(loads))
    n.add("Generator", "h", bus="b", p_nom=0.0, control="PV")
    n.buses["v_mag_pu_set"] = [1.0, volts]
    n.generators["q_max_mvar"], n.generators["q_min_mvar"] = np.nan, np.nan
    n.generators.loc["h", ["q_max_mvar", "q_min_mvar"]] = [
        math.nan if q_max is None else q_max,
        math.nan if q_min is None else q_min,
    ]
    return n


def _tables(out):
    return out["ac_pf_results"]


def test_the_voltage_falls_where_the_machine_stands_at_its_maximum():
    out = _solve(n := _held([10.0, 90.0, 110.0], q_max=30.0))
    q = _tables(out)["generators_t.q"]["h"]
    v = _tables(out)["buses_t.v_mag_pu"]["b"]
    assert q.iloc[0] < 30.0 and v.iloc[0] == pytest.approx(1.0, abs=1e-9)
    assert q.iloc[1:].tolist() == pytest.approx([30.0, 30.0], abs=1e-9)
    want = [_far_volts(p, 20.0 - 30.0) for p in (90.0, 110.0)]
    assert v.iloc[1:].tolist() == pytest.approx(want, rel=1e-6)
    assert out["ac_pf_converged_count"] == 3
    note = out["ac_pf_notes"]["reactive"]
    assert note["beyond"] == [] and note["unsettled"] == 0
    (row,) = note["at_limit"]
    assert (row["bus"], row["generators"], row["hours"], row["side"]) == (
        "b",
        ["h"],
        2,
        "max",
    )
    assert row["limit_mvar"] == 30.0
    assert row["worst_pu"] == pytest.approx(min(want), rel=1e-6)
    assert row["set_pu"] == 1.0
    assert stored_flow.notes(out["ac_pf_notes"])["reactive"] == note
    assert n.generators_t["q_set"].empty


def test_the_voltage_rises_where_the_machine_stands_at_its_minimum():
    out = _solve(_held([10.0], q_min=-5.0, volts=0.88))
    assert _tables(out)["generators_t.q"]["h"].iloc[0] == pytest.approx(-5.0)
    v = _tables(out)["buses_t.v_mag_pu"]["b"].iloc[0]
    assert v == pytest.approx(_far_volts(10.0, 25.0), rel=1e-6) and v > 0.88
    (row,) = out["ac_pf_notes"]["reactive"]["at_limit"]
    assert row["side"] == "min"


def test_without_limits_the_flow_is_the_same_as_before():
    free = _solve(_held([90.0, 110.0]))
    wide = _solve(_held([90.0, 110.0], q_max=500.0, q_min=-500.0))
    for key, table in _tables(free).items():
        pd.testing.assert_frame_equal(_tables(wide)[key], table, obj=key)
    assert free["ac_pf_notes"]["reactive"]["at_limit"] == []


def test_a_snapshot_without_a_solution_at_the_limit_keeps_the_flow_without_it_and_is_named():
    """160 MW reach the far end only with its voltage held."""
    out = _solve(_held([10.0, 160.0], q_max=1.0))
    assert _tables(out)["buses_t.v_mag_pu"]["b"].iloc[1] == pytest.approx(1.0)
    assert out["ac_pf_converged_count"] == 2
    note = out["ac_pf_notes"]["reactive"]
    assert note["unsettled"] == 1
    assert [(r["bus"], r["hours"]) for r in note["beyond"]] == [("b", 1)]


def test_the_bus_that_balances_the_grid_holds_its_voltage_and_is_named():
    n = _held([110.0])
    n.generators.loc["g", "q_max_mvar"] = 5.0
    note = _solve(n)["ac_pf_notes"]["reactive"]
    assert [r["bus"] for r in note["beyond"]] == ["a"] and note["at_limit"] == []


def test_the_network_keeps_its_inputs():
    n = _held([110.0], q_max=30.0)
    n.generators_t.q_set["h"] = pd.Series(4.0, n.snapshots)
    n.optimize(solver_name="highs")
    before = n.generators[["q_set", "control"]].copy()
    _flow(n)
    pd.testing.assert_frame_equal(n.generators[["q_set", "control"]], before)
    assert n.generators_t.q_set["h"].tolist() == [4.0]


@pytest.mark.parametrize("template", ["ieee14", "ieee39"])
def test_every_bus_of_a_known_grid_stands_at_a_limit_or_holds_its_voltage(template):
    import queue

    from services.ac_pf_service import run_ac_pf_stage
    from services.solver_service import SolverConfig
    from tests.test_run_profile_grid_only_templates import _template_network

    n = _template_network(template)
    assert n.optimize(solver_name="highs")[0] == "ok"
    out = run_ac_pf_stage(n, SolverConfig(), queue.Queue())
    note = out["ac_pf_notes"]["reactive"]
    assert note["unsettled"] == 0
    q, volts = _tables(out)["generators_t.q"], _tables(out)["buses_t.v_mag_pu"]
    gens = n.generators[(n.generators.control == "PV")]
    slack = out["ac_pf_slack_bus_used"]
    seen = 0
    for bus, group in gens.groupby("bus"):
        if bus == slack:
            continue
        total = q[group.index].sum(axis=1)
        most, least = group["q_max_mvar"].sum(), group["q_min_mvar"].sum()
        off = volts[bus] - n.buses.at[bus, "v_mag_pu_set"]
        tol = pf_reactive.TOL_MVAR + 1e-6
        assert (total <= most + tol).all() and (total >= least - tol).all()
        # Below its set point only at the maximum, above it only at the minimum.
        assert (total[off < -1e-5] >= most - tol).all()
        assert (total[off > 1e-5] <= least + tol).all()
        seen += int((off.abs() > 1e-5).sum())
    assert seen > 0


def test_the_plain_power_flow_keeps_to_the_limits_too():
    """Run through the mode that solves no optimisation: the same step, said in the log."""
    from services.solver import pf_parts
    from services.solver.pf_seed import run_pf

    n = _held([110.0], q_max=30.0)
    n.generators_t.p_set["g"] = 110.0
    said = []
    (_, kept), _ = pf_parts.solve(
        n, lambda m: pf_reactive.run(m, lambda sns: run_pf(m, None, snapshots=sns))
    )
    pf_reactive.say(kept, said.append)
    assert n.generators_t.q["h"].iloc[0] == pytest.approx(30.0)
    assert n.buses.at["b", "control"] == "PV"
    assert len(said) == 1 and "1 snapshot(s)" in said[0] and "(bus b)" in said[0]
