"""LG-05 PR2 (GK A B2; plan GO R9, C3): the defaults pack version 2026-12-19 is 2026-12-18 byte for
byte except the manifest's version, the campus library pin it adds and the block that says why.

Each campus library cable gained `r_basis: dc20_al` in `gridspine/templates/data/campus_assets.yaml`,
so the study converts its 20 °C DC resistance for load flow and losses. The pack carries no
resistance, so every row, the finance defaults, the tariffs and the load profiles are 2026-12-18's;
only the library's pin moves. `tests/gridspine/test_campus_assets.py` proves the YAML differs from
the 2026-11-13 pin only in those r_basis lines and their citation. Old versions keep their hashes
(`test_library_defaults_pack.py`).
"""

from __future__ import annotations

import hashlib
import json
import pathlib

NEW, PREV = "2026-12-19", "2026-12-18"
#: The version that pinned the library before LG-05 PR2.
LAST_CAMPUS_PIN = "2026-11-13"
REPO = pathlib.Path(__file__).resolve().parents[3]
CAMPUS_YAML = REPO / "gridspine" / "templates" / "data" / "campus_assets.yaml"
NBS_109_URL = "https://nvlpubs.nist.gov/nistpubs/Legacy/hb/nbshandbook109.pdf"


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


def _manifest(version):
    return json.loads((_dir(version) / "manifest.json").read_text(encoding="utf-8"))


def test_every_file_but_the_manifest_is_2026_12_18s_byte_for_byte():
    new, prev = _files(NEW), _files(PREV)
    assert set(new) == set(prev)
    assert {f for f in new if new[f] != prev[f]} == {"manifest.json"}


def test_the_manifest_changes_only_the_version_the_campus_pin_and_records_why():
    prev, cur = _manifest(PREV), _manifest(NEW)
    why = cur.pop("campus_cable_r_basis")
    assert why["from"] == PREV and why["source"] == NBS_109_URL
    assert (
        "LG-05 PR2" in why["why"]
        and "0.00403" in why["why"]
        and "20 degC" in why["why"]
    )
    seed = cur.pop("seeded_from")
    pin = seed.pop("campus_equipment")
    assert seed["from"] == PREV and "LG-05 PR2" in seed["why"]
    assert (
        pin.pop("sha256")
        == hashlib.sha256(CAMPUS_YAML.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    )
    last = _manifest(LAST_CAMPUS_PIN)["seeded_from"]["campus_equipment"]
    assert (
        last.pop("sha256")
        == "2608e39bdf3cb951f151dfeb90524ea7a285f4ef46ea0fa2b1c2a71c3a06b587"
    )
    assert pin == last  # the rest of the pin is 2026-11-13's
    prev.pop("seeded_from")
    assert (cur.pop("version"), prev.pop("version")) == (NEW, PREV)
    assert cur == prev


def test_the_rows_are_2026_12_18s_and_the_new_version_is_pinned_and_loads():
    from services.library.defaults_pack.loader import load_defaults_pack

    new, prev = load_defaults_pack(NEW), load_defaults_pack(PREV)
    assert (
        new.cost_values == prev.cost_values
        and new.finance == prev.finance
        and new.tariffs == prev.tariffs
    )
    pins = json.loads(
        (
            pathlib.Path(__file__).parent / "fixtures/defaults_pack/pack_hashes.json"
        ).read_text()
    )
    assert (
        new.hash == pins["generic_defaults"][NEW]
        and prev.hash == pins["generic_defaults"][PREV]
    )
