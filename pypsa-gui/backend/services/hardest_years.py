# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Select the years in a stage that can be hardest for a supply check.

Coverage assumes the same hourly shape and quantities whose effect goes in one
direction. Put efficiencies, behavior such as voltage at low load, prices, or
other quantities with an unknown direction under ``either_way``. Such quantities
must match exactly for one year to cover another. The caller is responsible
for representing changes in hourly shape as well.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import pairwise
from math import fsum, isfinite
from numbers import Integral, Real
from typing import TYPE_CHECKING

from services.period_utils import in_service

if TYPE_CHECKING:
    import pandas as pd


class HardestYearsError(ValueError):
    """The inputs cannot establish coverage between years."""


@dataclass(frozen=True)
class StageJudgment:
    """Years to judge and the comparisons that explain the selection.

    Each omitted year maps to a kept year that covers it. Each kept year's
    ``harder_in`` lists its strictly harder quantities by other year in the
    stage. An empty tuple means no directional quantity is harder for that
    comparison. Differences in ``either_way`` quantities can still keep both.
    """

    years: tuple[int, ...]
    covered_by: dict[int, int]
    harder_in: dict[int, dict[int, tuple[str, ...]]]


def _values(
    quantities: Mapping[str, Mapping[int, float]], year: int
) -> tuple[float, ...]:
    values = []
    for name, series in quantities.items():
        if year not in series:
            raise HardestYearsError(f"{name!r} has no value for {year}")
        value = series[year]
        if (
            isinstance(value, bool)
            or not isinstance(value, Real)
            or not (isinstance(value, Integral) or isfinite(value))
        ):
            raise HardestYearsError(f"{name!r} must have a finite number for {year}")
        values.append(value)
    return tuple(values)


def _stage(
    years: range,
    harder_when_higher: Mapping[str, Mapping[int, float]],
    harder_when_lower: Mapping[str, Mapping[int, float]],
    either_way: Mapping[str, Mapping[int, float]],
) -> StageJudgment:
    higher = {year: _values(harder_when_higher, year) for year in years}
    lower = {year: _values(harder_when_lower, year) for year in years}
    either = {year: _values(either_way, year) for year in years}

    def covers(witness: int, year: int) -> bool:
        return (
            either[witness] == either[year]
            and all(a >= b for a, b in zip(higher[witness], higher[year]))
            and all(a <= b for a, b in zip(lower[witness], lower[year]))
            and (
                witness < year
                or higher[witness] != higher[year]
                or lower[witness] != lower[year]
            )
        )

    kept = tuple(
        year for year in years if not any(covers(other, year) for other in years)
    )
    # Coverage is transitive, so each omitted year has a witness among those kept.
    covered_by = {
        year: next(witness for witness in kept if covers(witness, year))
        for year in years
        if year not in kept
    }
    harder_in = {
        year: {
            other: (
                tuple(
                    name
                    for name, a, b in zip(
                        harder_when_higher, higher[year], higher[other]
                    )
                    if a > b
                )
                + tuple(
                    name
                    for name, a, b in zip(harder_when_lower, lower[year], lower[other])
                    if a < b
                )
            )
            for other in years
            if other != year
        }
        for year in kept
    }
    return StageJudgment(kept, covered_by, harder_in)


def judged(
    stages: Iterable[int],
    end_year: int,
    harder_when_higher: Mapping[str, Mapping[int, float]],
    harder_when_lower: Mapping[str, Mapping[int, float]],
    either_way: Mapping[str, Mapping[int, float]],
) -> dict[int, StageJudgment]:
    """Give the years to judge for each stage start, in calendar order.

    A stage includes its start and excludes the next start (or the end year).
    A year is kept if no other year in its stage is at least as hard in
    every quantity, with ties going to the earliest year. If more than one
    kept year covers an omitted year, the first such year is the witness.
    Extra quantity values outside the stages are ignored.
    """
    starts = list(stages)
    if any(
        not isinstance(year, Integral) or isinstance(year, bool)
        for year in [*starts, end_year]
    ):
        raise HardestYearsError("Stage starts and the end year must be whole years")
    starts.sort()
    if len(starts) != len(set(starts)):
        raise HardestYearsError("Stage starts must be distinct")
    if starts and end_year <= starts[-1]:
        raise HardestYearsError("The end year must follow the last stage start")

    return {
        start: _stage(
            range(start, stop), harder_when_higher, harder_when_lower, either_way
        )
        for start, stop in pairwise([*starts, end_year])
    }


def units_by_year(
    frame: "pd.DataFrame",
    size: str,
    years: Iterable[int],
    first: int,
    assumed_years: float,
) -> dict[int, float]:
    """Total a size column among the rows in service each year.

    ``first`` and ``assumed_years`` have the same meaning as in ``in_service``.
    Supply only the rows eligible to contribute to the total.
    """
    if len(frame.index) == 0:
        return dict.fromkeys(years, 0.0)
    return {
        year: fsum(frame.loc[in_service(frame, year, first, assumed_years), size])
        for year in years
    }
