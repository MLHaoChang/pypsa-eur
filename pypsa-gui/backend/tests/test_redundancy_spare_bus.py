# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The spares of a redundancy option stand at the site's electrical load (E4-24)."""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from project_templates import eh_templates as T
from services.adequacy import redundancy as R
from services.adequacy.site_peak import electric_bus

SPARES = ("n1_generation", "n1_conversion", "parallel_storage@1")
LOAD_BUS = {
    "eh_datacenter": "it_bus",
    "eh_datacenter_staged": "it_bus",
    "eh_h2_hub": "hub",
    "eh_h2_hub_staged": "hub",
    "eh_ammonia_staged": "hub",
    "eh_microgrid": "island",
    "eh_microgrid_staged": "island",
    "eh_concentrator_staged": "site",  # its first load is a tonnage
    "eh_ipp_hybrid": None,  # a plant without a load
}


def test_every_template_is_covered():
    assert set(LOAD_BUS) == set(T.BUILDERS)


@pytest.mark.parametrize("scenario", SPARES)
@pytest.mark.parametrize("template", sorted(LOAD_BUS))
def test_every_option_sits_on_an_electrical_bus_that_carries_load(template, scenario):
    n = T.BUILDERS[template]()
    new = {"generators", "storage_units", "links"}
    before = {c: set(getattr(n, c).index) for c in new}
    _, record = R.apply_redundancy_scenario(n, scenario)
    bus = LOAD_BUS[template]
    if bus is None:
        assert record["not_applicable"] is True and record["applied"] == []
        assert record["not_applicable_reason"] == (
            "the site has no electrical load for a spare to back up"
        )
        return
    assert electric_bus(n, bus) and bus in set(n.loads["bus"])
    stands_on = {
        str(b)
        for c in new
        for name in set(getattr(n, c).index) - before[c]
        for b in getattr(n, c).loc[name].filter(regex=r"^bus\d*$")
        if b in set(n.loads["bus"])
    }
    assert stands_on <= {bus}
    if any(set(getattr(n, c).index) - before[c] for c in new):
        assert stands_on == {bus}


def test_the_largest_load_counts_by_its_highest_hour():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    n.add("Bus", ["b", "c", "d"], carrier="AC")
    n.add("Bus", "ore", carrier="ore")
    n.add("Load", "l", bus="b", p_set=100.0)
    peaky = pd.Series([0.0] * 23 + [150.0], n.snapshots)
    n.add("Load", "peaky", bus="c", p_set=peaky)
    assert R._site_load_bus(n) == "c"
    n.add("Load", "static", bus="d", p_set=151.0)
    assert R._site_load_bus(n) == "d"
    n.loads["bus"] = "ore"
    n.buses.loc["ore", "carrier"] = "H2"
    assert R._site_load_bus(n) is None


def test_a_load_that_is_switched_off_does_not_place_the_spares():
    n = pypsa.Network()
    for bus, mw in (("b", 130.0), ("c", 900.0)):
        n.add("Bus", bus, carrier="AC")
        n.add("Load", f"l_{bus}", bus=bus, p_set=mw)
    assert R._site_load_bus(n) == "c"
    n.loads.at["l_c", "active"] = False
    assert R._site_load_bus(n) == "b"
    n.loads.at["l_b", "active"] = False
    _, record = R.apply_redundancy_scenario(n, "n1_generation")
    assert record["not_applicable_reason"] == (
        "the site has no electrical load for a spare to back up"
    )
