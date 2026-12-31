# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

from dataclasses import replace
from time import perf_counter

import pytest

from services.compare.many import Column, Figure, comparable, rank, table, to_rows


BASIS = {
    "hours": 8760,
    "years": [2030, 2040],
    "way": "joint",
    "money_year": 2025,
    "currency": "EUR",
    "price_basis": "real",
    "analysis_years": 20,
    "discount_year": 2025,
}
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
            COST: Figure(cost, "k€", "Cost", "Total cost", "lower", kind="money"),
            CHECK: Figure(verdict, "", "Grid checks", "Short circuit", kind="other"),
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
    ("base_value", "other_value", "difference"),
    [(0, 4.5, 4.5), (-19_844_820, -24_460_982, -4_616_162), (-100.0, 50.0, 150.0)],
)
def test_nonpositive_base_keeps_amount_without_percent(
    base_value, other_value, difference
):
    figure = Figure(
        base_value,
        "EUR",
        "Money",
        "Net present value",
        kind="money",
        investment_case=True,
    )
    base = column("base", {COST: figure})
    other = column("other", {COST: replace(figure, value=other_value)})
    cell = row(table([base, other], base_id="base"), COST).cells["other"]
    assert cell.diff_abs == difference
    assert cell.diff_pct is None
    assert cell.reason == "no percent: the base is not above zero"


def test_positive_base_percent_retains_full_precision():
    base = column(
        "base", {SIZE: Figure(3.0, "MW", "Sizes", "Battery power", kind="other")}
    )
    other = column(
        "other", {SIZE: Figure(4.0, "MW", "Sizes", "Battery power", kind="other")}
    )
    cell = row(table([base, other], base_id="base"), SIZE).cells["other"]
    assert cell.diff_abs == 1.0
    assert cell.diff_pct == 33.33333333333333


def test_row_union_preserves_first_seen_groups_and_order_within_group():
    cost = Figure(1, "k€", "Cost", "Cost", "lower", kind="money")
    size = Figure(2, "MW", "Sizes", "Size", "higher", kind="other")
    check = Figure("pass", "", "Checks", "Check", kind="other")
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
    size = Figure(0, "MW", "Sizes", "Size", "higher", kind="other")
    check = Figure("pass", "", "Checks", "Check", kind="other")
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

    full = table([base, other], base_id="base", only_differing=False)
    assert row(full, "same number").cells["other"].diff_abs == 0
    assert row(full, "same text").cells["other"].reason == "same"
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
    figures = {COST: Figure(100, "k€", "Costs", "Total cost", "lower", kind="money")}
    base = column("base", figures)
    other = column("other", figures, state=state)
    for base_id in ("base", "other"):
        result = table([base, other], base_id=base_id, only_differing=True)
        cell = row(result, COST).cells["other" if base_id == "base" else "base"]
        assert (cell.value, cell.diff_abs, cell.diff_pct) == (100, None, None)
        assert reason in cell.reason
        if base_id == "other":
            assert "base" in cell.reason
            base_cell = row(result, COST).cells["other"]
            assert reason in base_cell.reason
            assert (base_cell.diff_abs, base_cell.diff_pct) == (None, None)


