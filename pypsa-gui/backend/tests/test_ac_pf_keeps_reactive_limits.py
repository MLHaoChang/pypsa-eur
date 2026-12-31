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
    assert [(r["bus"], r["hours"]) for r in note["at_limit"]] == [("b", 1)]


def _parts(n):
    """``(kept, result, runs)``: the step on ``n`` by itself, and what each run of the flow returned."""
    from services.solver.pf_seed import run_pf

    runs = []

    def pf(snapshots):
        runs.append((snapshots, run_pf(n, None, snapshots=snapshots)))
        result, seeded = runs[-1][1]
        return {k: v.copy() for k, v in result.items()}, seeded

    (result, _), kept = pf_reactive.run(n, pf)
    return kept, result, runs


def test_the_figures_of_a_snapshot_come_from_the_flow_that_is_shown():
    n = _held([10.0, 110.0, 160.0], q_max=1.0)
    n.generators_t.p_set["g"] = [10.0, 110.0, 160.0]
    kept, result, runs = _parts(n)
    a, b, c = n.snapshots
    assert list(kept["at_limit"]) == [a, b] and kept["unsettled"] == [c]
    first, again = runs[0][1][0], next(r for sns, (r, _) in runs[1:] if b in sns)
    for key in ("n_iter", "error", "converged"):
        assert result[key].loc[[c]].equals(first[key].loc[[c]])
        assert result[key].loc[[b]].equals(again[key].loc[[b]])
    assert not first["error"].loc[b].equals(again["error"].loc[b])


def test_a_snapshot_that_goes_back_and_forth_is_named_and_the_others_keep_their_answer(
    monkeypatch,
):
    n = _held([90.0, 110.0], q_max=30.0)
    n.generators_t.p_set["g"] = [90.0, 110.0]
    real, seen = pf_reactive._wanted, []

    def undecided(net, holds, snapshots, pins, target):
        want = real(net, holds, snapshots, pins, target)
        if (restless := n.snapshots[1]) in want:
            want[restless] = {} if pins[restless] else {"b": "max"}
            seen.append(1)
        return want

    monkeypatch.setattr(pf_reactive, "_wanted", undecided)
    kept, _, _ = _parts(n)
    assert len(seen) > pf_reactive._ROUNDS
    assert kept["unsettled"] == [n.snapshots[1]]
    assert list(kept["at_limit"]) == [n.snapshots[0]]
    assert n.buses_t.v_mag_pu["b"].iloc[1] == pytest.approx(1.0)


def test_a_bus_takes_its_voltage_back_when_its_machine_can_hold_it():
    """The far bus pushes the near one to its minimum, until the far one stands at its own maximum."""
    n = _held([60.0], q_min=-5.0, q_max=60.0)
    n.add("Bus", "c", v_nom=110.0)
    n.add("Line", "bc", bus0="b", bus1="c", r=6.0, x=40.0, s_nom=500.0)
    n.add("Generator", "far", bus="c", p_nom=0.0, control="PV")
    n.buses.loc["c", "v_mag_pu_set"] = 1.15
    n.generators.loc["far", ["q_max_mvar", "q_min_mvar"]] = [10.0, -10.0]
    n.generators_t.p_set["g"] = 60.0
    kept, _, runs = _parts(n)
    assert kept == {
        "at_limit": {n.snapshots[0]: {"c": "max"}},
        "unsettled": [],
        "holds": {"g", "h", "far"},
        "slacks": {"a"},
    }
    assert len(runs) == 3  # both at a limit, then the near bus released
    assert n.buses_t.v_mag_pu["b"].iloc[0] == pytest.approx(1.0)
    assert n.generators_t.q["far"].iloc[0] == pytest.approx(10.0)
    assert n.generators_t.q["h"].iloc[0] == pytest.approx(25.82, abs=0.01)


def test_only_the_machines_that_exist_in_a_period_give_their_limit():
    """20 Mvar from one machine throughout, 60 more from one built in 2035, 5 from one that retires before."""
    n = _held([110.0, 110.0], q_max=20.0)
    n.snapshots = pd.MultiIndex.from_tuples([(2030, 0), (2040, 0)])
    n.investment_periods = [2030, 2040]
    n.generators_t.p_set["g"] = 110.0
    if "d" in n.loads.index:
        n.loads_t.p_set["d"] = 110.0
    for name, q_max, built, life in (("late", 60.0, 2035, 50), ("old", 5.0, 2000, 35)):
        n.add(
            "Generator",
            name,
            bus="b",
            p_nom=0.0,
            control="PV",
            build_year=built,
            lifetime=life,
        )
        n.generators.loc[name, "q_max_mvar"] = q_max
    kept, _, _ = _parts(n)
    assert [kept["at_limit"].get(sn) for sn in n.snapshots] == [{"b": "max"}, None]
    q = n.generators_t.q
    assert q[["h", "late", "old"]].iloc[0].tolist() == pytest.approx([20.0, 0.0, 5.0])
    volts = n.buses_t.v_mag_pu["b"]
    assert volts.iloc[0] == pytest.approx(_far_volts(110.0, 20.0 - 25.0), rel=1e-6)
    assert volts.iloc[1] == pytest.approx(1.0)
    # A bus whose only machine isn't built yet stands at no limit.
    n.remove("Generator", ["h", "old"])
    kept, _, _ = _parts(n)
    assert kept == {
        "at_limit": {},
        "unsettled": [],
        "holds": {"g", "late"},
        "slacks": {"a"},
    }


