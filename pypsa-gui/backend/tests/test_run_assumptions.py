# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Template-e2e 08 (DECISION-GAPS-1): every run input the study falls back on
is an "assumed" row — before the run (readiness), in the run record and in
the report. One function, ``run_assumptions``, makes the rows."""

from __future__ import annotations

import json
import re
import pathlib
import sys

import numpy as np
import pypsa
import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "project_templates"))
import eh_templates as T  # noqa: E402
from tests._year_base import build_for_solve  # noqa: E402

from services.adequacy.assumed_ranges import SOURCE as RANGE_SOURCE  # noqa: E402
from services.adequacy.run_assumptions import (  # noqa: E402
    fuel_supply_rows,
    run_assumptions,
)


def _net() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(range(3))
    n.add("Bus", "ac", carrier="AC")
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "gt", bus="ac", carrier="gas", p_nom=10)
    n.add("Generator", "pv", bus="ac", carrier="solar", p_nom=10)
    n.add("StorageUnit", "bess", bus="ac", carrier="battery", p_nom=5)
    return n


def _keys(rows):
    return {r["key"] for r in rows}


def _row(rows, key):
    (row,) = [r for r in rows if r["key"] == key]
    return row


ROW_KEYS = {
    "key",
    "label",
    "value",
    "shown",
    "source",
    "reason",
    "section",
    "card",
    "component",
    "entity",
    "field",
}


def test_unset_goal_fields_are_assumed_engine_defaults():
    rows = run_assumptions(None, {}, None)
    draws = _row(rows, "mc_draws")
    assert set(draws) == ROW_KEYS
    assert (draws["value"], draws["source"], draws["field"]) == (
        500,
        "default",
        "mc_draws",
    )
    assert draws["section"] == "scenarios" and draws["card"] == "reliability"
    assert "500" in draws["shown"]
    site = _row(rows, "site_archetype")
    assert (site["value"], site["source"]) == ("strong_grid", "default")
    # Plain words, never the raw id (checklist §6.9).
    assert "strong_grid" not in site["shown"] and "Strong grid" in site["shown"]


def test_a_template_recommendation_is_assumed_and_says_so():
    site = _row(
        run_assumptions(None, {}, {"recommended_archetype": "off_grid"}),
        "site_archetype",
    )
    assert (site["value"], site["source"]) == ("off_grid", "template")
    assert "template" in site["reason"]


def test_stored_goal_fields_are_not_assumed():
    rows = run_assumptions(
        None, {"mc_draws": 2000, "site_archetype": "weak_flexible"}, None
    )
    assert not _keys(rows) & {"mc_draws", "site_archetype"}


def test_carrier_default_outage_rates_are_one_row_per_carrier():
    rows = run_assumptions(_net(), {}, None)
    gas = _row(rows, "outage_rate:Generator:gas")
    assert gas["source"] == "carrier_default"
    assert (gas["component"], gas["entity"], gas["field"]) == (
        "Generator",
        "gt",
        "outage_rate_value",
    )
    assert gas["section"] == "assets"
    assert gas["shown"] == "5 % forced outage rate on demand, repair 50 h"
    assert _row(rows, "outage_rate:StorageUnit:battery")["entity"] == "bess"


def test_an_asset_rate_is_not_assumed_but_a_missing_repair_time_is():
    n = _net()
    n.generators.loc["gt", "outage_rate_value"] = 0.02
    rows = run_assumptions(n, {}, None)
    assert "outage_rate:Generator:gas" not in _keys(rows)
    mttr = _row(rows, "mttr:Generator:gas")
    assert (mttr["field"], mttr["value"], mttr["source"]) == (
        "mttr_hours",
        50.0,
        "carrier_default",
    )
    n.generators.loc["gt", "mttr_hours"] = 12.0
    assert "mttr:Generator:gas" not in _keys(run_assumptions(n, {}, None))


def test_a_typed_rate_alone_on_a_machine_with_two_cases_names_the_repair_time_used():
    """The data centre's transformer: 3,311 h in the bad case (one failure in 35.3 years). Without them its diagram
    and its simulation refused the plan."""
    from services.adequacy import rbd

    n = T.BUILDERS["eh_datacenter"]()
    key = "mttr:Link:range:site_transformer"
    assert key not in _keys(run_assumptions(n, {}, None))
    n.links.loc["site_transformer", "outage_rate_value"] = 0.005
    row = _row(run_assumptions(n, {}, None), key)
    assert (row["value"], row["shown"], row["source"]) == (3311.0, "3311 h", RANGE_SOURCE)  # fmt: skip
    found = {c.name: c for c in rbd.components(rbd.template_rbd(n).root)}
    assert found["site_transformer"].mttr_hours == 3311.0
    n.links.loc["site_transformer", "mttr_hours"] = 72.0
    assert key not in _keys(run_assumptions(n, {}, None))


def test_the_repair_time_used_names_the_good_case_where_there_is_no_bad_one():
    """The two cases are entered on the transformer itself; then the bad one is taken away."""
    n = T.BUILDERS["eh_datacenter"]()
    n.links.loc["site_transformer", "outage_rate_value"] = 0.005
    key = "mttr:Link:range:site_transformer"
    both = _row(run_assumptions(n, {}, None), key)["reason"]
    assert "the hours of the bad case are used" in both
    bad = ["failures_per_year_bad", "repair_hours_bad"]
    n.links.loc["site_transformer", bad] = np.nan
    row = _row(run_assumptions(n, {}, None), key)
    assert row["value"] == n.links.at["site_transformer", "repair_hours_good"]
    assert "no bad case, so the hours of the good case are used" in row["reason"]


def test_a_library_rate_beside_the_assets_own_repair_time_names_the_rate_alone():
    n = _net()
    n.generators.loc["gt", "mttr_hours"] = 500.0
    rows = run_assumptions(n, {}, None)
    assert "outage_rate:Generator:gas" not in _keys(rows)
    row = _row(rows, "outage_rate:Generator:gas:own_repair_time")
    assert row["shown"] == "5 % forced outage rate on demand"
    assert row["reason"].endswith(". The repair time is the asset's own")
    # An empty basis is none.
    n.generators["outage_rate_basis"] = ""
    assert run_assumptions(n, {}, None) == rows
    # A basis on its own changes the reason, never the rows a stored study is
    # compared by (``provenance_graph.eh_study``).
    n.generators.loc["gt", "outage_rate_basis"] = "FOR"
    with_basis = run_assumptions(n, {}, None)
    assert [(r["key"], r["value"]) for r in with_basis] == [
        (r["key"], r["value"]) for r in rows
    ]
    row = _row(with_basis, "outage_rate:Generator:gas:own_repair_time")
    assert row["reason"].endswith(
        ". The repair time is the asset's own. The rate basis entered on “gt” is not used, "
        "because it has no outage rate of its own. To use it, enter a rate too"
    )


def test_the_assets_whose_basis_is_not_used_are_named_up_to_five():
    n = _net()
    for i in range(6):
        n.add(
            "Generator",
            f"b{i}",
            bus=n.generators.at["gt", "bus"],
            carrier="gas",
            p_nom=1.0,
        )
    n.generators.loc[[f"b{i}" for i in range(6)], "outage_rate_basis"] = "FOR"
    row = _row(run_assumptions(n, {}, None), "outage_rate:Generator:gas")
    assert row["reason"].endswith(
        ". The rate basis entered on “b0”, “b1”, “b2”, “b3”, “b4” and 1 more is not used, "
        "because they have no outage rate of their own. To use it, enter a rate too"
    )


def test_an_asset_rate_without_a_basis_is_assumed_forced_outage():
    n = _net()
    n.generators.loc["gt", "outage_rate_value"] = 0.02
    basis = _row(run_assumptions(n, {}, None), "outage_basis:Generator")
    assert (basis["value"], basis["entity"], basis["field"], basis["source"]) == (
        "FOR",
        "gt",
        "outage_rate_basis",
        "default",
    )
    assert basis["label"] == "Outage rate basis of generating units (gt)"
    assert basis["shown"] == "forced outage rate"
    n.generators.loc["gt", "outage_rate_basis"] = "EFOR"
    assert "outage_basis:Generator" not in _keys(run_assumptions(n, {}, None))


def test_a_carrier_rate_zeroed_by_the_availability_flag_is_not_assumed():
    from services.adequacy.occurrence import FLAG_COL

    n = _net()
    n.generators.loc["gt", "p_max_pu"] = 0.9
    n.generators.loc["gt", FLAG_COL] = True
    assert "outage_rate:Generator:gas" not in _keys(run_assumptions(n, {}, None))
    # The flag on a unit with availability 1 is ignored, so the rate applies.
    n.generators.loc["gt", "p_max_pu"] = 1.0
    assert "outage_rate:Generator:gas" in _keys(run_assumptions(n, {}, None))


def test_a_unit_whose_rate_the_availability_flag_zeroes_assumes_nothing():
    """GK B: with the flag on, neither the zeroed carrier default nor a
    repair-time or basis row is listed for that unit."""
    from services.adequacy.occurrence import FLAG_COL

    n = _net()
    n.add("Generator", "gt2", bus="ac", carrier="gas", p_nom=10)
    n.generators.loc[["gt", "gt2"], "p_max_pu"] = 0.9
    n.generators.loc[["gt", "gt2"], FLAG_COL] = True
    n.generators.loc["gt2", "outage_rate_value"] = 0.05
    keys = _keys(run_assumptions(n, {}, None))
    assert not {k for k in keys if k.endswith(":Generator:gas")}, keys
    assert "outage_basis:Generator" not in keys
    # Off again, the unit with its own rate gets the repair-time and basis rows.
    n.generators.loc[["gt", "gt2"], FLAG_COL] = False
    rows = run_assumptions(n, {}, None)
    assert _row(rows, "mttr:Generator:gas")["entity"] == "gt2"
    assert _row(rows, "outage_basis:Generator")["entity"] == "gt2"
    assert _row(rows, "outage_rate:Generator:gas")["entity"] == "gt"


def test_a_split_storages_outage_default_is_assumed_from_its_store():
    """The Monte Carlo takes a split storage's outage rate from its Store."""
    from services.solver.split_storage import add_split_storage

    n = _net()
    n.remove("StorageUnit", "bess")
    add_split_storage(n, "bat", "ac", "energy_bess", p_nom=2, carrier="battery")
    row = _row(run_assumptions(n, {}, None), "outage_rate:Store:battery")
    assert (row["component"], row["entity"], row["source"]) == (
        "Store",
        "bat",
        "carrier_default",
    )
    # UX: the same words as a StorageUnit's row, the store in the user's name.
    assert row["label"] == "Outage rate of battery storage units (bat)"
    assert row["shown"].startswith("2 % forced outage rate")
    assert not re.search(
        r"\b(FOR|EFORd|MTTR)\b|≈|_", row["label"] + row["shown"] + row["reason"]
    )
    # A plain Store is not a split storage, and the run reads no outage from it.
    n.add("Store", "tank", bus="h2", carrier="battery", e_nom=5)
    assert (
        _row(run_assumptions(n, {}, None), "outage_rate:Store:battery")["entity"]
        == "bat"
    )


