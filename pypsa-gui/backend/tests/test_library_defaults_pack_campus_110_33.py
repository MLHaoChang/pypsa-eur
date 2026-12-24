"""Integrated design, issue 27, first part: the defaults pack version 2026-12-22 is 2026-12-19 byte for byte plus the
seven 110/33 kV campus transformers the library (`gridspine/templates/data/campus_assets.yaml`) gains.

They are priced from Ei's Normvärdeslista rows R-NR-T-5-1..6 (123-145/36-52 kV), the rows of the 132/33 kV units, with
the same conversion. The pack carries no loss and no impedance; `tests/gridspine/test_campus_assets.py` checks those.
"""

from __future__ import annotations

import json
import pathlib

import pytest
import yaml

NEW, PREV = "2026-12-22", "2026-12-19"
FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "defaults_pack"
REPO = pathlib.Path(__file__).resolve().parents[3]
CAMPUS_YAML = REPO / "gridspine" / "templates" / "data" / "campus_assets.yaml"
#: unit -> (the Ei rows it is priced from, 2025 EUR as shipped)
UNITS = {
    "TR_110_33_16": (("R-NR-T-5-1",), 1103700.0),
    "TR_110_33_20": (("R-NR-T-5-2",), 1311000.0),
    "TR_110_33_25": (("R-NR-T-5-3",), 1352200.0),
    "TR_110_33_31p5": (("R-NR-T-5-4", "R-NR-T-5-5"), 1404500.0),
    "TR_110_33_40": (("R-NR-T-5-5",), 1453600.0),
    "TR_110_33_50": (("R-NR-T-5-5", "R-NR-T-5-6"), 1548000.0),
    "TR_110_33_63": (("R-NR-T-5-6",), 1652200.0),
}
PARTS = ("overnight", "lifetime", "fom_share")
NEW_KEYS = [f"transformer.{u.lower()}.investment.{p}" for u in UNITS for p in PARTS]


@pytest.fixture(scope="module")
def new():
    from services.library.defaults_pack.loader import load_defaults_pack

    return load_defaults_pack(NEW)


def _dir(version):
    from services.library.defaults_pack import loader

    return loader.version_dir(version)


def _files(version):
    root = _dir(version)
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file()
    }


def test_the_new_version_is_pinned_and_follows_the_previous_one(new):
    from services.library.defaults_pack import loader
    from services.library.defaults_pack.loader import load_defaults_pack

    pins = json.loads((FIXTURES / "pack_hashes.json").read_text())["generic_defaults"]
    versions = loader.available_versions()
    assert versions[versions.index(PREV) + 1] == NEW
    assert new.hash == pins[NEW] and load_defaults_pack(PREV).hash == pins[PREV]
    assert new.typed


def test_only_the_110_33_rows_and_the_manifest_change():
    cur, old = _files(NEW), _files(PREV)
    assert set(cur) == set(old)
    assert {f for f in cur if cur[f] != old[f]} == {"manifest.json", "values.csv"}
    lines = cur["values.csv"].split(b"\n")
    added = [x for x in lines if x.split(b",", 1)[0].decode() in NEW_KEYS]
    assert [x.split(b",", 1)[0].decode() for x in added] == NEW_KEYS
    assert [x for x in lines if x not in added] == old["values.csv"].split(b"\n")
    at = lines.index(added[0])
    assert lines[at : at + len(added)] == added
    assert lines[at - 1].startswith(b"transformer.tr_132_33_100.investment.fom_share,")


def test_the_manifest_changes_only_the_version_the_campus_pin_and_records_why():
    old, cur = (json.loads(_files(v)["manifest.json"]) for v in (PREV, NEW))
    why = cur.pop("campus_110_33_transformers")
    assert why["from"] == PREV and why["rows"] == NEW_KEYS
    assert "R-NR-T-5-1..6" in why["why"] and "145 kV class" in why["why"]
    assert why["losses_source"].startswith("https://ieema.org/")
    seed, old_seed = cur.pop("seeded_from"), old.pop("seeded_from")
    assert seed["from"] == PREV and "110/33 kV" in seed["why"]
    pin, old_pin = seed["campus_equipment"], old_seed["campus_equipment"]
    # The library as 2026-12-22 shipped it, a literal: 2026-12-24 pins the live file (33/11 kV prices).
    assert (
        pin.pop("sha256")
        == "3a24632a91f3f37a59a27c0c2edc2dea132884654490722974b4ab50baa04ca2"
    )
    old_pin.pop("sha256")
    assert pin.pop("entries") == 93 == old_pin.pop("entries") + len(UNITS)
    assert pin == old_pin
    assert (cur.pop("version"), old.pop("version")) == (NEW, PREV)
    assert cur == old


def test_the_rows_are_the_library_transcribed_and_shaped_as_the_132_33_rows(new):
    lib = {e["id"]: e for e in yaml.safe_load(CAMPUS_YAML.read_text())["transformers"]}
    rows = {r.key: r for r in new.cost_values}
    keep = ("part", "basis", "capacity_basis", "unit", "original_unit", "domain")
    keep += ("money_year", "currency", "source_url", "source_year", "illustrative")
    for unit, (codes, eur) in UNITS.items():
        e = lib[unit]
        got = [rows[f"transformer.{unit.lower()}.investment.{p}"] for p in PARTS]
        fields = [e[f] for f in ("capex_eur", "lifetime_a", "opex_frac")]
        assert (
            [r.value for r in got] == [f["value"] for f in fields] == [eur, 40, 0.015]
        )
        assert [r.note for r in got] == [f["note"] for f in fields]
        assert all(c in got[0].source and c in got[0].note for c in codes)
        for r, p in zip(got, PARTS):
            ref = rows[f"transformer.tr_132_33_100.investment.{p}"]
            assert [getattr(r, f) for f in keep] == [getattr(ref, f) for f in keep]
            assert r.source_technology == unit and unit in r.label
            assert p == "overnight" or r.source == ref.source
