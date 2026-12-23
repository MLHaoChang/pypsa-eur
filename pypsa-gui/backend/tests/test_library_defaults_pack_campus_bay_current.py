"""E6-10: the defaults pack version 2026-12-23 is 2026-12-19 byte for byte except the manifest's version, its pin of
the campus library and the block that says why.

Each switchgear bay of `gridspine/templates/data/campus_assets.yaml` gained its rated current. The pack carries no
rated current, so no row changes; `tests/gridspine/test_campus_assets.py` proves what changed in the library.
"""

from __future__ import annotations

import hashlib
import json
import pathlib

NEW, PREV = "2026-12-23", "2026-12-19"
REPO = pathlib.Path(__file__).resolve().parents[3]
CAMPUS_YAML = REPO / "gridspine" / "templates" / "data" / "campus_assets.yaml"


def _files(version):
    from services.library.defaults_pack import loader

    root = loader.version_dir(version)
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file()
    }


def test_only_the_manifest_changes_and_it_says_why():
    new, prev = _files(NEW), _files(PREV)
    assert set(new) == set(prev)
    assert {f for f in new if new[f] != prev[f]} == {"manifest.json"}
    cur, old = json.loads(new["manifest.json"]), json.loads(prev["manifest.json"])
    why = cur.pop("campus_bay_rated_current")
    assert why["from"] == PREV and "no price changes" in why["why"]
    assert all(s in CAMPUS_YAML.read_text(encoding="utf-8") for s in why["sources"])
    assert (cur["seeded_from"].pop("from"), cur["seeded_from"].pop("why")) == (
        PREV,
        why["why"],
    )
    del old["seeded_from"]["from"], old["seeded_from"]["why"]
    assert (
        cur["seeded_from"]["campus_equipment"].pop("sha256")
        == hashlib.sha256(CAMPUS_YAML.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    )
    del old["seeded_from"]["campus_equipment"]["sha256"]
    assert (cur.pop("version"), old.pop("version")) == (NEW, PREV)
    assert cur == old


def test_the_new_version_is_pinned_and_its_rows_are_the_previous_ones():
    from services.library.defaults_pack.loader import load_defaults_pack

    new, prev = load_defaults_pack(NEW), load_defaults_pack(PREV)
    assert new.cost_values == prev.cost_values
    assert (new.finance, new.tariffs) == (prev.finance, prev.tariffs)
    pins = json.loads(
        (
            pathlib.Path(__file__).parent / "fixtures/defaults_pack/pack_hashes.json"
        ).read_text()
    )["generic_defaults"]
    assert (new.hash, prev.hash) == (pins[NEW], pins[PREV])
