# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Contract for sparse scenario edits. Expected values are independent of the solver."""

import json
from copy import deepcopy

import pytest

from services import scenario_table as s


@pytest.fixture
def size():
    return s.Row(component="generators", unit="A", attribute="p_nom")


def test_twenty_columns_and_ordered_json(size):
    table = s.Table().add_row("size", size)
    for n in range(20):
        table = table.add(str(n), {"size": s.Cell("amount", n + 1)})
    wire = json.loads(table.model_dump_json())
    assert list(wire["columns"]) == ["base", *map(str, range(20))]
    assert sum(len(c["cells"]) for c in wire["columns"].values()) == 20
    assert s.Table.model_validate(wire).model_dump_json() == table.model_dump_json()
    for n in range(20):
        assert table.resolve(str(n), {size: 10}).values[size] == 11 + n


def test_percent_of_percent_and_changes_against_base(size):
    table = s.Table().add_row("MW", size)
    table = table.add("half", {"MW": s.Cell("percent", -50)})
    table = table.add("more", {"MW": s.Cell("percent", 20)}, parent="half")
    result = table.resolve("more", {size: 100})
    assert result.values == {size: 60}
    assert result.changes == ["generators A p_nom: 100 to 60"]
    assert table.resolve("base", {size: 100}).changes == []


def test_copy_rename_and_delete_subtree(size):
    t = s.Table().add_row("MW", size).add("a", {"MW": s.Cell("amount", 2)})
    t = t.add("b", parent="a").add("c", parent="b").copy_column("a", "d")
    renamed = t.rename("a", "renamed")
    assert list(renamed.columns) == ["base", "renamed", "b", "c", "d"]
    assert renamed.resolve("c", {size: 3}).values[size] == 5
    left = renamed.delete("renamed")
    assert list(left.columns) == ["base", "d"]
    assert left.resolve("d", {size: 3}).values[size] == 5
    assert "a" in t.columns
    with pytest.raises(ValueError, match="base"):
        left.delete("base")


def test_fill_and_cartesian_product(size):
    other = s.Row(component="site", attribute="price")
    t = s.Table().add_row("size", size).add_row("price", other)
    t = t.add("low").add("flat").add("high")
    t = t.fill(
        "size",
        {"low": s.Cell("percent", -20), "flat": None, "high": s.Cell("percent", 20)},
    )
    assert not t.columns["flat"].cells
    assert [
        t.resolve(k, {size: 10, other: 3}).values[size] for k in list(t.columns)[1:]
    ] == [8, 10, 12]
    cross = t.combine(
        "pair",
        "size",
        [None, s.Cell("amount", 1)],
        "price",
        [s.Cell("value", 5), s.Cell("value", 6)],
    )
    assert [
        cross.resolve(k, {size: 10, other: 3}).values for k in list(cross.columns)[-4:]
    ] == [
        {size: 10, other: 5},
        {size: 10, other: 6},
        {size: 11, other: 5},
        {size: 11, other: 6},
    ]
    assert list(json.loads(cross.model_dump_json())["rows"]) == ["size", "price"]


def test_combine_rejects_the_same_row_twice(size):
    t = s.Table().add_row("size", size)
    with pytest.raises(ValueError, match="Choose two different known rows"):
        t.combine("pair", "size", [None], "size", [s.Cell("value", 2)])


