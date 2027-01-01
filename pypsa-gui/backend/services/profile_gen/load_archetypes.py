"""Load archetypes: stated demand shapes for the load family (ticket 01, slice B1).

Each archetype turns a few parameters into an hourly shape over the source
year, peak-normalised, one column per load id. The engine
(`engine.generate_profile(family="load", technology=<archetype>)`) adds the
common meta; `apply.assign_profile` scales the shape by ``scale_mw`` onto a
load's ``p_set``.

Every shape here is assumed, not measured: meta ``provenance:
synthetic/assumed``. A measured series comes in as an upload.

Archetypes
  * ``industrial``: 1, 2 or 3 shifts on weekdays, or ``continuous``; a base
    load outside the shifts; ISO-week shutdowns.
  * ``commercial``: office, retail or hospital opening hours, with a summer
    cooling uplift while open.
  * ``residential``: households' morning and evening peaks; electric heating
    (``heat_pump`` / ``direct``) adds load by heating degree; an EV share
    adds evening charging.
  * ``ev_charging``: ``home`` (evening), ``depot`` (night) or ``public``
    (daytime) charging.
  * ``heat``: heat demand from temperature (heating degrees under a base
    temperature) on a hot-water floor.
  * ``data_centre``: wraps `services.dc_load_profile.hourly_profile`
    (IT MW × utilisation × PUE(T)); the dynamic envelope stays with #421's
    `read_envelope`.
  * ``library``: a month × daytype × hour shape from
    ``study_library/load_profiles/`` (the guided-study shapes).

Common parameters: exactly one of ``peak_mw`` / ``annual_mwh`` (the scale:
a peak gives a peak-normalised shape, an energy a source-year-mean-normalised
one, so every load holds it exactly); ``holidays`` (a list of MM-DD, or
YYYY-MM-DD in the source year, run like a Sunday); ``timezone`` (IANA zone
whose wall clock the working hours are on — the series stays on UTC
snapshots, the `resolve_time_basis` rule; without one the hours sit on the
snapshot clock, so on a project whose snapshots are UTC an office opens at
08:00 UTC); ``seasonal_amplitude`` (a winter-peaking cosine on any shape);
``noise`` (multiplicative, seeded; the seed used is recorded); ``seed``;
``preset``. A key an archetype does not know is refused, so a typo is never
silently ignored. Shapes are hourly: a day or week mean would lose the shape.

``shutdown_weeks`` are ISO weeks of the source year's ISO calendar; days at
the year's edges that belong to the neighbouring ISO year never match.

Temperature: the DC model's closed-form assumed ambient
(`dc_load_profile.ambient_c`: annual mean, a seasonal cosine peaking on day
200, a diurnal cosine peaking at 15:00 local), not weather data.

Country holiday calendars are not built in (no holiday library is a
dependency); ``holidays`` takes the dates.
"""
from __future__ import annotations

import csv
import json
import math
import re
import zlib
from collections.abc import Callable, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple

import numpy as np
import pandas as pd

from services.profile_gen import load_events
from services.profile_gen.engine import ProfileGenError
from services.profile_gen.load_events import MAX_EVENTS
# The synthetic source's numpy-version-stable normal stream, shared so both
# families draw noise the same way.
from services.profile_gen.synthetic import _normals, _uniforms

LIBRARY_DIR = Path(__file__).resolve().parents[2] / "study_library" / "load_profiles"
PROVENANCE = "synthetic/assumed"

_TWO_PI = 2.0 * math.pi


class UnknownArchetypeError(ProfileGenError):
    """The load family has no archetype (or preset) of that name."""


class InvalidArchetypeParamsError(ProfileGenError):
    """An archetype's parameters are missing, unknown or out of range."""


# ---------------------------------------------------------------------------
# Calendar + temperature helpers
# ---------------------------------------------------------------------------


class _Clock:
    """The local-clock features of a UTC hourly index."""

    def __init__(self, idx: pd.DatetimeIndex, timezone: str | None,
                 holidays: Any, year: int, *, standard_time: bool = False):
        self.utc, self.timezone = idx, timezone
        if timezone:
            try:
                aware = idx.tz_localize("UTC").tz_convert(timezone)
                local = aware.tz_localize(None)
                if standard_time:
                    # A shape on a fixed standard-time clock: take daylight saving out.
                    local = local - pd.TimedeltaIndex([t.dst() for t in aware])
            except Exception:  # noqa: BLE001 — pytz/zoneinfo raise many types,
                # and zoneinfo's text can carry the server's tzdata path
                raise InvalidArchetypeParamsError(
                    f"timezone {timezone!r} is not an IANA zone") from None
        else:
            local = idx
        self.hour = local.hour.to_numpy()
        self.doy = local.dayofyear.to_numpy().astype(float)
        self.month = local.month.to_numpy()
        iso = local.isocalendar()
        # A shutdown week is the source year's ISO week: days at the year's
        # edges that belong to the neighbouring ISO year never match.
        self.week = np.where(iso.year.to_numpy() == year,
                             iso.week.to_numpy().astype(int), 0)
        md = local.strftime("%m-%d")
        dow = local.dayofweek.to_numpy()
        self.holiday = np.isin(np.asarray(md), _holidays(holidays, year))
        self.saturday = (dow == 5) & ~self.holiday
        self.sunday = (dow == 6) | self.holiday
        self.weekday = ~(self.saturday | self.sunday)


_MD = re.compile(r"(?:(\d{4})-)?(\d{2})-(\d{2})")


def _holidays(raw: Any, year: int) -> list[str]:
    """``holidays`` as MM-DD strings: a list of MM-DD, or of YYYY-MM-DD in
    the source year. Anything else is refused, never dropped."""
    if not isinstance(raw, (list, tuple)):
        raise InvalidArchetypeParamsError(
            f"holidays must be a list of MM-DD dates, got {raw!r}")
    out = []
    for item in raw:
        m = _MD.fullmatch(item.strip()) if isinstance(item, str) else None
        if m is None:
            raise InvalidArchetypeParamsError(
                f"holiday {item!r} is not MM-DD or YYYY-MM-DD")
        y, month, day = m.groups()
        if y is not None and int(y) != year:
            raise InvalidArchetypeParamsError(
                f"holiday {item!r} is not in the source year {year}")
        try:
            pd.Timestamp(year=2024, month=int(month), day=int(day))  # leap: 02-29 ok
        except ValueError:
            raise InvalidArchetypeParamsError(
                f"holiday {item!r} is not a calendar date") from None
        out.append(f"{month}-{day}")
    return out


def _num(p: Mapping[str, Any], key: str, lo: float | None = None,
         hi: float | None = None, *, hi_open: bool = False) -> float:
    """A numeric parameter in range, or a typed refusal naming it."""
    raw = p[key]
    if isinstance(raw, bool):
        raise InvalidArchetypeParamsError(f"{key} must be a number, got {raw!r}")
    try:
        v = float(raw)
    except (TypeError, ValueError, OverflowError):
        raise InvalidArchetypeParamsError(
            f"{key} must be a number, got {raw!r:.40}") from None
    too_high = hi is not None and (v >= hi if hi_open else v > hi)
    if not math.isfinite(v) or (lo is not None and v < lo) or too_high:
        bound = (f"[{lo}, {hi}{')' if hi_open else ']'}" if hi is not None
                 else f">= {lo}")
        raise InvalidArchetypeParamsError(f"{key} must be in {bound}, got {v!r}")
    return v


