# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A3.6 (AA 43e): the Library item and tariff tools, read back from the Library
store and the project's commercial config, never from the tool's return.

Moved here: ``put_library_item``, ``import_urdb_tariff`` and ``attach_tariff``.

What each must have stored is taken from the request before the call, with the
store's own pure helpers (``items.prepare_item``, the URDB importer, the
attach plan), so the read after the call compares the store with the request:

- ``put_library_item`` / ``import_urdb_tariff``: the latest row of the request's
  own ``(kind, name)`` in the acting user's organization carries the digest
  ``prepare_item`` makes of the request, and its stored file is there and
  hashes to that digest (``items.payload_bytes``). A row that is new (its
  version or hash moved) must also hold the meta the request makes. A dedup
  hit (the latest version already had that digest) counts as stored; its old
  meta is not compared, because the store does not rewrite it. A same name of
  another kind, or another name of the same kind, never stands in for it.
- ``attach_tariff``: the project's ``commercial.import_tariff_ref`` is the Library
  ref the attach plan resolved before the call (kind, id, version, hash) and the
  inline tariff copy beside it digests to that ref's hash. The tool sets the
  ref to a value, so an end state equal to the request reads completed even
  when it was already so before the call. The config is process memory
  (the active context's solver config), so its verdicts carry
  ``check: process_local``; a config that is gone or not a mapping reads
  uncertain.

A refused or raised call with the request's own row (or config) unchanged reads
failed; an own row that changed into something that is not the request reads
uncertain; other Library rows that changed read ``partial`` / ``extra_edits``
when the request itself is satisfied, and change no other verdict. Absent is
the store's own not-found only (no row for the name); a stored file that is
missing, a directory where the file is expected or one that no longer hashes to
the row reads uncertain, never absent.

Left unverified, and why: ``apply_library_reference`` and
``apply_document_values`` / ``apply_commercial_document_values`` write
components into the live network (a network-edit family, PR #2723's
territory); ``set_finance_inputs``, ``set_weather_choice``, ``set_requirement``,
``put_stress_scenarios``, ``record_asset_health``, ``save_fmea_worksheet`` and
``define_participants`` each write a different project-file or session store
with its own normaliser that a read-back would have to re-run (a ticket per
store); ``clear_audit_log`` and ``clear_chat_history`` empty a log whose
"nothing to clear" and rotation rules are their own store;
``propose_memory`` stages a pending proposal in the confirmation queue. They
stay ``unverified`` and are listed in the AA 43 issue file.

Limits: only the acting user's own organization is read (the tools never pass
an ``org_id``). Only (version, hash) of other Library rows is compared; their
files are never read, so a poisoned unrelated item changes no verdict. The
version of a new row must be above the one before. A concurrent writer in the
same organization reads as an extra edit. The attach read does not re-run the
solver-config route's binding; it reads what the route stored. A call that
raised between the note and the read is judged by the own row alone. A dedup hit
whose requested meta differs from the stored one reads failed/meta_not_stored
(the store keeps the old meta). Meta holding a NaN never compares equal, so such
a new row reads uncertain/not_as_requested.
"""

from __future__ import annotations

import logging

from fastapi import HTTPException

logger = logging.getLogger(__name__)

PUT = "put_library_item"
URDB = "import_urdb_tariff"
ATTACH = "attach_tariff"
ITEM_TOOLS = frozenset({PUT, URDB})
_MAX_PATHS = 5
_REF_KEYS = ("kind", "id", "version", "hash")


class _Refused(Exception):
    """The call will be refused by the tool or the route (bad request)."""


def _same(a, b) -> bool:
    """Equal and of one type: ``True`` is not ``1``."""
    return type(a) is type(b) and a == b


# ── what the request must have stored ───────────────────────────────────────


def _prepared(tool: str, args: dict):
    """``(kind, name, PreparedItem)`` as the store would write it, or
    ``_Refused`` where the tool or route refuses."""
    from routers import library as R
    from services import chat_tools
    from services.library import items as I
    from services.library import urdb as U

    try:
        if tool == PUT:
            if not isinstance(args.get("name"), str):
                raise _Refused
            kind = R.ItemKind(args.get("kind")).value
            body = R.ItemIn(payload=args.get("payload"), meta=args.get("meta") or {})
            name = R._item_name(args["name"])
            return kind, name, I.prepare_item(kind, name, body.payload, body.meta)
        if not isinstance(args.get("name"), str):
            raise _Refused
        body = chat_tools._urdb_request(
            args.get("file_id"),
            args["name"],
            args.get("cyclic_year", False),
            args.get("accept_partial", False),
            args.get("valid_from"),
            args.get("item_index"),
            args.get("tariff_id"),
            args.get("jurisdiction"),
        )
        name = R._item_name(body.name)
        tariff, _refusals, notes = U.urdb_to_tariff(
            body.urdb_response,
            name=name,
            cyclic_year=body.cyclic_year,
            accept_partial=body.accept_partial,
            tariff_id=body.tariff_id,
            jurisdiction=body.jurisdiction,
            valid_from=body.valid_from,
        )
        meta = {
            "source": "urdb",
            "provider": "OpenEI URDB",
            "notes": notes,
            "description": str(body.urdb_response.get("label") or "")[:500] or None,
        }
        return (
            "tariff",
            name,
            I.prepare_item("tariff", name, tariff.model_dump(mode="json"), meta),
        )
    except (ValueError, HTTPException) as exc:
        # ValueError: a bad kind, payload or meta, a common name, a tariff with
        # no currency, a refused URDB rate; HTTPException: the route's name rule
        # or the tool's own refusal (no active project, no such upload).
        raise _Refused from exc


# ── the stores ──────────────────────────────────────────────────────────────


def _library_org(db, user):
    from services import library_acl

    return library_acl.org_of(db, user)


def _items(db, org) -> dict:
    """``"kind/name" -> [latest version, hash]`` of every row of the org. Only
    these two columns are read; no file is opened."""
    from sqlalchemy import select

    from db.models import LibraryItem

    out: dict = {}
    rows = db.execute(
        select(
            LibraryItem.kind, LibraryItem.name, LibraryItem.version, LibraryItem.hash
        ).where(LibraryItem.org_id == org)
    ).all()
    for kind, name, version, digest in rows:
        key = f"{kind}/{name}"
        if key not in out or version > out[key][0]:
            out[key] = [version, digest]
    return out


def _own(db, org, kind: str, name: str) -> dict:
    """The request's own latest row: absent (no row), unreadable (the stored
    file cannot vouch for the row) or ok with its version, hash and meta."""
    from services.library import items as I
    from services.library.series_store import LibraryRefNotFound, LibraryRefStale

    ref = I.latest_ref(db, org, kind, name)
    if ref is None:
        return {"state": "absent"}
    try:
        I.payload_bytes(db, org, kind, name, ref.version, ref.hash)
    except LibraryRefNotFound:
        return {"state": "absent"}
    except LibraryRefStale:
        # missing, unreadable, a directory in its place, or modified
        return {"state": "unreadable"}
    return {
        "state": "ok",
        "version": ref.version,
        "hash": ref.hash,
        "meta": I.item_meta(db, org, ref),
    }


def _commercial() -> dict:
    """The active solver config's commercial block as far as the tariff goes:
    the ref (four keys) and the digest of the inline copy."""
    from routers import simulation
    from models.commercial import Tariff
    from services.commercial import hashing as H

    cfg = simulation._state["solver_config"]
    if cfg is None:
        return {"state": "gone"}
    commercial = getattr(cfg, "commercial", None)
    if commercial is None:
        return {"state": "ok", "ref": None, "digest": None}
    if not isinstance(commercial, dict):
        return {"state": "gone"}
    ref = commercial.get("import_tariff_ref")
    inline = commercial.get("import_tariff")
    digest = None
    if inline is not None:
        try:
            digest = H.library_item_digest(Tariff.model_validate(inline))
        except ValueError:  # an inline copy that is not a tariff digests to nothing
            digest = None
    if isinstance(ref, dict):
        ref = {k: ref.get(k) for k in _REF_KEYS}
    else:
        ref = None
    return {"state": "ok", "ref": ref, "digest": digest}


# ── the three entry points ──────────────────────────────────────────────────


def note(tool: str, args: dict) -> dict:
    """The request, what it must have stored, and the store before."""
    from services import chat_tools

    try:
        args = dict(args or {})
        if tool == ATTACH:
            try:
                if not isinstance(args.get("name"), str):
                    raise _Refused
                ref, _commercial_plan, _replaced = chat_tools._attach_tariff_plan(
                    args["name"], args.get("version"), bool(args.get("replace_inline"))
                )
            except (_Refused, HTTPException):
                return {"tool": tool, "refused": True, "before": _commercial()}
            return {
                "tool": tool,
                "want": {"ref": {k: ref[k] for k in _REF_KEYS}},
                "before": _commercial(),
            }
        with chat_tools._acting() as (db, user):
            org = _library_org(db, user)
            if org is None:
                return {"tool": tool, "refused": True, "org": None}
            try:
                kind, name, prepared = _prepared(tool, args)
            except _Refused:
                return {
                    "tool": tool,
                    "refused": True,
                    "org": str(org),
                    "before": _items(db, org),
                }
            return {
                "tool": tool,
                "org": str(org),
                "kind": kind,
                "name": name,
                "key": f"{kind}/{name}",
                "want": {"hash": prepared.digest, "meta": prepared.meta.model_dump()},
                "before": _items(db, org),
            }
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("library item read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def read(note_: dict | None) -> dict:
    from services import chat_tools

    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    try:
        if note_["tool"] == ATTACH:
            return {"after": _commercial()}
        if note_.get("org") is None:
            return {"after": None}
        with chat_tools._acting() as (db, user):
            org = _library_org(db, user)
            if str(org) != note_["org"]:
                return {"error": "other_org"}
            out = {"after": _items(db, org)}
            if not note_.get("refused"):
                out["own"] = _own(db, org, note_["kind"], note_["name"])
            return out
    except Exception:  # noqa: BLE001 - an unreadable store is not evidence
        logger.warning("library item read-back failed", exc_info=True)
        return {"error": "readback_failed"}


def _unchanged(note_: dict, after) -> bool:
    """The request's own entry is as it was: the own row, or the tariff config."""
    before = note_.get("before")
    if note_["tool"] == ATTACH:
        return after == before
    key = note_.get("key")
    if key is None:  # a refused request has no own row: the whole store
        return after == before
    return after.get(key) == before.get(key)


