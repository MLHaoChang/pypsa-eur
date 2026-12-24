"""
Load flow with the machines' reactive power limits (E2-21): ``static/q_limits`` and the outage screens on it.

Three independent answers to compare with: pandapower's own ``enforce_q_lims``
(where its answer obeys both rules), every combination of machines at a limit
on a small grid, and the limits brought in step by step from a solution without.
"""

import copy
import itertools
import json

import numpy as np
import pandapower as pp
import pandapower.networks as pn
import pandas as pd
import pytest

from gridspine.drivers.status import ranked_snapshots, stage_status
from gridspine.drivers.study import StudyConfig, run_study
from gridspine.ingest.pandapower_source import load_case39_res, registry_from_net
from gridspine.schema.contracts import ContractError
from gridspine.static import contingency as CON
from gridspine.static import q_limits as QL
from gridspine.static.capacity import capacity_ac, grid_holds
from gridspine.static.connection import Facility, assess_connection
from gridspine.static.contingency_set import branch_contingencies, take_out
from gridspine.static.loadflow import branch_keys, run_lf
from gridspine.templates.grid_codes import load_grid_code
from tests.gridspine.test_contingency import ISLANDING


def _grid(name, share=1.0, slack_limits=False):
    """A published grid; its slack without its stated limits unless asked, for the tests on the other machines."""
    net = getattr(pn, name)()
    if not slack_limits:
        net.ext_grid[["min_q_mvar", "max_q_mvar"]] = np.nan
    net.trafo["i0_percent"] = (
        0.0  # lightsim2grid does not solve the 118-bus case's negative ones
    )
    net.bus["name"] = [f"B{i}" for i in net.bus.index]
    net.gen["name"] = [f"G{i}" for i in net.gen.index]
    net.ext_grid["name"] = "SLACK"
    net.load[["p_mw", "q_mvar"]] *= share
    return net


def _set(net):
    lines = branch_contingencies(net)
    units = pd.DataFrame({c: None for c in lines.columns}, index=range(len(net.gen)))
    units["contingency_id"], units["kind"] = list(net.gen["name"]), "unit"
    units["element_ids"] = [[u] for u in net.gen["name"]]
    return pd.concat([lines, units], ignore_index=True)


def _unit(net, name):
    return next(
        r for r in _set(net).itertuples(index=False) if r.contingency_id == name
    )


def _without(net, row):
    work = copy.deepcopy(net)
    if row.kind == "unit":
        work.gen.loc[work.gen["name"] == row.contingency_id, "in_service"] = False
    else:
        k = next(
            k
            for k in branch_keys(net).itertuples(index=False)
            if (k.from_bus, k.to_bus, k.ckt) == (row.from_bus, row.to_bus, str(row.ckt))
        )
        take_out(work, k.element_type, k.element_index)
    return work


def _breaks(net):
    """The rules a solved ``net`` breaks, read from its result tables."""
    nodes = QL.machine_nodes(net)
    q = {k: float(net.res_gen.loc[n.gens, "q_mvar"].sum()) for k, n in nodes.items()}
    v = {k: float(net.res_bus.at[n.buses[0], "vm_pu"]) for k, n in nodes.items()}
    out = []
    for k, n in nodes.items():
        held = abs(v[k] - n.v_set) < 1e-6
        if q[k] > n.q_max + 0.02 or q[k] < n.q_min - 0.02:
            out.append((k, "beyond"))
        elif not held and not (
            (abs(q[k] - n.q_max) < 0.02 and v[k] < n.v_set)
            or (abs(q[k] - n.q_min) < 0.02 and v[k] > n.v_set)
        ):
            out.append((k, "wrong side"))
    return out


# --- the solve ----------------------------------------------------------------------------------------------


def test_the_118_bus_line_that_passed_at_0_929_pu_is_at_0_886():
    net = _grid("case118")
    net.line.at[171, "in_service"] = False
    free = copy.deepcopy(net)
    pp.runpp(free)
    assert free.res_bus["vm_pu"].min() == pytest.approx(0.929, abs=5e-4)
    assert QL.solve(net) is not None
    assert net.res_bus["vm_pu"].min() == pytest.approx(0.886, abs=5e-4)
    assert _breaks(net) == [] and _breaks(free) != []