def test_the_recorder_reads_the_studys_private_copy():
    """GK B: the run's assumptions come from the study's own copy, so an edit
    to the shared network after the copy does not reach the record."""
    import threading

    from services.adequacy.eh_study import run_eh_study
    from services.adequacy.eh_study_runner import _PACK_FACTORY

    n = _net()
    seen = []

    def read(copy):
        seen.append(copy)
        # An edit lands on the shared network once the copy is made.
        n.add("Generator", "late", bus="ac", carrier="coal", p_nom=1)

    stop = threading.Event()
    stop.set()  # abort at the first stage boundary: only the copy matters here
    try:
        run_eh_study(
            n,
            _PACK_FACTORY["strong_grid"](),
            None,
            lock=threading.RLock(),
            stop_event=stop,
            stages=["apply_pack", "ens_solve"],
            on_private_copy=read,
        )
    except Exception as exc:  # noqa: BLE001 - only the copy hand-off is under test
        assert seen, exc
    assert len(seen) == 1 and seen[0] is not n
    assert "late" in n.generators.index
    assert "outage_rate:Generator:coal" not in _keys(run_assumptions(seen[0], {}, None))


def test_a_link_without_an_efficiency_is_assumed_lossless():
    n = _net()
    n.add("Link", "ely", bus0="ac", bus1="h2", p_nom=5, efficiency=0.7)
    n.add("Link", "blank", bus0="ac", bus1="h2", p_nom=5)
    n.links.loc["blank", "efficiency"] = np.nan
    rows = run_assumptions(n, {}, None)
    eff = _row(rows, "efficiency:blank")
    assert (eff["value"], eff["component"], eff["entity"], eff["field"]) == (
        1.0,
        "Link",
        "blank",
        "efficiency",
    )
    assert "efficiency:ely" not in _keys(rows)


