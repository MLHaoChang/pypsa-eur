# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Exercise structured requests through proposal, storage, and resolution."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from services import scenario_ask as ask
from services import scenario_table as s

FUEL = s.Row(component="generators", attribute="marginal_cost", unit="Gas")
BATTERY = s.Row(component="storage_units", attribute="p_nom", unit="Battery 2")


def change(row, label, *options):
    return {**row.model_dump(exclude_none=True), "label": label, "options": options}


def option(name, op, value):
    return {"name": name, "op": op, "value": value}


@pytest.fixture
def comparison():
    return [
        change(
            FUEL,
            "Fuel price",
            option("fuel -20%", "percent", -20),
            {"name": "base fuel"},
            option("fuel +20%", "percent", 20),
        ),
        change(
            BATTERY,
            "Battery 2",
            {"name": "with Battery 2", "value": 1},
            option("without Battery 2", "value", 0),
        ),
    ]


def propose(table, *changes, together="all_combinations", prefix="Compare", most=24):
    request = ask.Ask(changes=list(changes), together=together, prefix=prefix)
    return ask.propose(table, request, most=most)


def test_five_combinations_include_base_options_without_adding_the_base(
    comparison, monkeypatch
):
    def unexpected_resolution(*args, **kwargs):
        pytest.fail("A preview must not resolve or price the table")

    monkeypatch.setattr(s.Table, "resolve", unexpected_resolution)
    table = s.Table()
    original = table.model_dump_json()
    result = propose(table, *comparison)
    names = [
        "Compare fuel -20%, with Battery 2",
        "Compare fuel -20%, without Battery 2",
        "Compare base fuel, without Battery 2",
        "Compare fuel +20%, with Battery 2",
        "Compare fuel +20%, without Battery 2",
    ]
    assert result.count == 5
    assert result.refusals == []
    assert list(result.rows) == ["Fuel price", "Battery 2"]
    assert list(result.columns) == names
    assert list(result.table.columns) == ["base", *names]
    assert len(result.sentences) == len(names)
    assert result.sentences[1] == "Fuel price -20 %, without Battery 2"
    assert result.columns[names[1]] == s.Column(
        parent="base",
        cells={"Fuel price": s.Cell("percent", -20), "Battery 2": s.Cell("value", 0)},
    )
    assert result.columns[names[2]].cells == {"Battery 2": s.Cell("value", 0)}
    assert propose(table, *comparison) == result
    assert table.model_dump_json() == original


def test_one_by_one_changes_only_one_input_in_each_column(comparison):
    result = propose(s.Table(), *comparison, together="one_by_one")
    assert result.count == 3
    assert list(result.columns) == [
        "Compare fuel -20%",
        "Compare fuel +20%",
        "Compare without Battery 2",
    ]
    assert [tuple(column.cells) for column in result.columns.values()] == [
        ("Fuel price",),
        ("Fuel price",),
        ("Battery 2",),
    ]


def test_resolution_and_stored_table_round_trip(comparison):
    import pypsa

    network = pypsa.Network()
    network.add("Bus", "AC")
    # Here the fuel price is the only marginal cost on the generator.
    network.add("Generator", "Gas", bus="AC", marginal_cost=100)
    network.add("StorageUnit", "Battery 2", bus="AC", p_nom=1)
    base = s.network_inputs(network, [FUEL, BATTERY])
    result = propose(s.Table(), *comparison)
    restored = s.Table.model_validate_json(result.table.model_dump_json())
    assert restored == result.table
    expected = [(80, 1), (80, 0), (100, 0), (120, 1), (120, 0)]
    for table in (result.table, restored):
        for name, (cost, battery) in zip(result.columns, expected, strict=True):
            resolved = table.resolve(name, base)
            assert resolved.values == {FUEL: cost, BATTERY: battery}
    assert base == {FUEL: 100, BATTERY: 1}
    assert network.generators.at["Gas", "marginal_cost"] == 100
    assert network.storage_units.at["Battery 2", "p_nom"] == 1


def test_reuses_row_identity_and_numbers_taken_names(comparison):
    table = (
        s.Table()
        .add_row("existing fuel", FUEL)
        .add_row("Battery 2", FUEL.model_copy(update={"unit": "Other gas"}))
    )
    table = table.add("Compare fuel -20%").add("Compare fuel -20% 2")
    original = table.model_dump_json()
    result = propose(table, *comparison, together="one_by_one")
    assert list(result.rows) == ["Battery 2 2"]
    assert result.rows["Battery 2 2"] == BATTERY
    assert list(result.columns)[0] == "Compare fuel -20% 3"
    assert result.columns["Compare fuel -20% 3"].cells == {
        "existing fuel": s.Cell("percent", -20)
    }
    assert (
        result.table.columns["Compare fuel -20%"] == table.columns["Compare fuel -20%"]
    )
    assert table.model_dump_json() == original


@pytest.mark.parametrize("unit_first", [False, True])
def test_class_and_unit_changes_warn_and_resolve_with_unit_priority(unit_first):
    group = FUEL.model_copy(update={"unit": None})
    comparison = [
        change(group, "All fuel prices", option("all +10%", "percent", 10)),
        change(FUEL, "Gas fuel price", option("Gas +20%", "percent", 20)),
    ]
    if unit_first:
        comparison.reverse()
    result = propose(s.Table(), *comparison)
    assert any(
        "Gas fuel price" in note and "wins" in note and "All fuel prices" in note
        for note in result.notes
    )
    other = FUEL.model_copy(update={"unit": "Other"})
    resolved = result.table.resolve(next(iter(result.columns)), {FUEL: 100, other: 100})
    assert resolved.values[FUEL] == 120
    assert resolved.values[other] == pytest.approx(110)