@pytest.mark.parametrize(
    "name, share",
    [("case14", 1.0), ("case14", 1.15), ("case39", 1.0), ("case39", 1.15)],
)
def test_it_gives_pandapowers_own_answer(name, share):
    net = _grid(name, share)
    compared = 0
    for row in branch_contingencies(net).itertuples(index=False):
        ours, theirs = _without(net, row), _without(net, row)
        if CON.unsupplied_buses(ours):
            continue
        solved = QL.solve(ours)
        try:
            pp.runpp(theirs, enforce_q_lims=True)
        except pp.LoadflowNotConverged:
            assert solved is None, row.contingency_id
            continue
        if not _breaks(theirs):
            compared += 1
            assert ours.res_bus["vm_pu"].to_numpy() == pytest.approx(
                theirs.res_bus["vm_pu"].to_numpy(), abs=1e-6
            )
            assert ours.res_gen["q_mvar"].to_numpy() == pytest.approx(
                theirs.res_gen["q_mvar"].to_numpy(), abs=0.02
            )
    assert compared > 10


def test_a_machine_at_a_limit_is_released_when_it_could_hold_its_voltage_with_less():
    """Pandapower never releases one: on the 118-bus grid its answer breaks the rule in some outages."""
    net = _grid("case118", 1.05)
    broken = 0
    for i in net.line.index[100:140]:
        ours, theirs = copy.deepcopy(net), copy.deepcopy(net)
        for n in (ours, theirs):
            n.line.at[i, "in_service"] = False
        if CON.unsupplied_buses(ours):
            continue
        pp.runpp(theirs, enforce_q_lims=True)
        broken += bool(_breaks(theirs))
        assert QL.solve(ours) is not None and _breaks(ours) == [], i
    assert broken


def test_of_every_combination_of_machines_at_a_limit_it_finds_the_one_that_is_consistent():
    net = _grid("case14", 1.3)
    solved = QL.solve(net)
    good = []
    for sides in itertools.product((None, "max", "min"), repeat=len(solved.nodes)):
        fixed = {k: s for k, s in zip(solved.nodes, sides) if s}
        work = QL.model(net, solved.nodes, fixed)
        try:
            pp.runpp(work)
        except pp.LoadflowNotConverged:
            continue
        q = {
            k: float(work.res_gen.loc[n.gens, "q_mvar"].sum())
            for k, n in solved.nodes.items()
            if k not in fixed
        }
        v = {k: float(work.res_bus.at[k, "vm_pu"]) for k in solved.nodes}
        if not QL._wrong(solved.nodes, fixed, q, v):
            good.append(fixed)
    assert good == [solved.fixed] and len(solved.fixed) == 4


def _tight(share, v_set, limits):
    """The 14-bus grid with narrow limits at its four generators, out of a search over random ones."""
    net = _grid("case14", share)
    net.gen["vm_pu"] = v_set
    net.gen[["min_q_mvar", "max_q_mvar"]] = np.array(limits, dtype=float)
    return net


def test_a_base_case_is_solved_when_fixing_every_machine_at_once_goes_too_far():
    """All four are beyond a limit at first, and with all four fixed there is no solution."""
    net = _tight(
        1.54,
        [0.972, 1.078, 1.05, 1.03],
        [[-6.2, 23.5], [3.7, 22.1], [-22.6, -4.1], [22.5, 45.2]],
    )
    assert QL._settle(net, QL.machine_nodes(net), {}, None, {}) is None
    solved = QL.solve(net)
    assert solved is not None and set(solved.fixed.values()) == {"max"}
    assert _breaks(net) == [] and net.res_bus["vm_pu"].min() == pytest.approx(
        0.780, abs=1e-3
    )


@pytest.mark.parametrize(
    "share, v_set, limits, lowest",
    [
        (
            1.12,
            [1.049, 1.001, 0.979, 1.077],
            [[20.1, 26.5], [13.0, 21.1], [-15.2, 0.1], [33.9, 47.6]],
            0.7272,
        ),
        (
            1.35,
            [1.028, 1.054, 1.059, 1.026],
            [[37.3, 38.7], [7.7, 22.6], [25.2, 28.7], [32.9, 42.2]],
            0.7379,
        ),
    ],
)
def test_an_outage_is_solved_when_changing_every_machine_at_once_goes_too_far(
    share, v_set, limits, lowest
):
    net = _tight(share, v_set, limits)
    solved = QL.solve(net)
    row = _unit(net, "B4-B5-1")
    converged, _isl, _loading, vm = CON.limited_outcomes(net, solved, _set(net))[
        "B4-B5-1"
    ]
    assert converged and vm.min() == pytest.approx(lowest, abs=1e-3)
    alone = _without(net, row)
    assert QL.solve(alone) is not None and _breaks(alone) == []
    assert vm == pytest.approx(alone.res_bus["vm_pu"].to_numpy(), abs=2e-6)