def _ambient_c(clock: _Clock, p: Mapping[str, Any]) -> np.ndarray:
    """The DC model's assumed ambient (`dc_load_profile.ambient_c`), the one
    temperature model every family uses."""
    from services.dc_load_profile import ambient_c

    amb = SimpleNamespace(
        ambient_annual_mean_c=_num(p, "ambient_annual_mean_c", -40.0, 40.0),
        ambient_seasonal_amplitude_k=_num(p, "ambient_seasonal_amplitude_k", 0.0, 40.0),
        ambient_diurnal_amplitude_k=_num(p, "ambient_diurnal_amplitude_k", 0.0, 30.0),
        ambient_peak_day=_num(p, "ambient_peak_day", 1.0, 366.0))
    return ambient_c(amb, clock.utc, clock.timezone)


_AMBIENT = {"ambient_annual_mean_c": 10.0, "ambient_seasonal_amplitude_k": 9.0,
            "ambient_diurnal_amplitude_k": 5.0,
            # day of year the seasonal cosine peaks: 200 north, 17 south (dc_load_profile)
            "ambient_peak_day": 200}


def _in_hours(hour: np.ndarray, start: int, end: int) -> np.ndarray:
    """Whether start <= hour < end on a 24 h clock (end may wrap past midnight)."""
    if start <= end:
        return (hour >= start) & (hour < end)
    return (hour >= start) | (hour < end)


# ---------------------------------------------------------------------------
# Archetypes: params defaults + shape(clock, params, idx) -> raw >= 0
# ---------------------------------------------------------------------------

_SHIFT_HOURS = {1: (6, 14), 2: (6, 22), 3: (0, 24)}


def _industrial(clock: _Clock, p: Mapping[str, Any], idx) -> np.ndarray:
    shifts = p["shifts"]
    base = _num(p, "base_share", 0.0, 1.0, hi_open=True)
    if shifts == "continuous":
        on = np.ones(len(clock.hour), dtype=bool)
    else:
        try:
            start, end = _SHIFT_HOURS[int(shifts)]
        except (KeyError, TypeError, ValueError):
            raise InvalidArchetypeParamsError(
                f"shifts must be 1, 2, 3 or 'continuous', got {shifts!r}") from None
        days = clock.weekday | (clock.saturday if p["saturday_operation"] else False)
        on = days & ((clock.hour >= start) & (clock.hour < end))
    weeks = p["shutdown_weeks"]
    if not isinstance(weeks, (list, tuple)) or not all(
            isinstance(w, int) and not isinstance(w, bool) and 1 <= w <= 53
            for w in weeks):
        raise InvalidArchetypeParamsError(
            f"shutdown_weeks must be a list of ISO week numbers 1-53, got {weeks!r}")
    on &= ~np.isin(clock.week, list(weeks))
    return np.where(on, 1.0, base)


class _Opening(NamedTuple):
    opens: int
    closes: int
    saturday: float  # share of a weekday's opening on Saturday
    sunday: float    # ... and on Sunday or a holiday
    closed: float    # load while closed, as a share of the open load


_OPENING = {
    "office": _Opening(8, 18, 0.0, 0.0, 0.30),
    "retail": _Opening(9, 20, 1.0, 0.0, 0.25),
    "hospital": _Opening(7, 20, 1.0, 1.0, 0.70),
}


def _commercial(clock: _Clock, p: Mapping[str, Any], idx) -> np.ndarray:
    kind = str(p["kind"])
    if kind not in _OPENING:
        raise InvalidArchetypeParamsError(
            f"commercial kind must be one of {', '.join(_OPENING)}, got {kind!r}")
    o = _OPENING[kind]
    day = np.where(clock.weekday, 1.0, np.where(clock.saturday, o.saturday, o.sunday))
    open_ = _in_hours(clock.hour, o.opens, o.closes) * day
    closed = o.closed
    cooling = _num(p, "cooling_share", 0.0, 2.0) * np.clip(
        np.cos(_TWO_PI * (clock.doy - 200.0) / 365.0), 0.0, None)
    return closed + (1.0 - closed) * open_ * (1.0 + cooling)


def _gauss(hour: np.ndarray, centre: float, width: float) -> np.ndarray:
    d = (hour - centre + 12.0) % 24.0 - 12.0
    return np.exp(-0.5 * (d / width) ** 2)


def _residential(clock: _Clock, p: Mapping[str, Any], idx) -> np.ndarray:
    weekend = ~clock.weekday
    morning = np.where(weekend, _gauss(clock.hour, 9.0, 2.0), _gauss(clock.hour, 7.0, 1.5))
    shape = 0.35 + 0.35 * morning + 0.65 * _gauss(clock.hour, 19.0, 2.0)
    heating = str(p["heating"])
    if heating not in ("none", "heat_pump", "direct"):
        raise InvalidArchetypeParamsError(
            f"heating must be none, heat_pump or direct, got {heating!r}")
    if heating != "none":
        degrees = np.clip(_num(p, "heating_base_c", -30.0, 30.0) - _ambient_c(clock, p),
                          0.0, None)
        # Direct electric heating draws ~3x a heat pump's power per degree.
        per_degree = 0.06 if heating == "heat_pump" else 0.18
        shape = shape + per_degree * degrees
    ev = _num(p, "ev_share", 0.0, 5.0)
    if ev:
        shape = shape + ev * 2.0 * _ev_home(clock)
    return shape


def _ev_home(clock: _Clock) -> np.ndarray:
    return _gauss(clock.hour, 20.0, 2.0)


def _ev_charging(clock: _Clock, p: Mapping[str, Any], idx) -> np.ndarray:
    mode = str(p["mode"])
    if mode == "home":
        shape = 0.05 + _ev_home(clock)
    elif mode == "depot":
        shape = 0.05 + _in_hours(clock.hour, 22, 6) * 1.0
    elif mode == "public":
        shape = 0.05 + _gauss(clock.hour, 14.0, 3.5)
    else:
        raise InvalidArchetypeParamsError(
            f"mode must be home, depot or public, got {mode!r}")
    return shape * np.where(clock.weekday, 1.0, _num(p, "weekend_factor", 0.0, 5.0))


def _heat(clock: _Clock, p: Mapping[str, Any], idx) -> np.ndarray:
    degrees = np.clip(_num(p, "base_temp_c", -30.0, 30.0) - _ambient_c(clock, p),
                      0.0, None)
    peak = max(float(degrees.max()), 1e-9)
    hw = _num(p, "hot_water_share", 0.0, 1.0, hi_open=True)
    return hw + (1.0 - hw) * degrees / peak


def dc_spec(params: Mapping[str, Any], year: int):
    """The `DataCentreLoadSpec` the data-centre archetype runs: one 1 MW
    phase in service from the source year, the caller's PUE, ambient and
    AI-workload parameters over the model's own defaults."""
    import pydantic

    from models.flex_archetypes import DataCentreLoadSpec

    fields = {k: params[k] for k in _DC_SPEC_KEYS if k in params}
    raw = {"phases": [{"cod": f"{int(year)}-01-01", "it_mw": 1.0}],
           "utilisation": "ai_training", "redundancy": "N+1",
           "critical_share": 1.0, "curtailable_share": 0.0,
           "ai_workload": params.get("ai_workload") or {}, **fields}
    try:
        return DataCentreLoadSpec.model_validate(raw)
    except pydantic.ValidationError as exc:
        err = exc.errors()[0]
        where = ".".join(str(x) for x in err["loc"])
        raise InvalidArchetypeParamsError(f"data_centre {where}: {err['msg']}") from None


_DC_SPEC_KEYS = ("pue_at_design", "pue_temperature_slope_per_k", "pue_design_temp_c",
                 *_AMBIENT)


