# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A3.6 (AA 43e): the upload-removing tools are read back from the project's
``uploads/`` folder, never from the tool's return.

Moved here: ``delete_upload`` and ``clear_uploads``.

The request is bound to its own store before the call: the active project is
resolved to its registry row and folder (``upload_export_readback._where``),
and every read after the call goes to that folder's ``uploads/``, whatever
project is active by then. The same ``file_id`` in another project (the id is a
hash of the bytes, so two projects can hold it) is never read.

- ``delete_upload``: the request's ``file_id`` was an entry of ``uploads/``
  before and is not after. An id the store cannot hold (not 16 lowercase hex
  characters) or one that was not an entry reads ``failed`` /
  ``nothing_to_delete``: the tool answers ``not_found`` and removed nothing.
- ``clear_uploads``: the ids ``upload_service.list_uploads`` names before the
  call (the uploads the tool deletes: ready uploads of every kind) are all gone
  after. None listed reads ``failed`` / ``nothing_to_clear``; none gone,
  ``failed`` / ``not_cleared``; some gone, ``partial`` / ``not_all_removed``
  with the entries left in ``paths_not_done``.

Any other entry that vanished (an upload the request did not name) is an extra
edit: ``partial`` / ``extra_edits`` when the request itself is satisfied.
Entries that appear, and entries nobody asked about, change no verdict; they
are named by directory entry only, so a poisoned unrelated entry (a stray file,
a directory with an unreadable ``meta.json``, deeply nested JSON) is never read.
A call that raised reads ``failed`` when every entry it named is still there,
else ``uncertain`` / ``changed_before_error``.

Absent is the filesystem's own not-found for the ``uploads/`` folder (an empty
store); a folder that cannot be listed (permission, a file where the folder
is expected) reads uncertain, never an empty store.

Left unverified, and why: ``clear_audit_log`` empties the project's change log
through the changelog router (its "nothing to clear" is that router's own
rule); ``clear_chat_history`` unlinks a chat log whose path exists only in the
live context (``unbound_ctx`` and the rotation file are its own store);
``propose_memory`` stages a proposal in a confirmation queue; the library,
document-value and record tools in ``library_item_readback``'s docstring each
write a store of their own. They stay ``unverified`` and are listed in the
AA 43 issue file.

Limits: removal is judged by the directory entry, not by every file under it:
an upload whose folder could not be removed (the tool's ``in_use``) reads
``failed`` / ``not_deleted`` even if some files inside went. The candidates of
``clear_uploads`` are read under the project's upload lock with a bounded wait
(a busy lock reads uncertain); the read after takes no lock. The read after
lists the folder once.
"""

from __future__ import annotations

import logging
import os
import pathlib

logger = logging.getLogger(__name__)

DELETE = "delete_upload"
CLEAR = "clear_uploads"
_MAX_PATHS = 5


class _Unreadable(Exception):
    """The store cannot be read: not evidence of absence."""


def _entries(uploads: pathlib.Path) -> list[str]:
    """The entry names of ``uploads/``; an absent folder is an empty store."""
    try:
        with os.scandir(uploads) as it:
            return sorted(entry.name for entry in it)
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise _Unreadable(str(uploads)) from exc


def _valid_id(file_id) -> bool:
    from services import upload_service

    return isinstance(file_id, str) and bool(
        upload_service._FILE_ID_RE.fullmatch(file_id)
    )


def _candidates(project, root) -> list[str]:
    """The ids ``clear_uploads`` will delete, listed under the project's upload
    lock with a bounded wait."""
    from harness import campus_file_readback
    from services import upload_service

    lock = upload_service._project_upload_lock(project.name)
    try:
        with campus_file_readback._held([lock]):
            listed = upload_service.list_uploads(project.name, project_dir=root)
    except campus_file_readback._Unreadable as exc:
        raise _Unreadable("lock_busy") from exc
    return sorted(meta.file_id for meta in listed)


def note(tool: str, args: dict) -> dict:
    """The request bound to its project's uploads, and the store before."""
    from fastapi import HTTPException

    from harness import upload_export_readback

    try:
        try:
            project, root = upload_export_readback._where()
        except HTTPException:  # no active project: the tool refuses too
            return {"tool": tool, "refused": True}
        uploads = str(pathlib.Path(root) / "uploads")
        before = _entries(pathlib.Path(uploads))
        if tool == DELETE:
            ids = [args.get("file_id")] if _valid_id(args.get("file_id")) else []
        else:
            ids = _candidates(project, root)
        return {
            "tool": tool,
            "uploads": uploads,
            "ids": [i for i in ids if i in before],
            "before": before,
        }
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("upload store read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def read(note_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    if note_.get("refused"):
        return {"after": None}
    try:
        return {"after": _entries(pathlib.Path(note_["uploads"]))}
    except Exception:  # noqa: BLE001 - an unreadable store is not evidence
        logger.warning("upload store read-back failed", exc_info=True)
        return {"error": "readback_failed"}


def _judge(note_: dict, after: list[str]) -> dict:
    tool, ids, before = note_["tool"], note_["ids"], note_["before"]
    if not ids:
        if tool == DELETE:
            return {"outcome": "failed", "reason": "nothing_to_delete"}
        return {"outcome": "failed", "reason": "nothing_to_clear"}
    left = [i for i in ids if i in after]
    gone_extra = sorted(set(before) - set(after) - set(ids))
    if len(left) == len(ids):
        reason = "not_deleted" if tool == DELETE else "not_cleared"
        return {"outcome": "uncertain" if gone_extra else "failed", "reason": reason}
    if left:
        return {
            "outcome": "partial",
            "reason": "not_all_removed",
            "paths_not_done": [f"/uploads/{i}" for i in left[:_MAX_PATHS]],
        }
    if gone_extra:
        return {
            "outcome": "partial",
            "reason": "extra_edits",
            "paths_extra": [f"/uploads/{i}" for i in gone_extra[:_MAX_PATHS]],
        }
    return {"outcome": "completed", "reason": None}


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: the outcome of one call from its note and an independent read.
    Never raises."""
    try:
        if not note_ or note_.get("error"):
            return {"outcome": "uncertain", "reason": "no_submission"}
        if not isinstance(read_, dict) or "error" in read_:
            return {"outcome": "uncertain", "reason": "readback_failed"}
        if note_.get("refused"):
            return {"outcome": "failed", "reason": "not_as_requested"}
        return _judge(note_, read_["after"])
    except Exception:  # noqa: BLE001 - an outcome is always returned
        logger.warning("upload store read-back: classify failed", exc_info=True)
        return {"outcome": "uncertain", "reason": "readback_failed"}


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when every entry it named is
    still there."""
    read_ = read(note_)
    verdict = classify(note_, read_)
    if verdict["reason"] in ("no_submission", "readback_failed"):
        return verdict
    if note_.get("refused") or all(i in read_["after"] for i in note_["ids"]):
        return {"outcome": "failed", "reason": None}
    return {"outcome": "uncertain", "reason": "changed_before_error"}
