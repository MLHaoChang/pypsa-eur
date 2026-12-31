# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

from dataclasses import replace
from time import perf_counter

import pytest

from services.compare.many import Column, Figure, comparable, rank, table, to_rows


BASIS = {"hours": 8760, "years": [2030, 2040], "way": "joint", "money_year": 2025}
COST = "cost/total"
SIZE = "size/Battery 1/2030"
CHECK = "check/short circuit"


def column(id, figures, *, state="up_to_date", **basis):
    return Column(id, id.title(), state, BASIS | basis, figures)


def row(result, key):
    return next(item for item in result.rows if item.key == key)


def test_every_numeric_difference_uses_the_selected_base():
    def figures(cost, verdict):
        return {
            COST: Figure(cost, "k€", "Cost", "Total cost", "lower"),
            CHECK: Figure(verdict, "", "Grid checks", "Short circuit"),
        }

    base = column("base", figures(1250.0, "pass"))
    first = column("first", figures(1100.0, "pass"))
    second = column("second", figures(1500.0, "fail"))
    result = table([first, base, second], base_id="base")
    assert [item.id for item in result.columns] == ["base", "first", "second"]

    costs = row(result, COST).cells
    # Relative to 1,250 k€, 1,100 k€ saves 150 k€. That saving is 12% of 1,250 k€.
    assert (costs["first"].value, costs["first"].unit) == (1100.0, "k€")
    assert (costs["first"].diff_abs, costs["first"].diff_pct) == (-150.0, -12.0)
    # 1,500 k€ costs 250 k€ more than the base, exactly one fifth more.
    assert (costs["second"].diff_abs, costs["second"].diff_pct) == (250.0, 20.0)
    assert (costs["base"].diff_abs, costs["base"].diff_pct) == (None, None)

    checks = row(result, CHECK).cells
    assert (checks["first"].reason, checks["second"].reason) == ("same", "differs")
    assert (checks["second"].diff_abs, checks["second"].diff_pct) == (None, None)
    reordered = table([second, first, base], base_id="base")
    assert {item.key: item.cells for item in reordered.rows} == {
        item.key: item.cells for item in result.rows
    }


@pytest.mark.parametrize(
    ("base_value", "other_value", "difference", "percent"),
    [
        (0, 4.5, 4.5, None),
        (-100.0, -75.0, 25.0, -25.0),
        (3.0, 4.0, 1.0, 33.33333333333333),
    ],
)
def test_zero_negative_base_and_full_precision(
    base_value, other_value, difference, percent
):
    base = column("base", {SIZE: Figure(base_value, "MW", "Sizes", "Battery power")})
    other = column("other", {SIZE: Figure(other_value, "MW", "Sizes", "Battery power")})
    cell = row(table([base, other], base_id="base"), SIZE).cells["other"]
    assert cell.diff_abs == difference
    assert cell.diff_pct == percent


def test_row_union_preserves_first_seen_groups_and_order_within_group():
    cost = Figure(1, "k€", "Cost", "Cost", "lower")
    size = Figure(2, "MW", "Sizes", "Size", "higher")
    check = Figure("pass", "", "Checks", "Check")
    base = column("base", {"x": size, "y": cost, "z": size})
    first = column("first", {"z": replace(size, label="Other"), "a": check, "b": cost})
    second = column("second", {"c": check, "d": size, "b": cost})
    result = table([first, second, base], base_id="base")
    assert [(item.group, item.key, item.label) for item in result.rows] == [
        ("Sizes", "x", "Size"),
        ("Sizes", "z", "Size"),
        ("Sizes", "d", "Size"),
        ("Cost", "y", "Cost"),
        ("Cost", "b", "Cost"),
        ("Checks", "a", "Check"),
        ("Checks", "c", "Check"),
    ]
    assert row(result, "d").cells["base"].reason == "not in this scenario"
    assert "not in" in row(result, "d").cells["second"].reason
    reordered = table([second, base, first], base_id="base")
    assert {item.key: item.cells for item in reordered.rows} == {
        item.key: item.cells for item in result.rows
    }


