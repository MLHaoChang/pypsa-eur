"""Finding E6-10, owner decisions BAY-1 and BAY-GRID-1: the switchgear bays of the nine templates.

The numbers are counted by hand on each template's single-line diagram: one for every transformer, cable, unit and
load drawn at the bus, and one for the grid connection. Every unit counts as built here, whatever a solve would do.
"""

from __future__ import annotations

import pytest

from project_templates import (
    eh_ammonia,
    eh_concentrator,
    eh_ipp,
    eh_staged_hubs,
    eh_templates,
)

TEMPLATES = {
    "eh_datacenter": (
        eh_templates.build_eh_datacenter,
        # MV: import, transformer, 4 gensets, PV, new genset, cooling, offices; IT: transformer, UPS, 2 batteries, IT load
        {"GRID": 2, "DC_MV": 10, "IT_BUS": 5},
    ),
    "eh_datacenter_staged": (
        eh_templates.build_eh_datacenter_staged,
        {"GRID": 2, "DC_MV": 12, "IT_BUS": 7},  # three new gensets, three batteries
    ),
    "eh_h2_hub": (eh_templates.build_eh_h2_hub, {"GRID": 2, "HUB": 10}),
    "eh_h2_hub_staged": (
        lambda: eh_staged_hubs.build_eh_h2_hub_staged(eh_templates),
        {"GRID": 2, "HUB": 19},
    ),
    "eh_microgrid": (
        eh_templates.build_eh_microgrid,
        # island: tie, hospital feeder, PV, wind, 3 diesels, new diesel, 2 batteries, homes
        {"MAINLAND": 2, "ISLAND": 11, "HOSPITAL": 2},
    ),
    "eh_microgrid_staged": (
        lambda: eh_staged_hubs.build_eh_microgrid_staged(eh_templates),
        {"MAINLAND": 2, "ISLAND": 21, "HOSPITAL": 2},
    ),
    "eh_ammonia_staged": (
        lambda: eh_ammonia.build_eh_ammonia_staged(eh_templates),
        {"GRID": 2, "HUB": 19},
    ),
    "eh_concentrator_staged": (
        lambda: eh_concentrator.build_eh_concentrator_staged(
            eh_templates, years=(2027,)
        ),
        {"GRID": 2, "SITE": 10},
    ),
    "eh_ipp_hybrid": (eh_ipp.build_eh_ipp_hybrid, {"GRID": 2, "POI": 4}),
}


def _campus(build):
    from gridspine.producers.campus import draft_campus

    n = build()
    for table in (n.generators, n.links, n.storage_units):
        if len(table):  # as if solved: what the template sizes later is built at 10 MW
            size = table[["p_nom", "p_nom_opt"]].max(axis=1)
            table["p_nom_opt"] = size.where(size > 0, 10.0)
    return draft_campus(n).spec["campus"]


def _bays(campus):
    from gridspine.static.campus_bays import feeders

    built = set(map(str, campus["units"]))
    buses = dict.fromkeys([str(campus["pcc"]["bus"]), *map(str, campus["buses"])])
    return {b: len(feeders(campus, b, built)) for b in buses}


@pytest.mark.parametrize("name", TEMPLATES)
def test_every_bus_of_a_template_has_the_bays_counted_by_hand(name):
    build, by_hand = TEMPLATES[name]
    assert _bays(_campus(build)) == by_hand


def test_a_feeder_of_three_runs_has_one_bay_at_each_end():
    """The island's hospital feeder: two runs fewer at each end are four 11 kV bays of 40,300 EUR, 161,200 EUR."""
    build, by_hand = TEMPLATES["eh_microgrid"]
    campus = _campus(build)
    (feeder,) = campus["cables"]
    campus["cables"][feeder]["parallel"] = 3
    assert _bays(campus) == by_hand
