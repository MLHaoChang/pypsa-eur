# SPDX-License-Identifier: MIT
"""Compare the declared values of the regional and European defaults packs."""

from json import JSONDecodeError
from math import isfinite

from services.library.defaults_pack import loader

_REGION_NAMES = {
    "ca_federal": "Canada",
    "uk": "United Kingdom",
    "us_federal": "United States",
}


def _column(region, name, currency, pack_version):
    return {
        "id": region,
        "name": name,
        "currency": currency,
        "pack_version": pack_version,
    }


def _value(
    region,
    basis,
    value=None,
    unit=None,
    money_year=None,
    projection_year=None,
    source=None,
    source_year=None,
    low=None,
    high=None,
    why=None,
    *,
    assumed=False,
    range_kind=None,
    source_technology=None,
    includes_grid_connection=None,
):
    return {
        "region": region,
        "basis": basis,
        "value": value,
        "unit": unit,
        "money_year": money_year,
        "projection_year": projection_year,
        "source": source,
        "source_year": source_year,
        "low": low,
        "high": high,
        "why": why,
        "assumed": assumed,
        "range_kind": range_kind,
        "source_technology": source_technology,
        "includes_grid_connection": includes_grid_connection,
    }


def _regional_cell(region, pack, row, key):
    if pack is None:
        return _value(
            region, "none", why="The regional defaults pack could not be read."
        )
    info = pack.region_info
    if info and key in info.unpriced:
        return _value(
            region, "none", why="This pack has no price for this value in its currency."
        )
    if row is None:
        return _value(region, "none", why="This pack does not contain this value.")

    basis = "own"
    why = None
    if info:
        origin = info.row_source.get(key)
        if origin == "eu_fallback":
            basis = "european"
            why = f"From the European defaults pack {info.base_version}."
        elif origin != "regional":
            return _value(
                region, "none", why="This pack does not identify the value's origin."
            )
    known = (
        row.status != "not_available" and row.value is not None and isfinite(row.value)
    )
    if not known:
        why = (
            f"{why} This value is not known."
            if why
            else "This pack says this value is not known."
        )
    low, high = (row.range.low, row.range.high) if row.range else (None, None)
    low = low if known and low is not None and isfinite(low) else None
    high = high if known and high is not None and isfinite(high) else None
    range_kind = None
    if row.range and (low is not None or high is not None):
        range_kind = "assumed" if row.range.source == "assumed" else "published"
    return _value(
        region,
        basis if known else "none",
        row.value if known else None,
        row.unit,
        row.money_year,
        row.projection_year,
        row.source,
        row.source_year,
        low,
        high,
        why,
        assumed=row.illustrative,
        range_kind=range_kind,
        source_technology=row.source_technology,
        includes_grid_connection=row.includes_grid_connection,
    )


def by_region(technology) -> dict:
    """Return comparative rows without changing units, currency or pack values."""
    european = loader.load_defaults_pack()
    regions = [_column("eu", "Europe", "EUR", european.version)]
    packs = {"eu": european}
    available = sorted(
        loader.available_regions(),
        key=lambda region: (_REGION_NAMES.get(region, region), region),
    )
    for region in available:
        name = _REGION_NAMES.get(region, region)
        try:
            version = loader.typed_successor("2026-10-21", region)
            pack = loader.load_defaults_pack(version=version, region=region)
        except (
            loader.DefaultsPackError,
            OSError,
            JSONDecodeError,
            UnicodeError,
            AttributeError,
            TypeError,
        ):
            # A manifest with wrong JSON field types can fail before loader validation.
            pack = None
        info = pack.region_info if pack is not None else None
        packs[region] = pack if info is not None else None
        regions.append(
            _column(
                region,
                name,
                info.currency if info else None,
                pack.version if info else None,
            )
        )

    labels = {}
    rows_by_region = {}
    for region, pack in packs.items():
        rows = {}
        if pack is not None:
            for row in pack.cost_values:
                if row.technology == technology:
                    labels.setdefault(row.key, row.label)
                    rows[row.key] = row
        rows_by_region[region] = rows

    if not labels:
        available_technologies = sorted(
            {
                item
                for pack in packs.values()
                if pack is not None
                for item in pack.technologies()
            }
        )
        raise loader.UnknownTechnology(
            f"no technology {technology} in the defaults packs",
            available_technologies,
        )

    return {
        "technology": technology,
        "regions": regions,
        "rows": [
            {
                "key": key,
                "label": label,
                "values": [
                    _regional_cell(region, pack, rows_by_region[region].get(key), key)
                    for region, pack in packs.items()
                ],
            }
            for key, label in labels.items()
        ],
    }
