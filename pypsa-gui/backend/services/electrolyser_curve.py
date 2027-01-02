"""Electrolyser power, hydrogen output and stack wear from caller-supplied data.

The dispatch model enforces its own off state and operating range before
applying the segment bounds.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from math import fsum, isfinite
from numbers import Real
from typing import Literal, NamedTuple

Basis = Literal["LHV", "HHV"]
Includes = Literal["stack", "stack_and_auxiliaries"]
Mode = Literal["off", "waiting", "starting", "running", "invalid"]
_HEATING_VALUE_KWH_PER_KG = {"LHV": 33.33, "HHV": 39.41}


class ElectrolyserCurveError(ValueError):
    """An invalid curve, setpoint or operating assumption."""


def _number(value: float, name: str, *, positive: bool = False) -> float:
    if not isinstance(value, Real) or isinstance(value, bool) or not isfinite(value):
        raise ElectrolyserCurveError(f"{name} must be a finite number")
    if value < 0 or (positive and value == 0):
        bound = "positive" if positive else "nonnegative"
        raise ElectrolyserCurveError(f"{name} must be {bound}")
    return float(value)


def _heating_value(basis: Basis) -> float:
    if basis not in ("LHV", "HHV"):
        raise ElectrolyserCurveError("basis must be LHV or HHV")
    return _HEATING_VALUE_KWH_PER_KG[basis]


@dataclass(frozen=True)
class Curve:
    """An electrical rating in MW and ordered (input share, efficiency) points.

    The first point is the smallest load and the last point is at rated load.
    The caller supplies its own source data and states whether its efficiencies
    describe the stack alone or the full electrical draw including auxiliaries.
    """

    rated_mw: float
    points: Sequence[tuple[float, float]]
    basis: Basis
    includes: Includes
    _inputs: tuple[float, ...] = field(init=False, repr=False)
    _outputs: tuple[float, ...] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        rated = _number(self.rated_mw, "rated MW", positive=True)
        _heating_value(self.basis)
        if self.includes not in ("stack", "stack_and_auxiliaries"):
            raise ElectrolyserCurveError(
                "includes must be stack or stack_and_auxiliaries"
            )
        points = tuple(
            (
                _number(share, "load share", positive=True),
                _number(efficiency, "efficiency", positive=True),
            )
            for share, efficiency in self.points
        )
        if len(points) < 2 or points[-1][0] != 1:
            raise ElectrolyserCurveError(
                "at least two points are required, ending at rated load (share 1)"
            )
        if any(share >= 1 for share, _ in points[:-1]):
            raise ElectrolyserCurveError(
                "load shares must give strictly increasing positive input power"
            )
        # Scale the decimal nameplate inputs before rounding to a float so the
        # exact minimum setpoint is accepted without admitting undersupply.
        decimal_rating = Fraction(str(rated))
        inputs = tuple(
            float(Fraction(str(share)) * decimal_rating) for share, _ in points
        )
        if inputs[0] <= 0 or any(
            right <= left for left, right in zip(inputs, inputs[1:])
        ):
            raise ElectrolyserCurveError(
                "load shares must give strictly increasing positive input power"
            )
        outputs = tuple(
            _number(power * efficiency, "hydrogen output MW", positive=True)
            for power, (_, efficiency) in zip(inputs, points, strict=True)
        )
        object.__setattr__(self, "rated_mw", rated)
        object.__setattr__(self, "points", points)
        object.__setattr__(self, "_inputs", inputs)
        object.__setattr__(self, "_outputs", outputs)

    @property
    def minimum_mw(self) -> float:
        """The first point's electrical input in MW."""
        return self._inputs[0]


class BasisValue(NamedTuple):
    value: float
    basis: Basis


def to_basis(efficiency: float, from_: Basis, to: Basis) -> BasisValue:
    """Convert an efficiency while preserving the electricity required per kg."""
    value = _number(efficiency, "efficiency")
    ratio = _heating_value(to) / _heating_value(from_)
    return BasisValue(_number(value * ratio, "converted efficiency"), to)


def kwh_per_kg(efficiency: float, basis: Basis) -> BasisValue:
    """Return kWh of electricity per kg and the basis used for the conversion."""
    value = _heating_value(basis) / _number(efficiency, "efficiency", positive=True)
    return BasisValue(_number(value, "electricity per kg"), basis)


def hydrogen_mw(curve: Curve, input_mw: float) -> float:
    """Hydrogen output in MW on the curve's basis for the electrical input."""
    power = _number(input_mw, "input MW")
    if power > curve.rated_mw:
        raise ElectrolyserCurveError("input MW is above rated load")
    if power < curve.minimum_mw:
        return 0.0
    left = bisect_right(curve._inputs, power) - 1
    if power == curve._inputs[left]:
        return curve._outputs[left]
    fraction = (power - curve._inputs[left]) / (
        curve._inputs[left + 1] - curve._inputs[left]
    )
    return curve._outputs[left] + fraction * (
        curve._outputs[left + 1] - curve._outputs[left]
    )


class Segment(NamedTuple):
    slope: float
    intercept: float


