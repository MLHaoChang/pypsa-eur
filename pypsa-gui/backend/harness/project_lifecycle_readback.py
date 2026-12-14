# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A3.6 (AA 43b): the project-lifecycle tools that write the project store (the
registry's DB rows and the project folder's files) are read back from that
store, never from the tool's return.

The project is bound to the REQUEST before the call: the request's ``name`` is
resolved to the registry row's id and folder (``find_project``, no ACL gate, so
the note takes no part in the call's own checks), and every read after the call
goes to that row id and that folder. A same-named project of another org, a
renamed twin or a snapshot of another project never stands in for it.

Decisions, per tool (the expected value comes from the arguments and the
router's own pure helpers, taken before the call):

- ``update_project_layout``: ``layout.json`` parses to the document the request
  carries (compared as canonical JSON, so key order and whitespace do not
  matter). An identical earlier file only reads completed when the file was
  rewritten (its stamp moved).
- ``update_project_settings``: every requested key of the ``settings`` table in
  ``metadata.json`` holds the value the router's own request model gives it
  (``null`` = the key is gone). Other keys are not compared with the request, but
a non-finite number in any stored key reads uncertain. A rewrite that left
  the table as it was reads completed only when the file's stamp moved.
- ``update_project_scenario_metadata``: the registry row holds the description
  and category the router's helpers make of the request (stripped, ``null``
  clears), and its ``updated_at`` moved.
- ``rename_project``: the registry row of the REQUESTED project (by id) is named
  the stripped ``new_name`` and its folder is there when it was before.
- ``delete_project``: the requested row (and, with ``cascade``, the descendants
  it had before the call) is gone from the registry and its folder is gone. A
  row of another project that stays is not judged.