@pytest.mark.parametrize("reverse_rows", [True, False])
@pytest.mark.parametrize("reverse_cells", [True, False])
def test_specific_unit_wins_over_kind_without_silence(
    size, reverse_rows, reverse_cells
):
    other = s.Row(component="generators", unit="B", attribute="p_nom")
    kind = s.Row(component="generators", attribute="p_nom")
    cost = size.model_copy(update={"attribute": "capital_cost"})
    link = size.model_copy(update={"component": "links"})
    third = size.model_copy(update={"unit": "C"})
    rows = [("own", size), ("group", kind)]
    t = s.Table()
    for key, row in rows[::-1] if reverse_rows else rows:
        t = t.add_row(key, row)
    cells = [("own", s.Cell("amount", 2)), ("group", s.Cell("percent", 50))]
    result = t.add("x", dict(cells[::-1] if reverse_cells else cells)).resolve(
        "x", {size: 10, other: 20, third: 6, cost: 12, link: 8}
    )
    assert result.values == {size: 12, other: 30, third: 9, cost: 12, link: 8}
    assert result.notices == ["generators A p_nom: own overrides group in x"]


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("old_size", [90, None])
def test_overridden_group_cell_is_neither_applied_nor_checked(size, reverse, old_size):
    kind = size.model_copy(update={"unit": None})
    other = size.model_copy(update={"unit": "B"})
    t = s.Table().add_row("group", kind).add_row("own", size)
    cells = [("group", s.Cell("percent", 50)), ("own", s.Cell("value", 95))]
    result = t.add("x", dict(cells[::-1] if reverse else cells)).resolve(
        "x", {size: old_size, other: 20}, bounds={size: (0, 100)}
    )
    assert result.values == {size: 95, other: 30}
    assert result.notices == ["generators A p_nom: own overrides group in x"]


def test_multi_year_series_name_scale_shift_and_alignment():
    load = s.Row(component="loads", unit="IT", attribute="p_set (series)")
    t = (
        s.Table()
        .add_row("load", load)
        .add("ai", {"load": s.Cell("series", "training")})
    )
    t = t.add("scaled", {"load": s.Cell("scale", 2)}, "ai").add(
        "offset", {"load": s.Cell("shift", 3)}, "scaled"
    )
    inputs = {load: {"2027": [1, 2], "2030": [6, 5]}}
    profiles = {"training": {"2027": [2, 1], "2030": [4, 6]}}
    assert t.resolve("offset", inputs, series=profiles).values[load] == {
        "2027": [7, 5],
        "2030": [11, 15],
    }
    assert inputs[load]["2027"] == [1, 2] and profiles["training"]["2030"] == [4, 6]
    with pytest.raises(ValueError, match="Unknown series"):
        t.resolve("ai", inputs)
    with pytest.raises(ValueError, match="shape"):
        t.resolve("ai", inputs, series={"training": {"2027": [1]}})
    with pytest.raises(ValueError, match="shape"):
        t.resolve("ai", inputs, series={"training": {"2027": [1, 2], "2031": [3, 4]}})
    with pytest.raises(ValueError, match="flatten"):
        t.add("bad", {"load": s.Cell("value", 1)}).resolve("bad", inputs)


def test_bound_is_checked_for_each_series_value():
    row = s.Row(component="loads", unit="IT", attribute="p_set (series)")
    table = s.Table().add_row("load", row).add("x", {"load": s.Cell("scale", 2)})
    with pytest.raises(ValueError, match="loads IT p_set.*outside"):
        table.resolve("x", {row: {"2030": [2, 4, 3]}}, bounds={row: (0, 7)})


def test_hard_upper_bound_is_inclusive():
    row = s.Row(component="stores", unit="A", attribute="standing_loss")
    table = s.Table().add_row("loss", row).add("full", {"loss": s.Cell("value", 1)})
    assert table.resolve("full", {row: 0.5}).values[row] == 1
    bad = table.add("bad", {"loss": s.Cell("value", 1.1)})
    with pytest.raises(ValueError, match="stores A standing_loss outside upper bound"):
        bad.resolve("bad", {row: 0.5})


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [(1, "2", "finite number"), ("label", 2, "Wrong type"), (False, 1, "Wrong type")],
)
def test_value_edit_preserves_the_parent_type(old, new, message):
    row = s.Row(component="site", attribute="custom")
    t = s.Table().add_row("custom", row).add("x", {"custom": s.Cell("value", new)})
    with pytest.raises(ValueError, match=message):
        t.resolve("x", {row: old})


