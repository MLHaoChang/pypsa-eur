# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The region a library value holds for (LIBRARY-REGION-1, LIBRARY-FALLBACK-1).

One rule in one place (`defaults_pack/region.py`): a site reads its region's pack; a value taken from the
European base says "European value, used because the site's region has none"; a money row in another currency is still refused; a site
that states no region reads the European pack as every project did before.
"""

from __future__ import annotations

import json

import pypsa
import pytest

from services.asset_schema import provenance as P
from services.library.defaults_pack import loader as D
from services.library.defaults_pack import pricing
from services.library.defaults_pack import region as G


def test_a_site_without_a_region_reads_the_european_pack_as_before():
    for none in (None, "", "europe", "Europe "):
        assert G.pack_region(none) is None
    assert G.pack_for_site(None).hash == D.load_defaults_pack().hash
    assert (
        G.pack_for_site("europe", "2026-12-25").hash
        == D.load_defaults_pack("2026-12-25").hash
    )


def test_each_site_region_names_a_pack_that_exists_and_europe_comes_first():
    assert G.site_regions()[0] == "europe"
    for site in G.site_regions():
        pack = G.pack_for_site(site)
        assert G.site_region_of(pack) == site
    assert {G.pack_region(s) for s in G.site_regions()} - {None} <= set(
        D.available_regions()
    )


def test_an_unknown_site_region_is_refused_and_names_the_known_ones():
    with pytest.raises(G.UnknownSiteRegion) as e:
        G.pack_for_site("mars")
    assert e.value.known == tuple(sorted(G.site_regions()))


def test_every_european_row_says_europe_and_is_no_stand_in():
    pack = D.load_defaults_pack()
    said = {G.value_region(pack, v.key) for v in pack.cost_values}
    assert said == {G.ValueRegion("europe", False, "from Europe")}
    assert {G.stamp_region(pack, v.key) for v in pack.cost_values} == {None}


@pytest.mark.parametrize("site", ["us", "gb", "ca"])
def test_a_regional_row_says_its_region_and_a_borrowed_one_says_stand_in(site):
    pack = G.pack_for_site(site)
    info = pack.region_info
    own = [k for k, s in info.row_source.items() if s == "regional"]
    borrowed = [k for k, s in info.row_source.items() if s == "eu_fallback"]
    assert own and borrowed
    for key in own:
        v = G.value_region(pack, key)
        assert (v.region, v.stand_in) == (site, False) and v.words.startswith("from ")
        assert G.stamp_region(pack, key) == site
    for key in borrowed:
        assert G.value_region(pack, key) == G.ValueRegion(
            "europe", True, "European value, used because the site's region has none"
        )
        assert G.stamp_region(pack, key) == "europe"
        assert pack.value(key).currency in (
            None,
            "",
        )  # never a money row in another currency


def test_a_money_row_the_region_lacks_is_still_refused():
    pack = G.pack_for_site("us")
    assert pack.region_info.unpriced
    with pytest.raises(D.MissingRegionalRow):
        pack.value(next(iter(pack.region_info.unpriced)))


def _net():
    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", p_nom=1.0)
    return n


def _priced_technology(pack) -> str:
    """A technology the region prices itself and that is priced as one part."""
    own = {
        k.split(".")[0]
        for k, s in pack.region_info.row_source.items()
        if s == "regional" and k.endswith(".investment.overnight")
    }
    return sorted(t for t in own if t not in pricing.COMPOSITE_TECHNOLOGIES)[0]


def test_pricing_from_a_regional_pack_stamps_where_each_value_comes_from():
    us = G.pack_for_site("us")
    n = _net()
    out = pricing.price_from_pack(
        n,
        "generators",
        "g",
        _priced_technology(us),
        version=us.version.split("+")[0],
        region=G.pack_region("us"),
    )
    assert out["site_region"] == "us"
    stamps = P.get(n, "Generator", "g")
    assert stamps["overnight_cost"]["region"] == "us"
    assert G.stamped_words("us") == "from the US"
    regions = {f: s.get("region") for f, s in stamps.items() if f != "discount_rate"}
    assert set(regions.values()) <= {"us", "europe"} and None not in regions.values()
    for field, stamp in stamps.items():
        if stamp.get("fallback") == "eu_fallback":
            assert stamp["region"] == "europe", field
            assert (
                G.stamped_words(stamp["region"], stamp["fallback"])
                == "European value, used because the site's region has none"
            )
    assert "region" not in stamps.get(
        "discount_rate", {}
    )  # the rate is the European base's finance default


def test_pricing_from_the_european_pack_writes_the_stamps_it_always_wrote():
    n = _net()
    out = pricing.price_from_pack(n, "generators", "g", "onwind", version="2026-12-25")
    assert out["site_region"] == "europe"
    for stamp in P.get(n, "Generator", "g").values():
        assert "region" not in stamp and "fallback" not in stamp
        assert (
            G.stamped_words(stamp.get("region"), stamp.get("fallback")) == "from Europe"
        )


def test_the_regions_are_data():
    table = json.loads(G._REGIONS_FILE.read_text(encoding="utf-8"))
    assert set(table["regions"]) == set(G.site_regions())
    assert all(
        {"option", "label", "from", "pack_region"} <= set(r)
        for r in table["regions"].values()
    )
    # words for both layers of LIBRARY-FALLBACK-1; no row is worldwide yet
    assert set(table["used_for_lack"]) == {"europe", "worldwide"}


def test_the_desktop_build_ships_the_regions_file():
    """Second pass on #3627: the loader is a module and is collected by import, its data file is not.
    Without this entry ``pack_for_site`` fails in the desktop app, also for a site in Europe."""
    from pathlib import Path

    spec = (Path(__file__).resolve().parents[2] / "pypsa-gui.spec").read_text(
        encoding="utf-8"
    )
    assert (
        G._REGIONS_FILE.name == "regions.json"
        and G._REGIONS_FILE.parent.name == "defaults_pack"
    )
    assert (
        '(str(BACKEND / "services" / "library" / "defaults_pack" / "regions.json"),\n'
        '     "services/library/defaults_pack"),'
    ) in spec
