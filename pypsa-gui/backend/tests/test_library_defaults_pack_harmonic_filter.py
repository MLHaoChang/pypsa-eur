# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Defaults pack 2026-12-18 (DC review 08 PR2): 2026-12-13 plus the harmonic filter price per
fundamental Mvar, its lifetime and its fixed O&M.

It is a new version, never an edit in place: every 2026-12-13 row, the finance defaults, the tariffs
and the load profiles stay byte-equal. The callers that read the latest pack without a pin
(`UNPINNED`) read keys 2026-12-13 already had, so they read the same values; only the stamp they
report moves."""

from __future__ import annotations

import csv
import json

import pytest

from services.library.defaults_pack.loader import VERSIONS_DIR, load_defaults_pack
from tests.test_library_defaults_pack_dc_it_hardware import UNPINNED, _callers

NEW, PREV = VERSIONS_DIR / "2026-12-18", VERSIONS_DIR / "2026-12-13"
KEYS = (
    "harmonic_filter.investment.overnight",
    "harmonic_filter.investment.lifetime",
    "harmonic_filter.investment.fom_share",
)


def test_pack_2026_12_18_is_2026_12_13_plus_the_filter_rows():
    new = (NEW / "values.csv").read_bytes().splitlines()
    prev = (PREV / "values.csv").read_bytes().splitlines()
    assert new[: len(prev)] == prev
    added = new[len(prev) :]
    assert [a.split(b",", 1)[0].decode() for a in added] == list(KEYS)
    for name in ("finance.yaml", "tariffs.json"):
        assert (NEW / name).read_bytes() == (PREV / name).read_bytes(), name
    assert sorted(p.name for p in (NEW / "load_profiles").iterdir()) == sorted(
        p.name for p in (PREV / "load_profiles").iterdir()
    )
    for p in (PREV / "load_profiles").iterdir():
        assert (NEW / "load_profiles" / p.name).read_bytes() == p.read_bytes(), p.name
    new_m, prev_m = (json.loads((d / "manifest.json").read_text()) for d in (NEW, PREV))
    assert new_m["version"] == "2026-12-18"
    assert new_m["seeded_from"]["from"] == "2026-12-13"
    keep = ("version", "seeded_from", "harmonic_filter_price")
    assert {k: v for k, v in new_m.items() if k not in keep} == {
        k: v for k, v in prev_m.items() if k not in ("version", "seeded_from")
    }
    assert new_m["harmonic_filter_price"]["money_year"] == 2025


def test_every_previous_row_reads_the_same():
    old, new = load_defaults_pack("2026-12-13"), load_defaults_pack("2026-12-18")
    before = {r.key: r.model_dump() for r in old.cost_values}
    after = {r.key: r.model_dump() for r in new.cost_values}
    assert set(after) - set(before) == set(KEYS)
    assert {k: after[k] for k in before} == before


def _rows() -> dict:
    with (NEW / "values.csv").open() as f:
        return {r["key"]: r for r in csv.DictReader(f) if r["key"] in KEYS}


def test_the_price_is_assumed_with_its_source_note_and_money_year():
    r = _rows()["harmonic_filter.investment.overnight"]
    assert r["source"].startswith("assumed; ") and r["illustrative"] == "true"
    assert "Ei Normvärdeslista" in r["source"] and r["source_url"].startswith(
        "https://"
    )
    assert (r["basis"], r["unit"], r["currency"], r["money_year"]) == (
        "per_Mvar",
        "EUR/Mvar",
        "EUR",
        "2025",
    )
    # 2 x (EUR 94,600 / 10 Mvar); the range 1x to 3x.
    assert (
        r["original_value"],
        r["range_low"],
        r["range_high"],
        r["range_source"],
    ) == ("18920.0", "9460.0", "28380.0", "assumed")
    v = load_defaults_pack("2026-12-18").value("harmonic_filter.investment.overnight")
    assert (v.value, v.unit) == (18920.0, "EUR/Mvar")


def test_the_unpinned_callers_are_listed():
    assert _callers() == UNPINNED


@pytest.mark.parametrize(
    "key",
    [
        "statcom.investment.overnight",
        "statcom.investment.lifetime",
        "statcom.investment.fom_share",
    ],
)
def test_an_unpinned_caller_reads_the_value_it_read_before(key):
    from services.compare import intent_inputs as I

    k = key.replace("statcom", I.STATCOM_PACK_TECH)
    assert load_defaults_pack().value(k) == load_defaults_pack("2026-12-13").value(k)
