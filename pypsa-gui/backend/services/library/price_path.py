"""Read a yearly price path consistently for years and model periods.

The module is deliberately pure: callers provide the path and its unit and money year.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
import json
import math
from dataclasses import dataclass
from numbers import Real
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


def check_path(path: Iterable[Any]) -> tuple[YearPrice, ...]:
    """Validate and return an immutable, sorted copy of a path."""
    try:
        points = tuple(
            YearPrice(
                _field(p, "year"),
                _field(p, "value"),
                _field(p, "kind"),
                tuple(_field(p, "sources", ())),
                tuple(_field(p, "assumptions", ())),
                _field(p, "low"),
                _field(p, "high"),
            )
            for p in path
        )
    except (TypeError, AttributeError) as exc:
        raise PricePathError(
            "price path points must provide year, value, kind, sources and assumptions"
        ) from exc
    if not points:
        raise PricePathError("price path is empty; provide at least one year")
    for point in points:
        if isinstance(point.year, bool) or not isinstance(point.year, int):
            raise PricePathError(f"price path year {point.year!r} must be a whole year")
        try:
            finite = math.isfinite(point.value)
        except (TypeError, ValueError):
            finite = False
        if not finite:
            raise PricePathError(f"price value for {point.year} must be finite")
        for label, value in (("low", point.low), ("high", point.high)):
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, Real)
                or not math.isfinite(value)
            ):
                raise PricePathError(f"{label} price for {point.year} must be finite")
    points = tuple(sorted(points, key=lambda p: p.year))
    for previous, current in zip(points, points[1:]):
        if current.year == previous.year:
            raise PricePathError(f"price path contains year {current.year} twice")
        if current.year != previous.year + 1:
            raise PricePathError(
                f"price path gap between {previous.year} and {current.year}; join the path first"
            )
    return points


def _case_value(point: YearPrice, case: str) -> tuple[float, bool]:
    if case not in ("low", "middle", "high"):
        raise PricePathError(f"unknown price case {case!r}; use low, middle or high")
    value = getattr(point, case) if case != "middle" else None
    if case == "middle":
        return float(point.value), False
    if value is None:
        return float(point.value), True
    return float(value), False


def in_year(path: Iterable[Any], year: int, case: str = "middle") -> Reading:
    points = check_path(path)
    if isinstance(year, bool) or not isinstance(year, int):
        raise PricePathError(f"requested year {year!r} must be a whole year")
    if case not in ("low", "middle", "high"):
        raise PricePathError(f"unknown price case {case!r}; use low, middle or high")
    if year < points[0].year:
        raise PricePathError(
            f"requested year {year} is before the first path year {points[0].year}"
        )
    point = next((p for p in points if p.year >= year), points[-1])
    # A gap is invalid even if the requested year itself is populated: no implicit joining.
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


def over_period(
    path: Iterable[Any], start: int, years: int, case: str = "middle"
) -> PeriodReading:
    if isinstance(years, bool) or not isinstance(years, int) or years <= 0:
        raise PricePathError("period years must be a positive whole number")
    if isinstance(start, bool) or not isinstance(start, int):
        raise PricePathError(f"period start {start!r} must be a whole year")
    points = check_path(path)
    if start < points[0].year:
        raise PricePathError(
            f"period starts in {start}, before the first path year {points[0].year}"
        )
    readings = tuple(in_year(points, y, case) for y in range(start, start + years))
    return PeriodReading(
        sum(r.value for r in readings) / years,
        readings,
        tuple(r.requested_year for r in readings if r.held),
        tuple(r.requested_year for r in readings if r.missing_case),
    )


def effective(
    path: Iterable[Any], year: int, typed: Real | None, case: str = "middle"
) -> EffectiveReading:
    if typed is not None:
        if (
            isinstance(typed, bool)
            or not isinstance(typed, Real)
            or not math.isfinite(typed)
        ):
            raise PricePathError("typed price must be a finite number or None")
        return EffectiveReading(float(typed), "typed", None)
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
    if case not in ("low", "middle", "high"):
        raise PricePathError(f"unknown price case {case!r}; use low, middle or high")
    if not isinstance(currency, str) or not currency.strip():
        raise PricePathError("currency must be a non-empty string")
    if isinstance(money_year, bool) or not isinstance(money_year, int):
        raise PricePathError("money year must be a whole year")
    if typed is not None and (
        isinstance(typed, bool)
        or not isinstance(typed, Real)
        or not math.isfinite(typed)
    ):
        raise PricePathError("typed price must be a finite number or None")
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


def sentences(
    reading: Reading | PeriodReading | EffectiveReading, currency: str, money_year: int
) -> list[str]:
    """Describe price provenance in plain words, naming both unit and money year."""
    if not isinstance(currency, str) or not currency.strip():
        raise PricePathError("currency must be a non-empty string")
    if isinstance(money_year, bool) or not isinstance(money_year, int):
        raise PricePathError("money year must be a whole year")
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
        for item in reading.per_year:
            lines.extend(sentences(item, currency, money_year)[1:])
    elif isinstance(reading, Reading):
        if reading.held:
            lines.append(
                f"Held at the value of {reading.year_used} for {reading.year_used + 1} to {reading.requested_year}."
            )
        if reading.missing_case:
            lines.append(
                f"The requested case has no value for {reading.year_used}; the middle value is used."
            )
        lines.append(
            f"{reading.kind} for {reading.year_used}; sources: {', '.join(reading.sources) or 'none named'}."
        )
        if reading.assumptions:
            lines.append(f"Assumptions: {', '.join(reading.assumptions)}.")
    else:
        raise PricePathError("sentences requires a price reading")
    return lines
