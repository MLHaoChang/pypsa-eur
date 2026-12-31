# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Annual values from typed points, with the way each value was obtained."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from itertools import pairwise
from math import exp, isfinite, log
from numbers import Integral, Real


class GrowthPathError(ValueError):
    """The inputs cannot define an annual growth path."""


@dataclass(frozen=True)
class YearValue:
    """A value in the same units as the points, with its provenance."""

    value: float
    way: str
    _single_point_multiplier: float | None = field(default=None, repr=False)


def _whole_year(year: int) -> bool:
    return isinstance(year, Integral) and not isinstance(year, bool)


def _point_value(year: int, value: float) -> float:
    message = f"The point for {year} must have a finite, non-negative value"
    if isinstance(value, bool) or not isinstance(value, Real):
        raise GrowthPathError(message)
    try:
        value = float(value)
    except OverflowError as exc:
        raise GrowthPathError(message) from exc
    if not isfinite(value) or value < 0:
        raise GrowthPathError(message)
    return value


def _after_multiplier(after: str | float) -> float | None:
    if after == "hold":
        return None
    # Same rate bounds as load_growth_problems. Importing its solver package
    # installs solver hooks, while this calculation only needs the bounds.
    if isinstance(after, bool) or not isinstance(after, (int, float)):
        raise GrowthPathError(
            "After the last point, use hold or a number in % per year"
        )
    try:
        finite = isfinite(after)
    except OverflowError:
        finite = False
    if not finite:
        raise GrowthPathError("The rate after the last point must be finite")
    if after <= -100:
        raise GrowthPathError("The rate after the last point must be above -100 %")
    return 1.0 + after / 100.0


def _compound(multiplier: float, years: int) -> float:
    try:
        return multiplier**years
    except OverflowError:
        return float("inf")


def _extend(value: float, multiplier: float, years: int) -> float:
    if value == 0:
        return 0.0
    factor = _compound(multiplier, years)
    if not isfinite(factor) or (factor == 0 and value > 1):
        # The factor can overflow or underflow with a representable product.
        return exp(log(value) + years * log(multiplier))
    return value * factor


def path(
    points: Mapping[int, float],
    ways: Mapping[tuple[int, int], str],
    first: int,
    last: int,
    after: str | float,
) -> dict[int, YearValue]:
    """Give the value for each calendar year from ``first`` through ``last``.

    Key each way by the pair of neighbouring point years. ``stays`` jumps in
    the second point's year, ``even`` is a straight line, and ``rate`` is a
    constant compound rate. ``own`` requires a typed point in every year, so
    each gap marked ``own`` joins successive calendar years.

    After the last point, explicitly choose hold or a compound rate in percent
    per year. Point years always read as typed. Interpolation is unrounded.
    """
    if not _whole_year(first) or not _whole_year(last):
        raise GrowthPathError("First and last must each be a whole year")
    if last < first:
        raise GrowthPathError("The last year must be at least the first year")
    if not points:
        raise GrowthPathError("Provide a point for the first year")
    if any(not _whole_year(year) for year in points):
        raise GrowthPathError("Each point must have a whole year")
    if any(year < first or year > last for year in points):
        raise GrowthPathError("A point is outside the first and last years")

    years = sorted(points)
    if years[0] != first:
        raise GrowthPathError("A year before the first point has no value")
    gaps = list(pairwise(years))
    if ways.keys() != set(gaps):
        raise GrowthPathError("Provide one way per gap between neighbouring points")
    values = {year: _point_value(year, points[year]) for year in years}
    multiplier = _after_multiplier(after)

    result = {}
    for start, stop in gaps:
        a, b = values[start], values[stop]
        way = ways[start, stop]
        result[start] = YearValue(a, "typed")
        inner_years = range(start + 1, stop)
        if way == "own":
            if inner_years:
                raise GrowthPathError(
                    f"The own way needs a point for every year from {start} to {stop}"
                )
        elif way == "stays":
            result.update((year, YearValue(a, way)) for year in inner_years)
        elif way == "even":
            for year in inner_years:
                fraction = (year - start) / (stop - start)
                result[year] = YearValue(a + (b - a) * fraction, way)
        elif way == "rate":
            if a <= 0 or b <= 0:
                raise GrowthPathError(
                    f"The rate way needs positive points in {start} and {stop}"
                )
            # Interpolate the logs to compound by a constant annual rate,
            # including when the ratio b/a cannot be represented as a float.
            start_log, stop_log = log(a), log(b)
            low, high = sorted((a, b))
            for year in inner_years:
                fraction = (year - start) / (stop - start)
                value = exp(start_log + (stop_log - start_log) * fraction)
                # Roundoff must not move the value past either endpoint.
                result[year] = YearValue(max(low, min(high, value)), way)
        else:
            raise GrowthPathError(f"Unknown growth way for {start} to {stop}: {way!r}")

    end = years[-1]
    point_multiplier = multiplier if len(years) == 1 else None
    result[end] = YearValue(
        values[end], "typed", _single_point_multiplier=point_multiplier
    )
    for year in range(end + 1, last + 1):
        if multiplier is None:
            result[year] = YearValue(values[end], "held")
            continue
        try:
            value = _extend(values[end], multiplier, year - end)
        except OverflowError:
            value = float("inf")
        if not isfinite(value):
            raise GrowthPathError(
                f"The rate after the last point must give a finite value in {year}"
            )
        result[year] = YearValue(value, "rate")
    return result


def factors(path: Mapping[int, YearValue], base_year: int) -> dict[int, float]:
    """Give unrounded multiples of the value in a present, positive base year.

    When based at the only point of a rate path, use the rate directly and
    require a positive, finite multiplier at the solver's six decimals.
    """
    if base_year not in path or path[base_year].value <= 0:
        raise GrowthPathError("Choose a base year with a positive value on the path")
    base = path[base_year]
    if base._single_point_multiplier is not None:
        # Multiplying by the point value and dividing it out can move a factor
        # across a six-decimal rounding boundary.
        result = {}
        for year in path:
            factor = _compound(base._single_point_multiplier, year - base_year)
            if not isfinite(factor) or round(factor, 6) <= 0:
                raise GrowthPathError(
                    f"The growth factor in {year} must be finite and above 0 at six decimals"
                )
            result[year] = factor
        return result

    result = {year: row.value / base.value for year, row in path.items()}
    if any(not isfinite(value) for value in result.values()):
        raise GrowthPathError("The base year must give finite growth factors")
    return result
