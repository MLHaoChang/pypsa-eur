"""The year view preserves the values and provenance of its inputs."""

import json
from types import SimpleNamespace

import pytest

from services.library import europe_reference as refs
from services.library.defaults_pack.loader import PackRange, load_defaults_pack
from services.library.years import UnknownEntry, over_years


def investment(result):
    return [series for series in result["series"] if series["quantity"] == "investment"]


def test_onshore_wind_interpolates_only_between_published_points():
    technology = "onwind"
    ref = refs.load_europe_technology_reference(technology, 2030)
    entry = f"reference:{ref.reference_id}:{technology}:2030"
    result = over_years(entry, stage_years=(2200, 2035, 2020, 2035, 2030))
    assert result.keys() == {"entry_id", "series", "left_out"}
    [cost] = investment(result)
    assert cost.keys() == {
        "id",
        "quantity",
        "label",
        "unit",
        "money_year",
        "capacity_basis",
        "source",
        "source_year",
        "country",
        "group",
        "licence",
        "points",
        "notes",
    }
    assert cost["money_year"] == 2020
    assert cost["capacity_basis"] == "output_electric"
    points = {point["year"]: point for point in cost["points"]}
    assert list(points) == [2025, 2030, 2035, 2040, 2050]
    assert round(points[2030]["value"], 2) == 1_146_644.90
    assert round(points[2040]["value"], 2) == 1_109_690.44
    assert points[2035] == {
        "year": 2035,
        "value": pytest.approx(1_128_167.67, rel=0, abs=0.005),
        "kind": "between",
        "low": None,
        "high": None,
        "range_kind": None,
    }
    assert any("straight-line" in note for note in cost["notes"])
    assert result == over_years(entry, stage_years=(2030, 2035, 2200, 2020))
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize(
    ("technology", "year"), refs.available_europe_technology_references()
)
def test_all_published_points_keep_native_values_units_and_sources(technology, year):
    ref = refs.load_europe_technology_reference(technology, year)
    result = over_years(f"reference:{ref.reference_id}:{technology}:{year}")
    for quantity, attr in (
        ("investment", "overnight"),
        ("upkeep", "fom_share"),
        ("life", "lifetime"),
        ("efficiency", "efficiency"),
    ):
        row = getattr(ref.cost_part, attr)
        matching = [
            series for series in result["series"] if series["quantity"] == quantity
        ]
        if row is None:
            assert not matching
            continue
        [series] = matching
        [point] = [point for point in series["points"] if point["year"] == year]
        assert point == {
            "year": year,
            "value": row.value,
            "kind": "published",
            "low": None,
            "high": None,
            "range_kind": None,
        }
        assert series["unit"] == row.unit
        assert series["capacity_basis"] == ref.capacity_basis_code
        assert row.source in series["source"]
        assert f"{year}: {row.source}" in series["notes"]
        assert series["source_year"] == row.source_year
        assert series["licence"] == ref.licence
    ids = [series["id"] for series in result["series"]]
    assert len(ids) == len(set(ids))


def test_pack_electrolysis_uses_aec_and_separates_money():
    pack = load_defaults_pack()
    aec = refs.load_europe_technology_reference("electrolysis-aec-100mw", 2030)
    row = next(
        value
        for value in pack.cost_values
        if value.technology == "electrolysis" and value.parameter == "overnight"
    )
    row = row.model_copy(update={"currency_year": 2025, "projection_year": 2025})
    pack = pack.model_copy(update={"cost_values": [row]})
    result = over_years("pack:electrolysis", pack=pack, stage_years=(2032, 2040))
    costs = investment(result)
    assert len(costs) == 2
    by_money = {series["money_year"]: series for series in costs}
    assert by_money[2025]["capacity_basis"] == row.capacity_basis
    assert by_money[2025]["points"] == [
        {
            "year": 2025,
            "value": row.value,
            "kind": "assumed" if row.illustrative else "published",
            "low": row.range.low if row.range else None,
            "high": row.range.high if row.range else None,
            "range_kind": "assumed"
            if row.range and row.range.source == "assumed"
            else "published"
            if row.range
            else None,
        },
    ]
    reference_cost = by_money[aec.cost_part.overnight.currency_year]
    assert aec.cost_part.overnight.source in reference_cost["source"]
    assert reference_cost["capacity_basis"] == "input_electric"
    assert all("PEM" not in series["source"] for series in result["series"])


@pytest.mark.parametrize(
    ("update", "why"),
    [
        ({"status": "not_available"}, "not available"),
        ({"value": None}, "not available"),
        ({"projection_year": None}, "no year given"),
        ({"value": float("nan")}, "not finite"),
        ({"value": float("inf")}, "not finite"),
        (
            {"range": PackRange(low=0, high=float("inf"), source="assumed")},
            "not finite",
        ),
    ],
)
def test_omits_unusable_pack_value(update, why):
    pack = load_defaults_pack()
    row = next(value for value in pack.cost_values if value.parameter == "overnight")
    row = row.model_copy(
        update={"technology": "handmade", "projection_year": 2035, **update}
    )
    sample = pack.model_copy(update={"cost_values": [row]})
    result = over_years("pack:handmade", pack=sample)
    assert result["series"] == []
    assert result["left_out"] == [{"what": row.key, "why": why}]
    json.dumps(result, allow_nan=False)