def test_the_bus_that_balances_the_grid_holds_its_voltage_and_is_named():
    n = _held([110.0])
    n.generators.loc["g", "q_max_mvar"] = 5.0
    note = _solve(n)["ac_pf_notes"]["reactive"]
    assert [r["bus"] for r in note["beyond"]] == ["a"] and note["at_limit"] == []
    assert note["beyond"][0]["balances"] is True


def test_the_network_keeps_its_inputs():
    n = _held([110.0], q_max=30.0)
    n.generators_t.q_set["h"] = pd.Series(4.0, n.snapshots)
    n.optimize(solver_name="highs")
    before = n.generators[["q_set", "control"]].copy()
    out = _flow(n)
    assert _tables(out)["generators_t.q"]["h"].tolist() == pytest.approx([30.0])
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
    kept = pf_reactive.nothing_kept()
    pf_parts.solve(n, lambda m: run_pf(m, None, kept=kept))
    pf_reactive.say(kept, said.append)
    assert n.generators_t.q["h"].iloc[0] == pytest.approx(30.0)
    assert n.buses.at["b", "control"] == "PV"
    assert len(said) == 1 and "1 snapshot(s)" in said[0] and "(bus b)" in said[0]


# ── lines that are open in some hours, and flows on a copy ────────


def test_the_limits_hold_in_every_hour_when_a_line_is_open_in_some():
    """Two equal lines, the second open in every other hour: half the impedance while both are there."""
    n = _held([110.0, 110.0, 10.0, 110.0], q_max=30.0)
    n.add("Line", "l2", bus0="a", bus1="b", r=6.0, x=40.0, s_nom=500)
    n.lines_t.s_max_pu["l2"] = [0.0, 1.0, 0.0, 1.0]
    out = _solve(n)
    q = _tables(out)["generators_t.q"]["h"]
    v = _tables(out)["buses_t.v_mag_pu"]["b"]
    one, both = _far_volts(110.0, -10.0), _far_volts(110.0, -10.0, r=3.0, x=20.0)
    assert v.tolist() == pytest.approx([one, both, 1.0, both], rel=1e-6)
    assert q.iloc[[0, 1, 3]].tolist() == pytest.approx([30.0] * 3, abs=1e-9)
    assert q.iloc[2] < 30.0
    # Delivered at the far end: all over one line, or half over each.
    p1 = _tables(out)["lines_t.p1"]
    assert (-p1["l"]).tolist() == pytest.approx([110.0, 55.0, 10.0, 55.0], abs=1e-4)
    assert (-p1["l2"]).tolist() == pytest.approx([0.0, 55.0, 0.0, 55.0], abs=1e-4)
    note = out["ac_pf_notes"]["reactive"]
    assert note["beyond"] == [] and note["unsettled"] == 0
    (row,) = note["at_limit"]
    assert (row["bus"], row["hours"], row["side"]) == ("b", 3, "max")
    assert row["worst_pu"] == pytest.approx(one, rel=1e-6)


def test_a_part_that_an_open_line_cuts_off_is_balanced_by_its_own_machine():
    """While cut off its machine holds the voltage whatever its limit; joined again, it stands at the limit."""
    n = _held([10.0, 10.0])
    n.add("Bus", "c", v_nom=110.0)
    n.add("Generator", "w", bus="c", p_nom=50.0, marginal_cost=5, control="PV")
    n.generators.loc["w", ["q_max_mvar", "q_min_mvar"]] = [5.0, -5.0]
    n.add("Load", "e", bus="c", p_set=10.0, q_set=20.0)
    n.add("Line", "bc", bus0="b", bus1="c", r=6.0, x=40.0, s_nom=500)
    n.lines_t.s_max_pu["bc"] = [0.0, 1.0]
    out = _solve(n)
    assert _tables(out)["generators_t.q"]["w"].tolist() == pytest.approx(
        [20.0, 5.0], abs=1e-4
    )
    volts = _tables(out)["buses_t.v_mag_pu"]["c"]
    assert volts.iloc[0] == pytest.approx(1.0) and volts.iloc[1] < 0.999
    note = out["ac_pf_notes"]["reactive"]
    (over,) = note["beyond"]
    assert (over["bus"], over["hours"], over["balances"]) == ("c", 1, True)
    (row,) = note["at_limit"]
    assert (row["bus"], row["hours"], row["side"]) == ("c", 1, "max")


