"""
Loading is the larger of both ends (engine check E2-09), and an outage without
a load flow solution is named, never passed over (E2-11).

The oracle is pandapower's own ``loading_percent``, which takes the larger end,
each against its own winding's rating.
"""

import copy
import math

import numpy as np
import pandapower as pp
import pandas as pd
import pytest

from gridspine.static import contingency as CON
from gridspine.static.capacity import CapacityCriteria, capacity_ac
from gridspine.static.connection import Facility, assess_connection
from gridspine.static.planning_criteria import _solve, emergency_loading_pct
from gridspine.templates.grid_codes import load_grid_code


def _plant(tap_side="lv", tap_pos=4, load=36.0):
    """110/20 kV: two lines, two 25 MVA transformers with a tap, a PV unit and a load."""
    net = pp.create_empty_network(sn_mva=100.0)
    grid = pp.create_bus(net, 110.0, name="GRID")
    hv = pp.create_bus(net, 110.0, name="HV")
    mv = pp.create_bus(net, 20.0, name="MV")
    pp.create_ext_grid(net, grid, name="SLACK", s_sc_max_mva=2000.0, rx_max=0.1)
    for i in (1, 2):
        pp.create_line_from_parameters(
            net, grid, hv, 12.0, 0.12, 0.39, 9.5, 0.4, name=f"L{i}"
        )
        pp.create_transformer_from_parameters(
            net,
            hv,
            mv,
            25.0,
            110.0,
            20.0,
            0.4,
            10.0,
            15.0,
            0.1,
            name=f"T{i}",
            shift_degree=30.0,
            tap_side=tap_side,
            tap_neutral=0,
            tap_min=-8,
            tap_max=8,
            tap_step_percent=1.25,
            tap_pos=tap_pos,
            tap_changer_type="Ratio",
        )
    pp.create_gen(net, hv, 5.0, vm_pu=1.0, name="G1", min_p_mw=0.0, max_p_mw=20.0)
    pp.create_load(net, mv, load, load * 0.3, name="LOAD")
    return net


def _worst_of(net):
    return np.concatenate(
        [
            net.res_line["loading_percent"].to_numpy(),
            net.res_trafo["loading_percent"].to_numpy(),
        ]
    )


def _set(ids, kind="branch"):
    return pd.DataFrame(
        [
            {"contingency_id": i, "kind": kind, "element_ids": (i,), "order": 1}
            for i in ids
        ]
    )


def _branch_set(net):
    from gridspine.static.contingency_set import branch_contingencies

    return branch_contingencies(net)


def _solved(net):
    pp.runpp(net)
    gm = CON.gridmodel_for(net)
    return gm, net._ppc["internal"]["V"]


CASES = [("lv", 4), ("lv", -4), ("hv", 4), ("hv", -4), ("hv", 0)]


@pytest.mark.parametrize("side, pos", CASES)
def test_the_solved_net_reads_the_larger_end(side, pos):
    net = _plant(side, pos)
    pp.runpp(net)
    assert CON.solved_loading_pct(net) == pytest.approx(_worst_of(net), rel=1e-9)
    assert _solve(net, net.bus.index).loading == pytest.approx(_worst_of(net), rel=1e-9)


@pytest.mark.parametrize("side, pos", CASES)
def test_derating_counts_at_both_ends(side, pos):
    net = _plant(side, pos)
    net.line["df"], net.trafo["df"] = 0.8, 0.7
    gm, v0 = _solved(net)
    one = copy.deepcopy(net)
    one.line.at[0, "in_service"] = False
    pp.runpp(one)
    got = CON._branch_outcomes(net, gm, v0, _branch_set(net))["GRID-HV-1"][2]
    assert got == pytest.approx(np.nan_to_num(_worst_of(one)), rel=1e-5, abs=1e-6)
    net.line["parallel"] = net.trafo["parallel"] = (
        2  # the batch solver refuses these, pandapower does not
    )
    pp.runpp(net)
    assert CON.solved_loading_pct(net) == pytest.approx(_worst_of(net), rel=1e-9)


