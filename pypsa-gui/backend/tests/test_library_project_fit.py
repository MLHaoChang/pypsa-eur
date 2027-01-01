# SPDX-License-Identifier: MIT
"""Independent checks for project-scale voltage matching."""

from types import SimpleNamespace

import pandas as pd
import pytest
from pypsa import Network

from services.library import project_fit


def _network_with_buses(buses):
    return SimpleNamespace(buses=buses, loads=pd.DataFrame(columns=["bus"]))


@pytest.mark.parametrize(
    ("entry_voltages", "expected"),
    [
        ((110, 33), "yes"),
        ((110, 20), "no"),
        ((110, 10.5), "yes"),
        ((33,), "yes"),
        ((30,), "no"),
        ((), "unknown"),
    ],
)
def test_equipment_needs_only_the_voltages_it_uses(entry_voltages, expected):
    entry = SimpleNamespace(voltages_kv=entry_voltages, country=None, unreadable=False)
    result, reason = project_fit.fit(entry, voltages_kv=(110, 33, 10), country="DE")
    assert result == expected
    assert reason


@pytest.mark.parametrize(
    ("entry_kv", "site_kv"),
    [(400, 380), (380, 400), ("400", 380), (380, "400"), (380.0, 400.0)],
)
def test_380_and_400_kv_are_one_level_in_either_direction(entry_kv, site_kv):
    entry = SimpleNamespace(voltages_kv=(entry_kv,), country=None, unreadable=False)
    state, reason = project_fit.fit(entry, voltages_kv=(site_kv,), country=None)
    assert state == "yes"
    assert reason


@pytest.mark.parametrize(
    ("entry_kv", "site_kv", "expected"),
    [
        (400, 379, "no"),
        (400, 380, "yes"),
        (400, 381, "yes"),
        (401, 380, "no"),
        (380, 400, "yes"),
        (420, 380, "no"),
        (220, 230, "yes"),
        (132, 150, "no"),
        (110, 132, "no"),
    ],
)
def test_special_pair_does_not_change_other_voltage_tolerance(
    entry_kv, site_kv, expected
):
    entry = SimpleNamespace(voltages_kv=(entry_kv,), country=None, unreadable=False)
    assert project_fit.fit(entry, voltages_kv=(site_kv,), country=None)[0] == expected


def test_two_voltage_entry_still_requires_each_level():
    entry = SimpleNamespace(voltages_kv=(400, 110), country=None, unreadable=False)
    assert project_fit.fit(entry, voltages_kv=(380, 110), country=None)[0] == "yes"
    state, reason = project_fit.fit(entry, voltages_kv=(380, 20), country=None)
    assert state == "no"
    assert "110 kV" in reason


def test_380_and_400_match_even_with_an_unrated_project_bus():
    entry = SimpleNamespace(voltages_kv=(400,), country=None, unreadable=False)
    assert (
        project_fit.fit(entry, voltages_kv=(380,), country=None, has_unrated_bus=True)[
            0
        ]
        == "yes"
    )


def test_all_standard_voltage_pairs_change_only_for_380_and_400():
    levels = (10, 20, 33, 66, 110, 132, 150, 220, 230, 275, 380, 400, 420, 500)
    for entry_kv in levels:
        for site_kv in levels:
            baseline = max(entry_kv, site_kv) / min(entry_kv, site_kv) <= 1.05
            expected = baseline or {entry_kv, site_kv} == {380, 400}
            entry = SimpleNamespace(
                voltages_kv=(entry_kv,), country=None, unreadable=False
            )
            actual = project_fit.fit(entry, voltages_kv=(site_kv,), country=None)[0]
            assert (actual == "yes") is expected, (entry_kv, site_kv, actual)


def test_country_can_refuse_with_unknown_voltage_and_unreadable_always_unknown():
    entry = SimpleNamespace(voltages_kv=(), country="GB", unreadable=False)
    assert project_fit.fit(entry, voltages_kv=(), country="DE")[0] == "no"
    entry.unreadable = True
    assert project_fit.fit(entry, voltages_kv=(), country="DE")[0] == "unknown"


def test_network_summary_ignores_other_carriers_and_nonphysical_values():
    buses = pd.DataFrame(
        {
            "v_nom": [33, 110, 33, float("nan"), -20, 30, float("inf"), 10],
            "carrier": ["AC", "DC", "", "AC", "AC", "H2", "DC", "heat"],
            "country": ["de", "DE", "", "DE", "DE", "GB", "DE", "FR"],
        }
    )
    assert project_fit.of_network(
        _network_with_buses(buses)
    ) == project_fit.SiteVoltages((33, 110), "DE", True)
    buses.loc[1, "country"] = "FR"
    assert project_fit.of_network(_network_with_buses(buses)).country is None


@pytest.mark.parametrize("carrier", ["electricity", "low voltage"])
def test_fit_uses_shared_electric_carrier_classification(carrier):
    network = Network()
    network.add("Bus", "High voltage", v_nom=110, carrier="AC")
    network.add("Bus", "Distribution", v_nom=33, carrier=carrier)
    network.add("Bus", "Heat", v_nom=20, carrier="heat")
    site = project_fit.of_network(network)
    assert site.voltages_kv == (33, 110)

    entry = SimpleNamespace(voltages_kv=(110, 33), country=None, unreadable=False)
    assert (
        project_fit.fit(entry, voltages_kv=site.voltages_kv, country=site.country)[0]
        == "yes"
    )


def test_network_voltage_count_is_bounded_and_deduplicated():
    buses = pd.DataFrame({"v_nom": list(range(1, 102)) + [10]})
    site = project_fit.of_network(_network_with_buses(buses))
    assert len(site.voltages_kv) == len(set(site.voltages_kv)) == 50
    assert site.country is None
    assert 1.0 not in site.voltages_kv
    assert site.has_unrated_bus


def test_uppercase_expansion_is_not_a_valid_country_code():
    entry = SimpleNamespace(voltages_kv=(33,), country="SE", unreadable=False)
    assert project_fit.fit(entry, voltages_kv=(33,), country="ß")[0] == "yes"
    buses = pd.DataFrame({"v_nom": [33, 110], "country": ["ß", "se"]})
    assert project_fit.of_network(_network_with_buses(buses)).country == "SE"
