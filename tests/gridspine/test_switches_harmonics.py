# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The harmonic impedance scan on a campus with switches: a closed switch makes
its two buses one node, an open one leaves them apart, and what the PoC does
not reach is named and never read as a pass.
"""

import copy

import numpy as np

from gridspine.ingest.campus import build_campus
from gridspine.static import harmonic_scan as hs
from gridspine.static.switches import with_position
from tests.gridspine.test_campus import t
from tests.gridspine.test_switches_campus import READER, two_bars

BANK = {"name": "CAP3", "bus": "MV3", "kind": "capacitor_bank", "q_mvar": t(6.0), "steps": 2}


def with_bank(spec):
    spec["campus"]["compensation"] = [dict(BANK)]
    return spec


def one_bar(spec):
    """``spec`` with MV3 drawn as part of MV1 and no switch: what a closed coupler is."""
    spec = copy.deepcopy(spec)
    c = spec["campus"]
    del c["switches"], c["buses"]["MV3"]
    for block in (c["transformers"], c["units"]):
        for row in block.values():
            for key in ("lv_bus", "bus"):
                if row.get(key) == "MV3":
                    row[key] = "MV1"
    for row in c.get("compensation", []):
        row["bus"] = "MV1" if row["bus"] == "MV3" else row["bus"]
    return spec


def without_second_bar(spec):
    """``spec`` without MV3 and everything on it: what an open coupler leaves of the scan."""
    spec = copy.deepcopy(spec)
    c = spec["campus"]
    del c["switches"], c["buses"]["MV3"], c["transformers"]["TR2"], c["units"]["DC_2"]
    c["compensation"] = [x for x in c.get("compensation", []) if x["bus"] != "MV3"]
    if not c["compensation"]:
        del c["compensation"]
    return spec


def z_all_in(campus):
    """Z at the PoC over the orders, max case, every capacitor step in."""
    net = campus.net
    bus = int(net.ext_grid["bus"].iloc[0])
    shunts = hs.switched_shunts(net)
    state = {i: int(shunts.at[i, "max_step"]) for i in shunts.index}
    return hs.z_poc(net, bus, 3000.0, 0.1, state, shunts, hs.orders())


def test_a_closed_coupler_makes_one_node_of_its_two_buses():
    spec = with_bank(two_bars(normal_position="closed"))
    joined, drawn = build_campus(spec, READER), build_campus(one_bar(spec))
    z, want = z_all_in(joined), z_all_in(drawn)
    assert np.abs(want).max() > 10 * np.abs(want).min()  # the bank's resonance is in the range
    np.testing.assert_allclose(z, want, rtol=1e-9, atol=0)


def test_an_open_coupler_leaves_the_second_bar_out():
    spec = with_bank(two_bars())
    # TR2 still feeds MV3 from the PCC, so take it out: MV3 then hangs on the coupler alone
    campus = build_campus(spec, READER)
    campus.net.trafo.loc[campus.net.trafo["name"] == "TR2", "in_service"] = False
    want = z_all_in(build_campus(without_second_bar(spec)))
    np.testing.assert_allclose(z_all_in(campus), want, rtol=1e-9, atol=0)
    closed = with_position(campus, {"BC-20": "closed"})
    assert not np.allclose(z_all_in(closed), want, rtol=1e-3)


def test_what_the_poc_does_not_reach_is_named():
    campus = build_campus(with_bank(two_bars()), READER)
    campus.net.trafo.loc[campus.net.trafo["name"] == "TR2", "in_service"] = False
    bus, cases, notes = hs.campus_cases(campus)
    study = hs.impedance_scan(campus.net, bus, cases, notes=notes)
    said = [n for n in study.notes if "CAP3" in n]
    assert said == ["capacitor bank CAP3 at bus MV3 has no connection to the PoC in this switch position "
                    "and is not in the scan"]
    assert set(study.scan["cap_state"]) == {"none"}  # a bank without a path is no state