def test_the_one_change_is_the_machine_furthest_beyond_a_limit_then_the_voltage_furthest_off():
    nodes = {k: QL.Node([k], [k], 1.0, -10.0, 20.0) for k in ("a", "b", "c", "d")}
    q = {"a": 25.0, "b": -40.0, "c": 20.0, "d": 20.0}
    v = {"a": 1.0, "b": 1.0, "c": 1.2, "d": 0.7}
    wrong = {"a": "max", "b": "min", "c": None, "d": None}
    assert QL.worst(nodes, wrong, q, v) == {"b": "min"}
    assert QL.worst(nodes, {"c": None, "d": None}, q, v) == {"d": None}


def _night():
    """An hour of the 39-bus year study: few units on, and two of them must give 140 and 150 Mvar at least."""
    net = load_case39_res()
    net.load[["p_mw", "q_mvar"]] *= 0.5598
    on = {"G_BUS_30": 900.0, "G_BUS_32": 658.88, "G_BUS_33": 378.84, "G_BUS_34": 152.4}
    net.gen["in_service"] = net.gen["name"].isin(on)
    net.gen["p_mw"] = net.gen["name"].map(on).fillna(0.0)
    net.sgen["p_mw"] = [449.42 if n.startswith("W_") else 0.0 for n in net.sgen["name"]]
    net.ext_grid[["min_q_mvar", "max_q_mvar"]] = np.nan
    return net


def test_several_machines_at_a_limit_do_not_end_on_the_low_voltage_solution():
    net = _night()
    assert QL.solve(net) is not None
    assert net.res_bus["vm_pu"].max() == pytest.approx(1.17, abs=0.01)
    assert _breaks(net) == []
    # the same answer when the limits come in step by step from the solution without them
    work, last, fixed = _night(), None, {}
    lo, hi = work.gen["min_q_mvar"].copy(), work.gen["max_q_mvar"].copy()
    for wider in np.arange(100.0, -1.0, -5.0):
        work.gen["min_q_mvar"], work.gen["max_q_mvar"] = lo - wider, hi + wider
        got = QL._settle(work, QL.machine_nodes(work), fixed, last, {})
        fixed, last = got.fixed, got.net.res_bus
    assert last["vm_pu"].to_numpy() == pytest.approx(
        net.res_bus["vm_pu"].to_numpy(), abs=1e-6
    )


def _short():
    """The 39-bus grid at 110 % load without two units: 0.926 pu without limits, no solution with them."""
    net = load_case39_res()
    net.sgen["p_mw"] *= 0.3
    net.load[["p_mw", "q_mvar"]] *= 1.1
    net.gen.loc[net.gen["name"].isin(["G_BUS_35", "G_BUS_36"]), "in_service"] = False
    return net


def test_no_solution_is_none_and_never_the_last_figure():
    net = _short()
    free = copy.deepcopy(net)
    pp.runpp(free)
    assert free.res_bus["vm_pu"].min() == pytest.approx(0.926, abs=5e-4)
    with pytest.raises(pp.LoadflowNotConverged):
        pp.runpp(free, enforce_q_lims=True)
    assert QL.solve(net) is None
    lf = run_lf(net)
    assert not lf.converged and lf.bus.empty
    assert "within its reactive power limits" in lf.reactive_note
    assert (
        "Cannot give what the grid needs: G_BUS" in lf.reactive_note
        and "Check these limits" in lf.reactive_note
    )


def test_a_machine_that_must_give_too_much_is_named_as_the_likely_cause():
    """Hour 3 of the 39-bus year: two units must give 140 and 150 Mvar and the grid needs none."""
    net = _night()
    net.gen["min_q_mvar"] += 400.0 * net.gen["name"].isin(["G_BUS_30", "G_BUS_32"])
    net.gen["max_q_mvar"] += 400.0
    assert QL.solve(net) is None
    note = run_lf(net).reactive_note
    assert (
        "Must give more than the grid needs: G_BUS_30 (at least 540 Mvar, needed"
        in note
    )
    assert "G_BUS_32 (at least 550 Mvar" in note and "Cannot give" not in note
    assert note.endswith("Check these limits.")


# --- the limits themselves ----------------------------------------------------------------------------------


def _two_bus(**gen):
    net = pp.create_empty_network(sn_mva=100)
    a, b = (pp.create_bus(net, 110, name=n) for n in ("A", "B"))
    pp.create_ext_grid(
        net, a, vm_pu=1.0, name="GRID", min_q_mvar=-500.0, max_q_mvar=500.0
    )
    pp.create_line_from_parameters(
        net,
        a,
        b,
        50,
        r_ohm_per_km=0.06,
        x_ohm_per_km=0.4,
        c_nf_per_km=9,
        max_i_ka=1,
        name="L",
    )
    pp.create_load(net, b, p_mw=60, q_mvar=30, name="D")
    pp.create_gen(net, b, p_mw=10, vm_pu=1.0, name="G1", **gen)
    return net