def _data_centre(clock: _Clock, p: Mapping[str, Any], idx) -> np.ndarray:
    from services.dc_load_profile import hourly_profile

    spec = dc_spec(p, int(idx[0].year))
    return hourly_profile(spec, idx, 1.0, timezone=p.get("timezone"))


def _library_table(profile_id: str) -> dict[tuple[int, str, int], float]:
    path = LIBRARY_DIR / f"{profile_id}.csv"
    known = sorted(f.stem for f in LIBRARY_DIR.glob("*.csv") if f.stem != "index")
    if profile_id not in known:
        raise InvalidArchetypeParamsError(
            f"no library load profile {profile_id!r}; available: {', '.join(known)}")
    with path.open(encoding="utf-8", newline="") as fh:
        return {(int(r["month"]), r["daytype"], int(r["hour"])): float(r["factor"])
                for r in csv.DictReader(fh)}


def _set_info(profile_id: str) -> dict[str, Any] | None:
    """The provenance sidecar (``<set>.json``) that lists ``profile_id``, or None for
    the synthetic study-library shapes, which have none."""
    for f in sorted(LIBRARY_DIR.glob("*.json")):
        info = json.loads(f.read_text(encoding="utf-8"))
        if profile_id in info.get("profiles", {}):
            return info
    return None


def _library_meta(info: dict[str, Any], profile_id: str, timezone: str) -> dict[str, Any]:
    from zoneinfo import ZoneInfo
    from datetime import datetime

    cohort_offset = float(info["clock"]["standard_utc_offset_hours"])
    z = ZoneInfo(timezone)
    jan = datetime(2018, 1, 15, 12, tzinfo=z)          # winter: standard time
    offset = jan.utcoffset().total_seconds() / 3600.0
    c = info["cohort"]
    prof = info["profiles"][profile_id]
    return {
        "library_source": {
            "release": info["source"]["release"], "licence": info["source"]["licence"],
            "attribution": info["source"]["attribution"], "file_sha256": info["source"]["sha256"],
            "cohort": f"{c['building_type']}, {c['state']}, {c['weather']}",
            "limits": list(info["limits"]), "label": info["label"],
        },
        "library_carrier": prof["carrier"], "library_part": prof["part"],
        "library_mapping": {
            "clock": info["clock"]["basis"], "clock_evidence": info["clock"]["evidence"],
            "applied_on": f"{timezone} standard time (daylight saving removed)",
            "same_standard_time": offset == cohort_offset,
            "note": (f"{c['state']} {c['weather']} weather is not mapped to {timezone}: the "
                     f"typical-day shape is placed on the site's standard-time clock as it is."),
        },
    }


def _library(clock: _Clock, p: Mapping[str, Any], idx) -> np.ndarray:
    table = _library_table(str(p["profile_id"]))
    daytype = np.where(clock.weekday, "weekday", "weekend")
    return np.array([table[(int(m), str(d), int(h))]
                     for m, d, h in zip(clock.month, daytype, clock.hour)])


_Shape = Callable[[_Clock, Mapping[str, Any], pd.DatetimeIndex], np.ndarray]

#: archetype -> (shape, its own parameter defaults)
ARCHETYPES: dict[str, tuple[_Shape, dict[str, Any]]] = {
    "industrial": (_industrial, {"shifts": 2, "base_share": 0.25,
                                 "saturday_operation": False, "shutdown_weeks": []}),
    "commercial": (_commercial, {"kind": "office", "cooling_share": 0.15}),
    "residential": (_residential, {"heating": "none", "heating_base_c": 15.0,
                                   "ev_share": 0.0, **_AMBIENT}),
    "ev_charging": (_ev_charging, {"mode": "home", "weekend_factor": 0.8}),
    "heat": (_heat, {"base_temp_c": 15.0, "hot_water_share": 0.15, **_AMBIENT}),
    "data_centre": (_data_centre, {"pue_at_design": 1.3,
                                   "pue_temperature_slope_per_k": 0.02,
                                   "pue_design_temp_c": 20.0, "ai_workload": None,
                                   **_AMBIENT}),
    "library": (_library, {"profile_id": "commercial_office"}),
}

_COMMON = {"peak_mw": None, "annual_mwh": None, "holidays": [], "timezone": None,
           "seasonal_amplitude": 0.0, "noise": 0.0, "seed": None, "preset": None}

#: Named starting points: the study-library shapes and common variants.
PRESETS: dict[str, tuple[str, dict[str, Any]]] = {
    "commercial_office": ("library", {"profile_id": "commercial_office"}),
    "industrial_two_shift": ("library", {"profile_id": "industrial_two_shift"}),
    "industrial_one_shift": ("industrial", {"shifts": 1}),
    "industrial_three_shift": ("industrial", {"shifts": 3}),
    "continuous_process": ("industrial", {"shifts": "continuous", "base_share": 0.6}),
    "retail": ("commercial", {"kind": "retail"}),
    "hospital": ("commercial", {"kind": "hospital"}),
    "households": ("residential", {}),
    "households_heat_pumps": ("residential", {"heating": "heat_pump"}),
    "ev_depot": ("ev_charging", {"mode": "depot"}),
    "space_heat": ("heat", {}),
    "ai_training_dc": ("data_centre", {}),
}


def list_presets() -> list[dict[str, Any]]:
    return [{"name": name, "archetype": arch, "params": dict(params)}
            for name, (arch, params) in PRESETS.items()]


def resolve_defaults(archetype: str) -> dict[str, Any]:
    """Every parameter ``archetype`` takes, with its default."""
    if archetype in COUNT_KINDS:
        return {**_COUNT_COMMON, **COUNT_KINDS[archetype][1]}
    if archetype not in ARCHETYPES:
        raise UnknownArchetypeError(
            f"unknown load archetype {archetype!r}; available: "
            f"{', '.join([*ARCHETYPES, *COUNT_KINDS])}")
    return {**_COMMON, **ARCHETYPES[archetype][1]}


def resolve_params(archetype: str, params: Mapping[str, Any]) -> dict[str, Any]:
    """Defaults < preset < the caller's params; unknown keys refused."""
    allowed = resolve_defaults(archetype)
    unknown = sorted(set(params) - set(allowed))
    if unknown:
        raise InvalidArchetypeParamsError(
            f"{archetype} does not take {', '.join(unknown)}; it takes "
            f"{', '.join(sorted(allowed))}")
    preset = params.get("preset")
    preset_params: dict[str, Any] = {}
    if preset is not None:
        if preset not in PRESETS:
            raise UnknownArchetypeError(
                f"unknown load preset {preset!r}; available: {', '.join(PRESETS)}")
        p_arch, preset_params = PRESETS[preset]
        if p_arch != archetype:
            raise InvalidArchetypeParamsError(
                f"preset {preset!r} is a {p_arch} preset, not {archetype}")
    merged = {**allowed, **preset_params, **dict(params)}
    if (merged["peak_mw"] is None) == (merged["annual_mwh"] is None):
        raise InvalidArchetypeParamsError(
            "state exactly one of peak_mw or annual_mwh (the load's scale)")
    for key in ("peak_mw", "annual_mwh"):
        if merged[key] is not None and _num(merged, key, 0.0) == 0.0:
            raise InvalidArchetypeParamsError(f"{key} must be positive")
    _num(merged, "noise", 0.0, 0.5)
    _num(merged, "seasonal_amplitude", 0.0, 1.0, hi_open=True)
    seed = merged["seed"]
    if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int)):
        raise InvalidArchetypeParamsError(f"seed must be an integer, got {seed!r}")
    return merged


