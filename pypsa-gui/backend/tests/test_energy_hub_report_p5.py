"""
P5 — ReferenceDesignReport enrichment (sizing, TEA, export, GET store).

Design: docs/superpowers/specs/2026-09-14-eh-reference-design.md §4
Plan: Phase 5 — assembler enrichment for MVP-A.
"""

from __future__ import annotations

import json
import queue
import threading
from pathlib import Path

import pandas as pd
import pypsa
import pytest

from models.energy_hub import (
    AvailabilityTarget,
    EHStudyPipeline,
    ReferenceDesignReport,
    SectionState,
    default_strong_grid_pack,
    empty_section_map,
)
from services.adequacy import eh_report as R
from services.adequacy import eh_study as S
from services.adequacy import slack
from services.adequacy.solve_basis import served_electricity_mwh
from services.solver_service import SolverConfig

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "eh_archetypes"


def _ens_network() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.snapshot_weightings.loc[:, :] = 3.0
    n.add("Carrier", "gas")
    n.add("Carrier", "wind")
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=100.0)
    n.add("Generator", "cheap", bus="b", carrier="gas", p_nom=60.0, marginal_cost=10.0)
    n.add(
        "Generator", "backup", bus="b", carrier="gas", p_nom=40.0, marginal_cost=200.0
    )
    n.add(
        "Generator",
        "wind1",
        bus="b",
        carrier="wind",
        p_nom=25.0,
        marginal_cost=0.0,
        p_max_pu=0.3,
    )
    return n


def test_sizing_summary_groups_p_nom_by_carrier():
    n = _ens_network()
    sizing = R.sizing_summary_from_network(n)
    assert sizing["by_carrier"]["gas"] == pytest.approx(100.0)
    assert sizing["by_carrier"]["wind"] == pytest.approx(25.0)
    assert sizing["total_p_nom_mw"] == pytest.approx(125.0)


def test_sizing_lists_each_asset_the_study_sized():
    """Walkthrough asset-investment 03: the sized new units by name, with
    their built size and allowed range; storage adds its energy. Fixed
    assets are not rows; the carrier totals are unchanged."""
    n = _ens_network()
    n.add("Carrier", "battery")
    n.add(
        "Generator",
        "diesel_new",
        bus="b",
        carrier="gas",
        p_nom=0.0,
        p_nom_extendable=True,
        p_nom_min=0.0,
        p_nom_max=12.0,
    )
    n.generators.loc["diesel_new", "p_nom_opt"] = 4.2
    n.add(
        "StorageUnit",
        "bess_new",
        bus="b",
        carrier="battery",
        p_nom_extendable=True,
        p_nom_max=15.0,
        max_hours=4.0,
    )
    n.storage_units.loc["bess_new", "p_nom_opt"] = 2.5
    n.add("Bus", "h2", carrier="H2")
    n.add(
        "Link",
        "ely",
        bus0="b",
        bus1="h2",
        p_nom_extendable=True,
        p_nom_max=float("inf"),
    )
    n.links.loc["ely", "p_nom_opt"] = 7.0
    n.add("Store", "tank", bus="h2", e_nom_extendable=True, e_nom_max=500.0)
    n.stores.loc["tank", "e_nom_opt"] = 30.0
    n._objective = 1.0  # solved (what an optimise sets)
    sizing = R.sizing_summary_from_network(n)
    assert sizing["assets"] == [
        {
            "component": "Generator",
            "name": "diesel_new",
            "carrier": "gas",
            "built_mw": pytest.approx(4.2),
            "min_mw": 0.0,
            "max_mw": 12.0,
            "unit": "MW",
        },
        {
            "component": "StorageUnit",
            "name": "bess_new",
            "carrier": "battery",
            "built_mw": pytest.approx(2.5),
            "min_mw": 0.0,
            "max_mw": 15.0,
            "max_hours": 4.0,
            "built_mwh": pytest.approx(10.0),
            "unit": "MW",
        },
        {
            "component": "Link",
            "name": "ely",
            "carrier": "",
            "built_mw": 7.0,
            "min_mw": 0.0,
            "max_mw": None,
            "basis": "bus0",
            "unit": "MW",
        },
        {
            "component": "Store",
            "name": "tank",
            "carrier": "",
            "built_mwh": 30.0,
            "min_mwh": 0.0,
            "max_mwh": 500.0,
            "unit": "MWh",
        },
    ]
    assert sizing["assets_solved"] is True
    # Not solved: no built size, never p_nom shown as built (GK A 30 A5).
    n._objective = None
    unsolved = R.sizing_summary_from_network(n)
    assert unsolved["assets_solved"] is False
    assert [a.get("built_mw", a.get("built_mwh")) for a in unsolved["assets"]] == [
        None
    ] * 4
    assert unsolved["assets"][1]["built_mwh"] is None
    assert sizing["by_carrier"]["gas"] == pytest.approx(104.2)


