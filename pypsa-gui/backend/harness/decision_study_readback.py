# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A3.6 (AA 43d): the decision-study record tools are read back from the
study's own sidecar, never from the tool's return.

The store is ``<base project folder>/studies/<study_id>.json`` (and its
``<study_id>.<kind>.json`` records). The request is bound before the call: the
``project`` name resolves to the registry row's folder (``find_project``, no ACL
gate, so the note takes no part in the call's own checks) and the ``study_id``
must be a lowercase uuid4 hex; every read after the call goes to that folder and
that id. A same-named study in another project, a twin id or another study's
record never stands in for the request, and a record whose own ``study_id`` is
not the requested one reads uncertain.

Decisions, per tool (the expected value comes from the arguments and the
router's own pure helpers, run on the stored study before the call):

- ``update_decision_study``: every field the request carries holds the value
  ``routers.studies._patched_study`` makes of it (the name, each ``intake`` key
  merged by key, each settings field). A PATCH that carries nothing reads
  failed (``nothing_to_change``); one that left the record as it was (same
  file stamp) reads failed (``nothing_changed``).
- ``set_study_parameter``: the stored ledger's row for the requested key holds
  the row ``routers.studies._ledger_after`` makes of the edit (value, the
  row's own unit, provenance ``user``, status ``customised``, the source or
  ``User entry``), and the record was rewritten. Exactly one row of that key is
  judged; other rows are not read.
- ``delete_decision_study``: the requested record is gone and so are its
  auxiliary records (``findings``, ``run``, ``tornado``, ``report``,
  ``supply_architectures``, ``system_type_map``). A record that goes but leaves an auxiliary
  file reads partial (``not_all_removed``). A study that was not there reads
  failed (``nothing_to_delete``).

A refused or raised call with an unchanged record reads failed; a changed
record that is not the request reads uncertain. Absent is the store's own
not-found only (no file, no ``studies`` folder); a directory where the record
is expected, a record that is not JSON or not the requested study, a
non-finite number in a field the request judges, a record that cannot be read, a
deeply nested one or a lock that stays busy reads uncertain, never absent. An
unrelated study, an unrelated ledger row or an unrelated intake key is never
read, so a bad one cannot change the verdict.

Left unverified, and why (deferred in this slice): ``start_decision_study``
creates a base project, a pack baseline network and an assumptions ledger (a
second renderer of the pack is a ticket of its own); ``abort_decision_study``
stops a run held in process memory; ``run_decision_study``, the adequacy and
investment studies, the business case, the experiments and the campaigns have
their own stores and need their own adapters; ``set_study_criterion``,
``reset_study_criterion`` and ``set_study_boundary`` write the study-chain
basis, a different store; ``run_coupling_loop`` and ``run_frontier_study``
belong to open work elsewhere. They stay ``unverified`` and are listed in the
AA 43 issue file.

Limits: the option forks a delete cascades to (registry rows and their
folders) and the export series it removes are not read, so a delete that
leaves a fork reads completed when the record and its auxiliary files are gone.
A re-seeded ledger (a tariff change) is not compared beyond the request's own
fields. The record is judged by the file, not by what an open study view shows.
A background run that rewrites the record between the call and the read moves
its stamp but not the requested fields, so the verdict is unaffected. The
record is read under the store's write lock with a bounded wait.
"""

from __future__ import annotations

import contextlib
import logging
import os
import pathlib
import stat

from harness import campus_file_readback as _cf
from harness.project_lifecycle_readback import (
    _digest,
    _json_file,
    _same,
    _Unreadable,
)

logger = logging.getLogger(__name__)

UPDATE = "update_decision_study"
PARAM = "set_study_parameter"
DELETE = "delete_decision_study"

_STATUS = (400, 404, 413, 422)  # the routes' own refusals of a request
_MAX_PATHS = 5
_NO_KEY = "<absent>"  # a key the stored dict does not carry


class _Refused(Exception):
    """The route will refuse the request (bad arguments, unknown study)."""


@contextlib.contextmanager
def _locked():
    """The study store's write lock, a bounded wait (a busy lock raises)."""
    from services.study import store

    with _cf._held([store.WRITE_LOCK]):
        yield


def _valid_id(study_id) -> bool:
    from models.study import STUDY_ID_RE

    return isinstance(study_id, str) and bool(STUDY_ID_RE.fullmatch(study_id))


def _resolve(project) -> dict | None:
    """The registry row the request's ``project`` means: ``{id, dir}``, None
    when the registry has no such project."""
    from services import chat_tools, project_registry

    if not isinstance(project, str):
        return None
    with chat_tools._acting() as (db, user):
        row = project_registry.find_project(db, user, project)
        if row is None:
            return None
        return {"id": str(row.id), "dir": str(project_registry.project_dir(row))}


# ── the store, read independently ───────────────────────────────────────────


def _record(ident: dict, study_id: str) -> dict:
    """``{state, stamp, value}`` of the study's sidecar: ``absent``, ``corrupt``
    (not JSON), ``unreadable`` (not the requested study, or not a file) or
    ``ok``. A file that cannot be read raises ``_Unreadable``."""
    path = pathlib.Path(ident["dir"]) / "studies" / f"{study_id}.json"
    with _locked():
        raw = _json_file(path)
    if raw["state"] != "ok":
        return raw
    value = raw["value"]
    if not isinstance(value, dict) or value.get("study_id") != study_id:
        return {"state": "unreadable", "stamp": raw["stamp"]}
    return raw


def _kind(path) -> str:
    """``file``, ``absent`` or ``other`` (something that is not a regular file)."""
    try:
        mode = os.stat(path).st_mode
    except (FileNotFoundError, NotADirectoryError):
        return "absent"
    except OSError as exc:
        raise _Unreadable(str(path)) from exc
    return "file" if stat.S_ISREG(mode) else "other"


def _stamp(path):
    """``[mtime_ns, ino, size, ctime_ns]`` of a file, None when it is not there."""
    try:
        st = os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as exc:
        raise _Unreadable(str(path)) from exc
    return [st.st_mtime_ns, st.st_ino, st.st_size, st.st_ctime_ns]


def _delete_state(ident: dict, study_id: str) -> dict:
    """The record's and each auxiliary record's kind, and the record's stamp (so
    a record edited or re-created between the note and the read is not "the same
    record still there"), read under the lock."""
    from services.study import store

    root = pathlib.Path(ident["dir"]) / "studies"
    with _locked():
        out = {"record": _kind(root / f"{study_id}.json")}
        stamp = _stamp(root / f"{study_id}.json")
        for kind in store.AUX_KINDS:
            out[kind] = _kind(root / f"{study_id}.{kind}.json")
    return {"state": "ok", "kinds": out, "stamp": stamp}


def _view(raw: dict, keys: dict) -> dict:
    """The comparable light state of one read record. ``keys`` names what the
    request asked about: ``intake`` keys, ``settings`` fields and a ledger
    ``row`` key."""
    if raw["state"] != "ok":
        return {"state": raw["state"], "stamp": raw.get("stamp")}
    rec = raw["value"]
    intake = rec.get("intake")
    intake = intake if isinstance(intake, dict) else {}
    out = {
        "state": "ok",
        "stamp": raw["stamp"],
        "name": rec.get("name"),
        "intake": {
            k: _digest(intake[k]) if k in intake else _NO_KEY
            for k in keys.get("intake", ())
        },
        "settings": {k: _digest(rec.get(k)) for k in keys.get("settings", ())},
    }
    if "row" in keys:
        ledger = rec.get("ledger")
        rows = ledger.get("rows") if isinstance(ledger, dict) else None
        if ledger is not None and not isinstance(rows, list):
            return {"state": "unreadable", "stamp": raw["stamp"]}
        mine = [
            r for r in rows or [] if isinstance(r, dict) and r.get("key") == keys["row"]
        ]
        out["rows"] = [
            {f: r.get(f) for f in ("value", "unit", "provenance", "status", "source")}
            for r in mine
        ]
        _digest(out["rows"])  # a non-finite number in the judged row is unreadable
    return out


# ── what each tool must have stored, from the request ───────────────────────


def _study(ident: dict, study_id: str):
    from services.study import store

    return store.load_study(pathlib.Path(ident["dir"]), study_id)


def _want(tool: str, args: dict, ident: dict, study_id: str) -> tuple[dict, dict]:
    """``(want, keys)``: the expected stored fields and the keys to read."""
    from fastapi import HTTPException
    from pydantic import ValidationError

    try:
        if tool == UPDATE:
            return _want_update(args, _study(ident, study_id))
        return _want_param(args, _study(ident, study_id))
    except ValidationError as exc:
        raise _Refused from exc
    except HTTPException as exc:
        if exc.status_code in _STATUS:
            raise _Refused from exc
        raise


def _want_update(args: dict, study) -> tuple[dict, dict]:
    from routers import studies as R

    fields = {
        k: args[k]
        for k in ("name", "step", "intake", "settings")
        if args.get(k) is not None
    }
    body = R.StudyPatch(**fields)
    R._refuse_unless_enabled()
    R._refuse_bad_patch(body)
    dump = R._patched_study(study, body).model_dump(mode="json", by_alias=True)
    want, keys = {}, {"intake": [], "settings": []}
    if body.name is not None:
        want["name"] = dump["name"]
    if body.intake:
        keys["intake"] = list(body.intake)
        want["intake"] = {k: _digest(dump["intake"][k]) for k in body.intake}
    sent = body.settings.model_dump(exclude_unset=True) if body.settings else {}
    if sent:
        keys["settings"] = list(sent)
        want["settings"] = {k: _digest(dump[k]) for k in sent}
    return want, keys


def _want_param(args: dict, study) -> tuple[dict, dict]:
    from routers import studies as R
    from services.study import ledger as study_ledger
    from services.study import library as study_library

    source = args.get("source")
    edit = R.LedgerEdit(
        key=args.get("key"),
        value=args.get("value"),
        unit=args.get("unit"),
        **({"source": source} if source else {}),
    )
    R._refuse_unless_enabled()
    ledger, _stored = R._current_ledger(study)
    try:
        after = R._ledger_after(study, ledger, R.LedgerPut(rows=[edit]), None, R._now())
    except (study_ledger.LedgerEditError, study_library.LibraryError) as exc:
        raise _Refused from exc
    row = next(r for r in after.rows if r.key == edit.key)
    want = {
        "value": row.value,
        "unit": row.unit,
        "provenance": row.provenance,
        "status": row.status,
        "source": row.source,
    }
    return want, {"row": edit.key}


# ── the three entry points ──────────────────────────────────────────────────


def note(tool: str, args: dict) -> dict:
    """The request bound to its project and study, what it must have stored,
    and the store before."""
    try:
        args = dict(args or {})
        study_id = args.get("study_id")
        ident = _resolve(args.get("project")) if _valid_id(study_id) else None
        if ident is None:
            return {"tool": tool, "refused": True}
        if tool == DELETE:
            return {
                "tool": tool,
                "ident": ident,
                "study_id": study_id,
                "before": _delete_state(ident, study_id),
            }
        raw = _record(ident, study_id)
        base = {"tool": tool, "ident": ident, "study_id": study_id}
        if raw["state"] != "ok":
            return {**base, "refused": True, "keys": {}, "before": _view(raw, {})}
        try:
            want, keys = _want(tool, args, ident, study_id)
        except _Refused:
            return {**base, "refused": True, "keys": {}, "before": _view(raw, {})}
        return {**base, "want": want, "keys": keys, "before": _view(raw, keys)}
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("decision study read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def read(note_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    try:
        ident = note_.get("ident")
        if ident is None:
            return {"after": None}
        if note_["tool"] == DELETE:
            return {"after": _delete_state(ident, note_["study_id"])}
        raw = _record(ident, note_["study_id"])
        return {"after": _view(raw, note_["keys"])}
    except Exception:  # noqa: BLE001 - an unreadable store is not evidence
        logger.warning("decision study read-back failed", exc_info=True)
        return {"error": "readback_failed"}


def _miss(note_: dict, after, reason: str = "not_as_requested") -> dict:
    """A store that is not the request: failed only when nothing moved."""
    return {
        "outcome": "failed" if after == note_.get("before") else "uncertain",
        "reason": reason,
    }


def _bad(state: str) -> bool:
    """A record state that is neither the store's not-found nor a record."""
    return state not in ("ok", "absent")


def _judge_update(note_: dict, after: dict) -> dict:
    want, before = note_["want"], note_["before"]
    if not want:
        return {"outcome": "failed", "reason": "nothing_to_change"}
    if after["state"] != "ok":
        return _miss(note_, after)
    if "name" in want and after["name"] != want["name"]:
        return _miss(note_, after)
    for group in ("intake", "settings"):
        if any(after[group].get(k) != v for k, v in want.get(group, {}).items()):
            return _miss(note_, after)
    if after == before:
        return {"outcome": "failed", "reason": "nothing_changed"}
    return {"outcome": "completed", "reason": None}


def _judge_param(note_: dict, after: dict) -> dict:
    want, before = note_["want"], note_["before"]
    if after["state"] != "ok":
        return _miss(note_, after)
    rows = after["rows"]
    if len(rows) > 1:
        return {"outcome": "uncertain", "reason": "ambiguous_row"}
    if not rows or any(not _same(rows[0].get(k), v) for k, v in want.items()):
        return _miss(note_, after)
    if after == before:
        return {"outcome": "failed", "reason": "nothing_changed"}
    return {"outcome": "completed", "reason": None}


def _judge_delete(note_: dict, after: dict) -> dict:
    before = note_["before"]["kinds"]
    kinds = after["kinds"]
    if "other" in before.values() or "other" in kinds.values():
        return {"outcome": "uncertain", "reason": "unreadable"}
    if before["record"] == "absent":
        return {"outcome": "failed", "reason": "nothing_to_delete"}
    if kinds["record"] != "absent":
        return _miss(note_, after)
    left = sorted(k for k, v in kinds.items() if v != "absent")
    if left:
        return {
            "outcome": "partial",
            "reason": "not_all_removed",
            "paths_extra": left[:_MAX_PATHS],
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
        after = read_["after"]
        if note_.get("refused"):
            if after is not None and _bad(after["state"]):
                return {"outcome": "uncertain", "reason": "unreadable"}
            return _miss(note_, after)
        if note_["tool"] == DELETE:
            return _judge_delete(note_, after)
        if _bad(after["state"]):
            return {"outcome": "uncertain", "reason": "unreadable"}
        if note_["tool"] == UPDATE:
            return _judge_update(note_, after)
        return _judge_param(note_, after)
    except Exception:  # noqa: BLE001 - an outcome is always returned
        logger.warning("decision study read-back: classify failed", exc_info=True)
        return {"outcome": "uncertain", "reason": "readback_failed"}


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when the store is unchanged."""
    read_ = read(note_)
    verdict = classify(note_, read_)
    if verdict["reason"] in ("no_submission", "readback_failed", "unreadable"):
        return verdict
    if (
        isinstance(read_, dict)
        and "after" in read_
        and note_
        and read_["after"] == note_.get("before")
    ):
        return {"outcome": "failed", "reason": None}
    return {"outcome": "uncertain", "reason": "changed_before_error"}