# ---------------------------------------------------------------------------
# Count kinds: a need made from arrivals, calls and counts (issue 87)
# ---------------------------------------------------------------------------
#
# A count kind states no peak and no annual energy: the counts are the scale.
# Its series is stored like any energy-scaled shape (``per_unit_mean`` with
# ``scale_mw`` = the source year's mean), so apply, growth and refine treat it
# as they treat the shapes above. The inputs stay in ``meta.params``; the
# same inputs give the same series, a random spread by its recorded seed.

#: Rows a log may have (it is stored beside the series).
MAX_LOG_ROWS = 100_000
_ROWS_SHOWN = 5

COUNT_NOTES = (
    "Energy is calculated by the hour. The connection and the chargers are "
    "judged by the peak inside the hour, which stands beside the hourly value.",
    "Supply reliability is judged by the hourly energy; the peak inside an "
    "hour is not in it.",
    "On steps longer than an hour the plan sees the mean of the step.",
    "A sum of the peaks inside an hour of several needs is an upper value: "
    "they do not fall on the same moment.",
)

PLUG_NOTE = ("kWh per km is at the plug: the charging loss is included (the "
             "vehicle's own use per km is about a tenth lower).")

_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?(Z|[+-]\d{2}:?\d{2})?")
_HHMM = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")


def _clock_h(raw: Any, what: str) -> float:
    """``HH:MM`` as hours of the day."""
    m = _HHMM.fullmatch(raw.strip()) if isinstance(raw, str) else None
    if m is None:
        raise InvalidArchetypeParamsError(f"{what} must be a time HH:MM, got {raw!r:.40}")
    return int(m.group(1)) + int(m.group(2)) / 60.0


def _rows(rows: list[int] | tuple[int, ...]) -> str:
    """The first few rows at fault (counted from 1) and how many there are."""
    shown = ", ".join(str(r + 1) for r in rows[:_ROWS_SHOWN])
    more = f" and {len(rows) - _ROWS_SHOWN} more" if len(rows) > _ROWS_SHOWN else ""
    return f"row {shown}{more} ({len(rows)} in all)"


class _Days:
    """The local days of the source year and how the site runs on each."""

    def __init__(self, year: int, holidays: Any):
        self.dates = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
        dow = self.dates.dayofweek.to_numpy()
        holiday = np.isin(np.asarray(self.dates.strftime("%m-%d")),
                          _holidays(holidays, year))
        self.saturday = (dow == 5) & ~holiday
        self.sunday = (dow == 6) | holiday

    def factors(self, p: Mapping[str, Any]) -> np.ndarray:
        """The share of the daily number on each day."""
        out = np.ones(len(self.dates))
        out[self.saturday] = _num(p, "saturday_factor", 0.0, 10.0)
        out[self.sunday] = _num(p, "sunday_factor", 0.0, 10.0)
        return out


def _whole_per_day(per_day: np.ndarray) -> np.ndarray:
    """Whole numbers a day from numbers that need not be whole: the rest is
    carried to the next day, so the year adds up (7.5 a day gives 7, 8, 7 …)."""
    done = np.floor(np.cumsum(per_day) + 0.5 + 1e-9)
    return np.diff(done, prepend=0.0).astype(np.int64)


def _year_hours(local: pd.DatetimeIndex, timezone: str | None, year: int,
                n_hours: int) -> np.ndarray:
    """Local wall-clock moments as hours from the source year's first UTC
    hour. A moment in the hour that daylight saving skips moves one hour on;
    one in the doubled hour takes its first pass. A local moment that falls
    outside the UTC year is carried round (the year repeats)."""
    if timezone:
        try:
            utc = local.tz_localize(timezone, nonexistent=pd.Timedelta(hours=1),
                                    ambiguous=np.ones(len(local), dtype=bool)
                                    ).tz_convert("UTC").tz_localize(None)
        except Exception:  # noqa: BLE001 — as in `_Clock`
            raise InvalidArchetypeParamsError(
                f"timezone {timezone!r:.40} is not an IANA zone") from None
    else:
        utc = local
    hours = (utc - pd.Timestamp(f"{year}-01-01")) / pd.Timedelta(hours=1)
    out = np.mod(np.asarray(hours, dtype=float), n_hours)
    out[out >= n_hours] = 0.0
    return out


def _count(p: Mapping[str, Any], key: str, hi: float) -> float:
    v = _num(p, key, 0.0, hi)
    if v == 0.0:
        raise InvalidArchetypeParamsError(f"{key} must be above 0")
    return v


def _whole(p: Mapping[str, Any], key: str, hi: int) -> int | None:
    raw = p[key]
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or not 1 <= raw <= hi:
        raise InvalidArchetypeParamsError(
            f"{key} must be a whole number from 1 to {hi}, got {raw!r:.40}")
    return raw


def _check_spread(p: Mapping[str, Any]) -> None:
    if p["spread"] not in ("even", "random"):
        raise InvalidArchetypeParamsError(
            f"spread must be even or random, got {p['spread']!r:.40}")


def _even_share(whole: np.ndarray) -> np.ndarray:
    """For groups of ``whole`` members each, every member's place in its
    group as a share of the span: the middle of the group's equal parts."""
    nth = np.arange(int(whole.sum())) - np.repeat(np.cumsum(whole) - whole, whole)
    return (nth + 0.5) / np.repeat(whole, whole)


def _slot_arrivals(days: _Days, p: Mapping[str, Any]) -> tuple[pd.DatetimeIndex, int]:
    """``arrivals``: a list of {time, count}; each line comes every day."""
    lines = p["arrivals"]
    if not isinstance(lines, (list, tuple)) or not 1 <= len(lines) <= 24 * 60:
        raise InvalidArchetypeParamsError(
            "arrivals must be a list of lines {time: HH:MM, count: number a day}")
    factors = days.factors(p)
    clocks, numbers = [], []
    for k, line in enumerate(lines):
        if not isinstance(line, Mapping) or set(line) != {"time", "count"}:
            raise InvalidArchetypeParamsError(
                f"arrivals line {k + 1} must be {{time: HH:MM, count: number a day}}")
        clocks.append(_clock_h(line["time"], f"arrivals line {k + 1}: time"))
        numbers.append(_count(line, "count", MAX_EVENTS))
    if sum(numbers) * float(factors.sum()) > MAX_EVENTS:
        raise InvalidArchetypeParamsError(
            f"these arrivals are more than {MAX_EVENTS} stops a year")
    # One carry for the site (day by day, line by line): the lines together
    # give the year's number, also when no line alone reaches one a day.
    whole = _whole_per_day(np.outer(factors, numbers).ravel()).reshape(len(factors), -1)
    stamps = [np.repeat(days.dates.to_numpy(), whole[:, k])
              + np.timedelta64(round(clock * 60), "m")
              for k, clock in enumerate(clocks)]
    return pd.DatetimeIndex(np.concatenate(stamps)), 0


