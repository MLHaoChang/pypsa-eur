"""
GC-01f slice 7: the load-flow reports with a series capacitor. pandapower's
runpp keeps the capacitor's -jXc, so the cable currents carry it; the
reports must not drop the capacitor's own row.
"""

import copy

import pandapower as pp
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static.campus_flow import _solve
from tests.gridspine.test_campus import campus_spec, t
from tests.gridspine.test_campus_series_capacitors import cap_spec

#: Large enough that the cable current moves well past the tolerance.
XC_OHM = 4.0


def _as_line(net):
    """The same net with the capacitor written by hand as a 1 km line of
    r = 0, x = -Xc, no charging: the equivalent GK A2 E4 names."""
    eq = copy.deepcopy(net)
    (i,) = eq.impedance.index
    a, b = int(eq.impedance.at[i, "from_bus"]), int(eq.impedance.at[i, "to_bus"])
    eq.impedance.drop(index=i, inplace=True)
    pp.create_line_from_parameters(eq, a, b, length_km=1.0, r_ohm_per_km=0.0, x_ohm_per_km=-XC_OHM,
                                   c_nf_per_km=0.0, max_i_ka=1.0, name="SC1_EQ")
    return eq


def _cb1(net):
    flow = _solve(net)
    assert flow.converged
    return float(flow.line.set_index("cable").at["CB1", "i_ka"])


def test_the_cable_current_carries_the_capacitor_as_a_negative_reactance():
    net = build_campus(cap_spec(xc_ohm=t(XC_OHM, "datasheet"))).net
    got, ref = _cb1(net), _cb1(_as_line(net))
    assert got == pytest.approx(ref, abs=1e-6)
    # the capacitor is not a no-op here: the same campus without it gives CB1 another current
    assert abs(_cb1(build_campus(campus_spec()).net) - got) > 1e-4
