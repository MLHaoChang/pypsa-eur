# SPDX-License-Identifier: MIT
"""Regional comparison must reproduce the native pack, including gaps."""

import json

import pytest

from services.library.defaults_pack import loader
from services.library.regional_values import by_region


@pytest.fixture(scope="module")
def packs():
    return {
        "eu": loader.load_defaults_pack(),
        **{
            region: loader.load_defaults_pack(region=region)
            for region in loader.available_regions()
        },
    }


def cells_by_key(answer):
    return {
        row["key"]: {cell["region"]: cell for cell in row["values"]}
        for row in answer["rows"]
    }


def test_every_regional_value_matches_the_native_pack(packs):
    technologies = sorted(
        {technology for pack in packs.values() for technology in pack.technologies()}
    )
    for technology in technologies:
        answer = by_region(technology)
        assert answer.keys() == {"technology", "regions", "rows"}
        assert answer["technology"] == technology
        assert [
            (region["id"], region["name"], region["currency"])
            for region in answer["regions"]
        ] == [
            ("eu", "Europe", "EUR"),
            ("ca_federal", "Canada", "CAD"),
            ("uk", "United Kingdom", "GBP"),
            ("us_federal", "United States", "USD"),
        ]
        region_ids = [column["id"] for column in answer["regions"]]
        for column in answer["regions"]:
            assert column["pack_version"] == packs[column["id"]].version
        cells = cells_by_key(answer)
        assert len(answer["rows"]) == len(cells)
        assert set(cells) == {
            row.key
            for pack in packs.values()
            for row in pack.cost_values
            if row.technology == technology
        }
        for row in answer["rows"]:
            assert [cell["region"] for cell in row["values"]] == region_ids
            assert row["label"]
        for key, columns in cells.items():
            for region, pack in packs.items():
                cell = columns[region]
                assert cell.keys() == {
                    "region",
                    "basis",
                    "value",
                    "unit",
                    "money_year",
                    "projection_year",
                    "source",
                    "source_year",
                    "low",
                    "high",
                    "why",
                    "assumed",
                    "range_kind",
                    "source_technology",
                    "includes_grid_connection",
                }
                try:
                    native = pack.value(key)
                except (loader.MissingRegionalRow, loader.UnknownPackValue):
                    assert (
                        cell["basis"] == "none"
                        and cell["value"] is None
                        and cell["why"]
                    )
                    continue
                if native.status == "not_available" or native.value is None:
                    assert (
                        cell["basis"] == "none"
                        and cell["value"] is None
                        and cell["why"]
                    )
                    continue
                assert cell["value"] == native.value
                assert cell["unit"] == native.unit
                assert cell["money_year"] == native.money_year
                assert cell["projection_year"] == native.projection_year
                assert cell["source"] == native.source
                assert cell["source_year"] == native.source_year
                assert cell["assumed"] is native.illustrative
                assert cell["source_technology"] == native.source_technology
                assert (
                    cell["includes_grid_connection"] == native.includes_grid_connection
                )
                range_kind = None
                if native.range:
                    range_kind = (
                        "assumed" if native.range.source == "assumed" else "published"
                    )
                assert cell["range_kind"] == range_kind
                assert (cell["low"], cell["high"]) == (
                    native.range.low if native.range else None,
                    native.range.high if native.range else None,
                )
                info = pack.region_info
                if info and info.row_source[key] == "eu_fallback":
                    assert (
                        cell["basis"] == "european" and info.base_version in cell["why"]
                    )
                else:
                    assert cell["basis"] == "own"
        json.dumps(answer, allow_nan=False)


def test_wind_uses_the_four_declared_money_bases_and_battery_is_unpriced(packs):
    wind = cells_by_key(by_region("onwind"))["onwind.investment.overnight"]
    for region, currency in (
        ("eu", "EUR"),
        ("uk", "GBP"),
        ("us_federal", "USD"),
        ("ca_federal", "CAD"),
    ):
        native = packs[region].value("onwind.investment.overnight")
        assert native.currency == currency
        assert wind[region]["unit"].startswith(f"{currency}/")
        assert wind[region]["value"] == native.value
        assert wind[region]["money_year"] == native.money_year
    battery = cells_by_key(by_region("battery"))["battery.power.overnight"]
    assert battery["eu"]["value"] == packs["eu"].value("battery.power.overnight").value
    assert all(
        battery[region]["value"] is None
        for region in ("uk", "us_federal", "ca_federal")
    )


@pytest.mark.parametrize("technology", ["sofc", "pemfc"])
def test_fuel_cell_splits_are_assumptions_even_when_a_study_is_cited(technology, packs):
    cells = cells_by_key(by_region(technology))
    for part in ("stack", "bop"):
        key = f"{technology}.{part}.overnight"
        native = packs["eu"].value(key)
        cell = cells[key]["eu"]
        assert cell["value"] == native.value
        assert (
            cell["source"] == native.source and "Danish Energy Agency" in cell["source"]
        )
        assert cell["assumed"] is True
        assert cell["range_kind"] == "assumed"