def test_rows_are_json_serialisable():
    json.dumps(run_assumptions(_net(), {}, None))


STUDY_IDS = sorted(
    t for t in T.BUILDERS if not T.TEMPLATE_META.get(t, {}).get("generation_only")
)


@pytest.mark.parametrize("tid", STUDY_IDS)
def test_every_template_names_what_its_run_assumes(tid):
    """E2E-TEMPLATES-1: each template's study, with the goal fields unset and
    its machines on assumed failure data, lists those assumptions."""
    n = build_for_solve(T, tid)
    template = json.loads(
        (BACKEND / "project_templates" / tid / "eh_template.json").read_text()
    )
    rows = run_assumptions(n, {}, template)
    assert "mc_draws" in _keys(rows)
    assert "site_archetype" in _keys(rows)
    assert any(r["source"] == RANGE_SOURCE for r in rows), tid
    # UX: visible words only. No basis code, row key or source id is shown.
    import re

    for r in rows:
        for text in (r["label"], r["shown"], r["reason"]):
            assert not re.search(r"\b(FOR|EFORd|MTTR)\b|≈", text), (tid, text)
            # Unit names are the user's own and are shown as typed.
            words = text
            for unit in sorted(filter(None, r["entity"].split(", ")), key=len)[::-1]:
                words = words.replace(unit, "")
            assert r["key"] not in words and "_" not in words, (tid, text)


# ── Before the run: readiness raises each row where its value is set ────────


def _run_default_items(body):
    return [
        i for s in body["sections"] for i in s["items"] if i["source"] == "run_defaults"
    ]


@pytest.mark.parametrize("tid", STUDY_IDS)
def test_readiness_shows_each_assumed_run_input_before_the_run(
    tid, client, tmp_projects_dir
):
    from services import flow_sections as F

    r = client.post(f"/api/projects/from_template/{tid}", params={"name": "assumed"})
    assert r.status_code == 200, r.text
    name = r.json().get("name", "assumed")
    items = _run_default_items(client.get(f"/api/projects/{name}/flow").json())
    codes = {i["code"] for i in items}
    assert "assumed_run_mc_draws" in codes, tid
    assert any(c.startswith("assumed_run_outage_range:") for c in codes), tid
    for i in items:
        # The Assumptions card's rule (AssumptionsCard.tsx) picks them up.
        assert i["severity"] == "warning" and i["code"].startswith("assumed_")
        assert "(assumed" in i["message"]
        assert i["target"]["section"] in F.INPUT_SECTIONS
        assert i["card"] == "reliability"


def test_a_stored_run_input_retires_its_row(client, tmp_projects_dir):
    r = client.post(
        "/api/projects/from_template/eh_microgrid", params={"name": "stored"}
    )
    name = r.json().get("name", "stored")
    cfg = client.get("/api/simulation/solver_config").json()
    assert (
        client.put(
            "/api/simulation/solver_config", json={**cfg, "mc_draws": 1000}
        ).status_code
        == 200
    )
    codes = {
        i["code"]
        for i in _run_default_items(client.get(f"/api/projects/{name}/flow").json())
    }
    assert "assumed_run_mc_draws" not in codes
    assert any(c.startswith("assumed_run_outage_range:") for c in codes)


# ── VOLL: the API / assistant path refuses as the Run button does (06) ──────


def _voll(client, value):
    cfg = client.get("/api/simulation/solver_config").json()
    assert (
        client.put(
            "/api/simulation/solver_config", json={**cfg, "voll": value}
        ).status_code
        == 200
    )


@pytest.mark.parametrize("tid", STUDY_IDS)
def test_the_study_start_refuses_without_a_voll(client, tmp_projects_dir, tid):
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": "novoll"})
    assert r.status_code == 200, r.text
    _voll(client, 0.0)
    r = client.post("/api/results/eh_study", json={"archetype": "strong_grid"})
    assert r.status_code == 422, r.text
    # Typed for the assistant, as the frontier's VOLL refusal is.
    assert r.json()["detail"]["error_kind"] == "unsupported_scope"
    assert "VOLL" in r.json()["detail"]["message"]


