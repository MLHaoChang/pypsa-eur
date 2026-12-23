# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Switchgear bays (owner decisions BAY-1 and BAY-GRID-1): one per feeder, more
where the feeder's design current asks for them. Every current is worked out
here from a load flow solved straight in pandapower.
"""

import math

import pandapower as pp
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static.campus_bays import (
    GRID_FEEDER,
    NOT_CHECKED,
    BayRule,
    feeder_currents,
    feeders,
    worst_currents,
)
from tests.gridspine.test_campus import campus_spec, direct_net

UNITS = frozenset({"DC_LOAD", "BESS1", "PV1", "GEN1"})


def entry(amps=None):
    e = {"id": "SG"}
    if amps is not None:
        e["i_rated_ka"] = {"value": amps / 1e3, "source": "assumed"}
    return e


def solved(net):
    pp.runpp(net)
    return {(r.bus, r.feeder): r.i_ka for r in feeder_currents(net).itertuples()}


def test_a_feeder_is_a_connection_and_a_cable_is_one_with_all_its_runs():
    campus = campus_spec()["campus"]
    campus["cables"]["CB1"]["parallel"] = 3
    campus["compensation"] = [{"name": "CAP", "bus": "MV1"}]
    assert feeders(campus, "MV1", UNITS) == ["TR1", "TR2", "CB1", "BESS1", "PV1", "CAP"]
    assert feeders(campus, "MV2", UNITS - {"GEN1"}) == ["CB1", "DC_LOAD"]
    assert feeders(campus, "PCC", UNITS) == ["TR1", "TR2", GRID_FEEDER]
    assert feeders(campus, "PCC", UNITS, grid_side=False) == ["TR1", "TR2"]


def test_the_currents_are_those_of_the_load_flow_at_each_end():
    net = direct_net()
    got = solved(net)
    kv = 20.0 * net.res_bus.at[2, "vm_pu"]
    load = 50.0 / 0.98 / (math.sqrt(3) * kv)
    assert got["MV2", "DC_LOAD"] == pytest.approx(load, rel=1e-6)
    assert got["PCC", "TR1"] == pytest.approx(net.res_trafo.at[0, "i_hv_ka"])
    assert got["MV1", "TR1"] == pytest.approx(net.res_trafo.at[0, "i_lv_ka"])
    assert got["MV1", "TR1"] > 5 * got["PCC", "TR1"]
    # the two transformers carry what the grid connection brings
    assert got["PCC", GRID_FEEDER] == pytest.approx(2 * got["PCC", "TR1"], rel=1e-6)


def test_the_runs_of_a_cable_are_summed():
    net = direct_net()
    one = solved(net)["MV1", "CB1"]
    net.line.at[0, "parallel"] = 2
    assert solved(net)["MV1", "CB1"] == pytest.approx(one, rel=0.02)


def test_the_worst_hour_and_case_decide():
    import pandas as pd

    from gridspine.static.campus_flow import apply_hour, solve_cases

    campus = build_campus(campus_spec())

    def rows(p):
        return pd.DataFrame(
            [
                {"unit_id": u, "status": 1, "p_mw": mw}
                for u, mw in {
                    "DC_LOAD": -p,
                    "BESS1": 0.0,
                    "PV1": 0.0,
                    "GEN1": 0.0,
                }.items()
            ]
        )

    flows = {
        (2030, 1): solve_cases(campus, rows(20.0)),
        (2030, 2): solve_cases(campus, rows(40.0)),
    }
    apply_hour(campus, rows(40.0))
    net = campus.net
    out = net.trafo.index[net.trafo["name"] == "TR1"]
    net.trafo.loc[out, "in_service"] = False
    alone = solved(net)
    assert worst_currents({}) == {}  # no hour was solved
    worst = worst_currents(flows)
    assert worst["MV1", "TR2"] == pytest.approx(alone["MV1", "TR2"], rel=1e-6)
    assert (
        worst["MV1", "TR2"]
        > 1.9
        * flows[2030, 2]["intact"].feeders.set_index(["bus", "feeder"])["i_ka"][
            "MV1", "TR2"
        ]
    )


@pytest.mark.parametrize(
    "amps, bays", [(1000.0, 2), (1200.0, 1), (1199.0, 2), (599.0, 3)]
)
def test_a_feeder_above_the_rated_current_has_more_bays(amps, bays):
    """1000 A with the 20 % margin are 1200 A."""
    campus = campus_spec()["campus"]
    rule = BayRule(UNITS, 0.2)
    currents = {
        ("MV2", "CB1"): 1.0,
        ("MV2", "DC_LOAD"): 0.1,
        ("MV2", "GEN1"): 0.0,
        ("MV1", "CB1"): 9.0,
    }
    assert rule.per_feeder(campus, "MV2", entry(amps), currents) == {
        "CB1": bays,
        "DC_LOAD": 1,
        "GEN1": 1,
    }
    assert rule.count(campus, "MV2", entry(amps), currents) == bays + 2
    note = rule.note(campus, "MV2", entry(amps), currents)
    assert note == (
        ""
        if bays == 1
        else f"CB1 has {bays} bays: 1000 A with the 20 % margin is above the {amps:.0f} A of one"
    )


def test_without_a_rated_current_the_count_says_that_it_was_not_checked():
    campus = campus_spec()["campus"]
    rule = BayRule(UNITS, 0.2)
    currents = {("MV2", "CB1"): 99.0}
    assert rule.count(campus, "MV2", entry(), currents) == 3
    assert rule.note(campus, "MV2", entry(), currents).startswith(NOT_CHECKED)


def test_a_feeder_without_a_load_flow_current_is_named_as_not_checked():
    campus = campus_spec()["campus"]
    currents = {("MV2", "CB1"): 0.1, ("MV2", "GEN1"): 0.1}
    note = BayRule(UNITS, 0.2).note(campus, "MV2", entry(1250.0), currents)
    assert note == f"{NOT_CHECKED}: no load flow gives the current of DC_LOAD"