def test_sizing_without_extendable_assets_has_no_rows():
    assert R.sizing_summary_from_network(_ens_network())["assets"] == []


@pytest.mark.parametrize(
    "name,carrier",
    [
        ("__voll_b", "gas"),
        ("shed_b", "voll"),
        ("shed2_b", "load_shedding"),
        ("flex_b", "dsr"),
        ("flex2_b", "demand_response"),
    ],
)
def test_slack_generators_are_not_sized_assets(name, carrier):
    """GK A 30 A7 survivor: the VOLL / load-shedding / demand-response slack
    the solve adds is extendable but never a unit the study sized; a real
    generator beside it still is a row."""
    n = _ens_network()
    n.add(
        "Generator",
        name,
        bus="b",
        carrier=carrier,
        p_nom_extendable=True,
        marginal_cost=1e4,
    )
    n.add("Generator", "pv_new", bus="b", carrier="solar", p_nom_extendable=True)
    n._objective = 1.0
    assert [a["name"] for a in R.sizing_summary_from_network(n)["assets"]] == ["pv_new"]


@pytest.mark.parametrize("carrier", ["dsr", "demand_response"])
@pytest.mark.parametrize("component", ["StorageUnit", "Store"])
def test_dsr_modelled_as_storage_is_a_sized_asset(component, carrier):
    """GK A 30 2: only a slack GENERATOR is dropped. DSR modelled as a
    StorageUnit or a Store, with a slack carrier or a ``__voll`` name, is a
    unit the study sized and stays a row."""
    n = _ens_network()
    n.add("Carrier", carrier)
    if component == "StorageUnit":
        n.add(
            "StorageUnit",
            "__voll_flex",
            bus="b",
            carrier=carrier,
            p_nom_extendable=True,
            max_hours=2.0,
        )
        n.storage_units.loc["__voll_flex", "p_nom_opt"] = 3.0
    else:
        n.add("Store", "__voll_flex", bus="b", carrier=carrier, e_nom_extendable=True)
        n.stores.loc["__voll_flex", "e_nom_opt"] = 6.0
    n._objective = 1.0
    rows = R.sizing_summary_from_network(n)["assets"]
    assert [(a["component"], a["name"], a["carrier"]) for a in rows] == [
        (component, "__voll_flex", carrier)
    ]


def test_a_multi_period_asset_is_one_row_per_build():
    """GK A 30 3: on a multi-period network each asset has one ``*_opt``,
    so one row with that size; a later build is its own asset and row."""
    n = _ens_network()
    n.set_investment_periods([2030, 2040])
    assert n.has_investment_periods
    n.add(
        "Generator",
        "pv_2030",
        bus="b",
        carrier="solar",
        p_nom_extendable=True,
        build_year=2030,
        lifetime=30,
    )
    n.add(
        "Generator",
        "pv_2040",
        bus="b",
        carrier="solar",
        p_nom_extendable=True,
        build_year=2040,
        lifetime=30,
    )
    n.generators.loc[["pv_2030", "pv_2040"], "p_nom_opt"] = [5.0, 2.0]
    n._objective = 1.0
    rows = R.sizing_summary_from_network(n)["assets"]
    assert [(a["name"], a["built_mw"]) for a in rows] == [
        ("pv_2030", 5.0),
        ("pv_2040", 2.0),
    ]