def test_hours_years_and_way_mark_cost_and_energy_but_leave_power_comparable():
    def figures(value):
        return {
            "arbitrary price": Figure(
                value, "MEUR", "Financial KPIs", "Cost", "lower", kind="money"
            ),
            "arbitrary energy": Figure(
                value, "GWh", "Dispatch by source", "Energy", "higher", kind="energy"
            ),
            SIZE: Figure(value, "MW", "Sizes", "Power", "higher", kind="other"),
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
        "1": Figure(
            6, "%", "Money", "Return", "higher", kind="rate", investment_case=True
        ),
        "2": Figure(6, "units", "Energy", "Energy", "higher", kind="energy"),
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
        COST: Figure(10, "EUR/MWh", "Dispatch", "Price", kind="money"),
        "energy": Figure(10, "MWh", "Dispatch", "Energy", kind="energy"),
        SIZE: Figure(10, "MW", "Sizes", "Power", kind="other"),
    }
    base = column("base", figures, hours=None, money_year=None)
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
            COST: Figure(value, unit, "Cost", "Total cost", "lower", kind="money"),
            "yield": Figure(value, unit, "Cost", "Yield", "higher", kind="money"),
            CHECK: Figure("pass", "", "Checks", "Check", kind="other"),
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
    first_size = Figure(8, "MW", "Sizes", "Battery power", "higher", kind="other")
    base = column("base", {})
    first = column("first", {SIZE: first_size})
    second = column("second", {SIZE: replace(first_size, value=12)})
    result = table([first, base, second], base_id="base", only_differing=True)
    assert rank(result, SIZE) == ["second", "first", "base"]
    assert row(result, SIZE).cells["first"].diff_abs is None


def test_export_has_base_first_and_keeps_numbers_and_unavailable_values():
    base = column(
        "base", {COST: Figure(1250, "k€", "Cost", "Total cost", "lower", kind="money")}
    )
    first = column(
        "first", {COST: Figure(1100, "k€", "Cost", "Total cost", "lower", kind="money")}
    )
    second = column(
        "second", {COST: Figure(1500, "€", "Cost", "Total cost", "lower", kind="money")}
    )
    third = column("third", {})
    header, data = to_rows(table([first, base, second, third], base_id="base"))
    assert header[:4] == ["Label", "Unit", "Base", "Base reason"]
    for index, name in enumerate(("First", "Second", "Third")):
        start = 4 + 4 * index
        assert header[start : start + 4] == [
            name,
            f"{name} difference",
            f"{name} difference (%)",
            f"{name} reason",
        ]
    assert data[0] == "Total cost"
    assert data[1] == ", ".join(
        f"{name} ({unit} [EUR, 2025 money year])"
        for name, unit in (("Base", "k€"), ("First", "k€"), ("Second", "€"))
    )
    assert data[2:8] == [1250, "base", 1100, -150, -12, None]
    assert data[8:12] == [1500, None, None, "different units"]
    assert data[12:] == [None, None, None, "not in this scenario"]
    assert (
        to_rows(table([base, first], base_id="base"))[1][1]
        == "k€ [EUR, 2025 money year]"
    )


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_input_reports_the_row_key_even_if_stale(value):
    base = column("base", {})
    other = column(
        "other",
        {SIZE: Figure(value, "MW", "Sizes", "Size", kind="other")},
        state="out_of_date",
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
                    float(j + i), unit, group, f"Figure {j}", "lower", kind=kind
                )
                for group, unit, kind in [
                    ("Cost", "k€", "money"),
                    ("Energy", "MWh", "energy"),
                    ("Sizes", "MW", "other"),
                ]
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
    power = Figure(12, "MW", "Sizes", "Power", "lower", kind="other")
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
    cost = Figure(100, "k€", "Costs", "Total cost", "lower", kind="money")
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
    "currency", "NOK SEK DKK PLN CZK HUF RON NZD BGN BRL MXN TRY".split()
)
@pytest.mark.parametrize("scale", ["", "k", "M"])
def test_native_currency_units_trigger_cost_basis_checks(currency, scale):
    cost = Figure(
        100,
        f"{scale}{currency}",
        "Financial KPIs",
        "Purchase cost",
        "lower",
        kind="money",
    )
    base = column("base", {COST: cost}, currency=currency)
    other = column(
        "other", {COST: replace(cost, value=95)}, hours=4380, currency=currency
    )
    cell = row(table([base, other], base_id="base"), COST).cells["other"]
    assert (cell.diff_abs, cell.diff_pct) == (None, None)
    assert "different hours" in cell.reason


