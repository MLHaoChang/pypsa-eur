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

Not read, since it is not on the network: the reference price of a contract.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from services.adequacy.activity import period_blocks
from services.adequacy.mc import step_clock
from services.carrier_kind import electric_buses
from services.attribute_catalog import input_attributes
from services.commercial.lp_bindings import (
    EXPORT_PRICE_ATTR,
    IMPORT_PRICE_ATTR,
    PPA_PRICE_ATTR,
)
from services.integrated_design.contracts import HOURS_A_YEAR, TimeBasis
from services.results.carrier_kpis import _is_renewable_carrier

WEEK_H = 168

#: LIMIT: an availability or an output of a unit whose carrier does not say that it follows the weather.
WEATHER, PRICE, LOAD, LIMIT = "weather", "price", "load", "limit"

#: How many of a year's 52 weeks must differ, by kind of series.
DIFFERENT_WEEKS = {WEATHER: 50, PRICE: 50, LOAD: 12, LIMIT: 50}
#: From this many days that move, half of them must differ, but for a load: typical days in any order are no year.
DAYS = 52

CONSTANT, SCHEDULE, REPEATED, ONE_SHAPE, VARIES = (
    "constant",
    "schedule",
    "repeated",
    "one shape",
    "varies",
)
_FROM_BEST = (CONSTANT, SCHEDULE, VARIES, ONE_SHAPE, REPEATED)

#: Two hours are equal when they differ by at most this share of the series' peak.
SAME = 1e-3
#: Two weekly shapes are equal within this share of the week's mean, or a tenth of its spread where that is less: a week
#: that hardly moves has no shape to repeat.
SAME_SHAPE = 0.02
#: A run of hours in copies: this share of the hours that carry information comes back. A changed week hides nothing.
COPIED = 0.9
#: A rate, a limit or a planned outage moves between a few levels and holds each. So can weather in coarse steps: what
#: is known to be weather is never a schedule.
LEVELS, HELD_H = 12, 4
#: A time-of-use rate that changes with the month has many levels in a year, and only these in a week.
WEEK_LEVELS = range(2, 5)

_CUSTOM_PRICES = (IMPORT_PRICE_ATTR, EXPORT_PRICE_ATTR, PPA_PRICE_ATTR)


@dataclass(frozen=True)
class Series:
    """What one input series does over the hours of the model: its worst finding over the periods."""

    name: str
    kind: str
    finding: str
    different_weeks: int | None = None
    #: What was found, for a series in copies.
    how: str = ""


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
        """What repeats by contract or plan: deliveries, and on a year also rates, limits and planned outages. On a part
        of the year only a delivery counts, since the others may have a season."""
        return self._with(SCHEDULE)

    @property
    def one_shape(self) -> tuple[str, ...]:
        """Loads with one weekly shape whose level changes: enough for the word, with a note."""
        return self._with(ONE_SHAPE)

    @property
    def same_all_year(self) -> bool:
        """Nothing in the model changes over the year, but by a schedule that repeats."""
        return not self.dated and all(
            s.finding in (CONSTANT, SCHEDULE) for s in self.series
        )

    @property
    def reason(self) -> str:
        if self.same_all_year:
            return "No input changes over the year" + (
                ", except by fixed schedules." if self.schedules else "."
            )
        if self.repeated:
            named = "; ".join(
                f"{s.name} ({s.how})" for s in self.series if s.finding == REPEATED
            )
            return (
                f"These series do not hold a full year, but shorter runs in copies: {named}. "
                "Load a full year for each of them."
            )
        if self.scaled_to_year:
            changing = [
                s.name for s in self.series if s.finding not in (CONSTANT, SCHEDULE)
            ] + list(self.dated)
            return (
                f"The model covers {self.hours:,} hours and stands for the whole year, but these change over the "
                f"year: {'; '.join(changing)}. Run the full year."
            )
        return f"The model covers {self.hours:,} hours."

    @property
    def notes(self) -> tuple[str, ...]:
        """What stands beside a result that may have the word."""
        out = []
        if self.schedules:
            out.append(
                f"These follow a fixed schedule, which repeats: {'; '.join(self.schedules)}."
            )
        if self.one_shape:
            out.append(
                f"These loads have the same weekly shape all year; only their level changes: "
                f"{'; '.join(self.one_shape)}."
            )
        return tuple(out)

    def time_basis(self) -> TimeBasis:
        """The record an integrated result keeps."""
        same = self.same_all_year
        return TimeBasis(
            hours=self.hours,
            scaled_to_year=self.scaled_to_year,
            repeated_series=self.repeated,
            same_all_year=same,
            reason=self.reason if same else None,
        )


