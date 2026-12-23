"""Read-back for the ten campus / gridspine job and cancel tools (AA 40, PR d).

Each tool is read back from the store that holds its effect, never from the
handler's result (RESULT-KEY-NOT-EVIDENCE-1). Where the expected value comes
from, per tool:

- `campus_run_study`, `campus_recommend_gfm_settings`, `gridspine_run_pipeline`:
  a new `solve_jobs` row of the project (its own DB session) of the kind the
  tool queues, whose stored settings are the ones the request gives
  (`campus_electrical_service._settings`; `{"action", "allow_i_max"}`; none).
  A row is the durable record only the queue writes: a study queued but not
  persisted reads failed. Any status counts (the job may already have run);
  two new rows of the project are `partial`.
- `campus_remove_island_cut`, `campus_clear_island_cuts`: `island_cuts.json`
  against the state the service reads before the call minus the cut, or gone.
- `campus_apply_gfm_settings`: the island sidecar and the campus file against
  the texts the service's own planner (`_plan_apply`, pure) gives on the files
  read before the call, the island study gone, and the applied record naming
  every planned change.
- `campus_start_milp`: `run_milp/` holds the basis the request gives (its
  settings and the hashes of the copied inputs) and the registry holds a new
  job record for the project. The registry is process-local.
- `campus_apply_island_cuts`: the registry holds a new job record for the
  project (process-local); the cuts file is written by the job later.
- `campus_cancel_milp`, `campus_cancel_island_cuts`: the registry record the
  job had before. `cancelled` only for a job whose state is cancelled and whose
  thread has exited; `cancel_requested` (`stop_unconfirmed`) while it still
  runs with the stop set; nothing running before, or the stop not set, is
  failed. A registry that no longer holds the job (a restart) is not evidenced:
  uncertain (`readback_failed`).

Known limits: the registries (`_MILP_JOBS`, the cuts job registry) are in
process memory, so those reads say nothing across a restart. A queue row for a
gridspine run is written best-effort by the service. Only the cuts file, the
GFM files and `run_milp/` are watched for extra edits; the queue tools watch no
files.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import pathlib
import time

from harness.campus_file_readback import _project

logger = logging.getLogger(__name__)

_QUEUE = {"campus_run_study", "campus_recommend_gfm_settings", "gridspine_run_pipeline"}
_REGISTRY_START = {"campus_start_milp", "campus_apply_island_cuts"}
_CANCEL = {"campus_cancel_milp", "campus_cancel_island_cuts"}


_LOCK_WAIT_S = 2.0


class _Unreadable(Exception):
    pass


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(path):
    """The bytes of `path`, or None when it is missing; any other error raises."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise _Unreadable(path.name) from exc


def _dir_files(root) -> dict:
    """Relative posix path -> bytes of every file under `root` (none when the
    folder is missing)."""
    out = {}
    if not root.is_dir():
        return out

    def failed(exc):  # os.walk would skip an unreadable folder: not evidence
        raise _Unreadable(str(root.name)) from exc

    for base, _dirs, names in os.walk(root, onerror=failed):
        for name in names:
            path = pathlib.Path(base) / name
            if path.is_file():
                out[path.relative_to(root).as_posix()] = _read(path)
    return dict(sorted(out.items()))


# ── the queue (solve_jobs rows) ─────────────────────────────────────────────


def _rows(project_key: str) -> dict:
    """Id -> (kind, status, solver_config) of the project's persisted jobs."""
    from db.models import SolveJobRow
    from db.session import SessionLocal

    db = SessionLocal()
    try:
        found = db.query(SolveJobRow).filter(SolveJobRow.project_key == project_key)
        return {
            str(r.id): (r.kind or "solve", str(r.status), r.solver_config)
            for r in found.all()
        }
    finally:
        db.close()


