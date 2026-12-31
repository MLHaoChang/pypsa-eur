"""One source for the unit size (E6-23): what splits an asset of several units, for every reader."""

import math
from types import SimpleNamespace

import pypsa
import pytest

from services.adequacy.unit_sizes import (
    MAX_UNITS,
    UnitSizeConflict,
    UnitSizeError,
    UnitSplit,
    unit_sizes,
)


def network(**mod):
    n = pypsa.Network()
    n.add("Bus", "b")
    for name in ("g", "h"):
        n.add("Generator", name, bus="b", p_nom=40.0, p_nom_mod=mod.get(name, 0.0))
    return n


def cfg(**units):
    return SimpleNamespace(firm_power_unit_mw=units or None)


def island(value, source="user"):
    return {
        "units": {
            "g": {"kind": "genset", "unit_mw": {"value": value, "source": source}}
        }
    }


def split(mw=40.0, n=None, c=None, isl=None):
    return unit_sizes(n or network(), "Generator", ["g"], {"g": mw}, c or cfg(), isl)[
        "g"
    ]


@pytest.mark.parametrize(
    "mw, sizes",
    [
        (40.0, (10.0, 10.0, 10.0, 10.0)),
        (
            110 / 3,
            (10.0, 10.0, 10.0, 20 / 3),
        ),  # the data centre template's new generator, by hand
        (7.0, (7.0,)),
        (30.005, (10.0, 10.0, 10.005)),  # the solver's rounding joins the last unit
        (29.995, (10.0, 10.0, 9.995)),
        (0.005, ()),  # nothing but rounding: no unit
        (0.0, ()),
    ],
)
def test_whole_units_and_the_rest_as_the_last_one(mw, sizes):
    got = split(mw, c=cfg(g=10.0))
    assert got.sizes_mw == pytest.approx(sizes) and not got.assumed
    if sizes:
        assert sum(got.sizes_mw) == pytest.approx(mw)


def test_the_order_of_the_sources():
    same = network(g=10.0)
    assert "Unit size field" in split(n=same, c=cfg(g=10.0), isl=island(10.0)).source
    assert "build step" in split(n=same, isl=island(10.0)).source
    got = split(isl=island(20.0))
    assert got.sizes_mw == (20.0, 20.0) and "island" in got.source and not got.assumed


def test_without_a_size_the_asset_is_one_unit_and_says_it_is_assumed():
    assert split() == UnitSplit(
        (40.0,), "no unit size entered: counted as one unit", True
    )
    assert split(isl={"units": {"g": {"unit_mw": None}}}).sizes_mw == (40.0,)


def test_a_size_the_app_assumed_is_marked_and_gives_way_to_one_that_was_entered():
    got = split(isl=island(10.0, "assumed"))
    assert got.sizes_mw == (10.0,) * 4 and got.assumed
    for kw in ({"c": cfg(g=20.0)}, {"n": network(g=20.0)}):
        won = split(isl=island(10.0, "assumed"), **kw)
        assert won.sizes_mw == (20.0, 20.0) and not won.assumed
        assert (
            "10 MW" in won.source and "assumed" in won.source
        )  # the reader learns what was set aside


@pytest.mark.parametrize(
    "kw, places",
    [
        (
            {"c": cfg(g=20.0), "isl": island(10.0)},
            ("Unit size field", "island settings"),
        ),
        ({"c": cfg(g=20.0), "n": network(g=10.0)}, ("Unit size field", "build step")),
        (
            {"n": network(g=20.0), "isl": island(10.0)},
            ("build step", "island settings"),
        ),
    ],
)
def test_two_different_sizes_that_were_entered_are_refused_by_name(kw, places):
    with pytest.raises(UnitSizeConflict) as err:
        split(**kw)
    assert all(p in str(err.value) for p in ("g", "10 MW", "20 MW", *places))


def test_an_unknown_capacity_stays_unknown():
    got = split(math.nan, c=cfg(g=10.0))
    assert len(got.sizes_mw) == 1 and math.isnan(got.sizes_mw[0]) and got.assumed


@pytest.mark.parametrize("bad", [0.0, -5.0, math.nan, math.inf, "ten", True])
def test_an_entered_size_that_is_no_size_is_refused(bad):
    with pytest.raises(UnitSizeError, match="g"):
        split(c=cfg(g=bad))


def test_a_whole_number_too_large_for_the_calculation_is_named_as_such():
    with pytest.raises(UnitSizeError, match="got a number that is too large"):
        split(c=cfg(g=10**400))
    with pytest.raises(UnitSizeError, match="got -5"):
        split(c=cfg(g=-5.0))


def test_a_size_that_gives_too_many_units_is_refused():
    assert len(split(float(MAX_UNITS), c=cfg(g=1.0)).sizes_mw) == MAX_UNITS
    with pytest.raises(UnitSizeError, match="g"):
        split(MAX_UNITS + 1.0, c=cfg(g=1.0))


def test_each_asset_has_its_own_size_and_the_network_is_not_changed():
    n = network(h=20.0)
    before = n.generators.copy()
    got = unit_sizes(n, "Generator", ["g", "h"], {"g": 40.0, "h": 40.0}, cfg(g=10.0))
    assert [len(got[x].sizes_mw) for x in ("g", "h")] == [4, 2]
    assert n.generators.equals(before)


def test_the_island_settings_speak_of_generators_and_links_only():
    n = network()
    n.add("StorageUnit", "g", bus="b", p_nom=40.0)
    assert unit_sizes(n, "StorageUnit", ["g"], {"g": 40.0}, cfg(), island(10.0))[
        "g"
    ].sizes_mw == (40.0,)


def test_the_island_settings_are_read_as_the_app_loads_them(tmp_path):
    """The app validates the settings of a project on reading them, which gives them another form."""
    import json

    from project_templates.eh_templates import ISLAND_CONFIG
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config

    (tmp_path / SIDECAR_NAME).write_text(json.dumps(ISLAND_CONFIG["eh_datacenter"]))
    loaded = load_island_config(tmp_path / SIDECAR_NAME)
    mw = {"genset_new": 36.67}
    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("Generator", "genset_new", bus="b", p_nom=36.67)
    got = unit_sizes(n, "Generator", list(mw), mw, None, loaded)["genset_new"]
    assert len(got.sizes_mw) == 4
    assert got.source == "10 MW from the island settings, assumed"
