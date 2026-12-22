# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""What the hours of a model stand for (integrated design, issue 32).

``read`` compares the weeks of every input series and says whether the model
covers a year, or a part of one that is scaled up or copied. It finds this in
the numbers: no flag, and no template name.

The limits on the number of different weeks are GK A2's (22 December 2026):
weather and market prices differ in nearly every week of a real year; a load
may follow a table by month and day type. A real load that is the same every
week is refused too, and the text says what helps.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from services.adequacy.activity import period_blocks
from services.adequacy.mc import step_clock
from services.commercial.lp_bindings import EXPORT_PRICE_ATTR, IMPORT_PRICE_ATTR

HOURS_A_YEAR = 8760
WEEK_H = 168

WEATHER, PRICE, LOAD, LIMIT = "weather", "price", "load", "limit"

#: How many of a year's 52 weeks must differ, by kind of series.
DIFFERENT_WEEKS = {WEATHER: 50, PRICE: 50, LOAD: 12}

CONSTANT, SCHEDULE, REPEATED, ONE_SHAPE, VARIES = (
    "constant", "schedule", "repeated", "one weekly shape", "varies")

#: Two weeks are equal when no hour differs by more than this share of the series' peak.
SAME = 1e-3
#: Two weekly shapes are equal within this share of the week's mean (for a note only).
SAME_SHAPE = 0.02
#: A copy of any length: this share of the hours that carry information is repeated exactly.
COPIED = 0.99
_EXACT = 1e-9

_PRICES = {"marginal_cost", "marginal_cost_quadratic", "spill_cost", "marginal_cost_storage",
           "stand_by_cost", IMPORT_PRICE_ATTR, EXPORT_PRICE_ATTR}
#: A limit on a cable or an energy store is set by a contract or an operator; one on a line or a transformer follows
#: the weather (dynamic rating), and so does what a generator can give.
_LIMITED = {"Link", "Store", "StorageUnit"}


@dataclass(frozen=True)
class Series:
    """What one input series does over the hours of the model: its worst finding over the periods."""

    name: str
    kind: str
    finding: str
    different_weeks: int | None = None


@dataclass(frozen=True)
class YearBasis:
    """``hours``: the fewest hours one period models. ``dated``: what has a date in the year, so that a part of the year
    cannot stand for it."""

    hours: int
    scaled_to_year: bool
    series: tuple[Series, ...]
    dated: tuple[str, ...] = ()

    def _with(self, *findings: str) -> tuple[str, ...]:
        return tuple(s.name for s in self.series if s.finding in findings)

    @property
    def repeated(self) -> tuple[str, ...]:
        """The series that are copies. On a part of the year ``scaled_to_year`` says it for all of them."""
        return self._with(REPEATED)

    @property
    def schedules(self) -> tuple[str, ...]:
        """What repeats by contract: a delivery every so many hours, or the hourly limit of a cable or a store on a year.
        On a part of the year only a delivery counts, since a limit there may have a season."""
        return self._with(SCHEDULE)

    @property
    def one_shape(self) -> tuple[str, ...]:
        return self._with(ONE_SHAPE)

    @property
    def same_all_year(self) -> bool:
        """Nothing in the model changes over the year, but by a schedule that repeats."""
        return not self.dated and all(s.finding in (CONSTANT, SCHEDULE) for s in self.series)

    @property
    def reason(self) -> str:
        if self.same_all_year:
            named = f", except the fixed schedules: {'; '.join(self.schedules)}" if self.schedules else ""
            return f"No input changes over the year{named}."
        if self.repeated:
            return (f"These series repeat the same weeks: {'; '.join(self.repeated)}. "
                    "Load a full year for each of them.")
        if self.scaled_to_year:
            changing = [s.name for s in self.series if s.finding not in (CONSTANT, SCHEDULE)] + list(self.dated)
            return (f"The model covers {self.hours:,} hours and stands for the whole year, but these change over the "
                    f"year: {'; '.join(changing)}. Run the full year.")
        return f"The model covers {self.hours:,} hours."

    def time_basis(self):
        """The record an integrated result keeps."""
        from services.integrated_design.contracts import TimeBasis

        same = self.same_all_year
        return TimeBasis(hours=self.hours, scaled_to_year=self.scaled_to_year, repeated_series=self.repeated,
                         same_all_year=same, reason=self.reason if same else None)


def read(n, *, commercial: Mapping[str, Any] | None = None, maintenance_windows: int = 0) -> YearBasis:
    """What the hours of ``n`` stand for. ``commercial``: the solver configuration's commercial block, for a tariff with
    seasons. ``maintenance_windows``: how many the project stores."""
    blocks = period_blocks(n.snapshots)
    stores_w = n.snapshot_weightings["stores"].to_numpy(float)
    step_h, _ = step_clock(n.snapshots, stores_w, blocks)
    step = np.ones(len(n.snapshots)) if step_h is None else np.asarray(step_h, float)
    # Which step each full hour of a period falls in.
    hours = []
    for _label, a, b in blocks:
        ends = np.cumsum(step[a:b])
        at = np.searchsorted(ends, np.arange(int(round(ends[-1]))) + 1e-9, side="right")
        hours.append(a + np.minimum(at, b - a - 1))
    modelled = min(len(h) for h in hours)
    weights = n.snapshot_weightings[["objective", "generators"]].to_numpy(float)
    scaled = modelled < HOURS_A_YEAR or not np.allclose(weights, step[:, None], rtol=1e-6)

    series = []
    for name, kind, values, interval in _inputs(n):
        found = [_finding(values[at], kind, interval) for at in hours]
        series.append(Series(name, kind, *max(found, key=lambda f: _WORSE.index(f[0]))))
    return YearBasis(modelled, scaled, tuple(series), _dated(commercial, maintenance_windows))


