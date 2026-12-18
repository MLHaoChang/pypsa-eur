# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Exact card line for every derived formula (AA 53 PR4, GK B 83 ruling b).

Distinct operand values make an order swap fail.
"""

from harness import derived

PUB = {
    "a": (7.0, "MW", None),
    "b": (3.0, "MW", None),
    "c": (2.0, "MW", None),
    "p": (40.0, "%", None),
    "q": (25.0, "%", None),
}


def entry(id, formula_id, operands, value, unit):
    return {
        "id": id,
        "kind": "derived",
        "formula_id": formula_id,
        "operands": operands,
        "value": value,
        "unit": unit,
    }


def one(formula_id, operands, value, unit):
    return derived.lines([entry("d", formula_id, operands, value, unit)], PUB)[0]


def test_difference():
    assert one("difference/1", ["a", "b"], 4.0, "MW") == (
        "Difference: 7 MW minus 3 MW is 4 MW."
    )


def test_sum():
    assert one("sum/1", ["a", "b", "c"], 12.0, "MW") == (
        "Sum: 7 MW plus 3 MW plus 2 MW is 12 MW."
    )


def test_percent_change_reads_from_base_to_new():
    assert one("percent_change/1", ["a", "b"], 133.3333, "%") == (
        "Percent change: from 3 MW to 7 MW is 133.3 %."
    )


def test_percentage_point_delta():
    assert one("percentage_point_delta/1", ["p", "q"], 15.0, "pp") == (
        "Change in percentage points: 40 % minus 25 % is 15 percentage points."
    )


def test_share():
    assert one("share_percent/1", ["c", "a"], 28.5714, "%") == (
        "Share: 2 MW of 7 MW is 28.57 %."
    )


def test_unit_convert():
    assert one("unit_convert/1", ["a"], 7000.0, "kW") == (
        "Unit conversion: 7 MW is 7,000 kW."
    )


def test_unknown_formula_falls_back():
    assert one("scale/9", ["a"], 7.0, "MW") == "Derived result: 7 MW."


def test_later_entry_reads_an_earlier_derived_value():
    lines = derived.lines(
        [
            entry("d1", "difference/1", ["a", "b"], 4.0, "MW"),
            entry("d2", "sum/1", ["d1", "c"], 6.0, "MW"),
        ],
        PUB,
    )
    assert lines[1] == "Sum: 4 MW plus 2 MW is 6 MW."


def test_no_formula_id_or_raw_repr_on_the_card():
    text = one("difference/1", ["a", "b"], 4.123456789, "MW")
    assert "difference/1" not in text and "4.123456789" not in text


def test_a_missing_operand_falls_back_for_every_kind():
    for formula_id, operands in [
        ("difference/1", ["a", "gone"]),
        ("sum/1", ["gone"]),
        ("percent_change/1", ["a", "gone"]),
        ("percentage_point_delta/1", ["p", "gone"]),
        ("share_percent/1", ["gone", "a"]),
        ("unit_convert/1", ["gone"]),
    ]:
        assert one(formula_id, operands, 1.0, "MW") == "Derived result: 1 MW."


def test_an_unknown_formula_with_two_operands_falls_back():
    assert one("ratio/1", ["a", "b"], 2.0, "MW") == "Derived result: 2 MW."
