"""Fuel tank endurance and one-outage accounting in physical fuel energy."""

from __future__ import annotations

from dataclasses import dataclass
import math
from collections.abc import Hashable, Sequence

import numpy as np


@dataclass(frozen=True)
class LastsResult:
    shortest_h: float | None
    shortest_month: Hashable | None
    start: int | None
    by_month: dict[Hashable, float | None]
    days: float | None
    shortest_at_least: bool = False
    by_month_at_least: dict[Hashable, bool] | None = None


@dataclass(frozen=True)
class Shortage:
    start_h: float
    hours: float


@dataclass(frozen=True)
class Delivery:
    at_h: float
    fuel_mwh: float


@dataclass(frozen=True)
class OutageResult:
    hours_served: float
    hours_without_fuel: float
    shortages: tuple[Shortage, ...]
    deliveries: tuple[Delivery, ...]


def _burn_array(fuel_mw: Sequence[float]) -> np.ndarray:
    burn = np.asarray(fuel_mw, dtype=float)
    if burn.ndim != 1 or burn.size == 0:
        raise ValueError("fuel_mw must be a non-empty one-dimensional series")
    if not np.isfinite(burn).all() or (burn < 0).any():
        raise ValueError("fuel_mw must contain finite non-negative fuel burn")
    return burn


def _positive(value: float, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be finite and above 0") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be finite and above 0")
    return number


def _steps(value: float | Sequence[float], n: int) -> np.ndarray:
    """Expand a scalar step width or validate one width per sample."""
    raw = np.asarray(value, dtype=float)
    if raw.ndim == 0:
        number = _positive(float(raw), "step_h")
        return np.full(n, number)
    if raw.ndim != 1 or raw.size != n:
        raise ValueError("step_h must be a positive scalar or one width per fuel_mw step")
    if not np.isfinite(raw).all() or (raw <= 0).any():
        raise ValueError("step_h values must be finite and above 0")
    return raw