def test_only_differing_hides_agreement_and_keeps_missing_equal_or_incompatible_rows():
    size = Figure(0, "MW", "Sizes", "Size", "higher")
    check = Figure("pass", "", "Checks", "Check")
    base = column(
        "base",
        {
            "same number": size,
            "same text": check,
            "absent": size,
            "blank": size,
            "wrong unit": size,
            "different text": check,
            "different number": size,
            "different kind": size,
        },
    )
    other = column(
        "other",
        {
            "same number": size,
            "same text": check,
            "blank": replace(size, value=None),
            "wrong unit": replace(size, unit="kW"),
            "different text": replace(check, value="fail"),
            "different number": replace(size, value=0.001),
            "different kind": replace(size, value="none"),
        },
    )

    result = table([base, other], base_id="base", only_differing=True)
    assert {item.key for item in result.rows} == {
        "absent",
        "blank",
        "wrong unit",
        "different text",
        "different number",
        "different kind",
    }
    missing = row(result, "absent").cells["other"]
    assert (missing.value, missing.diff_abs, missing.diff_pct, missing.reason) == (
        None,
        None,
        None,
        "not in this scenario",
    )
    blank = row(result, "blank").cells["other"]
    assert (blank.value, blank.diff_abs, blank.diff_pct) == (None, None, None)
    assert "no value" in blank.reason
    incompatible = row(result, "wrong unit").cells["other"]
    assert (incompatible.value, incompatible.unit) == (0, "kW")
    assert (incompatible.diff_abs, incompatible.diff_pct) == (None, None)
    assert "unit" in incompatible.reason
    mixed = row(result, "different kind").cells["other"]
    assert (mixed.diff_abs, mixed.diff_pct) == (None, None)
    assert "text" in mixed.reason


@pytest.mark.parametrize(
    ("state", "reason"),
    [("out_of_date", "out of date"), ("no_result", "no result"), ("failed", "failed")],
)
def test_either_scenario_state_blocks_differences_and_keeps_the_row(state, reason):
    figures = {COST: Figure(100, "k€", "Costs", "Total cost", "lower")}
    base = column("base", figures)
    other = column("other", figures, state=state)
    for base_id in ("base", "other"):
        result = table([base, other], base_id=base_id, only_differing=True)
        cell = row(result, COST).cells["other" if base_id == "base" else "base"]
        assert (cell.value, cell.diff_abs, cell.diff_pct) == (100, None, None)
        assert reason in cell.reason
        if base_id == "other":
            assert "base" in cell.reason


def test_hours_years_and_way_mark_cost_and_energy_but_leave_power_comparable():
    def figures(value):
        return {
            "arbitrary price": Figure(value, "MEUR", "Financial KPIs", "Cost", "lower"),
            "arbitrary energy": Figure(
                value, "GWh", "Dispatch by source", "Energy", "higher"
            ),
            SIZE: Figure(value, "MW", "Sizes", "Power", "higher"),
        }

    base = column("base", figures(3))
    other = column("other", figures(4), hours=4380, years=[2030], way="sequential")
    reasons = comparable(base, other)
    assert len(reasons) == 3
    assert all(word in " ".join(reasons) for word in ("hours", "years", "planning"))
    result = table([base, other], base_id="base")
    for key in ("arbitrary price", "arbitrary energy"):
        cell = row(result, key).cells["other"]
        assert (cell.value, cell.diff_abs, cell.diff_pct) == (4, None, None)
        assert all(reason in cell.reason for reason in reasons)
    assert row(result, SIZE).cells["other"].diff_abs == 1


def test_money_year_applies_to_cost_even_for_non_currency_units():
    figures = {
        "1": Figure(6, "%", "Money", "Return", "higher"),
        "2": Figure(6, "units", "Energy", "Energy", "higher"),
    }
    base = column("base", figures)
    other = column("other", figures, money_year=2020)
    assert comparable(base, base) == []
    reasons = comparable(base, other)
    assert len(reasons) == 1
    assert "money year" in reasons[0]
    result = table([base, other], base_id="base", only_differing=True)
    assert [item.key for item in result.rows] == ["1"]
    assert reasons[0] in row(result, "1").cells["other"].reason


