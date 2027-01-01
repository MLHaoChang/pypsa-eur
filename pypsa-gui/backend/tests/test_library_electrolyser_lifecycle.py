# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC-BY-4.0
"""LG-07: DEA AEC/PEM lifecycle boundary (display-only), acceptance tests LG-07-01..05.

Hand values are literals from the DEA renewable-fuels workbook (sheet `80 AEC 100 MW`,
column C = 2025, sha256 07ac3ef1...) and from arithmetic done by hand, never from the loader.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date

import pytest

from models.finance import FinanceInputs
from services.finance.case import (
    AssetFinance,
    AssetPart,
    FinanceCase,
    Template,
    TemplateLine,
)
from services.finance.replacements import schedule
from services.finance.timeline import build_timeline
from services.library import europe_reference as R
from services.library import reference_catalogue as C
from services.library.defaults_pack.loader import DefaultsPackError

AEC = "electrolysis-aec-100mw"
PEM = "electrolysis-pem-100mw"
REFUSED_BYTES = "Electrolyser lifecycle reference bytes differ from the pinned release"


def _h(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


# ── LG-07-01: input MWel versus output MWH2, heating value, boundary ─────────


def test_lg_07_01_efficiency_and_production_match_hand_values_on_each_basis():
    b = R.load_electrolyser_lifecycle_boundary(AEC, 2025)
    # Workbook cells (literal): C12 = 55 kWh/kg at stack + BOP level; LHV 33.333, HHV 39.388 kWh/kg.
    assert b.cells["stack_bop_kwh_per_kg"].value == 55
    assert b.cells["stack_bop_kwh_per_kg"].cell == "C12"
    assert b.cells["lhv_efficiency_pct"].value == pytest.approx(
        60.60545454545454, rel=1e-12
    )  # 33.333/55
    assert b.cells["hhv_efficiency_pct"].value == pytest.approx(
        71.61454545454545, rel=1e-12
    )  # 39.388/55
    assert b.cells["h2_kg_per_mwh_input"].value == pytest.approx(
        18.181818181818183, rel=1e-12
    )  # 1000/55
    assert (
        b.cells["lhv_efficiency_pct"].cell == "C15"
        and b.cells["hhv_efficiency_pct"].cell == "C16"
    )


def test_lg_07_01_stack_level_figure_is_not_the_plant_efficiency():
    b = R.load_electrolyser_lifecycle_boundary(AEC, 2025)
    assert (
        b.cells["stack_kwh_per_kg"].value == 52
        and b.cells["stack_kwh_per_kg"].cell == "C11"
    )
    # 33.333/52 = 64.10 %: the stack-only figure; the loader's efficiency is the stack+BOP one.
    assert b.cells["lhv_efficiency_pct"].value != pytest.approx(
        33.333 / 52 * 100, abs=0.5
    )
    assert "stack+BOP" in b.cells["stack_bop_kwh_per_kg"].label


# ── LG-07-02: output kW vs input kW ──────────────────────────────────────────


def test_lg_07_02_output_is_converted_with_a_declared_basis_never_copied():
    b = R.load_electrolyser_lifecycle_boundary(AEC, 2025)
    lhv = R.h2_output_mw_to_input_mw(b, 50.0, "LHV")
    hhv = R.h2_output_mw_to_input_mw(b, 50.0, "HHV")
    assert lhv == pytest.approx(50.0 * 55 / 33.333, rel=1e-6)  # 82.5001
    assert hhv == pytest.approx(50.0 * 55 / 39.388, rel=1e-6)  # 69.8182
    assert lhv != 50.0 and hhv != 50.0


@pytest.mark.parametrize("basis", [None, "", "kW", "lhv", "HHV "])
def test_lg_07_02_missing_or_unknown_basis_is_refused_naming_the_basis(basis):
    b = R.load_electrolyser_lifecycle_boundary(AEC, 2025)
    with pytest.raises(DefaultsPackError) as e:
        R.h2_output_mw_to_input_mw(b, 50.0, basis)
    assert str(e.value) == (
        "H2 output cannot be turned into electrical input without a "
        "heating-value basis: say LHV or HHV"
    )


@pytest.mark.parametrize("mw", [0.0, -1.0, float("nan"), float("inf")])
def test_lg_07_02_non_positive_or_non_finite_output_is_refused(mw):
    b = R.load_electrolyser_lifecycle_boundary(AEC, 2025)
    with pytest.raises(DefaultsPackError) as e:
        R.h2_output_mw_to_input_mw(b, mw, "LHV")
    assert str(e.value) == "H2 output must be a positive finite number of MW"


# ── LG-07-03: stack life differs from plant life; replacement excludes BOP ───


def test_lg_07_03_only_the_stack_part_is_replaced_without_a_second_plant_cost():
    b = R.load_electrolyser_lifecycle_boundary(AEC, 2025)
    kw = 100_000.0  # 100 MW input
    # FIXTURE, not a quote: the stack share of the investment stands in for a replacement amount
    stack_cost = b.cells["stack_eur_per_kw_input"].value * kw
    plant_cost = (
        b.cells["investment_eur_per_kw_input"].value
        - b.cells["stack_eur_per_kw_input"].value
    ) * kw
    assert b.cells["stack_eur_per_kw_input"].value == pytest.approx(177.31003870444542)
    assert b.cells["investment_eur_per_kw_input"].value == pytest.approx(
        1254.04085660402
    )
    assert b.cells["plant_lifetime_years"].value == 25
    assert b.cells["stack_replacement_interval_h"].value == 70000
    full_load_h = 8000.0  # declared fixture assumption, not a source value
    stack_life = 70000 / full_load_h  # 8.75 y
    parts = (
        AssetPart("stack", stack_cost, stack_life, 0.0),
        AssetPart("plant", plant_cost, 25.0, 0.0),
    )
    asset = AssetFinance(
        "elz", "Link", stack_cost + plant_cost, 25.0, "electrolyser", parts
    )
    fin = FinanceInputs(
        financial_close=date(2029, 1, 1),
        cod_by_asset={},
        analysis_years=25,
        contingency_share=0.0,
        capex_phasing=[1.0],
        escalation={"opex": 0.0, "tariff": 0.0, "export": 0.0, "capex": 0.0},
        degradation_by_asset={"elz": 0.0},
        tax_losses="offset_other_income",
        financing_fee_tax="not_deducted",
        wacc_nominal=0.07,
        cost_of_equity=0.09,
        inflation=0.02,
        replacement_rule="part_lifetimes",
    )
    lines = (TemplateLine("bill", "energy_import", 400_000.0, "tariff"),)
    case = FinanceCase(
        inputs=fin,
        owner="o",
        base_year=2030,
        cod=date(2030, 1, 1),
        templates=(Template(2030, lines, storage={}),),
        assets=(asset,),
    )
    got = schedule(case, build_timeline(case))
    assert got, "the stack must be replaced inside 25 years"
    assert {r.part for r in got} == {"stack"}  # the plant part never resets
    assert all(
        r.amount == pytest.approx(17_731_003.87, rel=1e-6) for r in got
    )  # 177.31 EUR/kW x 100 MW
    assert (
        sum(r.amount for r in got) < stack_cost * 3 + 1
    )  # stack only, no full-plant repeat
    assert [r.year for r in got] == [
        2038,
        2047,
    ]  # 2030+floor(8.75+.5)-1, 2030+floor(17.5+.5)-1


def test_lg_07_03_replacement_cost_is_not_established_and_the_stack_share_is_not_a_quote():
    b = R.load_electrolyser_lifecycle_boundary(AEC, 2025)
    assert b.stack_replacement_cost == "not_established"
    assert (
        b.source_notes["P_stack_replacement"].text
        == "P. Stack replacement costs are not included."
    )
    assert b.stack_share_note == (
        "Stack share of the 2025 investment (EUR2025/kW input); not a replacement "
        "quote; DEA publishes no replacement cost (note P)"
    )
    assert not hasattr(b, "stack_replacement_cost_eur_per_kw")


# ── LG-07-04: compression and cooling outside the source boundary ────────────


def test_lg_07_04_exclusions_are_visible_and_no_parasitic_demand_is_invented():
    b = R.load_electrolyser_lifecycle_boundary(PEM, 2030)
    assert (
        b.source_notes["O_compression"].text
        == "O. Compression from 30 to 80 bar is assumed"
    )
    assert b.source_notes["D_bop_boundary"].cell == "B64"
    assert b.variable_om.established is False and b.variable_om.source_value == "-"
    assert b.not_stated == [
        "compression electricity is not stated separately from the stack+BOP figure; no parasitic demand is derived",
        "cooling-water flow and cooling load are not stated; only ultrapure water per MWh is",
        "stack replacement cost is not published (note P)",
        "pressure above 80 bar and storage are outside the source boundary",
    ]
    assert not [
        k
        for k in b.cells
        if "parasitic" in k or "cooling" in k or "compression_kwh" in k
    ]


def test_lg_07_04_the_cell_set_is_exactly_what_the_source_states():
    b = R.load_electrolyser_lifecycle_boundary(AEC, 2025)
    assert set(b.cells) == {
        "plant_size_mw_input",
        "stack_kwh_per_kg",
        "stack_bop_kwh_per_kg",
        "water_kg_per_mwh_input",
        "lhv_efficiency_pct",
        "hhv_efficiency_pct",
        "heat_output_pct",
        "h2_kg_per_mwh_input",
        "forced_outage_pct",
        "planned_outage_days",
        "plant_lifetime_years",
        "stack_replacement_interval_h",
        "investment_eur_per_kw_input",
        "stack_eur_per_kw_input",
        "bop_eur_per_kw_input",
        "compression_eur_per_kw_input",
        "fixed_om_pct_of_investment",
        "degradation_pct_per_1000h",
    }


# ── LG-07-05: projected vs measured; no repricing ────────────────────────────


def test_lg_07_05_projection_edition_and_money_year_are_labelled_distinctly():
    b = R.load_electrolyser_lifecycle_boundary(AEC, 2030)
    assert (
        b.projection_year,
        b.source_release,
        b.currency,
        b.currency_year,
        b.price_basis,
    ) == (2030, "August 2026", "EUR", 2025, "real")
    shipped = R._LIFECYCLE_FILE.read_text(encoding="utf-8").lower()
    assert "measured" not in shipped and "quote" not in shipped.replace(
        "not a replacement quote", ""
    )
    assert b.cells["lhv_efficiency_pct"].value == pytest.approx(
        61.16146788990825
    )  # a projection, not a measurement


def test_lg_07_05_reading_the_boundary_changes_no_pack_comparison_or_template():
    pack = C._load_named_pack("2026-10-26")
    ref = R.load_europe_technology_reference(AEC, 2025)
    before = _h(
        [
            c.model_dump(mode="json")
            for c in R.compare_europe_reference_with_pack(ref, pack)
        ]
    )
    R.load_electrolyser_lifecycle_boundary(AEC, 2025)
    after = _h(
        [
            c.model_dump(mode="json")
            for c in R.compare_europe_reference_with_pack(ref, pack)
        ]
    )
    assert before == after


# ── G2: display-only wiring leaves existing output byte-equal ────────────────

PINNED = {  # sha256 of the existing comparison / reference, measured on master 8c52627a; measured again on 2026-12-31, when the electrolysis money year became 2025 and the file hash moved (library review T4)
    (AEC, 2025): (
        "69b231788a7f71999cf8a662377ae5bc3f315b7887b6dc451650faea9ae6bf93",
        "ea5a77e03d817ecafc97b8dc9ad6ce334f833f033b16d8f2039f08cc0eb51472",
    ),
    (PEM, 2030): (
        "c8559b2e90fd9fa1a843147ef85343685c9d09c4780fc12f11bcf7f40d0dfd53",
        "be61d580ae1b15c00fd598379d812005d698796582ed7d6f670e26c9df350685",
    ),
    ("onwind", 2030): (
        "b9d84f7dc4bca1ef028b85a9437e84cfd481082e76d41ce2342f9964b08d2c8f",
        "66921e66608b4a0d10362624f3844e196d1d01a1882a1b40328452a6de695d72",
    ),
}


@pytest.mark.parametrize("key", list(PINNED))
def test_existing_comparison_and_reference_are_byte_equal(key):
    pack = C._load_named_pack("2026-10-26")
    ref = R.load_europe_technology_reference(*key)
    cmp_hash, ref_hash = PINNED[key]
    assert (
        _h(
            [
                c.model_dump(mode="json")
                for c in R.compare_europe_reference_with_pack(ref, pack)
            ]
        )
        == cmp_hash
    )
    assert _h(ref.model_dump(mode="json")) == ref_hash


def test_detail_adds_a_separate_lifecycle_key_for_electrolysers_only():
    aec = json.loads(C.reference_detail(AEC, 2025).model_dump_json())
    assert aec["lifecycle"]["cells"]["stack_bop_kwh_per_kg"]["value"] == 55
    assert "lifecycle_unavailable" not in aec
    wind = json.loads(C.reference_detail("onwind", 2030).model_dump_json())
    assert "lifecycle" not in wind and "lifecycle_unavailable" not in wind


# ── G4: pins ─────────────────────────────────────────────────────────────────


def test_pins_existing_constant_and_both_files_are_exact():
    assert (
        R._EXPECTED_SHA256
        == "6135ea4ad612564461db1d516b003a638170fa819a3209d52ad1c1753867c6fa"
    )
    assert hashlib.sha256(R._DATA_FILE.read_bytes()).hexdigest() == R._EXPECTED_SHA256
    assert (
        R._LIFECYCLE_SHA256
        == "b9423023aaac5126621c61d9162293ff563edcb3fa6f1edf679871ff2c00fe23"
    )
    assert (
        hashlib.sha256(R._LIFECYCLE_FILE.read_bytes()).hexdigest()
        == R._LIFECYCLE_SHA256
    )
    assert R._LIFECYCLE_SHA256 != R._EXPECTED_SHA256


def test_a_modified_lifecycle_file_refuses_only_the_lifecycle_loader(
    tmp_path, monkeypatch
):
    bad = tmp_path / "lifecycle.json"
    bad.write_bytes(
        R._LIFECYCLE_FILE.read_bytes().replace(b'"value": 55', b'"value": 56', 1)
    )
    monkeypatch.setattr(R, "_LIFECYCLE_FILE", bad)
    with pytest.raises(DefaultsPackError) as e:
        R.load_electrolyser_lifecycle_boundary(AEC, 2025)
    assert str(e.value) == REFUSED_BYTES
    assert (
        R.load_europe_technology_reference(AEC, 2025).technology == AEC
    )  # existing reference unharmed
    detail = json.loads(C.reference_detail(AEC, 2025).model_dump_json())
    assert (
        "lifecycle" not in detail and detail["lifecycle_unavailable"] == REFUSED_BYTES
    )
    assert detail["reference"]["technology"] == AEC


def test_a_missing_lifecycle_file_refuses_only_the_lifecycle_loader(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(R, "_LIFECYCLE_FILE", tmp_path / "absent.json")
    with pytest.raises(DefaultsPackError) as e:
        R.load_electrolyser_lifecycle_boundary(AEC, 2025)
    assert str(e.value) == "Electrolyser lifecycle reference file is missing"
    assert R.load_europe_technology_reference(PEM, 2030).technology == PEM


@pytest.mark.parametrize(
    "tech,year", [("onwind", 2030), (AEC, 2026), (PEM, 2045), ("", 2030)]
)
def test_unknown_selector_is_refused_with_the_selector(tech, year):
    with pytest.raises(DefaultsPackError) as e:
        R.load_electrolyser_lifecycle_boundary(tech, year)
    assert str(e.value) == f"No electrolyser lifecycle boundary for {tech} {year}"


# ── C4: every value keeps source, cell, edition and money year ───────────────


@pytest.mark.parametrize("tech", [AEC, PEM])
@pytest.mark.parametrize("year", [2025, 2030, 2035, 2040, 2050])
def test_every_value_cites_sheet_cell_hash_licence_and_money_year(tech, year):
    b = R.load_electrolyser_lifecycle_boundary(tech, year)
    col = {2025: "C", 2030: "D", 2035: "E", 2040: "F", 2050: "G"}[year]
    assert (
        b.source_hash
        == "07ac3ef166883591a438e739ac69c7768b5419964abdd43e668130bd7a55ffee"
    )
    assert b.source_url == "https://ens.dk/media/6444/download"
    assert b.licence == "CC-BY-4.0" and "No endorsement is implied" in b.attribution
    assert b.source_sheet == ("80 AEC 100 MW" if tech == AEC else "80 PEMEC 100 MW")
    assert b.currency_year == 2025
    for v in b.cells.values():
        assert (
            v.cell.startswith(col)
            and v.label_cell.startswith("B")
            and v.label
            and v.unit
        )