def _need():
    net = _two_bus()
    pp.runpp(net)
    return float(net.res_gen["q_mvar"].iloc[0])


def test_exactly_at_the_limit_is_within_it():
    need = _need()
    held, short = (
        _two_bus(max_q_mvar=need, min_q_mvar=0.0),
        _two_bus(max_q_mvar=need - 1.0, min_q_mvar=0.0),
    )
    assert QL.solve(held).fixed == {} and QL.solve(short).fixed == {1: "max"}
    assert (
        held.res_bus.at[1, "vm_pu"] == pytest.approx(1.0)
        and short.res_bus.at[1, "vm_pu"] < 1.0
    )
    assert short.res_gen.at[0, "q_mvar"] == pytest.approx(need - 1.0)
    assert short.res_gen.at[0, "p_mw"] == pytest.approx(10.0)
    assert len(short.gen) == 1 and not len(short.sgen) and not len(short.res_sgen)


def test_a_lowest_limit_above_the_highest_is_refused_by_name():
    with pytest.raises(ContractError, match="G1.*min_q_mvar and max_q_mvar"):
        QL.solve(_two_bus(max_q_mvar=1.0, min_q_mvar=5.0))


def test_a_missing_limit_is_no_limit_and_is_named():
    net = _two_bus(max_q_mvar=np.nan, min_q_mvar=0.0)
    assert QL.solve(net).fixed == {}
    assert run_lf(net).reactive_note == (
        "No reactive power limit is stated for G1, so voltages near it may be too good. "
        "Enter its limits in the grid data."
    )


def test_zero_and_zero_is_a_limit_and_says_to_check_it():
    net = _two_bus(max_q_mvar=0.0, min_q_mvar=0.0)
    lf = run_lf(net)
    assert net.res_gen.at[0, "q_mvar"] == pytest.approx(0.0)
    assert lf.bus.at["B", "vm_pu"] < 0.97
    assert (
        "The limits of G1 are 0 and 0 Mvar" in lf.reactive_note
        and "Check them" in lf.reactive_note
    )


def test_machines_on_one_bus_share_their_limits():
    need = _need()

    def pair(second_max):
        net = _two_bus(max_q_mvar=need / 2, min_q_mvar=0.0)
        pp.create_gen(
            net, 1, p_mw=0, vm_pu=1.0, name="G2", max_q_mvar=second_max, min_q_mvar=0.0
        )
        return net

    enough, short, free = pair(need / 2 + 0.1), pair(need / 2 - 1.0), pair(np.nan)
    assert (
        QL.solve(enough).fixed == {}
        and QL.solve(short).fixed == {1: "max"}
        and QL.solve(free).fixed == {}
    )
    assert short.res_gen["q_mvar"].tolist() == pytest.approx([need / 2, need / 2 - 1.0])
    assert "No reactive power limit is stated for G2" in QL.limits_note(free)
    free.gen["max_q_mvar"] = np.nan
    assert "for G1, G2, so voltages near them" in QL.limits_note(free)


def _slack_gives(net):
    return float(net.res_ext_grid["q_mvar"].sum())


def test_the_slack_stays_within_its_limits_with_the_machines_on_its_bus():
    net = _two_bus(max_q_mvar=20.0, min_q_mvar=0.0)
    net.ext_grid["vm_pu"] = 1.04
    net.ext_grid["max_q_mvar"], net.ext_grid["min_q_mvar"] = 14.0, -5.0
    pp.create_ext_grid(
        net, 0, name="SPARE", in_service=False, max_q_mvar=900.0, min_q_mvar=-900.0
    )
    pp.create_gen(net, 0, p_mw=5, vm_pu=1.04, name="G2", max_q_mvar=1.0, min_q_mvar=0.0)
    free = copy.deepcopy(net)
    free.ext_grid["max_q_mvar"] = np.nan
    solved = QL.solve(net)
    assert set(solved.nodes) == {1}
    given = _slack_gives(net) + float(net.res_gen["q_mvar"].iloc[1])
    assert given == pytest.approx(15.0, abs=0.011)
    assert solved.slack_v == pytest.approx(net.res_bus["vm_pu"].iloc[0])
    assert 1.0 < solved.slack_v < 1.039
    assert (
        net.ext_grid["vm_pu"].iloc[0] == 1.04
    )  # the set voltage of the grid data stays
    assert QL.solve(free).slack_v is None and free.res_bus["vm_pu"].iloc[0] == 1.04
    assert QL.limits_note(free) == (
        "No reactive power limit is stated for the slack at A, so voltages near it may be too good. "
        "Enter its limits in the grid data."
    )