def test_missing_basis_is_unknown_even_on_both_columns():
    figures = {
        COST: Figure(10, "EUR/MWh", "Dispatch", "Price"),
        "energy": Figure(10, "MWh", "Dispatch", "Energy"),
        SIZE: Figure(10, "MW", "Sizes", "Power"),
    }
    base = Column(
        "base", "Base", "up_to_date", {"years": [2030], "way": "joint"}, figures
    )
    other = Column(
        "other", "Other", "up_to_date", base.basis | {"money_year": 2025}, figures
    )
    reasons = comparable(base, other)
    assert len(reasons) == 2
    assert all(word in " ".join(reasons) for word in ("missing", "hours", "money year"))
    result = table([base, other], base_id="base", only_differing=True)
    assert [item.key for item in result.rows] == [COST, "energy"]
    assert "money year" in row(result, COST).cells["other"].reason
    assert "money year" not in row(result, "energy").cells["other"].reason


def test_ranking_ties_follow_input_order_and_ineligible_values_are_last():
    def figures(value, unit="k€"):
        return {
            COST: Figure(value, unit, "Cost", "Total cost", "lower"),
            "yield": Figure(value, unit, "Cost", "Yield", "higher"),
            CHECK: Figure("pass", "", "Checks", "Check"),
        }

    columns = [
        column("missing", {}),
        column("tied", figures(100)),
        column("lowest", figures(75)),
        column("base", figures(100)),
        column("stale", figures(15), state="out_of_date"),
        column("units", figures(12, "€")),
        column("basis", figures(11), hours=4380),
        column("highest", figures(200)),
    ]
    result = table(columns, base_id="base")
    assert rank(result, COST) == [
        "lowest",
        "tied",
        "base",
        "highest",
        "missing",
        "stale",
        "units",
        "basis",
    ]
    assert rank(result, "yield") == [
        "highest",
        "tied",
        "base",
        "lowest",
        "missing",
        "stale",
        "units",
        "basis",
    ]
    with pytest.raises(ValueError, match=CHECK):
        rank(result, CHECK)
    with pytest.raises(ValueError, match="unknown row"):
        rank(result, "unknown row")


def test_scenario_only_row_can_rank_available_values():
    first_size = Figure(8, "MW", "Sizes", "Battery power", "higher")
    base = column("base", {})
    first = column("first", {SIZE: first_size})
    second = column("second", {SIZE: replace(first_size, value=12)})
    result = table([first, base, second], base_id="base", only_differing=True)
    assert rank(result, SIZE) == ["second", "first", "base"]
    assert row(result, SIZE).cells["first"].diff_abs is None


def test_export_has_base_first_and_keeps_numbers_and_unavailable_values():
    base = column("base", {COST: Figure(1250, "k€", "Cost", "Total cost", "lower")})
    first = column("first", {COST: Figure(1100, "k€", "Cost", "Total cost", "lower")})
    second = column("second", {COST: Figure(1500, "€", "Cost", "Total cost", "lower")})
    third = column("third", {})
    assert to_rows(table([first, base, second, third], base_id="base")) == [
        [
            "Label",
            "Unit",
            "Base",
            "First",
            "First difference",
            "First difference (%)",
            "Second",
            "Second difference",
            "Second difference (%)",
            "Third",
            "Third difference",
            "Third difference (%)",
        ],
        [
            "Total cost",
            "Base (k€), First (k€), Second (€)",
            1250,
            1100,
            -150,
            -12,
            1500,
            None,
            None,
            None,
            None,
            None,
        ],
    ]
    assert to_rows(table([base, first], base_id="base"))[1][1] == "k€"


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_input_reports_the_row_key_even_if_stale(value):
    base = column("base", {})
    other = column(
        "other", {SIZE: Figure(value, "MW", "Sizes", "Size")}, state="out_of_date"
    )
    with pytest.raises(ValueError, match=SIZE):
        table([base, other], base_id="base", only_differing=True)