def test_missing_unknown_range_and_invalid_structure(size):
    t = s.Table().add_row("MW", size).add("x", {"MW": s.Cell("amount", -1)})
    with pytest.raises(ValueError, match="Unknown input"):
        t.resolve("x", {})
    with pytest.raises(ValueError, match="no parent value"):
        t.resolve("x", {size: None})
    with pytest.raises(ValueError, match="outside"):
        t.resolve("x", {size: 5}, bounds={size: (5, 10)})
    with pytest.raises(ValueError, match="Unknown row"):
        t.add("bad", {"oops": s.Cell("value", 1)})
    with pytest.raises(ValueError, match="Duplicate"):
        t.add_row("alias", size)
    with pytest.raises(ValueError, match="Unknown parent"):
        t.add("bad", parent="missing")
    wire = json.loads(t.add("y", parent="x").model_dump_json())
    wire["columns"]["x"]["parent"] = "y"
    with pytest.raises(ValueError, match="loop"):
        s.Table.model_validate(wire)


def test_unrecognized_json_field_is_refused(size):
    wire = s.Table().add_row("size", size).model_dump()
    wire["columns"]["base"]["unknown_field"] = 17
    with pytest.raises(ValueError, match="unknown_field.*\n.*Extra inputs"):
        s.Table.model_validate_json(json.dumps(wire))


@pytest.mark.parametrize("bad", [True, "1", float("nan"), float("inf")])
def test_bus_hard_range_and_invalid_numeric_edits(bad):
    row = s.Row(component="buses", unit="AC", attribute="v_nom")
    table = s.Table().add_row("voltage", row)
    with pytest.raises(ValueError, match="outside"):
        table.add("x", {"voltage": s.Cell("value", 0)}).resolve("x", {row: 10})
    with pytest.raises(ValueError):
        table.add("bad", {"voltage": s.Cell("percent", bad)}).resolve("bad", {row: 10})


@pytest.mark.parametrize(
    ("component", "attribute", "valid", "invalid", "message"),
    [
        ("lines", "x", -0.1, 0, "Reactance"),
        ("lines", "num_parallel", 2, 1.5, "Parallel circuits"),
        ("lines", "s_max_pu", 0.8, 0, "Usable share"),
        ("transformers", "tap_side", 1, 2, "Tap side"),
        ("transformers", "tap_position", -1, 0.5, "Tap position"),
        ("buses", "v_mag_pu_max", 1.1, 0, "Maximum voltage"),
        ("transformers", "model", "pi", "invalid", "Equivalent circuit"),
    ],
)
def test_catalogue_rules(component, attribute, valid, invalid, message):
    row = s.Row(component=component, unit="A", attribute=attribute)
    t = s.Table().add_row("field", row)
    assert (
        t.add("ok", {"field": s.Cell("value", valid)})
        .resolve("ok", {row: valid})
        .values[row]
        == valid
    )
    with pytest.raises(ValueError, match=message):
        t.add("bad", {"field": s.Cell("value", invalid)}).resolve("bad", {row: valid})


def test_line_type_uses_no_active_or_default_network(monkeypatch):
    from services.asset_schema import ranges

    def unexpected_lookup():
        pytest.fail("The sparse table has no network line-type registry")

    monkeypatch.setattr(ranges, "_line_types", unexpected_lookup)
    row = s.Row(component="lines", unit="A", attribute="type")
    t = s.Table().add_row("type", row).add("edit", {"type": s.Cell("value", "custom")})
    assert t.resolve("edit", {row: ""}).values[row] == "custom"


def test_catalogue_validation_needs_no_engine_defaults(monkeypatch, size):
    from services.asset_schema import catalogue, ranges

    def unexpected_defaults():
        pytest.fail("Scenario resolution must not request engine defaults")

    monkeypatch.setattr(ranges, "_numeric_entries", ranges._numeric_entries.__wrapped__)
    monkeypatch.setattr(catalogue, "entries", catalogue.entries.__wrapped__)
    monkeypatch.setattr(catalogue, "_engine_defaults", unexpected_defaults)
    t = s.Table().add_row("size", size).add("edit", {"size": s.Cell("value", 3)})
    assert t.resolve("edit", {size: 2}).values[size] == 3


