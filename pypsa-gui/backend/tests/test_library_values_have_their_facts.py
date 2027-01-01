"""Provenance and shape checks for the read-only Library catalogue.

The catalogue is deliberately loaded without a database: this test covers the
vendored pack, references, and equipment types that ``shelves.load`` combines.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from services.library import europe_reference, shelves
from services.library.defaults_pack.loader import available_regions, load_defaults_pack
from services.library.reference_catalogue import list_references


FIXTURE = Path(__file__).parent / "fixtures" / "library_values_without_facts.json"
_MONEY_UNIT = re.compile(r"(?:[A-Z]{3}|[$€£¥₹₽])(?=\b|/|\s|$)")
_NON_MONEY_CODE = {"MVA", "MW", "MWH", "KVA", "KW", "KWH", "KVAR", "MVAR"}
_MISSING_REASON = re.compile(
    r"(?:not\s+(?:available|modelled|modeled)|placeholder|unavailable)", re.I
)


def _shipped_entries(*, region: str | None = None):
    from gridspine.templates import campus_assets

    pack = load_defaults_pack(region=region)
    references = (
        europe_reference.load_europe_technology_reference(
            r.technology, r.projection_year
        )
        for r in list_references()
    )
    return shelves.collect(
        pack=pack,
        references=references,
        types=campus_assets.load_asset_library(),
        items=(),
        series=(),
        rules=(),
    )


def missing_facts(entries: list[shelves.Entry]) -> list[dict[str, str]]:
    """Return stable, narrow diagnostics for facts absent from Library entries."""

    issues: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in entries:
        if entry.id in seen:
            issues.append({"id": entry.id, "rule": "duplicate_id"})
        seen.add(entry.id)
        if not entry.figures and entry.mark != "missing":
            issues.append({"id": entry.id, "rule": "no_figures"})
        for figure in entry.figures:
            numeric = type(figure.value) in (int, float)
            if numeric and not figure.unit:
                issues.append({"id": entry.id, "rule": "unit", "label": figure.label})
            if numeric and not math.isfinite(figure.value):
                issues.append({"id": entry.id, "rule": "finite", "label": figure.label})
            if figure.value is not None and not figure.source:
                issues.append({"id": entry.id, "rule": "source", "label": figure.label})
            if figure.value is None and not (
                entry.mark == "missing"
                or figure.region_basis == "unpriced"
                or _MISSING_REASON.search(figure.label)
            ):
                issues.append(
                    {"id": entry.id, "rule": "missing_value", "label": figure.label}
                )
            money_match = _MONEY_UNIT.search(figure.unit)
            if (
                numeric
                and money_match
                and money_match.group(0).rstrip("/") not in _NON_MONEY_CODE
            ):
                if (
                    not isinstance(figure.money_year, int)
                    or not 1900 <= figure.money_year <= 2200
                ):
                    issues.append(
                        {"id": entry.id, "rule": "money_year", "label": figure.label}
                    )
            has_low, has_high = figure.low is not None, figure.high is not None
            if has_low != has_high:
                issues.append(
                    {"id": entry.id, "rule": "range_pair", "label": figure.label}
                )
            elif has_low:
                if not figure.range_source:
                    issues.append(
                        {"id": entry.id, "rule": "range_source", "label": figure.label}
                    )
                if numeric and not figure.low <= figure.value <= figure.high:
                    issues.append(
                        {"id": entry.id, "rule": "range_bounds", "label": figure.label}
                    )
                for bound in (figure.low, figure.high):
                    if type(bound) in (int, float) and not math.isfinite(bound):
                        issues.append(
                            {"id": entry.id, "rule": "finite", "label": figure.label}
                        )
    return issues


def _figure(**kwargs):
    fields = {"unit": "MW", "source": "source", **kwargs}
    return shelves.Figure("value", fields.pop("value", 1.0), **fields)


def _entry(*figures, **kwargs):
    return shelves.Entry(
        "synthetic", "prices", "Test", "Test", tuple(figures), **kwargs
    )


@pytest.mark.parametrize("region", [None, *available_regions()])
def test_every_shipped_value_has_its_facts(region):
    issues = missing_facts(_shipped_entries(region=region))
    _assert_exception_inventory(
        issues, json.loads(FIXTURE.read_text()), regional=region is not None
    )


@pytest.mark.parametrize(
    ("figure", "rule"),
    [
        (_figure(unit=""), "unit"),
        (_figure(source=None), "source"),
        (_figure(unit="EUR/MW", money_year=None), "money_year"),
        (_figure(unit="USD/MWh", money_year=None), "money_year"),
        (_figure(unit="£ million", money_year=None), "money_year"),
        (_figure(low=0.0, high=None), "range_pair"),
        (_figure(low=2.0, high=3.0, range_source="source"), "range_bounds"),
        (_figure(low=0.0, high=2.0), "range_source"),
        (_figure(value=float("nan")), "finite"),
    ],
)
def test_each_missing_fact_is_rejected(figure, rule):
    assert any(issue["rule"] == rule for issue in missing_facts([_entry(figure)]))


@pytest.mark.parametrize(
    "entry",
    [
        _entry(_figure(value=0.0, low=0.0, high=1.0, range_source="source")),
        _entry(_figure(value=1.0, low=1.0, high=2.0, range_source="source")),
        _entry(shelves.Figure("text", "dc20_al", source="assumed", assumed=True)),
        shelves.Entry("missing", "prices", "Test", "Not available", mark="missing"),
    ],
)
def test_boundary_and_marked_values_pass(entry):
    assert missing_facts([entry]) == []


def test_auto_populated_missing_tuple_does_not_exempt_an_unexplained_none():
    entry = shelves._entry(
        "synthetic",
        "prices",
        "Test",
        "Mixed presence",
        figures=(
            _figure(),
            shelves.Figure("Unexplained", None, unit="MW", source="source"),
        ),
    )
    assert entry.mark == "sourced" and entry.missing == ("Unexplained",)
    assert missing_facts([entry]) == [
        {"id": entry.id, "rule": "missing_value", "label": "Unexplained"}
    ]


@pytest.mark.parametrize("assumed", [False, True])
def test_each_valued_figure_needs_its_own_source(assumed):
    entry = shelves._entry(
        "synthetic",
        "prices",
        "Test",
        "Mixed sources",
        figures=(
            _figure(source="source"),
            shelves.Figure("Uncited", 1.0, unit="MW", source=None, assumed=assumed),
        ),
    )

    assert entry.source == "source"
    assert {issue["rule"] for issue in missing_facts([entry])} >= {"source"}


def _assert_exception_inventory(actual, rows, *, regional=False):
    assert all(row.get("reason", "").strip() for row in rows)
    expected = [
        {key: value for key, value in row.items() if key != "reason"} for row in rows
    ]
    if regional:
        # A priced regional row can replace an EU gap, but cannot add one.
        assert all(issue in expected for issue in actual)
    else:
        assert actual == expected


def test_duplicate_ids_are_rejected():
    entry = _entry(_figure())
    assert any(
        issue["rule"] == "duplicate_id" for issue in missing_facts([entry, entry])
    )


def test_stale_exception_is_rejected():
    rows = json.loads(FIXTURE.read_text())
    actual = missing_facts(_shipped_entries())
    _assert_exception_inventory(actual, rows)
    stale = [*rows, {"id": "gone", "rule": "unit", "label": "old", "reason": "removed"}]
    with pytest.raises(AssertionError):
        _assert_exception_inventory(actual, stale)
