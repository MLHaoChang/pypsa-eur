# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""OUTAGE-DATA-1 to -4: where the templates' failure data come from.

The data centre's transformer and the microgrid's hospital feeder carry
published values, computed by ``services.adequacy.bop`` (no copied number).
The grid connection takes a good and a bad case, and its row says what they
rest on, on the shipped years and on entered ones.
"""

from __future__ import annotations

import re

import pandas as pd
import pytest

from project_templates import eh_site as site
from project_templates import eh_templates as T
from services.adequacy import bop

HOURS = 8760.0
DATA_CENTRES = ("eh_datacenter", "eh_datacenter_staged")
MICROGRIDS = ("eh_microgrid", "eh_microgrid_staged")
GRID_IMPORT = (
    *DATA_CENTRES,
    "eh_h2_hub",
    "eh_h2_hub_staged",
    "eh_ammonia_staged",
    "eh_concentrator_staged",
    "eh_ipp_hybrid",
)
#: Entered planning years, one per template that takes them.
ENTERED = {
    "eh_datacenter": {"start_year": 2031, "end_year": 2046},
    "eh_datacenter_staged": {"start_year": 2028, "end_year": 2046},
    "eh_microgrid": {"start_year": 2031, "end_year": 2046},
    "eh_microgrid_staged": {"start_year": 2028, "end_year": 2046},
    "eh_h2_hub": {"start_year": 2031, "end_year": 2046},
    "eh_h2_hub_staged": {"start_year": 2028, "end_year": 2046},
    "eh_ammonia_staged": {"start_year": 2028, "end_year": 2046},
    "eh_ipp_hybrid": {"start_year": 2028, "end_year": 2046},
}


def _rows(tid, planning=None):
    if planning is not None:
        planning = T.planning_spec(tid, planning)
    return {r["item"]: r for r in T.template_meta(tid, planning)["ledger"]}


def test_the_entered_years_are_not_the_shipped_ones():
    # Else the second path below would silently be the first.
    for tid, raw in ENTERED.items():
        assert T._planned(tid, T.planning_spec(tid, raw)) is not None, tid


def _cases(link, kind="own"):
    """Both cases of a link, typed on it or of its class, as (failures a year, hours to repair)."""
    from services.adequacy.assumed_ranges import range_of

    assert link["outage_range"] == kind
    assert pd.isna(link.get("outage_rate_value")) and pd.isna(link.get("mttr_hours"))
    found = range_of(link)
    return tuple(
        (e.failures_per_year, e.hours_to_repair) for e in (found.good, found.bad)
    )


@pytest.mark.parametrize("tid", DATA_CENTRES)
def test_the_site_transformer_has_the_two_cases_of_a_transformer_without_a_spare(tid):
    link = T.BUILDERS[tid]().links.loc["site_transformer"]
    good, bad = _cases(link)
    c = bop.BOP_LIBRARY["power_transformer_above_10mva"]
    assert good == pytest.approx((c.failure_rate_per_year, c.mttr_hours), abs=1e-8)
    # By hand: 1178.5 / 65 h, and 0.0283 x 3,311 h.
    assert good[0] * good[1] == pytest.approx(18.13, abs=5e-3)
    assert bad[0] * bad[1] == pytest.approx(93.70, abs=5e-3)
    assert link["p_nom"] > 10.0  # the class is "above 10 MVA"


@pytest.mark.parametrize("tid", MICROGRIDS)
def test_the_hospital_feeder_is_one_km_of_cable_and_two_terminations(tid):
    link = T.BUILDERS[tid]().links.loc["hospital_feeder"]
    assert link["cable_length_km"] == 1.0
    good, bad = _cases(link, "buried_cable")
    assert good == pytest.approx(bop.cable_feeder(1.0), abs=1e-8)
    assert good[0] * good[1] == pytest.approx(1.95, abs=5e-3)
    # By hand: 1/33.4 + 2/1,130 = 0.03171 a year; 168/33.4 + 902/1,130 = 5.828 h a year, so 183.8 h each.
    assert bad == pytest.approx((0.03171, 183.8), rel=1e-3)
    assert bad[0] * bad[1] == pytest.approx(5.828, abs=1e-3)


@pytest.mark.parametrize("entered", [False, True])
@pytest.mark.parametrize("tid", DATA_CENTRES)
def test_the_transformer_row_states_both_cases_and_their_sources(tid, entered):
    r = _rows(tid, ENTERED[tid] if entered else None)["site_transformer_failure_data"]
    assert (r["component"], r["entity"], r["field"]) == (
        "Link",
        "site_transformer",
        "outage_range",
    )
    assert (r["source"], r["section"]) == ("assumed", "assets")
    assert r["value"] == "out 18.1 h/yr in the good case, 93.7 h/yr in the bad case"
    assert "TU Eindhoven report 93-E-276 (1993), Table 3, p. 7" in r["note"]
    assert "Bad case: 0.0283 failures a year" in r["note"]
    assert "NERC" in r["note"] and "Breaker" not in r["note"]
    # O5: the survey's range, and that the repair time is an estimate.
    assert "33.5" in r["note"] and "2.9 h/yr" in r["note"]
    assert "1,178.5 h is the survey's estimate" in r["note"]
    assert "no spare" in r["note"] and "192 h" in r["note"]
    # O2: only the staged campus draws the outage beside a battery.
    assert ("0.7 h/yr too low" in r["note"]) == (tid == "eh_datacenter_staged")


def test_the_transformer_range_is_what_the_survey_range_gives():
    # O5, by hand: 35 and 400 years between failures at 1178.5 h.
    for years, hours in ((35.0, 33.5), (400.0, 2.9)):
        u = bop.unavailability(1 / years, 1178.5)
        assert u * HOURS == pytest.approx(hours, abs=0.05)


@pytest.mark.parametrize("entered", [False, True])
@pytest.mark.parametrize("tid", MICROGRIDS)
def test_the_feeder_row_states_both_cases_and_the_assumed_km(tid, entered):
    r = _rows(tid, ENTERED[tid] if entered else None)["hospital_feeder_failure_data"]
    assert (r["source"], r["section"], r["entity"], r["field"]) == (
        "assumed",
        "assets",
        "hospital_feeder",
        "outage_range",
    )
    assert "1 km" in r["label"] and "assumed" in r["label"]
    assert r["value"] == "out 1.9 h/yr in the good case, 5.8 h/yr in the bad case"
    assert "Tables 42 and 44, pp. 94 and 98" in r["note"]
    assert "Table 46, p. 99" in r["note"]
    # O3, O4: the breaker, the hours per km, the length that misses 3 h/yr.
    assert (
        "The feeder's breakers are not counted; each would add about 0.30 h/yr "
        "(MV switchgear)." in r["note"]
    )
    assert "1.93 h/yr per km" in r["note"] and "0.02 h/yr" in r["note"]
    assert "about 1.5 km" in r["note"]
    assert "5.03 h/yr per km, plus 0.80 h/yr" in r["note"]
    assert "about 0.4 km" in r["note"]


def test_the_lengths_at_which_the_bad_case_misses_three_hours():
    hours = [
        e.failures_per_year * e.hours_to_repair
        for e in (T.hospital_feeder_range(km).bad for km in (0.4, 0.5))
    ]
    assert hours[0] < 3.0 < hours[1]


def test_the_feeder_row_s_figures_follow_from_the_library():
    cable = bop.BOP_LIBRARY["mv_cable_per_km"]
    end = bop.BOP_LIBRARY["mv_cable_termination"]
    breaker = bop.BOP_LIBRARY["mv_switchgear"]
    assert cable.failure_rate_per_year * cable.mttr_hours == pytest.approx(
        1.93, abs=5e-3
    )
    assert 2 * end.failure_rate_per_year * end.mttr_hours == pytest.approx(
        0.02, abs=5e-3
    )
    assert breaker.failure_rate_per_year * breaker.mttr_hours == pytest.approx(
        0.30, abs=5e-3
    )
    # The microgrid's goal is 3 h/yr: met at 1.5 km, missed at 1.6 km.
    hours = [bop.unavailability(*bop.cable_feeder(km)) * HOURS for km in (1.5, 1.6)]
    assert hours[0] < 3.0 < hours[1]


@pytest.mark.parametrize(
    "tid, entered",
    [(t, False) for t in GRID_IMPORT]
    + [(t, True) for t in GRID_IMPORT if t in ENTERED],
)
def test_the_grid_connection_says_what_its_cases_assume(tid, entered):
    """OUTAGE-DATA-4 and ASSUMED-RANGE-1: a transformer without a spare and its breaker; the hybrid plant is connected
    at the grid's own voltage, so its breaker alone."""
    rows = _rows(tid, ENTERED[tid] if entered else None)
    n = T.BUILDERS[tid]()
    hybrid = tid == "eh_ipp_hybrid"
    key = "grid_connection_without_transformer" if hybrid else "grid_connection"
    for link in ["grid_import"] + (["grid_export"] if hybrid else []):
        r = rows[f"{link}_failure_data"]
        assert n.links.at[link, "outage_range"] == key
        assert "outage_rate_value" not in n.links or pd.isna(
            n.links.at[link, "outage_rate_value"]
        )
        assert (
            r["source"] == "assumed"
            and r["entity"] == link
            and r["field"] == "outage_range"
        )
        assert r["value"] == (
            "Grid connection without transformer" if hybrid else "Grid connection"
        )
        # 1/65 x 1,178.5 h + 1/48 x 15 h and 0.0283 x 3,311 h + 1/24 x 95 h; the breaker is the second part.
        hours = ("0.3", "4.0") if hybrid else ("18.4", "97.7")
        assert r["note"].startswith(
            "Out {} h/yr in the good case and {} h/yr in the bad case.".format(*hours)
        )
        assert (
            "line or cable to the grid is not counted" in r["note"]
            and "93-E-276" in r["note"]
        )
        assert ("12 to 24 months" in r["note"]) != hybrid


