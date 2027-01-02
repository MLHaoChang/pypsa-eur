"""Ordered shedding of named loads on an hourly timeline, in MW and MWh."""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Context, Decimal, localcontext
from numbers import Integral
from typing import Literal

import numpy as np
import pandas as pd
from numpy.typing import ArrayLike, NDArray

HOURLY_SECONDS_NOTE = (
    "An hourly step cannot resolve interruptions in seconds. "
    "Any hour of missing load counts as a break for a group with a seconds limit."
)
_as_decimal = np.frompyfunc(Decimal, 1, 1)
_as_binary_decimal = np.frompyfunc(Decimal.from_float, 1, 1)


class LoadGroupError(ValueError):
    """An invalid load group, shortage, or hourly timeline."""


@dataclass(frozen=True)
class Group:
    name: str
    mw: ArrayLike
    rule: Literal["no_break", "seconds", "hours", "may_be_off"]
    limit: float | None
    place: int
    blocks: ArrayLike | None = None


@dataclass(frozen=True)
class Break:
    draw: tuple[int, ...]
    start: object
    length_hours: int


@dataclass(frozen=True)
class GroupShare:
    # Energy missing counts the physical loss at the load, including whole-block excess.
    cut_mw: NDArray[np.float64]
    missing_mwh: NDArray[np.float64]
    hours_missing: NDArray[np.intp]
    longest_break_hours: NDArray[np.intp]
    violations: tuple[Break, ...]


@dataclass(frozen=True)
class Share:
    groups: dict[str, GroupShare]
    cut_but_not_missing: NDArray[np.float64]
    notes: tuple[str, ...]


@dataclass(frozen=True)
class UPSNeed:
    mw: float
    seconds_not_kept: tuple[str, ...]


def _nonnegative(values: ArrayLike, name: str) -> NDArray[np.float64]:
    try:
        array = np.asarray(values, dtype=float)
    except (TypeError, ValueError, OverflowError) as exc:
        raise LoadGroupError(f"{name} must be finite and nonnegative.") from exc
    if not np.isfinite(array).all() or np.any(array < 0):
        raise LoadGroupError(f"{name} must be finite and nonnegative.")
    return array


def _number(value: float, name: str) -> float:
    number = _nonnegative(value, name)
    if number.ndim != 0:
        raise LoadGroupError(f"{name} must be one number.")
    return float(number)


def _ordered_groups(groups: Iterable[Group], length: int | None = None):
    groups = tuple(groups)
    if any(
        not isinstance(g.place, Integral) or isinstance(g.place, bool) or g.place < 1
        for g in groups
    ) or len({g.place for g in groups}) != len(groups):
        raise LoadGroupError("Each group must have a distinct positive integer place.")
    if any(not isinstance(g.name, str) or not g.name.strip() for g in groups) or len(
        {g.name for g in groups}
    ) != len(groups):
        raise LoadGroupError("Each group must have a distinct, nonempty name.")

    for group in sorted(groups, key=lambda g: g.place):
        name = group.name
        load = _nonnegative(group.mw, f"{name} MW")
        if load.ndim != 1 or (length is not None and load.size != length):
            raise LoadGroupError(f"{name} MW must be a one-dimensional series of matching length.")
        length = load.size
        if group.rule in ("seconds", "hours"):
            if group.limit is None:
                raise LoadGroupError(f"{name} requires a {group.rule} limit.")
            limit = _number(group.limit, f"{name} limit")
        elif group.rule in ("no_break", "may_be_off"):
            if group.limit is not None:
                raise LoadGroupError(f"{name} cannot have a limit with rule {group.rule}.")
            limit = None
        else:
            raise LoadGroupError(f"{name} has an unknown rule.")

        steps = np.empty(0) if group.blocks is None else _nonnegative(group.blocks, f"{name} blocks")
        if steps.ndim != 1 or np.any(steps == 0):
            raise LoadGroupError(f"{name} blocks must be a sequence of positive MW steps.")
        with np.errstate(over="ignore"):
            total_steps = steps.sum()
        if not np.isfinite(total_steps):
            raise LoadGroupError(f"{name} cumulative blocks must be finite.")
        yield group, load, limit, steps