def test_slack_generators_are_not_in_the_carrier_totals():
    """The shared slack set: a VOLL / DSR slack generator adds nothing to
    the carrier totals, by its name or its carrier."""
    n = _ens_network()
    n.add("Generator", "__voll_b", bus="b", carrier="gas", p_nom=999.0)
    n.add("Generator", "flex_b", bus="b", carrier="dsr", p_nom=999.0)
    sizing = R.sizing_summary_from_network(n)
    assert "dsr" not in sizing["by_carrier"]
    assert sizing["by_carrier"]["gas"] == pytest.approx(100.0)
    assert sizing["total_p_nom_mw"] == pytest.approx(125.0)


# asset-walk-followups 01 (GK A F1-F3): eh_report reads slack.py's own sets, so
# every current slack carrier and name prefix is dropped, plus the two aliases
# eh_report always had and the solve-time lost-production slack (`__lost_`).
_CARRIERS = ["load_shedding", "voll_slack", "demand_response", "dc_curtailment"]
_REAL = {"gas": 100.0, "solar": 0.0, "wind": 25.0}


def test_the_carrier_list_is_slack_pys_whole_set():
    assert set(_CARRIERS) == slack.SLACK_CARRIERS


def _with_slack(name: str, carrier: str) -> pypsa.Network:
    n = _ens_network()
    n.add(
        "Generator",
        name,
        bus="b",
        carrier=carrier,
        p_nom=999.0,
        p_nom_extendable=True,
        marginal_cost=1e4,
    )
    n.add("Generator", "pv_new", bus="b", carrier="solar", p_nom_extendable=True)
    n._objective = 1.0
    return n


@pytest.mark.parametrize("carrier", [*_CARRIERS, "voll", "dsr"])
def test_a_generator_on_a_slack_carrier_is_neither_a_total_nor_a_row(carrier):
    sizing = R.sizing_summary_from_network(_with_slack("unit_b", carrier))
    assert sizing["by_carrier"] == _REAL
    assert sizing["total_p_nom_mw"] == pytest.approx(125.0)
    assert [a["name"] for a in sizing["assets"]] == ["pv_new"]


@pytest.mark.parametrize(
    "name",
    ["__voll_l", "__vollb", "voll_slack_b", "__dsr_l", "__dccurt_cooling", "__lost_b"],
)
def test_a_slack_named_generator_on_a_real_carrier_is_neither_a_total_nor_a_row(name):
    sizing = R.sizing_summary_from_network(_with_slack(name, "gas"))
    assert sizing["by_carrier"] == _REAL
    assert sizing["total_p_nom_mw"] == pytest.approx(125.0)
    assert [a["name"] for a in sizing["assets"]] == ["pv_new"]


def test_an_extendable_lost_production_slack_is_no_row_but_stays_a_product_slack():
    """GK A F2: the `__lost_` slack is outside slack.py's sets; with a shortfall
    role and even when extendable it is never a sized asset nor a carrier total,
    and the product-slack list still reports it."""
    n = _with_slack("__lost_b", "NH3 shortfall")
    n.generators["process_role"] = ""
    n.generators.loc["__lost_b", "process_role"] = "shortfall"
    sizing = R.sizing_summary_from_network(n)
    assert sizing["by_carrier"] == _REAL
    assert [a["name"] for a in sizing["assets"]] == ["pv_new"]
    assert [s["name"] for s in sizing["product_slacks"]] == ["__lost_b"]