- ``create_project_snapshot``: a NEW ``snapshots/<id>/`` of the requested
  project (id absent before the call, suffixed with the label's slug) whose
  ``snapshot.json`` carries the stripped, capped label and message, whose
  capture manifest (the capture's last step) is there and whose ``network.nc``
  hashes like the project's own. A second new matching snapshot is an extra
  edit.
- ``delete_project_snapshot``: the requested id was a snapshot of the requested
  project before and is gone after. Another snapshot gone with it is an extra
  edit; deleting another id leaves the target present.

A call that did nothing never reads completed: an empty settings or scenario
update, a rename to the name the project already had, a delete of a snapshot
that was not there and a write that left the file and the row as they were read
failed with a reason (``nothing_to_change``, ``nothing_to_delete``,
``nothing_changed``).

A refused or raised call with an unchanged store reads failed; a changed store
that is not the request reads uncertain; unrelated changes are partial. Absent
is the store's own not-found only (no file, no row, no directory entry); a file
or directory that cannot be read, a non-finite number, an unreadable
``snapshot.json`` or a store that raises reads uncertain, never absent.

Left unverified, and why (``activate_project``, ``load_project``,
``save_project``, ``save_project_as``, ``save_project_a_copy``,
``restore_project_snapshot``, ``create_project_from_template``,
``import_project_bundle``, ``update_meta``, ``update_project_flow_scope``,
``set_project_sites``, ``set_site_anchor``, ``set_site_connection``): the first
three switch or load the live session's network (the effect is a session
binding, not a stored row); the saves and the restore write a whole bundle
whose expected bytes have no second renderer here; the two creators and the
bundle import build a new project from a template or an upload (a second
renderer of the template is a ticket of its own); the flow scope is normalised
by a service the read-back would have to re-run, and the sites and the site
connection write into the live network's component rows. They stay
``unverified`` and are listed in the AA 43 issue file.

Limits: the folder's ``metadata.json`` mirrors (a scenario edit's description,
a rename's name and parent pointers) are not read, the registry row is the
authority. A settings or layout write is judged by the file, not by what the
open network shows. A snapshot's ``network.nc`` is compared with the project's
file at read time, so a save between the call and the read reads uncertain. A
non-dict layout reads not completed (the route takes an object). Directory
removal is judged by the entry, not by every file under it. A project deleted and
re-created under the same name in the same call reads partial/not_all_removed (safe,
not a precise reason). The registry is read
through a fresh database session per call.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import pathlib
import re
import uuid

logger = logging.getLogger(__name__)

LAYOUT = "update_project_layout"
SETTINGS = "update_project_settings"
SCENARIO = "update_project_scenario_metadata"
RENAME = "rename_project"
DELETE = "delete_project"
SNAP_CREATE = "create_project_snapshot"
SNAP_DELETE = "delete_project_snapshot"

_STATUS = (400, 404, 413, 422)  # the routes' own refusals of a request
_MAX_PATHS = 5
_SETTING_KEYS = ("derive_lengths_from_geometry", "backup_autonomy_h", "poc_xr")
_ABSENT = {"state": "absent"}


class _Unreadable(Exception):
    """The store cannot be read: not evidence of absence."""


class _Refused(Exception):
    """The call will be refused by the route (bad arguments, unknown project)."""


# ── small readers ───────────────────────────────────────────────────────────


def _digest(value) -> str:
    """sha256 of the canonical JSON of ``value``; a non-finite number is
    unreadable, never equal to anything."""
    try:
        text = json.dumps(value, sort_keys=True, allow_nan=False)
    except ValueError as exc:
        raise _Unreadable("non-finite") from exc
    return hashlib.sha256(text.encode()).hexdigest()


def _exists(path) -> bool:
    """Absent is the filesystem's own not-found; any other error is unreadable."""
    try:
        os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError as exc:
        raise _Unreadable(str(path)) from exc
    return True


def _json_file(path) -> dict:
    """``{"state": absent|corrupt|ok, "stamp", "value"}`` of one JSON file. A
    file that is not valid JSON is not the one asked for (``corrupt``); one that
    cannot be read raises ``_Unreadable``."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
            st = os.fstat(handle.fileno())
    except (FileNotFoundError, NotADirectoryError):
        return dict(_ABSENT)
    except OSError as exc:
        raise _Unreadable(str(path)) from exc
    stamp = [st.st_mtime_ns, st.st_ino, st.st_size, st.st_ctime_ns]
    try:
        return {"state": "ok", "stamp": stamp, "value": json.loads(raw.decode())}
    except ValueError:  # JSONDecodeError and UnicodeDecodeError are ValueErrors
        return {"state": "corrupt", "stamp": stamp}


def _row(db, pid: str):
    from db.models import Project

    return db.get(Project, uuid.UUID(pid))


def _resolve(name, *, descendants: bool = False) -> dict | None:
    """The registry row the request's ``name`` means: ``{id, name, dir}`` (and
    ``children``), None when the registry has no such project."""
    from services import chat_tools, project_registry

    if not isinstance(name, str):
        raise _Refused
    with chat_tools._acting() as (db, user):
        project = project_registry.find_project(db, user, name)
        if project is None:
            return None
        ident = {
            "id": str(project.id),
            "name": project.name,
            "dir": str(project_registry.project_dir(project)),
        }
        if descendants:
            ident["children"] = [
                {
                    "id": str(c.id),
                    "name": c.name,
                    "dir": str(project_registry.project_dir(c)),
                }
                for c in project_registry.descendants(db, project)
            ]
        return ident


# ── what each tool must have stored, from the request ───────────────────────


def _same(a, b) -> bool:
    """Equal and of one type: ``True`` is not ``1``."""
    return type(a) is type(b) and a == b


def _want(tool: str, args: dict, ident: dict):
    from fastapi import HTTPException
    from pydantic import ValidationError

    try:
        return _build(tool, args, ident)
    except ValidationError as exc:
        raise _Refused from exc
    except HTTPException as exc:
        if exc.status_code in _STATUS:
            raise _Refused from exc
        raise


def _build(tool: str, args: dict, ident: dict):
    if tool == LAYOUT:
        from routers.projects import _serialized_layout

        layout = args.get("layout")
        if not isinstance(layout, dict):
            raise _Refused
        return {"digest": _digest(json.loads(_serialized_layout(layout)))}
    if tool == SETTINGS:
        from models.schemas import UpdateProjectSettingsRequest

        sent = {k: args[k] for k in _SETTING_KEYS if k in args}
        return {
            "keys": UpdateProjectSettingsRequest(**sent).model_dump(exclude_unset=True)
        }
    if tool == SCENARIO:
        from models.schemas import UpdateScenarioRequest
        from routers.projects import _reject_legacy_tag, _validated_scenario_type

        sent = {k: args[k] for k in ("description", "scenario_type") if k in args}
        submitted = UpdateScenarioRequest(**sent).model_dump(exclude_unset=True)
        out = {}
        if "description" in submitted:
            out["scenario_description"] = _reject_legacy_tag(
                (submitted["description"] or "").strip() or None
            )
        if "scenario_type" in submitted:
            out["scenario_type"] = _validated_scenario_type(submitted["scenario_type"])
        return {"keys": out}
    if tool == RENAME:
        from models.schemas import RenameProjectRequest

        new_name = RenameProjectRequest(new_name=args.get("new_name")).new_name.strip()
        if not new_name:
            raise _Refused
        return {"new_name": new_name}
    if tool == DELETE:
        return {"cascade": bool(args.get("cascade"))}
    if tool == SNAP_CREATE:
        from routers.snapshots import _slugify_label

        label, message = args.get("label"), args.get("message")
        if not isinstance(label, str) or not (
            message is None or isinstance(message, str)
        ):
            raise _Refused
        return {
            "label": label.strip()[:80],
            "message": (message or "").strip()[:2000],
            "slug": _slugify_label(label),
        }
    # SNAP_DELETE
    if not isinstance(args.get("snapshot_id"), str):
        raise _Refused
    return {"snapshot_id": args["snapshot_id"]}


# ── the store, read independently ───────────────────────────────────────────


def _snapshots(directory) -> dict:
    """Snapshot id -> light state of ``snapshots/<id>/``. A symlink out of the
    tree is no snapshot (the service's own rule); an unreadable one is
    ``unreadable``, never absent."""
    root = pathlib.Path(directory) / "snapshots"
    try:
        entries = list(root.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return {}
    except OSError as exc:
        raise _Unreadable(str(root)) from exc
    out = {}
    for child in entries:
        if child.name.startswith("."):
            continue
        try:
            if not child.is_dir():
                continue
            if not child.resolve().is_relative_to(root.resolve()):
                continue
            meta = _json_file(child / "snapshot.json")
            value = meta.get("value")
            if meta["state"] == "absent":
                out[child.name] = {"state": "incomplete"}
            elif meta["state"] != "ok" or not isinstance(value, dict):
                out[child.name] = {"state": "unreadable"}
            else:
                out[child.name] = {
                    "state": "ok",
                    "label": value.get("label"),
                    "message": value.get("message"),
                    "manifest": _exists(child / "capture_manifest.json"),
                }
        except Exception:
            # One poisoned entry (OSError, RecursionError from nested JSON, ...)
            # must not hide the others: it reads unreadable, and only a verdict
            # that depends on it is uncertain.
            logger.warning("snapshot entry %s unreadable", child.name, exc_info=True)
            out[child.name] = {"state": "unreadable"}
    return out


def _observe(tool: str, ident: dict) -> dict:
    """The light state of what ``tool`` writes, for the unchanged test."""
    directory = pathlib.Path(ident["dir"])
    if tool == LAYOUT:
        f = _json_file(directory / "layout.json")
        if f["state"] != "ok":
            return {"state": f["state"], "stamp": f.get("stamp")}
        return {"state": "ok", "stamp": f["stamp"], "digest": _digest(f["value"])}
    if tool == SETTINGS:
        f = _json_file(directory / "metadata.json")
        if f["state"] != "ok":
            return {"state": f["state"], "stamp": f.get("stamp")}
        table = f["value"].get("settings") if isinstance(f["value"], dict) else None
        table = table if isinstance(table, dict) else {}
        for value in table.values():
            _digest(value)  # a non-finite stored number is unreadable
        return {"state": "ok", "stamp": f["stamp"], "table": table}
    if tool in (SNAP_CREATE, SNAP_DELETE):
        return {"state": "ok", "entries": _snapshots(directory)}
    from services import chat_tools, project_registry

    ids = [ident["id"]]
    if tool == DELETE:
        ids += [c["id"] for c in ident.get("children", [])]
    with chat_tools._acting() as (db, _user):
        rows = {}
        for pid in ids:
            row = _row(db, pid)
            if row is None:
                rows[pid] = dict(_ABSENT)
                continue
            rows[pid] = {
                "state": "ok",
                "name": row.name,
                "description": row.scenario_description,
                "type": row.scenario_type,
                "updated_at": str(row.updated_at),
                "folder": _exists(project_registry.project_dir(row)),
            }
    if tool == DELETE:
        folders = {ident["id"]: ident["dir"]}
        folders.update({c["id"]: c["dir"] for c in ident.get("children", [])})
        for pid, entry in rows.items():
            if entry["state"] == "absent":
                entry["folder"] = _exists(folders[pid])
        return {"state": "ok", "rows": rows}
    return rows[ident["id"]]


def _new_snapshots_ok(want: dict, ident: dict, before: dict, after: dict) -> list:
    """Ids new against the pre-call store that are the snapshot asked for."""
    pattern = re.compile(
        r"^\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}-"
        + re.escape(want["slug"])
        + r"(-[0-9a-f]{4})?$"
    )
    project_net = pathlib.Path(ident["dir"]) / "network.nc"
    good = []
    for sid, entry in after["entries"].items():
        if sid in before["entries"] or entry["state"] != "ok":
            continue
        if not pattern.match(sid) or not entry["manifest"]:
            continue
        if entry["label"] != want["label"] or entry["message"] != want["message"]:
            continue
        snap_net = pathlib.Path(ident["dir"]) / "snapshots" / sid / "network.nc"
        snap_sha = _file_sha(snap_net)
        if snap_sha is not None and snap_sha == _file_sha(project_net):
            good.append(sid)
    return good


def _file_sha(path) -> str | None:
    try:
        with open(path, "rb") as handle:
            return hashlib.file_digest(handle, "sha256").hexdigest()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as exc:
        raise _Unreadable(str(path)) from exc


# ── the three entry points ──────────────────────────────────────────────────


def note(tool: str, args: dict) -> dict:
    """The request bound to its project, what it must have stored, and the
    store before."""
    try:
        args = dict(args or {})
        try:
            ident = _resolve(args.get("name"), descendants=tool == DELETE)
        except _Refused:
            return {"tool": tool, "refused": True}
        if ident is None:
            return {"tool": tool, "refused": True}
        before = _observe(tool, ident)
        try:
            want = _want(tool, args, ident)
        except _Refused:
            return {"tool": tool, "refused": True, "ident": ident, "before": before}
        return {
            "tool": tool,
            "ident": ident,
            "want": want,
            "before": before,
        }
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning(
            "project lifecycle read-back: no note for %s", tool, exc_info=True
        )
        return {"tool": tool, "error": True}


def read(note_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    try:
        ident = note_.get("ident")
        if ident is None:
            return {"after": None}
        after = _observe(note_["tool"], ident)
        out = {"after": after}
        if note_["tool"] == SNAP_CREATE and not note_.get("refused"):
            out["good"] = _new_snapshots_ok(
                note_["want"], ident, note_["before"], after
            )
        return out
    except Exception:  # noqa: BLE001 - an unreadable store is not evidence
        logger.warning("project lifecycle read-back failed", exc_info=True)
        return {"error": "readback_failed"}


def _miss(note_: dict, after, reason: str = "not_as_requested") -> dict:
    """A store that is not the request: failed only when nothing moved."""
    return {
        "outcome": "failed" if after == note_.get("before") else "uncertain",
        "reason": reason,
    }


def _judge(note_: dict, after: dict, read_: dict) -> dict:
    tool, want, before = note_["tool"], note_["want"], note_["before"]
    if tool == LAYOUT:
        if after.get("digest") != want["digest"]:
            return _miss(note_, after)
        if after == before:
            return {"outcome": "failed", "reason": "nothing_changed"}
        return {"outcome": "completed", "reason": None}
    if tool == SETTINGS:
        keys = want["keys"]
        if not keys:
            return {"outcome": "failed", "reason": "nothing_to_change"}
        if after["state"] != "ok":
            return _miss(note_, after)
        table = after["table"]
        for key, value in keys.items():
            ok = key not in table if value is None else _same(table.get(key), value)
            if not ok:
                return _miss(note_, after)
        if after == before:
            return {"outcome": "failed", "reason": "nothing_changed"}
        return {"outcome": "completed", "reason": None}
    if tool == SCENARIO:
        keys = want["keys"]
        if not keys:
            return {"outcome": "failed", "reason": "nothing_to_change"}
        mine = {"scenario_description": "description", "scenario_type": "type"}
        if after["state"] != "ok" or any(after[mine[k]] != v for k, v in keys.items()):
            return _miss(note_, after)
        if after == before:
            return {"outcome": "failed", "reason": "nothing_changed"}
        return {"outcome": "completed", "reason": None}
    if tool == RENAME:
        if after["state"] != "ok" or after["name"] != want["new_name"]:
            return _miss(note_, after)
        if before["name"] == want["new_name"]:
            return {"outcome": "failed", "reason": "nothing_to_change"}
        if before["folder"] and not after["folder"]:
            return {"outcome": "partial", "reason": "folder_missing"}
        return {"outcome": "completed", "reason": None}
    if tool == DELETE:
        return _judge_delete(note_, after)
    if tool == SNAP_CREATE:
        good = read_["good"]
        if not good:
            return _miss(note_, after)
        extra = sorted((set(after["entries"]) - set(before["entries"])) - {good[0]})
        if extra:
            return {
                "outcome": "partial",
                "reason": "extra_edits",
                "paths_extra": extra[:_MAX_PATHS],
            }
        return {"outcome": "completed", "reason": None}
    # SNAP_DELETE
    sid = want["snapshot_id"]
    if sid not in before["entries"]:
        return {"outcome": "failed", "reason": "nothing_to_delete"}
    if sid in after["entries"]:
        return _miss(note_, after)
    gone = sorted(set(before["entries"]) - set(after["entries"]) - {sid})
    if gone:
        return {
            "outcome": "partial",
            "reason": "extra_edits",
            "paths_extra": gone[:_MAX_PATHS],
        }
    return {"outcome": "completed", "reason": None}


def _judge_delete(note_: dict, after: dict) -> dict:
    ident, before = note_["ident"], note_["before"]
    if before["rows"][ident["id"]]["state"] != "ok":
        return {"outcome": "failed", "reason": "nothing_to_delete"}
    judged = [ident["id"]]
    if note_["want"]["cascade"]:
        judged += [c["id"] for c in ident.get("children", [])]
    if after["rows"][ident["id"]]["state"] == "ok":
        return _miss(note_, after)
    left = [
        pid
        for pid in judged
        if after["rows"][pid]["state"] == "ok"
        or (before["rows"][pid].get("folder") and after["rows"][pid]["folder"])
    ]
    if left:
        names = {ident["id"]: ident["name"]}
        names.update({c["id"]: c["name"] for c in ident.get("children", [])})
        return {
            "outcome": "partial",
            "reason": "not_all_removed",
            "paths_extra": [names[p] for p in left][:_MAX_PATHS],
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
            return _miss(note_, after)
        return _judge(note_, after, read_)
    except Exception:  # noqa: BLE001 - an outcome is always returned
        logger.warning("project lifecycle read-back: classify failed", exc_info=True)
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
