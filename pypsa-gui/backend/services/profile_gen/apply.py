"""Apply a generated profile to a network component.

Originally the renewable path (generator p_max_pu); since the time-series
generators ticket 01 the target is any ``(component_type, attribute)`` in
`TARGETS`, and the meta's family (`families.py`) decides which targets it may
write. The alignment and write contract below hold for every target.

Spec: docs/superpowers/specs/2026-10-17-renewable-profile-generator-spec.md §4
Plan: docs/superpowers/plans/2026-10-17-renewable-profile-generator.md Task 5

`assign_profile` is the ONE write path from the profile generator into the
model. It implements spec §4's alignment table exactly — never silent
reindexing:

  * target snapshots span the weather year, hourly → align by timestamp
    (the same-year case of month-day-hour mapping);
  * leap weather year onto a non-leap target → drop Feb 29, meta
    ``leap_day: dropped``;
  * non-leap weather year onto a leap target → typed refusal (fabricating
    24 h is worse than refusing);
  * an hourly snapshot window (a representative week, several sampled
    weeks, a month) → the weather year sliced to it by month-day-hour, the
    window recorded as ``window: {first, last, hours, runs}``; an hour the
    source does not have (Feb 29, a DST-gap hour) is refused, never filled;
  * a constant whole-hour step k > 1 (3-hourly, …) → each snapshot takes the
    MEAN of the hourly weather series over its own k hours, aligned by the
    rules above (renewable and load families only; weightings play no part);
    meta ``step_hours``. The step is constant inside each run of a sampled
    window (two 3-hourly weeks), the gap between runs at least one step.
    Refused by name: a step that is not whole hours
    (``step_not_whole_hours``), a run whose own step differs from the others (``step_irregular``),
    a step over the skipped spring hour of a local clock
    (``step_over_dst_gap``), another family or several investment periods
    (``step_aggregation_unsupported``);
  * sub-hourly / off-the-hour snapshots, or a window that repeats a
    calendar hour → typed refusal naming the supported shapes;
  * MultiIndex (multi-investment-period) snapshots → tile the weather year
    into EVERY period by month-day-hour, leap rules applied per period
    (owner ruling D7=B); meta ``tiled: true`` + the weather year.

Write contract: store entry ``(component_type, attribute, name)`` + provenance
meta (the `_user_ts_meta` channel), `_t` reapply, changelog, dispatch
invalidation via `services/dispatch_status.clear_dispatch` — a profile change
invalidates solved results exactly like a topology edit does. Overwrite
semantics: regenerating overwrites the same key, changelog-stamped. Undo is
the caller's job (push a snapshot BEFORE calling); the restored payload then
brings back the prior state, including a network-native profile that had no
user entry (see tests/test_profile_gen_apply.py).
"""
from __future__ import annotations

import datetime as _dt
from types import SimpleNamespace
from dataclasses import dataclass
from typing import Any, Literal
from collections.abc import Mapping

import numpy as np
import pandas as pd

from services import change_log_service, growth_placeholders
from services.dispatch_status import clear_dispatch
from services.profile_gen.engine import ProfileGenError
from services.profile_gen.families import family_of, get_family
from services.pypsa_service import PyPSAService
from services.user_timeseries import (
    NETWORK_NATIVE,
    _reapply_user_ts_to_network,
    _user_ts_lock,
    carried_series,
)

# ---------------------------------------------------------------------------
# Typed errors — the router maps ProfileApplyError to a 422 with the message.
# ---------------------------------------------------------------------------


class ProfileApplyError(ProfileGenError):
    """Base class for typed refusals at the apply boundary."""


class ComponentNotFoundError(ProfileApplyError):
    """The named component does not exist on the network."""


class CarrierMismatchError(ProfileApplyError):
    """The asset's carrier is not wind/solar, or the artifact's technology
    disagrees with it (spec §4: refuse at generate AND at apply)."""


class UnsupportedSnapshotsError(ProfileApplyError):
    """The network's snapshots are not a shape a generated profile can be
    aligned to (spec §4: partial-year, sub-hourly, segmented)."""


class StepNotWholeHoursError(UnsupportedSnapshotsError):
    """Regular snapshot steps that are not a whole number of hours."""


class StepIrregularError(UnsupportedSnapshotsError):
    """Multi-hour snapshots whose steps are not one constant length."""


class StepOverDstGapError(UnsupportedSnapshotsError):
    """A multi-hour step that covers the skipped spring hour of a local clock."""


class StepAggregationUnsupportedError(UnsupportedSnapshotsError):
    """A family whose multi-hour step mean is not defined (a floor, a bound)."""


class LeapYearMismatchError(ProfileApplyError):
    """The target calendar needs a Feb 29 the weather year does not have."""


class CurrentSeriesError(ProfileApplyError):
    """No current series to refine, or one that cannot be a source."""


class CurrentChangedError(ProfileApplyError):
    """The current series an artifact was made from has changed since."""


class WindowSourceGapError(ProfileApplyError):
    """A series made from a window's current series meets hours outside
    that window."""


#: A source year padded with NaN outside the window it was read from
#: (`current.series_from_current`): its energy is the window's mean annualised.
WINDOW_MEAN_BASIS = "window_mean"


class InvalidTimeBasisError(ProfileApplyError):
    """The declared snapshot time basis is not "UTC" or an IANA zone."""


class UnknownFamilyError(ProfileApplyError):
    """The meta names a profile family nobody registered."""


class DcLoadOwnedError(ProfileApplyError):
    """The project's `dc_load` spec owns the data-centre load (#421)."""


class UnsupportedTargetError(ProfileApplyError):
    """The (component_type, attribute) pair is not in `TARGETS`."""


class FamilyTargetMismatchError(CarrierMismatchError):
    """The profile's family may not write this target (a renewable capacity
    factor onto a load, a load shape onto a generator bound). A subclass of
    CarrierMismatchError: the renewable refusal it generalises."""


class ProfileBoundConflictError(ProfileApplyError):
    """The new bound crosses the component's other bound (p_min_pu above
    p_max_pu at some snapshot), which makes the LP infeasible."""


class InvalidSeriesUnitError(ProfileApplyError):
    """The meta's unit does not fit the target, or the series does not match
    the normalisation its unit states."""


# The mapping basis when the snapshots' clock is not stated (see
# `resolve_time_basis`): the UTC weather hours map straight on.
DEFAULT_TIME_BASIS = "UTC"

TIME_BASIS_ASSUMED_WARNING = (
    "time_basis_assumed_utc: the profile is in UTC and was applied unshifted; "
    "if this project's snapshots are local time, set the time zone (a shift "
    "of the site's UTC offset, e.g. +1/+2 h in Central Europe)"
)


def commercial_config(ctx) -> dict[str, Any]:
    """The project's commercial configuration (point-of-connection links,
    timezone) as a plain dict, whether stored as a dict or a model; {} when
    unset."""
    state = getattr(ctx, "solver_state", None) or {}
    return config_commercial(state.get("solver_config") if isinstance(state, Mapping) else None)


def config_commercial(cfg) -> dict[str, Any]:
    """A solver config's commercial block as a plain dict, whether stored as a dict or a model; {} when unset."""
    commercial = getattr(cfg, "commercial", None)
    if commercial is None:
        return {}
    if isinstance(commercial, Mapping):
        return dict(commercial)
    dump = getattr(commercial, "model_dump", None)
    return dict(dump()) if callable(dump) else dict(vars(commercial))


def commercial_timezone(ctx) -> str | None:
    """The project's commercial timezone: what its naive snapshots' clock is
    (`resolve_time_basis`)."""
    tz = commercial_config(ctx).get("timezone")
    return str(tz) if tz else None


_commercial_timezone = commercial_timezone


def current_digest(series: pd.Series) -> str:
    """A fingerprint of a stored series (index and values), so an artifact
    made from it can tell when it has changed since — an upload carries no
    ``applied_at``."""
    import hashlib

    raw = pd.util.hash_pandas_object(series, index=True).to_numpy().tobytes()
    return hashlib.sha256(raw).hexdigest()[:16]


def time_basis_for(ctx, meta: Mapping[str, Any],
                   stated: str | None) -> tuple[str, str, list[str]]:
    """`resolve_time_basis` for this artifact. A series made from the
    current one (``source_clock: snapshot``) is already on the snapshot
    clock, converted at its first apply: it maps by identity and keeps the
    basis recorded then, never converted a second time."""
    if meta.get("source_clock") == "snapshot":
        if stated not in (None, "UTC"):
            raise InvalidTimeBasisError(
                f"this series was made from the current one and is already on "
                f"the snapshot clock; apply it without a time basis, not {stated!r}")
        return "UTC", str(meta.get("time_basis") or "the snapshot clock"), []
    return resolve_time_basis(_profile_zone(ctx, meta, stated), commercial_timezone(ctx))