def _window_arrivals(days: _Days, p: Mapping[str, Any], seed: int
                     ) -> tuple[pd.DatetimeIndex, int]:
    """``window``: ``per_day`` arrivals between two times of the day, spread
    evenly or at random (by the recorded seed)."""
    window = p["window"]
    if not isinstance(window, Mapping) or set(window) != {"from", "to"}:
        raise InvalidArchetypeParamsError("window must be {from: HH:MM, to: HH:MM}")
    if p["per_day"] is None:
        raise InvalidArchetypeParamsError("a window needs per_day, the number a day")
    start = _clock_h(window["from"], "window from")
    length = (_clock_h(window["to"], "window to") - start) % 24.0
    if length == 0.0:
        raise InvalidArchetypeParamsError(
            "window from and to are the same time; for one time of the day "
            "state arrivals")
    factors = days.factors(p)
    per_day = _count(p, "per_day", MAX_EVENTS)
    if per_day * float(factors.sum()) > MAX_EVENTS:
        raise InvalidArchetypeParamsError(
            f"per_day gives more than {MAX_EVENTS} stops a year")
    whole = _whole_per_day(per_day * factors)
    total = int(whole.sum())
    if p["spread"] == "random":
        share = _uniforms(seed, total)
    else:
        share = _even_share(whole)   # over each day's window
    minutes = (start + share * length) * 60.0
    stamps = (np.repeat(days.dates.to_numpy(), whole)
              + (minutes * 60e9).astype("timedelta64[ns]"))
    return pd.DatetimeIndex(stamps), 1 if p["spread"] == "random" else 0


def _stamp(raw: Any, timezone: str | None):
    """A row's time as (the moment on the site's clock, the moment in UTC if
    the row states its offset, else NaT); (NaT, NaT) when it is no time."""
    try:
        # A full date and time only: "today" or "06:00" would give another
        # series on another day.
        ts = pd.Timestamp(raw) if isinstance(raw, str) and _STAMP.fullmatch(raw) else pd.NaT
    except (ValueError, TypeError, OverflowError):
        ts = pd.NaT
    if ts is pd.NaT or ts.tzinfo is None:
        return ts, pd.NaT
    return (ts.tz_convert(timezone or "UTC").tz_localize(None),
            ts.tz_convert("UTC").tz_localize(None))


def _stamp_hours(local: list, moment: list, timezone: str | None, year: int,
                 n_hours: int) -> np.ndarray:
    """`_stamp` results as hours of the year. A row that states its offset
    keeps its moment (the doubled hour of daylight saving has two); the
    site's clock only says which year it is in."""
    hours = _year_hours(pd.DatetimeIndex(local), timezone, year, n_hours)
    stated = pd.DatetimeIndex(moment)
    has = ~stated.isna()
    if has.any():
        hours[has] = _year_hours(stated[has], None, year, n_hours)
    return hours


def _log_arrivals(p: Mapping[str, Any], timezone: str | None, year: int,
                  n_hours: int) -> tuple[np.ndarray, np.ndarray]:
    """``log``: one arrival per row, a timestamp or {time, km}. A timestamp
    with an offset is that moment; without one it is on the site's clock.
    Returns each row's hour of the year and its km (NaN: the common ``km``)."""
    rows = p["log"]
    if not isinstance(rows, (list, tuple)) or not rows:
        raise InvalidArchetypeParamsError(
            "log must be a list of arrival times, or of rows {time, km}")
    if len(rows) > MAX_LOG_ROWS:
        raise InvalidArchetypeParamsError(
            f"the log has {len(rows)} rows; at most {MAX_LOG_ROWS} are taken")
    local, moment, km, bad, bad_km, outside = [], [], [], [], [], []
    for k, row in enumerate(rows):
        raw, dist = row, float("nan")
        if isinstance(row, Mapping):
            raw = row.get("time")
            if set(row) - {"time", "km"}:
                bad.append(k)
                continue
            if row.get("km") is not None:
                try:
                    dist = _num(row, "km", 0.0, 5000.0)
                except InvalidArchetypeParamsError:
                    bad_km.append(k)
                    continue
        ts, fixed = _stamp(raw, timezone)
        if ts is pd.NaT:
            bad.append(k)
            continue
        if ts.year != year:
            outside.append(k)
            continue
        local.append(ts)
        moment.append(fixed)
        km.append(dist)
    for rows_at_fault, why in (
            (bad, "is not an arrival time (YYYY-MM-DD HH:MM) or a row {time, km}"),
            (bad_km, "has a km that is not a number from 0 to 5000"),
            (outside, f"is not in the source year {year}")):
        if rows_at_fault:
            raise InvalidArchetypeParamsError(f"log {_rows(rows_at_fault)} {why}")
    return _stamp_hours(local, moment, timezone, year, n_hours), np.asarray(km, dtype=float)


class _Need(NamedTuple):
    """What a count kind gives `_count_series`: events for the generic part,
    or (``direct``) the hourly MWh and the peak inside each hour themselves."""

    counted: dict[str, Any]
    events: Any = None
    places: int | None = None
    way: str = "spread"
    seeded: bool = False
    rows: str = ""                    # what an event is in the caller's list
    peak_mw: np.ndarray | None = None  # per event: the power while it is supplied
    direct: tuple[np.ndarray, np.ndarray] | None = None


def _vehicles(p: dict[str, Any], year: int, n_hours: int):
    """Vehicles that come, stay and charge: events and what the year counts."""
    given = [k for k in ("arrivals", "log", "window") if p[k] is not None]
    if len(given) != 1:
        raise InvalidArchetypeParamsError(
            "state the arrivals in exactly one way: arrivals (times and numbers "
            "a day), log (one row per arrival) or window (per_day between two times)")
    if given != ["window"] and p["per_day"] is not None:
        raise InvalidArchetypeParamsError(
            "per_day goes with a window; arrivals and log carry their own numbers")
    _check_spread(p)
    if given != ["window"] and p["spread"] != "even":
        raise InvalidArchetypeParamsError("spread goes with a window")
    days = _Days(year, p["holidays"])
    by_day = days.factors(p)
    if given == ["log"] and (p["holidays"] or not (by_day == 1.0).all()):
        raise InvalidArchetypeParamsError(
            "a log carries its own days: holidays, saturday_factor and "
            "sunday_factor do not go with it")
    if p["charging"] == "cheap_hours":
        raise InvalidArchetypeParamsError(
            "charging in cheap hours by a price comes later; "
            "take on_arrival or spread")
    if p["charging"] not in load_events.WAYS:
        raise InvalidArchetypeParamsError(
            f"charging must be on_arrival or spread, got {p['charging']!r:.40}")
    per_stop = p["kwh_per_stop"] is not None
    if per_stop == (p["kwh_per_km"] is not None) or (per_stop and p["km"] is not None):
        raise InvalidArchetypeParamsError(
            "state the energy of a stop as km and kwh_per_km, or as kwh_per_stop")
    for key in ("stay_h", "charger_kw"):
        if p[key] is None:
            raise InvalidArchetypeParamsError(f"vehicles need {key}")
    stay = _num(p, "stay_h", 0.0, float(n_hours))
    charger_mw = _count(p, "charger_kw", 100_000.0) / 1000.0
    places = _whole(p, "places", MAX_EVENTS)

    row_km = None
    if given == ["log"]:
        hours, row_km = _log_arrivals(p, p["timezone"], year, n_hours)
        seeded = 0
    else:
        local, seeded = (_slot_arrivals(days, p) if given == ["arrivals"]
                         else _window_arrivals(days, p, int(p["seed"])))
        hours = _year_hours(local, p["timezone"], year, n_hours)
    if not len(hours):
        raise InvalidArchetypeParamsError("these numbers give no arrival in the year")

    if per_stop:
        kwh = np.full(len(hours), _num(p, "kwh_per_stop", 0.0, 1e6))
    else:
        rate = _num(p, "kwh_per_km", 0.0, 100.0)
        km = np.full(len(hours), np.nan) if row_km is None else row_km
        if np.isnan(km).any():
            if p["km"] is None:
                raise InvalidArchetypeParamsError(
                    "state km (the distance per stop), or a km in every log row")
            km = np.where(np.isnan(km), _num(p, "km", 0.0, 5000.0), km)
        kwh = km * rate
    events = load_events.make_events(hours, stay, kwh / 1000.0, charger_mw)
    counted = {"notes": [] if per_stop else [PLUG_NOTE],
               "stops_per_year": int(len(hours)),
               # an exactly rounded sum: the order of the rows changes nothing
               "energy_per_stop_kwh": math.fsum(kwh) / len(kwh)}
    return _Need(counted, events, places, p["charging"], bool(seeded),
                 "log" if given == ["log"] else "")


