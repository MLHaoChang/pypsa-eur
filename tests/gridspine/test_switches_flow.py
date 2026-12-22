"""
Switches in the load flow, the transformer groups, the taps and the voltage check.

* a closed coupler against the same campus with one bus in place of two, and
  an open one against the campus without it;
* a bus without supply: found from the topology, never a pass.
"""

import math

import pytest

from gridspine.static import campus_flow as F
from gridspine.static.campus_reactive import compensation_bus
from gridspine.static.campus_taps import Taps, excursion, voltage_bands
from gridspine.static.switches import dead_buses, joined, with_position
from gridspine.templates.grid_codes import load_grid_code
from tests.gridspine.test_campus import t
from tests.gridspine.test_campus_taps import oltc
from tests.gridspine.test_switches_campus import (
    _campus,
    coupler,
    transfer_campus,
    two_bars,
)

PROFILE = load_grid_code("eu_rfg_dcc_ce")


def one_bar(spec):
    """``spec`` with MV1 in place of MV3 and without its switches."""
    c = spec["campus"]
    del c["buses"]["MV3"], c["switches"]
    for tr in c["transformers"].values():
        for end in ("hv_bus", "lv_bus"):
            tr[end] = tr[end].replace("MV3", "MV1")
    for u in c["units"].values():
        u["bus"] = u["bus"].replace("MV3", "MV1")
    return spec


def names(net, buses):
    return sorted(str(net.bus.at[b, "name"]) for b in buses)


# --------------------------------------------------------------------------
# buses that count as one, and buses without supply


def test_the_buses_a_closed_switch_joins_are_one_group():
    for position, groups in (("open", 5), ("closed", 4)):
        net = _campus(two_bars(normal_position=position)).net
        node = joined(net)
        index = dict(zip(net.bus["name"], net.bus.index))
        assert set(node) == set(net.bus.index)
        # PCC, MV1, MV2, MV3: one fewer when the coupler joins two of them
        assert len(set(node.values())) == groups - 1
        assert (node[index["MV1"]] == node[index["MV3"]]) == (position == "closed")


def test_a_bus_without_supply_is_found_from_the_topology():
    campus = _campus(transfer_campus("open"))
    net = campus.net
    assert names(net, dead_buses(net)) == ["MV4"]
    net.trafo.loc[net.trafo["name"] == "TR2", "in_service"] = False
    assert names(net, dead_buses(net)) == ["MV3", "MV4"]
    fed = with_position(campus, {"BC-20": "closed", "TS-123456789": "MV3"})
    assert dead_buses(fed.net) == set()


# --------------------------------------------------------------------------
# groups


def test_transformers_on_both_sides_of_a_closed_coupler_are_one_group():
    assert F.trafo_groups(_campus(two_bars())) == {"TR1": ["TR1"], "TR2": ["TR2"]}
    campus = _campus(two_bars(normal_position="closed"))
    assert F.trafo_groups(campus) == {"TR1+TR2": ["TR1", "TR2"]}


def test_a_transformer_behind_a_closed_switch_at_the_connection_point_is_at_it():
    for position, held in (("open", {"TR1"}), ("closed", {"TR1", "TR2"})):
        spec = two_bars()
        c = spec["campus"]
        c["buses"]["HV2"] = {"vn_kv": 110.0}
        c["transformers"]["TR2"]["hv_bus"] = "HV2"
        c["switches"]["HV"] = coupler(
            from_bus="PCC", to_bus="HV2", normal_position=position
        )
        c["pcc"].update(tie_normally_open=True, p_connection_mw=t(40.0))
        campus = _campus(spec)
        assert F.held_transformers(campus) == held
        assert ("HV2" in voltage_bands(campus, PROFILE)) == (position == "open")


def test_compensation_never_goes_to_a_bus_without_supply():
    campus = _campus(two_bars())
    assert compensation_bus(campus) == "MV1"
    campus.net.trafo.loc[campus.net.trafo["name"] == "TR1", "in_service"] = False
    assert compensation_bus(campus) == "MV3"
    campus.net.trafo["in_service"] = False
    assert compensation_bus(campus) == "PCC"


# --------------------------------------------------------------------------
# taps


def tapped(spec):
    for tr in spec["campus"]["transformers"].values():
        tr["tap"] = oltc()
    return spec


def seen(tapper):
    return [(g.name, g.depth, g.pcc, g.fed, g.zone) for g in tapper.groups]


def test_a_closed_coupler_gives_the_tap_groups_of_one_bus():
    spec = two_bars(normal_position="closed")
    # a transformer below each side, at the same depth once the bars are one
    for name, bus in (("LT1", "MV1"), ("LT3", "MV3")):
        low = spec["campus"]["transformers"][name] = dict(
            spec["campus"]["transformers"]["TR1"]
        )
        spec["campus"]["buses"][f"{name}-LV"] = {"vn_kv": 10.0}
        low.update(hv_bus=bus, lv_bus=f"{name}-LV", vn_hv_kv=t(20.0), vn_lv_kv=t(10.0))
    closed = seen(Taps(_campus(tapped(spec)), PROFILE))
    one = seen(Taps(_campus(tapped(one_bar(spec))), PROFILE))
    drop = [(n, d, p, f - {"MV3"}, z - {"MV3"}) for n, d, p, f, z in closed]
    assert drop == one
    assert "MV3" in closed[0][3]


def test_an_open_coupler_leaves_each_side_to_its_own_taps():
    groups = {g.name: g for g in Taps(_campus(tapped(two_bars())), PROFILE).groups}
    assert groups["TR1"].fed == {"MV1", "MV2"} and groups["TR2"].fed == {"MV3"}


def test_a_voltage_that_is_no_number_is_the_worst_excursion_wherever_it_stands():
    bands = {"A": (0.9, 1.1), "B": (0.9, 1.1)}
    nan = math.nan
    for vm in ({"A": nan, "B": 1.0}, {"A": 1.0, "B": nan}, {"A": nan, "B": 0.5}):
        assert excursion(vm, bands) == math.inf
    # a bus without supply is not judged here, and hides nothing
    assert excursion({"A": None, "B": 0.5}, bands) == pytest.approx(0.4)
    assert excursion({"A": 0.8, "B": None}, bands) == pytest.approx(0.1)


def test_the_tap_search_leaves_out_a_bus_without_supply():
    spec = tapped(transfer_campus("open"))
    del spec["campus"]["units"]["DC_4"]
    campus = _campus(spec)
    tapper = Taps(campus, PROFILE)
    vm = tapper._vm(campus.net)
    assert vm["MV4"] is None and all(v > 0 for b, v in vm.items() if b != "MV4")
    assert math.isfinite(tapper.out_of_band(campus.net))