def test_the_site_form_marks_its_grid_connection_too():
    p = site.site_params({"site_type": "hospital"})
    rows = {r["item"]: r for r in site.template_meta(p)["ledger"]}
    n = site.build_eh_site(p)
    assert n.links.at["grid_import", "outage_range"] == "grid_connection"
    assert rows["grid_import_failure_data"]["value"] == "Grid connection"


def test_no_template_marks_a_link_it_does_not_have():
    for tid in T.BUILDERS:
        links = T.BUILDERS[tid]().links.index
        for item, r in _rows(tid).items():
            if re.search(r"_(outage_rate|mttr)$", item) and r["component"] == "Link":
                assert r["entity"] in links, (tid, item)


@pytest.mark.parametrize(
    "tid, item, text",
    [
        ("eh_datacenter", "grid_supply_outage_rate", "0.000751 %"),
    ],
)
def test_an_outage_rate_shows_in_percent_to_three_figures_and_binds_them_all(
    tid, item, text
):
    from services import flow_service
    from services.study_chain import data_gaps

    meta = T.template_meta(tid)
    row = _rows(tid)[item]
    [flow] = [
        i for i in flow_service._assumed_items(meta) if i["code"] == f"assumed_{item}"
    ]
    assert f"{row['label']}: {text} (assumed)" in flow["message"]
    # The acknowledgement is bound to the full value, not to the text.
    assert flow["_value"] == str(row["value"])
    [table] = data_gaps._ledger_rows([row], frozenset())
    assert table["shown"] == text