def test_a_slack_that_takes_too_much_raises_its_voltage():
    net = _two_bus(max_q_mvar=60.0, min_q_mvar=-60.0)
    net.ext_grid["vm_pu"], net.ext_grid["min_q_mvar"] = 0.96, 0.0
    free = copy.deepcopy(net)
    free.ext_grid["min_q_mvar"] = np.nan
    QL.solve(free)
    assert _slack_gives(free) < -5.0
    # from 0.96 to 0.965 pu it takes more: the other machine is still at its maximum
    assert 1.0 < QL.solve(net).slack_v < 1.02
    assert _slack_gives(net) == pytest.approx(0.0, abs=0.011)


def test_a_machine_that_is_the_slack_is_limited_too():
    net = _two_bus(max_q_mvar=20.0, min_q_mvar=0.0)
    net.ext_grid["in_service"] = False
    pp.create_gen(
        net,
        0,
        p_mw=50,
        vm_pu=1.04,
        name="G2",
        slack=True,
        max_q_mvar=15.0,
        min_q_mvar=0.0,
    )
    solved = QL.solve(net)
    assert set(solved.nodes) == {1} and 1.0 < net.res_bus.at[0, "vm_pu"] < 1.039
    assert net.res_gen.at[1, "q_mvar"] == pytest.approx(15.0, abs=0.011)


def test_a_slack_that_cannot_reach_its_limit_is_no_solution_and_is_named():
    """Its line feeds a load of constant power: a lower voltage makes it need more, not less."""
    net = _two_bus(max_q_mvar=0.0, min_q_mvar=0.0)
    net.ext_grid["vm_pu"], net.ext_grid["max_q_mvar"] = 1.04, 5.0
    assert QL.solve(net) is None
    lf = run_lf(net)
    assert not lf.converged
    assert "the slack at A (at most 5 Mvar, needed" in lf.reactive_note


def test_a_slack_with_0_and_0_says_to_check_it_and_crossed_limits_are_refused():
    net = _two_bus(max_q_mvar=40.0, min_q_mvar=0.0)
    net.ext_grid[["min_q_mvar", "max_q_mvar"]] = 0.0
    assert QL.solve(net) is not None
    assert "The limits of the slack at A are 0 and 0 Mvar" in QL.limits_note(net)
    net.ext_grid["min_q_mvar"] = 1.0
    with pytest.raises(ContractError, match="the slack at A: the lowest"):
        QL.solve(net)


def test_two_slacks_are_solved_only_while_both_are_within_their_limits():
    net = _two_bus(max_q_mvar=50.0, min_q_mvar=0.0)
    c = pp.create_bus(net, 110, name="C")
    pp.create_line_from_parameters(
        net,
        1,
        c,
        50,
        r_ohm_per_km=0.06,
        x_ohm_per_km=0.4,
        c_nf_per_km=9,
        max_i_ka=1,
        name="L2",
    )
    pp.create_ext_grid(
        net, c, vm_pu=1.0, name="GRID2", min_q_mvar=-500.0, max_q_mvar=500.0
    )
    solved = QL.solve(net)
    assert solved is not None and set(solved.slacks) == {0, 2}
    net.ext_grid.loc[net.ext_grid["name"] == "GRID2", ["min_q_mvar", "max_q_mvar"]] = [
        200.0,
        300.0,
    ]
    assert QL.solve(net) is None


def _slack_sweep(net, voltages):
    """What the slack gives at each of its ``voltages`` with every other machine within its limits."""
    out = []
    for v in voltages:
        w = copy.deepcopy(net)
        w.ext_grid[["min_q_mvar", "max_q_mvar"]] = np.nan
        w.ext_grid["vm_pu"] = v
        out.append(_slack_gives(w) if QL.solve(w) is not None else np.nan)
    return np.array(out)


