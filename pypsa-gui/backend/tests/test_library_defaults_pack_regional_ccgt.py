# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""LG-18: the regional packs gain combined-cycle gas rows in their own currency (new versions
`2026-12-20+<region>`), with no EUR substitution.

Every expected number is a literal written out from the source cell (UK DESNZ Annex A 2025
col AH 'Gas CCGT 93% Load Factor', CER EF2026 'Natural Gas Combined Cycle' ON/CM/2030,
EIA AEO2025 Table 1-2 case 6); none is computed through the loader."""

from __future__ import annotations

import csv
import json
from decimal import Decimal
from pathlib import Path

import pytest

from services.library.defaults_pack import loader as D
from services.library.defaults_pack import pricing

NEW = "2026-12-20"
OLD = "2026-10-26"
EU_BASE = "2026-12-19"
EU_LATEST = "2026-12-22"  # integrated design 27: the 110/33 kV campus transformers
FIXTURES = Path(__file__).parent / "fixtures" / "defaults_pack"
REGIONS = {"ca_federal": "CAD", "uk": "GBP", "us_federal": "USD"}
COPIED_ROWS = {"uk": 9, "ca_federal": 9, "us_federal": 6}
CCGT_KEYS = (
    "ccgt.investment.overnight",
    "ccgt.investment.fom_share",
    "ccgt.investment.lifetime",
    "ccgt.investment.vom",
)

# region -> key -> (original_value, original_unit, pack_value, money_year)
EXPECTED = {
    "uk": {  # (pre-dev 20 + construction 1000) GBP/kW; FOM (16000 + insurance 2500)/1000/1020
        "ccgt.investment.overnight": (
            Decimal("1020"),
            "GBP/kW",
            Decimal("1020000"),
            "2024",
        ),
        "ccgt.investment.fom_share": (
            Decimal("1.8137"),
            "%/year",
            Decimal("0.018137"),
            None,
        ),
        "ccgt.investment.lifetime": (Decimal("25"), "years", Decimal("25"), None),
        "ccgt.investment.vom": (Decimal("5"), "GBP/MWh", Decimal("5"), "2024"),
    },
    "ca_federal": {  # 72.98 / 2087.42 = 3.4962 %
        "ccgt.investment.overnight": (
            Decimal("2087.42"),
            "CAD/kW",
            Decimal("2087420"),
            "2025",
        ),
        "ccgt.investment.fom_share": (
            Decimal("3.4962"),
            "%/year",
            Decimal("0.034962"),
            None,
        ),
        "ccgt.investment.lifetime": (Decimal("30"), "years", Decimal("30"), None),
        "ccgt.investment.vom": (Decimal("3.62"), "CAD/MWh", Decimal("3.62"), "2025"),
    },
    "us_federal": {  # 15.51 / 921 = 1.6840 %; the study states no lifetime
        "ccgt.investment.overnight": (
            Decimal("921"),
            "USD/kW",
            Decimal("921000"),
            "2023",
        ),
        "ccgt.investment.fom_share": (
            Decimal("1.6840"),
            "%/year",
            Decimal("0.016840"),
            None,
        ),
        "ccgt.investment.vom": (Decimal("3.33"), "USD/MWh", Decimal("3.33"), "2023"),
    },
}


@pytest.fixture(autouse=True)
def _fresh():
    D._cached.cache_clear()
    D._cached_region.cache_clear()
    yield
    D._cached.cache_clear()
    D._cached_region.cache_clear()


def _cells(version: str, region: str) -> list[dict]:
    path = D.VERSIONS_DIR / f"{version}+{region}" / "source_cells.csv"
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


# -- LG-18-01 -----------------------------------------------------------------------------


@pytest.mark.parametrize("region", sorted(EXPECTED))
def test_lg_18_01_the_ccgt_rows_carry_the_source_values_in_the_new_version_only(region):
    new = D.load_defaults_pack(NEW, region=region)
    for key, (orig, orig_unit, packv, year) in EXPECTED[region].items():
        v = new.value(key)
        assert Decimal(str(v.original_value)) == orig, key
        assert v.original_unit == orig_unit, key
        assert Decimal(str(v.value)) == packv, key
        assert v.currency == (REGIONS[region] if year else None), key
        assert v.money_year == (int(year) if year else None), key
        assert new.region_info.row_source[key] == "regional"
    old = D.load_defaults_pack(OLD, region=region)
    for key in CCGT_KEYS:
        with pytest.raises((D.MissingRegionalRow, D.UnknownPackValue)):
            old.value(key)


# -- LG-18-02 / LG-02-05 ---------------------------------------------------------------------


@pytest.mark.parametrize("region", sorted(REGIONS))
def test_lg_18_02_a_money_key_still_missing_refuses_by_name_and_no_eur_row_exists(
    region,
):
    pack = D.load_defaults_pack(NEW, region=region)
    for key in (
        "scgt.investment.overnight",
        "ccgt.investment.start_cost",
        "battery.power.overnight",
        "electrolysis.investment.overnight",
    ):
        with pytest.raises(D.MissingRegionalRow) as exc:
            pack.value(key)
        assert region in str(exc.value) and REGIONS[region] in str(exc.value)
    for v in pack.cost_values:
        assert v.currency in (None, REGIONS[region]), v.key
        assert not v.unit.startswith("EUR"), v.key
        if v.currency is not None:
            assert v.value not in (None, 0), v.key
    with pytest.raises(D.MissingRegionalRow):
        pricing.price_from_pack(
            _net(), "generators", "g", "scgt", version=NEW, region=region
        )


def _net():
    pypsa = pytest.importorskip("pypsa")
    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b")
    return n


@pytest.mark.parametrize("region", sorted(REGIONS))
def test_lg_02_05_the_new_regional_version_sits_on_the_current_eu_base_and_never_falls_back_to_eur(
    region,
):
    pins = json.loads((FIXTURES / "pack_hashes.json").read_text())["generic_defaults"]
    pack = D.load_defaults_pack(region=region)
    assert pack.version == f"{NEW}+{region}"
    info = pack.region_info
    assert info.base_version == EU_BASE and info.base_hash == pins[EU_BASE]
    assert info.currency == REGIONS[region]
    eur_rows = [k for k, cur in info.unpriced.items() if cur == "EUR"]
    assert (
        "ccgt.investment.start_cost" in eur_rows
    )  # still EUR-only upstream, so refused here
    assert not any(v.currency == "EUR" for v in pack.cost_values)


# -- LG-18-03 ----------------------------------------------------------------------------------


@pytest.mark.parametrize("region", sorted(REGIONS))
def test_lg_18_03_technical_ccgt_rows_keep_applicability_without_a_local_price(region):
    pack = D.load_defaults_pack(NEW, region=region)
    eu = D.load_defaults_pack(EU_BASE)
    for key in (
        "ccgt.investment.min_load",
        "ccgt.investment.ramp",
        "ccgt.investment.start_time_warm",
        "ccgt.investment.efficiency",
    ):
        assert pack.region_info.row_source[key] == "eu_fallback"
        v = pack.value(key)
        assert v.currency is None and v.value == eu.value(key).value
        assert "kEUR" not in v.unit and not v.unit.startswith("EUR")


# -- LG-18-04 ----------------------------------------------------------------------------------


@pytest.mark.parametrize("region", sorted(REGIONS))
def test_lg_18_04_old_overlays_are_untouched_and_the_new_one_copies_their_rows_byte_for_byte(
    region,
):
    pins = json.loads((FIXTURES / "regional_pack_hashes.json").read_text())[
        "generic_defaults_regional"
    ]
    assert pins[f"{NEW}+{region}"] == D.load_defaults_pack(NEW, region=region).hash
    assert D.load_defaults_pack(OLD, region=region).hash == pins[f"{OLD}+{region}"]
    assert D.load_defaults_pack(OLD, region=region).region_info.base_version == OLD

    def rows(version):
        path = D.VERSIONS_DIR / f"{version}+{region}" / "values.csv"
        with path.open(encoding="utf-8", newline="") as fh:
            return {r["key"]: r for r in csv.DictReader(fh)}

    old, new = rows(OLD), rows(NEW)
    assert len(old) == COPIED_ROWS[region]
    for key, row in old.items():
        assert new[key] == row, key
    assert set(new) - set(old) == set(EXPECTED[region])
    cells_old = {(c["key"], c["locator"], c["value"]) for c in _cells(OLD, region)}
    cells_new = {(c["key"], c["locator"], c["value"]) for c in _cells(NEW, region)}
    assert cells_old <= cells_new


# -- LG-18-05 ----------------------------------------------------------------------------------


@pytest.mark.parametrize("region", sorted(REGIONS))
def test_lg_18_05_projection_year_is_distinct_from_the_money_year(region):
    pack = D.load_defaults_pack(NEW, region=region)
    money = {"uk": 2024, "ca_federal": 2025, "us_federal": 2023}[region]
    v = pack.value("ccgt.investment.overnight")
    assert v.money_year == money
    if region != "us_federal":  # the EIA study states no projection year
        assert v.projection_year == 2030 and v.projection_year != v.money_year
    assert v.price_basis == "real"
    assert pack.region_info.currency == REGIONS[region]


# -- L1 units -----------------------------------------------------------------------------------


def test_l1_new_vom_units_map_each_currency_to_itself_only():
    table = D.UNIT_CONVERSIONS
    for cur in REGIONS.values():
        assert table[(f"{cur}/MWh", f"{cur}/MWh")] == 1.0
    for src, dst in table:
        if src.split("/")[0] in REGIONS.values():
            assert dst.split("/")[0] == src.split("/")[0], (src, dst)


# -- L3 convention parity ------------------------------------------------------------------------


def _roles(region: str, tech: str, parameter: str) -> set[str]:
    """The source-cell role each row cites, stripped of its technology/column/case."""
    out = set()
    for c in _cells(NEW, region):
        if c["key"] != f"{tech}.investment.{parameter}":
            continue
        loc = c["locator"]
        if region == "uk":  # "sheet ... cell AH8 (Pre-development Cost, Medium; ...)"
            out.add(loc.split("(", 1)[1].split(";", 1)[0])
        elif region == "ca_federal":  # "...; Field=Overnight Capital Cost"
            out.add(loc.rsplit("Field=", 1)[1])
        else:  # "Table 1-2 ..., Case N (...), Capital Cost"
            out.add(loc.rsplit("), ", 1)[1])
    return out


@pytest.mark.parametrize("region", sorted(REGIONS))
def test_l3_each_ccgt_field_cites_the_same_cell_roles_as_the_existing_gas_row(region):
    for parameter in ("overnight", "fom_share", "lifetime"):
        gas = _roles(region, "gas-genset", parameter)
        if not gas:  # the US study states no lifetime for either
            assert not _roles(region, "ccgt", parameter)
            continue
        assert _roles(region, "ccgt", parameter) == gas, (region, parameter)
    # the literal roles, so a change to the existing rows is also seen
    expected = {
        "uk": (
            {"Pre-development Cost, Medium", "Construction Cost, Medium"},
            {"Fixed O&M", "Insurance"},
        ),
        "ca_federal": (
            {"Overnight Capital Cost"},
            {"Fixed O&M Cost", "Overnight Capital Cost"},
        ),
        "us_federal": ({"Capital Cost"}, {"Fixed O&M Cost", "Capital Cost"}),
    }[region]
    assert _roles(region, "ccgt", "overnight") == expected[0]
    assert _roles(region, "ccgt", "fom_share") == expected[1]
    for c in _cells(NEW, region):
        assert "Infrastructure" not in c["locator"] and "Connection" not in c["locator"]


def test_l3_ca_ccgt_overnight_excludes_the_connection_field_like_the_ocgt_row():
    cells = _cells(NEW, "ca_federal")
    for tech in ("gas-genset", "ccgt"):
        fields = [
            c["locator"] for c in cells if c["key"] == f"{tech}.investment.overnight"
        ]
        assert fields and all("Field=Overnight Capital Cost" in f for f in fields)
        assert not any("Connection" in f for f in fields)
    ccgt = [c for c in cells if c["key"].startswith("ccgt.")]
    assert all(
        "Technology=Natural Gas Combined Cycle" in c["locator"]
        and "Province/Territory=ON" in c["locator"]
        and "Year=2030" in c["locator"]
        for c in ccgt
    )


def test_l3_us_ccgt_cites_table_1_2_case_6():
    cells = _cells(NEW, "us_federal")
    ccgt = [c for c in cells if c["key"].startswith("ccgt.")]
    assert ccgt and all(
        "Table 1-2" in c["locator"] and "Case 6" in c["locator"] for c in ccgt
    )


# -- L5 eu_fallback -----------------------------------------------------------------------------


def test_l5_every_eu_fallback_row_in_the_new_versions_equals_the_eu_base_and_is_flagged():
    eu = D.load_defaults_pack(EU_BASE)
    for region in REGIONS:
        pack = D.load_defaults_pack(NEW, region=region)
        fallbacks = [
            k for k, s in pack.region_info.row_source.items() if s == "eu_fallback"
        ]
        assert fallbacks
        for key in fallbacks:
            v, ref = pack.value(key), eu.value(key)
            assert v.currency is None
            assert (v.value, v.unit, v.source) == (ref.value, ref.unit, ref.source), key
    us = D.load_defaults_pack(NEW, region="us_federal")
    assert us.region_info.row_source["ccgt.investment.lifetime"] == "eu_fallback"
    assert (
        us.value("ccgt.investment.lifetime").value == 25.0
    )  # the EU 2026-12-19 CCGT life


# -- L7 / L8 default shift --------------------------------------------------------------------------


@pytest.mark.parametrize("region", sorted(REGIONS))
def test_l7_l8_the_default_per_region_is_the_new_version_and_a_pinned_read_keeps_the_old(
    region,
):
    assert D.load_defaults_pack(region=region).version == f"{NEW}+{region}"
    assert D.available_versions()[-1] == EU_LATEST and not any(
        "+" in v for v in D.available_versions()
    )
    old = D.load_defaults_pack(OLD, region=region)
    assert old.version == f"{OLD}+{region}"
    # a priced result made on the pinned version still reads the pinned rows and hash
    out = pricing.price_from_pack(
        _net(), "generators", "g", "onwind", version=OLD, region=region
    )
    assert out["pack_version"] == f"{OLD}+{region}"
    assert out["pack_hash"] == D.load_defaults_pack(OLD, region=region).hash
    new = pricing.price_from_pack(
        _net(), "generators", "g", "onwind", version=NEW, region=region
    )
    assert new["currency"] == out["currency"] == REGIONS[region]


_VERSIONED_CALLS = {"load_defaults_pack": 0, "price_from_pack": None, "pack_prices": 0}


def _unversioned_region_calls(source: str) -> list[int]:
    """Lines of calls that pass `region` but no usable version: the version is missing, the
    constant None, or a name the module assigns None."""
    import ast

    tree = ast.parse(source)
    none_names = {
        t.id
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        and isinstance(n.value, ast.Constant)
        and n.value.value is None
        for t in n.targets
        if isinstance(t, ast.Name)
    }
    bad = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
        if name not in _VERSIONED_CALLS:
            continue
        kws = {k.arg: k.value for k in n.keywords}
        pos = _VERSIONED_CALLS[name]
        has_region = "region" in kws or (name == "pack_prices" and len(n.args) > 1)
        if not has_region:
            continue
        version = kws.get("version")
        if version is None and pos is not None and len(n.args) > pos:
            version = n.args[pos]
        if (
            version is None
            or (isinstance(version, ast.Constant) and version.value is None)
            or (isinstance(version, ast.Name) and version.id in none_names)
        ):
            bad.append(n.lineno)
    return bad


def test_l7_the_guard_kills_the_literal_and_the_variable_forms():
    assert _unversioned_region_calls("load_defaults_pack(region='uk')") == [1]
    assert _unversioned_region_calls("load_defaults_pack(None, region='uk')") == [1]
    assert _unversioned_region_calls(
        "v = None\nload_defaults_pack(v, region='uk')"
    ) == [2]
    assert _unversioned_region_calls(
        "price_from_pack(n, 'c', 'g', 't', version=None, region='uk')"
    ) == [1]
    assert _unversioned_region_calls(
        "v = None\nprice_from_pack(n, 'c', 'g', 't', version=v, region='uk')"
    ) == [2]
    assert _unversioned_region_calls(
        "price_from_pack(n, 'c', 'g', 't', region='uk')"
    ) == [1]
    assert _unversioned_region_calls("pack_prices(None, 'uk')") == [1]
    assert _unversioned_region_calls("load_defaults_pack(version, region=r)") == []
    assert (
        _unversioned_region_calls(
            "price_from_pack(n, 'c', 'g', 't', version=v, region=r)"
        )
        == []
    )


def test_l7_the_readers_take_the_version_as_a_required_argument():
    import inspect

    from services.adequacy import dc_backup

    for fn in (pricing.price_from_pack, dc_backup.pack_prices):
        param = inspect.signature(fn).parameters["version"]
        assert param.default is inspect.Parameter.empty, fn.__name__


def test_l7_no_reader_outside_the_loader_asks_for_a_region_without_a_version():
    root = Path(D.__file__).resolve().parents[3]
    offenders = []
    for path in root.rglob("*.py"):
        rel = path.relative_to(root).as_posix()
        if rel.startswith("tests/") or ".pixi" in rel or "node_modules" in rel:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "region" not in text:
            continue
        try:
            offenders += [f"{rel}:{n}" for n in _unversioned_region_calls(text)]
        except SyntaxError:
            continue
    assert offenders == []
