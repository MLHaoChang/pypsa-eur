# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The Danish electrolyser reference is in 2025 money (library review T4).

The fuels workbook's Intro sheet says: "All cost data is in 2020 EURO. Except the chapters on pyrolysis
and electrolysis which are in 2025 EURO". The ten AEC and PEM entries were labelled 2020. No price changes.
"""

from __future__ import annotations

import json
import pathlib

import pytest

from services.finance.money_year import in_money_of
from services.library import europe_reference as R

DATA = pathlib.Path(R.__file__).parent / "reference_data"
ELECTROLYSIS = ("electrolysis-aec-100mw", "electrolysis-pem-100mw")
YEARS = (2025, 2030, 2035, 2040, 2050)


def _entries(name: str) -> list[dict]:
    return json.loads((DATA / name).read_text(encoding="utf-8"))["entries"]


def test_exactly_the_ten_electrolysis_entries_moved_to_2025():
    by_year: dict[int, set] = {}
    for e in _entries("eu-dea-2026-08.json"):
        by_year.setdefault(e["currency_year"], set()).add(
            (e["technology"], e["projection_year"])
        )
    assert {t for t, _ in by_year[2020]} == {"onwind"} and len(by_year[2020]) == 4
    assert {(t, y) for t in ELECTROLYSIS for y in YEARS} <= by_year[2025]
    assert {t for t, _ in by_year[2025]} == {
        *ELECTROLYSIS,
        "solar-utility",
        "solar-rooftop-commercial",
    }
    assert set(by_year) == {2020, 2025}


def test_the_lifecycle_file_states_2025_money_on_every_row_and_in_every_money_unit():
    rows = _entries("eu-dea-2026-08-h2-lifecycle.json")
    assert {(e["technology"], e["projection_year"]) for e in rows} == {
        (t, y) for t in ELECTROLYSIS for y in YEARS
    }
    for e in rows:
        assert e["currency_year"] == 2025
        units = [c["unit"] for c in e["cells"].values() if "EUR" in c["unit"]]
        assert len(units) == 4 and all(u == "EUR2025/kW total input_e" for u in units)


@pytest.mark.parametrize("technology", ELECTROLYSIS)
def test_the_loaders_hand_out_2025_and_the_price_as_before(technology):
    ref = R.load_europe_technology_reference(technology, 2030)
    assert ref.currency_year == 2025 and ref.currency == "EUR"
    assert (
        R.load_electrolyser_lifecycle_boundary(technology, 2030).currency_year == 2025
    )
    assert R.load_europe_technology_reference("onwind", 2030).currency_year == 2020


def test_the_alkaline_price_is_the_workbooks_cell_and_is_no_longer_raised_by_five_years():
    """Sheet '80 AEC 100 MW', row 27, 2030: 989.57 EUR per kW of input. A case in 2025 money at 2 % a year
    raised it to 1,092.57 while the record said 2020; now it stays."""
    row = next(
        e
        for e in _entries("eu-dea-2026-08-h2-lifecycle.json")
        if (e["technology"], e["projection_year"]) == ("electrolysis-aec-100mw", 2030)
    )
    price = row["cells"]["investment_eur_per_kw_input"]["value"]
    assert price == pytest.approx(989.5695, abs=1e-3)
    assert in_money_of(price, 2020, 2025, 0.02) == pytest.approx(
        1092.565, abs=1e-2
    )  # before
    assert in_money_of(price, row["currency_year"], 2025, 0.02) == price  # after


@pytest.mark.parametrize(
    "name", ["eu-dea-2026-08.json", "eu-dea-2026-08-h2-lifecycle.json"]
)
def test_each_file_says_what_was_corrected(name):
    said = json.loads((DATA / name).read_text(encoding="utf-8"))["modifications"]
    assert "2026-12-31" in said and "2025" in said and "electrolysis" in said


def test_no_shipped_template_reads_the_reference():
    templates = pathlib.Path(R.__file__).parents[2] / "project_templates"
    hits = [
        p.name
        for p in templates.rglob("*")
        if p.suffix in (".py", ".json") and "eu-dea" in p.read_text("utf-8")
    ]
    assert hits == []
