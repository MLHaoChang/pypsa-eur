# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC-BY-4.0
"""LG-06: the display-only DEA utility Li-ion battery reference.

Expected values are literals read from the DEA energy-storage workbook (sha256 227c63de...,
sheet "180 Lithium Ion Battery", cells named per value), never taken from the JSON or the helper.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from datetime import date
from pathlib import Path

import pytest
from fastapi import HTTPException

from models.finance import FinanceInputs
from services.finance.case import (
    AssetFinance,
    AssetPart,
    FinanceCase,
    StorageYear,
    Template,
    TemplateLine,
)
from services.finance.engine import run_case
from services.finance.replacements import Replacement, schedule
from services.finance.tax import DepreciationClass, TaxLayer, sl_half_year
from services.finance.timeline import build_timeline
from services.library import europe_reference as R
from services.library import reference_apply as A
from services.library import reference_catalogue as C
from services.library.defaults_pack.loader import DefaultsPackError, load_defaults_pack

YEARS = (2025, 2030, 2035, 2040, 2050)
# sheet 180, columns D..H = 2025..2050
UNIT_E = {2025: 3, 2030: 3.6, 2035: 4.1, 2040: 4.5, 2050: 4.8}  # row 8
UNIT_P = {2025: 1.5, 2030: 3.6, 2035: 5.3, 2040: 7.7, 2050: 9.6}  # row 9
ROW24 = {
    2025: 0.288,
    2030: 0.27899999999999997,
    2035: 0.2806585365853659,
    2040: 0.2991688888888889,
    2050: 0.31799999999999995,
}  # MEUR2020/MWh
ROW25 = {2025: 0.095, 2030: 0.065, 2035: 0.055, 2040: 0.0546, 2050: 0.054}  # MEUR/MWh
ROW26 = {2025: 0.086, 2030: 0.084, 2035: 0.074, 2040: 0.0728, 2050: 0.072}  # MEUR/MW
ROW27 = {2025: 0.15, 2030: 0.13, 2035: 0.13, 2040: 0.12, 2050: 0.12}  # MEUR/MWh
ROW28_2025 = 8.351999999999999  # kEUR2020/MW/year, D28
ROW34 = {2025: 5000, 2030: 6000, 2035: 8000, 2040: 12000, 2050: 20000}
PACK_STAMP = "generic_defaults@2026-12-13#5358a98344442115"
MASTER_DETAIL_SHA = {
    "electrolysis-aec-100mw:2025": "a5ac4960ac356b6b6c8b8e5a76960beb9a3fbf4e8d42701b6b55a9550b17f757",
    "electrolysis-aec-100mw:2030": "056c75c962a719ccd17f295efb09180cba650e24fcf62e0cbe7d94f4d7dd7026",
    "electrolysis-aec-100mw:2035": "453c8164fee2836e3c6bf16efb0dc6bf3b099e0fd1c834a53b9643d955de8a15",
    "electrolysis-aec-100mw:2040": "0b194763310e1d171704327e4229f4d9abd9b128f9be3ba3b178a40298647415",
    "electrolysis-aec-100mw:2050": "689c03f34bcb525c9dca07a635b60ca2b644cc343c878040fd4fcc1dd50dc81a",
    "electrolysis-pem-100mw:2025": "49aadb62b3df158a906360c9075f4110524d468690309f2731fc75628a28c21f",
    "electrolysis-pem-100mw:2030": "e966a47e488922d32e58db17bfcdec4094be8a0aa0fc9a8b97fb9ec2cd61fbe4",
    "electrolysis-pem-100mw:2035": "ab262c6a63ccb34b785e3ee4e6b0f3727aa095318868f9c3c9a4ab79a7f48c97",
    "electrolysis-pem-100mw:2040": "d74d59079480c29239d8b20cd24631454c72da6693dd3956773d9c738767995c",
    "electrolysis-pem-100mw:2050": "54a5e7aaf5c21899f91155d5290abd92ca4cce59cf843a617dc490f1a48be04b",
    "onwind:2025": "cad2e69616e6aecdfafe83431527a7a2f2d49f9e571050b1a75b3b271923b9e6",
    "onwind:2030": "cf5a955ef8b6c9cf669ae377df6b50529558ae9b81f8130e9903ad8e64ee4d8c",
    "onwind:2040": "d42947589226d6fa116d32fa7d1440c7b7e5de7b310f1dcb710191d2bd49fc54",
    "onwind:2050": "28476fba1840cb5777dac6efb9143f97044239fbd9f17fae7844ce3ff4474fb7",
    "solar-rooftop-commercial:2025": "7ad7586810a6ba6b7b3ca71af5b5660158834df5327d710cdf346b8fe13eb93f",
    "solar-rooftop-commercial:2030": "39e4fc07f62f9f274834f22c1156f8662ef5920e86da9ae93f2fd6ddb2542185",
    "solar-rooftop-commercial:2035": "e5e1a6212809e42f98068bacfc511c2783577e11d75017204e671b0171a9f3b1",
    "solar-rooftop-commercial:2040": "ca4d50b9e025dc172048899f74f38849fee0e95a69b38dda7417b94fbf8e3afc",
    "solar-rooftop-commercial:2050": "95979a2e6e35beb6c816fddc69c1eed893a7c58e244eb3ed8e4c5bd07df0e38f",
    "solar-utility:2025": "3d2dac8bf83af9a7148ab624a0e43577d6b261f0ba8bb983144c001677c6ce3b",
    "solar-utility:2030": "fd7b789001462ffb4b561469fa1ec87f9aa5e1e010ed961d3b242e027349453f",
    "solar-utility:2035": "14f0a5b9e169095673509baf793b226b0a99923e0aa9c29584aa01c0c5c5b5f5",
    "solar-utility:2040": "ebb0bc61bda9f2caeed97aaf0457b22543ed549743d64da9c30ee7f250a7e99a",
    "solar-utility:2050": "0ab7dc6edb16b4ea8bec808e5498989b8b7295a89a6714594772130bf4e64ab3",
}
FILE = (
    Path(R.__file__).with_name("reference_data") / "eu-dea-2026-08-storage-battery.json"
)
EXTRACTOR = (
    Path(__file__).resolve().parents[3]
    / ".scratch/gridspine-library-eu/build_dea_storage_battery.py"
)


def _ref(year=2025):
    return R.load_battery_lifecycle_reference("li-ion-utility", year)


# ── pin, years, text cells ───────────────────────────────────────────────────


def test_the_json_bytes_are_pinned():
    assert hashlib.sha256(FILE.read_bytes()).hexdigest() == R._BATTERY_SHA256
    assert (
        R._BATTERY_SHA256
        == "752e895c74dc1180ed75961acf0e9434e01edd7d387c228d237e30609e90d1d2"
    )


def test_only_source_years_load_and_an_in_between_year_is_a_typed_refusal():
    assert R.available_battery_references() == tuple(
        ("li-ion-utility", y) for y in YEARS
    )
    for bad in (2026, 2032, 2045, 2024, 2060):
        with pytest.raises(R.BatteryReferenceRefusal) as e:
            _ref(bad)
        assert e.value.kind == "year_not_in_source"


@pytest.mark.parametrize("year", YEARS)
def test_row24_is_row25_plus_row26_times_p_over_e_plus_row27_for_every_year(year):
    # literal sheet cells, not the JSON: the identity the source's own aggregate follows
    assert ROW25[year] + ROW26[year] * UNIT_P[year] / UNIT_E[year] + ROW27[
        year
    ] == pytest.approx(ROW24[year], rel=1e-12)
    c = _ref(year).cells
    assert (
        c["specific_investment_meur_per_mwh"].value,
        c["energy_component_meur_per_mwh"].value,
        c["power_component_meur_per_mw"].value,
        c["other_costs_meur_per_mwh"].value,
    ) == (ROW24[year], ROW25[year], ROW26[year], ROW27[year])
    assert c["cycle_life"].value == ROW34[year]


def test_text_cells_keep_the_source_string_and_the_parsed_float():
    c = _ref(2025).cells  # D13 '98', D14 '97' are text in the workbook
    assert (c["charge_eff_pct"].source_text, c["charge_eff_pct"].value) == ("98", 98.0)
    assert (c["discharge_eff_pct"].source_text, c["discharge_eff_pct"].value) == (
        "97",
        97.0,
    )
    assert c["charge_eff_pct"].cell == "D13" and c["rte_ac_pct"].source_text is None


def test_the_extractor_fails_closed_on_a_text_cell_that_will_not_parse(
    tmp_path, monkeypatch
):
    from openpyxl import Workbook

    spec = importlib.util.spec_from_file_location(
        "build_dea_storage_battery", EXTRACTOR
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    wb = Workbook()
    ws = wb.active
    ws.title = mod.SHEET
    for col, year in zip("DEFGH", YEARS):
        ws[f"{col}2"] = year
    for key, (row, unit, want) in mod.FIELDS.items():
        ws[f"B{row}"] = want
        for col in "DEFGH":
            ws[f"{col}{row}"] = 1
    for r in (41, *mod.NOTES.values()):
        ws[f"B{r}"] = "note"
    src = tmp_path / "w.xlsx"
    wb.save(src)
    monkeypatch.setattr(mod, "SHA", hashlib.sha256(src.read_bytes()).hexdigest())
    mod.main(str(src), str(tmp_path / "ok.json"))  # a clean sheet extracts
    ws["D13"] = "n/a"
    wb.save(src)
    monkeypatch.setattr(mod, "SHA", hashlib.sha256(src.read_bytes()).hexdigest())
    with pytest.raises(SystemExit, match="D13 is not numeric"):
        mod.main(str(src), str(tmp_path / "bad.json"))
    assert not (tmp_path / "bad.json").exists()
    for text in ("nan", "inf", "-inf", "NaN"):  # text that parses to a non-finite float
        ws["D13"] = text
        wb.save(src)
        monkeypatch.setattr(mod, "SHA", hashlib.sha256(src.read_bytes()).hexdigest())
        with pytest.raises(SystemExit, match="D13 is not a finite number"):
            mod.main(str(src), str(tmp_path / "bad.json"))
    ws["D13"] = float("inf")  # and a real non-finite number
    wb.save(src)
    monkeypatch.setattr(mod, "SHA", hashlib.sha256(src.read_bytes()).hexdigest())
    with pytest.raises(SystemExit, match="D13 is not (numeric|a finite number)"):
        mod.main(str(src), str(tmp_path / "bad.json"))
    assert not (tmp_path / "bad.json").exists()


# ── LG-06-01 power/energy/EPC ────────────────────────────────────────────────


def test_lg_06_01_2mw_8mwh_distinct_power_energy_and_epc_counted_once():
    # hand: power 2 MW x 0.086 MEUR/MW = 0.172; energy 8 x 0.095 = 0.76; other 8 x 0.15 = 1.2 -> 2.132 MEUR
    cost = R.battery_system_cost(_ref(2025), 2, 8)
    assert cost.unit == "EUR2020"
    assert cost.power_eur == pytest.approx(
        172_000.0
    ) and cost.energy_eur == pytest.approx(760_000.0)
    assert cost.epc_eur == pytest.approx(1_200_000.0)
    assert cost.total_eur == pytest.approx(2_132_000.0)  # EPC once, not twice
    assert cost.total_eur != pytest.approx(2_132_000.0 + 1_200_000.0)
    assert "EUR 2020, real" in cost.money_note and "0.84" in cost.money_note


def test_the_source_ratio_reproduces_the_published_aggregate_and_has_no_flag():
    # 2025 unit 3 MWh / 1.5 MW: 0.129 + 0.285 + 0.45 = 0.864 MEUR = 3 x 0.288
    cost = R.battery_system_cost(_ref(2025), 1.5, 3)
    assert cost.total_eur == pytest.approx(864_000.0) and cost.flags == []
    # 2030 unit 3.6 MWh / 3.6 MW: 0.3024 + 0.234 + 0.468 = 1.0044 MEUR = 3.6 x 0.279
    assert R.battery_system_cost(_ref(2030), 3.6, 3.6).total_eur == pytest.approx(
        1_004_400.0
    )
    assert R.battery_aggregate_investment_eur(_ref(2025), 1.5, 3) == pytest.approx(
        864_000.0
    )


def test_other_ratio_value_by_hand_2030_1mw_4mwh():
    # 1 x 0.084 + 4 x 0.065 + 4 x 0.13 = 0.864 MEUR
    cost = R.battery_system_cost(_ref(2030), 1, 4)
    assert cost.total_eur == pytest.approx(864_000.0) and cost.flags == [
        "duration_outside_source_unit"
    ]


# ── LG-06-02 aggregate is never split or extrapolated ────────────────────────


def test_lg_06_02_aggregate_refused_away_from_the_unit_ratio():
    with pytest.raises(R.BatteryReferenceRefusal) as e:
        R.battery_aggregate_investment_eur(_ref(2025), 2, 8)
    assert e.value.kind == "aggregate_off_unit_ratio"
    assert "3 MWh / 1.5 MW unit only" == _ref(2025).aggregate_investment_scope


@pytest.mark.parametrize("bad", [0, -1, float("nan"), float("inf"), True, "2"])
def test_a_bad_size_is_a_typed_refusal(bad):
    with pytest.raises(R.BatteryReferenceRefusal) as e:
        R.battery_system_cost(_ref(), bad, 8)
    assert e.value.kind == "invalid_size"


# ── flags, each with its own killing case ────────────────────────────────────


def test_duration_flag_present_and_absent():
    assert (
        "duration_outside_source_unit" in R.battery_system_cost(_ref(2025), 2, 8).flags
    )
    assert (
        "duration_outside_source_unit"
        not in R.battery_system_cost(_ref(2025), 3, 6).flags
    )  # 2 h, as 3 MWh/1.5 MW


def test_fom_flag_present_and_absent_and_value():
    on = R.battery_system_cost(_ref(2025), 1.5, 3, include_fom=True)
    assert (
        on.fixed_om_eur_per_year == pytest.approx(1.5 * ROW28_2025 * 1000)
        and on.flags == []
    )
    off = R.battery_system_cost(_ref(2025), 2, 8, include_fom=True)
    assert off.fixed_om_eur_per_year == pytest.approx(
        2 * ROW28_2025 * 1000
    )  # per MW, not rescaled
    assert off.flags == [
        "duration_outside_source_unit",
        "fom_not_rescaled",
    ]  # both reported
    assert (
        "fom_not_rescaled" not in R.battery_system_cost(_ref(2025), 2, 8).flags
    )  # no FOM asked, no FOM flag
    assert R.battery_system_cost(_ref(2025), 2, 8).fixed_om_eur_per_year is None


def test_lg_06_04_cycle_life_is_reference_only_and_no_law_is_derived():
    u = R.battery_cycle_life_use(_ref(2025), dod=0.8, temperature_c=35, c_rate=1.0)
    assert u["cycle_life"] == 5000 and u["status"] == "incompatible_conditions_unstated"
    assert u["degradation_law"] is None and u["site"] == {
        "dod": 0.8,
        "temperature_c": 35,
        "c_rate": 1.0,
    }
    assert (
        "LFP" in u["reason"]
        and _ref().cycle_life_status == "reference_only_conditions_unstated"
    )
    assert not any(
        hasattr(R.BatteryReference, f) for f in ("degradation", "degradation_law")
    )


# ── note O: no double counting ───────────────────────────────────────────────


def test_replacement_parts_with_the_dea_fom_are_a_typed_refusal():
    with pytest.raises(R.BatteryReferenceRefusal) as e:
        R.battery_replacement_parts(_ref(2025), 2, 8, fom="dea")
    assert e.value.kind == "replacement_already_in_fom"


def test_replacement_parts_with_the_callers_own_fom():
    parts = R.battery_replacement_parts(_ref(2025), 2, 8, fom="own")
    assert [(p["part"], p["cost_eur"], p["lifetime_years"]) for p in parts] == [
        ("power", pytest.approx(172_000.0), 10.0),
        ("energy", pytest.approx(760_000.0), 15),
    ]


# ── LG-06-03 finance replacements against a hand cashflow ────────────────────


def test_lg_06_03_replacement_schedule_and_pv_match_a_hand_cashflow():
    parts = R.battery_replacement_parts(_ref(2025), 2, 8, fom="own")
    power, energy = (
        AssetPart(p["part"], p["cost_eur"], p["lifetime_years"], 0.0) for p in parts
    )
    # the one-off EPC is part of the purchase and never re-bought (infinite lifetime)
    epc = AssetPart("epc", 1_200_000.0, float("inf"), 0.0)
    bess = AssetFinance(
        "bess", "StorageUnit", 2_132_000.0, 15.0, "battery", (power, energy, epc)
    )
    key = "asset:fom:StorageUnit:bess"
    case = FinanceCase(
        inputs=FinanceInputs(
            financial_close=date(2029, 1, 1),
            cod_by_asset={},
            analysis_years=25,
            contingency_share=0.0,
            capex_phasing=[1.0],
            escalation={"opex": 0.0, "tariff": 0.0, "export": 0.0, "capex": 0.0},
            degradation_by_asset={"bess": 0.0},
            tax_losses="offset_other_income",
            financing_fee_tax="not_deducted",
            wacc_nominal=0.07,
            cost_of_equity=0.09,
            inflation=0.02,
            replacement_rule="part_lifetimes",
        ),
        owner="o",
        base_year=2030,
        cod=date(2030, 1, 1),
        templates=(
            Template(
                2030,
                (
                    TemplateLine("bill", "energy_import", 400_000.0, "tariff"),
                    TemplateLine(key, "fom", -2_000.0, "opex", source="asset"),
                ),
                storage={
                    "bess": StorageYear(900.0, 1000.0, 40_000.0, 0.0, om_keys=(key,))
                },
            ),
        ),
        assets=(bess,),
    )
    tl = build_timeline(case)
    # hand: the power part (10 y) is re-bought in its last service year 2039 and again 2049, the
    # energy part (15 y) in 2044; the 25-year axis ends before a second energy replacement.
    assert schedule(case, tl) == (
        Replacement(2039, "bess", "power", 172_000.0, "part_lifetimes"),
        Replacement(2044, "bess", "energy", 760_000.0, "part_lifetimes"),
        Replacement(2049, "bess", "power", 172_000.0, "part_lifetimes"),
    )
    layer = (
        TaxLayer(
            name="corp",
            rate=0.25,
            depreciation=(DepreciationClass("all", 1.0, sl_half_year(10)),),
        ),
    )
    r = run_case(case, layers=layer)
    hand = {2039: 172_000.0, 2044: 760_000.0, 2049: 172_000.0}
    for year, amount in hand.items():
        assert r.op.replacement[r.tl.index(year)] == pytest.approx(amount)
    assert float(r.op.replacement.sum()) == pytest.approx(
        sum(hand.values())
    )  # no duplicate augmentation
    pv_hand = sum(a / 1.07 ** (y - 2030) for y, a in hand.items())
    pv_run = sum(
        float(r.op.replacement[r.tl.index(y)]) / 1.07 ** (y - 2030) for y in hand
    )
    assert pv_run == pytest.approx(pv_hand, rel=1e-12)


# ── pin and missing-file behaviour through the production reader ─────────────


def test_lg_06_05_the_reader_returns_the_battery_with_year_and_attribution_and_no_pack():
    d = C.reference_detail("li-ion-utility", 2030)
    assert d.reference is None and d.pack is None and d.comparison is None
    b = d.battery
    assert (b.projection_year, b.currency, b.currency_year, b.price_basis) == (
        2030,
        "EUR",
        2020,
        "real",
    )
    assert (
        b.licence == "CC-BY-4.0"
        and b.source_url == "https://ens.dk/media/6589/download"
    )
    assert (
        b.source_hash
        == "227c63de212697978815a0a6ed86d84527899d2ae309fd411a6a8490fe122405"
    )
    assert "Danish Energy Agency" in b.attribution and b.licence_url.startswith(
        "https://creativecommons.org"
    )
    assert "version 0011" in b.source_release
    out = d.model_dump(mode="json")
    assert (
        "lifecycle" not in out
        and "battery_unavailable" not in out
        and out["battery"]["projection_year"] == 2030
    )
    assert FILE.with_name(FILE.name + ".license").is_file()


def test_a_tampered_file_and_a_missing_file_refuse_only_the_battery(
    monkeypatch, tmp_path
):
    bad = tmp_path / "b.json"
    shutil.copy(FILE, bad)
    bad.write_bytes(bad.read_bytes().replace(b"0.095", b"0.096", 1))
    monkeypatch.setattr(R, "_BATTERY_FILE", bad)
    with pytest.raises(DefaultsPackError, match="differ from the pinned"):
        _ref()
    d = C.reference_detail("li-ion-utility", 2025)
    assert d.battery is None and "differ from the pinned" in d.battery_unavailable
    assert (
        C.reference_detail("onwind", 2030).reference is not None
    )  # the other references still load
    monkeypatch.setattr(R, "_BATTERY_FILE", tmp_path / "gone.json")
    d = C.reference_detail("li-ion-utility", 2025)
    assert d.battery is None and "missing" in d.battery_unavailable
    out = d.model_dump(mode="json")
    assert out["battery_unavailable"] and "battery" not in out


def test_branch_order_unknown_selector_and_unlisted_year():
    with pytest.raises(DefaultsPackError) as e:
        C.reference_detail("not-a-technology", 2030)
    assert not isinstance(e.value, R.BatteryReferenceRefusal)
    with pytest.raises(R.BatteryReferenceRefusal):
        C.reference_detail("li-ion-utility", 2032)


def test_the_unlisted_year_is_a_404_on_the_route(client):
    r = client.get("/api/library/references/li-ion-utility/2032")
    assert (
        r.status_code == 404
        and r.json()["detail"]["code"] == "library_reference_unknown"
    )
    ok = client.get("/api/library/references/li-ion-utility/2025")
    assert (
        ok.status_code == 200 and ok.json()["battery"]["technology"] == "li-ion-utility"
    )
    assert ok.json()["reference"] is None


def test_the_battery_is_not_in_the_list(client):
    assert all(
        row["technology"] != "li-ion-utility"
        for row in client.get("/api/library/references").json()
    )


def test_the_chat_tool_reaches_the_battery_selector_and_documents_it():
    from harness.catalogue import TOOLS
    from services import chat_tools

    doc = next(t for t in TOOLS if t["name"] == "get_library_reference")["description"]
    assert (
        "li-ion-utility" in doc
        and "2025, 2030, 2035, 2040 or 2050" in doc
        and "not in list_library_references" in doc
    )
    out = chat_tools.get_library_reference("li-ion-utility", 2025)
    assert (
        out["battery"]["cells"]["energy_component_meur_per_mwh"]["value"] == ROW25[2025]
    )
    assert out["reference"] is None and out["battery"]["currency_year"] == 2020
    with pytest.raises(HTTPException) as e:
        chat_tools.get_library_reference("li-ion-utility", 2032)
    assert e.value.detail["error_kind"] == "library_reference_unknown"


# ── existing selectors are byte-equal to master ──────────────────────────────


def test_every_existing_selector_is_byte_equal_to_master():
    pack = load_defaults_pack("2026-12-13")
    assert f"{pack.pack_id}@{pack.version}#{pack.hash[:16]}" == PACK_STAMP
    prov = {"overnight_cost": {"source": PACK_STAMP}}
    assert (
        len(R.available_europe_technology_references()) == len(MASTER_DETAIL_SHA) == 24
    )
    for technology, year in R.available_europe_technology_references():
        d = C.reference_detail(technology, year, prov).model_dump(mode="json")
        assert d["pack"]["version"] == "2026-12-13"
        assert "battery" not in d and "battery_unavailable" not in d
        got = hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()
        assert got == MASTER_DETAIL_SHA[f"{technology}:{year}"], (technology, year)


# ── apply is refused ─────────────────────────────────────────────────────────


def test_apply_and_preview_refuse_a_battery_with_a_literal_error_kind():
    import pypsa

    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("StorageUnit", "bess", bus="b", p_nom=2.0)
    for year in (2025, 2032):  # a listed and an unlisted year: same refusal
        with pytest.raises(HTTPException) as e:
            A.plan(n, None, "StorageUnit", "bess", "li-ion-utility", year)
        assert e.value.status_code == 422
        assert e.value.detail["error_kind"] == "reference_display_only"
    kinds = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "tool-error-kinds.d"
            / "claude-lg06-storage-lifecycle-costs.json"
        ).read_text()
    )["kinds"]
    assert "reference_display_only" in kinds
    with pytest.raises(
        HTTPException
    ) as e:  # an unknown selector still refuses as on master
        A.plan(n, None, "StorageUnit", "bess", "not-a-technology", 2025)
    assert (
        e.value.detail["error_kind"] == "library_reference_unknown"
        and e.value.status_code == 404
    )


def test_an_unknown_battery_technology_is_not_a_year_refusal():
    with pytest.raises(
        DefaultsPackError, match="No battery reference for lfp-home"
    ) as e:
        R.load_battery_lifecycle_reference("lfp-home", 2025)
    assert not isinstance(e.value, R.BatteryReferenceRefusal)


def test_source_years_constant_equals_the_file_and_a_bad_year_beats_a_missing_file(
    monkeypatch, tmp_path
):
    assert R.BATTERY_SOURCE_YEARS == tuple(
        y for _, y in R.available_battery_references()
    )
    monkeypatch.setattr(R, "_BATTERY_FILE", tmp_path / "gone.json")
    with pytest.raises(R.BatteryReferenceRefusal) as e:  # not a 200 "unavailable"
        C.reference_detail("li-ion-utility", 2032)
    assert e.value.kind == "year_not_in_source"
    assert C.reference_detail(
        "li-ion-utility", 2030
    ).battery_unavailable  # a source year still says unavailable


def test_a_malformed_file_with_a_matching_sha_is_unavailable_not_a_crash(
    monkeypatch, tmp_path
):
    for broken in (
        lambda d: d["entries"][0].pop("currency"),  # KeyError
        lambda d: d["entries"][0]["cells"]["cycle_life"].pop(
            "value"
        ),  # ValidationError
        lambda d: d["entries"][0].update(cells=None),  # TypeError
    ):
        data = json.loads(FILE.read_text(encoding="utf-8"))
        broken(data)
        bad = tmp_path / "m.json"
        bad.write_text(json.dumps(data), encoding="utf-8")
        monkeypatch.setattr(R, "_BATTERY_FILE", bad)
        monkeypatch.setattr(
            R, "_BATTERY_SHA256", hashlib.sha256(bad.read_bytes()).hexdigest()
        )
        with pytest.raises(DefaultsPackError, match="malformed"):
            R.load_battery_lifecycle_reference("li-ion-utility", 2025)
        d = C.reference_detail("li-ion-utility", 2025)
        assert d.battery is None and "malformed" in d.battery_unavailable


def test_the_chat_payload_keeps_the_guard_fields_through_the_truncation():
    from harness.results import _truncate_result
    from services import chat_tools

    shown = _truncate_result(chat_tools.get_library_reference("li-ion-utility", 2025))
    assert "_truncated" not in shown and len(json.dumps(shown)) < 4000
    b = shown["battery"]
    assert b["cycle_life_status"] == "reference_only_conditions_unstated"
    assert b["aggregate_investment_scope"] == "3 MWh / 1.5 MW unit only"
    assert (
        len(b["not_stated"]) == 4
        and "note S" in b["not_stated"][0]
        and "note O" in b["not_stated"][3]
    )
    assert (b["currency"], b["currency_year"], b["price_basis"]) == (
        "EUR",
        2020,
        "real",
    )
    assert (
        "0.84" in b["money_note"]
        and b["licence"] == "CC-BY-4.0"
        and "Danish Energy Agency" in b["attribution"]
    )
    assert b["cells"]["energy_component_meur_per_mwh"] == {
        "cell": "D25",
        "value": ROW25[2025],
        "unit": "MEUR2020/MWh",
    }
    assert {"N_fixed_om", "O_variable_om", "S_cycle_life"} == set(b["source_notes"])
    assert (
        "B42" in b["source_notes_not_shown"]
        and "all replacement" in b["source_notes"]["O_variable_om"]["text"]
    )