def resolve_time_basis(stated: str | None,
                       commercial_timezone: str | None,
                       ) -> tuple[str, str, list[str]]:
    """(mapping basis, recorded basis, warnings) — the rule
    `commercial/lp_bindings.py` reads snapshots by (gatekeeper review
    2026-10-19):

    - stated: map in that basis ("UTC" or an IANA zone's wall clock);
    - not stated, `commercial.timezone` set: the snapshots are UTC;
    - not stated, no timezone: the snapshots are the site clock, of unknown
      offset — map unshifted so a one-click default still works, record the
      assumption, and warn.
    """
    if stated:
        basis = _check_time_basis(stated)
        return basis, basis, []
    if commercial_timezone:
        return "UTC", "UTC", []
    return ("UTC", "UTC (assumed; site clock unknown)",
            [TIME_BASIS_ASSUMED_WARNING])


_ONE_HOUR = pd.Timedelta(hours=1)
_ONE_DAY = pd.Timedelta(days=1)
_ONE_WEEK = pd.Timedelta(days=7)


# ---------------------------------------------------------------------------
# Shape validation + month-day-hour alignment
# ---------------------------------------------------------------------------


def _validate_year_block(idx: pd.DatetimeIndex, *, what: str) -> int:
    """Pin the one shape a generated profile can align to: a tz-naive,
    contiguous, hourly index spanning ONE full calendar year. Returns the
    year. ``what`` names the block in error messages ("generated series",
    "network snapshots", "period 2032")."""
    if not isinstance(idx, pd.DatetimeIndex):
        raise UnsupportedSnapshotsError(
            f"{what}: expected a DatetimeIndex, got {type(idx).__name__}"
        )
    if idx.tz is not None:
        raise UnsupportedSnapshotsError(
            f"{what}: timezone-aware snapshots are not supported — generated "
            "profiles are tz-naive UTC"
        )
    if len(idx) < 2 or idx.has_duplicates or not idx.is_monotonic_increasing:
        raise UnsupportedSnapshotsError(
            f"{what}: snapshots must be a strictly increasing, duplicate-free "
            "full calendar year (Jan 1 00:00 – Dec 31 23:00, hourly)"
        )
    diffs = idx.to_series().diff().dropna()
    if (diffs != _ONE_HOUR).any():
        med = diffs.median()
        if med < _ONE_HOUR:
            raise UnsupportedSnapshotsError(
                f"{what}: sub-hourly snapshots ({med}) are not supported — "
                "generated profiles are hourly"
            )
        raise UnsupportedSnapshotsError(
            f"{what}: snapshots must be contiguous hourly steps; found steps "
            f"from {diffs.min()} to {diffs.max()} — segmented or non-hourly "
            "horizons are not supported"
        )
    years = idx.year.unique().tolist()
    year = years[0] if len(years) == 1 else None
    if (
        year is None
        or idx[0] != pd.Timestamp(year, 1, 1, 0)
        or idx[-1] != pd.Timestamp(year, 12, 31, 23)
    ):
        raise UnsupportedSnapshotsError(
            f"{what}: snapshots must span one full calendar year (Jan 1 00:00 "
            "– Dec 31 23:00, hourly) for a daily or weekly profile. A "
            "partial-year network (e.g. an Energy Hub study week) takes an "
            "hourly profile, sliced to its snapshot window — regenerate at "
            "hourly resolution"
        )
    return int(year)


def _hourly_window(idx: pd.DatetimeIndex, *, what: str) -> dict | None:
    """None when ``idx`` is one full calendar year (`_validate_year_block`);
    else the window record ``{first, last, hours, runs}`` of an hourly sample
    of the year: tz-naive, on the hour, strictly increasing, no calendar hour
    twice (a window covers at most one year). ``runs`` counts the contiguous
    blocks, so two sampled weeks read as two. Anything else is refused with
    the full-year check's own reason."""
    try:
        _validate_year_block(idx, what=what)
        return None
    except UnsupportedSnapshotsError as exc:
        full_year_error = exc
    if (not isinstance(idx, pd.DatetimeIndex) or idx.tz is not None or len(idx) == 0
            or idx.has_duplicates or not idx.is_monotonic_increasing):
        raise full_year_error
    steps = idx.to_series().diff().dropna()
    if (steps < _ONE_HOUR).any():
        raise full_year_error
    off = idx[idx != idx.floor("h")]
    if len(off):
        raise UnsupportedSnapshotsError(
            f"{what}: snapshot {off[0]} is not on the hour — generated "
            "profiles are hourly")
    seen: set[tuple[int, int, int]] = set()
    for t in idx:
        key = (t.month, t.day, t.hour)
        if key in seen:
            raise UnsupportedSnapshotsError(
                f"{what}: snapshot {t} repeats a calendar hour already in the "
                "window — a window samples at most one year")
        seen.add(key)
    return {"first": str(idx[0]), "last": str(idx[-1]), "hours": int(len(idx)),
            "runs": int(1 + (steps != _ONE_HOUR).sum())}


def _check_time_basis(time_basis: str) -> str:
    if time_basis == "UTC":
        return time_basis
    try:
        from zoneinfo import ZoneInfo

        ZoneInfo(time_basis)
    except Exception as exc:  # ValueError / ZoneInfoNotFoundError / TypeError
        raise InvalidTimeBasisError(
            f"time basis {time_basis!r} is neither 'UTC' nor an IANA time "
            "zone (e.g. 'Europe/Berlin') — name the zone whose wall clock "
            "the snapshots are"
        ) from exc
    return time_basis


def _utc_keys(target_idx: pd.DatetimeIndex,
              time_basis: str) -> list[list[tuple[int, int, int]]]:
    """For each target snapshot, the month-day-hour key(s) of the UTC
    instant(s) it stands for. UTC: the snapshot itself. A zone's wall clock:
    the repeated autumn hour stands for both UTC hours (their mean is
    taken), the skipped spring hour for the next valid one. Keys outside
    the weather year (local new-year midnight east of Greenwich) wrap by
    month-day-hour, the same rule as tiling."""
    if time_basis == "UTC":
        return [[(t.month, t.day, t.hour)] for t in target_idx]
    first = target_idx.tz_localize(
        time_basis, ambiguous=np.ones(len(target_idx), dtype=bool),
        nonexistent="shift_forward",
    ).tz_convert("UTC")
    second = target_idx.tz_localize(
        time_basis, ambiguous=np.zeros(len(target_idx), dtype=bool),
        nonexistent="shift_forward",
    ).tz_convert("UTC")
    out = []
    for a, b in zip(first, second):
        keys = [(a.month, a.day, a.hour)]
        if b != a:
            keys.append((b.month, b.day, b.hour))
        out.append(keys)
    return out


def _dst_gap_labels(target_idx: pd.DatetimeIndex, time_basis: str) -> list[str]:
    """The snapshots a local clock skips (the spring-forward hour): on a
    full year `_utc_keys` reads each as the next valid hour, so they are
    recorded as ``dst_gap_shifted`` rather than shifted silently."""
    if time_basis == "UTC":
        return []
    local = target_idx.tz_localize(
        time_basis, ambiguous=np.ones(len(target_idx), dtype=bool), nonexistent="NaT")
    return [str(t) for t in target_idx[local.isna()]]


def _map_by_mdh(series: pd.Series, target_idx: pd.DatetimeIndex, *,
                src_year: int, label: str,
                time_basis: str = DEFAULT_TIME_BASIS,
                window: bool = False,
                ) -> tuple[np.ndarray, bool]:
    """Map weather-year values onto `target_idx` by month-day-hour of the
    UTC instant each snapshot stands for (see `_utc_keys`).

    Returns (values, feb29_dropped). Raises LeapYearMismatchError when the
    target needs a Feb 29 the weather year does not have — per spec §4,
    fabricating 24 h is worse than refusing.

    ``window``: the target is a sample of the year (`_hourly_window`). Every
    snapshot is matched after the time-basis conversion, and one that maps
    to an hour the source does not have — Feb 29 of a non-leap source, the
    skipped spring hour of a local clock — is refused by name, never filled.
    """
    src_lookup = {
        (t.month, t.day, t.hour): v for t, v in series.items()
    }
    if window:
        if time_basis != "UTC":
            local = target_idx.tz_localize(
                time_basis, ambiguous=np.ones(len(target_idx), dtype=bool),
                nonexistent="NaT")
            if local.isna().any():
                raise UnsupportedSnapshotsError(
                    f"{label}: snapshot {target_idx[local.isna()][0]} does not "
                    f"exist on the {time_basis} clock (the spring-forward "
                    "hour); a window refuses it rather than fill it")
        values = np.empty(len(target_idx), dtype=float)
        for i, keys in enumerate(_utc_keys(target_idx, time_basis)):
            missing = [k for k in keys if k not in src_lookup]
            if missing:
                m, d, h = missing[0]
                raise LeapYearMismatchError(
                    f"{label}: snapshot {target_idx[i]} maps to "
                    f"{m:02d}-{d:02d} {h:02d}:00, which weather year {src_year} "
                    "does not have (Feb 29) — refusing to fabricate it. Pick "
                    "a leap weather year, or move the window off Feb 29.")
            values[i] = float(np.mean([src_lookup[k] for k in keys]))
        return values, False
    src_has_feb29 = (2, 29, 0) in src_lookup
    target_has_feb29 = any(t.month == 2 and t.day == 29 for t in target_idx)
    if target_has_feb29 and not src_has_feb29:
        raise LeapYearMismatchError(
            f"{label} is a leap year but weather year {src_year} has no "
            "Feb 29 — refusing to fabricate 24 hours. Pick a leap weather "
            "year, or rebuild the horizon on a non-leap year."
        )
    values = np.empty(len(target_idx), dtype=float)
    for i, keys in enumerate(_utc_keys(target_idx, time_basis)):
        values[i] = float(np.mean([src_lookup[k] for k in keys]))
    return values, bool(src_has_feb29 and not target_has_feb29)


