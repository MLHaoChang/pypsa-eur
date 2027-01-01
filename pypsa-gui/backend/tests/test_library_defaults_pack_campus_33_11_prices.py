"""Integrated design, issue 06, condition 7 (TRAFO-PRICE-1 and -2): the defaults pack version 2026-12-24 is 2026-12-22
byte for byte except the cost of the 33/11 kV transformers of 16 to 40 MVA, which take Ei's published 52/12-24 kV
prices.
"""

from __future__ import annotations

import hashlib
import json
import re
import math
import pathlib

import pytest
import yaml

NEW, PREV = "2026-12-24", "2026-12-22"
FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "defaults_pack"
REPO = pathlib.Path(__file__).resolve().parents[3]
CAMPUS_YAML = REPO / "gridspine" / "templates" / "data" / "campus_assets.yaml"
#: SEK of 2022, Normvärdeslista elnät 2024-2027, sheet "NVL RP4", 52/12-24 kV: 16, 20, 25 and 40 MVA.
SEK = {
    "R-NR-T-2-4": 5706087,
    "R-NR-T-2-5": 7455782,
    "R-NR-T-2-6": 8190743,
    "R-NR-T-2-7": 9967730,
}
OLD = {
    "tr_33_11_16": 857200.0,
    "tr_33_11_20": 782500.0,
    "tr_33_11_25": 1135400.0,
    "tr_33_11_31p5": 1173600.0,
    "tr_33_11_40": 1360800.0,
}
#: The three sizes Ei lists at 24-36/12 kV too, for more: row and SEK of 2022.
OWN = {
    "TR_33_11_16": ("R-NR-T-1-4", 8260262),
    "TR_33_11_20": ("R-NR-T-1-5", 7540068),
    "TR_33_11_25": ("R-NR-T-1-6", 10940180),
}
KEYS = [f"transformer.{u}.investment.overnight" for u in OLD]


def _files(version):
    from services.library.defaults_pack import loader

    root = loader.version_dir(version)
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file()
    }


def _prices(version):
    from services.library.defaults_pack.loader import load_defaults_pack

    rows = {r.key: r for r in load_defaults_pack(version).cost_values}
    return [rows[k] for k in KEYS]


def test_the_new_version_is_pinned_and_follows_the_previous_one():
    from services.library.defaults_pack import loader
    from services.library.defaults_pack.loader import load_defaults_pack

    pins = json.loads((FIXTURES / "pack_hashes.json").read_text())["generic_defaults"]
    versions = loader.available_versions()
    assert versions[versions.index(PREV) + 1] == NEW
    assert load_defaults_pack(NEW).hash == pins[NEW]
    assert load_defaults_pack(PREV).hash == pins[PREV]


def _transformers():
    return {e["id"]: e for e in yaml.safe_load(CAMPUS_YAML.read_text())["transformers"]}


def test_the_prices_are_the_published_units_converted():
    s16, s20, s25, s40 = SEK.values()
    between = s25 * (31.5 / 25) ** (math.log(s40 / s25) / math.log(40 / 25))
    # 1 SEK (2022) = 0.10378 EUR (2025), rounded to 100 EUR.
    expected = [round(x * 0.10378, -2) for x in (s16, s20, s25, between, s40)]
    new = _prices(NEW)
    assert (
        [r.value for r in new] == expected == [592200, 773800, 850000, 936200, 1034500]
    )
    assert [r.value for r in _prices(PREV)] == list(OLD.values())
    lib = _transformers()
    for r in new:
        price = lib[r.source_technology]["capex_eur"]
        assert (price["value"], price["note"]) == (r.value, r.note)
        assert price["source"] == "assumed" and r.illustrative
        assert "assumed" in r.source and not r.source_url


@pytest.mark.parametrize("unit", OWN)
def test_a_unit_the_list_prices_itself_names_that_price_and_why_it_is_not_used(unit):
    row, sek = OWN[unit]
    price = _transformers()[unit]["capex_eur"]
    note = price["note"]
    assert f"{row}, {sek} SEK = {round(sek * 0.10378, -2):.0f} EUR" in note
    assert "asks more for the same unit at the lower voltage" in note
    assert price["value"] < round(sek * 0.10378, -2)


def test_a_larger_33_11_kv_transformer_costs_more():
    units = [e for i, e in _transformers().items() if i.startswith("TR_33_11_")]
    price = {e["s_mva"]["value"]: e["capex_eur"]["value"] for e in units}
    assert {4, 6.3, 10, 16, 20, 25, 31.5, 40} <= set(price)
    by_size = [price[s] for s in sorted(price)]
    assert all(a < b for a, b in zip(by_size, by_size[1:]))


def test_only_the_five_prices_and_the_manifest_change():
    cur, old = _files(NEW), _files(PREV)
    assert set(cur) == set(old)
    assert {f for f in cur if cur[f] != old[f]} == {"manifest.json", "values.csv"}
    pairs = list(
        zip(*(f["values.csv"].decode().split("\n") for f in (cur, old)), strict=True)
    )
    changed = [(a, b) for a, b in pairs if a != b]
    assert [a.split(",", 1)[0] for a, _ in changed] == KEYS
    for a, b in changed:
        # Up to the figure, the row is the same.
        assert a.split("(per unit),")[0] == b.split("(per unit),")[0]


def test_the_manifest_records_why_and_pins_the_library():
    old, cur = (json.loads(_files(v)["manifest.json"]) for v in (PREV, NEW))
    why = cur.pop("campus_33_11_prices")
    assert (why["from"], why["rows"]) == (PREV, KEYS)
    assert all(row in why["why"] for row in SEK)
    seed, old_seed = cur.pop("seeded_from"), old.pop("seeded_from")
    assert seed["from"] == PREV and "33/11 kV" in seed["why"]
    pin, old_pin = seed["campus_equipment"], old_seed["campus_equipment"]
    text = CAMPUS_YAML.read_bytes().replace(b"\r\n", b"\n")
    # Pack 2026-12-26 added the rated current of a bay and its two sources, and nothing else.
    text = re.sub(rb"(?m)^    i_rated_ka: .*\n", b"", text)
    text = re.sub(rb"(?ms)^#   \[GE-GL31XS\].*?Rev4\.pdf\n", b"", text)
    assert pin.pop("sha256") == hashlib.sha256(text).hexdigest()
    old_pin.pop("sha256")
    assert pin == old_pin
    assert (cur.pop("version"), old.pop("version")) == (NEW, PREV)
    assert cur == old


@pytest.mark.parametrize("mva", ["63", "80"])
def test_the_larger_units_wait(mva):
    """They wait until a single transformer is asked what happens when it fails (E6-15)."""
    assert f"TR_33_11_{mva}" not in CAMPUS_YAML.read_text()