def test_readiness_blocks_run_on_a_missing_voll_once(client, tmp_projects_dir):
    r = client.post(
        "/api/projects/from_template/eh_microgrid", params={"name": "novoll"}
    )
    name = r.json().get("name", "novoll")
    _voll(client, 0.0)
    body = client.get(f"/api/projects/{name}/flow").json()
    assert body["run_ready"] is False
    voll = [
        i
        for s in body["sections"]
        for i in s["items"]
        if i["target"]["field"] == "voll" or "VOLL" in i["message"]
    ]
    assert len(voll) == 1, [i["message"] for i in voll]
    assert voll[0]["blocking"] and voll[0]["target"]["section"] == "scenarios"
    assert voll[0]["target"]["field"] == "voll"
    # Opens with the panel's label (UX: a refusal names the field as shown).
    assert voll[0]["message"].startswith("Value of Lost Load (VOLL): ")


def test_the_voll_refusal_names_the_solver_settings_label():
    """The refusal's field words are the Solver settings panel's own label, so
    the two cannot drift apart."""
    from services.adequacy.eh_study_runner import VOLL_FIELD_LABEL, VOLL_REFUSAL

    panel = (BACKEND.parent / "frontend/src/pages/SolverSettings.tsx").read_text()
    assert f'label="{VOLL_FIELD_LABEL}"' in panel
    assert VOLL_REFUSAL.startswith(f"{VOLL_FIELD_LABEL}: ")


# ── The run record carries what the run assumed ──────────────────────────────


def test_a_request_value_that_differs_retires_the_goal_row():
    from services.adequacy.run_assumptions import study_assumptions

    rows = run_assumptions(None, {}, {"recommended_archetype": "off_grid"})
    chosen = study_assumptions(
        rows,
        {"site_archetype": "override", "mc_draws": "override"},
        {"site_archetype": "weak_flexible", "mc_draws": 500},
    )
    # The site type the request chose is the user's; draws equal to the
    # default the request copied are still the default.
    assert {r["key"] for r in chosen} == {"mc_draws"}
    kept = study_assumptions(
        rows,
        {"site_archetype": "override", "mc_draws": "default"},
        {"site_archetype": "off_grid", "mc_draws": None},
    )
    assert {r["key"] for r in kept} == {"mc_draws", "site_archetype"}


GOAL_KEYS = {"mc_draws", "site_archetype"}


@pytest.mark.parametrize("tid", STUDY_IDS)
def test_the_study_record_carries_its_assumptions(client, tmp_projects_dir, tid):
    """E2E-TEMPLATES-1: each template's study, run with its inputs missing,
    records every assumed run input its network has (outage, basis, efficiency)."""
    # The whole template, as the project holds it: one row per machine, also of the later years.
    n = T.BUILDERS[tid]()
    fuel = _keys(fuel_supply_rows(n))
    expected = (_keys(run_assumptions(n, {}, None)) | fuel) - GOAL_KEYS
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": "record"})
    assert r.status_code == 200, r.text
    try:
        r = client.post(
            "/api/results/eh_study", json={"stages": ["apply_pack", "ens_solve"]}
        )
        assert r.status_code == 200, r.text
        rec = _poll_until(
            client, lambda rec: "assumptions" in rec or rec.get("status") != "running"
        )
        # Read from the study's private copy, as it is made (run_eh_study's
        # on_private_copy), so present before the first stage ends.
        keys = {a["key"] for a in rec["assumptions"]}
        assert "mc_draws" in keys
        assert expected, tid
        assert keys - GOAL_KEYS == expected, tid
    finally:
        client.post("/api/results/eh_study/abort")
        _poll_done(client)


def _poll_until(client, done, timeout=120.0) -> dict:
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        rec = client.get("/api/results/eh_study").json()
        if done(rec):
            return rec
        time.sleep(0.1)
    raise AssertionError("the study record never carried its assumptions")


def _site(*carriers, **over) -> pypsa.Network:
    n = pypsa.Network()
    n.add("Bus", "ac", carrier="AC")
    for i, carrier in enumerate(carriers):
        n.add("Generator", f"g{i}", bus="ac", carrier=carrier, **{"p_nom": 5.0, **over})
    return n


def test_a_site_with_diesels_names_the_store_the_study_does_not_count():
    (row,) = fuel_supply_rows(_site("diesel", "solar", "Diesel"))
    assert set(row) == ROW_KEYS
    assert (row["key"], row["source"]) == ("fuel_storage_onsite", "not_modelled")
    assert (row["label"], row["shown"]) == (
        "Shared fuel store of “g0” and “g2”",
        "not counted",
    )
    assert row["reason"] == (
        "A failure of the fuel store on site would stop all these units at once. "
        "The reliability diagram counts it, with 0.05 failures a year of 24 h "
        "each (assumed). This study does not, so its shortfall can be too low."
    )
    # Nothing to set, so no "Edit" on the page.
    assert not any(row[k] for k in ("section", "component", "entity", "field"))


def test_a_site_on_a_gas_line_names_the_line_and_no_store():
    (row,) = fuel_supply_rows(_site("gas"))
    assert row["label"] == "Shared gas supply line of “g0”"
    # 0.0064 + 1/32 failures a year; 0.0064 of 176.1 min and 1/32 of 128 min (4 min a year).
    assert row["reason"] == (
        "A failure of the gas supply line would stop this unit. The reliability "
        "diagram counts it, with 0.0377 failures a year of 2.27 h each (assumed). This "
        "study does not, so its shortfall can be too low."
    )
    both = fuel_supply_rows(_site("gas", "diesel"))
    assert [r["key"] for r in both] == ["fuel_storage_onsite", "gas_supply_line"]


