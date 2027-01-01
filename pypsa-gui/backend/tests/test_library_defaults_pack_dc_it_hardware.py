# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Defaults pack 2026-12-13 (DC template coherence 19b, GK B (96) C7): 2026-12-07 plus
the data-centre IT hardware price per GPU, from a public list price.

Every 2026-12-07 row, the finance defaults, tariffs and load profiles are byte-equal, so
the callers that read the latest pack without a pin (`UNPINNED`) read the same values;
only the stamp they report moves."""

from __future__ import annotations

import csv
import json
import pathlib
import re

import pytest

from services.library.defaults_pack.loader import VERSIONS_DIR, load_defaults_pack

NEW, PREV = VERSIONS_DIR / "2026-12-13", VERSIONS_DIR / "2026-12-07"
KEY = "dc-business-case.it_hardware.overnight"
BACKEND = pathlib.Path(__file__).resolve().parents[1]

#: Every caller of `load_defaults_pack()` without a version (C7), as `path:function`.
#: Each reads keys 2026-12-07 already had, so its values are unchanged.
UNPINNED = {
    "services/library/reference_catalogue.py:pack_for_asset",
    "services/library/regional_values.py:by_region",
    "services/library/years.py:over_years",
    "services/compare/intent_inputs.py:statcom_cost",
}


def test_pack_2026_12_13_is_2026_12_07_plus_the_it_hardware_row():
    new = (NEW / "values.csv").read_bytes().splitlines()
    prev = (PREV / "values.csv").read_bytes().splitlines()
    assert new[: len(prev)] == prev
    added = new[len(prev) :]
    assert len(added) == 1 and added[0].startswith(KEY.encode() + b",")
    for name in ("finance.yaml", "tariffs.json"):
        assert (NEW / name).read_bytes() == (PREV / name).read_bytes(), name
    assert sorted(p.name for p in (NEW / "load_profiles").iterdir()) == sorted(
        p.name for p in (PREV / "load_profiles").iterdir()
    )
    for p in (PREV / "load_profiles").iterdir():
        assert (NEW / "load_profiles" / p.name).read_bytes() == p.read_bytes(), p.name
    new_m, prev_m = (json.loads((d / "manifest.json").read_text()) for d in (NEW, PREV))
    assert new_m["version"] == "2026-12-13"
    assert new_m["seeded_from"]["from"] == "2026-12-07"
    keep = ("version", "seeded_from", "dc_it_hardware_price")
    assert {k: v for k, v in new_m.items() if k not in keep} == {
        k: v for k, v in prev_m.items() if k not in ("version", "seeded_from")
    }


def test_every_previous_row_reads_the_same():
    old, new = load_defaults_pack("2026-12-07"), load_defaults_pack("2026-12-13")
    before = {r.key: r.model_dump() for r in old.cost_values}
    after = {r.key: r.model_dump() for r in new.cost_values}
    assert set(after) - set(before) == {KEY}
    assert {k: after[k] for k in before} == before


def _row() -> dict:
    with (NEW / "values.csv").open() as f:
        return next(r for r in csv.DictReader(f) if r["key"] == KEY)


def test_the_row_carries_its_public_source_year_range_and_conversion():
    r = _row()
    assert r["source"].startswith("assumed; ") and r["illustrative"] == "true"
    assert r["source_year"] == "2026" and r["source_url"].startswith("https://")
    assert (r["unit"], r["currency"], r["money_year"]) == ("EUR/unit", "EUR", "2026")
    # 2026 USD at the ECB's 2025 average: the conversion is stated in the row.
    assert "1.13 USD/EUR" in r["source"] and "2025 annual average" in r["source"]
    # USD 320,034 / 8 GPUs / 1.13 and USD 462,429 / 8 / 1.13, to one decimal.
    assert (r["original_value"], r["range_low"], r["range_high"]) == (
        "35402.0",
        "35402.0",
        "51153.7",
    )
    v = load_defaults_pack("2026-12-13").value(KEY)
    assert (v.value, v.unit) == (35402.0, "EUR/unit")


def _callers() -> set[str]:
    out = set()
    for p in BACKEND.rglob("*.py"):
        rel = p.relative_to(BACKEND).as_posix()
        if rel.startswith(("tests/", ".")) or "/site-packages/" in rel:
            continue
        func = None
        for line in p.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*def (\w+)\(", line)
            if m:
                func = m.group(1)
            if (
                re.search(r"\bload_defaults_pack\(\)", line)
                and not line.lstrip().startswith(('"""', "#"))
                and "e.g." not in line
            ):
                out.add(f"{rel}:{func}")
    return out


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
    assert load_defaults_pack().value(k) == load_defaults_pack("2026-12-07").value(k)
