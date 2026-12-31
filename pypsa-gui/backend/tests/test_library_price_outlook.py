"""The price outlook's data and joining rule (library review, task 76 step 3, part a).

The publishers' files and the rule are pinned by hash, so a changed value shows as a failure here
and in the joined table beside it. The hand checks hold the conversions to numbers a reader can
redo with a calculator.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from services.library.price_outlook import outlook as O

_DIR = Path(O.__file__).parent
_FIXTURE = Path(__file__).parent / "fixtures" / "price_outlook_joined.json"
PINS = {
    "dea-af26.json": "4b9ac5ec2c58b058f018cb74378099fc519803f3112a7f5f87212b5a453bb4d1",
    "ecb-2026-12.json": "b16d2eab91bbefba2647015c352dd10dbb4a4686e44526ab68afbb668f808cfe",
    "rule.json": "8783288870f9787d80818865793d3548a726184dce1acdb234a53bfea666cc29",
    "tyndp-2026.json": "6159ae5b77fe82265499f2a9729c19cbb83196f1cefcf85c45952c2f5d105f46",
}


def test_the_files_are_the_ones_that_were_read():
    seen = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(_DIR.glob("*.json"))
    }
    assert seen == PINS


def test_every_file_names_its_licence_and_every_series_its_publication():
    for key in O.SOURCES:
        src = O.source(key)
        assert src["publisher"] and src["licence"] and src["money"] and src["read_on"]
        assert (_DIR / (O.SOURCES[key] + ".license")).is_file()
        for s in src["series"].values():
            assert s["unit"] and s["label"] and s["values"]
            assert s.get("publication") or src.get("publication")


def test_the_danish_file_holds_three_yearly_series_and_nothing_else():
    """LIBRARY-DANISH-1: gas, CO2 and power by year; the approval is named as the licence basis."""
    dea = O.source("dea")
    assert set(dea["series"]) == {"gas", "co2", "power"}
    assert "phone approval to the project owner, 31 December 2026" in dea["licence"]
    assert all(
        set(s) <= {"publication", "url", "label", "unit", "note", "values"}
        for s in dea["series"].values()
    )


def _row(p):
    row = [p.year, round(p.value, 2), p.kind, list(p.sources), list(p.assumptions)]
    return row + ([round(p.low, 2), round(p.high, 2)] if p.low is not None else [])


def test_the_joined_table_is_the_one_shown_to_the_owner():
    want = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    assert {s: [_row(p) for p in O.joined(s)] for s in O.SERIES} == want


def _at(series, year):
    return next(p for p in O.joined(series) if p.year == year)


def test_hand_checks_of_the_conversions():
    # ECB gas 2027: 67.8 EUR/MWh of 2027, to lower heating value, to 2025 money, plus delivery
    assert _at("gas", 2027).value == pytest.approx(67.8 * 1.11 / (1.031 * 1.031) + 15.0)
    # Danish gas 2030: 91.08 DKK/GJ of 2026 -> EUR/MWh of 2025
    assert _at("gas", 2030).value == pytest.approx(91.08 / 7.4634 * 3.6 / 1.031)
    # TYNDP gas 2035: 8.4132 EUR/GJ of 2024 -> EUR/MWh of 2025, plus delivery
    assert _at("gas", 2035).value == pytest.approx(8.4132 * 3.6 * 1.021 + 15.3)
    # CO2 2029 from futures; 2030 the Danish 795 DKK/t (2026); from 2031 the middle with TYNDP
    assert _at("co2", 2029).value == pytest.approx(
        92.9 / (1.031 * 1.031 * 1.023 * 1.02)
    )
    at_2030 = _at("co2", 2030)
    assert at_2030.value == pytest.approx(795 / 7.4634 / 1.031)
    assert (at_2030.sources, at_2030.low) == (("dea",), None)
    mid = _at("co2", 2031)
    assert (mid.kind, mid.sources) == ("own middle", ("dea", "tyndp"))
    assert mid.value == pytest.approx((mid.low + mid.high) / 2)
    assert _at("power", 2028).value == pytest.approx(87.3 / (1.031 * 1.031 * 1.023))


def test_assumed_values_say_so():
    for series in O.SERIES:
        for p in O.joined(series):
            if p.kind in ("joined line", "own middle"):
                assert p.assumptions, (series, p.year)
            else:
                assert p.kind in ("futures", "projection") and len(p.sources) == 1
    line = _at("gas", 2032)
    assert line.kind == "joined line" and line.sources == ("dea", "tyndp")
    assert _at("gas", 2030).value < line.value < _at("gas", 2035).value
    # between two years of one publisher the value is a line too, and is named so
    assert _at("gas", 2045).kind == "joined line" and _at("gas", 2045).sources == (
        "tyndp",
    )
    assert _at("gas", 2027).assumptions == ("heating value", "delivery")
    assert _at("gas", 2030).assumptions == ()


def test_a_year_without_a_value_is_absent_and_power_stops_at_the_futures():
    assert [p.year for p in O.joined("power")] == [2027, 2028, 2029]
    assert [p.year for p in O.joined("gas")] == list(range(2027, 2051))
    with pytest.raises(O.PriceOutlookError, match="unknown price"):
        O.joined("oil")


def test_a_missing_file_refuses_by_name(monkeypatch, tmp_path):
    for name in ("rule.json", "ecb-2026-12.json", "tyndp-2026.json"):
        (tmp_path / name).write_bytes((_DIR / name).read_bytes())
    monkeypatch.setattr(O, "_HERE", tmp_path)
    O._file.cache_clear()
    try:
        with pytest.raises(O.PriceOutlookError, match="dea-af26.json is not installed"):
            O.joined("gas")
        assert [p.year for p in O.joined("power")] == [2027, 2028, 2029]
    finally:
        O._file.cache_clear()