def test_the_loss_of_two_generators_of_the_39_bus_grid_no_longer_passes_0_90_pu():
    """The slack may give 300 Mvar. Without that limit both outages end above 0.95 pu."""
    net = _grid("case39", slack_limits=True)
    solved = QL.solve(net)
    assert solved.slack_v is None
    got = CON.limited_outcomes(net, solved, _set(net))
    g5, g7 = _without(net, _unit(net, "G5")), _without(net, _unit(net, "G7"))
    assert got["G5"][0] and got["G5"][3].min() == pytest.approx(0.886, abs=5e-4)
    assert QL.solve(g5, solved) is not None and _breaks(g5) == []
    assert _slack_gives(g5) == pytest.approx(300.0, abs=0.011)
    # at no voltage does the slack come down to 300 Mvar without generator 7
    assert not got["G7"][0] and QL.solve(g7, solved) is None
    sweep = _slack_sweep(g7, np.arange(0.86, 1.05, 0.02))
    assert np.isfinite(sweep).sum() >= 8 and np.nanmin(sweep) > 600.0
    unlimited = _grid("case39")
    free = CON.limited_outcomes(unlimited, QL.solve(unlimited), _set(unlimited))
    assert free["G5"][3].min() > 0.95 and free["G7"][0]


def test_a_machine_at_its_limit_keeps_its_scaled_power():
    net = _two_bus(max_q_mvar=1.0, min_q_mvar=0.0)
    net.gen["scaling"] = 0.5
    assert QL.solve(net).fixed == {1: "max"}
    assert net.res_gen.at[0, "p_mw"] == pytest.approx(5.0)


def test_a_machine_on_a_bus_out_of_service_is_not_judged():
    net = _two_bus()
    dead = pp.create_bus(net, 110, name="DEAD", in_service=False)
    pp.create_gen(
        net, dead, p_mw=1, vm_pu=1.0, name="G2", max_q_mvar=1.0, min_q_mvar=0.5
    )
    solved = QL.solve(net)
    assert set(solved.nodes) == {1} and solved.fixed == {}


def test_machines_joined_by_a_closed_coupler_share_their_limits():
    need = _need()
    net = _two_bus(max_q_mvar=need * 0.2, min_q_mvar=0.0)
    c = pp.create_bus(net, 110, name="C")
    pp.create_switch(net, 1, c, et="b", closed=True)
    pp.create_gen(
        net,
        c,
        p_mw=0,
        vm_pu=1.0,
        name="G2",
        max_q_mvar=need * 0.8 + 0.1,
        min_q_mvar=0.0,
    )
    solved = QL.solve(net)
    assert solved.fixed == {} and [n.gens for n in solved.nodes.values()] == [[0, 1]]
    net.switch["closed"] = False
    pp.create_line_from_parameters(
        net, 1, c, 1, r_ohm_per_km=0.06, x_ohm_per_km=0.4, c_nf_per_km=9, max_i_ka=1
    )
    assert len(QL.solve(net).nodes) == 2


# --- the outage screens -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name, share, limited",
    [
        ("case14", 1.15, False),
        ("case39", 1.0, False),
        ("case39", 1.15, False),
        ("case118", 1.0, False),
        ("case14", 1.0, True),
        ("case39", 1.0, True),
        ("case39", 1.05, True),
    ],
)
def test_every_outage_of_the_screen_is_the_outage_solved_alone(name, share, limited):
    """The batch holds the voltages of its start, so a machine released there must start at its set voltage."""
    net = _grid(name, share, slack_limits=limited)
    rows = _set(net)
    if name == "case118":
        rows = rows.iloc[::4]
    solved = QL.solve(net)
    assert solved.fixed or name == "case39" or limited
    got = CON.limited_outcomes(net, solved, rows)
    n = 0
    for row in rows.itertuples(index=False):
        converged, islanded, loading, vm = got[row.contingency_id]
        alone = _without(net, row)
        assert islanded == bool(CON.unsupplied_buses(alone)), row.contingency_id
        if islanded:
            continue
        assert converged == (QL.solve(alone) is not None), row.contingency_id
        if converged:
            n += 1
            assert _breaks(alone) == []
            assert vm == pytest.approx(alone.res_bus["vm_pu"].to_numpy(), abs=2e-6), (
                row.contingency_id
            )
            assert loading == pytest.approx(CON.solved_loading_pct(alone), abs=1e-3), (
                row.contingency_id
            )
    assert n > 10


def test_one_model_does_the_work_and_pandapower_solves_none_of_it(monkeypatch):
    net = _grid("case118")
    solved = QL.solve(net)
    alone = []
    real = CON._solved_here
    monkeypatch.setattr(
        CON, "_solved_here", lambda *a, **k: alone.append(1) or real(*a, **k)
    )
    built = []
    build = CON.gridmodel_for
    monkeypatch.setattr(CON, "gridmodel_for", lambda *a: built.append(1) or build(*a))
    CON.limited_outcomes(net, solved, branch_contingencies(net))
    assert not alone and len(built) == 1


