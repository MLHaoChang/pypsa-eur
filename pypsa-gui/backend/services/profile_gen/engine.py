"""Engine interface for the renewable profile generator.

Spec: docs/superpowers/specs/2026-10-17-renewable-profile-generator-spec.md
Plan: docs/superpowers/plans/2026-10-17-renewable-profile-generator.md

One entry point — `generate_profile` — over a source registry. Task 1 ships
the `synthetic` source only; Task 3 registers `atlite`. Adding a source is
registering a callable, never editing call sites.

Determinism contract: for a fixed `now`, identical inputs produce a
byte-identical `ProfileResult.series` (and identical meta). The synthetic
source achieves this by deriving every random number from a seeded
PCG64 raw-integer stream (see synthetic.py).
"""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass
from typing import Any
from collections.abc import Callable, Iterable, Mapping

import pandas as pd

from services.profile_gen import synthetic

# ---------------------------------------------------------------------------
# Typed errors — every refusal at the engine boundary is one of these, so the
# router/chat layers can map them to 422s and readable chat messages.
# ---------------------------------------------------------------------------


class ProfileGenError(Exception):
    """Base class for all typed profile-generation refusals.

    ``public`` is the sentence a caller may see (`refusals.public_message`):
    the one the refusal was raised with, which we author. Raised with no
    sentence, it has none and the caller sees only the type.
    """

    def __init__(self, *args):
        super().__init__(*args)
        self.public: str | None = args[0] if args and isinstance(args[0], str) else None


class UnsupportedTechnologyError(ProfileGenError):
    """Carrier/technology is not one the engine can generate (wind, solar)."""


class UnknownSourceError(ProfileGenError):
    """Requested source is not registered in the engine."""


class InvalidCoordinatesError(ProfileGenError):
    """A point is malformed, duplicated, or outside lon/lat ranges."""


class AtliteNotInstalledError(ProfileGenError):
    """The atlite source was requested but atlite is not installed in this
    environment (optional dependency — the synthetic source works without
    it)."""


class UnsupportedResolutionError(ProfileGenError):
    """Requested output resolution is not one the engine can produce
    (hourly, daily, weekly — the guided-chat ruling D4=B dropped annual:
    an annual mean is a scalar, not a profile)."""


SUPPORTED_TECHNOLOGIES = ("wind", "solar")

# Output resolutions. Aggregation happens AFTER the source produces its
# hourly frame (ruling D1=A: sources stay hourly-only; coarser resolutions
# are means over the hour), so every source gets them for free.
RESOLUTIONS = ("hourly", "daily", "weekly")


def _aggregate(frame: pd.DataFrame, resolution: str) -> pd.DataFrame:
    """Aggregate an hourly frame to the requested resolution (means).

    - daily: calendar-day means (365/366 rows, midnight labels);
    - weekly: week means, W-MON — the week runs Monday 00:00 to Sunday
      23:00 and carries its Monday's label. A year yields 52 or 53 rows;
      the first label can fall in the previous December (2023 → 53 rows,
      first label 2022-12-26). The apply path upsamples weekly by
      step-hold and refuses cross-year targets (ruling: weeks do not
      align across years).
    """
    if resolution == "daily":
        return frame.resample("D").mean()
    return frame.resample("W-MON", label="left", closed="left").mean()


# ---------------------------------------------------------------------------
# Public data shapes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ProfilePoint:
    """One generation site: a stable id plus WGS-84 coordinates.

    Bus `x`/`y` in the backend are geographic longitude/latitude in degrees
    (asset_schema FieldSpec "x": "Geographic longitude, east positive"), so
    points are plain lon/lat — no reprojection anywhere in the pipeline.
    """

    id: str
    lon: float
    lat: float


@dataclass(frozen=True)
class ProfileResult:
    """`series`: one column per point id, tz-naive index spanning the full
    weather year at meta's `resolution` (hourly/daily/weekly). `meta`: the
    spec-D6 record (see generate_profile)."""

    series: pd.DataFrame
    meta: dict[str, Any]