def test_gas_investments_show_each_machine_and_grid_connection(packs):
    key = "gas-genset.investment.overnight"
    cells = cells_by_key(by_region("gas-genset"))[key]
    assert len({cell["source_technology"] for cell in cells.values()}) == 4
    for region, cell in cells.items():
        row = packs[region].value(key)
        assert cell["source_technology"] == row.source_technology
        assert cell["includes_grid_connection"] == row.includes_grid_connection
    assert cells["uk"]["includes_grid_connection"] is False
    assert cells["ca_federal"]["includes_grid_connection"] is False
    assert cells["eu"]["range_kind"] == "published"


@pytest.mark.parametrize(
    "failure", ["loader error", "list manifest", "numeric sources"]
)
def test_a_broken_region_leaves_a_diagnostic_column(
    monkeypatch, packs, tmp_path, failure
):
    directory = tmp_path / packs["uk"].version
    directory.mkdir()
    if failure == "list manifest":
        (directory / "manifest.json").write_text("[]", encoding="utf-8")
    elif failure == "numeric sources":
        original = loader.VERSIONS_DIR / packs["uk"].version / "manifest.json"
        manifest = json.loads(original.read_text(encoding="utf-8"))
        manifest["sources"] = 42
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    def load(version=None, *, region=None):
        assert version == ("2026-12-20" if region else None)
        if region == "uk":
            if failure == "loader error":
                raise loader.DefaultsPackError("a synthetic corrupt pack")
            return loader.parse_regional_dir(directory)
        return packs[region or "eu"]

    monkeypatch.setattr(loader, "load_defaults_pack", load)
    answer = by_region("onwind")
    [broken] = [column for column in answer["regions"] if column["id"] == "uk"]
    assert broken == {
        "id": "uk",
        "name": "United Kingdom",
        "currency": None,
        "pack_version": None,
    }
    for cells in cells_by_key(answer).values():
        assert cells["uk"]["basis"] == "none"
        assert cells["uk"]["value"] is None
        assert "could not be read" in cells["uk"]["why"]
    wind = cells_by_key(answer)["onwind.investment.overnight"]
    for region in ("eu", "ca_federal", "us_federal"):
        assert (
            wind[region]["value"]
            == packs[region].value("onwind.investment.overnight").value
        )


def test_empty_region_set_and_unknown_technology(monkeypatch):
    monkeypatch.setattr(loader, "available_regions", lambda: ())
    answer = by_region("onwind")
    assert [region["id"] for region in answer["regions"]] == ["eu"]
    with pytest.raises(
        loader.UnknownTechnology,
        match="no technology unlisted technology in the defaults packs",
    ):
        by_region("unlisted technology")


def test_null_and_zero_are_distinguished_and_unknown_region_id_is_preserved(
    monkeypatch, packs
):
    actual = packs["uk"]
    changes = {"onwind.investment.overnight": None, "onwind.investment.fom_share": 0.0}
    values = [
        row.model_copy(update={"value": changes[row.key]})
        if row.key in changes
        else row
        for row in actual.cost_values
    ]
    custom = actual.model_copy(update={"cost_values": values})
    monkeypatch.setattr(loader, "available_regions", lambda: ("new_region",))
    monkeypatch.setattr(
        loader,
        "load_defaults_pack",
        lambda version=None, *, region=None: custom if region else packs["eu"],
    )
    answer = by_region("onwind")
    assert answer["regions"][1]["name"] == "new_region"
    cells = cells_by_key(answer)
    missing = cells["onwind.investment.overnight"]["new_region"]
    assert missing["value"] is None and missing["basis"] == "none"
    assert "not known" in missing["why"]
    zero = cells["onwind.investment.fom_share"]["new_region"]
    assert zero["value"] == 0.0 and zero["basis"] != "none"


def test_unknown_european_fallback_still_names_its_source_pack(monkeypatch, packs):
    actual = packs["uk"]
    info = actual.region_info
    assert info is not None
    fallback = next(
        row for row in actual.cost_values if info.row_source[row.key] == "eu_fallback"
    )
    values = [
        row.model_copy(update={"value": None}) if row.key == fallback.key else row
        for row in actual.cost_values
    ]
    custom = actual.model_copy(update={"cost_values": values})
    monkeypatch.setattr(loader, "available_regions", lambda: ("uk",))
    monkeypatch.setattr(
        loader,
        "load_defaults_pack",
        lambda version=None, *, region=None: custom if region else packs["eu"],
    )
    cell = cells_by_key(by_region(fallback.technology))[fallback.key]["uk"]
    assert cell["basis"] == "none" and cell["value"] is None
    assert "not known" in cell["why"] and info.base_version in cell["why"]
    assert cell["source"] == fallback.source
    assert cell["source_year"] == fallback.source_year