@pytest.mark.parametrize("limited", [False, True])
def test_every_pair_of_outages_is_the_pair_solved_alone(limited):
    net = _grid("case39", 1.05, slack_limits=limited)
    solved = QL.solve(net)
    at = [
        (k.element_type, k.element_index)
        for k in branch_keys(net).itertuples(index=False)
    ]
    pairs = [(a, b) for a, b in itertools.combinations(range(0, len(at), 4), 2)]
    n = 0
    for (a, b), (converged, islanded, _ld, vm) in zip(
        pairs, CON._limited_pairs(net, solved, pairs)
    ):
        alone = copy.deepcopy(net)
        for t, i in (at[a], at[b]):
            take_out(alone, t, i)
        assert islanded == bool(CON.unsupplied_buses(alone))
        if islanded:
            continue
        assert converged == (QL.solve(alone) is not None)
        if converged:
            n += 1
            assert vm == pytest.approx(alone.res_bus["vm_pu"].to_numpy(), abs=2e-6)
    assert n > 10


def test_losing_a_static_generator_beside_a_machine_counts_its_reactive_power():
    net = _grid("case14", 1.1)
    pp.create_sgen(net, 1, p_mw=5, q_mvar=20.0, name="S1")
    rows = _set(net).iloc[[-1]].assign(contingency_id="S1", element_ids=[["S1"]])
    solved = QL.solve(net)
    alone = copy.deepcopy(net)
    alone.sgen["in_service"] = False
    assert solved.fixed == {} and QL.solve(alone).fixed == {
        1: "max"
    }  # it now needs all it has
    got = CON.limited_outcomes(net, solved, rows)["S1"]
    assert got[3] == pytest.approx(alone.res_bus["vm_pu"].to_numpy(), abs=2e-6)


def test_a_grid_with_a_bus_out_of_service_is_screened_one_outage_at_a_time():
    net = _grid("case14", 1.15)
    pp.create_bus(net, float(net.bus.at[0, "vn_kv"]), name="DEAD", in_service=False)
    solved = QL.solve(net)
    assert not QL.OutageCheck(solved).plain
    rows = branch_contingencies(net)
    got = CON.limited_outcomes(net, solved, rows)
    same = CON.limited_outcomes(
        *(lambda n: (n, QL.solve(n)))(_grid("case14", 1.15)), rows
    )
    assert set(got) == set(same)
    for cid, (converged, islanded, _ld, vm) in got.items():
        assert (converged, islanded) == same[cid][:2], cid
        if converged:
            assert vm[:-1] == pytest.approx(same[cid][3], abs=2e-6), cid


@pytest.mark.parametrize(
    "name, share", [("case39", 1.05), ("case14", 1.2), ("case14", 1.5)]
)
def test_how_far_the_grid_holds_is_the_same_from_the_fast_model(name, share):
    """``grid_holds`` with the solved base case, against ``q_limits.solve`` for every share."""
    net = _grid(name, share, slack_limits=name == "case39")
    pp.create_sgen(net, 12, p_mw=5.0, q_mvar=8.0, name="S1", scaling=0.9)
    pp.create_sgen(net, 1, p_mw=5.0, q_mvar=8.0, name="S2")
    solved = QL.solve(net)
    assert solved is not None
    rows = _set(net)
    s1 = rows.iloc[-1:].assign(contingency_id="S1", element_ids=[["S1"]])
    s2 = rows.iloc[-1:].assign(contingency_id="S2", element_ids=[["S2"]])
    rows = pd.concat([rows.iloc[::3], s1, s2], ignore_index=True)
    outcomes = CON.limited_outcomes(net, solved, rows)
    before = net.load.copy(), net.gen.copy(), net.sgen.copy()
    shares = []
    for r in rows.itertuples(index=False):
        converged, islanded, _ld, _vm = outcomes[r.contingency_id]
        if islanded:
            continue
        slow, fast = grid_holds(net, r), grid_holds(net, r, (net, solved))
        assert (slow is None) == (fast is None), r.contingency_id
        if slow is not None:
            assert fast[0] == slow[0] and fast[2] == slow[2], r.contingency_id
            assert fast[1] == pytest.approx(slow[1], abs=1e-5)
            assert (slow[0] == 100) == converged
            shares.append(slow[0])
    assert len(shares) > 5 and min(shares) < 100
    for table, was in zip((net.load, net.gen, net.sgen), before):
        assert table.equals(was)


def test_a_unit_the_grid_does_not_have_is_refused_by_name():
    net = _grid("case14")
    rows = _set(net).iloc[[-1]].assign(contingency_id="X", element_ids=[["GHOST"]])
    with pytest.raises(ContractError, match="X names a unit not on the net: GHOST"):
        CON.limited_outcomes(net, QL.solve(net), rows)