def test_an_hour_that_does_not_count_as_solved_is_not_among_the_hours_at_a_limit():
    from services.solver.pf_seed import run_pf

    n = _held([110.0, 110.0], q_max=30.0)
    n.add("Bus", "c", v_nom=110.0)
    n.add("Load", "far", bus="c", p_set=5.0)
    n.add("Line", "bc", bus0="b", bus1="c", r=6.0, x=40.0, s_nom=500)
    n.lines_t.s_max_pu["bc"] = [0.0, 1.0]
    n.generators_t.p_set["g"] = [110.0, 115.0]
    kept = pf_reactive.nothing_kept()
    result, _ = run_pf(n, None, after_solve=True, kept=kept)
    assert result["converged"].all(axis=1).tolist() == [False, True]
    assert kept["at_limit"] == {n.snapshots[1]: {"b": "max"}}


def test_a_flow_on_a_copy_still_says_which_bus_balances_the_grid():
    """A part fed by a link alone makes the flow run on a copy of the network."""
    n = _held([110.0], q_max=30.0)
    n.generators.loc["g", ["q_max_mvar", "q_min_mvar"]] = [1.0, -1.0]
    n.add("Carrier", "H2")
    n.add("Bus", ["h1", "h2"], carrier="H2")
    n.add("Link", "make", bus0="b", bus1="h1", p_nom=50.0, efficiency=0.5)
    n.add("Link", "pipe", bus0="h1", bus1="h2", p_nom=50.0)
    n.add("Load", "use", bus="h1", p_set=1.0)
    out = _solve(n)
    assert _tables(out)["generators_t.q"]["h"].iloc[0] == pytest.approx(30.0)
    note = out["ac_pf_notes"]["reactive"]
    assert [(r["bus"], r["balances"]) for r in note["beyond"]] == [("a", True)]
    assert [(r["bus"], r["hours"]) for r in note["at_limit"]] == [("b", 1)]
    assert note["not_stated"] == ["h"]


def test_a_snapshot_whose_convergence_is_unknown_is_not_solved_again():
    n = _held([110.0, 110.0], q_max=30.0)
    n.generators_t.p_set["g"] = 110.0
    runs = []

    def pf(snapshots):
        runs.append(list(snapshots))
        result = n.pf(snapshots)
        if len(runs) == 1:
            result["converged"] = result["converged"].iloc[1:]
        return result, []

    _, kept = pf_reactive.run(n, pf)
    first, second = n.snapshots
    assert runs == [[first, second], [second]]
    assert list(kept["at_limit"]) == [second] and kept["unsettled"] == []


def test_a_machine_without_a_build_year_keeps_its_limit():
    """In a plan of one period the machine is there from that period on, as in the solve."""

    def told(build_year):
        n = _held([110.0], q_max=30.0)
        n.set_investment_periods([2040])
        n.generators.loc["h", ["build_year", "lifetime"]] = [build_year, 25.0]
        out = _flow_after_solve(n)
        return (
            _tables(out)["generators_t.q"]["h"].iloc[0],
            _tables(out)["buses_t.v_mag_pu"]["b"].iloc[0],
            out["ac_pf_notes"]["reactive"]["at_limit"][0]["generators"],
        )

    want = (30.0, _far_volts(110.0, 20.0 - 30.0))
    for build_year in (2040, 0):
        q, v, named = told(build_year)
        assert (q, v) == pytest.approx(want, rel=1e-6) and named == ["h"]


def _flow_after_solve(n):
    n.optimize(solver_name="highs", multi_investment_periods=True)
    return _flow(n)


def test_the_note_after_the_flow_reads_the_same_years():
    """A limit that no change of the voltage can keep: the slack's own machine, one period, no build year."""
    n = _two_buses([110.0], 1)
    n.set_investment_periods([2040])
    n.generators["q_min_mvar"], n.generators["q_max_mvar"] = -5.0, 5.0
    n.optimize(solver_name="highs", multi_investment_periods=True)
    n.generators["lifetime"] = 25.0
    (row,) = _flow(n)["ac_pf_notes"]["reactive"]["beyond"]
    assert (row["generators"], row["limit_mvar"]) == (["g"], 5.0)