def read(
    n, *, commercial: Mapping[str, Any] | None, maintenance_windows: int
) -> YearBasis:
    """What the hours of ``n`` stand for. ``commercial``: the solver configuration's commercial block, or None for a
    project without one; ``maintenance_windows``: how many the project stores. Both without a default: a caller that did
    not look must not read as a project that has none.

    A wholesale price is on the network once the commercial configuration was applied to it, as a solve does; ``read``
    refuses a network without it."""
    hours, scaled = steps(n, commercial)
    series = []
    for name, kind, values, interval in _inputs(n):
        found = [_finding(values[at], kind, interval) for at in hours]
        series.append(
            Series(name, kind, *max(found, key=lambda f: _FROM_BEST.index(f[0])))
        )
    return YearBasis(
        min(len(h) for h in hours),
        scaled,
        tuple(series),
        _dated(n, commercial, maintenance_windows),
    )


def steps(n, commercial: Mapping[str, Any] | None) -> tuple[list[np.ndarray], bool]:
    """Which step each full hour of each period falls in, and whether the weights scale the steps to a year. Everything
    that ``read`` refuses, without its look at every series."""
    _refuse_missing_prices(n, commercial or {})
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
    scaled = modelled < HOURS_A_YEAR or not np.allclose(
        weights, step[:, None], rtol=1e-6
    )
    return hours, scaled


def _inputs(n):
    """``(name, kind, values, delivery interval in hours)`` of every input series of ``n``."""
    intervals = {}
    if "delivery_interval_h" in n.stores:
        given = n.stores[n.stores["delivery_interval_h"].fillna(0) > 0]
        intervals = dict(zip(given["bus"], given["delivery_interval_h"].astype(float)))
    for c in n.components:
        inputs = input_attributes(n, c.name).union(_CUSTOM_PRICES)
        for attr, frame in c.dynamic.items():
            if attr not in inputs:
                continue
            for asset in frame.columns.intersection(c.static.index):
                values = frame[asset].to_numpy(float)
                if np.isnan(values).all():
                    continue  # not given
                # What a store ships: the load on its bus, and the slack that stands for a missed shipment.
                role = (
                    c.static["process_role"].get(asset)
                    if "process_role" in c.static
                    else None
                )
                ships = c.name == "Load" or role == "shortfall"
                interval = intervals.get(c.static.at[asset, "bus"]) if ships else None
                yield (
                    f"{c.name} {asset}, {attr}",
                    _kind(n, c, asset, attr),
                    np.nan_to_num(values),
                    interval,
                )


def _kind(n, c, asset: str, attr: str) -> str:
    if attr in _CUSTOM_PRICES or "cost" in attr:
        return PRICE
    if attr.endswith("_set") and _consumes(n, c, asset):
        return LOAD
    carrier = str(c.static["carrier"].get(asset) or "") if "carrier" in c.static else ""
    if attr == "inflow" or attr.startswith("efficiency"):
        return WEATHER
    if _is_renewable_carrier(carrier):
        # A plant that burns or taps its source runs when it is told to.
        if not any(w in carrier.lower() for w in ("bio", "geothermal")):
            return WEATHER
    return LIMIT


def _consumes(n, c, asset: str) -> bool:
    """A Load, or a Link that takes power out of the electrical network."""
    if c.name != "Link":
        return c.name == "Load"
    ends = [str(c.static.at[asset, end]) for end in ("bus0", "bus1")]
    electric = electric_buses(n)
    return [end for end in ends if end in electric] == ends[:1]


def _refuse_missing_prices(n, commercial: Mapping[str, Any]) -> None:
    for ref, attr in (
        ("import_price_ref", IMPORT_PRICE_ATTR),
        ("export_price_ref", EXPORT_PRICE_ATTR),
    ):
        frame = n.links_t.get(attr)
        if commercial.get(ref) and (
            frame is None or frame.empty or frame.isna().any(axis=None)
        ):
            raise ValueError(
                f"{ref} names a price series that is not on the network. Read the network after its solve."
            )