def test_missing_base_and_duplicate_ids_are_refused():
    base = column("base", {})
    with pytest.raises(ValueError, match="unknown base"):
        table([base], base_id="unknown base")
    with pytest.raises(ValueError, match="base"):
        table([base, base], base_id="base")


def test_unknown_result_state_names_the_offending_column():
    columns = [column("base", {}), column("other", {}, state="running")]
    with pytest.raises(ValueError, match="other.*running"):
        table(columns, base_id="base")


def test_twenty_columns_and_three_hundred_rows_take_under_two_seconds():
    columns = [
        column(
            f"scenario-{i}",
            {
                f"{group}/{j}": Figure(
                    float(j + i), unit, group, f"Figure {j}", "lower"
                )
                for group, unit in [("Cost", "k€"), ("Energy", "MWh"), ("Sizes", "MW")]
                for j in range(100)
            },
        )
        for i in range(20)
    ]
    start = perf_counter()
    result = table(columns, base_id="scenario-0")
    assert perf_counter() - start < 2.0
    assert len(result.rows) == 300
    assert len(result.columns) == 20
    assert row(result, "Energy/99").cells["scenario-19"].diff_abs == 19.0


@pytest.mark.parametrize("state", ["no_result", "failed", "out_of_date"])
def test_unavailable_base_leaves_current_peer_ranking_possible(state):
    power = Figure(12, "MW", "Sizes", "Power", "lower")
    base_figures = (
        {} if state == "no_result" else {SIZE: replace(power, value=1, unit="kW")}
    )
    base = column("base", base_figures, state=state)
    high = column("high", {SIZE: power})
    low = column("low", {SIZE: replace(power, value=5)})
    result = table([base, high, low], base_id="base")
    assert rank(result, SIZE) == ["low", "high", "base"]
    assert row(result, SIZE).cells["low"].diff_abs is None
    assert "base scenario" in row(result, SIZE).cells["low"].reason


def test_without_usable_base_ranking_checks_unit_and_basis_against_current_peer():
    cost = Figure(100, "k€", "Costs", "Total cost", "lower")
    base = column("base", {}, state="no_result", hours=None)
    reference = column("reference", {COST: cost})
    best = column("best", {COST: replace(cost, value=80)})
    wrong_basis = column("hours", {COST: replace(cost, value=50)}, hours=4380)
    wrong_unit = column("units", {COST: replace(cost, value=25, unit="€")})
    stale = column("stale", {COST: replace(cost, value=10)}, state="out_of_date")
    result = table(
        [base, stale, reference, wrong_basis, wrong_unit, best], base_id="base"
    )
    assert rank(result, COST) == [
        "best",
        "reference",
        "base",
        "stale",
        "hours",
        "units",
    ]


@pytest.mark.parametrize(
    "currency", ["NOK", "SEK", "DKK", "PLN", "CZK", "HUF", "RON", "NZD", "BGN"]
)
@pytest.mark.parametrize("scale", ["", "k", "M"])
def test_native_currency_units_trigger_cost_basis_checks(currency, scale):
    cost = Figure(100, f"{scale}{currency}", "Financial KPIs", "Purchase cost", "lower")
    base = column("base", {COST: cost})
    other = column("other", {COST: replace(cost, value=95)}, hours=4380)
    cell = row(table([base, other], base_id="base"), COST).cells["other"]
    assert (cell.diff_abs, cell.diff_pct) == (None, None)
    assert "different hours" in cell.reason


@pytest.mark.parametrize(("before", "after"), [(1e-308, 1e308), (-1e308, 1e308)])
def test_overflowing_differences_name_the_row(before, after):
    power = Figure(before, "MW", "Sizes", "Power")
    base = column("base", {SIZE: power})
    other = column("other", {SIZE: replace(power, value=after)})
    with pytest.raises(ValueError, match=SIZE):
        table([base, other], base_id="base")