#: Classes of ships a site may name.
MAX_CLASSES = 50


def _calls(p: Mapping[str, Any], year: int, n_hours: int, own: tuple[str, ...]):
    """Calls at a berth, for ships and for the cranes that work them: each
    call's hour of the year, its stay and its class's values (``own``).

    ``classes`` names the ship classes ({name: {stay_h, …, per_year}}). The
    calls are a list (``calls``: rows {time, class}, a row may state its own
    stay_h) or each class's number a year, spread over the year evenly or at
    random (by the recorded seed)."""
    classes = p["classes"]
    if not isinstance(classes, Mapping) or not 1 <= len(classes) <= MAX_CLASSES:
        raise InvalidArchetypeParamsError(
            f"classes must name 1 to {MAX_CLASSES} ship classes: "
            f"{{name: {{{', '.join(('stay_h', *own))}}}}}")
    listed = p["calls"] is not None
    names, table = [], {k: [] for k in ("stay_h", *own, "per_year")}
    for name, row in classes.items():
        short = str(name)[:40]
        allowed = {"stay_h", *own} | (set() if listed else {"per_year"})
        if not isinstance(name, str) or not 1 <= len(name) <= 40:
            raise InvalidArchetypeParamsError(
                f"a class name must be 1 to 40 characters, got {short}")
        if not isinstance(row, Mapping) or set(row) != allowed:
            raise InvalidArchetypeParamsError(
                f"class {short} must state {', '.join(sorted(allowed))}"
                + (" (the list of calls gives the numbers)" if listed else ""))
        names.append(name)
        for key in allowed:
            try:
                value = _count(row, key, 1e7 if key in own or key == "per_year"
                               else float(n_hours))
            except InvalidArchetypeParamsError as exc:
                raise InvalidArchetypeParamsError(f"class {short}: {exc.public}") from None
            table[key].append(value)
    _check_spread(p)
    if listed:
        if p["spread"] != "even":
            raise InvalidArchetypeParamsError("spread goes with numbers a year, not a list")
        rows = p["calls"]
        if not isinstance(rows, (list, tuple)) or not rows:
            raise InvalidArchetypeParamsError(
                "calls must be a list of rows {time, class}")
        if len(rows) > MAX_LOG_ROWS:
            raise InvalidArchetypeParamsError(
                f"the list has {len(rows)} calls; at most {MAX_LOG_ROWS} are taken")
        local, moment, which, stay, bad, outside = [], [], [], [], [], []
        for k, row in enumerate(rows):
            ok = (isinstance(row, Mapping) and {"time", "class"} <= set(row)
                  and set(row) <= {"time", "class", "stay_h"}
                  and isinstance(row["class"], str) and row["class"] in classes)
            ts, fixed = _stamp(row.get("time"), p["timezone"]) if ok else (pd.NaT, pd.NaT)
            own_stay = float("nan")
            if ok and row.get("stay_h") is not None:
                try:
                    own_stay = _count(row, "stay_h", float(n_hours))
                except InvalidArchetypeParamsError:
                    ts = pd.NaT
            if ts is pd.NaT:
                bad.append(k)
                continue
            if ts.year != year:
                outside.append(k)
                continue
            local.append(ts)
            moment.append(fixed)
            which.append(names.index(row["class"]))
            stay.append(own_stay)
        for at_fault, why in (
                (bad, "is not {time: YYYY-MM-DD HH:MM, class: one of the classes} "
                      "(with its own stay_h above 0 if stated)"),
                (outside, f"is not in the source year {year}")):
            if at_fault:
                raise InvalidArchetypeParamsError(f"calls {_rows(at_fault)} {why}")
        which = np.asarray(which, dtype=np.int64)
        hours = _stamp_hours(local, moment, p["timezone"], year, n_hours)
        stay = np.where(np.isnan(stay), np.asarray(table["stay_h"])[which], stay)
        seeded = False
    else:
        if sum(table["per_year"]) > MAX_EVENTS:
            raise InvalidArchetypeParamsError(
                f"these classes are more than {MAX_EVENTS} calls a year")
        whole = np.floor(np.asarray(table["per_year"]) + 0.5 + 1e-9).astype(np.int64)
        which = np.repeat(np.arange(len(names)), whole)
        if not len(which):
            raise InvalidArchetypeParamsError("these numbers give no call in the year")
        seeded = p["spread"] == "random"
        if seeded:
            share = _uniforms(int(p["seed"]), len(which))
        else:
            # All calls at equal distances over the year, the classes mixed
            # by each call's place within its class (same place: class order),
            # so two classes never arrive in the same minute.
            which = which[np.lexsort((which, _even_share(whole)))]
            share = (np.arange(len(which)) + 0.5) / len(which)
        hours = np.minimum(share * n_hours, np.nextafter(float(n_hours), 0.0))
        stay = np.asarray(table["stay_h"])[which]
    values = {key: np.asarray(table[key])[which] for key in own}
    per_class = {name: int(c) for name, c in
                 zip(names, np.bincount(which, minlength=len(names)))}
    return hours, stay, values, per_class, seeded, "calls" if listed else ""


def _ship_calls(p: dict[str, Any], year: int, n_hours: int):
    """Ships at berth on shore power: each call draws its class's power for
    its stay, less the time without shore power at both ends."""
    for key in ("connect_h", "disconnect_h"):
        if p[key] is None:
            raise InvalidArchetypeParamsError(
                f"ship calls need {key}, the time without shore power "
                f"at the {'start' if key == 'connect_h' else 'end'} of a stay (0 if none)")
    lead = _num(p, "connect_h", 0.0, float(n_hours))
    tail = _num(p, "disconnect_h", 0.0, float(n_hours))
    berths = _whole(p, "berths", MAX_EVENTS)
    hours, stay, values, per_class, seeded, rows = _calls(p, year, n_hours, ("mw",))
    short = stay <= lead + tail
    if short.any():
        raise InvalidArchetypeParamsError(
            f"a stay must be longer than the {lead + tail:g} h without shore power"
            + (f" (calls {_rows(np.flatnonzero(short).tolist())})" if rows else ""))
    events = load_events.make_events(hours, stay, values["mw"] * (stay - lead - tail),
                                     values["mw"], lead, tail)
    return _Need({"calls_per_year": int(len(hours)), "calls_per_class": per_class},
                 events, berths, "spread", seeded, rows)