def test_voltage_bound_edits_use_the_resulting_column():
    lo = s.Row(component="buses", unit="AC", attribute="v_mag_pu_min")
    hi = s.Row(component="buses", unit="AC", attribute="v_mag_pu_max")
    base = {lo: 0.9, hi: 1.0}
    t = s.Table().add_row("lo", lo).add_row("hi", hi)
    increase = s.Cell("value", 1.1)
    valid = t.add("both", {"lo": increase, "hi": s.Cell("value", 1.2)})
    assert valid.resolve("both", base).values == {lo: 1.1, hi: 1.2}
    for edits in ({"lo": increase}, {"hi": s.Cell("value", 0.8)}):
        with pytest.raises(ValueError, match="Minimum voltage must not exceed"):
            t.add("bad", edits).resolve("bad", base)


@pytest.mark.parametrize(
    ("component", "lower", "upper", "limit"),
    [
        ("generators", "p_nom_min", "p_nom_max", 10),
        ("lines", "s_nom_min", "s_nom_max", 10),
        ("stores", "e_nom_min", "e_nom_max", 10),
        ("links", "p_min_pu", "p_max_pu", 0.5),
    ],
)
def test_bound_edits_compare_lower_and_upper_after_all_cells(
    component, lower, upper, limit
):
    lo = s.Row(component=component, unit="A", attribute=lower)
    hi = lo.model_copy(update={"attribute": upper})
    base = {lo: 0, hi: limit}
    t = s.Table().add_row("lo", lo).add_row("hi", hi)
    increased = s.Cell("value", 2 * limit)
    valid = t.add("both", {"lo": increased, "hi": increased})
    assert valid.resolve("both", base).values == {lo: 2 * limit, hi: 2 * limit}
    bad = t.add("bad", {"lo": increased})
    with pytest.raises(ValueError, match=rf"{component} A.*{lower}.*{upper}"):
        bad.resolve("bad", base)
    upper_only = s.Table().add_row("max", hi).add("bad", {"max": s.Cell("value", 0)})
    with pytest.raises(ValueError, match=rf"{component} A.*{lower}.*{upper}"):
        upper_only.resolve("bad", {lo: limit, hi: limit})


@pytest.mark.parametrize("maximum_is_series", [False, True])
def test_dispatch_bounds_compare_each_effective_hour(maximum_is_series):
    lo = s.Row(component="generators", unit="A", attribute="p_min_pu (series)")
    hi = lo.model_copy(
        update={"attribute": "p_max_pu (series)" if maximum_is_series else "p_max_pu"}
    )
    base = {
        lo: {"2030": [0.2, 0.5]},
        hi: {"2030": [0.3, 0.8]} if maximum_is_series else 0.8,
    }
    t = s.Table().add_row("lower", lo)
    safe = t.add("ok", {"lower": s.Cell("scale", 1.25)})
    assert safe.resolve("ok", base).values[lo] == {"2030": [0.25, 0.625]}
    bad = t.add("bad", {"lower": s.Cell("scale", 2)})
    with pytest.raises(ValueError, match=r"generators A.*p_min_pu.*p_max_pu"):
        bad.resolve("bad", base)


def test_network_inputs_read_each_units_opposite_nominal_bound():
    import pypsa

    network = pypsa.Network()
    network.add("Bus", "AC")
    network.add("Generator", "A", bus="AC", p_nom_max=10)
    network.add("Generator", "B", bus="AC")
    row = s.Row(component="generators", attribute="p_nom_min")
    t = s.Table().add_row("minimum", row).add("bad", {"minimum": s.Cell("value", 50)})
    base = s.network_inputs(network, [row])
    with pytest.raises(
        ValueError, match=r"generators A.*p_nom_min \(50\).*p_nom_max \(10\)"
    ):
        t.resolve("bad", base)

    # The default maximum on B is unlimited, so the same isolated edit is valid.
    only_b = row.model_copy(update={"unit": "B"})
    max_b = only_b.model_copy(update={"attribute": "p_nom_max"})
    t = s.Table().add_row("minimum", only_b).add("ok", {"minimum": s.Cell("value", 50)})
    base = s.network_inputs(network, [only_b])
    assert base[max_b] is None
    assert t.resolve("ok", base).values == {only_b: 50, max_b: None}


