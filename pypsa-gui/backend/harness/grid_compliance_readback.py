# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A3.6 (AA 43g): the six grid-compliance write tools are read back from the
project's tracker file (``<project>/grid_compliance/tracker.json``), never
from the tool's return.

Moved here: ``grid_compliance_set_status``, ``_set_data``, ``_freeze``,
``_log_comment``, ``_answer_comment`` and ``_build_pack``.

The request is bound to its own project before the call (the registry row
``upload_export_readback._where`` resolves), and the tracker is read after
from that project, whatever project is active by then. Only the deliverable
the request names is judged; every read is of its row in ``store.load``.

- ``set_status``: the row's status is the request's (a set to the status it
  already had is completed); a move to ``submitted`` or later also holds a
  submission record.
- ``set_data``: the row's data list equals the request's parsed items.
- ``freeze``: the row holds a ``gc-01`` freeze whose model set reads back
  from the project's model-set store under the freeze's id. A freeze whose
  content equals the one before reads ``uncertain`` / ``freeze_unchanged``
  (a re-freeze inside the same second of the same inputs looks the same as
  a no-op), never completed.
- ``log_comment``: exactly one new comment (an id not there before) holds
  the request's fields (defaults filled as the route's body does).
- ``answer_comment``: the named comment holds every field sent; a
  ``pack_version`` is read as the comment's ``pack`` equal to that version's
  entry in the row's packs. A call that sent no field reads ``failed`` /
  ``nothing_to_change``. A field not sent that changed (``updated_at``
  aside) is ``partial`` / ``extra_edits``.
- ``build_pack``: the row's packs grew by exactly one, its version the
  count before plus one.