def _miss(note_: dict, after, reason: str = "not_as_requested") -> dict:
    """A store that is not the request: failed only when the own entry did not move."""
    return {
        "outcome": "failed" if _unchanged(note_, after) else "uncertain",
        "reason": reason,
    }


def _judge_item(note_: dict, read_: dict) -> dict:
    after = read_["after"]
    if note_.get("refused"):
        return _miss(note_, after)
    before, own, want, key = note_["before"], read_["own"], note_["want"], note_["key"]
    if own["state"] == "unreadable":
        return {"outcome": "uncertain", "reason": "stored_unreadable"}
    if own["state"] == "absent":
        if key in before:  # a row that was there is gone: not a store failure
            return {"outcome": "uncertain", "reason": "not_as_requested"}
        return {"outcome": "failed", "reason": "not_stored"}
    if own["hash"] != want["hash"]:
        return _miss(note_, after)
    moved = after.get(key) != before.get(key)
    if moved:
        old = before.get(key)
        if (old is not None and own["version"] <= old[0]) or own["meta"] != want[
            "meta"
        ]:
            return {"outcome": "uncertain", "reason": "not_as_requested"}
    elif own["meta"] != want["meta"]:
        # a dedup hit does not rewrite meta: the requested meta was not stored
        return {"outcome": "failed", "reason": "meta_not_stored"}
    extra = sorted(
        f"/library/{k}"
        for k in set(before) | set(after)
        if k != key and before.get(k) != after.get(k)
    )
    if extra:
        return {
            "outcome": "partial",
            "reason": "extra_edits",
            "paths_extra": extra[:_MAX_PATHS],
        }
    return {"outcome": "completed", "reason": None}