def numbered_change(index, number):
    row = s.Row(component="loads", attribute="p_set", unit=f"Load {index}")
    return change(
        row,
        f"Load {index}",
        *(option(f"choice {n}", "value", n) for n in range(number)),
    )


def test_limit_allows_24_and_refuses_25_or_36_before_building_columns(monkeypatch):
    table = s.Table()
    allowed = propose(table, numbered_change(0, 24))
    assert allowed.count == len(allowed.columns) == 24
    assert allowed.refusals == []

    def unexpected_add(*args, **kwargs):
        pytest.fail("A refused request must never build a table or column")

    monkeypatch.setattr(s.Table, "add", unexpected_add)
    monkeypatch.setattr(s.Table, "add_row", unexpected_add)
    for changes, count, message in [
        ([numbered_change(0, 25)], 25, "25 scenarios; at most 24"),
        (
            [numbered_change(i, n) for i, n in enumerate([3, 4, 3])],
            36,
            "3 x 4 x 3 = 36 scenarios; at most 24",
        ),
    ]:
        result = propose(table, *changes)
        assert result.count == count
        assert result.refusals == [message]
        assert result.table is table
        assert not (result.rows or result.columns or result.sentences)


@pytest.mark.parametrize("with_base", [False, True])
def test_twenty_ten_way_changes_refuse_with_exact_integer_without_product(
    monkeypatch, with_base
):
    def unexpected_product(*args, **kwargs):
        pytest.fail("A refused request must not start enumerating combinations")

    monkeypatch.setattr(ask, "product", unexpected_product)
    choices = [numbered_change(i, 10) for i in range(20)]
    if with_base:
        for change in choices:
            change["options"] = ({"name": "base"}, *change["options"][1:])
    result = propose(s.Table(), *choices)
    count = 100_000_000_000_000_000_000 - int(with_base)
    deduction = " - 1" if with_base else ""
    assert result.count == count
    assert type(result.count) is int
    assert result.refusals == [
        f"{' x '.join(['10'] * 20)}{deduction} = {count} scenarios; at most 24"
    ]
    assert result.columns == {}


def test_limit_counts_only_new_cases_in_either_mode():
    first = numbered_change(0, 5)
    second = numbered_change(1, 5)
    first["options"] = ({"name": "base"}, *first["options"][:4])
    second["options"] = ({"name": "base"}, *second["options"][:4])
    assert propose(s.Table(), first, second).count == 24
    result = propose(s.Table(), first, second, together="one_by_one", most=7)
    assert result.refusals == ["4 + 4 = 8 scenarios; at most 7"]


@pytest.mark.parametrize(
    ("options", "words"),
    [
        ([], ("Fuel price", "options")),
        (
            [option("low", "percent", -20), option("low", "percent", 20)],
            ("Fuel price", "low", "name"),
        ),
        (
            [option("low", "percent", -20), option("also low", "percent", -20.0)],
            ("Fuel price", "also low", "value"),
        ),
        (
            [option("overflow", "percent", float("inf"))],
            ("Fuel price", "overflow", "finite"),
        ),
        ([option("nan", "percent", float("nan"))], ("Fuel price", "nan", "finite")),
        (
            [option("negative overflow", "percent", float("-inf"))],
            ("Fuel price", "negative overflow", "finite"),
        ),
        ([option("string", "percent", "20")], ("Fuel price", "string", "finite")),
        ([option("bool", "percent", False)], ("Fuel price", "bool", "finite")),
        (
            [option("below floor", "percent", -100.01)],
            ("Fuel price", "below floor", "-100"),
        ),
    ],
)
def test_invalid_options_are_named_in_refusals(options, words):
    table = s.Table()
    result = propose(table, change(FUEL, "Fuel price", *options))
    assert len(result.refusals) == 1
    assert all(word in result.refusals[0] for word in words)
    assert result.table is table
    assert not (result.rows or result.columns or result.sentences)


def test_duplicate_row_is_refused_even_with_different_labels(comparison):
    duplicate = {**comparison[0], "label": "The same fuel input"}
    result = propose(s.Table(), comparison[0], duplicate)
    assert len(result.refusals) == 1
    assert "The same fuel input" in result.refusals[0]
    assert "Fuel price" in result.refusals[0]
    assert not result.columns


@pytest.mark.parametrize("scope", ["request", "change", "option"])
def test_unknown_keys_are_rejected_at_each_level(comparison, scope):
    request = {
        "changes": deepcopy(comparison),
        "together": "one_by_one",
        "prefix": "Compare",
    }
    target = {
        "request": request,
        "change": request["changes"][0],
        "option": request["changes"][0]["options"][0],
    }[scope]
    target["unknown"] = "surprise"
    with pytest.raises(ValidationError, match="unknown"):
        ask.Ask.model_validate(request)


@pytest.mark.parametrize("explicit_base", [False, True])
def test_zero_percent_collapses_to_base_and_has_a_note(comparison, explicit_base):
    fuel = change(
        FUEL,
        "Fuel price",
        option("zero", "percent", -0.0),
        option("down", "percent", -100),
    )
    if explicit_base:
        fuel["options"] = (*fuel["options"], {"name": "base fuel"})
    result = propose(s.Table(), fuel, comparison[1])
    assert result.count == 3
    assert result.refusals == []
    assert any(
        "Fuel price" in note and "zero" in note and "base" in note
        for note in result.notes
    )
    assert all("zero" not in name for name in result.columns)
    assert [col.cells.get("Fuel price") for col in result.columns.values()].count(
        s.Cell("percent", -100)
    ) == 2
    only_zero = change(FUEL, "Fuel price", option("zero", "percent", 0))
    one = propose(s.Table(), only_zero, together="one_by_one")
    assert one.count == 0
    assert one.columns == one.rows == {}
    assert one.refusals == []
