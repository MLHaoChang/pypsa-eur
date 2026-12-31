# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The region a library value holds for, and the pack a site's region reads (LIBRARY-REGION-1, -FALLBACK-1).

The one place for the rule: a site reads its own region's row; where the region has none, the European row
that the regional pack falls back to, named as used for lack of the region's own; a money row in another currency is never
substituted (`MissingRegionalRow`). A value from another region is never used silently: `value_region` says
where each value comes from. The regions are data (`regions.json`); nothing infers a site's region.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from services.library.defaults_pack.loader import (
    DefaultsPack,
    DefaultsPackLookupError,
    load_defaults_pack,
)

EUROPE = "europe"
_REGIONS_FILE = Path(__file__).with_name("regions.json")


class UnknownSiteRegion(DefaultsPackLookupError):
    code = "defaults_pack_site_region_unknown"


@dataclass(frozen=True)
class ValueRegion:
    """Where one pack value comes from: `region` (a key of `regions.json`), whether it stands in for a
    region that has no row of its own, and the words a page shows."""

    region: str
    stand_in: bool
    words: str


@lru_cache(maxsize=1)
def _table() -> dict:
    return json.loads(_REGIONS_FILE.read_text(encoding="utf-8"))


def site_regions() -> tuple[str, ...]:
    """Every region a site can state, Europe first."""
    return tuple(sorted(_table()["regions"], key=lambda r: (r != EUROPE, r)))


def _entry(site_region: str | None) -> tuple[str, dict]:
    key = EUROPE if site_region in (None, "") else str(site_region).strip().lower()
    regions = _table()["regions"]
    if key not in regions:
        raise UnknownSiteRegion(
            f"the library has no region “{site_region}”", site_regions()
        )
    return key, regions[key]


def pack_region(site_region: str | None) -> str | None:
    """The `region=` argument of `load_defaults_pack` for a site in `site_region`; None is the European pack
    (also for a site that states no region, which is what every project did before regions)."""
    return _entry(site_region)[1]["pack_region"]


def pack_for_site(site_region: str | None, version: str | None = None) -> DefaultsPack:
    """The pack a site in `site_region` reads; `version` as `load_defaults_pack` takes it."""
    return load_defaults_pack(version, region=pack_region(site_region))


def site_region_of(pack: DefaultsPack) -> str:
    """The site region whose pack `pack` is."""
    info = pack.region_info
    if info is None:
        return EUROPE
    for key, entry in _table()["regions"].items():
        if entry["pack_region"] == info.region:
            return key
    return (
        info.region
    )  # a pack region no site region names yet: its own id, never another region's


def value_region(pack: DefaultsPack, key: str) -> ValueRegion:
    """Where `pack`'s row `key` comes from. A regional pack's row taken from the European base is a
    stand-in and says so."""
    info = pack.region_info
    table = _table()
    if info is not None and info.row_source.get(key) == "eu_fallback":
        return ValueRegion(EUROPE, True, table["used_for_lack"][EUROPE])
    region = site_region_of(pack)
    entry = table["regions"].get(region)
    return ValueRegion(region, False, entry["from"] if entry else f"from {region}")


def stamp_region(pack: DefaultsPack, key: str) -> str | None:
    """What a provenance stamp records for `key`: nothing for the European pack (its stamps are what they
    always were, and a stamp without a region reads as Europe), else the region the value comes from."""
    return None if pack.region_info is None else value_region(pack, key).region


def stamped_words(region: str | None, fallback: str | None = None) -> str:
    """The words for a stamp's `region` and `fallback` (a stamp from before regions has neither)."""
    table = _table()
    if fallback == "eu_fallback":
        return table["used_for_lack"][EUROPE]
    key = EUROPE if region in (None, "") else str(region)
    entry = table["regions"].get(key)
    return entry["from"] if entry else f"from {key}"