@pytest.mark.parametrize(
    "n",
    [
        _site(),
        _site("solar", "wind", "hydro"),
        _site("diesel", p_nom=0.0),
        _site("gas", active=False),
    ],
)
def test_a_site_without_fuelled_units_names_neither(n):
    assert fuel_supply_rows(n) == []


def test_a_unit_to_size_counts_and_an_unserved_load_unit_does_not():
    n = _site("diesel", p_nom=0.0, p_nom_extendable=True)
    n.add("Generator", "__voll_l", bus="ac", carrier="diesel", p_nom=1e6)
    assert [r["label"] for r in fuel_supply_rows(n)] == ["Shared fuel store of “g0”"]


def test_only_five_units_are_named():
    label = lambda k: fuel_supply_rows(_site(*["gas"] * k))[0]["label"]  # noqa: E731
    assert label(5).endswith("of “g0”, “g1”, “g2”, “g3” and “g4”")
    assert label(7).endswith("of “g0”, “g1”, “g2”, “g3”, “g4” and 2 more")


@pytest.mark.parametrize("on_site", [True, False])
def test_a_plant_on_the_grid_side_does_not_share_the_sites_line(on_site):
    n = _site(*["gas"] * on_site)
    n.add("Bus", "town", carrier="AC")
    n.add("Generator", "grid_supply", bus="town", carrier="grid", p_nom=1e3)
    n.add("Generator", "town_plant", bus="town", carrier="gas", p_nom=300.0)
    n.add("Load", "site", bus="ac", p_set=3.0)
    n.add(
        "Link", "grid_import", bus0="town", bus1="ac", p_nom=10.0, carrier="grid_import"
    )
    n.links["eh_role"] = "grid_import"
    labels = [r["label"] for r in fuel_supply_rows(n)]
    assert labels == ["Shared gas supply line of “g0”"] * on_site


def test_a_gas_plant_beside_a_templates_grid_is_not_on_the_sites_line():
    n = build_for_solve(T, "eh_datacenter")
    before = fuel_supply_rows(n)
    n.add(
        "Generator",
        "town_plant",
        bus=n.generators.at["grid_supply", "bus"],
        carrier="gas",
        p_nom=300.0,
    )
    assert before and fuel_supply_rows(n) == before


def test_readiness_does_not_ask_for_the_fuel_store():
    assert not {"fuel_storage_onsite", "gas_supply_line"} & _keys(
        run_assumptions(_site("diesel", "gas"), {}, None)
    )


def test_the_report_names_the_fuel_store():
    from services.reports import chapters as C

    payload = C.template_ledger_payload(
        {"ledger": []}, {"recorded": True, "rows": fuel_supply_rows(_site("diesel"))}
    )
    (row,) = C.template_ledger_table(payload, "/x").rows
    assert row[:2] == ["Shared fuel store of “g0”", "not counted"]


def test_a_recorder_failure_leaves_the_record_saying_not_recorded():
    from types import SimpleNamespace

    from services.adequacy.eh_study_runner import _assumptions_recorder

    record: dict = {}
    body = SimpleNamespace(archetype="strong_grid", mc=None)

    class Torn:  # a network that cannot be read
        def __getattr__(self, name):
            raise RuntimeError(name)

    _assumptions_recorder(record, {}, body, {})(Torn())
    assert "assumptions" not in record
    _assumptions_recorder(record, {}, body, {})(_net())
    assert record["assumptions"]


def _poll_done(client, timeout=120.0):
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get("/api/results/eh_study")
        if r.status_code != 200 or r.json().get("status") != "running":
            return
        time.sleep(0.2)


# ── The report prints them beside the template's own assumptions ────────────


def test_the_report_lists_what_the_run_assumed():
    from services.reports import chapters as C
    from services.reports.evidence import collect_evidence

    rows = run_assumptions(_net(), {}, None)
    meta = {"ledger": [{"item": "pue", "value": 1.3, "source": "assumed"}]}
    ev = collect_evidence(
        study_report=None,
        eh_report=None,
        worksheet=None,
        template_ledger=meta,
        run_assumptions={"recorded": True, "rows": rows},
    )
    payload = ev.sections[C.TEMPLATE_LEDGER].payload
    table = C.template_ledger_table(payload, "/x")
    labels = [r[0] for r in table.rows]
    assert any("Draws at the first look" in label for label in labels)
    assert any("battery" in label.lower() for label in labels)
    run = [r for r in table.rows if "Draws at the first look" in r[0]][0]
    assert run[1] == "500 draws" and "assumed by the run" in run[3].lower()
    # Without a run, the payload is as before (the evidence hash unchanged).
    plain = collect_evidence(
        study_report=None, eh_report=None, worksheet=None, template_ledger=meta
    )
    assert "run" not in plain.sections[C.TEMPLATE_LEDGER].payload


@pytest.mark.parametrize(
    ("run", "said"),
    [
        ({"recorded": True, "rows": []}, "none"),
        ({"recorded": False, "rows": []}, "not recorded for this study"),
    ],
)
def test_the_report_tells_none_from_not_recorded(run, said):
    from services.reports import chapters as C

    payload = C.template_ledger_payload({"ledger": []}, run)
    table = C.template_ledger_table(payload, "/x")
    assert table.rows == [
        ["Inputs the study run assumed", said, "", "assumed by the run", ""]
    ]