def _cranes(p: dict[str, Any], year: int, n_hours: int):
    """Quay cranes working the calls: moves × kWh per move, less the part
    fed back, over the stay. The part fed back lowers the energy, not the
    peak: that is every crane on the call at its power."""
    for key in ("kwh_per_move", "cranes", "crane_kw"):
        if p[key] is None:
            raise InvalidArchetypeParamsError(f"cranes need {key}")
    per_move = _count(p, "kwh_per_move", 1000.0)
    share = _num(p, "fed_back_share", 0.0, 1.0, hi_open=True)
    cranes = _whole(p, "cranes", 1000)
    crane_mw = cranes * _count(p, "crane_kw", 100_000.0) / 1000.0
    berths = _whole(p, "berths", MAX_EVENTS)
    hours, stay, values, per_class, seeded, rows = _calls(p, year, n_hours, ("moves",))
    gross = values["moves"] * per_move / 1000.0
    over = gross > crane_mw * stay * (1.0 + 1e-9)
    if over.any():
        worst = int(np.argmax(np.where(over, gross / stay, -np.inf)))
        raise InvalidArchetypeParamsError(
            f"the moves of a call need {gross[worst]:,.3f} MWh, and {cranes} crane(s) "
            f"give {crane_mw * stay[worst]:,.3f} MWh in its {stay[worst]:g} h"
            + (f" (calls {_rows(np.flatnonzero(over).tolist())})" if rows else ""))
    events = load_events.make_events(hours, stay, gross * (1.0 - share), crane_mw)
    counted = {"calls_per_year": int(len(hours)), "calls_per_class": per_class,
               "moves_per_year": math.fsum(values["moves"]),
               "notes": ["The part fed back lowers the energy, not the peak inside "
                         "the hour: that is every crane on a call at its power."]}
    return _Need(counted, events, berths, "spread", seeded, rows,
                 peak_mw=np.full(len(hours), crane_mw))


def _reefers(p: dict[str, Any], year: int, n_hours: int):
    """Reefer plugs in use: plugs × mean kW, higher in summer; the peak
    inside the hour is every plug at its largest kW."""
    for key in ("plugs_in_use", "kw_per_plug", "kw_per_plug_max"):
        if p[key] is None:
            raise InvalidArchetypeParamsError(f"reefers need {key}")
    plugs = _count(p, "plugs_in_use", 1e6)
    mean_kw = _count(p, "kw_per_plug", 1000.0)
    factor = _num(p, "summer_factor", 1.0, 5.0)
    most_kw = _num(p, "kw_per_plug_max", 0.0, 1000.0)
    if most_kw < mean_kw * factor * (1.0 - 1e-9):
        raise InvalidArchetypeParamsError(
            f"kw_per_plug_max ({most_kw:g}) is under the summer mean "
            f"({mean_kw * factor:g} = kw_per_plug × summer_factor)")
    doy = np.arange(n_hours) // 24 + 1.0
    # kw_per_plug in mid-winter, × summer_factor on the peak day
    season = 1.0 + (factor - 1.0) * 0.5 * (
        1.0 + np.cos(_TWO_PI * (doy - _num(p, "ambient_peak_day", 1.0, 366.0)) / 365.0))
    hourly = plugs * mean_kw / 1000.0 * season
    return _Need({"plugs_in_use": plugs}, direct=(
        hourly, np.full(n_hours, plugs * most_kw / 1000.0)))


#: count kind -> (its events, its own parameter defaults). ``None`` = not stated.
COUNT_KINDS: dict[str, tuple[Callable, dict[str, Any]]] = {
    "vehicles": (_vehicles, {
        # How they arrive: exactly one of the three.
        "arrivals": None, "log": None, "window": None, "holidays": [],
        "per_day": None, "spread": "even",
        "saturday_factor": 1.0, "sunday_factor": 1.0,
        "stay_h": None,
        # Energy per stop. kwh_per_km is at the plug: charging loss included
        # (the vehicle's own use per km is about a tenth lower).
        "km": None, "kwh_per_km": None, "kwh_per_stop": None,
        "charger_kw": None,
        "places": None,          # chargers; unset = one for every vehicle
        "charging": "on_arrival",
    }),
    "ship_calls": (_ship_calls, {
        # {class: {mw, stay_h, per_year}}; with a list of calls no per_year
        "classes": None, "calls": None, "spread": "even",
        "berths": None,          # unset = a berth for every ship
        # Hours without shore power at the start and at the end of a stay.
        "connect_h": None, "disconnect_h": None,
    }),
    "cranes": (_cranes, {
        # {class: {moves, stay_h, per_year}}: moves per call
        "classes": None, "calls": None, "spread": "even", "berths": None,
        "kwh_per_move": None, "fed_back_share": 0.0,
        "cranes": None,          # cranes on one call
        "crane_kw": None,        # one crane's power
    }),
    "reefers": (_reefers, {
        "plugs_in_use": None,
        "kw_per_plug": None,      # mean of a plug in use, in mid-winter
        "kw_per_plug_max": None,  # the largest a plug draws
        "summer_factor": 1.0,     # the mean on the summer peak day against mid-winter
        # day of year of the summer peak: 200 north, 17 south (as `_AMBIENT`)
        "ambient_peak_day": 200,
    }),
}

_COUNT_COMMON = {"timezone": None, "seed": None}


#: a mean load below this (1 mW) is no load: dividing by it gives figures that
#: cannot be stored
_MIN_MEAN_MW = 1e-9


def _count_series(kind: str, params: Mapping[str, Any], year: int):
    """A count kind's resolved inputs, hourly MW and peak inside each hour."""
    allowed = resolve_defaults(kind)
    unknown = sorted(set(params) - set(allowed))
    if unknown:
        scale = [k for k in unknown if k in ("peak_mw", "annual_mwh")]
        named = ", ".join(str(k)[:40] for k in unknown[:_ROWS_SHOWN])
        if len(unknown) > _ROWS_SHOWN:
            named += f" and {len(unknown) - _ROWS_SHOWN} more"
        raise InvalidArchetypeParamsError(
            f"{kind} does not take {named}"
            + ("; its counts give the peak and the energy" if scale else "")
            + f"; it takes {', '.join(sorted(allowed))}")
    p = {**allowed, **dict(params)}
    seed = p["seed"]
    if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int)
                             or not 0 <= seed < 2**63):
        raise InvalidArchetypeParamsError(
            f"seed must be a whole number from 0 to 2^63 - 1, got {seed!r:.40}")
    if not 1900 <= int(year) <= 2200:
        raise InvalidArchetypeParamsError(
            f"the source year must be from 1900 to 2200, got {int(year)}")
    zone = p["timezone"]
    if zone is not None:
        try:
            if not isinstance(zone, str):
                raise TypeError(zone)
            pd.Timestamp("2000-01-01", tz=zone)
        except Exception:  # noqa: BLE001 — as in `_Clock`
            raise InvalidArchetypeParamsError(
                f"timezone {zone!r:.40} is not an IANA zone") from None
    if seed is None:
        # Ships and the cranes that work them draw the same timetable.
        drawn = "calls" if kind in ("ship_calls", "cranes") else kind
        p["seed"] = zlib.crc32(f"{drawn}|{year}".encode())
    idx = pd.date_range(f"{year}-01-01T00:00", f"{year}-12-31T23:00", freq="h")
    need = COUNT_KINDS[kind][0](p, int(year), len(idx))
    counted = dict(need.counted)
    if need.direct is not None:
        out = load_events.Supplied(*need.direct, np.zeros(0), 0, 0.0)
        counted["energy_mwh"] = math.fsum(out.hourly_mwh)
    else:
        events = need.events
        try:
            out = load_events.supply(events, len(idx), places=need.places, way=need.way)
            if need.peak_mw is not None:
                # The power while supplied, whatever the energy: the same
                # stays, each drawing its full power for its supply time.
                window = events.stay_h - events.lead_h - events.tail_h
                full = load_events.supply(
                    events._replace(energy_mwh=need.peak_mw * window, max_mw=need.peak_mw),
                    len(idx), places=need.places, way="spread")
                out = out._replace(peak_mw=np.maximum(full.peak_mw, out.hourly_mwh))
        except load_events.EventsError as exc:
            rows = f" ({need.rows} {_rows(exc.rows)})" if exc.rows and need.rows else ""
            raise InvalidArchetypeParamsError(f"{kind}: {exc.public}{rows}") from None
        counted.update(energy_mwh=math.fsum(events.energy_mwh), waited=out.waited,
                       leave_late=out.waited, longest_wait_h=out.longest_wait_h)
    if not need.seeded and seed is None:
        p["seed"] = None   # no draw was made: nothing to record
    # the mean, not the sum: it is what the series is divided by, and so is the
    # peak inside the hour, which must stay a number
    mean = float(out.hourly_mwh.mean())
    peak = float(np.max(out.peak_mw))
    if not math.isfinite(mean) or not math.isfinite(peak):
        raise InvalidArchetypeParamsError(
            f"{kind}: these counts give a load that is not a finite number")
    if not mean >= _MIN_MEAN_MW or not math.isfinite(peak / mean):
        raise InvalidArchetypeParamsError(f"{kind}: these counts take no energy")
    counted["notes"] = [*COUNT_NOTES, *counted.pop("notes", [])]
    return p, idx, out, counted


