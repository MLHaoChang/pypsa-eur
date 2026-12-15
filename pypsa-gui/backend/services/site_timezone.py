"""Exact IANA time zone (with DST) from a confirmed site location (DC COH 06,
owner decision TZ-DEP-1). The zone is kept on the site anchor as a derived
default; ``commercial.timezone`` set by the user is never touched."""

from __future__ import annotations

import logging
import math
import pathlib

logger = logging.getLogger(__name__)

_finder = None


def zone_for(lat: float, lng: float) -> str | None:
    """The IANA zone at (lat, lng), or None when the lookup finds none."""
    global _finder
    if not (math.isfinite(lat) and math.isfinite(lng)):
        return None
    if _finder is None:
        from timezonefinder import TimezoneFinder

        _finder = TimezoneFinder()
    return _finder.timezone_at(lat=lat, lng=lng)


def user_zone(project_name: str) -> str | None:
    """The zone the user set in ``commercial.timezone`` on the open project."""
    from services.profile_gen.apply import commercial_timezone
    from services.pypsa_service import PyPSAService

    with PyPSAService.get_lock():
        ctx = PyPSAService.get_active_context()
        if ctx.loaded_project != project_name:
            return None
        return commercial_timezone(ctx)


def derive_and_store(
    project_name: str, project_dir: pathlib.Path, lat: float, lng: float
) -> str:
    """``set`` | ``unchanged`` | ``kept`` (the user set one) | ``stale`` (the anchor
    moved meanwhile, nothing written) | ``failed``."""
    from services.site_scene import anchor

    if user_zone(project_name):
        return "kept"
    zone = zone_for(lat, lng)
    if not zone:
        return "failed"
    return anchor.set_timezone(project_dir, zone, lat, lng)