def test_a_sized_storage_with_no_duration_has_no_energy():
    """GK A 30 A7 survivor: a built storage unit whose max_hours is not a
    finite number has no MWh, rather than failing the summary."""
    n = _ens_network()
    n.add("StorageUnit", "bess_new", bus="b", p_nom_extendable=True, max_hours=4.0)
    n.storage_units.loc["bess_new", "p_nom_opt"] = 2.5
    n.storage_units.loc["bess_new", "max_hours"] = float("nan")
    n._objective = 1.0
    row = R.sizing_summary_from_network(n)["assets"][0]
    assert row["built_mw"] == pytest.approx(2.5)
    assert row["max_hours"] is None and row["built_mwh"] is None


def test_tea_lcoe_is_cost_over_served_energy():
    tea = R.compute_tea(cost_eur=9_720.0, served_energy_mwh=1_080.0)
    assert tea.lcoe_eur_per_mwh == pytest.approx(9_720.0 / 1_080.0)
    assert tea.lcoh_eur_per_kg is None


def test_served_energy_subtracts_ens_from_demand():
    n = _ens_network()
    # Demand = 100 MW × 4 h × weight 3 = 1200 MWh; 10 MW shed is 120 → served 1080.
    shed = pd.DataFrame({"l": 10.0}, index=n.snapshots)
    served, why = served_electricity_mwh(n, {"lost_load_t": shed})
    assert served == pytest.approx(1080.0) and why is None
    tea = R.compute_tea(cost_eur=61_200.0, served_energy_mwh=served)
    assert tea.lcoe_eur_per_mwh == pytest.approx(61_200.0 / 1080.0)


def test_tea_lcoe_none_when_energy_missing():
    tea = R.compute_tea(cost_eur=100.0, served_energy_mwh=0.0)
    assert tea.lcoe_eur_per_mwh is None
    assert tea.notes


def test_export_shape_is_stable_golden_keys():
    sections = empty_section_map(default="skipped")
    sections["target"] = SectionState(status="ok", payload={"binding": "system_cap"})
    sections["cost"] = SectionState(
        status="ok",
        payload={"total_system_cost_eur": 1.0, "period_basis": "single_period"},
    )
    sections["frontier"] = SectionState(status="not_established", note="not run")
    report = ReferenceDesignReport(
        archetype="strong_grid",
        pack_hash="deadbeef",
        assumptions_hash="cafebabe",
        ens_cap_permyriad=1000.0,
        cost_at_target_eur=1.0,
        period_basis="single_period",
        sections=sections,
        pipeline=EHStudyPipeline(),
    )
    exported = R.export_reference_design(report)
    expected_keys = json.loads((FIXTURES / "mvp_a_export_keys.json").read_text())[
        "keys"
    ]
    assert list(exported.keys()) == expected_keys
    again = json.loads(json.dumps(exported))
    assert list(again.keys()) == expected_keys


@pytest.mark.live_solve
def test_mvp_a_study_fills_sizing_and_tea():
    from services.pypsa_service import PyPSAService

    n = _ens_network()
    pack = default_strong_grid_pack().model_copy(
        update={
            "availability": AvailabilityTarget(ens_cap_permyriad=1000.0),
        }
    )
    PyPSAService.set_network(n)
    report = S.run_eh_study(
        n,
        pack,
        SolverConfig(voll=150.0, ens_cap_permyriad=1000.0),
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        stages=("apply_pack", "ens_solve", "assemble"),
    )
    assert report.completeness["cost"] == "ok"
    assert report.completeness["sizing"] == "ok"
    assert report.sections["sizing"].payload["total_p_nom_mw"] > 0
    assert report.completeness["tea"] == "ok"
    assert report.tea is not None
    assert report.tea.lcoe_eur_per_mwh is not None
    # LCOE must use served energy (demand − ENS), not gross demand.
    cost = float(report.cost_at_target_eur)
    # Demand 100×4×3=1200; ENS at 1000‱ of 1200 = 120; served = 1080.
    assert report.tea.lcoe_eur_per_mwh == pytest.approx(cost / 1080.0, rel=1e-3)
    assert report.completeness["frontier"] in ("skipped", "not_established")
    assert report.completeness["redundancy"] in ("skipped", "not_established")
    assert report.completeness["dtc"] in ("skipped", "not_established")


