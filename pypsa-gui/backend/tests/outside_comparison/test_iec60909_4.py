# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The app's short-circuit entry on the published IEC TR 60909-4 network."""

import pandapower as pp
import pytest

from gridspine.static import voltage_factor as VF
from tests.outside_comparison import harness


@pytest.fixture(scope="module")
def published():
    return harness.figures("published/iec60909_4.json")


@pytest.fixture(scope="module")
def result():
    net = pp.from_json(str(harness.HERE / "published" / "iec60909_4_network.json"))
    # The arguments of the app's studies (gridspine/static/campus_sc.py): kappa
    # is left at pandapower's default, C, which is what the values were made with.
    VF.calc_sc(net, case="max", ip=True)
    return net.res_bus_sc


@pytest.mark.parametrize(
    "column, key, allowed",
    [("ikss_ka", "ikss_ka", "ikss_rel"), ("ip_ka", "ip_ka", "ip_rel")],
)
def test_the_published_fault_currents(published, result, column, key, allowed):
    outside = published[key]
    harness.assert_within(
        column,
        result[column].iloc[: len(outside)],
        outside,
        rel=published["allowed"][allowed],
    )


@pytest.mark.parametrize("app, outside", [(1.002, 1.0), (float("nan"), 1.0)])
def test_the_harness_refuses_a_figure_outside_the_allowed_difference(app, outside):
    with pytest.raises(AssertionError):
        harness.assert_within("x", [app], [outside], rel=0.001)