def _judge_attach(note_: dict, after: dict) -> dict:
    if after["state"] != "ok" or note_["before"]["state"] != "ok":
        return {"outcome": "uncertain", "reason": "process_state_gone"}
    if note_.get("refused"):
        return _miss(note_, after)
    want = note_["want"]["ref"]
    ref = after["ref"]
    right = (
        ref is not None
        and all(_same(ref[k], want[k]) for k in _REF_KEYS)
        and after["digest"] == want["hash"]
    )
    if not right:
        return _miss(note_, after)
    return {"outcome": "completed", "reason": None}


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: the outcome of one call from its note and an independent read.
    Never raises. ``attach_tariff`` verdicts carry ``check: process_local``."""
    try:
        if not note_ or note_.get("error"):
            verdict = {"outcome": "uncertain", "reason": "no_submission"}
        elif not isinstance(read_, dict) or "error" in read_:
            verdict = {"outcome": "uncertain", "reason": "readback_failed"}
        elif note_["tool"] == ATTACH:
            verdict = _judge_attach(note_, read_["after"])
        elif note_.get("org") is None:
            verdict = {"outcome": "failed", "reason": "not_as_requested"}
        else:
            verdict = _judge_item(note_, read_)
    except Exception:  # noqa: BLE001 - an outcome is always returned
        logger.warning("library item read-back: classify failed", exc_info=True)
        verdict = {"outcome": "uncertain", "reason": "readback_failed"}
    if isinstance(note_, dict) and note_.get("tool") == ATTACH:
        verdict = {**verdict, "check": "process_local"}
    return verdict


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when the own entry is unchanged."""
    read_ = read(note_)
    verdict = classify(note_, read_)
    if verdict["reason"] in ("no_submission", "readback_failed", "process_state_gone"):
        out = verdict
    elif (
        isinstance(read_, dict)
        and "after" in read_
        and _unchanged(note_, read_["after"])
    ):
        out = {"outcome": "failed", "reason": None}
        if note_["tool"] == ATTACH:
            out["check"] = "process_local"
    else:
        out = {"outcome": "uncertain", "reason": "changed_before_error"}
        if note_["tool"] == ATTACH:
            out["check"] = "process_local"
    return out
