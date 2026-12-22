# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""OUTAGE-DATA-1 to -4: where the templates' failure data come from.

The data centre's transformer, the microgrid's hospital feeder and the grid
connection carry published values, computed by ``services.adequacy.bop`` (no
copied number), on the shipped years and on entered ones. Only the site form's
connections below 110 kV have no source, and say so.
"""

from __future__ import annotations

import math
import re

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


@pytest.mark.parametrize("tid", DATA_CENTRES)
def test_the_site_transformer_is_the_library_row_without_a_spare(tid):
    link = T.BUILDERS[tid]().links.loc["site_transformer"]
    c = bop.bop_component("power_transformer_above_10mva", "t")
    assert link["outage_rate_value"] == pytest.approx(c.q, abs=5e-10)
    assert link["mttr_hours"] == pytest.approx(1178.5, abs=1e-9)
    assert link["outage_rate_value"] * HOURS == pytest.approx(18.09, abs=5e-3)
    assert link["p_nom"] > 10.0  # the class is "above 10 MVA"


@pytest.mark.parametrize("tid", MICROGRIDS)
def test_the_hospital_feeder_is_one_km_of_cable_and_two_terminations(tid):
    link = T.BUILDERS[tid]().links.loc["hospital_feeder"]
    lam, r = bop.cable_feeder(1.0)
    assert link["outage_rate_value"] == pytest.approx(
        bop.unavailability(lam, r), abs=5e-10
    )
    assert link["mttr_hours"] == pytest.approx(93.45, abs=5e-3)
    assert link["outage_rate_value"] * HOURS == pytest.approx(1.95, abs=5e-3)


@pytest.mark.parametrize("entered", [False, True])
@pytest.mark.parametrize("tid", DATA_CENTRES)
def test_the_transformer_rows_state_the_values_the_network_carries(tid, entered):
    rows = _rows(tid, ENTERED[tid] if entered else None)
    link = T.BUILDERS[tid]().links.loc["site_transformer"]
    rate, mttr = rows["site_transformer_outage_rate"], rows["site_transformer_mttr"]
    assert (rate["value"], mttr["value"]) == (
        link["outage_rate_value"],
        link["mttr_hours"],
    )
    for r, field in ((rate, "outage_rate_value"), (mttr, "mttr_hours")):
        assert (r["component"], r["entity"], r["field"]) == (
            "Link",
            "site_transformer",
            field,
        )
        assert (r["source"], r["section"]) == ("assumed", "assets")
        assert "TU Eindhoven report 93-E-276 (1993), Table 3, p. 7" in r["note"]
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
def test_the_feeder_rows_state_the_values_and_the_assumed_km(tid, entered):
    rows = _rows(tid, ENTERED[tid] if entered else None)
    link = T.BUILDERS[tid]().links.loc["hospital_feeder"]
    rate, mttr = rows["hospital_feeder_outage_rate"], rows["hospital_feeder_mttr"]
    assert (rate["value"], mttr["value"]) == (
        link["outage_rate_value"],
        link["mttr_hours"],
    )
    for r in (rate, mttr):
        assert (r["source"], r["section"], r["entity"]) == (
            "assumed",
            "assets",
            "hospital_feeder",
        )
        assert "1 km" in r["label"] and "assumed" in r["label"]
        assert "Table 42, p. 94" in r["note"] and "Table 46, p. 99" in r["note"]
        # O3, O4: the breaker, the hours per km, the length that misses 3 h/yr.
        assert (
            "The feeder's breakers are not counted; each would add about 0.30 h/yr "
            "(MV switchgear)." in r["note"]
        )
        assert "1.93 h/yr per km" in r["note"] and "0.02 h/yr" in r["note"]
        assert "about 1.5 km" in r["note"]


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
    # The range: the same table's median repair, 35.0 h.
    median = cable.failure_rate_per_year * 35.0 + 0.02
    assert f"{median:.1f}" == "0.7"
    assert (
        "median of 35.0 h would give about 0.7 h/yr"
        in (_rows("eh_microgrid")["hospital_feeder_mttr"]["note"])
    )
    # The microgrid's goal is 3 h/yr: met at 1.5 km, missed at 1.6 km.
    hours = [bop.unavailability(*bop.cable_feeder(km)) * HOURS for km in (1.5, 1.6)]
    assert hours[0] < 3.0 < hours[1]


@pytest.mark.parametrize(
    "tid, entered",
    [(t, False) for t in GRID_IMPORT]
    + [(t, True) for t in GRID_IMPORT if t in ENTERED],
)
def test_the_grid_connection_is_a_breaker_and_a_transformer_where_the_voltage_changes(
    tid, entered
):
    rows = _rows(tid, ENTERED[tid] if entered else None)
    n = T.BUILDERS[tid]()
    link = n.links.loc["grid_import"]
    kv, site_kv = n.buses.loc[[link["bus0"], link["bus1"]], "v_nom"]
    transformer = bool(kv != site_kv)
    lam, repair = bop.grid_connection(transformer)
    rate, mttr = rows["grid_import_outage_rate"], rows["grid_import_mttr"]
    assert link["outage_rate_value"] == rate["value"]
    assert link["mttr_hours"] == mttr["value"]
    assert rate["value"] == pytest.approx(bop.unavailability(lam, repair), abs=1e-9)
    assert mttr["value"] == round(repair, 1)
    hours = "18.4 h/yr" if transformer else "0.31 h/yr"
    assert f"{rate['value'] * HOURS:.{1 if transformer else 2}f} h/yr" == hours
    for r in (rate, mttr):
        note = r["note"]
        assert (r["source"], r["entity"]) == ("assumed", "grid_import")
        assert note.startswith("Assumed for this site from survey averages")
        assert hours in note and "one failure in 48 years, 15 h" in note
        assert "line or cable to the site is not counted" in note
        assert "93-E-276 (1993)" in note and "p. 21" in note
        assert ("no spare" in r["label"]) is transformer
        assert ("one failure in 65 years, 1,178.5 h" in note) is transformer
        assert ("Table 3, p. 7" in note) is transformer
        # The breaker value is for 110 kV: said wherever the connection is not.
        assert (f"this connection is at {kv:g} kV" in note) is (kv != 110.0)


def test_the_connection_note_s_range_follows_from_its_sources():
    # Bollen 93-E-276: transformer 110 kV 1/30 a year, 120 h, and 220 kV 1/20, 180 h (p. 5);
    # cable above 15 kV 1/90.7 per km, 16 h (p. 94); 110 kV cable 1/11 per km, 40 h.
    breaker = bop.BOP_LIBRARY["hv_circuit_breaker_110kv"]
    survey = bop.BOP_LIBRARY["power_transformer_above_10mva"]
    b = (breaker.failure_rate_per_year, breaker.mttr_hours)

    def hours(*parts):
        return bop.unavailability(*bop.series_rate_and_repair([b, *parts])) * HOURS

    spare = (survey.failure_rate_per_year, survey.replace_hours)
    one = bop.unavailability(survey.failure_rate_per_year, survey.mttr_hours)
    assert (b[0] * 48, b[1]) == (pytest.approx(1.0), 15.0)
    note = _rows("eh_h2_hub")["grid_import_mttr"]["note"]
    for value, text in (
        (hours((1 / 30, 120.0)), "4.3 h/yr at 110 kV"),
        (hours((1 / 20, 180.0)), "9.3 h/yr at 220 kV"),
        (hours(spare), "3.3 h/yr if the network operator holds a spare"),
        (hours() + one**2 * HOURS, "0.35 h/yr with two transformers"),
        (16 / 90.7, "0.18 h/yr per km (above 15 kV)"),
        (40 / 11, "3.6 h/yr per km (110 kV)"),
    ):
        stated = text.split(" ")[0]
        assert f"{value:.{len(stated.split('.')[1])}f}" == stated
        assert text in note


def test_the_one_repair_time_reads_low_by_what_the_note_says():
    # Hours short once a store has bridged S hours: each failure's repair is
    # exponential, so its hours beyond S shrink by exp(-S / repair).
    parts = [
        (bop.BOP_LIBRARY[k].failure_rate_per_year, bop.BOP_LIBRARY[k].mttr_hours)
        for k in ("hv_circuit_breaker_110kv", "power_transformer_above_10mva")
    ]
    lam, repair = bop.grid_connection(transformer=True)

    def low(bridged):
        two = sum(a * r * math.exp(-bridged / r) for a, r in parts)
        return 100 * (1 - lam * repair * math.exp(-bridged / repair) / two)

    # The hybrid plant's breaker has one kind of repair, so there is no mean.
    assert "rated power" not in _rows("eh_ipp_hybrid")["grid_import_mttr"]["note"]
    for tid in (t for t in GRID_IMPORT if t != "eh_ipp_hybrid"):
        note = _rows(tid)["grid_import_mttr"]["note"]
        # The template's own longest battery, as its network has it.
        own = float(T.BUILDERS[tid]().storage_units["max_hours"].max())
        assert f"run up to {own:g} h at rated power: {low(own):.1f} % too low" in note
        assert f"{low(24):.1f} % for 24 h, {low(100):.0f} % for 100 h" in note


def test_the_hybrid_plant_s_two_meters_are_one_connection():
    rows = _rows("eh_ipp_hybrid")
    n = T.BUILDERS["eh_ipp_hybrid"]()
    assert not [item for item in rows if item.startswith("grid_export_")]
    assert n.links.loc["grid_export", ["outage_rate_value", "mttr_hours"]].isna().all()
    for item in ("grid_import_outage_rate", "grid_import_mttr"):
        assert (
            "Import and export are one connection and fail together"
            in rows[item]["note"]
        )


@pytest.mark.parametrize("mw, sourced", [(30.0, False), (31.0, True)])
def test_the_site_form_uses_the_published_values_at_110_kv_only(mw, sourced):
    p = site.site_params({"site_type": "hospital", "connection_mw": mw})
    rows = {r["item"]: r for r in site.template_meta(p)["ledger"]}
    n = site.build_eh_site(p)
    outage = T.grid_connection_outage(transformer=True) if sourced else (0.002, 12.0)
    assert bool(n.buses.at["grid", "v_nom"] == 110.0) is sourced
    for item, field, value in zip(
        ("grid_import_outage_rate", "grid_import_mttr"),
        ("outage_rate_value", "mttr_hours"),
        outage,
    ):
        assert rows[item]["value"] == n.links.at["grid_import", field] == value
        assert ("assumed, no source" in rows[item]["label"]) is not sourced


def test_the_grid_supply_says_its_table_is_one_country():
    for item in ("grid_supply_outage_rate", "grid_supply_mttr"):
        note = _rows("eh_datacenter")[item]["note"]
        assert "Table 2-18, p. 79, which is Slovenia's transmission grid only" in note


def test_no_template_marks_a_link_it_does_not_have():
    for tid in T.BUILDERS:
        links = T.BUILDERS[tid]().links.index
        for item, r in _rows(tid).items():
            if re.search(r"_(outage_rate|mttr)$", item) and r["component"] == "Link":
                assert r["entity"] in links, (tid, item)


@pytest.mark.parametrize(
    "tid, item, text",
    [
        ("eh_datacenter", "site_transformer_outage_rate", "0.207 %"),
        ("eh_microgrid", "hospital_feeder_outage_rate", "0.0222 %"),
        ("eh_datacenter", "grid_supply_outage_rate", "0.000751 %"),
        ("eh_datacenter", "grid_import_outage_rate", "0.21 %"),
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
        **_rows("eh_datacenter")["grid_import_outage_rate"],
        "value": "to be measured",
    }
    [flow] = [
        i
        for i in flow_service._assumed_items({"ledger": [row]})
        if i["code"] == "assumed_grid_import_outage_rate"
    ]
    assert "to be measured p.u. (FOR)" in flow["message"]


def test_other_rows_keep_their_digits():
    from services.study_chain import data_gaps

    row = _rows("eh_datacenter")["site_transformer_mttr"]
    [table] = data_gaps._ledger_rows([row], frozenset())
    assert table["shown"] == "1,178 h"  # the table's own four figures
    assert data_gaps.outage_rate_text(None) is None
    assert data_gaps.outage_rate_text(True) is None
    assert data_gaps.outage_rate_text(float("nan")) is None


@pytest.mark.parametrize(
    "tid, item, text",
    [
        ("eh_datacenter", "site_transformer_mttr", "1,178.5 h"),
        ("eh_microgrid", "hospital_feeder_mttr", "93.45 h"),
        ("eh_datacenter", "grid_import_mttr", "509.2 h"),
    ],
)
def test_a_repair_time_groups_its_thousands_in_the_to_check_list(tid, item, text):
    from services import flow_service

    row = _rows(tid)[item]
    [flow] = [
        i
        for i in flow_service._assumed_items({"ledger": [row]})
        if i["code"] == f"assumed_{item}"
    ]
    assert f"{row['label']}: {text} (assumed)" in flow["message"]
    assert flow["_value"] == str(row["value"])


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


def test_the_connection_drawn_alone_agrees_with_its_closed_form():
    # The import Link as the simulation draws it, with nothing behind it, on
    # the staged data centre's own weeks: 8,760 x u = 18.40 h/yr. A repair
    # (509 h) outlasts a modelled week, so 40,000 draws hold about 500 outages.
    import numpy as np

    from services.adequacy import mc
    from services.adequacy.copt import CoptUnit

    n = T.BUILDERS["eh_datacenter_staged"]()
    q, repair = n.links.loc["grid_import", ["outage_rate_value", "mttr_hours"]]
    hours, draws = len(n.snapshots), 40_000
    weights = n.snapshot_weightings["generators"].to_numpy(dtype=float)
    years = n.snapshots.get_level_values(0)
    ends = [(y, np.flatnonzero(years == y)) for y in years.unique()]
    inputs = mc.MCInputs(
        units=(CoptUnit("grid_import", 1.0, float(q), mttr_hours=float(repair)),),
        residual=np.full(hours, 0.5),
        weights=weights,
        periods=tuple((y, int(at[0]), int(at[-1]) + 1) for y, at in ends),
        nyears=weights.sum() / HOURS,
    )
    lole, _ = mc.simulate(inputs, draws=draws, seed=7)
    per_year = lole / inputs.nyears
    error = per_year.std(ddof=1) / draws**0.5
    assert error < 0.08 * per_year.mean()  # else the next line resolves nothing
    assert abs(per_year.mean() - HOURS * q) < 3.0 * error
    assert HOURS * q == pytest.approx(18.40, abs=5e-3)