# ---------------------------------------------------------------------------
# Source registry. Sources return (frame, meta_extra): the frame is one column
# per point id on the source's time axis; meta_extra is merged into the
# spec-D6 meta (e.g. the atlite source records atlite_version there).
# ---------------------------------------------------------------------------

_SourceFn = Callable[
    [list[ProfilePoint], str, Mapping[str, Any], int],
    "tuple[pd.DataFrame, dict[str, Any]]",
]

_SOURCES: dict[str, _SourceFn] = {
    "synthetic": synthetic.generate_frame,
}

# Sources whose module must not be imported at engine import time (the
# profile_gen import cage: atlite is only imported lazily inside
# atlite_source functions). Resolved on first use.
_LAZY_SOURCES: dict[str, tuple[str, str]] = {
    "atlite": ("services.profile_gen.atlite_source", "generate_frame"),
}


def register_source(name: str, fn: _SourceFn) -> None:
    """Register an additional generation source."""
    _SOURCES[name] = fn


def _resolve_source(source: str) -> _SourceFn:
    if source in _SOURCES:
        return _SOURCES[source]
    if source in _LAZY_SOURCES:
        import importlib

        mod_name, fn_name = _LAZY_SOURCES[source]
        fn = getattr(importlib.import_module(mod_name), fn_name)
        _SOURCES[source] = fn
        return fn
    raise UnknownSourceError(
        f"unknown profile source {source!r}; available: "
        f"{', '.join(sorted([*_SOURCES, *_LAZY_SOURCES]))}"
    )


# ---------------------------------------------------------------------------
# Point normalisation / validation
# ---------------------------------------------------------------------------