def _validate_calendar(labels: list[Hashable], widths: np.ndarray) -> None:
    """Require a complete ordered hourly calendar for a repeating series."""
    if len(labels) not in (8760, 8784) or not np.all(widths == 1.0):
        raise ValueError("wraps=True requires a complete hourly calendar (8760 or 8784 steps)")
    runs: list[tuple[Hashable, int]] = []
    for label in labels:
        if runs and runs[-1][0] == label:
            runs[-1] = (label, runs[-1][1] + 1)
        else:
            runs.append((label, 1))
    expected = [31, 28 + (len(labels) == 8784), 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    if len(runs) != 12 or [count for _, count in runs] != [days * 24 for days in expected]:
        raise ValueError("wraps=True requires an ordered complete hourly calendar")


def _validate_wrapping_steps(widths: np.ndarray) -> None:
    if len(widths) not in (8760, 8784) or not np.all(widths == 1.0):
        raise ValueError("wraps=True requires a complete hourly calendar (8760 or 8784 steps)")


def _delivery_time(value: float) -> float:
    number = _positive(value, "fuel_delivery_h")
    if number < 1.0:
        raise ValueError("fuel_delivery_h must be at least 1 h")
    return number


def lasts(
    fuel_mw: Sequence[float],
    tank_mwh: float,
    step_h: float | Sequence[float],
    months: Sequence[Hashable],
    wraps: bool,
) -> LastsResult:
    """Return exact tank-empty times at every step start.

    Each sample is physical fuel MW averaged over its interval. ``step_h`` can
    be a scalar or a matching sequence of interval widths.
    With ``wraps`` the series repeats, representing a full ordered year. Without
    it, a run that reaches the last sample is reported as at least its observed
    horizon (the finite returned duration).
    """
    burn = _burn_array(fuel_mw)
    tank = _positive(tank_mwh, "tank_mwh")
    widths = _steps(step_h, len(burn))
    labels = list(months)
    if len(labels) != len(burn):
        raise ValueError("months must have one label for each fuel_mw step")
    if wraps:
        _validate_calendar(labels, widths)
    if not any(burn):
        empty = {m: None for m in dict.fromkeys(labels)}
        return LastsResult(
            None, None, None, empty, None, False, {m: False for m in empty}
        )

    n = len(burn)
    energy = np.concatenate(([0.0], np.cumsum(burn * widths)))
    annual_energy = energy[-1]
    elapsed = np.concatenate(([0.0], np.cumsum(widths)))
    starts = np.arange(n)
    targets = energy[:-1] + tank
    ends = np.searchsorted(energy, targets, side="left")
    durations = np.empty(n, dtype=float)
    at_least = np.zeros(n, dtype=bool)
    finite = ends <= n
    end_idx = ends[finite]
    start_idx = starts[finite]
    before = energy[end_idx - 1] - energy[start_idx]
    durations[finite] = (
        elapsed[end_idx - 1] - elapsed[start_idx]
        + (tank - before) / burn[end_idx - 1]
    )
    if not wraps:
        durations[~finite] = elapsed[-1] - elapsed[starts[~finite]]
        at_least[~finite] = True
    else:
        tail_energy = annual_energy - energy[:-1]
        crosses = tank > tail_energy
        remaining = tank - tail_energy[crosses]
        cycles = np.ceil(remaining / annual_energy).astype(int) - 1
        remainder = remaining - cycles * annual_energy
        exact_cycle = np.isclose(remainder, 0.0, rtol=0.0, atol=1e-10)
        remainder[exact_cycle] = annual_energy
        cycles[exact_cycle] -= 1
        wrap_ends = np.searchsorted(energy, remainder, side="left")
        wrap_before = energy[wrap_ends - 1]
        wrap_elapsed = (
            (elapsed[-1] - elapsed[starts[crosses]])
            + cycles * elapsed[-1]
            + elapsed[wrap_ends - 1]
            + (remainder - wrap_before) / burn[wrap_ends - 1]
        )
        durations[crosses] = wrap_elapsed

    group_min: dict[Hashable, tuple[float, int]] = {}
    for i, (label, duration) in enumerate(zip(labels, durations)):
        if duration is not None and (
            label not in group_min or duration < group_min[label][0]
        ):
            group_min[label] = (duration, i)
    by_month = {
        label: group_min.get(label, (None, None))[0] for label in dict.fromkeys(labels)
    }
    by_month_at_least = {
        label: bool(group_min.get(label) and at_least[group_min[label][1]])
        for label in dict.fromkeys(labels)
    }
    if not group_min:
        return LastsResult(None, None, None, by_month, None, False, by_month_at_least)
    shortest, start = min(group_min.values())
    return LastsResult(
        shortest,
        labels[start],
        start,
        by_month,
        shortest / 24.0,
        bool(at_least[start]),
        by_month_at_least,
    )


def outage(
    fuel_mw: Sequence[float],
    tank_mwh: float,
    delivery_h: float,
    step_h: float | Sequence[float],
    start: int,
    hours: float,
    *,
    wraps: bool = False,
) -> OutageResult:
    """Simulate physical fuel service and timed full-tank deliveries."""
    burn = _burn_array(fuel_mw)
    tank = _positive(tank_mwh, "tank_mwh")
    delivery = _delivery_time(delivery_h)
    widths = _steps(step_h, len(burn))
    if wraps:
        _validate_wrapping_steps(widths)
    duration = float(hours)
    if not math.isfinite(duration) or duration < 0:
        raise ValueError("hours must be finite and non-negative")
    if (
        isinstance(start, bool)
        or int(start) != start
        or start < 0
        or start >= len(burn)
    ):
        raise ValueError("start must be a valid fuel_mw step index")
    available = float(widths[start:].sum())
    if not wraps and duration > available + 1e-9:
        raise ValueError("outage exceeds series; pass wraps=True for a repeating year")

    remaining = tank
    now = 0.0
    index = start
    interval_end = float(widths[index])
    served = 0.0
    due: float | None = None
    shortages: list[Shortage] = []
    deliveries: list[Delivery] = []

    def shortage_segment(at: float, length: float) -> None:
        if length <= 1e-12:
            return
        if shortages and abs(shortages[-1].start_h + shortages[-1].hours - at) <= 1e-9:
            previous = shortages.pop()
            shortages.append(Shortage(previous.start_h, previous.hours + length))
        else:
            shortages.append(Shortage(at, length))

    while now < duration - 1e-12:
        edge = min(duration, interval_end)
        rate = float(burn[index])
        if rate == 0:
            if due is not None and due <= edge + 1e-12:
                now = due
                remaining = tank
                deliveries.append(Delivery(now, tank))
                due = None
            else:
                now = edge
            if now >= interval_end - 1e-12 and now < duration - 1e-12:
                index = (index + 1) % len(burn)
                interval_end += float(widths[index])
            continue
        if due is None:
            due = now + delivery
        while now < edge - 1e-12:
            if due is not None and due <= now + 1e-12:
                remaining = tank
                deliveries.append(Delivery(now, tank))
                due = now + delivery
                continue
            until_step_end = edge - now
            until_delivery = math.inf if due is None else due - now
            until_empty = remaining / rate if remaining > 1e-12 else 0.0
            segment = min(until_step_end, until_delivery, until_empty)
            if segment <= 1e-12:
                # An empty tank waits for its outstanding delivery; all demand
                # in that interval is recorded as unserved.
                if remaining <= 1e-12 and due is not None:
                    missing = min(until_step_end, until_delivery)
                    shortage_segment(now, missing)
                    now += missing
                    continue
                break
            if remaining > 1e-12:
                remaining = max(0.0, remaining - rate * segment)
                served += segment
            else:
                shortage_segment(now, segment)
            now += segment
            if due is not None and now >= due - 1e-12:
                remaining = tank
                deliveries.append(Delivery(now, tank))
                due = now + delivery
        if now >= interval_end - 1e-12 and now < duration - 1e-12:
            index = (index + 1) % len(burn)
            interval_end += float(widths[index])
    return OutageResult(
        served,
        sum(item.hours for item in shortages),
        tuple(shortages),
        tuple(deliveries),
    )


def delivery(entered: float | None, has_grid: bool) -> tuple[float | None, str]:
    """Resolve entered delivery timing or the connected-grid 72 h default."""
    if entered is None:
        if has_grid:
            return 72.0, "assumed"
        return None, "not checked: fuel_delivery_h"
    value = _delivery_time(entered)
    return value, "entered"