# ── GK B plan conditions (Q2, A1, A3, A5) ────────────────────────────────────


@pytest.mark.parametrize(
    "record, stored, want",
    [
        ({}, None, None),
        ({}, {"sections": {}}, {"recorded": False, "rows": []}),
        ({"report": {}}, None, {"recorded": False, "rows": []}),
        ({"report": {}, "assumptions": []}, None, {"recorded": True, "rows": []}),
    ],
    ids=["no-study", "stored-report-record-gone", "old-record", "none-assumed"],
)
@pytest.mark.parametrize("open_uuid", ["p1", "other"])
def test_the_report_reads_the_runs_rows_or_says_not_recorded(
    monkeypatch, tmp_path, record, stored, want, open_uuid
):
    """Only the open project's study record is read (GK B): a report for
    another project says nothing about the run."""
    from types import SimpleNamespace

    from fastapi import HTTPException

    from routers import reports
    from routers import results as results_router
    from services import flow_service
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(
        PyPSAService,
        "get_active_context",
        classmethod(lambda cls: SimpleNamespace(project_uuid=open_uuid)),
    )
    if open_uuid != "p1":
        want = None

    def no_case(**_):
        raise HTTPException(404, "no case")

    monkeypatch.setattr(results_router, "get_investment_case_report", no_case)
    monkeypatch.setattr(results_router, "_state", {"eh_study": record})
    monkeypatch.setattr(flow_service, "read_template", lambda d: {"id": "t"})
    monkeypatch.setattr(reports, "_current_eh_report", lambda: stored)
    out = reports._current_chapter_sources(
        SimpleNamespace(directory=tmp_path, uuid="p1", name="p1", registry_key="p1")
    )
    assert out.get("run_assumptions") == want


def test_a_conversion_link_at_exactly_one_is_assumed_lossless():
    n = _net()
    n.add("Link", "ely_blank", bus0="ac", bus1="h2", p_nom=5)  # PyPSA's 1.0
    n.add("Link", "tie", bus0="ac", bus1="ac", p_nom=5)  # same carrier
    n.add("Link", "__voll_x", bus0="ac", bus1="h2", p_nom=5)  # a slack
    n.add("Link", "n1", bus0="ac", bus1="h2", p_nom=5)
    n.links["eh_role"] = ""
    n.links.loc["n1", "eh_role"] = "eh_n1_conversion"  # study-internal
    keys = _keys(run_assumptions(n, {}, None))
    assert "efficiency:ely_blank" in keys
    assert not keys & {"efficiency:tie", "efficiency:__voll_x", "efficiency:n1"}


def test_a_gap_in_an_efficiency_series_is_assumed():
    n = _net()
    n.add("Link", "ely", bus0="ac", bus1="h2", p_nom=5, efficiency=[0.7, np.nan, 0.7])
    assert "efficiency:ely" in _keys(run_assumptions(n, {}, None))
    n.links_t.efficiency.loc[1, "ely"] = 0.7
    assert "efficiency:ely" not in _keys(run_assumptions(n, {}, None))


def test_a_carrier_row_names_every_unit():
    n = _net()
    for k in range(7):
        n.add("StorageUnit", f"b{k}", bus="ac", carrier="battery", p_nom=1)
    row = _row(run_assumptions(n, {}, None), "outage_rate:StorageUnit:battery")
    for name in ["bess", *(f"b{k}" for k in range(7))]:
        assert name in row["label"] and name in row["entity"].split(", ")
    assert "more" not in row["label"]


def test_run_assumptions_is_a_pure_read(tmp_path):
    import copy
    from types import SimpleNamespace

    from services.workflow_tools import _network_input_fingerprint

    n = _net()
    n.add("Link", "blank", bus0="ac", bus1="h2", p_nom=5)
    from dataclasses import asdict

    from services.solver_service import SolverConfig

    cfg = SolverConfig()
    before_cfg = copy.deepcopy(asdict(cfg))
    ctx = SimpleNamespace(
        network=n,
        solver_state={"solver_config": cfg},
        user_ts={},
        storage_dir=str(tmp_path),
    )
    before = _network_input_fingerprint(ctx)
    run_assumptions(n, cfg, {"recommended_archetype": "off_grid"})
    assert _network_input_fingerprint(ctx) == before
    assert asdict(cfg) == before_cfg


def test_an_acknowledged_assumption_returns_when_its_value_changes(
    client, tmp_projects_dir, project_storage_dir
):
    r = client.post("/api/projects/from_template/eh_h2_hub", params={"name": "ack"})
    name = r.json().get("name", "ack")

    def site_item():
        body = client.get(f"/api/projects/{name}/flow").json()
        return next(
            i
            for s in body["sections"]
            for i in s["items"]
            if i["code"] == "assumed_run_site_archetype"
        )

    assert site_item()["acknowledged"] is False
    r = client.post(
        f"/api/projects/{name}/flow/ack",
        json={"code": "assumed_run_site_archetype", "entity": None},
    )
    assert r.status_code == 200, r.text
    assert site_item()["acknowledged"] is True
    path = project_storage_dir(name) / "eh_template.json"
    meta = json.loads(path.read_text())
    meta["recommended_archetype"] = (
        "weak_flexible"
        if meta.get("recommended_archetype") != "weak_flexible"
        else "strong_grid"
    )
    path.write_text(json.dumps(meta))
    assert site_item()["acknowledged"] is False


