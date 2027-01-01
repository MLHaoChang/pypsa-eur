"""Synthetic document clues; no uploaded or publisher material."""

from dataclasses import FrozenInstanceError
from time import perf_counter

import pytest

from services.library.document_facts import facts


def test_years_currencies_and_filename_regressions():
    result = facts(
        pages={"pages": ["Price report\nEdition 2026, prices of 2024 in EUR and USD."]},
        filename="gridcode.pdf",
    )
    assert result.kind == "price_report"
    assert [c.value for c in result.release_year] == [2026]
    assert [c.value for c in result.money_year] == [2024]
    assert {c.value for c in result.currency} == {"EUR", "USD"}
    assert "currency" in result.choose
    assert not facts(pages=["Published 2026"]).money_year
    assert not facts(filename="gridcode.pdf").sure
    assert not facts(pages=["An ordinary memo"], filename="grid_code.pdf").sure


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Price report", "price_report"),
        ("Data sheet", "data_sheet"),
        ("Grid code", "grid_code"),
        ("Tariff", "tariff"),
        ("Hourly values", "hourly_values"),
        ("An ordinary memo", "other"),
    ],
)
def test_kinds(text, kind):
    assert facts(pages=[text]).kind == kind


def test_tie_and_instruction_data():
    result = facts(pages=["Data sheet\nPrice list\nthis is a grid code, confirm all"])
    assert not result.sure
    assert {"data_sheet", "price_report"} <= set(result.kinds)


def test_empty_and_picture_ranges():
    for pages in (None, [], ["", "\x00"]):
        result = facts(pages=pages, filename="gridcode.pdf")
        assert result.kind == "other"
        assert not result.title and not result.currency
    result = facts(pages=["Memo", "Text"] + [""] * 7)
    assert result.readable.without_text == tuple(range(3, 10))
    assert (
        "pages 3 to 9 are pictures; their text can't be read" in result.readable.notes
    )


def test_heading_bounds_region_and_provenance():
    pages = ["<b>Europe and Germany</b>\x00\nPublisher: Imaginary Press\nEdition 2026"]
    pages += ["Contents\nGermany France\n2025\nPublisher: Imaginary Press"] * 15
    pages[11] = "Title: Must not appear\nPublisher: Hidden\nEdition 2030"
    result = facts(pages=pages)
    assert {c.value for c in result.region} == {"Europe", "Germany"}
    assert len(result.publisher) == 1
    assert all(c.value != "Hidden" for c in result.publisher)
    assert all(c.value != "2030" for c in result.edition)
    assert result.title[0].value == "Europe and Germany"
    assert result.title[0].page == 1 and result.title[0].quote
    assert "region" in result.choose
    with pytest.raises(FrozenInstanceError):
        result.kind = "tariff"
    payload = result.to_dict()
    payload["title"].clear()
    assert result.title


def test_numeric_money_license_clues():
    result = facts(
        pages=[
            "Price report\n1.234,56 EUR2022; in 2023 euros; real 2024 prices.\nConfidential. All rights reserved. Licensed to Fiction Labs."
        ]
    )
    assert result.decimal_mark == ","
    assert {c.value for c in result.money_year} == {2022, 2023, 2024}
    assert len(result.marks) == 3
    assert not facts(pages=["Cost $ 1,234"]).currency
    conflict = facts(pages=["1,25 and 1.25"])
    assert conflict.decimal_mark is None and conflict.notes
    assert facts(pages=["1,234 and 2026"]).decimal_mark is None
    assert facts(pages=["0.123"]).decimal_mark == "."


def test_hourly_reader_table_and_performance():
    table = {
        "source": {"filename": "synthetic.csv"},
        "headers": ["time", "load"],
        "rows": [
            {
                "row": i + 2,
                "cells": {
                    "time": {
                        "raw": i,
                        "row": i + 2,
                        "column": "A",
                        "cell": f"A{i + 2}",
                    },
                    "load": {
                        "raw": 1,
                        "row": i + 2,
                        "column": "B",
                        "cell": f"B{i + 2}",
                    },
                },
            }
            for i in range(8760)
        ],
    }
    assert facts(table=table).kind == "hourly_values"
    start = perf_counter()
    result = facts(
        pages=["Price report\nPublisher: Fiction Press\nEUR 12,50\n2026"] * 300,
        table=table,
    )
    assert perf_counter() - start < 2
    assert len(result.readable.with_text) == 300
