# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The sentences about costs in another money year or currency (UX's words), and the rows of the files."""

from __future__ import annotations

import pytest

from services.finance import money_text as T
from services.finance.export_xlsx import _money_conversion_rows


def _kept(
    asset,
    reason="other_currency",
    price=500.0,
    per="per kW",
    item="investment",
    currency="GBP",
    **over,
):
    return {"asset": asset, "item": item, "period": None, "amount": 1e6, "currency": currency, "money_year": 2024,
            "reason": reason, "price": price, "price_per": per, **over}  # fmt: skip


def _block(kept=(), converted=()):
    return {"to_year": 2030, "currency": "EUR", "rate": 0.02 if converted else None, "assumed": bool(converted),
            "sized_as_recorded": bool(converted), "converted": list(converted), "kept": list(kept)}  # fmt: skip


WIND = {"asset": "wind_farm", "item": "investment", "period": None, "amount": 1e6, "currency": "EUR",
        "money_year": 2025, "converted": 1104080.8, "year_from_investment": False}  # fmt: skip


def test_one_asset_in_another_currency():
    assert T.other_currency(_block([_kept("Genset_1")])) == (
        "“Genset 1” has its cost in GBP, but this case is in EUR. The app does not convert currencies, so "
        "500 GBP per kW counts as 500 EUR per kW. Enter the cost in EUR."
    )


def test_one_asset_with_two_prices_and_one_without_a_unit_price():
    two = [
        _kept("bess", price=300.0, item="power"),
        _kept("bess", price=200.0, per="per kWh", item="energy"),
    ]
    assert "so 300 GBP per kW and 200 GBP per kWh count as 300 EUR per kW and 200 EUR per kWh. Enter the costs" in \
        T.other_currency(_block(two))  # fmt: skip
    # The same yearly upkeep in every period is one price.
    assert (
        T.other_currency(
            _block([_kept("a", period="2030"), _kept("a", period="2040")])
        ).count("500 GBP")
        == 1
    )
    assert "so the amount counts as if it were in EUR. Enter" in T.other_currency(
        _block([_kept("a", price=None)])
    )


@pytest.mark.parametrize("count,said", [(2, "“G1” (500 GBP per kW) and “G2”"), (5, " and “G5” (500 GBP per kW)."),
                                        (6, "“G5” (500 GBP per kW) and 1 more.")])  # fmt: skip
def test_several_assets_in_another_currency(count, said):
    block = _block([_kept(f"G{i}") for i in range(1, count + 1)])
    text = T.other_currency(block)
    assert text.startswith(f"{count} assets have their cost in another currency than this case (EUR). The app does "
                           "not convert currencies, so each amount counts as if it were in EUR. Enter these")  # fmt: skip
    assert said in text
    assert f"“G{count}”" in T.other_currency(
        block, every=True
    )  # the files name them all


def test_no_warning_without_another_currency():
    assert T.other_currency(_block([_kept("a", reason="no_money_year")])) is None


def test_title_lead_and_kept_words():
    done = _block(converted=[WIND])
    assert T.title(done) == "Costs converted to 2030 EUR"
    assert T.lead(done) == (
        "These costs were recorded in another year's money. The case converts them at its capex escalation of "
        "2 % a year. The converted costs are assumed. The sizing used the recorded costs."
    )
    assert "at the default capex escalation of 2 % a year" in T.lead(
        done, default_rate=True
    )
    assert "sizing" not in T.lead({**done, "sized_as_recorded": False})
    only = _block([_kept("bess", reason="no_money_year", item="power")])
    assert (T.title(only), T.lead(only)) == ("Costs used as recorded", None)
    assert T.kept(only["kept"][0]) == "bess, power part: no money year is recorded"
    assert T.kept(_kept("wind_farm"), 2030) == (
        "wind farm, investment: priced in GBP, so it is not converted to 2030 money"
    )
    assert (
        T.kept(_kept("wind_farm"))
        == "wind farm, investment: priced in GBP, so it is not converted"
    )
    assert (
        T.kept(_kept("w", "no_currency"))
        == "w, investment: no currency is recorded, so it is not converted"
    )
    assert T.kept(_kept("w", "no_case_year", item="fixed_om", period="2030")) == (
        "w, yearly fixed O&M (2030): the case states no “Currency year”, so it is not converted"
    )


def test_refusals_open_with_the_field_and_say_what_to_enter():
    two = [("wind_farm", 2025), ("bess", 2025), ("bess", 2020)]
    assert T.refuse_no_rate(two, 2030) == (
        "Escalation capex: enter a rate, or 0 for none. The costs of “wind farm” and “bess” are in 2020 and 2025 "
        "money, and the case converts them to its 2030 money at this rate."
    )
    assert T.refuse_real_basis([("bess", 2025)], 2030) == (
        "Price basis: choose nominal, or enter the costs in 2030 money. The cost of “bess” is in 2025 money, and "
        "a case in real prices has no rate to convert it."
    )
    assert T.refuse_after_base_year(two[:2], 2031, 2030) == (
        "Currency year: enter 2030 or earlier. 2031 is after the case's base year, 2030, so the price rise would "
        "count twice for the costs of “wind farm” and “bess”, which are in 2025 money."
    )
    one = [("wind_farm", 2025)]
    assert T.refuse_no_rate(one, 2030) == (
        "Escalation capex: enter a rate, or 0 for none. The cost of “wind farm” is in 2025 money, and the case "
        "converts it to its 2030 money at this rate."
    )
    assert T.refuse_after_base_year(one, 2031, 2030).endswith(
        "count twice for the cost of “wind farm”, which is in 2025 money."
    )
    six = T.refuse_no_rate([(f"a{i}", 2025) for i in range(6)], 2030)
    assert "“a4” and 1 more are in 2025 money" in six and "a5" not in six


@pytest.mark.parametrize("v,said", [(500.0, "500"), (1234.5, "1,234.5"), (1250000.0, "1,250,000"), (0.0123, "0.0123"),
                                    (0.0, "0"), (100.0, "100")])  # fmt: skip
def test_numbers(v, said):
    assert T.number(v) == said


@pytest.mark.parametrize("r,said", [(0.02, "2 %"), (0.025, "2.5 %"), (0.0, "0 %"), (-0.5, "-50 %"), (1e6, "100,000,000 %"),
                                    (1e-7, "0.00001 %"), (1e300, "more than 1,000,000,000,000 %")])  # fmt: skip
def test_a_rate_is_written_out(r, said):
    assert T.rate(r) == said


def test_the_workbook_rows():
    fom = {
        **WIND,
        "item": "fixed_om",
        "amount": 2e4,
        "converted": 22081.616,
        "year_from_investment": True,
    }
    rows = _money_conversion_rows(
        {"money_conversion": _block([_kept(f"G{i}") for i in range(6)], [WIND, fom])}
    )
    assert rows[0][0] == "Warning: currency" and "“G5”" in rows[0][1]
    assert rows[1] == ["Costs converted to 2030 EUR", T.lead(_block(converted=[WIND]))]
    assert rows[2] == ["Converted cost (assumed)",
                       "wind farm, investment: 1,000,000 EUR in 2025 money, 1,104,080.8 EUR in 2030 money"]  # fmt: skip
    assert rows[3][1] == ("wind farm, yearly fixed O&M: 20,000 EUR per year in 2025 money, 22,081.62 EUR per year in "
                          "2030 money (2025, taken from its investment cost)")  # fmt: skip
    assert [r[0] for r in rows[4:]] == ["Cost used as recorded"] * 6
    assert rows[4][1].endswith("so it is not converted to 2030 money")
    assert _money_conversion_rows({}) == []