def _queue_want(tool: str, args: dict, project) -> dict:
    from services import solve_queue as sq

    if tool == "gridspine_run_pipeline":
        return {"kind": sq.KIND_GRIDSPINE, "config": None}
    if tool == "campus_recommend_gfm_settings":
        from services import campus_island_tuning as cit

        return {
            "kind": sq.KIND_CAMPUS,
            "config": {
                "action": cit.ACTION,
                "allow_i_max": bool(args.get("allow_i_max")),
            },
        }
    from services import campus_electrical_service as ce

    given = {
        k: args[k]
        for k in (
            "k",
            "profile",
            "margin",
            "n_minus_1",
            "invest",
            "pcc_switchgear_by_operator",
            "pcc_tap_control",
        )
        if args.get(k) is not None
    }
    given["pf"] = args.get("pf")
    return {
        "kind": sq.KIND_CAMPUS,
        "config": ce._settings(given, ce.profiles(project), project),
    }


# ── file stores ─────────────────────────────────────────────────────────────


def _cut_key(args: dict) -> tuple:
    return (int(args["period"]), int(args["hour"]), "seamless", str(args["kind"]))


def _file_plan(tool: str, args: dict, project) -> dict:
    """The files watched, their bytes read once, and what they must hold."""
    from services import campus_electrical_service as ce
    from services import campus_island_cuts as cic
    from services import project_registry
    from services.solver.island import CUTS_FILE

    root = project_registry.project_dir(project)
    if tool == "campus_clear_island_cuts":
        return {"root": root, "watch": [CUTS_FILE], "want": {CUTS_FILE: None}}
    if tool == "campus_remove_island_cut":
        state = cic._state(project)
        key = _cut_key(args)
        kept = [c for c in state["cuts"] if cic._key(c) != key]
        if len(kept) == len(state["cuts"]):
            raise _Refused
        want = json.loads(json.dumps({**state, "cuts": kept}))
        return {"root": root, "watch": [CUTS_FILE], "want": {CUTS_FILE: want}}
    if tool == "campus_apply_gfm_settings":
        from services import campus_island_tuning as cit

        plan = cit._plan_apply(project)
        base = root / ce.SUBDIR

        def rel(path):
            return path.relative_to(root).as_posix()

        applied = rel(base / cit.APPLIED_FILE)
        want = {
            rel(plan["sidecar_path"]): _sha(plan["sidecar_text"].encode()),
            rel(plan["campus_path"]): _sha(plan["campus_text"].encode()),
            rel(plan["study_path"]): None,
        }
        return {
            "root": root,
            "watch": [*want, applied],
            "want": want,
            "applied": (applied, plan["changes"]),
        }
    # campus_start_milp: run_milp/ holds the basis of the request
    given = {
        k: args[k]
        for k in (
            "k",
            "pf",
            "profile",
            "margin",
            "n_minus_1",
            "invest",
            "pcc_switchgear_by_operator",
            "pcc_tap_control",
        )
        if args.get(k) is not None
    }
    from routers.campus_electrical import RunSettings

    settings = ce._settings(
        RunSettings(**given).model_dump(), ce.profiles(project), project
    )
    return {
        "root": root,
        "watch_dir": f"{ce.SUBDIR}/{ce.MILP_SUBDIR}",
        "want": {},
        "basis": (f"{ce.SUBDIR}/{ce.MILP_SUBDIR}/{ce.MILP_BASIS_FILE}", settings),
    }


class _Refused(Exception):
    """The service would refuse this call; nothing may change."""


def _snapshot_files(plan: dict) -> dict:
    root = plan["root"]
    if "watch_dir" in plan:
        sub = root / plan["watch_dir"]
        return {
            f"{plan['watch_dir']}/{rel}": data for rel, data in _dir_files(sub).items()
        }
    return {rel: _read(root / rel) for rel in plan["watch"]}


# ── registries (process-local) ──────────────────────────────────────────────


def _registry(tool: str, project):
    """`(registry dict, key, lock)` of the job a registry tool starts or stops."""
    from services import campus_electrical_service as ce
    from services import campus_island_cuts as cic
    from services import project_registry

    if tool in ("campus_start_milp", "campus_cancel_milp"):
        return ce._MILP_JOBS, ce._milp_key(project), ce._MILP_LOCK, ce._record_running
    key = cic._job_key(project)
    return cic._JOBS, key, cic._LOCK, cic._running