def test_network_inputs_use_hourly_opposite_bound_of_a_static_edit():
    import pypsa

    network = pypsa.Network()
    network.set_snapshots(range(3))
    network.add("Bus", "AC")
    network.add("Generator", "W", bus="AC", p_max_pu=[0.8, 0.3, 0.9])
    row = s.Row(component="generators", unit="W", attribute="p_min_pu")
    maximum = row.model_copy(update={"attribute": "p_max_pu (series)"})
    t = s.Table().add_row("minimum", row).add("bad", {"minimum": s.Cell("value", 0.5)})
    base = s.network_inputs(network, [row])
    with pytest.raises(
        ValueError, match=r"generators W.*p_min_pu \(0.5\).*p_max_pu \(0.3\)"
    ):
        t.resolve("bad", base)
    safe = t.add("ok", {"minimum": s.Cell("value", 0.3)})
    assert safe.resolve("ok", base).values == {row: 0.3, maximum: [0.8, 0.3, 0.9]}


def test_unbounded_input_preserves_numeric_type():
    import pypsa

    network = pypsa.Network()
    network.add("Bus", "AC")
    network.add("Generator", "A", bus="AC")
    row = s.Row(component="generators", unit="A", attribute="p_nom_max")
    base = s.network_inputs(network, [row])
    minimum = row.model_copy(update={"attribute": "p_nom_min"})
    assert base == {row: None, minimum: 0}
    t = s.Table().add_row("limit", row)
    limited = t.add("finite", {"limit": s.Cell("value", 40)})
    assert limited.resolve("finite", base).values[row] == 40
    for value in ("nonsense", "40", True):
        with pytest.raises(ValueError, match="finite number"):
            t.add("bad", {"limit": s.Cell("value", value)}).resolve("bad", base)
    with pytest.raises(ValueError, match="no parent value"):
        t.add("bad", {"limit": s.Cell("percent", -10)}).resolve("bad", base)


def test_fuel_price_percent_at_inclusive_lower_bound():
    row = s.Row(component="site", attribute="fuel_price")
    t = s.Table().add_row("price", row)
    base = {row: 1.0}
    assert (
        t.add("low", {"price": s.Cell("percent", -90)}).resolve("low", base).values[row]
        == 0.1
    )
    with pytest.raises(ValueError, match="outside"):
        t.add("bad", {"price": s.Cell("percent", -90.01)}).resolve("bad", base)


@pytest.fixture
def stored_bundle():
    members = ["best", "average", "worst"]
    overrides = [{"stress_member": m} for m in members]
    overrides[1].update(fuel_price=1.3, load_growth=1.2, availability_target=0.99)
    index = {
        "schema_version": 1,
        "bundle_id": "abc",
        "status": "ready",
        "run": {"run_id": "run-1"},
        "forks": [
            {"slot": i, "project_id": str(i), "name": f"case{i}", "overrides": v}
            for i, v in enumerate(overrides, 1)
        ],
    }
    return index, members


def test_stored_three_futures_round_trip_including_run_record(stored_bundle):
    index, members = stored_bundle
    original = deepcopy(index)
    t = s.from_bundle(index, members)
    assert list(t.rows) == [
        "stress_member",
        "load_growth",
        "fuel_price",
        "availability_target",
    ]
    assert list(t.columns) == ["base", "case1", "case2", "case3"]
    assert t.columns["case2"].cells["load_growth"] == s.Cell("value", 1.2)
    assert (
        s.to_bundle(s.Table.model_validate_json(t.model_dump_json()), members)
        == original
    )
    assert index == original
    with pytest.raises(ValueError, match="changed"):
        s.to_bundle(t.fill("fuel_price", {"case1": s.Cell("value", 2)}), members)
    with pytest.raises(ValueError, match="member"):
        s.from_bundle(index, ["best", "worst"])


