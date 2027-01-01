# SPDX-License-Identifier: MIT
"""Authenticated read-side endpoints for the Library shelves."""

from collections import OrderedDict
from dataclasses import asdict, fields
from math import isfinite
from pathlib import Path
from stat import S_ISREG
from threading import Lock
from time import monotonic
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from db.models import User
from db.session import get_db
from sqlalchemy.orm import Session as DBSession
from deps import require_user
from routers.deps import require_project_access
from routers.library import _target_org
from services.library import project_fit, shelves
from services.pypsa_service import PyPSAService

router = APIRouter()
_PAGE_SIZE = 50
_CACHE_SECONDS = 12
_MAX_CACHED_ORGS = 32
_CACHE: OrderedDict[UUID, tuple[float, tuple[shelves.Entry, ...]]] = OrderedDict()
_CACHE_LOCK = Lock()
_MAX_CACHED_PROJECTS = 64
_VoltageFileKey = tuple[Path, int, int, int, int]
_VOLTAGE_CACHE: OrderedDict[_VoltageFileKey, tuple[float, project_fit.SiteVoltages]] = (
    OrderedDict()
)
_VOLTAGE_CACHE_LOCK = Lock()
_ABSENT = "Project not found."


def _clean(value, limit=600):
    if isinstance(value, str):
        return value[:limit].encode("utf-8", errors="replace").decode("utf-8")
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value if isfinite(value) else None
    if isinstance(value, (tuple, list)):
        return tuple(_clean(item, limit) for item in value)
    return None


def _normalise_entry(entry):
    values = {
        attr.name: _clean(
            getattr(entry, attr.name), 100 if attr.name == "name" else 600
        )
        for attr in fields(shelves.Entry)
        if attr.name != "figures"
    }
    if values["shelf"] not in ("equipment", "prices", "series", "rules") or values[
        "mark"
    ] not in ("sourced", "assumed", "yours", "missing"):
        raise ValueError("unusable catalogue classification")
    if not values["id"] or values["id"] != entry.id:
        raise ValueError("unusable catalogue identity")
    values["figures"] = tuple(
        shelves.Figure(
            **{
                attr.name: _clean(getattr(figure, attr.name))
                for attr in fields(shelves.Figure)
            }
        )
        for figure in entry.figures
    )
    values["voltages_kv"] = tuple(
        value
        for value in values["voltages_kv"]
        if type(value) in (float, int) and value > 0
    )
    size = values["size"]
    if size and (
        len(size) != 2
        or type(size[0]) not in (float, int)
        or not isinstance(size[1], str)
    ):
        values["size"] = None
    if not isinstance(values["name"], str) or not isinstance(values["kind"], str):
        raise ValueError("unusable catalogue text")
    if values["source"] is not None and not isinstance(values["source"], str):
        raise ValueError("unusable catalogue source")
    return shelves.Entry(**values)


def _entries(db: DBSession, org: UUID) -> tuple[shelves.Entry, ...]:
    with _CACHE_LOCK:
        cached = _CACHE.get(org)
        if cached is not None and cached[0] > monotonic():
            _CACHE.move_to_end(org)
            return cached[1]
    try:
        entries = shelves.load(db, org)
    except RuntimeError as exc:
        if str(exc) != "Campus asset types are unavailable in this build":
            raise
        raise HTTPException(
            503, "Campus asset types are unavailable in this build."
        ) from None

    cleaned = []
    for index, entry in enumerate(entries):
        try:
            cleaned.append(_normalise_entry(entry))
        except (TypeError, ValueError, AttributeError, OverflowError, RecursionError):
            category = getattr(entry, "shelf", None)
            if category not in ("equipment", "prices", "series", "rules"):
                category = "equipment"
            identifier = getattr(entry, "id", "")
            if (
                not isinstance(identifier, str)
                or not identifier
                or _clean(identifier) != identifier
            ):
                identifier = f"unreadable:{index}"
            cleaned.append(
                shelves.Entry(
                    identifier,
                    category,
                    "Unreadable entry",
                    "Unreadable entry",
                    mark="missing",
                    unreadable=True,
                )
            )
    result = tuple(cleaned)
    with _CACHE_LOCK:
        _CACHE[org] = monotonic() + _CACHE_SECONDS, result
        _CACHE.move_to_end(org)
        if len(_CACHE) > _MAX_CACHED_ORGS:
            _CACHE.popitem(last=False)
    return result


def _page(entries, page):
    begin = (page - 1) * _PAGE_SIZE
    return entries[begin : begin + _PAGE_SIZE]


def _success_page(entries, page, shelf: shelves.Shelf | None = None):
    matches = (
        entries
        if shelf is None
        else tuple(entry for entry in entries if entry.shelf == shelf)
    )
    return {
        "counts": shelves.counts(entries),
        "entries": [asdict(entry) for entry in _page(matches, page)],
        "unreadable": sum(entry.unreadable is True for entry in entries),
        "page": page,
        "total": len(matches),
        "left_out": max(0, len(matches) - page * _PAGE_SIZE),
    }