@pytest.mark.parametrize(("before", "after"), [(1e-308, 1e308), (-1e308, 1e308)])
def test_overflowing_differences_name_the_row(before, after):
    power = Figure(before, "MW", "Sizes", "Power", kind="other")
    base = column("base", {SIZE: power})
    other = column("other", {SIZE: replace(power, value=after)})
    with pytest.raises(ValueError, match=SIZE):
        table([base, other], base_id="base")


def test_percentage_values_use_percentage_points_without_another_percentage():
    return_rate = Figure(6, "%", "Economics", "Rate of return", kind="rate")
    base = column("base", {"irr": return_rate})
    other = column("other", {"irr": replace(return_rate, value=9)})
    cells = row(table([base, other], base_id="base"), "irr").cells
    assert (cells["other"].value, cells["other"].unit) == (9, "%")
    assert cells["other"].diff_abs == 3
    assert cells["other"].diff_pct is None
    assert cells["other"].diff_unit == "percentage points"


@pytest.mark.parametrize(
    "unit",
    "¢/kWh ₱/MWh cents/kWh THB/MWh CLP ct/kWh cent/kWh p/kWh kr/MWh EUR_2025 EUR2025 EURk mEUR eur AED SAR ZAR BRL TRY EUR_2020/MWh".split(),
)
def test_explicit_money_kind_checks_year_regardless_of_unit(unit):
    figure = Figure(6, unit, "Output", "Levelised cost", kind="money")
    base = column("base", {COST: figure})
    other = column("other", {COST: replace(figure, value=9)}, money_year=2021)
    cell = row(table([base, other], base_id="base"), COST).cells["other"]
    assert (cell.value, cell.unit, cell.diff_abs, cell.diff_pct) == (
        9,
        unit,
        None,
        None,
    )
    assert cell.reason == "different money year"
    with pytest.raises(ValueError, match=COST):
        table(
            [column("bad", {COST: replace(figure, kind="other")}), base], base_id="base"
        )


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"currency": "CAD"}, "different currency"),
        ({"price_basis": "nominal"}, "different price basis"),
        ({"analysis_years": 25}, "different case length"),
        ({"discount_year": 2026}, "different discount year"),
        ({"currency": None}, "missing currency"),
        ({"currency": "$"}, "missing currency"),
        ({"price_basis": None}, "missing price basis"),
        ({"analysis_years": None}, "missing case length"),
        ({"discount_year": None}, "missing discount year"),
    ],
)
def test_investment_case_money_needs_currency_price_basis_case_length_and_discount_year(
    change, reason
):
    settings = dict(
        currency="USD", price_basis="real", analysis_years=20, discount_year=2025
    )
    npv = Figure(
        100,
        "$",
        "Money",
        "Net present value",
        "higher",
        kind="money",
        investment_case=True,
    )
    irr = Figure(
        6, "%", "Returns", "Rate of return", "higher", kind="rate", investment_case=True
    )
    base = column("base", {COST: npv, "irr": irr}, **settings)
    compatible = column(
        "same_basis",
        base.figures,
        **(settings | {"discount_rate": 0.07, "taxes": 3, "prices": 110}),
    )
    figures = {COST: replace(npv, value=90), "irr": replace(irr, value=9)}
    other = column("other", figures, **(settings | change))
    result = table([base, other, compatible], base_id="base")
    for key in (COST, "irr"):
        cells = row(result, key).cells
        assert (
            cells["other"].diff_abs,
            cells["other"].diff_pct,
            cells["other"].reason,
        ) == (None, None, reason)
        assert cells["same_basis"].diff_abs == 0
        assert rank(result, key) == ["base", "same_basis", "other"]


