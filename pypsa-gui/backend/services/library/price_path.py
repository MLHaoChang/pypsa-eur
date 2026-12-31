"""Read a yearly price path consistently for years and model periods.

The module is deliberately pure: callers provide the path and its unit and money year.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
import json
import math
import numpy as np
import statistics
from dataclasses import dataclass
from numbers import Integral, Real
from typing import Any


class PricePathError(ValueError):
    """A supplied price path or requested reading is invalid."""


@dataclass(frozen=True)
class YearPrice:
    year: int
    value: float
    kind: str
    sources: tuple[str, ...]
    assumptions: tuple[str, ...]
    low: float | None = None
    high: float | None = None


@dataclass(frozen=True)
class Reading:
    value: float
    year_used: int
    kind: str
    held: bool
    assumptions: tuple[str, ...]
    sources: tuple[str, ...]
    missing_case: bool
    requested_year: int


@dataclass(frozen=True)
class PeriodReading:
    value: float
    per_year: tuple[Reading, ...]
    held_years: tuple[int, ...]
    missing_case_years: tuple[int, ...]


@dataclass(frozen=True)
class EffectiveReading:
    value: float
    origin: str
    reading: Reading | None


def _field(point: Any, name: str, default: Any = None) -> Any:
    if isinstance(point, dict):
        return point.get(name, default)
    return getattr(point, name, default)


def _finite_number(value: Any, label: str, year: int | None = None) -> float:
    where = f" for {year}" if year is not None else ""
    if isinstance(value, bool) or not isinstance(value, Real):
        raise PricePathError(f"{label}{where} must be finite")
    try:
        result = float(value)
    except (OverflowError, TypeError, ValueError):
        raise PricePathError(f"{label}{where} must be finite") from None
    if not math.isfinite(result):
        raise PricePathError(f"{label}{where} must be finite")
    return result


def _validate_case(case: str) -> None:
    if case not in ("low", "middle", "high"):
        raise PricePathError(f"unknown price case {case}; use low, middle or high")


def _whole_year(value: Any, label: str) -> int:
    if isinstance(value, (bool, np.bool_)):
        raise PricePathError(f"{label} {value} must be a whole number")
    if isinstance(value, (Integral, np.integer)):
        return int(value)
    if isinstance(value, (Real, np.floating)):
        try:
            if bool(np.isfinite(value)) and bool(value == np.floor(value)):
                return int(value)
        except (OverflowError, TypeError, ValueError):
            pass
    raise PricePathError(f"{label} {value} must be a whole number")


def _provenance(value: Any) -> tuple[str, ...]:
    return (value,) if isinstance(value, str) else tuple(value)


def check_path(path: Iterable[Any]) -> tuple[YearPrice, ...]:
    """Validate and return an immutable, sorted copy of a path."""
    try:
        raw_points = tuple(path)
    except TypeError as exc:
        raise PricePathError("price path must be iterable") from exc
    if not raw_points:
        raise PricePathError("price path is empty; provide at least one year")
    points = []
    for raw in raw_points:
        try:
            year = _field(raw, "year")
            kind = _field(raw, "kind")
            sources = _provenance(_field(raw, "sources", ()))
            assumptions = _provenance(_field(raw, "assumptions", ()))
            value = _field(raw, "value")
            low = _field(raw, "low")
            high = _field(raw, "high")
        except (TypeError, AttributeError) as exc:
            raise PricePathError(
                "price path points must provide year, value, kind, sources and assumptions"
            ) from exc
        year = _whole_year(year, "price path year")
        if not isinstance(kind, str) or not kind.strip():
            raise PricePathError(f"price path point for {year} must name its kind")
        value = _finite_number(value, "price value", year)
        low = None if low is None else _finite_number(low, "low price", year)
        high = None if high is None else _finite_number(high, "high price", year)
        points.append(YearPrice(year, value, kind, sources, assumptions, low, high))
    points = tuple(sorted(points, key=lambda point: point.year))
    for previous, current in zip(points, points[1:]):
        if current.year == previous.year:
            raise PricePathError(f"price path contains year {current.year} twice")
        if current.year != previous.year + 1:
            raise PricePathError(
                f"price path gap between {previous.year} and {current.year}; join the path first"
            )
    return points


def _case_value(point: YearPrice, case: str) -> tuple[float, bool]:
    value = getattr(point, case) if case != "middle" else None
    if case == "middle":
        return float(point.value), False
    if value is None:
        return float(point.value), True
    return float(value), False


def _in_validated_year(points: tuple[YearPrice, ...], year: int, case: str) -> Reading:
    year = _whole_year(year, "requested year")
    _validate_case(case)
    if year < points[0].year:
        raise PricePathError(
            f"requested year {year} is before the first path year {points[0].year}"
        )
    index = min(year - points[0].year, len(points) - 1)
    point = points[index]
    value, missing = _case_value(point, case)
    return Reading(
        value,
        point.year,
        point.kind,
        year > point.year,
        point.assumptions,
        point.sources,
        missing,
        year,
    )


def in_year(path: Iterable[Any], year: int, case: str = "middle") -> Reading:
    return _in_validated_year(check_path(path), year, case)


def over_period(
    path: Iterable[Any], start: int, years: int, case: str = "middle"
) -> PeriodReading:
    years = _whole_year(years, "period years")
    if years <= 0:
        raise PricePathError("period years must be a positive whole number")
    start = _whole_year(start, "period start")
    points = check_path(path)
    if start < points[0].year:
        raise PricePathError(
            f"period starts in {start}, before the first path year {points[0].year}"
        )
    _validate_case(case)
    readings = tuple(
        _in_validated_year(points, y, case) for y in range(start, start + years)
    )
    mean = statistics.mean(reading.value for reading in readings)
    if not math.isfinite(mean):
        raise PricePathError("period mean must be finite")
    return PeriodReading(
        mean,
        readings,
        tuple(r.requested_year for r in readings if r.held),
        tuple(r.requested_year for r in readings if r.missing_case),
    )


def effective(
    path: Iterable[Any], year: int, typed: Real | None, case: str = "middle"
) -> EffectiveReading:
    _validate_case(case)
    if typed is not None:
        return EffectiveReading(_finite_number(typed, "typed price"), "typed", None)
    reading = in_year(path, year, case)
    return EffectiveReading(reading.value, "path", reading)


def fingerprint(
    path_id: str,
    version: Any,
    case: str,
    path: Iterable[Any],
    typed: Real | None,
    currency: str,
    money_year: int,
) -> str:
    """Return a stable digest of all inputs that determine a displayed price."""
    points = check_path(path)
    _validate_case(case)
    if not isinstance(currency, str) or not currency.strip():
        raise PricePathError("currency must be a non-empty string")
    money_year = _whole_year(money_year, "money year")
    if typed is not None:
        typed = _finite_number(typed, "typed price")
    payload = {
        "path_id": path_id,
        "version": version,
        "case": case,
        "path": [
            {
                "year": p.year,
                "value": p.value,
                "kind": p.kind,
                "sources": p.sources,
                "assumptions": p.assumptions,
                "low": p.low,
                "high": p.high,
            }
            for p in points
        ],
        "typed": typed,
        "currency": currency,
        "money_year": money_year,
    }
    try:
        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise PricePathError("price path metadata must be JSON-compatible") from exc
    return hashlib.sha256(encoded).hexdigest()[:16]


def _held_note(reading: Reading, first_year: int) -> str:
    years = (
        str(first_year)
        if first_year == reading.requested_year
        else f"{first_year} to {reading.requested_year}"
    )
    return f"Held at the value of {reading.year_used} for {years}."


def _provenance_details(reading: Reading) -> list[str]:
    lines = [
        f"{reading.kind} for {reading.year_used}; sources: {', '.join(reading.sources) or 'none named'}."
    ]
    if reading.assumptions:
        lines.append(f"Assumptions: {', '.join(reading.assumptions)}.")
    return lines


def _year_ranges(years: Iterable[int]) -> str:
    ordered = sorted(set(years))
    if not ordered:
        return ""
    ranges = []
    start = previous = ordered[0]
    for year in ordered[1:]:
        if year != previous + 1:
            ranges.append(str(start) if start == previous else f"{start} to {previous}")
            start = year
        previous = year
    ranges.append(str(start) if start == previous else f"{start} to {previous}")
    return ", ".join(ranges)


def _period_details(readings: tuple[Reading, ...]) -> list[str]:
    lines = []
    missing = _year_ranges(r.requested_year for r in readings if r.missing_case)
    if missing:
        lines.append(
            f"The requested case has no value for {missing}; the middle value is used."
        )

    seen = set()
    for reading in readings:
        if reading.year_used not in seen:
            lines.extend(_provenance_details(reading))
            seen.add(reading.year_used)
    return lines


def sentences(
    reading: Reading | PeriodReading | EffectiveReading, currency: str, money_year: int
) -> list[str]:
    """Describe price provenance in plain words, naming both unit and money year."""
    if not isinstance(currency, str) or not currency.strip():
        raise PricePathError("currency must be a non-empty string")
    money_year = _whole_year(money_year, "money year")
    lines = [f"Values are in {currency} of {money_year}."]
    if isinstance(reading, EffectiveReading):
        if reading.origin == "typed":
            lines.append("This value was entered directly.")
        else:
            lines.extend(sentences(reading.reading, currency, money_year)[1:])
    elif isinstance(reading, PeriodReading):
        lines.append(
            f"Mean over {len(reading.per_year)} years, without weighting or discounting."
        )
        lines.extend(_period_details(reading.per_year))
        if reading.held_years:
            lines.append(_held_note(reading.per_year[-1], reading.held_years[0]))
    elif isinstance(reading, Reading):
        if reading.held:
            lines.append(_held_note(reading, reading.year_used + 1))
        if reading.missing_case:
            lines.append(
                f"The requested case has no value for {reading.year_used}; the middle value is used."
            )
        lines.extend(_provenance_details(reading))
    else:
        raise PricePathError("sentences requires a price reading")
    return lines
