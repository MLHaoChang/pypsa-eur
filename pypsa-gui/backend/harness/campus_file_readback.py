"""Read-back for the campus tools that write one file (AA 40, PR a).

Each tool writes a file under the project folder; the file is read back after
the call and compared with what the call asked for, never with the handler's
result (RESULT-KEY-NOT-EVIDENCE-1):

- `campus_save_campus`, `campus_draft_campus`: `campus_electrical/campus_input.yaml`
  (the draft also `draft_notes.json`) against the text the service plans;
- `campus_set_library`, `campus_reset_library`, `campus_set_switchgear_bays`: `campus_assets.yaml`, the
  uploaded text, or absent;
- `campus_set_island_config`: the island sidecar against the text the
  service's own checker gives, and the stale `island_study.json` gone;
- `campus_run_island_study`: `island_study.json` names the requested scenarios
  and is not the file that was there before;
- `campus_set_grid_limit`, `campus_reset_grid_limit`: the entry of the item in
  `grid_readiness_limits.json`, or no entry.

Files are compared by the hash of the bytes read, each file once; a size or a
time stamp is never evidence. A file written under a service lock is read
under it with a bounded acquire. Only a missing file is absent: any other read
error reads uncertain (MARKER-UNREADABLE-1). Any other watched file that
changed is an extra edit.

Known limit: the service writes `campus_input.yaml` and the library with no
lock and not atomically, so a read racing a write can see half a file. It
then reads as not as requested (uncertain), never as completed.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging

from harness.outcomes import CAMPUS_FILE_TOOLS


logger = logging.getLogger(__name__)

_LOCK_WAIT_S = 2.0
_MAX_PATHS = 5
# The watched files by role, relative to the project folder.
_CAMPUS, _NOTES, _LIBRARY = "campus", "notes", "library"
_ISLAND, _STUDY, _LIMITS = "island", "study", "limits"
# What each tool may change besides its own target (a campus frequency change
# drops the island study; an island save drops it as well).
_OWN = {
    "campus_save_campus": {_CAMPUS},
    "campus_draft_campus": {_CAMPUS, _NOTES},
    "campus_set_library": {_LIBRARY},
    "campus_reset_library": {_LIBRARY},
    "campus_set_switchgear_bays": {_LIBRARY},
    "campus_set_island_config": {_ISLAND, _STUDY},
    "campus_run_island_study": {_STUDY},
    "campus_set_grid_limit": {_LIMITS},
    "campus_reset_grid_limit": {_LIMITS},
}
_ALSO_STUDY = frozenset({"campus_save_campus", "campus_draft_campus"})


class _Unreadable(Exception):
    pass


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _paths(project) -> dict:
    from services import campus_electrical_service as C
    from services import project_registry
    from services.adequacy import grid_limits
    from services.adequacy.island_config import SIDECAR_NAME

    root = project_registry.project_dir(project)
    campus = root / C.SUBDIR
    return {
        _CAMPUS: campus / C.CAMPUS_FILE,
        _NOTES: campus / C.NOTES_FILE,
        _LIBRARY: campus / C.LIBRARY_FILE,
        _ISLAND: root / SIDECAR_NAME,
        _STUDY: campus / C.ISLAND_STUDY_FILE,
        _LIMITS: root / grid_limits.SIDECAR_NAME,
    }


def _locks(paths: dict, root) -> list:
    """The service locks the writers hold, in a fixed order."""
    from services import campus_electrical_service as C
    from services.adequacy import grid_limits

    return [C._lock(paths[_ISLAND]), grid_limits._lock(root)]


@contextlib.contextmanager
def _held(locks):
    taken = []
    try:
        for lock in locks:
            if not lock.acquire(timeout=_LOCK_WAIT_S):
                raise _Unreadable("lock_busy")
            taken.append(lock)
        yield
    finally:
        for lock in reversed(taken):
            lock.release()


def _read_all(paths: dict, root) -> dict:
    """Role -> bytes, or None for a missing file; any other error raises."""
    out = {}
    with _held(_locks(paths, root)):
        for role, path in paths.items():
            try:
                out[role] = path.read_bytes()
            except FileNotFoundError:
                out[role] = None
            except OSError as exc:
                raise _Unreadable(role) from exc
    return out


def _hashes(files: dict) -> dict:
    return {r: None if b is None else _sha(b) for r, b in files.items()}


def _project(args: dict):
    from services import chat_tools

    with chat_tools._acting() as (db, user):
        return chat_tools._gridspine_project(
            db, user, str(args.get("project_id") or "")
        )


def _expectation(tool: str, args: dict, project, files: dict) -> dict:
    """What the store must hold afterwards, from the request and the bytes
    `_read_all` read under the locks (no second read of a locked file)."""
    from services import campus_electrical_service as C

    def text(role, value):
        return {"bytes": {role: _sha(value.encode())}}

    if tool == "campus_save_campus":
        return text(_CAMPUS, args["yaml"])
    if tool == "campus_set_library":
        return text(_LIBRARY, args["yaml"])
    if tool == "campus_reset_library":
        return {"bytes": {_LIBRARY: None}}
    if tool == "campus_set_switchgear_bays":
        from services import campus_bay_ratings as B

        return text(
            _LIBRARY,
            B.library_with_ratings(
                project,
                B.by_voltage(args.get("levels")),
                B.by_entry(args.get("prices")),
            ),
        )
    if tool == "campus_draft_campus":
        planned, skipped = C.planned_draft(project, bool(args.get("overwrite")))
        return {
            "bytes": {
                _CAMPUS: _sha(planned.encode()),
                _NOTES: _sha(json.dumps(skipped).encode()),
            }
        }
    if tool == "campus_set_island_config":
        config, patch = args.get("config"), args.get("patch")
        if patch is not None:
            config = json.loads(files[_ISLAND])
            C.merge_island_patch(config, patch)
        return {
            "bytes": {
                _ISLAND: _sha(C.checked_island_text(project, config).encode()),
                _STUDY: None,
            }
        }
    if tool == "campus_run_island_study":
        from services.adequacy.island_config import validate

        scenarios = args.get("scenarios")
        if not scenarios:
            scenarios = validate(json.loads(files[_ISLAND]))["requirements"][
                "scenarios"
            ]
        return {"scenarios": list(scenarios)}
    from services.adequacy import grid_limits

    item = str(args.get("item") or "")
    if tool == "campus_reset_grid_limit":
        return {"limit": (item, None)}
    value, source, note = grid_limits.validate(
        item, args.get("value"), args.get("source"), args.get("note", "")
    )
    return {"limit": (item, (value, source, note))}


def note(tool: str, args: dict) -> dict:
    """The request and the store before the handler runs."""
    try:
        if tool not in CAMPUS_FILE_TOOLS:
            raise ValueError(tool)
        args = args or {}
        project = _project(args)
        paths = _paths(project)
        root = paths[_LIMITS].parent
        files = _read_all(paths, root)
        return {
            "tool": tool,
            "paths": paths,
            "root": root,
            "want": _expectation(tool, args, project, files),
            "before": _hashes(files),
        }
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("campus file read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def read(note_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    try:
        files = _read_all(note_["paths"], note_["root"])
    except (_Unreadable, OSError):
        logger.warning("campus file read-back failed", exc_info=True)
        return {"error": "readback_failed"}
    return {
        "after": _hashes(files),
        "study": _study_scenarios(files[_STUDY]),
        "limits": _limits(files[_LIMITS]),
    }


def _study_scenarios(raw: bytes | None):
    try:
        return list(json.loads(raw)["scenarios"]) if raw is not None else None
    except (ValueError, KeyError, TypeError):
        return None


def _limits(raw: bytes | None) -> dict:
    try:
        data = json.loads(raw) if raw is not None else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _not_done(note_: dict, read_: dict) -> list[str]:
    want, after, before = note_["want"], read_["after"], note_["before"]
    bad = [r for r, h in want.get("bytes", {}).items() if after[r] != h]
    if "scenarios" in want and (
        read_["study"] != want["scenarios"]
        or (after[_STUDY] == before[_STUDY] and before[_STUDY] is not None)
    ):
        bad.append(_STUDY)
    if "limit" in want:
        item, expected = want["limit"]
        entry = read_["limits"].get(item)
        got = (
            None
            if entry is None
            else (entry.get("value"), entry.get("source"), entry.get("note"))
        )
        if got != expected:
            bad.append(_LIMITS)
    return bad


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: completed / partial / failed / uncertain for one call."""
    if not note_ or note_.get("error"):
        return {"outcome": "uncertain", "reason": "no_submission"}
    if not isinstance(read_, dict) or "error" in read_:
        return {"outcome": "uncertain", "reason": "readback_failed"}
    tool, before, after = note_["tool"], note_["before"], read_["after"]
    bad = _not_done(note_, read_)
    if bad:
        changed = any(after[r] != before[r] for r in after)
        return {
            "outcome": "uncertain" if changed else "failed",
            "reason": "not_as_requested",
            "paths_not_done": sorted(bad)[:_MAX_PATHS],
        }
    allowed = _OWN[tool] | ({_STUDY} if tool in _ALSO_STUDY else set())
    extra = sorted(r for r in after if r not in allowed and after[r] != before[r])
    if extra:
        return {
            "outcome": "partial",
            "reason": "extra_edits",
            "paths_extra": extra[:_MAX_PATHS],
        }
    return {"outcome": "completed", "reason": None}


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when the store is unchanged."""
    read_ = read(note_)
    verdict = classify(note_, read_)
    if (
        isinstance(read_, dict)
        and "after" in read_
        and read_["after"] == note_["before"]
    ):
        return {"outcome": "failed", "reason": None}
    if verdict["reason"] in ("no_submission", "readback_failed"):
        return verdict
    return {"outcome": "uncertain", "reason": "changed_before_error"}
