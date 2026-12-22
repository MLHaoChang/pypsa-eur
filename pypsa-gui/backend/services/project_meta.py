"""
A locked read-modify-write of one key in a project's ``metadata.json``.

``routers/projects.py`` reads and overwrites the whole file (``_read_meta`` /
``_write_meta``), under ``locked``. A service that owns one key (the study
chain's ``study_chain``, DC chain 01) writes it here: under the same lock, the
rest of the file left as it was, atomically. The file travels whole in a
project bundle, so a key written here round-trips through export and import.
"""

from __future__ import annotations

import contextlib
import json
import pathlib
from typing import Any
from collections.abc import Callable

from services.atomic_io import atomic_write_text

METADATA_FILE = "metadata.json"
#: The lock file every keyed write holds; not a bundle file, so it never travels.
LOCK_FILE = ".metadata.lock"


class ProjectMetaError(RuntimeError):
    """metadata.json exists but is not a JSON object: a keyed write would lose it."""


def meta_path(project_dir) -> pathlib.Path:
    return pathlib.Path(project_dir) / METADATA_FILE


def read_meta(project_dir) -> dict:
    """The project's metadata, {} when the file is missing or unreadable (as
    ``routers.projects._read_meta`` reads it)."""
    path = meta_path(project_dir)
    try:
        data = json.loads(path.read_text())
    except (
        FileNotFoundError,
        json.JSONDecodeError,
        OSError,
        UnicodeDecodeError,
        RecursionError,
    ):
        return {}
    return data if isinstance(data, dict) else {}


def read_key_checked(project_dir, key: str) -> tuple[Any, str | None]:
    """``(value or None, problem)``: like ``read_key``, but a metadata.json
    that exists and cannot be read as an object is a named problem, not {}."""
    path = meta_path(project_dir)
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return None, None
    except (json.JSONDecodeError, OSError, UnicodeDecodeError, RecursionError):
        return None, f"{METADATA_FILE} cannot be read"
    if not isinstance(data, dict):
        return None, f"{METADATA_FILE} is not a JSON object"
    return data.get(key), None


def read_key(project_dir, key: str, default: Any = None) -> Any:
    return read_meta(project_dir).get(key, default)


#: What a route answers (HTTP 409, ``busy_detail``) when ``locked`` stays
#: busy past its bound.
BUSY_MESSAGE = "The project's metadata is busy with another change; nothing was saved. Retry in a moment."
SAVE_BUSY_MESSAGE = (
    "The project's metadata is busy with another change, so the save did not "
    "finish. Save again in a moment."
)


def busy_detail(message: str | None = None) -> dict:
    """The HTTP 409 detail for a busy ``locked``."""
    # A literal: the error-kind manifest test reads the kinds from the source.
    return {"error_kind": "project_metadata_busy", "message": message or BUSY_MESSAGE}


class MetadataBusy(TimeoutError):
    """``locked`` stayed busy past its bound: the lock's own timeout, never a
    TimeoutError raised inside the locked block."""


@contextlib.contextmanager
def locked(project_dir, *, timeout: float = 5):
    """The cross-process lock every read-modify-write of metadata.json holds:
    this module's keyed writer and the whole-file writers in
    ``routers/projects.py`` (save, settings, scenario labels, rename). Read
    inside it, write inside it. Not re-entrant: never nest two. MetadataBusy
    (a TimeoutError, an OSError) when it stays busy."""
    from harness.durable import file_lock

    with contextlib.ExitStack() as held:
        try:
            held.enter_context(
                file_lock(
                    pathlib.Path(project_dir) / LOCK_FILE,
                    timeout=timeout,
                    busy="project metadata busy",
                )
            )
        except TimeoutError as exc:
            raise MetadataBusy(str(exc)) from exc
        yield


def update_key(
    project_dir, key: str, fn: Callable[[Any], Any], *, timeout: float = 5
) -> Any:
    """Set ``key`` to ``fn(current value or None)`` and return the new value.

    Every other key is kept. A metadata.json that exists but cannot be parsed
    as an object raises ProjectMetaError rather than being overwritten; a busy
    lock raises TimeoutError."""
    path = meta_path(project_dir)
    with locked(project_dir, timeout=timeout):
        data: dict = {}
        if path.exists():
            try:
                data = json.loads(path.read_text())
            except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as exc:
                raise ProjectMetaError(
                    f"{METADATA_FILE} cannot be read: {exc}"
                ) from exc
            if not isinstance(data, dict):
                raise ProjectMetaError(f"{METADATA_FILE} is not a JSON object")
        value = fn(data.get(key))
        data[key] = value
        atomic_write_text(path, json.dumps(data, indent=2))
        return value