def test_store_and_load_last_eh_report():
    sections = empty_section_map(default="skipped")
    sections["cost"] = SectionState(status="ok", payload={"total_system_cost_eur": 2.0})
    report = ReferenceDesignReport(
        archetype="strong_grid",
        pack_hash="a",
        assumptions_hash="b",
        cost_at_target_eur=2.0,
        sections=sections,
    )
    store: dict = {}
    R.store_eh_report(store, report)
    loaded = R.load_eh_report(store)
    assert loaded is not None
    assert loaded.cost_at_target_eur == 2.0
    assert R.load_eh_report({}) is None


def test_get_eh_reference_design_payload_204_when_missing():
    body, status = R.eh_reference_design_http_payload({})
    assert status == 204
    assert body is None


def test_export_falls_back_to_the_study_record_after_a_later_solve():
    """TE2E-16: the stored report is cleared by a later solve; the study
    record's copy still exports, flagged stale. Not while it runs."""
    report = ReferenceDesignReport(
        archetype="strong_grid", pack_hash="a", assumptions_hash="b"
    )
    rec = {
        "status": "done",
        "edited_since_study": False,
        "report": report.model_dump(mode="json", by_alias=True),
    }
    body, status = R.eh_reference_design_http_payload({}, rec)
    assert status == 200
    assert body["stale"] is True and body["edited_since_study"] is False
    stored, _ = R.eh_reference_design_http_payload(
        {R.EH_REPORT_STORE_KEY: report.model_dump(mode="json")}, rec
    )
    assert stored["stale"] is False
    keys = {"stale", "edited_since_study"}
    assert {k: v for k, v in body.items() if k not in keys} == {
        k: v for k, v in stored.items() if k not in keys
    }
    # No record given: the plain export shape, no flags.
    plain, _ = R.eh_reference_design_http_payload(
        {R.EH_REPORT_STORE_KEY: report.model_dump(mode="json")}
    )
    assert keys.isdisjoint(plain)
    assert (
        R.eh_reference_design_http_payload({}, {**rec, "status": "running"})[1] == 204
    )
    assert R.eh_reference_design_http_payload({}, {"status": "done"})[1] == 204


def test_one_record_rule_for_export_and_review():
    """Every non-running status that holds a report exports and reviews."""
    rep = {"archetype": "strong_grid"}
    for status in ("done", "failed", "aborted", "partial"):
        assert R.record_report({"status": status, "report": rep}) is rep
    assert R.record_report({"status": "running", "report": rep}) is None
    assert R.record_report({"status": "done", "report": None}) is None
    assert R.record_report(None) is None


def _fmea_report(rows, class_a_rows):
    sections = empty_section_map(default="skipped")
    sections["fmea_top"] = SectionState(
        status="ok",
        payload={
            "rows": rows,
            "class_a": {
                "status": "ok",
                "rows": class_a_rows,
                "copt_fidelity_note": "netted: wind",
            },
        },
    )
    store: dict = {}
    R.store_eh_report(
        store,
        ReferenceDesignReport(
            archetype="strong_grid",
            pack_hash="a",
            assumptions_hash="b",
            sections=sections,
        ),
    )
    body, status = R.eh_reference_design_http_payload(store)
    assert status == 200
    return body["sections"]["fmea_top"]["payload"]


