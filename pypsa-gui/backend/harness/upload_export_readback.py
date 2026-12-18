# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A3.6 (AA 41a): the chat exports that store a file in the project's uploads
are read back from the uploads store, never from the tool's return.

Each tool's expected file is derived from its arguments by the service's own
helpers, independently of the success return:

- ``export_to_csv`` / ``export_to_excel``: the dataset the writer puts in the
  file (``table_as_written`` of the escaped cells) against the dataset the
  stored bytes say (``parse_table``), both as ``canonical_sha256``. The xlsx
  bytes are not reproducible, so they are compared by content, not by hash.
- ``export_preview_png``: the sha256 of the decoded argument against the
  sha256 of the stored blob (re-hashed here, not the meta's word for it).
- ``build_delivery``: the zip entry names (``<file_id>_<safe name>`` plus
  ``manifest.json``) and a per-entry hash against the source uploads' hashes,
  and the manifest's file list against the requested ids.

Not covered: ``export_chat_summary`` (its text is rendered inline from the
live chat, which has no independent second renderer): it stays unverified.
The upload store is read under the service's own upload lock only through
``upload_service``'s readers; a concurrent writer reads as a changed store.
An identical earlier export is the same upload (the store dedups on bytes) and
a dedup hit restarts its clock (``uploaded_at``, LC48A-TTL-1). ``completed``
needs the matching file to be new against the pre-call store: a new id, or the
same id with ``uploaded_at`` moved. An identical earlier export with no handler
call reads not completed. Limits: two xlsx sheet names that collide after the
31-character cut are renamed by openpyxl, so a good export reads uncertain.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import logging
import math
import pathlib
import re
import zipfile

logger = logging.getLogger(__name__)

_MAX_PATHS = 5


class _Unreadable(Exception):
    pass


class _Refused(Exception):
    """The call will be refused by the service (bad arguments)."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _where():
    from services.assistant_tools import _project

    project, root, _owner = _project()
    return project, root


def _stamps(project, root) -> dict:
    """Export id -> ``uploaded_at``: the evidence a dedup hit leaves."""
    out = {}
    for file_id, meta in _exports(project, root).items():
        stamp = meta.uploaded_at
        # a NaN or non-numeric stamp compares unequal to everything: it would
        # read as moved, so a stamp that is not a finite number is unreadable
        if (
            isinstance(stamp, bool)
            or not isinstance(stamp, (int, float))
            or not math.isfinite(stamp)
        ):
            raise _Unreadable(file_id)
        out[file_id] = stamp
    return out


def _exports(project, root) -> dict:
    from services import upload_service

    return {
        m.file_id: m
        for m in upload_service.list_uploads(
            project.name, project_dir=root, kind="agent_export"
        )
    }


def _blob(project, root, file_id: str) -> bytes:
    from services import upload_service

    return upload_service.get_upload_bytes(project.name, file_id, project_dir=root)


def _safe(filename) -> str:
    from services import upload_service

    name = str(filename)
    return upload_service.safe_upload_filename(
        name, ext=pathlib.Path(name).suffix.lstrip(".")
    )


def _written_csv(args: dict) -> list:
    from services import chat_tools

    cell = chat_tools._inert_csv_cell
    written = []
    if args.get("columns"):
        written.append([cell(c) for c in args["columns"]])
    for row in args.get("rows") or []:
        written.append([cell(c) for c in row])
    return written


def _written_xlsx(args: dict) -> list:
    from routers.io import _escape_formula

    out = []
    for name, rows in (args.get("sheets") or {}).items():
        out.append(
            (
                str(name)[:31] or "Sheet",
                [[_escape_formula(v) for v in row] for row in (rows or [])],
            )
        )
    return out


def _want(tool: str, args: dict, project, root) -> dict:
    from fastapi import HTTPException

    from services import upload_service
    from services.assurance_artifacts import canonical_sha256, table_as_written

    if tool == "export_to_csv":
        data = table_as_written("csv", [(None, _written_csv(args))])
        return {
            "kind": "table",
            "fmt": "csv",
            "dataset": canonical_sha256(data),
            "filename": _safe(args["filename"]),
        }
    if tool == "export_to_excel":
        data = table_as_written("xlsx", _written_xlsx(args))
        return {
            "kind": "table",
            "fmt": "xlsx",
            "dataset": canonical_sha256(data),
            "filename": _safe(args["filename"]),
        }
    if tool == "export_preview_png":
        try:
            payload = base64.b64decode(args["png_bytes_b64"], validate=True)
        except Exception as exc:  # noqa: BLE001
            raise _Refused from exc
        if not payload.startswith(b"\x89PNG\r\n\x1a\n"):
            raise _Refused
        return {
            "kind": "bytes",
            "sha256": _sha(payload),
            "filename": _safe(args["filename"]),
        }
    # build_delivery: the entries are the sources' own stored bytes
    ids = args.get("file_ids")
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 20
        or len(set(ids)) != len(ids)
    ):
        raise _Refused
    entries = {}
    for file_id in ids:
        try:
            meta = upload_service.get_upload_meta(
                project.name, file_id, project_dir=root
            )
        except HTTPException as exc:
            if exc.status_code == 404 and (exc.detail or {}).get("error_kind") == (
                "upload_not_found"
            ):
                raise _Refused from exc
            raise  # unreadable is not absent (MARKER-UNREADABLE-1)
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", pathlib.Path(meta.filename).name)[:100]
        entries[f"{meta.file_id}_{safe or 'file'}"] = meta.sha256
    return {
        "kind": "zip",
        "ids": list(ids),
        "entries": entries,
        "filename": _safe(args.get("filename") or "delivery.zip"),
    }


def _matches(want: dict, project, root, meta) -> bool:
    """Whether the stored upload is the file the request asks for, read from
    its bytes."""
    data = _blob(project, root, meta.file_id)
    kind = want["kind"]
    if kind == "bytes":
        return _sha(data) == want["sha256"]
    if kind == "table":
        from services.assurance_artifacts import canonical_sha256, parse_table

        try:
            return canonical_sha256(parse_table(want["fmt"], data)) == want["dataset"]
        except (ValueError, KeyError, csv.Error, zipfile.BadZipFile) as exc:
            # bytes that do not parse are not it
            logger.warning(
                "upload export read-back: stored bytes do not parse: %s",
                type(exc).__name__,
                exc_info=True,
            )
            return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            if sorted(names) != sorted([*want["entries"], "manifest.json"]):
                return False
            for name, sha in want["entries"].items():
                if _sha(archive.read(name)) != sha:
                    return False
            manifest = json.loads(archive.read("manifest.json"))
    except (zipfile.BadZipFile, ValueError, KeyError):
        return False
    files = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(files, list) or not all(isinstance(f, dict) for f in files):
        return False
    return [f.get("file_id") for f in files] == want["ids"] and {
        f.get("archive_path"): f.get("sha256") for f in files
    } == want["entries"]


def _candidates(want, project, root) -> dict:
    out = {}
    for file_id, meta in _exports(project, root).items():
        if meta.filename == want["filename"]:
            out[file_id] = _matches(want, project, root, meta)
    return out


def _snapshot(project, root) -> dict:
    stamps = _stamps(project, root)
    return {"ids": sorted(stamps), "stamps": stamps}


def note(tool: str, args: dict) -> dict:
    """The request, what it must have stored, and the uploads before."""
    try:
        args = dict(args or {})
        project, root = _where()
        before = _snapshot(project, root)
        try:
            want = _want(tool, args, project, root)
        except _Refused:
            return {"tool": tool, "refused": True, "before": before}
        return {
            "tool": tool,
            "project": project,
            "root": root,
            "want": want,
            "before": before,
        }
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("upload export read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def read(note_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    try:
        if note_.get("refused"):
            project, root = _where()
            return {"after": _snapshot(project, root)}
        project, root = note_["project"], note_["root"]
        return {
            "after": _snapshot(project, root),
            "found": _candidates(note_["want"], project, root),
        }
    except Exception:  # noqa: BLE001 - an unreadable store is not evidence
        logger.warning("upload export read-back failed", exc_info=True)
        return {"error": "readback_failed"}


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: the outcome of one call from its note and an independent read.
    Never raises."""
    try:
        if not note_ or note_.get("error"):
            return {"outcome": "uncertain", "reason": "no_submission"}
        if not isinstance(read_, dict) or "error" in read_:
            return {"outcome": "uncertain", "reason": "readback_failed"}
        new = sorted(set(read_["after"]["ids"]) - set(note_["before"]["ids"]))
        if note_.get("refused"):
            return {
                "outcome": "uncertain" if new else "failed",
                "reason": "not_as_requested",
            }
        found = read_["found"]
        was = note_["before"].get("stamps", {})
        now = read_["after"].get("stamps", {})
        # new against the pre-call store: a new id, or a dedup hit's moved clock
        good = sorted(
            i
            for i, ok in found.items()
            if ok and (i not in was or now.get(i) != was[i])
        )
        if not good:
            return {
                "outcome": "uncertain" if new else "failed",
                "reason": "not_as_requested",
            }
        extra = [i for i in new if i not in good]
        if extra:
            return {
                "outcome": "partial",
                "reason": "extra_edits",
                "paths_extra": extra[:_MAX_PATHS],
            }
        return {"outcome": "completed", "reason": None}
    except Exception:  # noqa: BLE001 - an outcome is always returned
        logger.warning("upload export read-back: classify failed", exc_info=True)
        return {"outcome": "uncertain", "reason": "readback_failed"}


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when the store is unchanged."""
    read_ = read(note_)
    verdict = classify(note_, read_)
    if (
        isinstance(read_, dict)
        and "after" in read_
        and note_
        and read_["after"] == note_.get("before")
    ):
        return {"outcome": "failed", "reason": None}
    if verdict["reason"] in ("no_submission", "readback_failed"):
        return verdict
    return {"outcome": "uncertain", "reason": "changed_before_error"}