@pytest.mark.parametrize(
    "voll",
    ["absent", None, float("nan"), float("inf"), float("-inf"), 0.0, -1.0, "abc"],
)
def test_every_unusable_voll_is_refused(voll):
    from types import SimpleNamespace

    from fastapi import HTTPException

    from services.adequacy.eh_study_runner import VOLL_REFUSAL, check_eh_study_start

    cfg = SimpleNamespace() if voll == "absent" else SimpleNamespace(voll=voll)
    with pytest.raises(HTTPException) as exc:
        check_eh_study_start(None, solver_state={"solver_config": cfg})
    assert exc.value.status_code == 422
    assert exc.value.detail == {
        "error_kind": "unsupported_scope",
        "message": VOLL_REFUSAL,
        "field": "voll",
    }


def test_a_positive_voll_passes_the_voll_check():
    from types import SimpleNamespace

    from services.adequacy.run_assumptions import voll_is_set

    assert voll_is_set(SimpleNamespace(voll=0.01))
    assert voll_is_set(SimpleNamespace(voll=5000))
    assert voll_is_set({"voll": 5000}) and not voll_is_set({})


def test_a_carrier_row_uses_the_carriers_own_name():
    n = _net()
    n.add("Carrier", "battery", nice_name="Lithium-ion battery")
    row = _row(run_assumptions(n, {}, None), "outage_rate:StorageUnit:battery")
    assert "lithium-ion battery" in row["label"]
    n.carriers.loc["battery", "nice_name"] = "  "
    row = _row(run_assumptions(n, {}, None), "outage_rate:StorageUnit:battery")
    assert row["label"].startswith("Outage rate of battery storage units")


def test_an_empty_network_assumes_only_the_goal():
    rows = run_assumptions(pypsa.Network(), {}, None)
    assert _keys(rows) == {"mc_draws", "site_archetype"}


def test_an_asset_rate_on_an_unknown_carrier_assumes_nothing():
    """A carrier with no default has no repair time to assume, so its unit's
    own rate leaves no row (and no error)."""
    n = _net()
    n.add("Generator", "x", bus="ac", carrier="fusion", p_nom=10)
    n.generators.loc["x", "outage_rate_value"] = 0.02
    rows = run_assumptions(n, {}, None)
    assert not [k for k in _keys(rows) if k.startswith("mttr:Generator:fusion")]


def test_the_recorder_keeps_a_draws_row_the_request_repeats():
    """Draws the request sets to the assumed default are still the default,
    so the record keeps their row."""
    from types import SimpleNamespace

    from services.adequacy.eh_study_runner import _assumptions_recorder

    d = _row(run_assumptions(_net(), {}, None), "mc_draws")["value"]
    rec: dict = {}
    body = SimpleNamespace(archetype="strong_grid", mc={"draws": d})
    _assumptions_recorder(rec, {}, body, {"mc_draws": "override"})(_net())
    assert "mc_draws" in _keys(rec["assumptions"])


def test_a_non_finite_link_efficiency_reads_lossless():
    from services.adequacy.eh_stages import LINK_EFFICIENCY_DEFAULT, link_attr_series

    n = _net()
    n.add("Link", "blank", bus0="ac", bus1="h2", p_nom=5)
    n.links.loc["blank", "efficiency"] = np.nan
    values, fell_back = link_attr_series(
        n, "blank", "efficiency", LINK_EFFICIENCY_DEFAULT
    )
    assert fell_back is True
    assert len(values) == len(n.snapshots) and (values == 1.0).all()


def test_a_ledger_assumed_field_is_not_repeated_as_a_run_default():
    """A field the template's ledger already raises as assumed is left to that
    row; anything else in the ledger (junk, measured, no field) changes nothing."""
    from services.flow_service import _run_default_items as items

    rows = run_assumptions(_net(), {}, None)

    def codes(template):
        return {i["code"] for i in items(rows, template)}

    full = codes(None)
    assert codes({}) == full and codes({"ledger": None}) == full
    ledger = [
        "junk",
        {"entity": "gt", "field": "outage_rate_value", "source": "assumed"},
        {"entity": "", "field": "site_archetype", "source": "assumed"},
        {"entity": "bess", "field": "outage_rate_value", "source": "measured"},
        {"entity": None, "field": "mc_draws", "source": "assumed"},
        {"entity": "", "source": "assumed"},
    ]
    assert codes({"ledger": ledger}) == full - {
        "assumed_run_outage_rate:Generator:gas",
        "assumed_run_site_archetype",
        "assumed_run_mc_draws",
    }


def test_a_non_voll_refusal_keeps_the_voll_said_once(
    client, tmp_projects_dir, monkeypatch
):
    """A study refusal about something else does not stand in for the missing
    VOLL: the presence check still says it, and only that once."""
    from services import flow_service

    r = client.post(
        "/api/projects/from_template/eh_microgrid", params={"name": "othervoll"}
    )
    name = r.json().get("name", "othervoll")
    _voll(client, 0.0)

    def refused(body, *, requested=True):
        return [
            flow_service._item(
                "eh_study_refused",
                "error",
                "The reliability study would not start: something else",
                "eh_study",
                "scenarios",
                fld="",
                blocking=requested,
            )
        ]

    monkeypatch.setattr(flow_service, "_study_start_items", refused)
    body = client.get(f"/api/projects/{name}/flow").json()
    codes = {i["code"] for s in body["sections"] for i in s["items"]}
    assert "eh_study_refused" in codes
    assert "presence_voll" in codes
    assert "eh_voll_zero" not in codes