def test_a_saved_fmea_top_from_before_lc30_is_not_served_as_per_year():
    """LC-30: rows saved without `criticality_basis` hold the horizon's
    ΔEUE × VoLL. The route marks every such row, sets the caveat, and puts
    it first in the class-A note the panel shows beside the table."""
    payload = _fmea_report(
        [{"mode_id": "link:L1:forced_outage", "criticality_eur_per_year": 5.0}],
        [{"mode_id": "generator:g:forced_outage", "criticality_eur_per_year": 9.0}],
    )
    assert [r["criticality_basis"] for r in payload["rows"]] == ["per_horizon_legacy"]
    assert [r["criticality_basis"] for r in payload["class_a"]["rows"]] == [
        "per_horizon_legacy"
    ]
    assert payload["criticality_caveat"] == R.LEGACY_CRITICALITY_NOTE
    assert payload["class_a"]["copt_fidelity_note"] == (
        R.LEGACY_CRITICALITY_NOTE + "; netted: wind"
    )
    # the numbers are kept as stored; only their basis is stated
    assert payload["rows"][0]["criticality_eur_per_year"] == 5.0


def test_a_saved_class_c_row_is_not_legacy():
    """Class C was per event before LC-30 and still is: an old C row is left
    alone, and a payload of only C rows carries no caveat."""
    c_row = {
        "mode_id": "cold_snap",
        "failure_class": "C",
        "criticality_eur_per_year": 7.0,
    }
    payload = _fmea_report([c_row], [])
    assert payload["rows"] == [c_row] and "criticality_caveat" not in payload


def test_the_review_marks_a_legacy_report_read_from_the_study_record(monkeypatch):
    """`review_latest` falls back to the study record's copy when the store
    was cleared; that copy is marked the same way as the route's."""
    from services.adequacy.eh_review import review_latest

    sections = empty_section_map(default="skipped")
    sections["fmea_top"] = SectionState(
        status="ok",
        payload={
            "rows": [
                {
                    "mode_id": "link:L1:forced_outage",
                    "name": "L1",
                    "criticality_eur_per_year": 5.0,
                }
            ]
        },
    )
    report = ReferenceDesignReport(
        archetype="strong_grid", pack_hash="a", assumptions_hash="b", sections=sections
    )
    seen = {}
    real = R.mark_legacy_report

    def spy(body):
        seen["out"] = real(body)
        return seen["out"]

    monkeypatch.setattr(R, "mark_legacy_report", spy)
    out = review_latest(
        {}, {"status": "done", "report": R.export_reference_design(report)}
    )
    assert out["stale"] is True
    rows = seen["out"]["sections"]["fmea_top"]["payload"]["rows"]
    assert [r["criticality_basis"] for r in rows] == ["per_horizon_legacy"]


def test_a_current_fmea_top_is_served_unchanged():
    rows = [
        {
            "mode_id": "link:L1:forced_outage",
            "criticality_eur_per_year": 5.0,
            "criticality_basis": "annualised",
            "horizon_years": 0.5,
        }
    ]
    a_rows = [
        {
            "mode_id": "generator:g:forced_outage",
            "criticality_eur_per_year": 9.0,
            "criticality_basis": "annualised",
            "horizon_years": 0.5,
        }
    ]
    payload = _fmea_report(rows, a_rows)
    assert payload["rows"] == rows and payload["class_a"]["rows"] == a_rows
    assert "criticality_caveat" not in payload
    assert payload["class_a"]["copt_fidelity_note"] == "netted: wind"


def test_get_eh_reference_design_payload_200_when_present():
    sections = empty_section_map(default="skipped")
    sections["cost"] = SectionState(status="ok", payload={"x": 1})
    report = ReferenceDesignReport(
        archetype="strong_grid",
        pack_hash="a",
        assumptions_hash="b",
        sections=sections,
    )
    store: dict = {}
    R.store_eh_report(store, report)
    body, status = R.eh_reference_design_http_payload(store)
    assert status == 200
    assert body["archetype"] == "strong_grid"
    assert list(body.keys()) == list(R.EXPORT_KEYS)
