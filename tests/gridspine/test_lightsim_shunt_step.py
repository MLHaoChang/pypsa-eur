# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
GC-01j: lightsim2grid 0.10.1 ignores pandapower's shunt ``step``.

pandapower 3 injects ``step x (p_mw + j q_mvar)``; lightsim2grid's
``init_from_pandapower`` takes ``p_mw + j q_mvar`` whatever the step, so a
campus shunt (built at step 0) was solved with one full step in. The
GridModel is now built from a copy whose shunts carry ``step x`` their power
at step 1. Every expected value here is a plain pandapower ``runpp``.
"""

import copy

import numpy as np
import pandapower as pp
import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static import contingency as CON
from gridspine.static.contingency_set import branch_contingencies
from tests.gridspine.test_campus import _with_comp, t
from tests.gridspine.test_planning_criteria import _net as _planning_net


def _campus_net():
    spec = _with_comp(
        {
            "name": "CAP1",
            "bus": "MV1",
            "kind": "capacitor_bank",
            "q_mvar": t(10.0),
            "steps": 4,
            "library_id": "CAP_20_10M",
        }
    )
    return build_campus(spec).net


NETS = {"planning": _planning_net, "campus": _campus_net}


def _loading(net):
    return CON.branch_loading_pct(
        net, net.res_line["i_from_ka"].values, net.res_trafo["i_hv_ka"].values
    )


@pytest.mark.parametrize("which", sorted(NETS))
@pytest.mark.parametrize("step", [0, 1, 2])
def test_the_lightsim_base_case_equals_runpp_at_every_shunt_step(which, step):
    net = NETS[which]()
    assert (
        len(net.shunt) == 1 and (net.shunt["max_step"] > step).all()
    )  # a shunt with steps left
    net.shunt["step"] = step
    pp.runpp(net)
    gm = CON.gridmodel_for(net)
    v = np.asarray(gm.ac_pf(net._ppc["internal"]["V"], 30, 1e-10))
    assert np.abs(v) == pytest.approx(net.res_bus["vm_pu"].to_numpy(), abs=1e-6)
    i_line = np.asarray(gm.get_lineor_res()[3])
    i_trafo = np.asarray(gm.get_trafohv_res()[3])
    got = CON.branch_loading_pct(net, i_line, i_trafo)
    assert got == pytest.approx(_loading(net), abs=1e-6)
    assert list(net.shunt["step"]) == [step] * len(net.shunt)  # caller's net untouched


@pytest.mark.parametrize("which", sorted(NETS))
def test_lightsim_n1_rows_with_a_switched_off_shunt_equal_runpp(which):
    net = NETS[which]()
    net.shunt["step"] = 0
    pp.runpp(net)
    cset = branch_contingencies(net)
    gm = CON.gridmodel_for(net)
    out = CON._branch_outcomes(net, gm, net._ppc["internal"]["V"], cset, len(net.line))
    compared = 0
    for r in cset.itertuples(index=False):
        conv, isl, ld, vm = out[r.contingency_id]
        if isl or not conv:
            continue
        hand = copy.deepcopy(net)
        hand[r.element_type].at[r.element_index, "in_service"] = False
        pp.runpp(hand)
        assert ld == pytest.approx(_loading(hand), abs=1e-6)
        assert vm == pytest.approx(hand.res_bus["vm_pu"].to_numpy(), abs=1e-6)
        compared += 1
    assert compared >= 2  # the rest island (the campus is radial)


def test_a_unit_outage_with_a_switched_off_shunt_equals_runpp():
    net = _planning_net()
    pp.runpp(net)
    gm = CON.gridmodel_for(net)
    units = pd.DataFrame({"contingency_id": ["G1"], "element_ids": [["G1"]]})
    conv, isl, ld, vm = CON._unit_outcomes(
        net, gm, net._ppc["internal"]["V"], units, len(net.line)
    )["G1"]
    hand = copy.deepcopy(net)
    hand.gen.at[0, "in_service"] = False
    pp.runpp(hand)
    assert (conv, isl) == (True, False)
    assert ld == pytest.approx(_loading(hand), abs=1e-6)
    assert vm == pytest.approx(hand.res_bus["vm_pu"].to_numpy(), abs=1e-6)


def test_an_off_nominal_lv_rating_is_carried_and_the_caller_net_kept():
    net = _campus_net()
    assert (net.trafo["vn_lv_kv"] == 21.0).all() and (
        net.bus.loc[net.trafo["lv_bus"], "vn_kv"] == 20.0
    ).all()
    before = net.trafo.copy()
    pp.runpp(net)
    CON.gridmodel_for(net)
    pd.testing.assert_frame_equal(net.trafo, before)


@pytest.mark.parametrize(
    "shape",
    ["hv_off_nominal", "tapped_and_off_nominal"],
)
def test_a_transformer_lightsim_cannot_carry_is_refused_by_name(shape):
    from gridspine.schema.contracts import ContractError

    net = _campus_net()
    i = net.trafo.index[0]
    net.trafo.at[i, "name"] = "T_ODD"
    if shape == "hv_off_nominal":
        net.trafo.at[i, "vn_hv_kv"] = 115.0
    else:
        net.trafo.at[i, "tap_side"] = "lv"
        net.trafo.at[i, "tap_neutral"] = 0
        net.trafo.at[i, "tap_pos"] = 0
        net.trafo.at[i, "tap_step_percent"] = 1.25
    pp.runpp(net)
    with pytest.raises(
        ContractError, match=r"transformer\(s\) \['T_ODD'\] have an off-nominal"
    ):
        CON.gridmodel_for(net)


def test_a_nominal_tapped_transformer_still_goes_in_as_it_is():
    net = _campus_net()
    i = net.trafo.index[0]
    net.trafo.loc[:, "vn_lv_kv"] = 20.0
    net.trafo.at[i, "tap_side"] = "lv"
    net.trafo.at[i, "tap_neutral"] = 0
    net.trafo.at[i, "tap_pos"] = 1
    net.trafo.at[i, "tap_step_percent"] = 2.5
    net.trafo.at[i, "tap_changer_type"] = "Ratio"
    net.shunt["step"] = 1
    pp.runpp(net)
    assert CON._lightsim_copy(net) is net
    v = np.asarray(CON.gridmodel_for(net).ac_pf(net._ppc["internal"]["V"], 30, 1e-10))
    assert np.abs(v) == pytest.approx(net.res_bus["vm_pu"].to_numpy(), abs=1e-6)


@pytest.mark.parametrize("step", [0, 2])
def test_a_lossy_shunt_carries_its_real_power_at_its_step(step):
    # p_mw != 0: the copy must scale p as well as q by the step
    net = _planning_net()
    net.shunt["p_mw"] = 5.0
    net.shunt["step"] = step
    pp.runpp(net)
    v = np.asarray(CON.gridmodel_for(net).ac_pf(net._ppc["internal"]["V"], 30, 1e-10))
    assert np.abs(v) == pytest.approx(net.res_bus["vm_pu"].to_numpy(), abs=1e-6)
    assert list(net.shunt["p_mw"]) == [5.0]  # caller's net untouched


@pytest.mark.parametrize("name", [None, np.nan, "", "  "])
def test_an_unnamed_refused_transformer_is_named_by_its_index(name):
    from gridspine.schema.contracts import ContractError

    net = _campus_net()
    i = net.trafo.index[0]
    net.trafo["name"] = net.trafo["name"].astype(object)
    net.trafo.at[i, "name"] = name
    net.trafo.at[i, "vn_hv_kv"] = 115.0
    pp.runpp(net)
    with pytest.raises(
        ContractError, match=rf"transformer\(s\) \['trafo {i}'\] have an off-nominal"
    ):
        CON.gridmodel_for(net)


def test_n1_rows_on_a_tapped_transformer_beside_an_off_nominal_one_equal_runpp():
    # R3: TR1 nominal with an LV tap in; TR2 untapped and rated 21 kV onto 20 kV (carried as a tap)
    net = _campus_net()
    i, j = net.trafo.index[:2]
    net.trafo.at[i, "vn_lv_kv"] = 20.0
    net.trafo.at[i, "tap_side"] = "lv"
    net.trafo.at[i, "tap_neutral"] = 0
    net.trafo.at[i, "tap_pos"] = -2
    net.trafo.at[i, "tap_step_percent"] = 1.25
    net.trafo.at[i, "tap_step_degree"] = 0.0
    net.trafo.at[i, "tap_changer_type"] = "Ratio"
    net.shunt["step"] = 2
    pp.runpp(net)
    cset = branch_contingencies(net)
    out = CON._branch_outcomes(
        net, CON.gridmodel_for(net), net._ppc["internal"]["V"], cset, len(net.line)
    )
    compared = 0
    for r in cset.itertuples(index=False):
        conv, isl, ld, vm = out[r.contingency_id]
        if isl or not conv:
            continue
        hand = copy.deepcopy(net)
        hand[r.element_type].at[r.element_index, "in_service"] = False
        pp.runpp(hand)
        assert ld == pytest.approx(_loading(hand), abs=1e-6)
        assert vm == pytest.approx(hand.res_bus["vm_pu"].to_numpy(), abs=1e-6)
        compared += 1
    assert compared >= 2  # both trafo outages; the radial line outages island


@pytest.mark.parametrize("lv_kv", [20.0, 21.0])
def test_a_phase_shifting_transformer_equals_runpp(lv_kv):
    # R7: shift_degree != 0, with and without the LV-rating tap mapping
    net = _campus_net()
    net.trafo["shift_degree"] = 30.0
    net.trafo["vn_lv_kv"] = lv_kv
    pp.runpp(net)
    gm = CON.gridmodel_for(net)
    v = np.asarray(gm.ac_pf(net._ppc["internal"]["V"], 30, 1e-10))
    assert np.abs(v) == pytest.approx(net.res_bus["vm_pu"].to_numpy(), abs=1e-6)
    got = CON.branch_loading_pct(
        net, np.asarray(gm.get_lineor_res()[3]), np.asarray(gm.get_trafohv_res()[3])
    )
    assert got == pytest.approx(_loading(net), abs=1e-6)
    assert np.degrees(np.angle(v)) == pytest.approx(
        net.res_bus["va_degree"].to_numpy(), abs=1e-6
    )


def test_a_three_winding_transformer_is_refused_by_name():
    from gridspine.schema.contracts import ContractError

    net = _campus_net()
    b = pp.create_bus(net, vn_kv=10.0, name="LV3")
    pp.create_transformer3w(
        net, 0, 2, b, std_type="63/25/38 MVA 110/20/10 kV", name="T3W"
    )
    with pytest.raises(
        ContractError, match=r"three-winding transformer\(s\) \['T3W'\]"
    ):
        CON.gridmodel_for(net)


def test_the_off_nominal_map_holds_only_the_off_nominal_lv_ratings():
    net = _campus_net()
    net.trafo.at[net.trafo.index[0], "vn_lv_kv"] = 20.0  # nominal: absent from the map
    assert CON._off_nominal(net) == {net.trafo.index[1]: pytest.approx(5.0, abs=1e-12)}
    net.trafo.loc[:, "vn_lv_kv"] = 20.0
    assert CON._off_nominal(net) == {}