_WORSE = (CONSTANT, SCHEDULE, VARIES, ONE_SHAPE, REPEATED)


def _inputs(n):
    """``(name, kind, values, delivery interval in hours)`` of every input series of ``n``."""
    intervals = {}
    if "delivery_interval_h" in n.stores:
        given = n.stores[n.stores["delivery_interval_h"].fillna(0) > 0]
        intervals = dict(zip(given["bus"], given["delivery_interval_h"].astype(float)))
    for c in n.components:
        for attr, frame in c.dynamic.items():
            custom = attr in (IMPORT_PRICE_ATTR, EXPORT_PRICE_ATTR)
            if frame.empty or not (custom or attr in c.defaults.index
                                   and str(c.defaults.at[attr, "status"]).startswith("Input")):
                continue
            for asset in frame.columns:
                if asset not in c.static.index:
                    continue
                bus = c.static.at[asset, "bus"] if "bus" in c.static else None
                yield f"{c.name} {asset}, {attr}", _kind(c.name, attr), frame[asset].to_numpy(float), intervals.get(bus)


def _kind(component: str, attr: str) -> str:
    if attr in _PRICES:
        return PRICE
    if component == "Load" or attr.endswith("_set"):
        return LOAD
    if component in _LIMITED and attr.endswith("_pu"):
        return LIMIT
    return WEATHER


def _finding(x: np.ndarray, kind: str, interval: float | None) -> tuple[str, int | None]:
    peak = float(np.nanmax(np.abs(x)))
    if not peak or np.ptp(x) <= SAME * peak:
        return CONSTANT, None
    # A part of the year holds the schedule only in whole deliveries.
    whole = len(x) >= HOURS_A_YEAR or not interval or len(x) % interval == 0
    if interval and whole and interval < len(x) and np.abs(x[int(interval):] - x[:-int(interval)]).max() <= _EXACT * peak:
        return SCHEDULE, None
    if len(x) < HOURS_A_YEAR:
        return VARIES, None
    if kind == LIMIT:
        return (SCHEDULE if _copied(x, peak) else VARIES), None
    weeks = x[: len(x) // WEEK_H * WEEK_H].reshape(-1, WEEK_H)
    weeks = weeks[np.abs(weeks).max(axis=1) > SAME * peak]  # a week at zero is no copy
    different = _count(weeks, SAME * peak)
    # A real year may hold a few equal weeks, and a season with weeks at zero has fewer to compare.
    if different < min(DIFFERENT_WEEKS[kind], max(len(weeks) - 2, 2)) or _copied(x, peak):
        return REPEATED, different
    if kind == LOAD:
        shapes = weeks / weeks.mean(axis=1, keepdims=True) if (weeks.mean(axis=1) > 0).all() else weeks
        # The weekday of a fixed shape moves once where 29 February was left out: two shapes.
        if _count(shapes, SAME_SHAPE) <= 2:
            return ONE_SHAPE, different
    return VARIES, different


def _count(weeks: np.ndarray, tolerance: float) -> int:
    kept: list[np.ndarray] = []
    for week in weeks:
        if not any(np.abs(week - k).max() <= tolerance for k in kept):
            kept.append(week)
    return len(kept)


def _copied(x: np.ndarray, peak: float) -> bool:
    """Whether the series is a shorter run of hours in copies, of any length from a day to half the series. Only hours
    that carry information count: not those at the series' most common value, such as the nights of solar power."""
    values, counts = np.unique(x, return_counts=True)
    informs = x != values[counts.argmax()]
    probe = np.linspace(0, len(x) // 2 - 1, 200).astype(int)
    for shift in range(24, len(x) // 2 + 1):
        tell = informs[probe + shift] | informs[probe]
        if np.count_nonzero(np.abs(x[probe + shift] - x[probe])[tell] <= _EXACT * peak) < 0.9 * np.count_nonzero(tell):
            continue  # far from a copy on 200 hours: no need to compare them all
        either = informs[shift:] | informs[:-shift]
        total = np.count_nonzero(either)
        if total and np.count_nonzero(np.abs(x[shift:] - x[:-shift])[either] <= _EXACT * peak) >= COPIED * total:
            return True
    return False


def _dated(commercial: Mapping[str, Any] | None, maintenance_windows: int) -> tuple[str, ...]:
    out = []
    items = ((commercial or {}).get("import_tariff") or {}).get("items") or []
    seasonal = sorted({str(i.get("id")) for i in items if any(p.get("months") for p in i.get("periods") or [])})
    if seasonal:
        out.append(f"tariff items with seasons ({', '.join(seasonal)})")
    if maintenance_windows:
        out.append(f"maintenance windows ({maintenance_windows})")
    return tuple(out)
