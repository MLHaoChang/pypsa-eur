"""
Pure screen for a cooling plant's uncooled interval during a supply transfer.

This is a rule over supplied times, not a thermal or electrical dynamics model.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


class CoolingGapError(ValueError):
    """An input to the cooling gap rule is invalid."""


@dataclass(frozen=True)
class Range:
    """Low, representative and high values with a human-readable evidence label."""

    low: float
    value: float
    high: float
    source: str

    def __post_init__(self):
        for field in ("low", "value", "high"):
            value = _nonnegative(getattr(self, field), f"range {field}")
            object.__setattr__(self, field, value)
        if self.low > self.value or self.value > self.high:
            raise CoolingGapError("range value must be between low and high")
        if not isinstance(self.source, str) or not self.source.strip():
            raise CoolingGapError("range source must not be empty")


@dataclass(frozen=True)
class CoolingPart:
    """One cooling load; restart_s is absent when its restart is unknown."""

    name: str
    mw: float
    backup_power_s: float
    restart_s: Range | None

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise CoolingGapError("part name must not be empty")
        object.__setattr__(self, "mw", _nonnegative(self.mw, f"{self.name}: MW"))
        object.__setattr__(
            self,
            "backup_power_s",
            _nonnegative(self.backup_power_s, f"{self.name}: backup power time"),
        )
        if self.restart_s is not None and not isinstance(self.restart_s, Range):
            raise CoolingGapError(f"{self.name}: restart must be a Range or None")


@dataclass(frozen=True)
class Gap:
    """Uncooled seconds, including bounds when restart evidence is a range."""

    seconds: float | None
    low_s: float | None
    high_s: float | None
    stopped_s: float
    returned_s: float | None
    reason: str


@dataclass(frozen=True)
class Check:
    """Hall hold-up decision against the longest part gap."""

    status: str
    gap_s: float | None
    too_long_s: float | None
    reason: str


def _nonnegative(value: float, field: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise CoolingGapError(f"{field} must be a finite number") from exc
    if not math.isfinite(number) or number < 0:
        raise CoolingGapError(f"{field} must be finite and 0 or more")
    return number


def _supply(value: float) -> float:
    return _nonnegative(value, "supply time")


def gap(part: CoolingPart, supply_s: float) -> Gap:
    """
    Return the cooling gap from UPS exhaustion to supply plus restart time.

    A UPS that lasts through supply leaves no gap. A part with no restart estimate
    has unknown gap unless its UPS bridges supply.
    """
    supply = _supply(supply_s)
    stopped = min(part.backup_power_s, supply)
    if part.backup_power_s >= supply:
        return Gap(
            0.0, 0.0, 0.0, stopped, supply, "backup power bridges until supply returns"
        )
    if part.restart_s is None:
        return Gap(None, None, None, stopped, None, "restart time not set")
    restart = part.restart_s
    return Gap(
        supply - part.backup_power_s + restart.value,
        supply - part.backup_power_s + restart.low,
        supply - part.backup_power_s + restart.high,
        stopped,
        supply + restart.value,
        "restart after supply returns",
    )


def check(
    parts: list[CoolingPart] | tuple[CoolingPart, ...],
    supply_s: float,
    stands: Range | None,
) -> Check:
    """Judge the longest cooling gap against hall hold-up, preserving uncertainty."""
    supply = _supply(supply_s)
    if stands is not None and not isinstance(stands, Range):
        raise CoolingGapError("stands must be a Range or None")
    gaps = [(part.name, gap(part, supply)) for part in parts]
    if not gaps:
        return Check("not decided", None, None, "no cooling loads entered")
    if all(item.seconds == 0.0 for _, item in gaps):
        return Check("met", 0.0, 0.0, "no cooling break")
    missing = sorted({name for name, item in gaps if item.seconds is None})
    if stands is not None and missing:
        minimum = max(
            item.low_s if item.low_s is not None else supply - item.stopped_s
            for _, item in gaps
        )
        if minimum > stands.high:
            return Check(
                "missed",
                minimum,
                minimum - stands.high,
                "the minimum cooling gap exceeds hall hold-up; missing restart time for "
                + ", ".join(missing),
            )
    if stands is None or missing:
        fields = []
        if stands is None:
            fields.append("stands time")
        if missing:
            fields.append("restart time for " + ", ".join(missing))
        return Check("not decided", None, None, "missing " + " and ".join(fields))
    representative = max((item.seconds for _, item in gaps), default=0.0)
    low = max((item.low_s for _, item in gaps), default=0.0)
    high = max((item.high_s for _, item in gaps), default=0.0)
    if high <= stands.low:
        return Check(
            "met", representative, 0.0, "all cooling gaps fit within hall hold-up"
        )
    if low > stands.high:
        return Check(
            "missed",
            representative,
            max(0.0, representative - stands.value),
            "longest cooling gap exceeds hall hold-up",
        )
    if low == high:
        reason = (
            "the range for how long the hall stands overlaps the longest cooling gap"
        )
    elif stands.low == stands.high:
        reason = "restart time range crosses hall hold-up"
    else:
        reason = "restart time and hall hold-up ranges overlap"
    return Check("not decided", representative, None, reason)


def return_steps(
    parts: list[CoolingPart] | tuple[CoolingPart, ...], supply_s: float
) -> list[tuple[float, float]]:
    """Load additions (second, MW) after IT when each stopped part returns."""
    supply = _supply(supply_s)
    steps = []
    for part in parts:
        if part.backup_power_s >= supply or part.restart_s is None:
            continue
        steps.append((supply + part.restart_s.value, part.mw))
    return sorted(steps)


def events(
    island_s: float, back_s: float, parts: list[CoolingPart] | tuple[CoolingPart, ...]
) -> list[dict]:
    """Describe island transfer and grid return as distinct events with their own gaps."""
    island, back = _supply(island_s), _supply(back_s)
    rows = []
    for name, supply in (("island", island), ("grid", back)):
        part_gaps = [gap(part, supply) for part in parts]
        known = [item.seconds for item in part_gaps if item.seconds is not None]
        gap_s = max(known) if known and len(known) == len(part_gaps) else None
        if not part_gaps:
            note = "no cooling loads entered"
        elif gap_s is None:
            note = f"cooling gap is not known on {name} supply"
        else:
            note = "no cooling break" if gap_s == 0 else f"cooling gap on {name} supply"
        rows.append(
            {
                "event": name,
                "supply_s": supply,
                "gap_s": gap_s,
                "gaps": part_gaps,
                "note": note,
            }
        )
    return rows