@pytest.mark.parametrize("edit", ["value", "operation", "column"])
def test_edited_bundle_cannot_export_with_retained_legacy_metadata(stored_bundle, edit):
    index, members = stored_bundle
    wire = s.from_bundle(index, members).model_dump()
    cell = wire["columns"]["case2"]["cells"]["fuel_price"]
    if edit == "value":
        cell["value"] = 1.4
    elif edit == "operation":
        cell["op"] = "scale"
    else:
        wire["columns"]["extra"] = {"parent": "base", "cells": {}}
    with pytest.raises(ValueError, match="Cannot export a changed bundle"):
        s.to_bundle(s.Table.model_validate_json(json.dumps(wire)), members)


@pytest.mark.parametrize(
    "legacy",
    [
        {},
        {"index": None},
        {"index": {}, "original": "x"},
        {"index": {"forks": [{"name": []}]}, "original": "x"},
        {"index": {"forks": [{"name": "zz"}]}, "original": "x"},
    ],
)
def test_malformed_legacy_metadata_raises_value_error(legacy):
    with pytest.raises(ValueError, match="legacy bundle metadata"):
        s.to_bundle(s.Table.model_validate_json(json.dumps({"legacy": legacy})), None)


@pytest.fixture
def hourly_loads():
    import pypsa

    net = pypsa.Network()
    net.set_snapshots(range(3))
    net.add("Bus", "AC")
    net.add("Load", "static", bus="AC", p_set=4)
    net.add("Load", "IT", bus="AC", p_set=[1, 2, 3])
    return net


@pytest.mark.parametrize("unit", ["IT", None])
def test_network_refuses_static_input_shadowed_by_hourly_series(hourly_loads, unit):
    row = s.Row(component="loads", attribute="p_set", unit=unit)
    with pytest.raises(
        ValueError, match=r"loads IT p_set.*hourly series.*p_set \(series\)"
    ):
        s.network_inputs(hourly_loads, [row])


def test_network_returns_actual_series_and_allows_a_static_peer(hourly_loads):
    row = s.Row(component="loads", attribute="p_set (series)", unit="IT")
    static = s.Row(component="loads", attribute="p_set", unit="static")
    assert s.network_inputs(hourly_loads, [row, static]) == {row: [1, 2, 3], static: 4}


@pytest.mark.parametrize(
    ("component", "attribute"),
    [
        ("generators", "bus"),
        ("links", "bus0"),
        ("links", "bus1"),
        ("links", "bus12"),
        ("generators", "carrier"),
        ("transformers", "type"),
    ],
)
def test_unverified_network_reference_edits_are_refused(component, attribute):
    row = s.Row(component=component, unit="A", attribute=attribute)
    t = (
        s.Table()
        .add_row("reference", row)
        .add("x", {"reference": s.Cell("value", "NOPE")})
    )
    with pytest.raises(
        ValueError, match=rf"{component} A {attribute}.*requires network validation"
    ):
        t.resolve("x", {row: "existing"})


def test_real_template_equals_manual_edit_without_solving(tmp_path):
    from project_templates.eh_templates import build_eh_datacenter
    from services.project_context import ProjectContext
    from services.workflow_tools import _network_input_fingerprint

    base = build_eh_datacenter()
    row = s.Row(component="links", unit="grid_import", attribute="p_nom")
    assert base.links.at["grid_import", "p_nom"] == 40
    t = s.Table().add_row("grid", row).add("upgrade", {"grid": s.Cell("percent", 25)})
    before = s.network_inputs(base, [row])
    assert before == {row: 40}
    got = t.resolve("upgrade", before)
    manual, actual = base.copy(), base.copy()
    manual.links.at["grid_import", "p_nom"] = 50
    actual.links.at["grid_import", "p_nom"] = got.values[row]

    def fingerprint(n):
        return _network_input_fingerprint(
            ProjectContext(network=n, storage_dir=str(tmp_path)), exact=True
        )

    assert fingerprint(actual) == fingerprint(manual) != fingerprint(base)
    with pytest.raises(ValueError, match="Unknown input"):
        s.network_inputs(
            base,
            [s.Row(component="links", unit="grid_import", attribute="p_nom_opt")],
        )