def test_zero_and_range_are_preserved_and_single_year_has_no_line():
    pack = load_defaults_pack()
    row = next(value for value in pack.cost_values if value.parameter == "overnight")
    row = row.model_copy(
        update={
            "technology": "handmade",
            "projection_year": 2035,
            "value": 0.0,
            "range": PackRange(low=0.0, high=9.0, source="source"),
        }
    )
    result = over_years(
        "pack:handmade",
        pack=pack.model_copy(update={"cost_values": [row]}),
        stage_years=(2030, 2035, 2040),
    )
    [cost] = investment(result)
    assert cost["points"] == [
        {
            "year": 2035,
            "value": 0.0,
            "kind": "published",
            "low": 0.0,
            "high": 9.0,
            "range_kind": "published",
        }
    ]
    assert cost["source"] == row.source


def test_illustrative_fuel_cell_values_are_assumed():
    pack = load_defaults_pack()
    for technology in ("sofc", "pemfc"):
        rows = [
            row
            for row in pack.cost_values
            if row.technology == technology
            and row.illustrative
            and row.parameter == "overnight"
        ]
        assert len(rows) == 2
        result = over_years(f"pack:{technology}", pack=pack)
        points = {series["id"]: series["points"][0] for series in investment(result)}
        for row in rows:
            point = points[f"pack:{row.key}"]
            assert point["value"] == row.value
            assert point["kind"] == "assumed"


def test_default_wind_range_is_marked_assumed():
    pack = load_defaults_pack()
    row = pack.value("onwind.investment.overnight")
    assert row.range.source == "assumed"
    [cost] = [
        series
        for series in investment(over_years("pack:onwind", pack=pack))
        if series["id"] == "pack:onwind.investment.overnight"
    ]
    [point] = cost["points"]
    assert point["range_kind"] == "assumed"
    assert (point["low"], point["high"]) == (row.range.low, row.range.high)


@pytest.mark.parametrize(
    ("name", "unit"), [("gas", "EUR/MWh"), ("power", "EUR/MWh"), ("co2", "EUR/t CO2")]
)
def test_outlook_injected_published_and_between_prices(name, unit):
    def joined(request):
        assert request == name
        return [
            SimpleNamespace(
                year=2040,
                value=20,
                kind="own middle",
                sources=("tyndp", "dea"),
                assumptions=("middle of two publishers",),
                low=17,
                high=23,
            ),
            SimpleNamespace(
                year=2030,
                value=10,
                kind="futures",
                sources=("ecb",),
                assumptions=(),
                low=None,
                high=None,
            ),
            SimpleNamespace(
                year=2033,
                value=19,
                kind="joined line",
                sources=("ecb", "dea"),
                assumptions=("source boundary",),
                low=18,
                high=21,
            ),
            SimpleNamespace(
                year=2035,
                value=15,
                kind="projection",
                sources=("dea",),
                assumptions=(),
                low=None,
                high=None,
            ),
        ]

    result = over_years(
        f"outlook:{name}", outlook=joined, stage_years=(2032, 2038, 2042)
    )
    [series] = result["series"]
    assert series["unit"] == unit
    assert series["quantity"] == "price"
    assert series["money_year"] == 2025
    assert [
        (point["year"], point["value"], point["kind"]) for point in series["points"]
    ] == [
        (2030, 10, "published"),
        (2032, 16, "between"),
        (2033, 19, "between"),
        (2035, 15, "published"),
        (2038, 18, "between"),
        (2040, 20, "between"),
    ]
    assert series["capacity_basis"] is None
    assert [point["range_kind"] for point in series["points"]] == [None] * 5 + [
        "published"
    ]
    assert series["points"][2]["low"] == 18 and series["points"][2]["high"] == 21
    assert series["points"][-1]["low"] == 17
    assert series["points"][-1]["high"] == 23
    assert "middle of two publishers" in series["notes"]
    assert "source boundary" in series["notes"]


def test_missing_outlook_and_unknown_selector():
    assert over_years("outlook:gas")["left_out"]
    for entry in (
        "",
        "pack:unknown",
        "outlook:unknown",
        "reference:wrong:onwind:2030",
        "reference:missing",
    ):
        with pytest.raises(UnknownEntry):
            over_years(entry)


def test_money_years_within_reference_keep_separate_interpolation_domains(monkeypatch):
    load = refs.load_europe_technology_reference

    def mixed_money(technology, year):
        ref = load(technology, year)
        if year < 2040:
            return ref
        cost = ref.cost_part.overnight.model_copy(update={"currency_year": 2025})
        return ref.model_copy(
            update={"cost_part": ref.cost_part.model_copy(update={"overnight": cost})}
        )

    monkeypatch.setattr(refs, "load_europe_technology_reference", mixed_money)
    result = over_years(
        "reference:eu-dea-2026-08:onwind:2030", stage_years=(2028, 2035, 2045, 2051)
    )
    costs = {series["money_year"]: series["points"] for series in investment(result)}
    assert {
        money: [point["year"] for point in points] for money, points in costs.items()
    } == {
        2020: [2025, 2028, 2030],
        2025: [2040, 2045, 2050],
    }