def segments(curve: Curve) -> tuple[Segment, ...]:
    """Return bounds hydrogen MW <= slope * input MW + intercept * on.

    These bounds describe the curve in its running range when on is one and
    give zero at zero input when on is zero. Use the same hydrogen basis as
    the curve. Rising slopes would cut into the offered curve and are refused.
    """
    # Compare ratios on the supplied decimals so equal slopes stay equal after
    # power and efficiency have been multiplied. Rated MW cancels in the slope.
    points = tuple(
        (Fraction(str(load)), Fraction(str(eff))) for load, eff in curve.points
    )
    result = []
    previous = None
    for i, ((left, left_eff), (right, right_eff)) in enumerate(
        zip(points, points[1:]), start=1
    ):
        left_out = left * left_eff
        slope = (right * right_eff - left_out) / (right - left)
        if previous is not None and slope > previous:
            raise ElectrolyserCurveError(
                f"rising slope from points {i - 1}–{i} ({float(points[i - 2][0]):g}–{float(left):g} rated) "
                f"to points {i}–{i + 1} ({float(left):g}–{float(right):g} rated)"
            )
        intercept = (left_out - slope * left) * Fraction(str(curve.rated_mw))
        result.append(Segment(float(slope), float(intercept)))
        previous = slope
    return tuple(result)


class OperatingHours(NamedTuple):
    running_hours: float
    full_load_hours: float | None


@dataclass(frozen=True)
class Hour:
    mode: Mode
    input_mw: float
    hydrogen_mw: float


@dataclass(frozen=True)
class Run:
    basis: Basis
    includes: Includes
    steps: tuple[Hour, ...]
    invalid_hours: tuple[int, ...]
    starts: int
    operating_hours: OperatingHours


def follow(
    curve: Curve,
    input_mw: Sequence[float],
    standby_mw: float,
    start_hours: int,
    hours: int,
) -> Run:
    """Check a run of one-hour setpoints, starting off.

    Zero is off, positive standby draw is waiting, and other inputs outside
    the running range are invalid. Invalid hours use zero-based indices and
    retain the supplied power. Each uninterrupted spell of operating power
    has one start, delivering hydrogen only after start_hours have elapsed.
    Elapsed and equivalent full-load hours both count only productive operation.
    """
    standby = _number(standby_mw, "standby MW")
    if standby >= curve.minimum_mw:
        raise ElectrolyserCurveError("standby MW must be below the smallest load")
    if type(hours) is not int or hours < 0 or hours != len(input_mw):
        raise ElectrolyserCurveError(
            "hours must equal the number of hourly input values"
        )
    if type(start_hours) is not int or start_hours < 0:
        raise ElectrolyserCurveError("start_hours must be a nonnegative whole number")

    steps = []
    invalid = []
    loads = []
    starts = consecutive = 0
    for index, value in enumerate(input_mw):
        power = _number(value, f"input MW at hour {index}")
        output = 0.0
        mode: Mode
        if curve.minimum_mw <= power <= curve.rated_mw:
            if consecutive == 0:
                starts += 1
            if consecutive < start_hours:
                mode = "starting"
            else:
                mode = "running"
                output = hydrogen_mw(curve, power)
                loads.append(power / curve.rated_mw)
            consecutive += 1
        else:
            consecutive = 0
            if power == 0:
                mode = "off"
            elif power == standby:
                mode = "waiting"
            else:
                mode = "invalid"
                invalid.append(index)
        steps.append(Hour(mode, power, output))
    return Run(
        curve.basis,
        curve.includes,
        tuple(steps),
        tuple(invalid),
        starts,
        OperatingHours(len(loads), fsum(loads)),
    )


class StackChange(NamedTuple):
    year: int
    cost: float
    stop_h: float


@dataclass(frozen=True)
class StackSchedule:
    changes: tuple[StackChange, ...]
    operating_hours: OperatingHours
    hours_since_change: float


def stack_changes(
    running_hours_by_year: Mapping[int, float | OperatingHours]
    | Sequence[float | OperatingHours],
    stack_life_h: float,
    cost: float,
    stop_h: float,
) -> StackSchedule:
    """Schedule replacements at each lifetime threshold, keeping overshoot.

    Pass calendar-year keys or a sequence starting at project year 1. An
    OperatingHours entry supplies independently measured full-load hours.
    The total full-load hours are unknown if any positive operating year omits
    them. Downtime is reported per change and is not subtracted from measured
    running hours.
    """
    life = Fraction(str(_number(stack_life_h, "stack life hours", positive=True)))
    event_cost = _number(cost, "stack replacement cost")
    event_stop = _number(stop_h, "stack replacement stop hours")
    if isinstance(running_hours_by_year, Mapping):
        if any(type(year) is not int or year <= 0 for year in running_hours_by_year):
            raise ElectrolyserCurveError("year keys must be positive whole numbers")
        yearly = sorted(running_hours_by_year.items())
    else:
        yearly = enumerate(running_hours_by_year, start=1)

    events = []
    total_running = age = Fraction(0)
    full_load: list[float] = []
    full_load_known = True
    for year, hours in yearly:
        running, equivalent = (
            hours if isinstance(hours, OperatingHours) else (hours, None)
        )
        running = _number(running, "running hours")
        if equivalent is None:
            full_load_known &= running == 0
        else:
            equivalent = _number(equivalent, "full-load hours")
            if equivalent > running:
                raise ElectrolyserCurveError(
                    "full-load hours cannot exceed running hours"
                )
            full_load.append(equivalent)
        year_running = Fraction(str(running))
        total_running += year_running
        count, age = divmod(age + year_running, life)
        events.extend(StackChange(year, event_cost, event_stop) for _ in range(count))
    totals = OperatingHours(
        float(total_running), fsum(full_load) if full_load_known else None
    )
    return StackSchedule(tuple(events), totals, float(age))


def worn(
    efficiency: float, hours_since_change: float, percent_per_1000h: float
) -> float:
    """Apply stack wear, e.g. pass 0.1 for a 0.1% rise in kWh/kg per 1,000 h."""
    value = _number(efficiency, "efficiency", positive=True)
    hours = _number(hours_since_change, "hours since change")
    share = _number(percent_per_1000h, "wear percent per 1000 hours") / 100
    return value / (1 + share * (hours / 1000))