def _timeline(hours):
    try:
        axis = hours if isinstance(hours, pd.Index) else pd.Index(hours)
    except (TypeError, ValueError) as exc:
        raise LoadGroupError("Hours must be a sequence of hourly labels.") from exc

    same_period = np.ones(max(0, len(axis) - 1), dtype=bool)
    ticks = axis
    if isinstance(axis, pd.MultiIndex):
        if axis.nlevels != 2:
            raise LoadGroupError("Use two index levels for period and hour.")
        periods = axis.get_level_values(0)
        if periods.hasnans:
            raise LoadGroupError("Each hour must have a period label.")
        same_period = np.asarray(periods[:-1] == periods[1:])
        ticks = axis.get_level_values(1)

    if len(axis) == 0:
        return axis, same_period
    if isinstance(ticks, pd.DatetimeIndex):
        if ticks.hasnans:
            raise LoadGroupError("Hour labels must be valid timestamps.")
        delta = ticks[1:] - ticks[:-1]
        increasing = delta > pd.Timedelta(0)
        adjacent = delta == pd.Timedelta(hours=1)
    elif pd.api.types.is_numeric_dtype(ticks.dtype):
        numeric = np.asarray(ticks, dtype=float)
        if not np.isfinite(numeric).all():
            raise LoadGroupError("Hour labels must be finite.")
        delta = np.diff(numeric)
        increasing = delta > 0
        adjacent = delta == 1
    else:
        raise LoadGroupError("Hour labels must be numeric or datetime.")
    if np.any(same_period & ~increasing) or not axis.is_unique:
        raise LoadGroupError("Hour labels must be unique and ordered within each period.")
    return axis, same_period & adjacent


def _measure(cut, axis, connected, rule, limit):
    draw_shape = cut.shape[:-1]
    hours = cut.shape[-1]
    interrupted = cut > 0
    longest = np.zeros(draw_shape, dtype=np.intp)
    violations = ()
    if hours:
        mask = interrupted.reshape(-1, hours)
        paired = mask[:, :-1] & mask[:, 1:] & connected
        starts = mask.copy()
        ends = mask.copy()
        starts[:, 1:] &= ~paired
        ends[:, :-1] &= ~paired

        rows, first = np.nonzero(starts)
        _, last = np.nonzero(ends)
        length = last - first + 1
        np.maximum.at(longest.ravel(), rows, length)
        too_long = None
        if rule == "hours":
            too_long = length > limit
        elif rule in ("seconds", "no_break"):
            too_long = np.ones_like(length, dtype=bool)
        if too_long is not None:
            violations = tuple(
                Break(
                    tuple(int(k) for k in np.unravel_index(row, draw_shape)) if draw_shape else (),
                    axis[start],
                    int(duration),
                )
                for row, start, duration in zip(
                    rows[too_long], first[too_long], length[too_long], strict=True
                )
            )
    return GroupShare(cut, cut.sum(axis=-1), interrupted.sum(axis=-1), longest, violations)


def _binary_alias(missing, nominal, binary, rolling):
    """Recognize binary encodings of an otherwise exact load boundary."""
    nominal_mw = nominal.astype(float)
    binary_mw = binary.astype(float)
    rounded = (nominal_mw != binary_mw) & (missing == binary_mw)
    # Recognize a sequential sum one float above nominal only when its
    # exact binary inputs also sum above nominal. Integer loads with a
    # large prefix get no extra allowance from addition rounding.
    sequential = (
        (missing == rolling)
        & (rolling > nominal_mw)
        & (rolling == np.nextafter(nominal_mw, np.inf))
        & np.isfinite(rolling)
        & (binary > nominal)
    )
    ends = np.broadcast_to(nominal, sequential.shape)
    # The rounding cannot stand in for a full decimal unit at the
    # precision of the supplied capacities.
    sequential[sequential] = [
        Decimal(str(value)) - end < Decimal(1).scaleb(end.as_tuple().exponent)
        for value, end in zip(missing[sequential], ends[sequential], strict=True)
    ]
    return rounded | sequential


def _block_cut(missing, need, load, steps, before, pending):
    cut = np.zeros_like(missing)
    excess = np.zeros_like(missing)
    nominal_load, binary_load = load
    nominal_before, binary_before, rolling_before = before
    load_mw = nominal_load.astype(float)
    nominal_steps = np.cumsum(_as_decimal(steps.astype(str)))
    binary_steps = np.cumsum(_as_binary_decimal(steps))
    rolling_steps = np.cumsum(steps)
    # Include the remainder of the hourly load as the final step.
    full = Decimal("Infinity")
    for nominal_step, binary_step, rolling_step in zip(
        (*nominal_steps, full), (*binary_steps, full), (*rolling_steps, np.inf), strict=True
    ):
        capacity = np.minimum(nominal_step, nominal_load)
        binary_end = binary_before + np.minimum(binary_step, binary_load)
        rolling_end = rolling_before + np.minimum(rolling_step, load_mw)
        alias = _binary_alias(missing, nominal_before + capacity, binary_end, rolling_end)
        np.copyto(cut, capacity.astype(float), where=pending)
        over = np.where(alias, 0, np.maximum(capacity - need, 0)).astype(float)
        np.copyto(excess, over, where=pending)
        pending = pending & (need > capacity) & ~alias
    return cut, excess