@router.get("")
def read_shelves(
    page: int = Query(1, ge=1),
    db: DBSession = Depends(get_db),
    user: User = Depends(require_user),
    *,
    shelf: shelves.Shelf | None = None,
):
    org = _target_org(db, user, None, write=False)
    return _success_page(_entries(db, org), page, shelf)


@router.get("/search")
def search_shelves(
    q: str = Query("", max_length=200),
    db: DBSession = Depends(get_db),
    user: User = Depends(require_user),
):
    org = _target_org(db, user, None, write=False)
    query = q.strip()
    if query:
        entries = _entries(db, org)
        matches = shelves.search(entries, query, limit=len(entries))
    else:
        matches = ()
    return {
        "hits": [asdict(hit) for hit in matches[:_PAGE_SIZE]],
        "total": len(matches),
        "left_out": max(0, len(matches) - _PAGE_SIZE),
    }


def _authorised(project_id, db, user):
    if not project_id or len(project_id) > 128:
        raise HTTPException(404, _ABSENT)
    try:
        return require_project_access(project_id, db, user)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        raise HTTPException(404, _ABSENT) from None


def _voltage_file_key(path: Path) -> _VoltageFileKey:
    info = path.stat()
    if not S_ISREG(info.st_mode):
        raise OSError("Expected a regular project network file")
    return path, info.st_mtime_ns, info.st_dev, info.st_ino, info.st_size


def _cached_voltages(key: _VoltageFileKey) -> project_fit.SiteVoltages | None:
    with _VOLTAGE_CACHE_LOCK:
        cached = _VOLTAGE_CACHE.get(key)
        if cached is not None and cached[0] > monotonic():
            _VOLTAGE_CACHE.move_to_end(key)
            return cached[1]
    return None


def _project_voltages(project) -> project_fit.SiteVoltages:
    try:
        ctx = PyPSAService.get_context(project.registry_key)
        if ctx is not None:
            return project_fit.of_network(ctx.network)
        path = project.directory / "network.nc"
        try:
            key = _voltage_file_key(path)
        except FileNotFoundError:
            return project_fit.SiteVoltages()
        if (cached := _cached_voltages(key)) is not None:
            return cached

        # Load a detached view. Registering a context could evict and save
        # another project. Recheck after waiting so cold requests share a read.
        import pypsa

        with PyPSAService.get_netcdf_io_lock():
            key = _voltage_file_key(path)
            if (cached := _cached_voltages(key)) is not None:
                return cached
            summary = project_fit.of_network(pypsa.Network(path))
            if _voltage_file_key(path) == key:
                with _VOLTAGE_CACHE_LOCK:
                    _VOLTAGE_CACHE[key] = monotonic() + _CACHE_SECONDS, summary
                    _VOLTAGE_CACHE.move_to_end(key)
                    if len(_VOLTAGE_CACHE) > _MAX_CACHED_PROJECTS:
                        _VOLTAGE_CACHE.popitem(last=False)
            return summary
    except Exception:
        raise HTTPException(503, "The project voltages could not be read.") from None


@router.get("/fit/{project_id}")
def fit_shelves(
    project_id: str,
    page: int = Query(1, ge=1),
    db: DBSession = Depends(get_db),
    user: User = Depends(require_user),
):
    project = _authorised(project_id, db, user)
    org = _target_org(db, user, UUID(project.org_id), write=False)
    site = _project_voltages(project)
    entries = _entries(db, org)
    page_entries = _page(entries, page)
    results = {
        entry.id: project_fit.fit(
            entry,
            voltages_kv=site.voltages_kv,
            country=site.country,
            has_unrated_bus=site.has_unrated_bus,
        )
        for entry in page_entries
    }
    return {
        "fits": {identifier: value[0] for identifier, value in results.items()},
        "why": {identifier: value[1] for identifier, value in results.items()},
        "total": len(entries),
        "left_out": max(0, len(entries) - page * _PAGE_SIZE),
        "names": {entry.id: entry.name for entry in page_entries},
    }


# An encoded slash is decoded before routing. Keep the refusal on the API
# rather than handing such a request to the application shell.
@router.get("/{entry_id:path}/years", include_in_schema=False)
@router.get("/{entry_id}/years")
def read_shelf_years(
    entry_id: str,
    db: DBSession = Depends(get_db),
    user: User = Depends(require_user),
):
    from services.library.years import UnknownEntry, over_years

    if len(entry_id) > 600 or "/" in entry_id or entry_id.startswith("outlook:"):
        raise HTTPException(404, "Library entry not found.")
    org = _target_org(db, user, None, write=False)
    if not any(entry.id == entry_id for entry in _entries(db, org)):
        raise HTTPException(404, "Library entry not found.")
    if entry_id.startswith(("pack:", "reference:")):
        try:
            return over_years(entry_id)
        except UnknownEntry:
            pass
    return {"entry_id": entry_id, "series": [], "left_out": []}
