# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A cost applied from the Danish reference before its electrolysis money year was corrected (library review T4).

The file's pin moved with the correction. A wind or solar cost applied under the earlier pin is today's entry and
reads fresh. An electrolyser cost applied under it still records 2020: it says so where the cost is shown and in
the investment case, and nothing stored is changed until the user applies the reference again.
"""

from __future__ import annotations

import pytest

from services.finance import money_text
from services.library import europe_reference as R
from services.provenance_graph import money as M
from services.provenance_graph.types import Unrecorded
from services.results import case_money

OLD = "902258be6632a18b"  # the pin before the correction


def _stamp(technology: str, year: int, pin: str, money_year: int) -> dict:
    return {
        "status": "customised",
        "approved_by": "tester@example.com",
        "approved_at": "2026-10-21T10:00:00+00:00",
        "currency": "EUR",
        "currency_year": money_year,
        "source": f"eu-dea-2026-08#{pin}/{technology}@{year}",
    }


def _now() -> str:
    return R.load_europe_technology_reference("onwind", 2030).reference_hash[:16]


@pytest.mark.parametrize(
    "technology", ["electrolysis-aec-100mw", "electrolysis-pem-100mw"]
)
def test_an_electrolyser_cost_applied_under_the_old_pin_says_its_money_year_was_corrected(
    technology,
):
    entries = {"overnight_cost": _stamp(technology, 2030, OLD, 2020)}
    said = M._priced_with("Link", "overnight_cost", entries)
    assert isinstance(said, Unrecorded) and said.reason.startswith(
        M.MONEY_YEAR_CORRECTED
    )
    assert "labelled this price 2020 money, but its source says 2025" in said.reason
    assert (
        "The price is the same" in said.reason
        and "Apply it again to correct the year" in said.reason
    )


def test_fixed_upkeep_applied_with_it_says_the_same():
    stamp = _stamp("electrolysis-aec-100mw", 2030, OLD, 2020)
    said = M._priced_with(
        "Link", "fom_cost", {"overnight_cost": stamp, "fom_cost": dict(stamp)}
    )
    assert isinstance(said, Unrecorded) and said.reason.startswith(
        M.MONEY_YEAR_CORRECTED
    )


def _typed_over(stamp: dict) -> dict:
    """What ``provenance.mark_customised`` leaves when the user types over an applied reference: the
    source and the money year stay, the approval goes."""
    from services.asset_schema.provenance import _DROPPED_ON_EDIT

    assert "approved_at" in _DROPPED_ON_EDIT
    return {k: v for k, v in stamp.items() if k not in _DROPPED_ON_EDIT} | {
        "illustrative": False
    }


def test_a_price_the_user_typed_over_the_old_reference_is_not_called_out_of_date():
    """Second pass on #3605: "apply it again" would replace the user's own figure."""
    typed = _typed_over(_stamp("electrolysis-aec-100mw", 2030, OLD, 2020))
    assert (
        typed["source"].startswith("eu-dea-2026-08#" + OLD)
        and typed["currency_year"] == 2020
    )
    assert M.reference_money_years(typed) is None
    assert M._priced_with("Link", "overnight_cost", {"overnight_cost": typed}) is None


def test_applied_upkeep_beside_a_typed_investment_keeps_its_line_and_the_reverse():
    applied = _stamp("electrolysis-aec-100mw", 2030, OLD, 2020)
    typed = _typed_over(applied)
    said = M._priced_with(
        "Link", "fom_cost", {"overnight_cost": typed, "fom_cost": dict(applied)}
    )
    assert isinstance(said, Unrecorded) and said.reason.startswith(
        M.MONEY_YEAR_CORRECTED
    )
    assert (
        M._priced_with(
            "Link",
            "overnight_cost",
            {"overnight_cost": typed, "fom_cost": dict(applied)},
        )
        is None
    )
    # a typed upkeep beside an applied investment: the investment has the line, the upkeep has none
    entries = {"overnight_cost": dict(applied), "fom_cost": typed}
    assert M._priced_with("Link", "fom_cost", entries) is None
    assert isinstance(M._priced_with("Link", "overnight_cost", entries), Unrecorded)


def test_after_applying_again_nothing_is_said():
    entries = {"overnight_cost": _stamp("electrolysis-aec-100mw", 2030, _now(), 2025)}
    assert M._priced_with("Link", "overnight_cost", entries) is None


@pytest.mark.parametrize("technology", ["onwind", "solar-rooftop-commercial"])
def test_a_wind_or_roof_solar_cost_applied_under_the_old_pin_stays_fresh(technology):
    """Neither entry changed: on master + the new pin alone both read "from another release"."""
    year = 2020 if technology == "onwind" else 2025
    entries = {"overnight_cost": _stamp(technology, 2030, OLD, year)}
    assert M._priced_with("Generator", "overnight_cost", entries) is None
    assert M.reference_money_year_corrected(entries["overnight_cost"]) is None


def test_a_pin_this_build_does_not_know_is_still_another_release():
    entries = {"overnight_cost": _stamp("onwind", 2030, "0" * 16, 2020)}
    said = M._priced_with("Generator", "overnight_cost", entries)
    assert isinstance(said, Unrecorded) and "another release" in said.reason


def test_the_investment_case_marks_the_conversion_and_says_how_to_correct_it():
    old = case_money._stamp_money(_stamp("electrolysis-aec-100mw", 2030, OLD, 2020))
    assert (old.year, old.currency, old.note) == (
        2020,
        "EUR",
        "reference_year_corrected:2025",
    )
    again = case_money._stamp_money(
        _stamp("electrolysis-aec-100mw", 2030, _now(), 2025)
    )
    assert (again.year, again.note) == (2025, None)
    wind = case_money._stamp_money(_stamp("onwind", 2030, OLD, 2020))
    assert (wind.year, wind.note) == (2020, None)
    row = {
        "asset": "links:electrolyser",
        "item": "overnight",
        "amount": 989.57e6,
        "converted": 1092.57e6,
        "currency": "EUR",
        "money_year": 2020,
        "reference_year_corrected": True,
        "reference_right_year": 2025,
    }
    text = money_text.converted(row, 2025)
    assert (
        "The reference labelled this price 2020 money by mistake; its source says 2025, so the converted "
        "figure is wrong. Open the asset, compare with references and apply it again to correct the year"
        in text
    )
    from services.finance.report import _reference_year

    assert _reference_year(old.note) == {
        "reference_year_corrected": True,
        "reference_right_year": 2025,
    }
    assert _reference_year("year_from_investment") == {
        "reference_year_corrected": False,
        "reference_right_year": None,
    }
    assert "by mistake" not in money_text.converted(
        {**row, "reference_year_corrected": False}, 2025
    )