def test_losing_a_static_generator_does_not_excuse_the_machine_with_the_same_index():
    net = _grid("case14", 1.1)
    pp.create_sgen(
        net, 3, p_mw=5, q_mvar=30.0, name="S1", index=0
    )  # gen 0 stands on bus 1
    rows = _set(net).iloc[[-1]].assign(contingency_id="S1", element_ids=[["S1"]])
    solved = QL.solve(net)
    alone = copy.deepcopy(net)
    alone.sgen["in_service"] = False
    assert solved.fixed == {} and QL.solve(alone).fixed == {1: "max"}
    got = CON.limited_outcomes(net, solved, rows)["S1"]
    assert got[3] == pytest.approx(alone.res_bus["vm_pu"].to_numpy(), abs=2e-6)


def test_what_the_screen_does_not_judge_stays_refused():
    net = _two_bus(max_q_mvar=1.0, min_q_mvar=0.0)
    c = pp.create_bus(net, 110, name="C")
    pp.create_switch(net, 1, c, et="b", closed=True)
    with pytest.raises(ContractError):
        CON.limited_outcomes(net, QL.solve(net), branch_contingencies(net))


# --- an hour without a solution -----------------------------------------------------------------------------


@pytest.fixture
def stuck():
    return _short()


def test_the_capacity_search_judges_nothing_in_such_an_hour(stuck):
    got = capacity_ac(stuck, "BUS_16", "load", branch_contingencies(stuck))
    assert got["binding_kind"] == "not_judged" and np.isnan(got["capacity_mw"])
    assert "within its reactive power limits in this hour" in got["not_evaluated"]


def test_the_connection_check_judges_nothing_in_such_an_hour_and_still_reports_the_strength(
    stuck,
):
    rows = assess_connection(
        stuck,
        Facility("BUS_16", 100.0),
        branch_contingencies(stuck),
        load_grid_code("eu_rfg_dcc_ce"),
        sk_min_mva=5000.0,
    ).set_index("check")
    judged = rows.drop(index="scr_load")
    assert set(judged.index) == {
        "connection",
        "energisation",
        "load_trip",
        "facility_trip",
        "q_lead",
        "q_lag",
    }
    assert (judged["status"] == "not_judged").all()
    assert (
        judged["detail"]
        .str.contains("within its reactive power limits in this hour")
        .all()
    )
    assert rows.at["scr_load", "status"] == "reported"


def test_every_outage_of_such_an_hour_is_recorded_as_not_solved(stuck):
    rows = CON.unsolved_rows(stuck, branch_contingencies(stuck), 7)
    assert set(rows.loc[rows["islanded"], "contingency_id"]) == ISLANDING
    assert len(rows) == len(branch_contingencies(stuck)) and (rows["hour"] == 7).all()
    assert not rows["converged"].any() and rows["max_branch_loading_pct"].isna().all()


def test_a_study_records_such_an_hour_and_finishes(tmp_path):
    """Full load with every unit on the same MW: more reactive power than the machines may give."""
    net = load_case39_res()
    units = list(registry_from_net(net).index)
    share = float(net.load["p_mw"].sum()) / len(units)
    pd.DataFrame(
        [
            {"unit_id": u, "hour": 0, "p_mw": share, "q_mvar": 0.0, "status": 1}
            for u in units
        ]
    ).to_csv(tmp_path / "d.csv", index=False)
    buses = net.bus.loc[net.load["bus"], "name"].to_numpy()
    pd.DataFrame(
        {
            "bus": buses,
            "hour": 0,
            "p_mw": net.load["p_mw"].to_numpy(),
            "q_mvar": net.load["q_mvar"].to_numpy(),
        }
    ).to_csv(tmp_path / "l.csv", index=False)
    out = tmp_path / "study"
    run_study(
        StudyConfig(
            outdir=out,
            from_external=tmp_path / "d.csv",
            from_external_loads=tmp_path / "l.csv",
            k=1,
        )
    )
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["status"] == "completed" and manifest["non_converged_hours"] == [0]
    n1 = manifest["screening"]["0"]
    assert n1["n1_islanded"] == len(ISLANDING) and n1["n1_diverged"] == n1[
        "n1_rows"
    ] - len(ISLANDING)
    assert manifest["n2_prune_threshold_measured"] == {"0": None}
    row = ranked_snapshots(out).iloc[0]
    assert stage_status(out)["hours_without_solution"] == [0]
    assert (
        not row["converged"]
        and "within its reactive power limits" in row["reactive_note"]
    )