def _view(record, running) -> dict | None:
    if record is None:
        return None
    thread = record.get("thread")
    return {
        "state": record.get("state"),
        "started_at": record.get("started_at"),
        "project": record.get("project"),
        "shape": "cuts" if "trials" in record else "milp",
        "settings": record.get("settings"),
        "running": bool(running(record)),
        "stop": bool(record["stop_event"].is_set()),
        "exited": thread is not None
        and thread.ident is not None
        and not thread.is_alive(),
    }


def _registry_view(tool: str, project) -> tuple:
    jobs, key, lock, running = _registry(tool, project)
    if not lock.acquire(timeout=_LOCK_WAIT_S):  # the service holds it: not evidence
        raise _Unreadable("registry lock")
    try:
        record = jobs.get(key)
        return record, _view(record, running)
    finally:
        lock.release()


# ── note / read ─────────────────────────────────────────────────────────────


def note(tool: str, args: dict) -> dict:
    """The request and the store before the handler runs."""
    try:
        args = dict(args or {})
        project = _project(args)
        out = {"tool": tool, "args": args, "project": project, "at": time.time()}
        if tool in _QUEUE:
            from services import project_registry

            key = project_registry.registry_key(project)
            out.update(
                want=_queue_want(tool, args, project),
                key=key,
                before={"rows": sorted(_rows(key))},
                rows_before=set(_rows(key)),
            )
            return out
        if tool in _REGISTRY_START | _CANCEL:
            record, view = _registry_view(tool, project)
            out.update(record=record, view=view, before={"job": view})
        if tool in _CANCEL or tool == "campus_apply_island_cuts":
            return out
        if tool == "campus_start_milp":  # without a fresh campus study it queues one, which starts the job
            from services import project_registry

            key = project_registry.registry_key(project)
            out.update(key=key, rows_before=set(_rows(key)))
        plan = _file_plan(tool, args, project)
        files = _snapshot_files(plan)
        out.update(
            plan=plan,
            files={r: None if b is None else _sha(b) for r, b in files.items()},
        )
        out["before"] = {**out.get("before", {}), "files": out["files"]}
        return out
    except _Refused:
        return {"tool": tool, "refused": True, **_refused_before(tool, args)}
    except Exception as exc:  # noqa: BLE001 - no note reads uncertain later
        from fastapi import HTTPException

        if isinstance(exc, HTTPException):  # the service refuses this call
            return {"tool": tool, "refused": True, **_refused_before(tool, args)}
        logger.warning("job read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def _refused_before(tool: str, args: dict) -> dict:
    """The store as it is, for a call the service will refuse (nothing may change)."""
    try:
        project = _project(dict(args))
        out = {"project": project}
        if tool in _QUEUE:
            from services import project_registry

            key = project_registry.registry_key(project)
            return {**out, "key": key, "before": {"rows": sorted(_rows(key))}}
        if tool in _CANCEL or tool == "campus_apply_island_cuts":
            _record, view = _registry_view(tool, project)
            return {**out, "before": {"job": view}}
        plan = _file_plan_watch_only(tool, project)
        files = {
            r: None if b is None else _sha(b) for r, b in _snapshot_files(plan).items()
        }
        return {**out, "plan": plan, "before": {"files": files}}
    except Exception:  # noqa: BLE001
        return {"error": True}


def _file_plan_watch_only(tool: str, project) -> dict:
    from services import campus_electrical_service as ce
    from services import project_registry
    from services.solver.island import CUTS_FILE

    root = project_registry.project_dir(project)
    if tool in ("campus_clear_island_cuts", "campus_remove_island_cut"):
        return {"root": root, "watch": [CUTS_FILE]}
    if tool == "campus_start_milp":
        return {"root": root, "watch_dir": f"{ce.SUBDIR}/{ce.MILP_SUBDIR}"}
    from services import campus_island_tuning as cit

    base = f"{ce.SUBDIR}"
    sidecar, study = ce._island_paths(project)
    return {
        "root": root,
        "watch": [
            f"{base}/{cit.APPLIED_FILE}",
            f"{base}/{ce.CAMPUS_FILE}",
            sidecar.relative_to(root).as_posix(),
            study.relative_to(root).as_posix(),
        ],
    }


def read(note_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    tool = note_["tool"]
    try:
        out = {}
        if tool in _QUEUE:
            out["rows"] = _rows(note_["key"])
            out["after"] = {"rows": sorted(out["rows"])}
            return out
        if tool in _REGISTRY_START | _CANCEL:
            record, view = _registry_view(tool, note_["project"])
            out.update(record=record, view=view, after={"job": view})
            if tool in _CANCEL or tool == "campus_apply_island_cuts":
                return out
            if "rows_before" in note_:
                out["rows"] = _rows(note_["key"])
        if "plan" in note_:
            files = _snapshot_files(note_["plan"])
            out["data"] = files
            out["after_files"] = {
                r: None if b is None else _sha(b) for r, b in files.items()
            }
            out["after"] = {**out.get("after", {}), "files": out["after_files"]}
        return out
    except Exception:  # noqa: BLE001 - a store that cannot be read is not evidence
        logger.warning("job read-back failed", exc_info=True)
        return {"error": "readback_failed"}


def _json(raw):
    try:
        return json.loads(raw) if raw is not None else None
    except ValueError:
        return None


# ── classify ────────────────────────────────────────────────────────────────


def _queue_verdict(note_, read_) -> dict:
    before, rows = note_["rows_before"], read_["rows"]
    new = sorted(set(rows) - before)
    want = note_["want"]
    if not new:
        # a gridspine run may be handed back the project's job already queued
        # or running (enqueue_unique): the call may have succeeded, not
        # evidenced. The campus services 409 on an active job instead.
        waiting = note_["tool"] == "gridspine_run_pipeline" and any(
            rows[i][0] == want["kind"]
            and any(w in rows[i][1].lower() for w in ("queued", "running"))
            for i in rows
        )
        if waiting:
            return {"outcome": "uncertain", "reason": "not_as_requested"}
        return {"outcome": "failed", "reason": "not_as_requested"}
    if len(new) > 1:
        return {"outcome": "partial", "reason": "wrong_count"}
    kind, _status, config = rows[new[0]]
    if kind != want["kind"]:
        return {"outcome": "partial", "reason": "not_as_requested"}
    stored = _json(config)
    if (want["config"] is None and config not in (None, "")) or (
        want["config"] is not None and stored != want["config"]
    ):
        return {"outcome": "partial", "reason": "not_as_requested"}
    return {"outcome": "completed", "reason": None}


def _files_not_done(note_, read_) -> list[str]:
    plan, data, after = note_["plan"], read_["data"], read_["after_files"]
    bad = []
    for rel, want in plan["want"].items():
        if isinstance(want, dict):  # a JSON file's whole content
            if _json(data.get(rel)) != want:
                bad.append(rel)
        elif after.get(rel) != want:
            bad.append(rel)
    if "applied" in plan:
        rel, changes = plan["applied"]
        record = _json(data.get(rel))
        listed = record.get("changes") if isinstance(record, dict) else None
        if not isinstance(listed, list) or any(c not in listed for c in changes):
            bad.append(rel)
    if "basis" in plan:
        rel, settings = plan["basis"]
        basis = _json(data.get(rel))
        inputs = basis.get("inputs") if isinstance(basis, dict) else None
        sub = rel.rsplit("/", 1)[0]
        ok = (
            isinstance(basis, dict)
            and basis.get("settings") == settings
            and isinstance(inputs, dict)
            and bool(inputs)
            and all(
                (name_data := data.get(f"{sub}/{name}")) is not None
                and _sha(name_data) == h
                for name, h in inputs.items()
            )
        )
        if not ok:
            bad.append(rel)
    return bad


def _start_verdict(note_, read_) -> dict:
    view, was = read_["view"], note_["view"]
    if view is None:  # the registry holds nothing (a restart?): not evidenced
        return {"outcome": "uncertain", "reason": "readback_failed"}
    shape = "cuts" if note_["tool"] == "campus_apply_island_cuts" else "milp"
    fresh = (
        read_["record"] is not None
        and read_["record"] is not note_["record"]
        and view["started_at"] is not None
        and view["started_at"] >= note_["at"]
        and view["project"] == note_["project"].name
        and view["shape"] == shape
        and view["state"] != "failed"
    )
    if not fresh:
        return {
            "outcome": "failed" if view == was else "uncertain",
            "reason": "not_as_requested",
        }
    return {"outcome": "completed", "reason": None}


def _cancel_verdict(note_, read_) -> dict:
    was, view = note_["view"], read_["view"]
    if was is None and view is None:
        return {"outcome": "failed", "reason": "not_as_requested"}
    if view is None or read_["record"] is not note_["record"]:
        # the registry no longer holds the job (a restart): not evidenced
        return {"outcome": "uncertain", "reason": "readback_failed"}
    if was.get("state") == "queued" and view["state"] == "cancelled":
        return {"outcome": "cancelled", "reason": None}  # it waited: no thread to end
    if not was["running"] and was.get("state") != "queued":
        return {"outcome": "failed", "reason": "not_as_requested"}
    if view["state"] == "cancelled" and view["exited"]:
        return {"outcome": "cancelled", "reason": None}
    if view["running"] and view["stop"] or view["state"] == "cancelled":
        return {"outcome": "cancel_requested", "reason": "stop_unconfirmed"}
    if not view["running"]:  # it ended on its own before the stop took
        return {"outcome": "partial", "reason": "not_as_requested"}
    return {"outcome": "failed", "reason": "not_as_requested"}


def _open_as_asked(note_, read_) -> bool:
    """The job's record waits or runs with the settings the call gave."""
    view = read_.get("view") or {}
    return (
        view.get("state") in ("queued", "running")
        and read_.get("record") is not note_.get("record")
        and view.get("settings") == note_["plan"]["basis"][1]
    )


def _queued_instead(note_, read_) -> bool:
    """One new campus study in the solve queue, with the settings the call gave."""
    rows, before = read_.get("rows") or {}, note_.get("rows_before") or set()
    new = [rows[i] for i in rows if i not in before]
    if len(new) != 1 or read_.get("record") is not note_.get("record"):
        return False
    kind, _status, config = new[0]
    asked = {k: v for k, v in (_json(config) or {}).items() if not k.startswith("_")}
    return kind == "campus" and asked == note_["plan"]["basis"][1]


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: the outcome of one call from its note and an independent read.
    Never raises: a note or read it cannot interpret is not evidenced."""
    try:
        return _classify(note_, read_)
    except Exception:  # noqa: BLE001 - an outcome is always returned
        logger.warning("job read-back: classify failed", exc_info=True)
        return {"outcome": "uncertain", "reason": "readback_failed"}


def _classify(note_: dict | None, read_: dict | None) -> dict:
    verdict = _verdict(note_, read_)
    if note_ and note_.get("tool") in _REGISTRY_START | _CANCEL:
        # the registries live in this process: after a restart they are empty
        verdict = {**verdict, "check": "process_local"}
    return verdict


def _verdict(note_: dict | None, read_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"outcome": "uncertain", "reason": "no_submission"}
    if not isinstance(read_, dict) or "error" in read_:
        return {"outcome": "uncertain", "reason": "readback_failed"}
    tool = note_["tool"]
    if note_.get("refused"):
        changed = read_.get("after") != note_.get("before")
        return {
            "outcome": "uncertain" if changed else "failed",
            "reason": "not_as_requested",
        }
    if tool in _QUEUE:
        return _queue_verdict(note_, read_)
    if tool in _CANCEL:
        return _cancel_verdict(note_, read_)
    if tool == "campus_apply_island_cuts":
        return _start_verdict(note_, read_)
    bad = _files_not_done(note_, read_)
    if tool == "campus_start_milp" and _queued_instead(note_, read_):
        return {"outcome": "completed", "reason": None}
    if bad and tool == "campus_start_milp" and _open_as_asked(note_, read_):
        bad = []  # run_milp/ is set up when the job's turn comes
    if bad:
        changed = read_["after_files"] != note_["files"]
        return {
            "outcome": "uncertain" if changed else "failed",
            "reason": "not_as_requested",
            "paths_not_done": sorted(bad),
        }
    if tool == "campus_start_milp":
        return _start_verdict(note_, read_)  # run_milp/ is the job's own
    return {"outcome": "completed", "reason": None}


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when the store is unchanged."""
    verdict = _raised(note_)
    if note_ and note_.get("tool") in _REGISTRY_START | _CANCEL:
        verdict = {**verdict, "check": "process_local"}
    return verdict


def _raised(note_: dict | None) -> dict:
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