def test_an_outage_rate_that_is_no_number_shows_as_it_is():
    from services import flow_service

    row = {
        **_rows("eh_datacenter")["grid_supply_outage_rate"],
        "value": "to be measured",
    }
    [flow] = [
        i
        for i in flow_service._assumed_items({"ledger": [row]})
        if i["code"] == "assumed_grid_supply_outage_rate"
    ]
    assert "to be measured p.u. (FOR)" in flow["message"]


def test_other_rows_keep_their_digits():
    from services.study_chain import data_gaps

    row = {**_rows("eh_datacenter")["grid_supply_mttr"], "value": 1178.5}
    [table] = data_gaps._ledger_rows([row], frozenset())
    assert table["shown"] == "1,178 h"  # the table's own four figures
    assert data_gaps.outage_rate_text(0.002) == "0.2 %"
    assert data_gaps.outage_rate_text(None) is None
    assert data_gaps.outage_rate_text(True) is None
    assert data_gaps.outage_rate_text(float("nan")) is None


@pytest.mark.parametrize("hours, text", [(1178.5, "1,178.5 h"), (93.4506, "93.4506 h")])
def test_a_repair_time_groups_its_thousands_in_the_to_check_list(hours, text):
    from services import flow_service

    row = {**_rows("eh_datacenter")["grid_supply_mttr"], "value": hours}
    [flow] = flow_service._assumed_items({"ledger": [row]})
    assert f"{row['label']}: {text} (assumed)" in flow["message"]
    assert flow["_value"] == str(hours)