@pytest.mark.parametrize("side, pos", CASES)
def test_every_branch_outage_reads_the_larger_end(side, pos):
    net = _plant(side, pos)
    gm, v0 = _solved(net)
    out = CON._branch_outcomes(net, gm, v0, _branch_set(net))
    assert len(out) == 4
    for n, (table, i) in enumerate(
        [("line", 0), ("line", 1), ("trafo", 0), ("trafo", 1)]
    ):
        cid = list(out)[n]
        one = copy.deepcopy(net)
        one[table].at[i, "in_service"] = False
        pp.runpp(one)
        conv, isl, loading, _vm = out[cid]
        assert conv and not isl
        assert loading == pytest.approx(
            np.nan_to_num(_worst_of(one)), rel=1e-5, abs=1e-6
        ), cid


@pytest.mark.parametrize("side, pos", CASES)
def test_a_unit_outage_reads_the_larger_end(side, pos):
    net = _plant(side, pos)
    gm, v0 = _solved(net)
    got = CON._unit_outcomes(net, gm, v0, _set(["G1"], "unit"))["G1"][2]
    one = copy.deepcopy(net)
    one.gen["in_service"] = False
    pp.runpp(one)
    assert got == pytest.approx(_worst_of(one), rel=1e-5)


def test_a_pair_of_outages_reads_the_larger_end():
    net = _plant()
    pp.runpp(net)
    amps, volts, connected = CON._ac_pairs(net, [(0, 2)])
    one = copy.deepcopy(net)
    one.line.at[0, "in_service"] = False
    one.trafo.at[0, "in_service"] = False
    pp.runpp(one)
    assert connected[0]
    got = CON._keyed_loading(net, amps[0], volts[0], out=(0, 2))
    assert got == pytest.approx(np.nan_to_num(_worst_of(one)), rel=1e-5, abs=1e-6)


def test_the_lower_voltage_end_can_be_the_one_over_its_rating():
    """
    The tap makes the two ends differ: at the higher voltage end alone every
    transformer is within its rating.
    """
    net = _plant("lv", -4, load=22.0)
    net.trafo.at[1, "in_service"] = False
    pp.runpp(net)
    hv_only = net.res_trafo["i_hv_ka"].iloc[0] * math.sqrt(3) * 110.0 / 25.0 * 100
    assert hv_only < 100.0 < CON.solved_loading_pct(net)[2]


def test_the_emergency_rating_is_held_at_both_ends():
    net = _plant("lv", -4)
    net.trafo["sn_mva_emergency"] = 30.0
    pp.runpp(net)
    want = _worst_of(net)
    want[2:] *= 25.0 / 30.0
    got = emergency_loading_pct(
        net,
        net.res_line["i_from_ka"],
        net.res_trafo["i_hv_ka"],
        net.res_line["i_to_ka"],
        net.res_trafo["i_lv_ka"],
    )
    assert got == pytest.approx(want, rel=1e-9)


def test_the_capacity_leaves_no_end_over_its_rating():
    net = _plant("lv", -4, load=10.0)
    crit = CapacityCriteria(tol_mw=0.25)
    r = capacity_ac(net, "MV", "load", _branch_set(net), crit)
    assert r["binding_kind"] == "thermal_n1"

    def worst(p):
        from gridspine.static.capacity import apply_connection

        w = copy.deepcopy(net)
        apply_connection(w, "MV", p, "load", pf=crit.load_pf)
        w.trafo.at[0, "in_service"] = False
        pp.runpp(w)
        return float(np.nanmax(_worst_of(w)))

    assert worst(r["capacity_mw"]) <= 100.0 + 1e-3
    assert worst(r["capacity_mw"] + 2 * crit.tol_mw) > 100.0


@pytest.mark.parametrize("wrong_by", [1.5, 1.003])
def test_admittances_that_do_not_reproduce_the_solvers_current_are_refused(wrong_by):
    net = _plant()
    gm, v0 = _solved(net)
    net._ppc["branch"][2:4, 3] *= wrong_by  # another reactance than the one solved
    with pytest.raises(CON.ContractError, match="do not reproduce"):
        CON._branch_outcomes(net, gm, v0, _branch_set(net))


# -- E2-11 -----------------------------------------------------------------


def _weak(load=190.0):
    """Two 80 km lines feed 190 MW: with one out the load flow has no solution."""
    net = pp.create_empty_network(sn_mva=100.0)
    a = pp.create_bus(net, 110.0, name="A")
    b = pp.create_bus(net, 110.0, name="B")
    c = pp.create_bus(net, 110.0, name="C")
    pp.create_ext_grid(net, a, name="SLACK", s_sc_max_mva=5000.0, rx_max=0.1)
    for i in (1, 2):
        pp.create_line_from_parameters(
            net, a, b, 80.0, 0.06, 0.35, 10.0, 1.5, name=f"W{i}"
        )
    for i in (1, 2):
        pp.create_line_from_parameters(
            net, a, c, 10.0, 0.06, 0.35, 10.0, 1.5, name=f"S{i}"
        )
    pp.create_load(net, b, load, 10.0, name="BIG")
    return net