def _growth_sources(monkeypatch, tmp_path, *, open_uuid, cfg, current=True):
    from types import SimpleNamespace

    from fastapi import HTTPException

    from routers import reports
    from routers import results as results_router
    from services import flow_service, workflow_tools
    from services.pypsa_service import PyPSAService

    ctx = SimpleNamespace(project_uuid=open_uuid, solver_state={"solver_config": cfg})
    monkeypatch.setattr(
        PyPSAService, "get_active_context", classmethod(lambda cls: ctx)
    )

    def no_case(**_):
        raise HTTPException(404, "no case")

    monkeypatch.setattr(results_router, "get_investment_case_report", no_case)
    monkeypatch.setattr(results_router, "_state", {})
    monkeypatch.setattr(flow_service, "read_template", lambda d: {"id": "t"})
    monkeypatch.setattr(reports, "_current_eh_report", lambda: None)
    monkeypatch.setattr(
        workflow_tools, "solve_freshness", lambda *a, **k: {"results_current": current}
    )
    return reports._current_chapter_sources(
        SimpleNamespace(directory=tmp_path, uuid="p1", name="p1", registry_key="p1")
    )


_GROWTH_CFG = {
    "load_growth_pct_per_year": {"electrical": 2.0},
    "load_growth_base_year": 2030,
    "load_scalers_by_carrier": {"electrical": {"2035": 1.104}},
    "load_scalers_derived": {"electrical": ["2035"]},
}


def test_only_the_open_projects_report_gets_its_load_growth_rows(monkeypatch, tmp_path):
    """GK B 04e H1: another project's report never carries the open project's growth settings."""
    out = _growth_sources(monkeypatch, tmp_path, open_uuid="p1", cfg=_GROWTH_CFG)
    assert out["load_growth"]["carriers"][0]["carrier"] == "Electrical"
    assert out["load_growth"]["results_current"] is True
    assert "load_growth" not in _growth_sources(
        monkeypatch, tmp_path, open_uuid="other", cfg=_GROWTH_CFG
    )


def test_a_growth_rate_changed_after_the_solve_is_marked_in_the_report(
    monkeypatch, tmp_path
):
    """GK B 04e H2: results not current for the settings carry the caveat."""
    out = _growth_sources(
        monkeypatch, tmp_path, open_uuid="p1", cfg=_GROWTH_CFG, current=False
    )
    assert out["load_growth"]["results_current"] is False


def test_unreadable_growth_settings_are_logged_and_said_in_the_report(
    monkeypatch, tmp_path, caplog
):
    """GK B 04e H3: the report says "could not be read" and the log has the cause."""
    out = _growth_sources(
        monkeypatch, tmp_path, open_uuid="p1", cfg={"load_growth_pct_per_year": 5}
    )
    assert out["load_growth"] == {"unreadable": True}
    assert any(
        "load growth settings could not be read" in r.message and r.exc_info
        for r in caplog.records
    )


def test_an_assumed_range_is_one_row_with_both_cases():
    n = _net()
    g = n.generators.index[0]
    for col in ("outage_rate_value", "mttr_hours"):
        if col in n.generators.columns:
            n.generators.loc[g, col] = np.nan
    n.generators["outage_range"] = ""
    n.generators.loc[g, "outage_range"] = "own"
    n.generators.loc[g, ["failures_per_year_good", "repair_hours_good"]] = 1.0, 10.0
    n.generators.loc[g, ["failures_per_year_bad", "repair_hours_bad"]] = 4.0, 100.0
    rows = run_assumptions(n, {}, None)
    row = _row(rows, f"outage_range:Generator:{g}")
    assert row["shown"] == (
        "good case 1 failures a year, 10 h to repair each; bad case 4 failures a year, 100 h to repair each"
    )
    # The carrier's typical rate and repair time are not used for it.
    assert not [
        r
        for r in rows
        if r["key"].startswith(("outage_rate:", "mttr:"))
        and g in r["entity"].split(", ")
    ]


def test_units_of_one_kind_and_the_same_cases_are_one_row():
    """UX (68): one row per kind, at most five names; a unit with other values has its own row."""
    n = _net()
    for i in range(7):
        n.add("Generator", f"e{i}", bus=n.buses.index[0], carrier="gas", p_nom=1.0)
    n.add("Generator", "diesel", bus=n.buses.index[0], carrier="diesel", p_nom=1.0)
    n.generators["outage_range"] = ""
    n.generators.loc[[f"e{i}" for i in range(7)], "outage_range"] = "gas_engine"
    n.generators.loc["diesel", "outage_range"] = "diesel_engine"
    rows = [
        r
        for r in run_assumptions(n, {}, None)
        if r["key"].startswith("outage_range:Generator:")
    ]
    assert [r["label"] for r in rows] == [
        "Failure data, gas engine (“e0”, “e1”, “e2”, “e3”, “e4” and 2 more)",
        "Failure data, diesel engine (“diesel”)",
    ]
    assert rows[0]["entity"] == "e0, e1, e2, e3, e4, e5, e6"


def test_what_the_study_leaves_out_joins_its_recorded_assumptions():
    """E4-38: a row per sentence, from the finished certification, each with a key of its own."""
    from services.adequacy.eh_study_runner import _with_supply_reach

    lines = [
        ["left_out", "Supply “wind” is not counted."],
        ["larger", "Supply “pv” is large."],
    ]
    payload = {"sections": {"certification": {"payload": {"supply_reach": lines}}}}
    rows = _with_supply_reach([{"key": "mc_draws"}], payload)
    assert [
        (r["key"], r.get("label"), r.get("shown"), r.get("source")) for r in rows[1:]
    ] == [
        (
            "supply_reach",
            "Supply and loads that no open connection joins",
            lines[0][1],
            "derived",
        ),
        ("supply_reach/1", "Supply larger than its connection", lines[1][1], "derived"),
    ]
    for none in (None, {}, {"sections": {"certification": {"payload": None}}}):
        assert _with_supply_reach([{"key": "mc_draws"}], none) == [{"key": "mc_draws"}]
