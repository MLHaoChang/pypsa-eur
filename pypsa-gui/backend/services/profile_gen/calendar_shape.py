"""Pure monthly targets and day patterns on complete, hourly UTC source years.

Local month numbers group the final December UTC hours that are already January
at the site with January, and likewise for the preceding local December at the
start of a UTC year. A change of scale can leave a jump at a month boundary.
The input's power unit is unchanged; its hourly sum is energy in that unit × h.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from numbers import Integral, Real
from typing import Literal

import numpy as np
import pandas as pd

from services.profile_gen.engine import ProfileGenError
from services.profile_gen.load_archetypes import _Clock


class CalendarShapeError(ProfileGenError):
    """An hourly calendar profile or parameter is invalid."""


class MonthlyTargetError(CalendarShapeError):
    """A month cannot reach its requested value by scaling its shape."""


def _year_index(year: int) -> pd.DatetimeIndex:
    if isinstance(year, (bool, np.bool_)) or not isinstance(year, Integral):
        raise CalendarShapeError("year must be a calendar year")
    try:
        start = pd.Timestamp(year=int(year), month=1, day=1)
        stop = pd.Timestamp(year=int(year) + 1, month=1, day=1)
        return pd.date_range(start, stop, freq="h", inclusive="left")
    except (ValueError, OverflowError):
        raise CalendarShapeError(
            "year is outside the supported hourly calendar"
        ) from None


def _clock(
    index: pd.DatetimeIndex, timezone: str | None, holidays: Sequence[str] = ()
) -> _Clock:
    if timezone is not None and (not isinstance(timezone, str) or not timezone):
        raise CalendarShapeError("timezone must be an IANA zone")
    return _Clock(index, timezone, holidays, int(index[0].year))


def _nonnegative(value: Real, label: str) -> float:
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, Real):
        raise CalendarShapeError(f"{label} must be a finite non-negative number")
    try:
        number = float(value)
    except OverflowError:
        number = float("inf")
    if not np.isfinite(number) or number < 0:
        raise CalendarShapeError(f"{label} must be a finite non-negative number")
    return number


def _hourly_values(
    series: pd.Series, timezone: str | None
) -> tuple[np.ndarray, _Clock]:
    if not isinstance(series, pd.Series) or not isinstance(
        series.index, pd.DatetimeIndex
    ):
        raise CalendarShapeError(
            "series must use hourly timestamps for one whole UTC year"
        )
    index = series.index
    if index.tz is not None:
        utc = index.tz_convert(None)
        if not index.tz_localize(None).equals(utc):
            raise CalendarShapeError(
                "series must use hourly timestamps for one whole UTC year"
            )
        index = utc
    if (
        index.empty
        or index.hasnans
        or not index.equals(_year_index(index[0].year).as_unit(index.unit))
    ):
        raise CalendarShapeError(
            "series must use hourly timestamps for one whole UTC year"
        )
    clock = _clock(index, timezone)
    if series.dtype.kind not in "fiu":
        # Object-backed input must still contain real numbers, not numbers as text.
        values = np.array(
            [
                _nonnegative(value, f"month {month}: series value")
                for value, month in zip(series, clock.month, strict=True)
            ]
        )
    else:
        values = series.to_numpy(dtype=float, na_value=np.nan)
        invalid = np.flatnonzero(~np.isfinite(values) | (values < 0))
        if invalid.size:
            month = clock.month[invalid[0]]
            raise CalendarShapeError(
                f"month {month}: series value must be a finite non-negative number"
            )
    return values, clock


_Kind = Literal["mean", "peak", "energy"]


def _energy(values: np.ndarray) -> np.longdouble:
    return values.sum(dtype=np.longdouble)


def _measure(values: np.ndarray, kind: _Kind) -> np.longdouble:
    if kind == "peak":
        return np.longdouble(values.max())
    energy = _energy(values)
    return energy / values.size if kind == "mean" else energy


def _report_float(value: np.longdouble, label: str) -> float:
    number = float(value)
    if not np.isfinite(number):
        raise CalendarShapeError(f"{label} does not fit a finite value")
    return number


def monthly_values(series: pd.Series, *, timezone: str | None = None) -> list[dict]:
    """Return month, hours, mean power, peak power and energy in calendar order."""
    values, clock = _hourly_values(series, timezone)
    result = []
    for month in range(1, 13):
        block = values[clock.month == month]
        result.append(
            {
                "month": month,
                "hours": block.size,
                "mean": _report_float(_measure(block, "mean"), f"month {month}: mean"),
                "peak": float(block.max()),
                "energy": _report_float(_energy(block), f"month {month}: energy"),
            }
        )
    return result


def _capped_scale(
    values: np.ndarray, amount: np.longdouble, upper: float
) -> tuple[np.ndarray, np.longdouble]:
    """Scale and clip, keeping the target sum and preserving all zero hours."""
    positive = np.sort(values[values > 0]).astype(np.longdouble)
    # If k positive hours stay below the cap, the largest n-k hours contribute
    # exactly upper each. Solve for the common factor of the k smallest hours.
    uncapped_sum = positive.cumsum()
    capped = np.longdouble(upper) * np.arange(positive.size - 1, -1, -1)
    factors = (amount - capped) / uncapped_sum
    # The last valid partition leaves the greatest possible number of hours
    # uncapped. Include equality to give a finite factor at the attainable max.
    admissible = np.flatnonzero((factors >= 0) & (factors <= upper / positive))
    factor = factors[admissible[-1]] if admissible.size else upper / positive[0]
    return np.minimum(values.astype(np.longdouble) * factor, upper), factor


def _shape_month(
    values: np.ndarray, month: int, target: float, kind: _Kind, upper: float | None
) -> tuple[np.ndarray, np.longdouble]:
    if target == 0:
        factor = np.longdouble(1 if not values.any() else 0)
        return np.zeros_like(values), factor
    if not values.any():
        raise MonthlyTargetError(f"month {month}: this profile is all zero")
    if upper is not None:
        reachable_sum = np.longdouble(upper) * np.count_nonzero(values)
        reachable = upper if kind == "peak" else reachable_sum
        if kind == "mean":
            reachable /= values.size
        if target > float(reachable):
            raise MonthlyTargetError(
                f"month {month}: this profile can reach at most {reachable:g} ({kind})"
            )
    current = _measure(values, kind)
    if target == float(current) and (upper is None or values.max() <= upper):
        return values, np.longdouble(1)
    factor = np.longdouble(target) / current
    scaled = values.astype(np.longdouble) * factor
    if upper is None or kind == "peak" or scaled.max() <= upper:
        return scaled, factor
    amount = (
        np.longdouble(target) * values.size if kind == "mean" else np.longdouble(target)
    )
    return _capped_scale(values, min(amount, reachable_sum), upper)


def set_monthly(
    series: pd.Series,
    targets: Mapping[int, float],
    *,
    kind: _Kind,
    timezone: str | None = None,
    upper: float | None = None,
) -> tuple[pd.Series, dict]:
    """Scale each named month and report targets, achieved values and energy change.

    Each month has one scale factor. If the cap binds, larger hours stay at the
    cap while the factor for the remaining hours rises until the target is met.
    """
    if kind not in ("mean", "peak", "energy"):
        raise CalendarShapeError("kind must be mean, peak or energy")
    if not isinstance(targets, Mapping):
        raise CalendarShapeError("targets must map month numbers to values")
    if upper is not None:
        upper = _nonnegative(upper, "upper")
    checked = {}
    for month, target in targets.items():
        if (
            isinstance(month, (bool, np.bool_))
            or not isinstance(month, Integral)
            or not 1 <= month <= 12
        ):
            raise CalendarShapeError(f"month {month!r} must be an integer from 1 to 12")
        checked[int(month)] = _nonnegative(target, f"month {month}: target")

    values, clock = _hourly_values(series, timezone)
    result = values.copy()
    months = []
    for month, target in sorted(checked.items()):
        selected = clock.month == month
        with np.errstate(over="ignore", invalid="ignore"):
            updated, factor = _shape_month(values[selected], month, target, kind, upper)
            reached = updated.astype(float)
        if not np.isfinite(reached).all():
            raise MonthlyTargetError(
                f"month {month}: target does not fit finite hourly values"
            )
        _report_float(_energy(reached), f"month {month}: energy")
        reached_value = _measure(reached, kind)
        requested = np.longdouble(target)
        if abs(reached_value - requested) > requested * 1e-9:
            raise MonthlyTargetError(
                f"month {month}: target is not representable by the hourly values"
            )
        report_factor = _report_float(factor, f"month {month}: factor")
        if factor and not report_factor:
            raise MonthlyTargetError(f"month {month}: factor is too small to represent")
        result[selected] = reached
        months.append(
            {
                "month": month,
                "asked": target,
                "reached": _report_float(
                    reached_value, f"month {month}: reached {kind}"
                ),
                "factor": report_factor,
                "hours_at_cap": 0
                if upper is None
                else int(np.count_nonzero(reached == upper)),
            }
        )
    changed = ", ".join(map(str, sorted(checked)))
    energy_change = _energy(np.subtract(result, values, dtype=np.longdouble))
    shaped = pd.Series(result, index=series.index, name=series.name)
    return shaped, {
        "months": months,
        "kind": kind,
        "timezone": timezone or "UTC",
        "energy_change": _report_float(
            energy_change, f"month(s) {changed}: annual energy change"
        ),
    }


def _pattern(
    values: Sequence[float], label: str, lengths: tuple[int, ...]
) -> np.ndarray:
    try:
        count = len(values)
    except TypeError:
        count = -1
    if count not in lengths or isinstance(values, (str, bytes, Mapping)):
        allowed = " or ".join(map(str, lengths))
        raise CalendarShapeError(f"{label} must contain {allowed} values")
    return np.array(
        [
            _nonnegative(value, f"{label} {index}")
            for index, value in enumerate(values, start=1)
        ]
    )


def from_pattern(
    year: int,
    *,
    weekday: Sequence[float],
    saturday: Sequence[float] | None = None,
    sunday: Sequence[float] | None = None,
    monthly: Sequence[float] | None = None,
    holidays: Sequence[str] = (),
    timezone: str | None = None,
) -> pd.Series:
    """Read the local daily pattern and month for each hour of the UTC year."""
    idx = _year_index(year)
    clock = _clock(idx, timezone, holidays)
    workday = _pattern(weekday, "weekday hour", (24,))
    sat = workday if saturday is None else _pattern(saturday, "Saturday hour", (24,))
    sun = workday if sunday is None else _pattern(sunday, "Sunday hour", (24,))
    values = np.select(
        [clock.saturday, clock.sunday],
        [sat[clock.hour], sun[clock.hour]],
        default=workday[clock.hour],
    )
    if monthly is not None:
        factors = _pattern(monthly, "month", (12,))
        with np.errstate(over="ignore"):
            values *= factors[clock.month - 1]
        invalid = np.flatnonzero(~np.isfinite(values))
        if invalid.size:
            month = clock.month[invalid[0]]
            raise CalendarShapeError(
                f"month {month}: pattern × factor does not fit a finite value"
            )
    return pd.Series(values, index=idx)


def repeat(
    values: Sequence[float], year: int, *, timezone: str | None = None
) -> pd.Series:
    """Repeat a local day or a week whose first position is Monday at 00:00."""
    pattern = _pattern(values, "pattern hour", (24, 168))
    idx = _year_index(year)
    clock = _clock(idx, timezone)
    if len(pattern) == 24:
        return pd.Series(pattern[clock.hour], index=idx)
    # _Clock exposes holiday-aware day types. A weekly pattern needs the
    # ordinary Monday-based day of week as well as _Clock's local hour.
    local = idx.tz_localize("UTC").tz_convert(timezone) if timezone else idx
    return pd.Series(pattern[24 * local.dayofweek.to_numpy() + clock.hour], index=idx)