def _validate_daily_block(idx: pd.DatetimeIndex, *, what: str) -> int:
    """Pin a daily source: tz-naive, contiguous 1-day steps spanning ONE
    full calendar year (Jan 1 – Dec 31, midnight labels). Returns the year."""
    if not isinstance(idx, pd.DatetimeIndex) or idx.tz is not None:
        raise UnsupportedSnapshotsError(
            f"{what}: expected a tz-naive DatetimeIndex of daily means"
        )
    if len(idx) < 2 or idx.has_duplicates or not idx.is_monotonic_increasing:
        raise UnsupportedSnapshotsError(
            f"{what}: a daily profile must be strictly increasing and "
            "duplicate-free (Jan 1 – Dec 31, one row per day)"
        )
    diffs = idx.to_series().diff().dropna()
    if (diffs != _ONE_DAY).any():
        raise UnsupportedSnapshotsError(
            f"{what}: a daily profile must step in contiguous 1-day "
            f"increments; found steps from {diffs.min()} to {diffs.max()}"
        )
    years = idx.year.unique().tolist()
    year = years[0] if len(years) == 1 else None
    if (
        year is None
        or idx[0] != pd.Timestamp(year, 1, 1)
        or idx[-1] != pd.Timestamp(year, 12, 31)
    ):
        raise UnsupportedSnapshotsError(
            f"{what}: a daily profile must span one full calendar year "
            "(Jan 1 – Dec 31); partial years are not supported"
        )
    return int(year)


def _validate_weekly_block(idx: pd.DatetimeIndex, *, what: str) -> int:
    """Pin a weekly source: tz-naive, contiguous 7-day steps (W-MON labels)
    covering ONE full calendar year. The first label may fall in the previous
    December (the week containing Jan 1); the weather year is the maximum
    label year. Returns that year."""
    if not isinstance(idx, pd.DatetimeIndex) or idx.tz is not None:
        raise UnsupportedSnapshotsError(
            f"{what}: expected a tz-naive DatetimeIndex of weekly means"
        )
    if len(idx) < 2 or idx.has_duplicates or not idx.is_monotonic_increasing:
        raise UnsupportedSnapshotsError(
            f"{what}: a weekly profile must be strictly increasing and "
            "duplicate-free (one row per week)"
        )
    diffs = idx.to_series().diff().dropna()
    if (diffs != _ONE_WEEK).any():
        raise UnsupportedSnapshotsError(
            f"{what}: a weekly profile must step in contiguous 7-day "
            f"increments; found steps from {diffs.min()} to {diffs.max()}"
        )
    year = int(idx.year.max())
    if (
        idx[0] > pd.Timestamp(year, 1, 1)
        or idx[-1] + pd.Timedelta(days=6) < pd.Timestamp(year, 12, 31)
    ):
        raise UnsupportedSnapshotsError(
            f"{what}: a weekly profile must cover one full calendar year "
            f"(the weeks containing Jan 1 and Dec 31 of {year})"
        )
    return year


def _map_by_md(series: pd.Series, target_idx: pd.DatetimeIndex, *,
               src_year: int, label: str) -> tuple[np.ndarray, bool]:
    """Map daily weather-year values onto an hourly target by month-day —
    every hour of a day gets that day's mean. Same leap rules as
    `_map_by_mdh`."""
    src_lookup = {(t.month, t.day): v for t, v in series.items()}
    src_has_feb29 = (2, 29) in src_lookup
    target_has_feb29 = any(t.month == 2 and t.day == 29 for t in target_idx)
    if target_has_feb29 and not src_has_feb29:
        raise LeapYearMismatchError(
            f"{label} is a leap year but weather year {src_year} has no "
            "Feb 29 — refusing to fabricate a day. Pick a leap weather "
            "year, or rebuild the horizon on a non-leap year."
        )
    values = np.empty(len(target_idx), dtype=float)
    for i, t in enumerate(target_idx):
        values[i] = src_lookup[(t.month, t.day)]
    return values, bool(src_has_feb29 and not target_has_feb29)


def _map_weekly(series: pd.Series, target_idx: pd.DatetimeIndex, *,
                src_year: int, label: str) -> np.ndarray:
    """Upsample weekly means onto an hourly target by step-hold: every hour
    gets the mean of the week containing it (asof on the Monday labels).
    Same-calendar-year only — weeks do not align across years (ruling), so a
    different target year is a typed refusal rather than a silent shift."""
    target_year = int(target_idx[0].year)
    if target_year != src_year:
        raise UnsupportedSnapshotsError(
            f"weekly profiles apply to their own weather year only: source "
            f"covers {src_year}, {label} is {target_year}. Regenerate at "
            "hourly or daily resolution to reach a different target year."
        )
    src = series.sort_index()
    values = src.to_numpy(dtype=float)[
        src.index.searchsorted(target_idx, side="right") - 1
    ]
    return values


# Families whose step mean is the right aggregate: a capacity factor and a
# load in MW are rates, so the mean over the step is the step's value. A
# floor or another bound has no such mean (the mean of a floor is not
# conservative), so those are refused on a multi-hour step.
STEP_MEAN_FAMILIES = frozenset({"renewable", "load"})