def test_named_series_scalar_mismatch_and_no_series_on_scalar(size):
    t = s.Table().add_row("size", size).add("x", {"size": s.Cell("series", "wind")})
    with pytest.raises(ValueError, match="series"):
        t.resolve("x", {size: 2}, series={"wind": 3})


def test_unknown_inputs_and_non_numeric_shift_with_no_parent():
    row = s.Row(component="site", attribute="fuel_price")
    t = s.Table().add_row("price", row).add("low", {"price": s.Cell("value", 0)})
    with pytest.raises(ValueError, match="outside"):
        t.resolve("low", {row: 1.0})
    with pytest.raises(ValueError, match="no parent"):
        t.add("x", {"price": s.Cell("shift", 1)}).resolve("x", {row: None})


def test_flat_multi_year_scale_then_substitute():
    load = s.Row(component="loads", unit="A", attribute="p_set (series)")
    t = s.Table().add_row("load", load).add("x", {"load": s.Cell("series", "summer")})
    base = {load: [1, 2]}
    assert t.resolve("x", base, series={"summer": [3, 4]}).values[load] == [3, 4]
    with pytest.raises(ValueError, match="shape"):
        t.resolve("x", base, series={"summer": [3]})


def test_fill_empty_cell_reverts_to_parent(size):
    t = s.Table().add_row("mw", size).add("parent", {"mw": s.Cell("value", 5)})
    t = t.add("child", {"mw": s.Cell("value", 6)}, parent="parent").fill(
        "mw", {"child": None}
    )
    assert t.resolve("child", {size: None}).values[size] == 5
    with pytest.raises(ValueError, match="base"):
        t.fill("mw", {"base": s.Cell("value", 2)})


def test_named_profile_enum_and_invalid_kind_for_an_uncovered_unit(size):
    kind = s.Row(component="generators", attribute="p_nom")
    other = size.model_copy(update={"unit": "B"})
    t = (
        s.Table()
        .add_row("own", size)
        .add_row("all", kind)
        .add("bad", {"own": s.Cell("value", 2), "all": s.Cell("value", -1)})
    )
    with pytest.raises(ValueError, match="generators B p_nom outside"):
        t.resolve("bad", {size: 5, other: 5}, bounds={size: (0, 10), other: (0, 10)})
    with pytest.raises(ValueError, match="member"):
        s.Table().add_row(
            "choice", s.Row(component="site", attribute="stress_member")
        ).add("x", {"choice": s.Cell("value", "bogus")}).resolve(
            "x",
            {s.Row(component="site", attribute="stress_member"): "best"},
            members=["best"],
        )


def test_aggregate_does_not_flatten_or_dump_a_year_of_samples():
    row = s.Row(component="loads", attribute="p_set (series)", unit="A")
    t = s.Table().add_row("load", row).add("day", {"load": s.Cell("scale", 0.5)})
    result = t.resolve("day", {row: list(range(8760))})
    assert len(result.changes[0]) < 150
    assert "8759" in result.changes[0]
    assert result.values[row][-1] == 4379.5


def test_percent_below_minus_100_uses_the_fields_own_limits():
    price = s.Row(component="generators", unit="A", attribute="marginal_cost")
    table = (
        s.Table().add_row("price", price).add("x", {"price": s.Cell("percent", -150)})
    )
    assert (
        table.resolve("x", {price: 20}, bounds={price: (-10, 30)}).values[price] == -10
    )
    with pytest.raises(ValueError, match="marginal_cost"):
        table.resolve("x", {price: 20}, bounds={price: (0, 30)})