def share(groups: Iterable[Group], missing_mw: ArrayLike, hours: ArrayLike) -> Share:
    """Allocate shortages on the last axis. Each preceding axis indexes draws.

    Hour labels are numeric or datetime, optionally indexed by (period, hour)
    like a PyPSA horizon. Each observation is one hour. Gaps and changes of
    period split breaks. Summaries have the shape of the leading draw axes.
    Each violation names its draw coordinate and the original start label.

    Block steps are taken as ordered prefixes. A prefix stops at the hour's
    available load, and any load beyond the listed steps is one final block.
    """
    axis, connected = _timeline(hours)
    missing = _nonnegative(missing_mw, "Shortage MW")
    if missing.ndim == 0 or missing.shape[-1] != len(axis):
        raise LoadGroupError("Shortage MW and hours must have matching length.")
    ordered = tuple(_ordered_groups(groups, len(axis)))

    # Keep the original MW's decimal values through allocation and block
    # accounting so a large prefix cannot erase smaller loads. Also recognize
    # the binary encoding of a prefix (e.g. 0.1 + 0.2) when rounding the exact
    # binary inputs yields a different float from rounding their nominal sum.
    # A rounded value common to both sums grants no additional tolerance.
    loads = np.vstack([np.zeros(len(axis)), *(load for _, load, _, _ in ordered)])
    results = {}
    excess = np.zeros_like(missing)
    with localcontext(Context(prec=40)), np.errstate(over="ignore"):
        nominal_loads = _as_decimal(loads.astype(str))
        binary_loads = _as_binary_decimal(loads)
        nominal = nominal_loads.cumsum(axis=0)
        binary = binary_loads.cumsum(axis=0)
        rolling = loads.cumsum(axis=0)
        requested = _as_decimal(missing.astype(str))
        if not np.isfinite(nominal[-1].astype(float)).all():
            raise LoadGroupError("Total load MW must be finite.")
        if np.any((requested > nominal[-1]) & ~_binary_alias(missing, nominal[-1], binary[-1], rolling[-1])):
            raise LoadGroupError("Shortage MW exceeds the total load.")

        for i, (group, load, limit, steps) in enumerate(ordered):
            need = np.maximum(requested - nominal[i], 0)
            needs_cut = (need > 0) & ~_binary_alias(missing, nominal[i], binary[i], rolling[i])
            if steps.size:
                cut, block_excess = _block_cut(
                    missing, need, (nominal_loads[i + 1], binary_loads[i + 1]),
                    steps, (nominal[i], binary[i], rolling[i]), needs_cut
                )
                excess += block_excess
            else:
                cut = np.where(needs_cut, np.minimum(need, nominal_loads[i + 1]), 0).astype(float)
                finish = _binary_alias(missing, nominal[i + 1], binary[i + 1], rolling[i + 1])
                np.copyto(cut, load, where=needs_cut & finish)
            results[group.name] = _measure(cut, axis, connected, group.rule, limit)
    notes = (HOURLY_SECONDS_NOTE,) if any(g.rule == "seconds" for g, *_ in ordered) else ()
    return Share(results, excess, notes)


def ups_need(groups: Iterable[Group], supply_ready_s: float, margin: float = 0.10) -> UPSNeed:
    """Size in MW for the simultaneous no-break load and name unserved seconds groups."""
    supply_ready_s = _number(supply_ready_s, "supply_ready_s")
    margin = _number(margin, "margin")
    total = np.empty(0)
    not_kept = []
    with np.errstate(over="ignore"):
        for group, load, limit, _ in _ordered_groups(groups):
            if group.rule == "no_break":
                if not total.size:
                    total = np.zeros_like(load)
                total += load
            elif group.rule == "seconds" and limit < supply_ready_s:
                not_kept.append(group.name)
        required = total.max(initial=0) * (1 + margin)
    if not np.isfinite(required):
        raise LoadGroupError("Required capacity MW must be finite.")
    return UPSNeed(float(required), tuple(not_kept))


def two_classes(critical_mw: ArrayLike, other_mw: ArrayLike) -> tuple[Group, Group]:
    """Map the ordinary split to Other (cut first) and Critical (no break)."""
    other = Group("Other", _nonnegative(other_mw, "Other MW"), "may_be_off", None, 1)
    critical = Group("Critical", _nonnegative(critical_mw, "Critical MW"), "no_break", None, 2)
    if np.ndim(other.mw) != 1 or np.shape(other.mw) != np.shape(critical.mw):
        raise LoadGroupError("Critical and other MW must be one-dimensional and have matching length.")
    return other, critical
