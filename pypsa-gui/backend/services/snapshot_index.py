"""
The (period, timestep) MultiIndex builder.

Its own module because BOTH `routers/network.py`'s snapshot routes and
`services/user_timeseries.py` build this index, so it belongs to neither and
sits below both — the same reasoning that gave `services/solver/vintage_store.py`
its own file in Phase 1. Extracted verbatim; `routers.network` re-exports it.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from pandas.tseries.frequencies import to_offset


def _infer_snapshot_freq(n) -> str | None:
    """
    The snapshot index's resolution, as a pandas offset alias ("h", "3h", "D").

    The Model Horizon page used to render its own form state here, which was
    seeded to "h" at mount and never read back from the network — so a
    3-hourly MultiIndex and a Daily flat index both reported "Hourly (h)".

    MultiIndex networks are measured over the FIRST period's slice only: the
    flattened timestep level contains a discontinuity at each period seam
    (period P's last hour → period P+1's first), which would read as irregular.

    `pd.infer_freq` is tried first because it names calendar frequencies ("D",
    "MS", "W") that a raw timedelta cannot. It returns None for a
    representative-week index — contiguous 168-hour blocks separated by gaps —
    whose resolution is nevertheless hourly, so fall back to the modal
    successive delta. Returns None when neither resolves; the UI renders that
    as "irregular" rather than guessing.
    """
    sns = n.snapshots
    try:
        if isinstance(sns, pd.MultiIndex):
            level0 = sns.get_level_values(0)
            if len(level0) == 0:
                return None
            first = level0[0]
            idx = pd.DatetimeIndex(sns[level0 == first].get_level_values(1))
        else:
            idx = pd.DatetimeIndex(sns)
    except (ValueError, TypeError):
        # `pd.DatetimeIndex(...)` raises (e.g. `DateParseError`, a `ValueError`
        # subclass) on a non-parseable object index. No current GUI path
        # produces one, but this helper runs unconditionally at the top of
        # `get_snapshots` — degrade to "irregular" rather than 500ing the
        # page's primary endpoint.
        return None
    if len(idx) < 2:
        return None
    try:
        inferred = pd.infer_freq(idx)
    except (ValueError, TypeError):
        inferred = None
    if inferred:
        return inferred
    calendar = _partial_first_alias(idx)
    if calendar:
        return calendar
    deltas = idx.to_series().diff().dropna()
    if deltas.empty:
        return None
    modal = deltas.mode()
    if modal.empty:
        return None
    hours = modal.iloc[0].total_seconds() / 3600.0
    if hours <= 0:
        return None
    if hours == 1.0:
        return "h"
    if float(hours).is_integer():
        return f"{int(hours)}h"
    # Sub-hourly modal steps (a 15-minute axis with gaps, where infer_freq
    # gives up): name them in minutes, so callers that gate on sub-hourly
    # resolution (sample-weeks) cannot mistake a gappy 15-min axis for
    # "irregular" (Edge Investment Case WP1.0 review).
    minutes = hours * 60.0
    if float(minutes).is_integer():
        return f"{int(minutes)}min"
    return None


def hours_per_step(freq) -> float | None:
    """
    Length of one snapshot step in HOURS for a fixed pandas frequency
    ("15min" → 0.25, "h" → 1.0, "3h" → 3.0, "D" → 24.0).

    Snapshot weightings are hours (Edge Investment Case spec decision 18):
    that is what makes Σ p × w an energy in MWh at any resolution. Calendar
    frequencies with no fixed length ("MS", "W-MON" …) return None, and the
    caller keeps PyPSA's default rather than inventing a length.
    """
    if freq is None:
        return None
    try:
        from pandas.tseries.offsets import Tick

        off = to_offset(freq)
    except (ValueError, TypeError):
        return None
    from pandas.tseries.offsets import Day

    # pandas 3 makes `Day` a calendar offset rather than a Tick; a model day is
    # still 24 hours (WP1.0 review).
    if isinstance(off, Day):
        return 24.0 * off.n if off.n > 0 else None
    if not isinstance(off, Tick):
        return None
    hours = off.nanos / 3_600_000_000_000
    return hours if hours > 0 else None


def _partial_first_alias(idx: pd.DatetimeIndex) -> str | None:
    """The calendar frequency of an axis whose first step starts inside a week
    or month (`snapshot_axis`): every later label is on the anchor, the first
    gap is shorter. `infer_freq` cannot name it, and the modal delta would call
    a monthly axis "744h"."""
    if len(idx) < 3:
        return None
    tail = idx[1:]
    months = tail.year * 12 + tail.month
    if (tail.is_month_start.all() and len(set(tail.time)) == 1
            and (months[1:] - months[:-1] == 1).all()
            and idx[1] - idx[0] < pd.Timedelta(days=31)):
        return "MS"
    week = pd.Timedelta(days=7)
    if idx[1] - idx[0] < week and ((tail[1:] - tail[:-1]) == week).all():
        return f"W-{tail[0].day_name()[:3].upper()}"
    return None


def snapshot_axis(start, end, freq) -> tuple[pd.DatetimeIndex, np.ndarray]:
    """The model time axis from `start` to `end` at `freq`, and the hours each
    step weighs.

    A fixed step (`hours_per_step`) weighs its length on `pd.date_range`'s
    labels. A calendar step (W, MS, …) has no fixed length, so each one weighs
    the real hours up to the next label, the last one its own length. The
    window is what is weighed: `end` names its last hour (a date alone, its
    last day), a `start` that is not on the calendar anchor opens a partial
    first step, and a last step is cut at the window's end.
    """
    labels = pd.date_range(start, end, freq=freq)
    fixed = hours_per_step(freq)
    if fixed is not None:
        return labels, np.full(len(labels), fixed)
    if to_offset(freq).n <= 0:  # no step forwards: the range is empty, and refused
        return labels[:0], np.zeros(0)
    first, last = pd.Timestamp(start), pd.Timestamp(end)
    stop = last + (pd.Timedelta(days=1) if len(str(end).strip()) <= 10
                   else pd.Timedelta(hours=1))
    if first >= stop:
        return labels[:0], np.zeros(0)
    # `date_range` drops the last label when the window starts later in the day
    # than it ends: take one step past the window and keep what starts inside it.
    labels = pd.date_range(start, stop + to_offset(freq), freq=freq)
    labels = labels[labels < stop]
    if len(labels) == 0 or labels[0] != first:
        labels = pd.DatetimeIndex([first]).append(labels)
    ends = labels[1:].append(pd.DatetimeIndex([min(labels[-1] + to_offset(freq), stop)]))
    return labels, np.asarray((ends - labels) / pd.Timedelta(hours=1), dtype=float)


#: From this step length on, an axis is read as calendar-coarse: a finer series
#: is averaged over each step, not sampled at its first hour. Just under a week,
#: and well above the daily axis, whose figures stay as they are.
COARSE_STEP = pd.Timedelta(days=6)


def is_coarse_axis(idx: pd.DatetimeIndex, hours) -> bool:
    """Whether these steps (one period's) are a week or longer each. The first
    gap is left out, because a window starting inside a week or month makes it
    short. An axis of one or two steps has no typical spacing to read, so its
    weights say."""
    if len(idx) > 2:
        return (idx[2:] - idx[1:-1]).to_series().median() >= COARSE_STEP
    if len(idx) == 2 and idx[1] - idx[0] >= COARSE_STEP:
        return True
    return len(idx) > 0 and float(max(hours)) * 3600 >= COARSE_STEP.total_seconds()


def objective_weights(n) -> pd.Series:
    """The objective weights, 1.0 (PyPSA's default) where a saved network holds
    no such column."""
    w = n.snapshot_weightings
    return w["objective"] if "objective" in w else pd.Series(1.0, index=w.index)


def period_blocks(n) -> list:
    """Each period's steps and their objective weights; one block on a flat axis."""
    sns, weights = n.snapshots, objective_weights(n)
    if not isinstance(sns, pd.MultiIndex):
        return [(sns, weights)]
    periods = sns.get_level_values(0)
    return [(sns.get_level_values(1)[periods == p], weights[periods == p])
            for p in periods.unique()]


def has_coarse_step(n) -> bool:
    """Whether any period's steps are a week or longer each."""
    return any(isinstance(idx, pd.DatetimeIndex) and is_coarse_axis(idx, w)
               for idx, w in period_blocks(n))


HOUR = np.timedelta64(1, "h")


def typical_step_hours(idx: pd.DatetimeIndex) -> float:
    """The usual spacing of one period's steps, in hours; 0 where there is none."""
    if len(idx) < 2:
        return 0.0
    return float(np.median(np.asarray((idx[1:] - idx[:-1]) / HOUR, dtype=float)))


def has_multi_hour_step(n) -> bool:
    """Whether any period's steps are usually longer than an hour, so a finer
    series has to be averaged onto them."""
    return any(isinstance(idx, pd.DatetimeIndex)
               and (typical_step_hours(idx) > 1.0 or is_coarse_axis(idx, w))
               for idx, w in period_blocks(n))


def has_miscounted_step(n) -> bool:
    """Whether an axis finer than weeks weighs other hours than it covers, as an
    upload or an import left it: every step 1 h on a spacing that is not an hour,
    or an hourly axis that kept the 3 h (or daily) weights of the axis before it
    on every third (24th) step."""
    for idx, weights in period_blocks(n):
        if not isinstance(idx, pd.DatetimeIndex) or is_coarse_axis(idx, weights):
            continue
        step = typical_step_hours(idx)
        w = pd.to_numeric(weights, errors="coerce").to_numpy(dtype=float)
        if step <= 0:
            continue
        if (w == 1.0).all():
            if step != 1.0:
                return True
        elif step == 1.0:
            kept = np.flatnonzero(w != 1.0)
            k = w[kept[0]]
            if (len(kept) > 1 and k > 1 and k == int(k) and (w[kept] == k).all()
                    and np.array_equal(kept, np.arange(len(kept)) * int(k))):
                return True
    return False


def has_unweighed_coarse_step(n) -> bool:
    """Whether a step of a week or longer still weighs one hour, in any period:
    an axis from before steps weighed their real hours (or an import without
    weights), which the app does not treat as a calendar axis to keep."""
    return any(isinstance(idx, pd.DatetimeIndex) and is_coarse_axis(idx, w)
               and _weighs_one_hour_for_more(idx, w.to_numpy(dtype=float))
               for idx, w in period_blocks(n))


def _weighs_one_hour_for_more(idx: pd.DatetimeIndex, w: np.ndarray) -> bool:
    """A step that weighs one hour and runs longer. A window may end one hour
    into its last step, so the last step alone counts only where all weigh 1."""
    gaps = np.asarray((idx[1:] - idx[:-1]) / np.timedelta64(1, "h"), dtype=float)
    return bool((w == 1.0).all() or ((w[:-1] == 1.0) & (gaps > 1.0)).any())


def _calendar_axis_end(n, freq: str | None) -> pd.Timestamp | None:
    """The last hour a weekly or monthly axis covers (the first period's, with
    several), which a window over it ends on: its last label opens a whole
    step. None for any other axis."""
    if not has_coarse_step(n):
        return None
    sns, weights = period_blocks(n)[0]
    if not isinstance(sns, pd.DatetimeIndex) or len(sns) == 0:
        return None
    hours = float(weights.iloc[-1])
    calendar = freq is not None and hours_per_step(freq) is None
    longest = ((sns[-1] + to_offset(freq) - sns[-1]).total_seconds() / 3600
               if calendar else 366 * 24)
    if has_unweighed_coarse_step(n) or not 0 < hours <= longest:
        if not calendar:
            return None
        hours = longest
    return sns[-1] + pd.Timedelta(hours=hours - 1)


def calendar_axis_end(n, freq: str | None) -> pd.Timestamp | None:
    """`_calendar_axis_end`; None for an axis at the end of what a timestamp can hold."""
    try:
        return _calendar_axis_end(n, freq)
    except (OverflowError, ValueError):
        return None


def _calendar_weights_default(n, freq: str | None) -> bool | None:
    """Whether a calendar axis (W, MS) still weighs each step's real hours in
    the objective; None for any other axis, whose default the page knows from
    the frequency alone."""
    if freq is None or hours_per_step(freq) is not None:
        return None
    for idx, w in period_blocks(n):
        hour = pd.Timedelta(hours=1)
        gaps = np.asarray((idx[1:] - idx[:-1]) / hour, dtype=float)
        own = (idx[-1] + to_offset(freq) - idx[-1]) / hour
        if not (np.allclose(w.to_numpy()[:-1], gaps) and 0 < w.iloc[-1] <= own):
            return False
    return True


def calendar_weights_default(n, freq: str | None) -> bool | None:
    """`_calendar_weights_default`; None for an axis at the end of what a timestamp can hold."""
    try:
        return _calendar_weights_default(n, freq)
    except (OverflowError, ValueError):
        return None


def index_step_hours(idx: pd.DatetimeIndex) -> np.ndarray:
    """The hours of each step of an axis taken from data (an uploaded series),
    where no window is named: up to the next label, the last one by the
    calendar step the labels show, else the typical spacing."""
    if len(idx) < 2:
        return np.ones(len(idx))
    alias = _partial_first_alias(idx)
    if alias is None and len(idx) > 2:
        alias = pd.infer_freq(idx)
    if alias is None and idx.is_month_start.all():
        alias = "MS"
    step = to_offset(alias) if alias else (idx[1:] - idx[:-1]).to_series().median()
    ends = idx[1:].append(pd.DatetimeIndex([idx[-1] + step]))
    return np.asarray((ends - idx) / pd.Timedelta(hours=1), dtype=float)


def is_sub_hourly(freq) -> bool:
    h = hours_per_step(freq)
    return h is not None and h < 1.0


def _build_period_multiindex(periods, blocks) -> pd.MultiIndex:
    """
    Build the `(period, timestep)` snapshot MultiIndex from parallel `periods`
    (year keys) + per-period `blocks` (each a DatetimeIndex of that period's
    operational timesteps). To replicate ONE operational range under every
    period, pass `[idx] * len(periods)`.

    ALWAYS sets `mi.name = "snapshot"`. PyPSA's `set_snapshots(MultiIndex)` only
    inherits the name on flat→multi transitions; on multi→multi REBUILDS the new
    MultiIndex's name=None wins and propagates to every `_t` table — xarray then
    emits dim `dim_0` and the next LP fails on `.sel(snapshot=sns)`. Centralising
    the builder makes that footgun impossible to forget.
    """
    period_level = np.concatenate([np.full(len(blk), p) for p, blk in zip(periods, blocks)])
    timestep_level = pd.DatetimeIndex(np.concatenate([blk.values for blk in blocks]))
    mi = pd.MultiIndex.from_arrays(
        [period_level, timestep_level], names=["period", "timestep"],
    )
    mi.name = "snapshot"
    return mi
