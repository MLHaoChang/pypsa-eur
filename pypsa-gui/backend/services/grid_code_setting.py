"""The project's grid code, one setting every reader resolves the same way
(owner decision GRID-04).

The grid code a project is held to was the campus study's last-run settings
(``campus_electrical/settings.json`` ``profile``, written only when a study
runs), else ``eu_rfg_dcc_ce``; a choice took effect only with a run. It is now
a project setting the user sets on its own, kept in
``campus_electrical/grid_code.json`` as ``{"profile": <id>}``.

``resolve(project)`` is the one answer, in this order:

``set``
    the stored setting. A stored id that no longer loads (a published profile
    deleted, a shipped one renamed) is returned as it is with
    ``missing: True``; it never falls back to the last run or the default
    without saying so (GK A G4-2).
``last_run``
    no setting stored: the campus study's last-run profile, as before.
``default``
    neither: ``campus_electrical_service.DEFAULTS["profile"]``, as before.

So a project with no stored setting resolves exactly as it did before the
setting existed, and nothing on a read path writes the file (G4-5).

``trgc`` says whether the profile puts the SAGC/TRGC submission chain in force
(its ``process`` key, ``gridspine.templates.grid_codes.PROCESSES``).
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

GRID_CODE_FILE = "grid_code.json"
SOURCES = ("set", "last_run", "default")


def _engine():
    """The engine's profile loader and its error, from ``campus_electrical_service``'s guarded import: a
    build without gridspine answers 503 (``require_engine``) rather than 500ing on an ImportError."""
    from services import campus_electrical_service as ce

    ce.require_engine()
    return ce.cs, ce.ContractError


def _dir(project) -> Path:
    """The project's campus folder, without creating it (a read writes nothing)."""
    from services import project_registry

    return _campus(project_registry.project_dir(project))


def _campus(project_dir) -> Path:
    from services import campus_electrical_service as ce

    return Path(project_dir) / ce.SUBDIR


def profile_dirs(project_dir) -> tuple:
    """The ``extra_dirs`` the engine loads the project's published profiles from."""
    from services import campus_electrical_service as ce

    return (_campus(project_dir) / ce.GRID_CODES_SUBDIR,)


def _read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError, RecursionError):
        return None


def _profile_id(raw) -> str | None:
    """The profile id a settings file names; None when it is no text that an answer can carry."""
    value = raw.get("profile") if isinstance(raw, dict) else None
    if not isinstance(value, str):
        return None
    try:
        value.encode()
    except UnicodeEncodeError:  # half a surrogate pair
        return None
    return value or None


class SettingUnreadable(ValueError):
    """The setting file exists but is not ``{"profile": <non-empty id>}``. It is named, never read as
    "none stored" (GK A G4-2): every reader refuses or reports it, and a PUT rewrites it."""


def stored(project) -> str | None:
    """The stored setting's profile id; None when no setting file exists. ``SettingUnreadable`` when one
    exists and cannot be read."""
    return _stored_in(_dir(project))


def stored_dir(project_dir) -> str | None:
    """``stored`` for a project known by its folder; reads no profile, so it needs no engine."""
    return _stored_in(_campus(project_dir))


def _stored_in(d: Path) -> str | None:
    path = d / GRID_CODE_FILE
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError, RecursionError) as exc:
        reason = f"it is not valid JSON ({type(exc).__name__})"
    else:
        value = _profile_id(raw)
        if value:
            return value
        reason = "it names no grid code"
    raise SettingUnreadable(
        f"The project's grid-code setting (campus_electrical/{GRID_CODE_FILE}) cannot be read: {reason}. "
        "Set the grid code again in Connection."
    )


def _profiles(d: Path) -> dict:
    """``{id: title}`` of the shipped profiles and the project's published ones."""
    from services import campus_electrical_service as ce

    cs, _ = _engine()
    return cs.grid_code_profiles(extra_dirs=(d / ce.GRID_CODES_SUBDIR,))


def _process(d: Path, profile_id: str) -> str | None:
    from services import campus_electrical_service as ce

    cs, ContractError = _engine()
    try:
        profile = cs.load_grid_code(profile_id, extra_dirs=(d / ce.GRID_CODES_SUBDIR,))
    except ContractError:
        return None
    return profile.get("process")


def resolve(project) -> dict:
    """``{id, title, source, missing, unreadable, process, trgc}`` of the grid code the project is held
    to. An unreadable setting file reads ``source: "set"``, ``missing: True``, ``id: None`` and names the
    problem in ``unreadable``; it never falls back to the last run or the default."""
    return _resolve_in(_dir(project))


def resolve_dir(project_dir) -> dict:
    """``resolve`` for a project known by its folder (the study chain's readers)."""
    return _resolve_in(_campus(project_dir))


def _resolve_in(d: Path) -> dict:
    from services import campus_electrical_service as ce

    _, ContractError = _engine()
    try:
        profile_id, source = _stored_in(d), "set"
    except SettingUnreadable as exc:
        return {
            "id": None,
            "title": None,
            "source": "set",
            "missing": True,
            "unreadable": str(exc),
            "process": None,
            "trgc": False,
        }
    if profile_id is None:
        last = _profile_id(_read_json(d / ce.SETTINGS_FILE))
        profile_id, source = (
            (last, "last_run") if last else (ce.DEFAULTS["profile"], "default")
        )
    try:
        known = _profiles(d)
    except ContractError:
        known = {}
    missing = profile_id not in known
    process = None if missing else _process(d, profile_id)
    return {
        "id": profile_id,
        "title": known.get(profile_id, profile_id),
        "source": source,
        "missing": missing,
        "unreadable": None,
        "process": process,
        "trgc": process == "trgc",
    }


def resolved_id(project) -> str:
    """The resolved profile id alone."""
    return resolve(project)["id"]


class UnknownProfile(ValueError):
    """The id names no shipped or published profile."""


def put(project, profile_id: str) -> dict:
    """Store ``profile_id`` as the project's grid code and return ``resolve``.

    Refuses an id that names no shipped or published profile (``UnknownProfile``).
    Setting the id already stored changes nothing and writes nothing (G4-3).
    """
    from services import campus_electrical_service as ce

    _, ContractError = _engine()
    d = _dir(project)
    try:
        known = _profiles(d)
    except ContractError:
        known = {}
    if profile_id not in known:
        raise UnknownProfile(
            f"Unknown grid-code profile {profile_id}; known: {', '.join(sorted(known))}."
        )
    try:
        current = stored(project)
    except SettingUnreadable:
        current = None  # rewritten
    if current != profile_id:
        d = ce.campus_dir(project)
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".grid_code.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                json.dump({"profile": profile_id}, fh)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, 0o644)  # mkstemp makes it 0600; its siblings are written 0644
            os.replace(tmp, d / GRID_CODE_FILE)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
    return resolve(project)