PROFILE = load_grid_code("generic_assumed")


#: How far ``_weak`` holds each of its two outages (test_grid_holds.py checks the figures).
HOLDS = (
    "The grid itself does not hold this hour's full load and generation there: up to 91 % with A-B-1 out "
    "(lowest voltage then 0.69 pu, at B), up to 91 % with A-B-2 out (lowest voltage then 0.69 pu, at B). Check the grid's data and the generators' reactive power limits for these outages, or choose "
    "another hour"
)


def _connection(net, mw):
    df = assess_connection(
        net, Facility(bus="C", load_mw=mw), _branch_set(net), PROFILE
    )
    return df.set_index("check").loc["connection"]


def test_an_outage_without_a_solution_before_the_site_is_not_a_pass():
    row = _connection(_weak(), 5.0)
    assert row["status"] == "not_judged"
    assert np.isnan(row["value"])
    assert row["detail"] == (
        "The load flow found no solution in 2 of 4 outages, even without the site "
        f"(A-B-1, A-B-2). {HOLDS}. No new or worsened violation in the others."
    )


def test_a_violation_elsewhere_stays_a_fail_and_the_outages_are_named():
    row = _connection(_weak(), 600.0)
    assert row["status"] == "fail"
    assert row["value"] >= 1
    assert (
        ". Not judged: the load flow found no solution in 2 of 4 outages"
        in row["detail"]
    )


def test_a_plain_fail_says_nothing_of_outages():
    row = _connection(_weak(load=20.0), 600.0)
    assert row["status"] == "fail" and row["value"] >= 1
    assert "Not judged" not in row["detail"] and "None" not in row["detail"]


def test_with_a_solution_in_every_outage_it_still_passes():
    row = _connection(_weak(load=20.0), 5.0)
    assert row["status"] == "pass" and row["value"] == 0
    assert row["detail"] == "no new or worsened violation"


def test_an_outage_that_cuts_the_grid_is_named_and_does_not_change_the_verdict():
    net = _weak(load=20.0)
    pp.create_bus(net, 110.0, name="D")
    pp.create_line_from_parameters(net, 1, 3, 5.0, 0.06, 0.35, 10.0, 1.5, name="SPUR")
    row = _connection(net, 5.0)
    assert row["status"] == "pass"
    assert (
        row["detail"]
        == "no new or worsened violation. Not compared, since it cuts the grid in two: B-D-1."
    )


def test_the_capacity_search_offers_nothing_it_could_not_judge():
    net = _weak()
    r = capacity_ac(net, "C", "load", _branch_set(net))
    assert r["binding_kind"] == "not_judged"
    assert math.isnan(r["capacity_mw"])
    assert r["not_evaluated"] == (
        "the load flow found no solution in 2 of 4 outages, even before anything connects "
        f"(A-B-1, A-B-2). {HOLDS}"
    )
    ok = capacity_ac(_weak(load=20.0), "C", "load", _branch_set(net))
    assert ok["capacity_mw"] > 100 and ok["not_evaluated"] is None


def test_a_capacity_row_without_a_figure_must_say_it_is_not_judged():
    from gridspine.schema.capacity import validate_capacity

    row = {
        "bus": "C",
        "hour": 1,
        "kind": "load",
        "capacity_mw": float("nan"),
        "dc_estimate_mw": 10.0,
        "binding_kind": "not_judged",
        "binding_element": None,
        "binding_contingency": None,
        "binding_preexisting": False,
        "method": "ac",
        "not_evaluated": "why",
    }
    assert len(validate_capacity(pd.DataFrame([row]))) == 1
    for bad in (
        {"binding_kind": "thermal_n1"},
        {"capacity_mw": 12.0},
        {"not_evaluated": None},
    ):
        with pytest.raises(CON.ContractError):
            validate_capacity(pd.DataFrame([{**row, **bad}]))


def test_a_long_list_of_outages_is_cut_after_three():
    from gridspine.static.capacity import _named

    assert _named(["a", "b", "c"]) == "a, b, c"
    assert _named(["a", "b", "c", "d", "e"]) == "a, b, c and 2 more"