def test_a_whole_repair_time_shows_without_decimals():
    from services import flow_service

    row = {**_rows("eh_datacenter")["grid_supply_mttr"], "value": 12.0}
    [flow] = flow_service._assumed_items({"ledger": [row]})
    assert ": 12 h (assumed)" in flow["message"]


#: Component → its frame, read route, write route and the class the asset form sends.
_WRITES = {
    "Link": ("links", "get_links", "update_link", "LinkCreate"),
    "Generator": (
        "generators",
        "get_generators",
        "update_generator",
        "GeneratorCreate",
    ),
    "StorageUnit": (
        "storage_units",
        "get_storage_units",
        "update_storage_unit",
        "StorageUnitCreate",
    ),
    "Store": ("stores", "get_stores", "update_store", "StoreCreate"),
}


def test_every_component_an_outage_row_can_name_has_a_write_test():
    from services.adequacy import run_assumptions

    assert {component for _, component, _ in run_assumptions._COMPONENTS} <= set(
        _WRITES
    )


@pytest.mark.parametrize("component", _WRITES)
def test_an_outage_rate_row_links_to_a_field_the_write_route_takes(
    component, install_network
):
    """The row's "Edit" target, written through the route the asset form uses and read back.
    The column is not on the frame yet, the case a write could lose silently."""
    import pandas as pd
    import pypsa

    import models.schemas as schemas
    from routers import network as routes
    from services.study_chain import data_gaps

    buses = {"bus0": "a", "bus1": "b"} if component == "Link" else {"bus": "a"}
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", ["a", "b"])
    n.add(component, "unit", **buses)
    live = install_network(n)
    frame, read, write, model = _WRITES[component]
    row = {
        "item": "rate",
        "value": 0.002,
        "unit": "p.u. (FOR)",
        "source": "assumed",
        "component": component,
        "entity": "unit",
        "field": "outage_rate_value",
    }
    [table] = data_gaps._ledger_rows([row], frozenset())
    fix = table["fix"]
    assert (fix["component"], fix["entity"]) == (component, "unit")
    assert fix["section"]
    assert "outage_rate_value" not in getattr(live, frame).columns
    body = getattr(schemas, model)(name="unit", **buses, **{fix["field"]: 0.002065})
    getattr(routes, write)(fix["entity"], body)
    assert getattr(live, frame).at["unit", "outage_rate_value"] == 0.002065
    [back] = [r for r in getattr(routes, read)() if r["name"] == "unit"]
    assert back["outage_rate_value"] == 0.002065