def test_export_retains_stale_reasons_and_each_currency_basis():
    figure = Figure(100, "$", "Money", "Cost", kind="money")
    base = column("base", {COST: figure}, currency="USD", money_year=2025)
    old = column(
        "old",
        {COST: replace(figure, value=110)},
        state="out_of_date",
        currency="CAD",
        money_year=2020,
    )
    header, values = to_rows(table([base, old], base_id="base"))
    fields = dict(zip(header, values, strict=True))
    assert fields["Base reason"] == "base"
    assert fields["Old"] == 110
    assert fields["Old reason"] == "result is out of date"
    assert fields["Old difference"] is None
    for token in ("USD", "CAD", "2025", "2020"):
        assert token in fields["Unit"]
    _, duplicated_names = to_rows(
        table([base, replace(old, name=base.name)], base_id="base")
    )
    assert "USD" in duplicated_names[1] and "CAD" in duplicated_names[1]
    header, values = to_rows(table([base, old], base_id="old"))
    assert (
        dict(zip(header, values, strict=True))["Old reason"] == "result is out of date"
    )


def test_combined_precision_preserves_delta_and_ties_in_input_order():
    figure = Figure(100, "MW", "Power", "Size", "lower", kind="other", precision=2)
    base = column("base", {SIZE: figure})
    near = column("near", {SIZE: replace(figure, value=103)})
    far = column("far", {SIZE: replace(figure, value=104)})
    result = table([near, far, base], base_id="base")
    cells = row(result, SIZE).cells
    assert cells["near"].diff_abs == cells["near"].diff_pct == 3
    assert cells["near"].reason == "within the precision of the calculation"
    assert cells["far"].reason is None
    assert rank(result, SIZE) == ["near", "base", "far"]
    assert row(table([near, base], base_id="base"), SIZE).cells["near"].diff_abs == 3
    assert not table([near, base], base_id="base", only_differing=True).rows


def test_explicit_kind_applies_per_row_in_the_same_group():
    figures = {
        "physical": Figure(10, "MW", "Costs", "Power", kind="other"),
        "other_amount": Figure(10, "MWh", "Costs", "Storage size", kind="other"),
        "energy": Figure(10, "units", "Costs", "Energy", kind="energy"),
        "cost": Figure(10, "ct/kWh", "Costs", "Cost", kind="money"),
    }
    base = column("base", figures)
    other = column(
        "other",
        {k: replace(f, value=12) for k, f in figures.items()},
        way="sequential",
        money_year=2020,
    )
    result = table([base, other], base_id="base")
    assert row(result, "physical").cells["other"].diff_abs == 2
    assert (
        row(result, "other_amount").cells["other"].reason == "different way of planning"
    )
    assert row(result, "energy").cells["other"].reason == "different way of planning"
    assert "different money year" in row(result, "cost").cells["other"].reason


@pytest.mark.parametrize(
    "unit",
    [
        "tCO2",
        "t",
        "kg",
        "MWhe",
        "MWhth",
        "PJ",
        "h/a",
        "tCO2/yr",
        "h/yr",
        "widgets",
        "units",
        "",
    ],
)
def test_amount_units_fail_closed_when_hours_or_years_differ(unit):
    figure = Figure(10, unit, "Other", "Quantity", kind="other")
    base = column("base", {SIZE: figure})
    other_fig = {SIZE: replace(figure, value=4)}
    first = column("first", other_fig, hours=168)
    second = column("second", other_fig, years=[2030])
    cells = row(table([base, first, second], base_id="base"), SIZE).cells
    assert (cells["first"].diff_abs, cells["first"].reason) == (None, "different hours")
    assert (cells["second"].diff_abs, cells["second"].reason) == (
        None,
        "different years",
    )


def test_verified_size_power_and_check_can_compare_with_different_hours_and_years():
    units = ("MW", "MVA", "kV", "m2", "number of units")
    figures = {unit: Figure(10, unit, "Sizes", unit, kind="other") for unit in units}
    check = Figure("pass", "", "Checks", "Check", kind="other")
    base = column("base", figures | {"check": check})
    changed = {key: replace(value, value=4) for key, value in figures.items()}
    other = column(
        "other",
        changed | {"check": replace(check, value="fail")},
        hours=168,
        years=[2030],
    )
    result = table([base, other], base_id="base")
    assert [row(result, unit).cells["other"].diff_abs for unit in units] == [-6] * len(
        units
    )
    assert row(result, "check").cells["other"].reason == "differs"


