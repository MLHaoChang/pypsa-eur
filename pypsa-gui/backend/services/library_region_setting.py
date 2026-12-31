"""The region a project's site is in, for the library (owner decisions LIBRARY-REGION-1 and
LIBRARY-FALLBACK-1).

A project states its region once, in ``library_region.json`` in its folder: ``{"region": "us"}``. The
regions are the ones of ``services/library/defaults_pack/regions.json``.

``resolve(project)`` is the one answer every reader uses:

``set``
    the stored region.
``default``
    no file: Europe, which is what every project read before the setting existed. The page shows it as
    not chosen yet.

Two faults are named and never read as Europe, because a project that was set to another region would
then silently take European values: the file ``unreadable`` (not the JSON this module writes), and an
``unknown_region`` (a project from a newer version). In both the answer has ``region: None`` and a
``fault`` with its sentence; a PUT rewrites the file.

No read writes. Existing values of a project are never changed by this setting: it says which library
values are offered and taken from now on (OLD-PROJECTS-1).

The fingerprint: no calculation reads this setting yet, so it is in no solve or result fingerprint. The
change that lets a calculation read it (``redundancy.py``, ``dc_backup.py`` or any other) must add it
there, since an input a calculation reads marks its result out of date.
``tests/test_library_region_setting.py`` fails as soon as a calculation module imports this one.
"""

from __future__ import annotations

import json
from pathlib import Path

from services.library.defaults_pack import region as regions

LIBRARY_REGION_FILE = "library_region.json"
#: The file this module writes is under 40 bytes; a larger one comes from elsewhere and is not parsed.
MAX_BYTES = 4096
SOURCES = ("set", "default")
UNREADABLE, UNKNOWN_REGION = "unreadable", "unknown_region"


class UnknownLibraryRegion(ValueError):
    """The region is none of ``regions.json``."""


class _Fault(ValueError):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def _known() -> tuple[str, ...]:
    return regions.site_regions()


def _names(region: str) -> dict:
    entry = regions._table()["regions"][region]
    return {"option": entry["option"], "label": entry["label"]}


def options() -> list[dict]:
    """The regions a project can be set to, Europe first: ``[{region, option, label}]``."""
    return [{"region": r, **_names(r)} for r in _known()]


def _stored_in(project_dir: Path) -> str | None:
    """The stored region; None when there is no file. ``_Fault`` when the file is there and is not a
    region this version knows."""
    path = Path(project_dir) / LIBRARY_REGION_FILE
    again = "Choose the site's region again in “Project & site”."
    try:
        if not path.is_file():
            if path.exists():
                raise _Fault(
                    UNREADABLE,
                    f"The project's region setting ({LIBRARY_REGION_FILE}) is not a file. {again}",
                )
            return None
        if path.stat().st_size > MAX_BYTES:
            raise _Fault(
                UNREADABLE,
                f"The project's region setting ({LIBRARY_REGION_FILE}) is too large to be one. {again}",
            )
        raw = json.loads(path.read_text(encoding="utf-8"))
    except _Fault:
        raise
    except (OSError, ValueError, RecursionError) as exc:
        raise _Fault(
            UNREADABLE,
            f"The project's region setting ({LIBRARY_REGION_FILE}) cannot be read ({type(exc).__name__}). {again}",
        ) from None
    value = raw.get("region") if isinstance(raw, dict) else None
    if not isinstance(value, str) or not value:
        raise _Fault(
            UNREADABLE,
            f"The project's region setting ({LIBRARY_REGION_FILE}) names no region. {again}",
        )
    if value not in _known():
        shown = value[:40].encode("ascii", "replace").decode()
        raise _Fault(
            UNKNOWN_REGION,
            f"The project's region setting names “{shown}”, which this version does not know "
            f"(known: {', '.join(_known())}). {again}",
        )
    return value


def resolve_dir(project_dir) -> dict:
    """``{region, option, label, source, fault, message}`` for a project known by its folder."""
    try:
        stored = _stored_in(Path(project_dir))
    except _Fault as fault:
        return {
            "region": None,
            "option": None,
            "label": None,
            "source": "set",
            "fault": fault.kind,
            "message": str(fault),
        }
    region = stored or regions.EUROPE
    return {
        "region": region,
        **_names(region),
        "source": "set" if stored else "default",
        "fault": None,
        "message": None,
    }


def resolve(project) -> dict:
    from services import project_registry

    return resolve_dir(project_registry.project_dir(project))


def check(region) -> str:
    """``region`` when it is a known one; ``UnknownLibraryRegion`` naming the known ones otherwise."""
    if not isinstance(region, str) or region not in _known():
        raise UnknownLibraryRegion(
            f"Unknown library region; known: {', '.join(_known())}."
        )
    return region


def write_dir(project_dir, region: str) -> None:
    """Store ``region`` in the folder; the same region again writes nothing."""
    from services.atomic_io import atomic_write_text

    region = check(region)
    try:
        current = _stored_in(Path(project_dir))
    except _Fault:
        current = None  # rewritten
    if current != region:
        atomic_write_text(
            Path(project_dir) / LIBRARY_REGION_FILE,
            json.dumps({"region": region}) + "\n",
        )


def put(project, region: str) -> dict:
    """Set the project's region and return ``resolve``. Refuses a region that is none of the known ones."""
    from services import project_registry

    check(region)
    write_dir(project_registry.ensure_project_dir(project), region)
    return resolve(project)