def count_peaks(kind: str, params: Mapping[str, Any], year: int,
                scale_mw: float | None = None) -> pd.DataFrame:
    """A count kind's hourly MW and the peak inside each hour (``mw``,
    ``peak_within_hour_mw``), made again from the stored inputs. With the
    stored series' present ``scale_mw`` both follow a growth or a scaling."""
    if kind not in COUNT_KINDS:
        raise UnknownArchetypeError(
            f"{str(kind)[:40]} is not a need made from counts; these are: "
            f"{', '.join(COUNT_KINDS)}")
    _, idx, out, _ = _count_series(kind, params, year)
    factor = 1.0 if scale_mw is None else float(scale_mw) / float(out.hourly_mwh.mean())
    return pd.DataFrame({"mw": out.hourly_mwh * factor,
                         "peak_within_hour_mw": out.peak_mw * factor}, index=idx)


#: Inputs that are rows (stored beside the series; shortened in an answer).
_ROW_PARAMS = ("log", "calls")


def answer_record(record: Mapping[str, Any]) -> Mapping[str, Any]:
    """``record`` as an answer may carry it: a count kind's rows (a gate log
    can have 100,000) are given as their number and the first few. The stored
    record keeps them all; the series is made again from that one."""
    params = record.get("params")
    if record.get("archetype") not in COUNT_KINDS or not isinstance(params, Mapping):
        return record
    cut = {key: {"rows": len(rows), "first": list(rows[:_ROWS_SHOWN])}
           for key in _ROW_PARAMS
           if isinstance(rows := params.get(key), (list, tuple)) and len(rows) > _ROWS_SHOWN}
    return {**record, "params": {**params, **cut}} if cut else record


def _count_frame(ids: list[str], kind: str, params: Mapping[str, Any],
                 year: int) -> tuple[pd.DataFrame, dict[str, Any]]:
    if len(ids) != 1:
        raise InvalidArchetypeParamsError(
            f"{kind} describes one site's counts: name one load, not {len(ids)} "
            "(each would get all of the energy)")
    p, idx, out, counted = _count_series(kind, params, year)
    mean = float(out.hourly_mwh.mean())
    at = int(np.argmax(out.peak_mw))
    frame = pd.DataFrame({ids[0]: out.hourly_mwh / mean}, index=idx)
    meta = {"archetype": kind, "preset": "custom",
            "params": {k: v for k, v in p.items() if v is not None and v != []},
            "unit": "per_unit_mean", "per_unit_mean_of": "source_year",
            "scale_mw": mean, "provenance": PROVENANCE,
            "source_time_basis": (f"UTC (from {p['timezone']} wall clock)"
                                  if p["timezone"]
                                  else "UTC (assumed; site clock unknown)"),
            # Per unit of the mean, as the series is: times the present
            # scale_mw they are MW, also after a growth or a scaling.
            "counts": {**counted,
                       "peak_hourly_per_unit": float(out.hourly_mwh.max()) / mean,
                       "peak_within_hour_per_unit": float(out.peak_mw[at]) / mean,
                       "peak_within_hour_at": idx[at].isoformat()}}
    return frame, meta


def generate_frame(ids: list[str], archetype: str, params: Mapping[str, Any],
                   year: int) -> tuple[pd.DataFrame, dict[str, Any]]:
    """One normalised hourly column per load id over ``year``, and the meta
    the engine merges (archetype, resolved params, unit and scale)."""
    if archetype in COUNT_KINDS:
        return _count_frame(ids, archetype, params, year)
    p = resolve_params(archetype, params)
    idx = pd.date_range(f"{year}-01-01T00:00", f"{year}-12-31T23:00", freq="h")
    info = _set_info(str(p["profile_id"])) if archetype == "library" else None
    if info is not None and not p["timezone"]:
        raise InvalidArchetypeParamsError(
            f"{p['profile_id']} is a modelled shape on a local standard-time clock; "
            "state the site's IANA timezone")
    clock = _Clock(idx, p["timezone"], p["holidays"], int(year),
                   standard_time=info is not None)
    shape_fn, _ = ARCHETYPES[archetype]
    raw = np.asarray(shape_fn(clock, p, idx), dtype=float)
    season = float(p["seasonal_amplitude"])
    if season:
        # Winter-peaking, as most European demand is.
        raw = raw * (1.0 + season * np.cos(_TWO_PI * (clock.doy - 15.0) / 365.0))
    if not (np.isfinite(raw).all() and (raw >= 0).all() and raw.max() > 0):
        raise InvalidArchetypeParamsError(
            f"{archetype}: these parameters give no positive load")

    # A stated peak normalises each column to peak 1; a stated annual energy
    # to a source-year mean of 1, so every load holds that energy exactly,
    # noise or not.
    by_peak = p["peak_mw"] is not None
    if float(p["noise"]) > 0 and p["seed"] is None:
        p["seed"] = zlib.crc32(f"{archetype}|{year}".encode())
    cols: dict[str, np.ndarray] = {}
    for load_id in ids:
        v = raw
        if float(p["noise"]) > 0:
            seed = (int(p["seed"]) * 1_000_003 + zlib.crc32(load_id.encode())) % (2**63)
            v = np.clip(raw * (1.0 + float(p["noise"]) * _normals(seed, len(raw))), 0.0, None)
        cols[load_id] = v / (v.max() if by_peak else v.mean())
    frame = pd.DataFrame(cols, index=idx)

    if by_peak:
        unit, scale = "per_unit_peak", float(p["peak_mw"])
    else:
        unit, scale = "per_unit_mean", float(p["annual_mwh"]) / len(idx)
    stored = {k: v for k, v in p.items() if v is not None and v != []}
    meta = {"archetype": archetype, "preset": p["preset"] or "custom",
            "params": stored, "unit": unit, "scale_mw": scale,
            **({} if by_peak else {"per_unit_mean_of": "source_year"}),
            "provenance": info["provenance"] if info else PROVENANCE,
            # The series is on UTC hours (apply's contract); this says how the
            # working hours were placed. `time_basis` itself is apply's to
            # record: the snapshots' basis it mapped with.
            "source_time_basis": (f"UTC (from {p['timezone']} wall clock)"
                                  if p["timezone"]
                                  else "UTC (assumed; site clock unknown)")}
    if archetype == "library":
        meta["library_profile"] = str(p["profile_id"])
        if info is not None:
            meta.update(_library_meta(info, str(p["profile_id"]), str(p["timezone"])))
    return frame, meta