@pytest.mark.parametrize(
    ("field", "label"),
    [
        ("hours", "hours"),
        ("years", "years"),
        ("money_year", "money year"),
    ],
)
def test_asymmetric_missing_basis_prevents_differences_on_either_side(field, label):
    figure = Figure(10, "EUR", "Costs", "Total cost", kind="money")
    base = column("base", {COST: figure})
    other = column("other", {COST: replace(figure, value=25)}, **{field: None})
    for before, after in ((base, other), (other, base)):
        cell = row(table([before, after], base_id=before.id), COST).cells[after.id]
        assert (cell.diff_abs, cell.diff_pct, cell.reason) == (
            None,
            None,
            f"missing {label}",
        )


@pytest.mark.parametrize("precision", [-1, float("nan"), float("inf"), True, False])
def test_invalid_precision_is_refused_with_the_row_key(precision):
    power = Figure(1, "MW", "Power", "Power", kind="other", precision=precision)
    with pytest.raises(ValueError, match=SIZE):
        table([column("base", {SIZE: power})], base_id="base")


@pytest.mark.parametrize(
    ("field", "label"),
    [
        ("hours", "hours"),
        ("years", "years"),
        ("money_year", "money year"),
    ],
)
def test_unchanged_blank_basis_is_still_missing(field, label):
    figure = Figure(10, "EUR", "Costs", "Total cost", kind="money")
    base = column("base", {COST: figure}, **{field: " "})
    other = column("other", {COST: replace(figure, value=12)}, **{field: " "})
    assert comparable(base, other) == [f"missing {label}"]
    assert (
        row(table([base, other], base_id="base"), COST).cells["other"].diff_abs is None
    )


def test_mixed_precision_retains_the_amount_and_uses_the_known_gap():
    figure = Figure(100, "MW", "Power", "Size", "lower", kind="other")
    base = column("base", {SIZE: figure})
    other = column("other", {SIZE: replace(figure, value=103, precision=4)})
    result = table([other, base], base_id="base")
    cell = row(result, SIZE).cells["other"]
    assert (cell.diff_abs, cell.reason) == (
        3,
        "within the precision of the calculation",
    )
    assert rank(result, SIZE) == ["other", "base"]


@pytest.mark.parametrize("unit", ["t", "kg", "h"])
def test_run_totals_require_matching_hours_years_and_way(unit):
    base = column(
        "base",
        {SIZE: Figure(10, unit, "Results", "Run amount", "lower", kind="run_total")},
    )
    figures = {SIZE: replace(base.figures[SIZE], value=4)}
    other = column("other", figures, hours=168, years=[2030], way="sequential")
    result = table([other, base], base_id="base")
    cell = row(result, SIZE).cells["other"]
    assert cell.diff_abs is None
    assert all(word in cell.reason for word in ("hours", "years", "way of planning"))
    assert rank(result, SIZE) == ["base", "other"]


def test_explicit_money_accepts_currency_outside_unit_detector():
    figure = Figure(100, "XTS/MWh", "Dispatch", "Levelised cost", kind="money")
    base = column("base", {COST: figure}, currency="XTS")
    other = column(
        "other", {COST: replace(figure, value=99)}, currency="XTS", money_year=2020
    )
    assert (
        row(table([base, other], base_id="base"), COST).cells["other"].reason
        == "different money year"
    )
    wrong_kind = column("wrong", {COST: replace(figure, kind="other")}, currency="XTS")
    with pytest.raises(ValueError, match=COST):
        table([base, wrong_kind], base_id="base")