def _as_point(raw: Any) -> ProfilePoint:
    if isinstance(raw, ProfilePoint):
        return raw
    if isinstance(raw, Mapping):
        try:
            return ProfilePoint(
                id=str(raw["id"]), lon=float(raw["lon"]), lat=float(raw["lat"])
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidCoordinatesError(
                f"malformed point {raw!r}: expected keys id/lon/lat ({exc})"
            ) from exc
    try:
        pid, lon, lat = raw  # (id, lon, lat) tuple/list
        return ProfilePoint(id=str(pid), lon=float(lon), lat=float(lat))
    except (TypeError, ValueError) as exc:
        raise InvalidCoordinatesError(
            f"malformed point {raw!r}: expected (id, lon, lat)"
        ) from exc


def _normalize_points(points: Iterable[Any]) -> list[ProfilePoint]:
    pts = [_as_point(p) for p in points]
    if not pts:
        raise ProfileGenError("at least one point is required")
    ids = [p.id for p in pts]
    if len(set(ids)) != len(ids):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise InvalidCoordinatesError(
            f"point ids must be unique; duplicated: {', '.join(dupes)}"
        )
    for p in pts:
        if not (-180.0 <= p.lon <= 180.0 and -90.0 <= p.lat <= 90.0):
            raise InvalidCoordinatesError(
                f"point {p.id!r}: lon/lat ({p.lon}, {p.lat}) outside "
                "[-180, 180] x [-90, 90] — bus x/y are WGS-84 degrees"
            )
    return pts


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def generate_profile(
    points: Iterable[Any],
    technology: str,
    params: Mapping[str, Any] | None = None,
    source: str = "synthetic",
    year: int | None = None,
    resolution: str = "hourly",
    now: _dt.datetime | str | None = None,
    family: str = "renewable",
) -> ProfileResult:
    """Generate per-unit capacity-factor profiles for `points`.

    - `technology`: "wind" or "solar" (spec §4 carrier guard, typed refusal).
    - `source`: a registered source name; "synthetic" is always available and
      never performs I/O. Unknown names are a typed refusal listing what is
      available.
    - `year`: the weather year; defaults to the last completed calendar year.
      Leap years yield 8784 hours with Feb 29 kept (meta `leap_day: kept`;
      dropping is the apply path's job).
    - `resolution`: "hourly" (the source's native axis), "daily" or "weekly"
      — aggregated AFTER generation (D1=A), so every source supports every
      resolution. Coarser resolutions are means over the hour.
    - `now`: injectable clock so tests (and reproducible runs) get
      byte-identical meta.
    - `family`: "renewable" (this docstring) or another registered family
      (`families.py`), whose own generator then makes the series:
      `technology` names its kind (a load archetype) and `points` may be
      plain ids.
    """
    params = dict(params or {})
    fam = str(family or "renewable").strip().lower()
    if fam != "renewable":
        return _generate_family(fam, points, technology, params, year,
                                resolution, now)
    tech = str(technology).strip().lower()
    if tech not in SUPPORTED_TECHNOLOGIES:
        raise UnsupportedTechnologyError(
            f"cannot generate a profile for technology {technology!r}; "
            f"supported: {', '.join(SUPPORTED_TECHNOLOGIES)}"
        )
    res, year = _resolve_res_year(resolution, year)
    source_fn = _resolve_source(source)
    pts = _normalize_points(points)

    frame, meta_extra = source_fn(pts, tech, params, year)
    if "losses" in params or "derate" in params:
        from services.profile_gen.tuning import post_source

        frame = post_source(frame, tech, params)
    if res != "hourly":
        frame = _aggregate(frame, res)

    generated_at = _resolve_now(now)

    meta: dict[str, Any] = {
        "source": source,
        "technology": tech,
        "preset": str(params.get("preset", "default")),
        "params": params,
        "weather_year": year,
        "resolution": res,
        "bbox": [
            min(p.lon for p in pts),
            min(p.lat for p in pts),
            max(p.lon for p in pts),
            max(p.lat for p in pts),
        ],
        "leap_day": "kept",  # Feb 29 is dropped at apply time, never here
        "generated_at": generated_at.isoformat(),
        "atlite_version": None,  # the atlite source overwrites this via extra
    }
    meta.update(meta_extra)
    if "tuning" in params:
        from services.profile_gen.tuning import ignored_by_source

        meta["tuning"] = params["tuning"]
        ignored = ignored_by_source(tech, params["tuning"], source)
        if ignored:
            meta["tuning_not_applied"] = ignored
    return ProfileResult(series=frame, meta=meta)


def _resolve_now(now: _dt.datetime | str | None) -> _dt.datetime:
    if now is None:
        return _dt.datetime.now(_dt.UTC)
    if isinstance(now, str):
        return _dt.datetime.fromisoformat(now)
    return now


def _resolve_res_year(resolution: str, year: int | None) -> tuple[str, int]:
    res = str(resolution).strip().lower()
    if res not in RESOLUTIONS:
        raise UnsupportedResolutionError(
            f"unsupported resolution {resolution!r}; supported: "
            f"{', '.join(RESOLUTIONS)}"
        )
    if year is None:
        year = _dt.datetime.now(_dt.UTC).year - 1
    return res, int(year)


def _generate_family(family: str, points: Iterable[Any], kind: str,
                     params: dict[str, Any], year: int | None,
                     resolution: str, now) -> ProfileResult:
    """A non-renewable family's generator, with the engine's common meta and
    the same post-generation aggregation as the renewable path."""
    from services.profile_gen.families import get_family

    fam = get_family(family)
    if fam.generate is None:
        raise ProfileGenError(f"the {family} family has no generator")
    res, year = _resolve_res_year(resolution, year)
    if res != "hourly":
        # A day or week mean of a stated shape loses the shape; the apply
        # path would hold it flat for 24/168 h.
        raise UnsupportedResolutionError(
            f"{family} profiles are hourly only, got {resolution!r}")
    ids = [p if isinstance(p, str) else _as_point(p).id for p in points]
    if not ids:
        raise ProfileGenError("at least one id is required")
    if len(set(ids)) != len(ids):
        raise ProfileGenError(f"ids must be unique; got {ids}")
    frame, meta_extra = fam.generate(ids, str(kind).strip().lower(), params, year)
    generated_at = _resolve_now(now)
    meta: dict[str, Any] = {
        "family": family,
        "source": "archetype",
        "weather_year": year,  # the source year, as the apply path names it
        "resolution": res,
        "leap_day": "kept",
        "generated_at": generated_at.isoformat(),
        **meta_extra,
    }
    return ProfileResult(series=frame, meta=meta)