def _finding(
    x: np.ndarray, kind: str, interval: float | None
) -> tuple[str, int | None, str]:
    peak = float(np.abs(x).max())
    if np.ptp(x) <= SAME * peak:
        return CONSTANT, None, ""
    year = len(x) >= HOURS_A_YEAR
    if (
        interval
        and _delivers(x, int(interval), peak)
        and (year or len(x) % interval == 0)
    ):
        return SCHEDULE, None, ""
    if not year:
        return VARIES, None, ""
    if (
        kind in (PRICE, LIMIT)
        and (len(np.unique(x)) <= LEVELS or _week_levels(x) in WEEK_LEVELS)
        and np.count_nonzero(np.diff(x)) <= len(x) / HELD_H
    ):
        return SCHEDULE, None, ""
    # A week at zero, or at any one value, says nothing about copies.
    weeks = _moving(x, WEEK_H, SAME * peak)
    different = _count(weeks, SAME * peak)
    # A real year may hold a few equal weeks, and a season with weeks at zero has fewer to compare.
    least = min(DIFFERENT_WEEKS[kind], max(len(weeks) - 2, min(len(weeks), 2)))
    if different < least:
        return REPEATED, different, f"{different} different weeks"
    if kind != LOAD:
        days = _moving(x, 24, SAME * peak)
        # By the day's own spread: days of a series that moves little are close to each other without being copies.
        alike = SAME * float(np.median(np.ptp(days, axis=1))) if len(days) else 0.0
        if len(days) >= DAYS and (k := _count(days, alike)) < len(days) / 2:
            return REPEATED, different, f"{k} different days"
    if _copied(x, peak):
        return REPEATED, different, "one run of hours, over and over"
    means = weeks.mean(axis=1, keepdims=True)
    if len(weeks) > 2 and (means > 0).all():
        shapes = weeks / means
        spread = float(np.median(np.ptp(shapes, axis=1)))
        # The weekday of a fixed shape moves once where 29 February was left out: two shapes.
        if _count(shapes, min(SAME_SHAPE, spread / 10)) <= 2:
            # A load may keep its shape; weather and a market do not, so one week was scaled over the year.
            return (
                ONE_SHAPE if kind == LOAD else REPEATED,
                different,
                "one week, scaled",
            )
    return VARIES, different, ""


def _week_levels(x: np.ndarray) -> int:
    """How many values ``x`` takes in a typical week."""
    weeks = x[: len(x) // WEEK_H * WEEK_H].reshape(-1, WEEK_H)
    return int(np.median([len(np.unique(w)) for w in weeks]))


def _moving(x: np.ndarray, hours: int, tolerance: float) -> np.ndarray:
    """The runs of ``hours`` in which ``x`` moves."""
    runs = x[: len(x) // hours * hours].reshape(-1, hours)
    return runs[np.ptp(runs, axis=1) > tolerance]


def _delivers(x: np.ndarray, interval: int, peak: float) -> bool:
    """Whether ``x`` is at zero for at least half of the time and comes back every ``interval`` hours."""
    return (
        interval < len(x)
        and np.count_nonzero(x) <= len(x) / 2
        and np.abs(x[interval:] - x[:-interval]).max() <= SAME * peak
    )


def _count(weeks: np.ndarray, tolerance: float) -> int:
    kept: list[np.ndarray] = []
    for week in weeks:
        if not any(np.abs(week - k).max() <= tolerance for k in kept):
            kept.append(week)
    return len(kept)


def _copied(x: np.ndarray, peak: float) -> bool:
    """Whether the series is a run of hours in copies that is no whole number of weeks, so that counting weeks does not
    find it. Only hours that carry information count: not those at the series' most common value, such as the nights of
    solar power. A run shorter than a week shows at a multiple of its length."""
    values, counts = np.unique(x, return_counts=True)
    informs = x != values[counts.argmax()]
    probe = np.linspace(0, len(x) // 2 - 1, 200).astype(int)
    for shift in range(WEEK_H + 1, len(x) // 2 + 1):
        if shift % WEEK_H == 0:
            continue
        tell = informs[probe + shift] | informs[probe]
        if np.count_nonzero(
            np.abs(x[probe + shift] - x[probe])[tell] <= SAME * peak
        ) < 0.7 * np.count_nonzero(tell):
            continue  # far from a copy on 200 hours: no need to compare them all
        either = informs[shift:] | informs[:-shift]
        same = np.abs(x[shift:] - x[:-shift])[either] <= SAME * peak
        if np.count_nonzero(same) >= COPIED * len(same):
            return True
    return False


def _dated(
    n, commercial: Mapping[str, Any] | None, maintenance_windows: int
) -> tuple[str, ...]:
    out = []
    commercial = commercial or {}
    items = (commercial.get("import_tariff") or {}).get("items") or []
    seasonal = sorted(
        {
            str(i.get("id"))
            for i in items
            if (i.get("ratchet") or {}).get("months")
            or any(p.get("months") for p in i.get("periods") or [])
        }
    )
    if seasonal:
        out.append(f"tariff items with seasons ({', '.join(seasonal)})")
    connection = commercial.get("connection") or {}
    if connection.get("envelope"):
        out.append("the hourly limit of the grid connection")
    first = pd.DatetimeIndex(n.snapshots.get_level_values(-1))[0]
    if connection.get("available_from") and pd.Timestamp(
        connection["available_from"]
    ) > pd.Timestamp(first.year, 1, 1):
        out.append("the start date of the grid connection")
    if maintenance_windows:
        out.append(f"maintenance windows ({maintenance_windows})")
    return tuple(out)