def _step_hours(snapshots) -> int:
    """The constant whole-hour step k > 1 of multi-hour snapshots (per run, gaps
    between runs at least k), else 1
    (hourly or finer, or a shape the hourly path judges itself)."""
    idx = snapshots.get_level_values(-1) if isinstance(snapshots, pd.MultiIndex) else snapshots
    if (not isinstance(idx, pd.DatetimeIndex) or idx.tz is not None or len(idx) < 2
            or not idx.is_monotonic_increasing):
        return 1
    if isinstance(snapshots, pd.MultiIndex):
        blocks = [pd.DatetimeIndex(snapshots[snapshots.get_level_values(0) == p].get_level_values(-1))
                  for p in snapshots.get_level_values(0).unique()]
    else:
        blocks = [idx]
    diffs = pd.concat([b.to_series().diff().dropna() for b in blocks])
    if diffs.empty or diffs.min() <= _ONE_HOUR:
        return 1
    d = diffs.min()
    if d % _ONE_HOUR != pd.Timedelta(0):
        raise StepNotWholeHoursError(
            f"snapshot step {d} is not a whole number of hours — generated "
            "profiles are hourly; use hourly or whole-hour steps")
    # A constant step k inside each run, any gap between runs at least k (a
    # difference of at least 2k; k itself continues the run): a longer difference is a gap. Three equal such differences in a row are a
    # run of its own, longer step, refused by name (a lone snapshot between
    # two equal gaps makes just two equal differences, so three are needed).
    for b in blocks:
        df = b.to_series().diff().dropna().to_numpy()
        short = df[(df != d) & (df < 2 * d)]
        if len(short):
            raise StepIrregularError(
                f"a gap of {pd.Timedelta(short[0]) - d} between runs is shorter "
                f"than the {d} step — runs of a window need a gap of at least "
                "one step (or none, to continue the run)")
        for a, c, e in zip(df[:-2], df[1:-1], df[2:]):
            if a != d and a == c == e:
                raise StepIrregularError(
                    f"a run of the snapshots steps {pd.Timedelta(a)} while the "
                    f"others step {d} — a multi-hour step needs the same length "
                    "in every run")
    return int(d // _ONE_HOUR)


def _align_step_mean(series: pd.Series, snapshots, k: int, *, family: str | None,
                     time_basis: str) -> tuple[pd.Series, dict]:
    """Constant k-hour snapshots: each takes the MEAN of the hourly weather
    series over its own k hours (snapshot_weightings play no part in the
    mean). The k hours of every snapshot are aligned by the hourly rules
    (month-day-hour, leap year, window, time basis), then averaged."""
    if family not in STEP_MEAN_FAMILIES:
        raise StepAggregationUnsupportedError(
            f"snapshots step {k} h and a {family or 'this'} profile has no "
            "defined mean over a step (only renewable and load profiles "
            "are averaged); use hourly snapshots")
    if isinstance(snapshots, pd.MultiIndex):
        raise StepAggregationUnsupportedError(
            f"snapshots step {k} h across several investment periods; "
            "multi-hour steps are supported on a single period only")
    idx = pd.DatetimeIndex(snapshots)
    fine = pd.DatetimeIndex(
        (idx.to_numpy()[:, None] + (np.arange(k) * np.timedelta64(1, "h"))[None, :]).ravel())
    if time_basis != "UTC" and _dst_gap_labels(fine, time_basis):
        raise StepOverDstGapError(
            f"a {k} h step covers {_dst_gap_labels(fine, time_basis)[0]}, which does "
            f"not exist on the {time_basis} clock (the spring-forward hour); use "
            "UTC, or hourly snapshots")
    hourly, meta = _align_to_snapshots(series, fine, resolution="hourly",
                                       time_basis=time_basis, family=family)
    means = hourly.to_numpy(dtype=float).reshape(len(idx), k).mean(axis=1)
    return (pd.Series(means, index=snapshots, name=series.name),
            {**meta, "step_hours": k})


def _align_to_snapshots(series: pd.Series, snapshots, *,
                        resolution: str = "hourly",
                        time_basis: str = DEFAULT_TIME_BASIS,
                        family: str | None = None,
                        ) -> tuple[pd.Series, dict]:
    """The spec §4 alignment table, extended for C2 resolutions. Returns
    (aligned, align_meta) where align_meta carries ``weather_year``,
    ``leap_day``, ``tiled`` and ``resolution``.

    - hourly: the original month-day-hour mapping (plus D7=B period tiling);
    - daily: month-day mapping, every hour of a day gets the day's mean,
      same leap rules, same period tiling;
    - weekly: step-hold upsample, SAME-CALENDAR-YEAR only (weeks do not
      align across years), no multi-period tiling.

    ``time_basis`` shifts the hourly mapping only (`_utc_keys`); a day or
    week mean is not re-binned by a 1–2 h offset.
    """
    resolution = str(resolution or "hourly").strip().lower()

    if resolution == "hourly":
        k = _step_hours(snapshots)
        if k > 1:
            return _align_step_mean(series, snapshots, k, family=family,
                                    time_basis=time_basis)
        src_year = _validate_year_block(
            pd.DatetimeIndex(series.index), what="generated series",
        )

        if isinstance(snapshots, pd.MultiIndex):
            # D7=B: tile the weather year into EVERY investment period, leap
            # rules per period.
            lvl0 = snapshots.get_level_values(0)
            periods = [int(p) for p in lvl0.unique()]
            out = np.empty(len(snapshots), dtype=float)
            dropped_any = False
            windows: dict[str, dict] = {}
            gaps: list[str] = []
            for p in periods:
                mask = np.asarray(lvl0 == p)
                block = pd.DatetimeIndex(snapshots[mask].get_level_values(1))
                win = _hourly_window(block, what=f"period {p}")
                if win is not None:
                    windows[str(p)] = win
                else:
                    gaps += _dst_gap_labels(block, time_basis)
                values, dropped = _map_by_mdh(
                    series, block, src_year=src_year, label=f"period {p}",
                    time_basis=time_basis, window=win is not None,
                )
                out[mask] = values
                dropped_any = dropped_any or dropped
            aligned = pd.Series(out, index=snapshots, name=series.name)
            return aligned, {
                "weather_year": src_year,
                "leap_day": "dropped" if dropped_any else "kept",
                "tiled": True,
                "periods": periods,
                "resolution": "hourly",
                "window": windows or None,
                "dst_gap_shifted": gaps,
            }

        target_idx = pd.DatetimeIndex(snapshots)
        win = _hourly_window(target_idx, what="network snapshots")
        values, dropped = _map_by_mdh(
            series, target_idx, src_year=src_year, label="the target year",
            time_basis=time_basis, window=win is not None,
        )
        aligned = pd.Series(values, index=target_idx, name=series.name)
        return aligned, {
            "weather_year": src_year,
            "leap_day": "dropped" if dropped else "kept",
            "tiled": False,
            "periods": None,
            "resolution": "hourly",
            "window": win,
            "dst_gap_shifted": [] if win is not None else _dst_gap_labels(target_idx, time_basis),
        }

    if resolution == "daily":
        src_year = _validate_daily_block(
            pd.DatetimeIndex(series.index), what="generated series",
        )

        if isinstance(snapshots, pd.MultiIndex):
            lvl0 = snapshots.get_level_values(0)
            periods = [int(p) for p in lvl0.unique()]
            out = np.empty(len(snapshots), dtype=float)
            dropped_any = False
            for p in periods:
                mask = np.asarray(lvl0 == p)
                block = pd.DatetimeIndex(snapshots[mask].get_level_values(1))
                _validate_year_block(block, what=f"period {p}")
                values, dropped = _map_by_md(
                    series, block, src_year=src_year, label=f"period {p}",
                )
                out[mask] = values
                dropped_any = dropped_any or dropped
            aligned = pd.Series(out, index=snapshots, name=series.name)
            return aligned, {
                "weather_year": src_year,
                "leap_day": "dropped" if dropped_any else "kept",
                "tiled": True,
                "periods": periods,
                "resolution": "daily",
            }

        target_idx = pd.DatetimeIndex(snapshots)
        _validate_year_block(target_idx, what="network snapshots")
        values, dropped = _map_by_md(
            series, target_idx, src_year=src_year, label="the target year",
        )
        aligned = pd.Series(values, index=target_idx, name=series.name)
        return aligned, {
            "weather_year": src_year,
            "leap_day": "dropped" if dropped else "kept",
            "tiled": False,
            "periods": None,
            "resolution": "daily",
        }

    if resolution == "weekly":
        src_year = _validate_weekly_block(
            pd.DatetimeIndex(series.index), what="generated series",
        )
        if isinstance(snapshots, pd.MultiIndex):
            raise UnsupportedSnapshotsError(
                "weekly profiles cannot tile multi-investment-period "
                "snapshots — regenerate at hourly or daily resolution"
            )
        target_idx = pd.DatetimeIndex(snapshots)
        _validate_year_block(target_idx, what="network snapshots")
        values = _map_weekly(
            series, target_idx, src_year=src_year, label="the target year",
        )
        aligned = pd.Series(values, index=target_idx, name=series.name)
        return aligned, {
            "weather_year": src_year,
            "leap_day": "kept",  # same-year step-hold covers Feb 29 itself
            "tiled": False,
            "periods": None,
            "resolution": "weekly",
        }

    raise UnsupportedSnapshotsError(
        f"unknown profile resolution {resolution!r}; expected one of "
        "hourly, daily, weekly"
    )


# ---------------------------------------------------------------------------
# Targets: what the apply path can write, and the bounds of each
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TargetSpec:
    """How one ``(component_type, attribute)`` is written.

    ``kind``:
      * ``per_unit`` — a [0, 1] bound; out-of-range values are clipped and the
        clip recorded; p_min_pu and p_max_pu are checked against each other;
      * ``power`` — MW, never negative (refused, not clipped: a net export is
        a generator beside the load, not a negative load); a shape is scaled
        by its unit, and its realised energy is recorded;
      * ``price`` — currency/MWh of any sign, with its money basis recorded;
      * ``ratio`` — strictly positive (an efficiency or COP).
    """

    kind: Literal["per_unit", "power", "price", "ratio"]
    display: str  # changelog class, e.g. "Generator"
    noun: str     # error wording, e.g. "generator"
    # The snapshot weighting a power series' energy is counted with.
    weighting: str = "generators"
    # A per-unit bound's range: a link's p_min_pu may reach -1 (reverse flow).
    lo: float = 0.0
    hi: float = 1.0


TARGETS: dict[tuple[str, str], TargetSpec] = {
    ("generators", "p_max_pu"): TargetSpec("per_unit", "Generator", "generator"),
    ("generators", "p_min_pu"): TargetSpec("per_unit", "Generator", "generator"),
    # Link bounds act on p0, the bus0 flow.
    ("links", "p_max_pu"): TargetSpec("per_unit", "Link", "link"),
    ("links", "p_min_pu"): TargetSpec("per_unit", "Link", "link", lo=-1.0),
    ("loads", "p_set"): TargetSpec("power", "Load", "load"),
    ("storage_units", "inflow"): TargetSpec("power", "StorageUnit", "storage unit",
                                            weighting="stores"),
    ("generators", "marginal_cost"): TargetSpec("price", "Generator", "generator"),
    ("links", "marginal_cost"): TargetSpec("price", "Link", "link"),
    ("links", "efficiency"): TargetSpec("ratio", "Link", "link"),
}

# The other half of a per-unit pair: writing one is checked against the other.
_BOUND_PAIRS = {"p_min_pu": "p_max_pu", "p_max_pu": "p_min_pu"}

# A shape family's realised energy may differ from its profile's by this much
# before the apply warns (gatekeeper review 2026-10-20).
ENERGY_TOLERANCE = 0.02
ENERGY_MISMATCH_WARNING = "energy_mismatch"
BOUND_FORCES_OFF_WARNING = "bound_forces_off"
MUST_RUN_SINK_WARNING = "must_run_exceeds_sink"
MIN_STABLE_WARNING = "min_stable_not_must_run"
REPLACES_SERIES_WARNING = "replaces_existing_series"
# The storage calculator's own refusal code, so the two read as one reason.
INFLOW_TOOL_WARNING = "unsupported_storage_inflow"
MONEY_UNVERIFIED_WARNING = "money_basis_unverified"

# How close a normalised shape's peak/mean must be to 1.
_NORM_RTOL = 1e-3


def _target(component_type: str, attribute: str) -> TargetSpec:
    try:
        return TARGETS[(component_type, attribute)]
    except KeyError:
        known = ", ".join(f"{c}/{a}" for c, a in sorted(TARGETS))
        raise UnsupportedTargetError(
            f"profiles cannot be applied to {component_type}/{attribute}; "
            f"supported targets: {known}"
        ) from None


def _scale_power(series: pd.Series, meta: Mapping[str, Any]) -> tuple[float, dict]:
    """The factor that turns ``series`` into MW, per its stated unit, checked
    against the SOURCE series (the source year is what a per-unit mean or
    peak refers to)."""
    unit = str(meta.get("unit") or "MW")
    if unit == "MW":
        return 1.0, {"unit": "MW"}
    if unit not in ("per_unit_peak", "per_unit_mean"):
        raise InvalidSeriesUnitError(
            f"unit {unit!r} does not fit a power target; expected MW, "
            "per_unit_peak or per_unit_mean"
        )
    try:
        scale = float(meta.get("scale_mw"))
    except (TypeError, ValueError):
        scale = float("nan")
    if not (np.isfinite(scale) and scale > 0):
        raise InvalidSeriesUnitError(
            f"a {unit} shape needs a positive scale_mw, got "
            f"{meta.get('scale_mw')!r}"
        )
    vals = series.to_numpy(dtype=float)
    ref = float(np.nanmax(vals)) if unit == "per_unit_peak" else float(np.nanmean(vals))
    if not np.isclose(ref, 1.0, rtol=_NORM_RTOL, atol=0.0):
        what = "peak" if unit == "per_unit_peak" else "mean"
        raise InvalidSeriesUnitError(
            f"the series is declared {unit} but its source-year {what} is "
            f"{ref:.4g}, not 1"
        )
    extra = {"unit": unit, "scale_mw": scale}
    if unit == "per_unit_mean":
        extra["per_unit_mean_of"] = "source_year"
    return scale, extra


def _project_money(ctx) -> dict[str, Any]:
    """The money fields the project's finance inputs actually set: any of
    ``currency``, ``price_basis`` and ``currency_year``, each present only
    when the finance block states it (an unset field is never filled from
    `FinanceInputs`' defaults — gatekeeper B4 amendment, review of #554)."""
    state = getattr(ctx, "solver_state", None) or {}
    cfg = state.get("solver_config") if isinstance(state, Mapping) else None
    raw = getattr(cfg, "finance", None)
    raw = raw if isinstance(raw, Mapping) else {}
    out: dict[str, Any] = {}
    if raw.get("currency"):
        out["currency"] = str(raw["currency"])
    if raw.get("price_basis"):
        out["price_basis"] = str(raw["price_basis"]).strip().lower()
    if raw.get("currency_year") is not None:
        out["currency_year"] = int(raw["currency_year"])
    return out


def _money(meta: Mapping[str, Any], project: Mapping[str, Any],
           ) -> tuple[dict, list[str]]:
    """A price series' unit and money basis, in the money-year convention's
    words ("real basis, 2020 EUR")."""
    unit = str(meta.get("unit") or "")
    cur, _, per = unit.partition("/")
    if per != "MWh" or not (len(cur) == 3 and cur.isalpha() and cur.isupper()):
        raise InvalidSeriesUnitError(
            f"a price series must be in currency/MWh (e.g. EUR/MWh), got "
            f"{unit!r}"
        )
    basis = str(meta.get("price_basis") or "").strip().lower()
    if basis not in ("real", "nominal"):
        raise InvalidSeriesUnitError(
            f"a price series must state price_basis real or nominal, got "
            f"{meta.get('price_basis')!r}"
        )
    year = meta.get("currency_year")
    # Required: every price in the model is real base-year money read from
    # its price-data year (the money-year convention), so a price series
    # without one would carry an unknown into the objective (gatekeeper
    # review 2026-10-20).
    try:
        year = int(year)
    except (TypeError, ValueError):
        raise InvalidSeriesUnitError(
            f"a price series must state its currency_year (the year of its "
            f"price data), got {year!r}") from None
    record = {"unit": unit, "price_basis": basis, "currency_year": year,
              "money": f"{basis} basis, {year} {cur}"}
    # Field by field: a currency, basis or year the project SETS and that
    # differs refuses; an unset one is accepted, unverified, naming both.
    p_cur = project.get("currency")
    p_basis = project.get("price_basis")
    p_year = project.get("currency_year")
    if p_cur is not None and cur != p_cur:
        raise InvalidSeriesUnitError(
            f"the series is in {cur} but the project counts in {p_cur}; no "
            "exchange rate is applied, so convert it first")
    project_words = (f"{p_basis or 'basis unset'}"
                     f"{' basis' if p_basis else ''}, "
                     f"{p_year if p_year is not None else 'year unstated'} "
                     f"{p_cur or '(currency unset)'}")
    if (p_basis is not None and basis != p_basis) or (p_year is not None and year != p_year):
        raise InvalidSeriesUnitError(
            f"the series is {basis} basis, {year} {cur} but the project's money "
            f"is {project_words}; restate the series on the project's basis")
    if None in (p_cur, p_basis, p_year):
        # Nothing set contradicts it, but not everything could be checked
        # (no finance inputs, or a partial block).
        return record, [
            f"{MONEY_UNVERIFIED_WARNING}: the series is {basis} basis, {year} "
            f"{cur}; the project's money is "
            f"{project_words if project else 'not set'}, so the basis could not be "
            "fully checked"]
    return record, []


def _current_bound(n, component_type: str, component: str, attribute: str):
    """The component's present value of ``attribute`` per snapshot: its
    series when it has one, else its static value."""
    static = float(getattr(n, component_type).at[component, attribute])
    table = getattr(n, f"{component_type}_t")[attribute]
    if component in table.columns:
        # A gap in the series is the static value, as PyPSA reads it.
        return (table[component].reindex(n.snapshots).fillna(static)
                .to_numpy(dtype=float))
    return np.full(len(n.snapshots), static)


def _check_bound_pair(n, component_type: str, component: str, attribute: str,
                      vals: np.ndarray) -> list[str]:
    """Refuse a p_min_pu above p_max_pu at any snapshot — the LP would be
    infeasible. A committable unit is the exception: its bounds are
    status·p_min_pu ≤ p/p_nom ≤ status·p_max_pu, so a crossing hour forces it
    off instead (gatekeeper review 2026-10-20); that is written and warned."""
    other = _BOUND_PAIRS.get(attribute)
    if other is None:
        return []
    current = _current_bound(n, component_type, component, other)
    lo, hi = (vals, current) if attribute == "p_min_pu" else (current, vals)
    bad = np.flatnonzero(lo > hi + 1e-9)
    if not bad.size:
        return []
    i = int(bad[0])
    table = getattr(n, component_type)
    if "committable" in table.columns and bool(table.at[component, "committable"]):
        return [(
            f"{BOUND_FORCES_OFF_WARNING}: {component!r} is committable and its "
            f"p_min_pu exceeds p_max_pu at {bad.size} snapshots (first "
            f"{n.snapshots[i]}); the unit is forced off in those hours"
        )]
    raise ProfileBoundConflictError(
        f"{component!r}: p_min_pu {lo[i]:.4g} would exceed p_max_pu "
        f"{hi[i]:.4g} at snapshot {n.snapshots[i]} ({bad.size} snapshots "
        "in all) — the LP would be infeasible"
    )


_BOUND_DEFAULTS = {"p_max_pu": 1.0, "p_min_pu": 0.0}


def _kind_of(meta: Mapping[str, Any]) -> str | None:
    """What kind of profile within its family: an availability or series
    kind, a load archetype, a renewable technology."""
    for key in ("kind", "archetype", "technology"):
        if meta.get(key):
            return str(meta[key])
    return None


def _replaced_series(ctx, key: tuple[str, str, str], family: str,
                     kind: str | None) -> tuple[str | None, list[str]]:
    """What series this write replaces — a profile of some family, a user
    upload, or the network's own — and a warning unless it is a profile of
    the same family (regeneration). The old series stays in the undo
    snapshot the caller pushed (gatekeeper review 2026-10-20: replace, and
    say so; never compose silently)."""
    component_type, attribute, component = key
    previous_meta = ctx.user_ts_meta.get(key)
    if previous_meta is not None and previous_meta.get("provenance") == NETWORK_NATIVE:
        what, same = "network series", False   # seeded from the network (RP-14)
    elif previous_meta is not None:
        prev_family = family_of(previous_meta)
        what = f"{prev_family} profile"
        # Regenerating the same kind replaces quietly; another kind of the
        # same family (derating over maintenance) does not.
        same = prev_family == family and _kind_of(previous_meta) == kind
    elif key in ctx.user_ts:
        what, same = "uploaded series", False
    elif component in getattr(ctx.network, f"{component_type}_t")[attribute].columns:
        what, same = "network series", False
    elif attribute in _BOUND_DEFAULTS:
        static = float(getattr(ctx.network, component_type).at[component, attribute])
        if static == _BOUND_DEFAULTS[attribute]:
            return None, []
        what, same = f"static value {static:g}", False
    else:
        return None, []
    if same:
        return what, []
    return what, [f"{REPLACES_SERIES_WARNING}: this replaces {component!r}'s "
                  f"{attribute} {what}; undo restores it"]


def _dense(n, component: str, attribute: str, names) -> np.ndarray:
    """(snapshots × names) values of ``attribute``: the series where there
    is one, the static value elsewhere."""
    if not len(names):
        return np.zeros((len(n.snapshots), 0))
    return n.get_switchable_as_dense(component, attribute, inds=names).to_numpy(dtype=float)


def _capacity(df: pd.DataFrame) -> np.ndarray:
    """Nameplate per row; an extendable one at its largest allowed size."""
    cap = df["p_nom"].to_numpy(dtype=float).copy()
    if "p_nom_extendable" in df.columns:
        ext = df["p_nom_extendable"].to_numpy(dtype=bool)
        top = df["p_nom_max"].to_numpy(dtype=float)
        use = ext & np.isfinite(top)
        cap[use] = np.maximum(cap[use], top[use])
    return cap


def _bus_sink_mw(n, bus: str, exclude: str) -> np.ndarray:
    """Per snapshot, what a bus can absorb beyond the other must-run floors
    on it: its loads, its storage units' charging, its links' flow away
    (bus0 forward, bus1 reverse) and its lines, less the other generators'
    floors there."""
    total = np.zeros(len(n.snapshots))
    loads = n.loads.index[n.loads.bus == bus]
    total += _dense(n, "Load", "p_set", loads).sum(axis=1)
    su = n.storage_units[n.storage_units.bus == bus]
    total += (np.clip(-_dense(n, "StorageUnit", "p_min_pu", su.index), 0.0, None)
              * _capacity(su)).sum(axis=1)
    out = n.links[n.links.bus0 == bus]
    total += (np.clip(_dense(n, "Link", "p_max_pu", out.index), 0.0, None)
              * _capacity(out)).sum(axis=1)
    back = n.links[n.links.bus1 == bus]
    total += (np.clip(-_dense(n, "Link", "p_min_pu", back.index), 0.0, None)
              * _capacity(back)).sum(axis=1)
    lines = n.lines[(n.lines.bus0 == bus) | (n.lines.bus1 == bus)]
    total += (_dense(n, "Line", "s_max_pu", lines.index)
              * lines.s_nom.to_numpy(dtype=float)).sum(axis=1)
    others = n.generators[(n.generators.bus == bus) & (n.generators.index != exclude)]
    total -= (np.clip(_dense(n, "Generator", "p_min_pu", others.index), 0.0, None)
              * _capacity(others)).sum(axis=1)
    return total


def _floor_warnings(n, component_type: str, component: str,
                    vals: np.ndarray) -> tuple[str, list[str]]:
    """The meaning of a p_min_pu floor, and its warnings: on a committable
    unit a floor is a minimum stable level when committed, not a must-run;
    on any other, a floor whose output exceeds what the receiving bus can
    absorb forces spill or makes the dispatch and ENS solves infeasible. A
    generator feeds its bus; a link feeds bus1 (and bus2/bus3) with p0 x
    efficiency."""
    table = getattr(n, component_type)
    if "committable" in table.columns and bool(table.at[component, "committable"]):
        return "min stable level when committed", [
            f"{MIN_STABLE_WARNING}: {component!r} is committable, so this "
            "floor holds only while it is committed; it does not force it on"]
    floor = np.clip(vals, 0.0, None) * float(_capacity(table.loc[[component]])[0])
    if component_type == "generators":
        outputs = [(str(table.at[component, "bus"]), floor)]
    else:
        outputs = []
        for k, eff in (("1", "efficiency"), ("2", "efficiency2"), ("3", "efficiency3")):
            bus = str(table.at[component, f"bus{k}"]) if f"bus{k}" in table.columns else ""
            if bus and bus in n.buses.index:
                e = _dense(n, "Link", eff, [component])[:, 0] if eff in table.columns else 1.0
                outputs.append((bus, floor * np.clip(e, 0.0, None)))
    for bus, out in outputs:
        sink = _bus_sink_mw(n, bus, component)
        over = np.flatnonzero(out > sink + 1e-9)
        if over.size:
            i = int(over[0])
            return "must-run floor", [
                f"{MUST_RUN_SINK_WARNING}: {component!r}'s must-run floor puts "
                f"{out[i]:.0f} MW onto bus {bus!r}, which can absorb {sink[i]:.0f} MW "
                f"(loads, storage charging, links, less other floors; includes "
                f"line export capacity (s_nom·s_max_pu, dense), whose far end "
                f"must absorb it) at {n.snapshots[i]} ({over.size} snapshots); "
                "the dispatch and ENS solves must spill or go infeasible. The "
                "sink is an upper bound: no warning does not prove the solve can "
                "take the floor"]
    return "must-run floor", []


def _two_way_companion(ctx, component: str, vals: np.ndarray, index,
                       ) -> pd.Series | None:
    """A two-way link's reverse bound under an availability series: its
    static p_min_pu scaled by the same availability, so a shutdown closes
    both directions. A link whose reverse bound is already a series of its
    own (an upload, another profile) is refused rather than overwritten: the
    replace-or-refuse rule, and a companion built on a companion would
    compound."""
    n = ctx.network
    key = ("links", "p_min_pu", component)
    previous = ctx.user_ts_meta.get(key) or {}
    has_own = (component in n.links_t.p_min_pu.columns
               and not previous.get("companion_of"))
    static = float(n.links.at[component, "p_min_pu"])
    if has_own:
        own = n.links_t.p_min_pu[component].reindex(index).to_numpy(dtype=float)
        if (own < 0).any():
            raise ProfileBoundConflictError(
                f"{component!r} is a two-way link whose reverse bound (p_min_pu) "
                "is a series of its own; an availability series would replace it. "
                "Remove that series first, or set both bounds yourself")
        return None
    if static >= 0:
        return None
    return pd.Series(np.where(vals < 1.0, static * vals, static), index=index,
                     name=component)


def _modelled_mwh(n, aligned: pd.Series, weighting: str) -> dict[str, float]:
    """Σ value × snapshot_weightings[weighting], per investment period."""
    w = n.snapshot_weightings[weighting].reindex(aligned.index).to_numpy(dtype=float)
    energy = pd.Series(aligned.to_numpy(dtype=float) * w, index=aligned.index)
    if isinstance(aligned.index, pd.MultiIndex):
        per = energy.groupby(level=0).sum()
        return {str(int(p)): float(v) for p, v in per.items()}
    return {"total": float(energy.sum())}


def _window_blocks(window: dict | None, modelled: dict[str, float]) -> dict[str, dict]:
    """The window record of each ``modelled_mwh`` block (``total`` for one
    horizon, the period for a tiled one) that is a sample of the year."""
    if not window:
        return {}
    if "first" in window:  # one horizon
        return {k: window for k in modelled}
    return {k: window[k] for k in modelled if k in window}


def _energy_record(n, series: pd.Series, aligned: pd.Series, scale: float,
                   target: TargetSpec, src_year: int,
                   window: dict | None = None,
                   window_source: bool = False) -> tuple[dict, list[str]]:
    """``profile_annual_mwh`` (the source year's energy: its mean power over
    its hours — the plain sum for an hourly series, while a daily or weekly
    one is a mean per step whose edge weeks straddle the year),
    ``modelled_mwh`` per period, and the energy_mismatch warning.

    A block that samples the year (``window``, `_hourly_window`) is held to
    what its snapshots claim to represent instead: the source year's energy
    × Σ weightings (the target's own column, the one ``modelled_mwh`` sums)
    / the source year's hours. An unweighted week is checked against
    a week's share of the year, a week weighted ×52 against the year, and a summer
    week weighted to stand for the year is flagged."""
    year_hours = 24 * (366 if pd.Timestamp(year=src_year, month=1, day=1).is_leap_year else 365)
    profile_mwh = float(np.nanmean(series.to_numpy(dtype=float)) * scale * year_hours)
    modelled = _modelled_mwh(n, aligned, target.weighting)
    warnings: list[str] = []
    if window_source:
        # The source year IS the window, annualised: held against itself the
        # check would always pass, so it is not run, and says so.
        return {"profile_annual_mwh": profile_mwh, "modelled_mwh": modelled,
                "profile_annual_basis": WINDOW_MEAN_BASIS,
                "energy_check": "not_applicable (window-derived source)"}, warnings
    sampled = _window_blocks(window, modelled)
    if sampled and profile_mwh > 0:
        w = n.snapshot_weightings[target.weighting].reindex(aligned.index)
        for k, win in sampled.items():
            block = w if k == "total" else w.xs(int(k), level=0)
            sum_w = float(block.sum())
            expected = profile_mwh * sum_w / year_hours
            if expected > 0 and abs(modelled[k] - expected) / expected > ENERGY_TOLERANCE:
                where = "" if k == "total" else f"period {k}: "
                warnings.append(
                    f"{ENERGY_MISMATCH_WARNING}: {where}the snapshot window "
                    f"{win['first']} – {win['last']} ({win['hours']} h in "
                    f"{win['runs']} run{'s' if win['runs'] != 1 else ''}) carries "
                    f"weightings summing to {sum_w:,.0f} h, {sum_w / year_hours:.1%} "
                    f"of the source year; its {profile_mwh:,.0f} MWh × that share is "
                    f"{expected:,.0f} MWh but the model sees {modelled[k]:,.0f} MWh, "
                    f"more than {ENERGY_TOLERANCE:.0%} apart — the window does not "
                    "represent the year's energy at these weightings"
                )
    if profile_mwh > 0:
        off = {k: v for k, v in modelled.items() if k not in sampled
               and abs(v - profile_mwh) / profile_mwh > ENERGY_TOLERANCE}
        if off:
            parts = ", ".join(f"{k}: {v:,.0f} MWh" for k, v in off.items())
            warnings.append(
                f"{ENERGY_MISMATCH_WARNING}: the profile's source year "
                f"holds {profile_mwh:,.0f} MWh but the model sees "
                f"{parts} (snapshot weightings), more than "
                f"{ENERGY_TOLERANCE:.0%} apart"
            )
    return {"profile_annual_mwh": profile_mwh, "modelled_mwh": modelled}, warnings


def _profile_zone(ctx, meta: Mapping[str, Any], time_basis: str | None) -> str | None:
    """The snapshots' basis when the caller states none: with the project's
    commercial timezone unset the snapshots are the site clock, and a
    profile drawn on a stated zone (``params.timezone``) says what that clock
    is — so it lands back on that zone's wall clock, converted once."""
    if time_basis is not None or commercial_timezone(ctx):
        return time_basis
    params = meta.get("params")
    zone = params.get("timezone") if isinstance(params, Mapping) else None
    return str(zone) if zone else None


def preview_energy(ctx, series: pd.Series, meta: Mapping[str, Any], *,
                   component_type: str, attribute: str,
                   time_basis: str | None = None) -> dict:
    """What `assign_profile` would record for a power series' energy —
    ``profile_annual_mwh``, ``modelled_mwh`` and its warnings, the time-basis
    one included — aligned exactly as apply aligns, written nowhere. Lets a
    caller show the gap on a sampled model (a one-week template) before the
    user applies."""
    target = _target(component_type, attribute)
    if target.kind != "power":
        raise UnsupportedTargetError(
            f"{component_type}/{attribute} is not a power target; it has no energy")
    scale, _ = _scale_power(series, meta)
    basis, _recorded, warnings = time_basis_for(ctx, meta, time_basis)
    resolution = str(meta.get("resolution") or "hourly").strip().lower()
    aligned, align_meta = _align_to_snapshots(
        series, ctx.network.snapshots, resolution=resolution, time_basis=basis,
        family=family_of(meta))
    aligned = aligned * scale
    energy, energy_warnings = _energy_record(
        ctx.network, series, aligned, scale, target, int(align_meta["weather_year"]),
        window=align_meta.get("window"),
        window_source=meta.get("profile_annual_basis") == WINDOW_MEAN_BASIS)
    return {**energy, "warnings": [*warnings, *energy_warnings]}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def prepare_profile(
    ctx,
    component: str,
    series: pd.Series,
    meta: Mapping[str, Any],
    *,
    component_type: str = "generators",
    attribute: str = "p_max_pu",
    now: _dt.datetime | str | None = None,
    time_basis: str | None = None,
) -> SimpleNamespace:
    """Everything `assign_profile` decides before it writes — target and
    family checks, alignment, values, warnings, the meta it would store —
    with NOTHING written. The edit card previews exactly this.

    (assign_profile's contract, which this shares:)
    Apply a generated profile to ``component``'s ``attribute``.

    The target ``(component_type, attribute)`` must be in `TARGETS`, and the
    meta's ``family`` (renewable when absent) must allow it. The defaults are
    the original renewable case, generator p_max_pu.

    ``ctx`` is the ProjectContext that owns the network AND the user-ts
    stores — the two are written as a pair (the tenancy rule of
    `services/user_timeseries.py`). Returns a summary dict for the caller
    (router response / chat tool payload). Raises a typed ProfileApplyError
    subclass on every refusal, having written nothing.

    ``time_basis``: what the network's naive snapshots mean — "UTC", or an
    IANA zone ("Europe/Berlin") whose wall clock they are (the series is
    shifted by that zone's offset, DST included). None (not stated) follows
    `resolve_time_basis`: UTC when the project's commercial timezone is set,
    else an unshifted apply recorded as assumed, with a warning.
    """
    if not isinstance(series, pd.Series):
        raise ProfileApplyError(
            f"expected a pandas Series (one component's profile), got "
            f"{type(series).__name__}"
        )
    if not isinstance(meta, Mapping):
        raise ProfileApplyError("meta must be the engine's provenance dict")

    target = _target(component_type, attribute)
    family_name = family_of(meta)
    family = get_family(family_name)
    if (component_type, attribute) not in family.targets:
        allowed = ", ".join(f"{c}/{a}" for c, a in sorted(family.targets))
        raise FamilyTargetMismatchError(
            f"a {family_name} profile cannot be applied to "
            f"{component_type}/{attribute}; it applies to {allowed}"
        )

    n = ctx.network
    if component not in getattr(n, component_type).index:
        raise ComponentNotFoundError(
            f"{target.noun} {component!r} not found on the network"
        )
    if family.guard is not None:
        family.guard(ctx, component_type, component, meta)
    if meta.get("source") == "current":
        stored, _ = carried_series(ctx, (component_type, attribute, component))
        if stored is None or current_digest(stored) != meta.get("based_on_current"):
            raise CurrentChangedError(
                f"{component!r}'s {attribute} series changed after this one was "
                "made from it (another apply, an upload or an undo); refine the "
                "current series again so nothing written since is lost")

    resolution = str(meta.get("resolution") or "hourly").strip().lower()
    unit_meta: dict[str, Any] = {}
    money_warnings: list[str] = []
    scale = 1.0
    if target.kind == "power":
        scale, unit_meta = _scale_power(series, meta)
    elif target.kind == "price":
        unit_meta, money_warnings = _money(meta, _project_money(ctx))
        if component_type == "links":
            unit_meta["per"] = "MWh of p0 (bus0 flow)"

    time_basis, recorded_basis, warnings = time_basis_for(ctx, meta, time_basis)
    warnings = [*warnings, *money_warnings]
    aligned, align_meta = _align_to_snapshots(
        series, n.snapshots, resolution=resolution, time_basis=time_basis,
        family=family_name,
    )

    # Every written value must be finite at every snapshot — a NaN masks the
    # constraint row out of the LP (the Phase 12f rule).
    vals = aligned.to_numpy(dtype=float) * scale
    if meta.get("profile_annual_basis") == WINDOW_MEAN_BASIS and np.isnan(vals).any():
        first = aligned.index[np.isnan(vals)][0]
        raise WindowSourceGapError(
            f"{component!r}: this series was made from the current one on a "
            f"snapshot window and has no value at {first}; the snapshots have "
            "changed since — refine the current series again")
    if not np.isfinite(vals).all():
        raise ProfileApplyError(
            f"profile for {component!r} has non-finite values after "
            "alignment — refusing to write a bound with holes"
        )
    clipped = False
    if target.kind == "per_unit":
        # Clipped into the bound's range defensively; a clip is recorded.
        clipped = bool(((vals < target.lo) | (vals > target.hi)).any())
        if clipped:
            vals = np.clip(vals, target.lo, target.hi)
        warnings = [*warnings, *_check_bound_pair(n, component_type, component,
                                                  attribute, vals)]
    elif target.kind == "power":
        if (vals < 0.0).any():
            i = int(np.flatnonzero(vals < 0.0)[0])
            raise ProfileApplyError(
                f"{target.noun} {component!r}: {attribute} is negative "
                f"({vals[i]:.4g} MW at {aligned.index[i]}); model a net "
                "export as a generator beside it, not a negative value"
            )
    elif target.kind == "ratio":
        if (vals <= 0.0).any():
            i = int(np.flatnonzero(vals <= 0.0)[0])
            raise ProfileApplyError(
                f"{target.noun} {component!r}: {attribute} must be positive, "
                f"got {vals[i]:.4g} at {aligned.index[i]}"
            )
    aligned = pd.Series(vals, index=aligned.index, name=aligned.name)

    if (component_type, attribute) == ("storage_units", "inflow"):
        # The network solve takes inflow (PyPSA spills what the unit cannot
        # store); only the assistant's storage calculator refuses it.
        warnings = [*warnings, (
            f"{INFLOW_TOOL_WARNING}: the assistant's storage calculator does "
            "not model inflow; the network solve does (PyPSA spills what the "
            "unit cannot store)")]
    if target.kind == "power":
        energy, energy_warnings = _energy_record(
            n, series, aligned, scale, target, int(align_meta["weather_year"]),
            window=align_meta.get("window"),
            window_source=meta.get("profile_annual_basis") == WINDOW_MEAN_BASIS)
        unit_meta.update(energy)
        warnings = [*warnings, *energy_warnings]

    if now is None:
        applied_at = _dt.datetime.now(_dt.UTC)
    elif isinstance(now, str):
        applied_at = _dt.datetime.fromisoformat(now)
    else:
        applied_at = now

    key = (component_type, attribute, component)
    replaced, replace_warnings = _replaced_series(ctx, key, family_name,
                                                  _kind_of(meta))
    if meta.get("source") == "current":
        # A refinement of the series it replaces (the stale guard above
        # checked it is still that one): saying so would only be noise.
        replace_warnings = []
    warnings = [*warnings, *replace_warnings]
    meaning = None
    if attribute == "p_min_pu" and component_type in ("generators", "links") \
            and (vals > 0).any():
        meaning, floor_warnings = _floor_warnings(n, component_type, component, vals)
        warnings = [*warnings, *floor_warnings]
    companion = None
    if (component_type, attribute) == ("links", "p_max_pu") and family_name == "availability":
        companion = _two_way_companion(ctx, component, vals, aligned.index)
    full_meta: dict[str, Any] = {
        **dict(meta),
        **unit_meta,
        "family": family_name,
        "weather_year": align_meta["weather_year"],
        "leap_day": align_meta["leap_day"],
        "tiled": align_meta["tiled"],
        "resolution": align_meta["resolution"],
        "time_basis": recorded_basis,
        "applied_at": applied_at.isoformat(),
    }
    if align_meta["periods"] is not None:
        full_meta["periods"] = align_meta["periods"]
    if align_meta.get("window"):
        full_meta["window"] = align_meta["window"]
    if align_meta.get("dst_gap_shifted"):
        full_meta["dst_gap_shifted"] = align_meta["dst_gap_shifted"]
    if align_meta["resolution"] != "hourly":
        # The basis is recorded, but a day/week mean is not re-binned by a
        # 1–2 h offset — say so, so the provenance cannot imply a shift.
        full_meta["time_basis_note"] = (
            f"not re-binned at {align_meta['resolution']} resolution")
    if clipped:
        full_meta["clipped"] = True
    if replaced:
        full_meta["replaced_series"] = replaced
    if meaning:
        full_meta["meaning"] = meaning
        if meaning.startswith("min stable") and full_meta.get("kind") == "must_run":
            full_meta["kind"] = "min_stable_level"

    return SimpleNamespace(
        key=key, aligned=aligned, full_meta=full_meta, companion=companion,
        warnings=warnings, target=target, family_name=family_name,
        align_meta=align_meta, recorded_basis=recorded_basis, unit_meta=unit_meta,
        component=component, component_type=component_type, attribute=attribute,
        meta=meta)


def assign_profile(
    ctx,
    component: str,
    series: pd.Series,
    meta: Mapping[str, Any],
    *,
    component_type: str = "generators",
    attribute: str = "p_max_pu",
    now: _dt.datetime | str | None = None,
    time_basis: str | None = None,
) -> dict:
    """Apply a generated profile to ``component``'s ``attribute``: what
    `prepare_profile` decides, written (store, network, dispatch freshness,
    changelog). See `prepare_profile` for the contract."""
    p = prepare_profile(ctx, component, series, meta, component_type=component_type,
                        attribute=attribute, now=now, time_basis=time_basis)
    key, aligned, full_meta, companion = p.key, p.aligned, p.full_meta, p.companion
    warnings, target, family_name = p.warnings, p.target, p.family_name
    align_meta, recorded_basis, unit_meta = p.align_meta, p.recorded_basis, p.unit_meta
    n = ctx.network
    # What the field held before the write, for the receipt's old → new
    # (None for a value an imported series left unset).
    with PyPSAService.get_lock():
        old = _dense(n, n.components[component_type].name, attribute, [component])[:, 0]
        prior = growth_placeholders.before(n, key[0], key[1], [key[2]],
                                           project_dir=getattr(ctx, "storage_dir", None))
        finite = old[np.isfinite(old)]
        before = ({"peak": float(finite.max()), "mean": float(finite.mean()),
                   "min": float(finite.min())} if len(finite) else None)

        # Store write under the store lock, nested in the PyPSA lock held since
        # the read above, so the growth placeholders' prior peaks stay current —
        # the same nesting as the upload path (`_apply_profile_upload`).
        # Overwrite semantics: regeneration replaces the same key.
        # PG-04a F1: these routes cross no edit seam (/api/projects), so the
        # fingerprint cache learns of the write here, after it, even when a
        # step past the store write raises.
        try:
            with _user_ts_lock:
                ctx.user_ts[key] = aligned
                ctx.user_ts_meta[key] = full_meta
                if companion is not None:
                    ckey = ("links", "p_min_pu", component)
                    ctx.user_ts[ckey] = companion
                    companion_meta = {k: v for k, v in full_meta.items()
                                      if k not in ("replaced_series", "target", "meaning")}
                    ctx.user_ts_meta[ckey] = {
                        **companion_meta, "target": ["links", "p_min_pu"],
                        "kind": f"{full_meta.get('kind', 'availability')} (reverse bound)",
                        "companion_of": "p_max_pu",
                        "meaning": "reverse bound scaled by the same availability"}
            _reapply_user_ts_to_network(n, store=ctx.user_ts)
            # A user's profile sets the growth placeholders it covers (E1 follow-up).
            growth_placeholders.mark_set(n, key[0], key[1], {key[2]: aligned}, prior,
                                         project_dir=getattr(ctx, "storage_dir", None))
            # A new profile invalidates solved dispatch exactly like a topology
            # edit — flip freshness so Results can't serve the old solve.
            dispatch_cleared = clear_dispatch(n)
        finally:
            from services import dirty_state

            dirty_state.bump_inputs(ctx)

    if family_name == "renewable":
        what = f"generated {meta.get('technology', '?')} profile"
    else:
        what = f"{family_name} profile"
    desc = (
        f"Applied {what} to {component} {attribute}: source "
        f"{meta.get('source', '?')}, weather year {align_meta['weather_year']}"
    )
    if align_meta["resolution"] != "hourly":
        desc += f", {align_meta['resolution']} means upsampled to hourly"
    if align_meta["tiled"]:
        desc += f", tiled over {len(align_meta['periods'])} investment periods"
    if align_meta["leap_day"] == "dropped":
        desc += ", Feb 29 dropped"
    if align_meta.get("window"):
        desc += ", sliced to the snapshot window"
    if meta.get("refinements"):
        from services.profile_gen.refine import op_words

        desc += ", refined by " + "; ".join(op_words(r) for r in meta["refinements"])
    change_log_service.log("timeseries", target.display, component, desc)

    return {
        "component": component,
        "component_type": component_type,
        "attribute": attribute,
        "family": family_name,
        "hours": int(len(aligned)),
        "weather_year": align_meta["weather_year"],
        "leap_day": align_meta["leap_day"],
        "tiled": align_meta["tiled"],
        "periods": align_meta["periods"],
        "resolution": align_meta["resolution"],
        "window": align_meta.get("window"),
        "time_basis": recorded_basis,
        "warnings": warnings,
        "dispatch_cleared": bool(dispatch_cleared),
        "mean": float(aligned.mean()),
        "min": float(aligned.min()),
        "peak": float(aligned.max()),
        "before": before,
        **({"modelled_mwh": unit_meta["modelled_mwh"],
            "profile_annual_mwh": unit_meta["profile_annual_mwh"]}
           if target.kind == "power" else {}),
    }