A request the tool refuses (unknown deliverable or status, an item or
comment body that does not validate, a comment id not in the row) reads
``failed`` / ``not_as_requested`` if the call nevertheless returned. A call
that raised reads ``failed`` when the row is unchanged, else ``uncertain`` /
``changed_before_error``. An absent tracker file is an empty tracker (the
store's own not-found); a file that cannot be read reads ``uncertain``.

Limits: ``build_pack`` is read from the pack record (version and manifest
digest) only; the ZIP itself (the agent export) is not opened, and its bytes
are not deterministic. ``freeze`` checks that the stored model set reads and
filed under the freeze's id, not that the freeze is fresh against the current
inputs (that hashes the network). Other deliverables and the in-force check
are not judged. The write is not compared with a concurrent edit of the same
row: a second comment logged in the same window leaves ours reading completed
(there is no revision counter), and a comment edited by another call within the
same clock second cannot be told from the new one. An answer whose unsent field
moved, and a logged comment edited later, read ``uncertain`` (another writer's
edit). An invalid row for another deliverable makes the store refuse the whole
tracker, so the verdict reads ``uncertain`` rather than a per-row judgement. A
model set that is corrupt or filed under another id reads ``uncertain`` /
``readback_failed`` (only a missing file reads absent). A re-freeze in the same
second stores an equal freeze, which reads ``uncertain`` / ``freeze_unchanged``
and never completed: the read cannot tell it from a call that stored nothing.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

_MAX_PATHS = 5

SET_STATUS = "grid_compliance_set_status"
SET_DATA = "grid_compliance_set_data"
FREEZE = "grid_compliance_freeze"
LOG = "grid_compliance_log_comment"
ANSWER = "grid_compliance_answer_comment"
PACK = "grid_compliance_build_pack"


def _row(project, code) -> dict | None:
    """The deliverable's row as plain data; None when the tracker has none."""
    from services.grid_compliance import store

    entry = store.load(project).deliverables.get(code)
    return entry.model_dump() if entry is not None else None


def _want(tool: str, args: dict, before: dict | None):
    """What the request asks for; raises ``_Refused`` for one the tool refuses."""
    from pydantic import ValidationError

    from routers import grid_compliance as route
    from services.grid_compliance import catalogue as cat
    from services.grid_compliance.store import DataItem

    try:
        if tool == SET_STATUS:
            if args.get("status") not in cat.RANK:
                raise _Refused
            return args["status"]
        if tool == SET_DATA:
            items = args.get("items")
            if not isinstance(items, list) or len(items) > 200:
                raise _Refused
            parsed = [DataItem.model_validate(i).model_dump() for i in items]
            if len({i["item_id"] for i in parsed}) != len(parsed):
                raise _Refused
            return parsed
        fields = {k: v for k, v in args.items() if k not in ("code", "comment_id")}
        if tool == LOG:
            return route.CommentBody(**fields).model_dump()
        if tool == ANSWER:
            comments = (before or {}).get("comments", [])
            if not any(c["comment_id"] == args.get("comment_id") for c in comments):
                raise _Refused
            return route.CommentPatch(**fields).model_dump(exclude_none=True)
    except (ValidationError, TypeError) as exc:
        raise _Refused from exc
    return None


class _Refused(Exception):
    """The tool refuses this request."""


def note(tool: str, args: dict) -> dict:
    """The request bound to its project, and the deliverable's row before."""
    from fastapi import HTTPException

    from harness import upload_export_readback
    from services.grid_compliance import catalogue as cat
    from services.grid_compliance.store import GridComplianceError

    try:
        try:
            project, _root = upload_export_readback._where()
        except HTTPException:  # no active project: the tool refuses too
            return {"tool": tool, "refused": True}
        code = args.get("code")
        if code not in cat.BY_CODE:
            return {"tool": tool, "refused": True}
        try:
            before = _row(project, code)
        except GridComplianceError:  # an unreadable store is not evidence
            return {"tool": tool, "error": True}
        try:
            want = _want(tool, args, before)
        except _Refused:
            return {"tool": tool, "refused": True}
        return {
            "tool": tool,
            "project": project,
            "code": code,
            "comment_id": args.get("comment_id"),
            "want": want,
            "before": before,
        }
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("grid compliance read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def _model_set_present(project, freeze: dict) -> bool:
    """Whether the freeze's model set reads from the project's model-set store
    (``model_sets.read`` also refuses a file filed under another id)."""
    from services.grid_compliance import model_sets, tracker

    path = tracker.model_sets_dir(project) / f"{freeze['model_set_id']}.json"
    try:
        model_sets.read(path)
    except FileNotFoundError:
        return False
    return True


def read(note_: dict | None) -> dict:
    from services.grid_compliance.store import GridComplianceError

    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    if note_.get("refused"):
        return {"after": None}
    try:
        project, after = note_["project"], _row(note_["project"], note_["code"])
        out = {"after": after}
        if note_["tool"] == FREEZE and after and after["freeze"]:
            out["model_set"] = _model_set_present(project, after["freeze"])
        return out
    except GridComplianceError:
        return {"error": "readback_failed"}
    except Exception:  # noqa: BLE001 - an unreadable store is not evidence
        logger.warning("grid compliance read-back failed", exc_info=True)
        return {"error": "readback_failed"}


def _fail(reason: str) -> dict:
    return {"outcome": "failed", "reason": reason}


def _comment(row: dict | None, comment_id) -> dict | None:
    return next(
        (c for c in (row or {}).get("comments", []) if c["comment_id"] == comment_id),
        None,
    )


def _judge_answer(note_: dict, after: dict | None) -> dict:
    want = dict(note_["want"])
    version = want.pop("pack_version", None)
    if not want and version is None:
        return _fail("nothing_to_change")
    old, new = (
        _comment(note_["before"], note_["comment_id"]),
        _comment(after, note_["comment_id"]),
    )
    if new is None or any(new[k] != v for k, v in want.items()):
        return _fail("not_as_requested")
    if version is not None:
        ref = next((p for p in after["packs"] if p["version"] == version), None)
        if ref is None or new["pack"] != ref:
            return _fail("not_as_requested")
    sent = set(want) | ({"pack"} if version is not None else set())
    extra = sorted(
        k for k in old if k not in sent and k != "updated_at" and old[k] != new[k]
    )
    if extra:
        # the tool writes only the sent fields (and the pack), so another
        # field moving is another writer's edit between the note and the read
        return {
            "outcome": "uncertain",
            "reason": "extra_edits",
            "paths_extra": extra[:_MAX_PATHS],
        }
    return {"outcome": "completed", "reason": None}


def _judge_log(note_: dict, after: dict | None) -> dict:
    seen = {c["comment_id"] for c in (note_["before"] or {}).get("comments", [])}
    new = [c for c in (after or {}).get("comments", []) if c["comment_id"] not in seen]
    if not new:
        return _fail("not_logged")
    hits = [c for c in new if all(c[k] == v for k, v in note_["want"].items())]
    if not hits:
        if any(c["updated_at"] != c["created_at"] for c in new):
            # logged, then edited by another call: not judgeable as a failure
            return {"outcome": "uncertain", "reason": "not_as_requested"}
        return _fail("not_as_requested")
    if len(hits) > 1:
        return {"outcome": "uncertain", "reason": "ambiguous"}
    return {"outcome": "completed", "reason": None}


def _judge_pack(note_: dict, after: dict | None) -> dict:
    count = len((note_["before"] or {}).get("packs", []))
    packs = (after or {}).get("packs", [])
    if len(packs) <= count:
        return _fail("not_recorded")
    if len(packs) > count + 1:
        return {"outcome": "uncertain", "reason": "extra_packs"}
    if packs[-1]["version"] != count + 1:
        return _fail("not_as_requested")
    return {"outcome": "completed", "reason": None}


def _judge_freeze(note_: dict, read_: dict) -> dict:
    after = read_["after"]
    freeze = (after or {}).get("freeze")
    if not freeze or freeze["source"] != "gc-01":
        return _fail("not_frozen")
    if not read_.get("model_set"):
        return _fail("model_set_missing")
    if freeze == (note_["before"] or {}).get("freeze"):
        return {"outcome": "uncertain", "reason": "freeze_unchanged"}
    return {"outcome": "completed", "reason": None}


def _judge(note_: dict, read_: dict) -> dict:
    tool, after = note_["tool"], read_["after"]
    if tool == SET_STATUS:
        want = note_["want"]
        from services.grid_compliance import catalogue as cat

        late = cat.RANK[want] >= cat.RANK[cat.SUBMITTED]
        before = note_["before"] or {}
        # the store appends a submission only when none is on record yet
        on_record = cat.RANK[before.get("status", "not_started")] >= cat.RANK[
            cat.SUBMITTED
        ] and bool(before.get("submissions"))
        grew = len((after or {}).get("submissions", [])) > len(
            before.get("submissions", [])
        )
        if (after or {}).get("status") != want or (late and not on_record and not grew):
            return _fail("not_set")
    elif tool == SET_DATA:
        if (after or {}).get("data") != note_["want"]:
            return _fail("not_set")
    elif tool == FREEZE:
        return _judge_freeze(note_, read_)
    elif tool == LOG:
        return _judge_log(note_, after)
    elif tool == ANSWER:
        return _judge_answer(note_, after)
    else:
        return _judge_pack(note_, after)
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
            return _fail("not_as_requested")
        return _judge(note_, read_)
    except Exception:  # noqa: BLE001 - an outcome is always returned
        logger.warning("grid compliance read-back: classify failed", exc_info=True)
        return {"outcome": "uncertain", "reason": "readback_failed"}


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when the row is unchanged."""
    read_ = read(note_)
    if not note_ or note_.get("error"):
        return {"outcome": "uncertain", "reason": "no_submission"}
    if "error" in read_:
        return {"outcome": "uncertain", "reason": "readback_failed"}
    if note_.get("refused") or read_["after"] == note_["before"]:
        return {"outcome": "failed", "reason": None}
    return {"outcome": "uncertain", "reason": "changed_before_error"}
