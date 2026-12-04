"""DC study chain 02: defaults pack 2026-12-03 is 2026-11-13 plus the twelve CCGT rows (GK A ruling AS-02:
a new version is every unpinned caller's default, so the previous version's rows stay byte-equal)."""

from __future__ import annotations

import json

from services.library.defaults_pack.loader import VERSIONS_DIR

NEW, PREV = VERSIONS_DIR / "2026-12-03", VERSIONS_DIR / "2026-11-13"


def test_every_previous_row_is_byte_equal_and_only_ccgt_rows_are_added():
    new = (NEW / "values.csv").read_bytes().splitlines()
    prev = (PREV / "values.csv").read_bytes().splitlines()
    assert new[: len(prev)] == prev
    added = new[len(prev) :]
    assert len(added) == 12 and all(r.startswith(b"ccgt.investment.") for r in added)


def test_the_other_files_are_unchanged():
    for name in ("finance.yaml", "tariffs.json"):
        assert (NEW / name).read_bytes() == (PREV / name).read_bytes(), name
    assert sorted(p.name for p in (NEW / "load_profiles").iterdir()) == sorted(
        p.name for p in (PREV / "load_profiles").iterdir()
    )
    for p in (PREV / "load_profiles").iterdir():
        assert (NEW / "load_profiles" / p.name).read_bytes() == p.read_bytes(), p.name
    new, prev = (json.loads((d / "manifest.json").read_text()) for d in (NEW, PREV))
    assert {
        k: v
        for k, v in new.items()
        if k not in ("version", "seeded_from", "ccgt_technology")
    } == {k: v for k, v in prev.items() if k not in ("version", "seeded_from")}
