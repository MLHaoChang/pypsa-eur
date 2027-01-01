"""Read-back for the tools that write the pending-profile store (AA 42, slice 2b).

`generate_load_profile`, `generate_availability_profile`,
`generate_series_profile`, `generate_renewable_profile`,
`preview_default_series`, `pending_profile_from_current`,
`refine_generated_profile`, `upload_series_file` and
`upload_load_profiles_file` write pending artifacts (`<project>/profiles_pending/
<job>.json` + `.nc`) and nothing else: the network's series change only when an
apply tool runs (read back in `series_readback`). The owner's rule: read the job
store back, independent of the handler's result.

`note` lists the project's pending directory (and, for the queued renewable
generator, the project's profile jobs on the solve queue) before the handler
runs, with what the call asked for. `read` lists them again, reads each new
artifact's record and its `.nc`, and the network's state. `classify` compares:

- completed: exactly the new artifacts the request implies (one per call; a new
  child for a refine; at least one per default preview), each carrying a record
  that matches the request (`points`, `target`, `based_on`, the added refinement
  ops) and a `.nc` with a finite value for each point;
- any change to the network, the user-series store or its meta, or an edit to
  an older job (a job swept past the keep limit is not an edit) is an extra edit;
- the queued renewable generator is read from the queue: a new profile job of
  the project naming the requested points; an artifact that is already there is
  read the same way as the others.

The aligned values are not recomputed (that would copy the generators); finite,
complete and matching the request is what reads back.
"""

from __future__ import annotations

import hashlib
import json
import logging

logger = logging.getLogger(__name__)

_MAX_PATHS = 5
_YEAR_HOURS = 8760
_GENERATED_YEAR = frozenset(
    {
        "generate_load_profile",
        "generate_availability_profile",
        "generate_series_profile",
        "generate_renewable_profile",
    }
)
# uploads may carry gaps; a generator never does
_UPLOADS = frozenset({"upload_series_file", "upload_load_profiles_file"})


def _requested(tool: str, args: dict) -> dict:
    """What the call asked for: the points its artifact must carry (None: any
    non-empty set) and how many artifacts it must add (None: one or more)."""
    if tool == "generate_load_profile":
        return {"points": {str(c) for c in args.get("loads") or []}, "count": 1}
    if tool == "generate_availability_profile":
        return {"points": {str(c) for c in args.get("generators") or []}, "count": 1}
    if tool == "generate_series_profile":
        return {"points": {str(c) for c in args.get("components") or []}, "count": 1}
    if tool == "generate_renewable_profile":
        points = {str((p or {}).get("id")) for p in args.get("points") or []}
        return {"points": points or None, "count": 1, "queued": True}
    if tool in ("pending_profile_from_current", "upload_series_file"):
        return {
            "points": {str(args.get("component") or "")},
            "count": 1,
            "target": [
                str(args.get("component_type") or ""),
                str(args.get("attribute") or ""),
            ],
            "rows": "snapshots",
        }
    if tool == "refine_generated_profile":
        return {
            "count": 1,
            "based_on": str(args.get("job_id") or ""),
            "ops": [str((o or {}).get("op")) for o in args.get("ops") or []],
            "undo_index": args.get("undo_index"),
        }
    if tool == "upload_load_profiles_file":
        return {"points": None, "count": 1, "loads": True}
    return {"points": None, "count": None, "defaults": True}  # preview_default_series


def _pending_dir(project_id: str):
    """The project's pending directory and its name (the queue's project id)."""
    from pathlib import Path

    from services import chat_tools

    proj = chat_tools._authorized_project(project_id)
    return Path(proj.directory) / "profiles_pending", str(proj.name)


def _jobs(directory) -> dict[str, str]:
    """Job id -> a digest of its record and its data file's bytes."""
    out = {}
    if not directory.exists():
        return out
    for meta in sorted(directory.glob("*.json")):
        nc = meta.with_suffix(".nc")
        try:
            h = hashlib.blake2b(meta.read_bytes(), digest_size=16)
            h.update(nc.read_bytes() if nc.exists() else b"\0missing")
        except OSError:
            logger.warning(
                "pending read-back: unreadable job %s", meta.stem, exc_info=True
            )
            continue
        out[meta.stem] = h.hexdigest()
    return out


def _mtimes(directory) -> dict[str, float]:
    out = {}
    for meta in directory.glob("*.json") if directory.exists() else ():
        nc = meta.with_suffix(".nc")
        try:
            out[meta.stem] = (nc if nc.exists() else meta).stat().st_mtime
        except OSError:
            logger.warning(
                "pending read-back: no mtime for job %s", meta.stem, exc_info=True
            )
            continue
    return out


def _meta(ctx) -> dict:
    """The series store's provenance meta, one canonical text per entry."""
    return {
        (k[0], k[1], str(k[2])): repr(sorted((str(a), repr(b)) for a, b in v.items()))
        for k, v in list(ctx.user_ts_meta.items())
        if isinstance(v, dict)
    }


def _queued(project_name: str) -> dict[str, dict]:
    """The project's profile jobs on the queue: id -> status and the points
    its spec names (read from the queue, never from a handler's result); None
    when the spec cannot be read."""
    from services import solve_queue as sq

    queue = sq.solve_queue
    out = {}
    with queue._lock:
        for jid, job in queue._jobs.items():
            if job.kind != sq.KIND_PROFILE_GEN or job.project_id != project_name:
                continue
            try:
                spec = json.loads(job.solver_config_json or "{}")
                points = {str((p or {}).get("id")) for p in spec.get("points") or []}
            except (ValueError, AttributeError):
                points = None  # an unreadable spec leaves the points open
            out[str(jid)] = {"status": str(job.status), "points": points}
    return out


def _file_points(args: dict, loads: list[str]) -> set[str] | None:
    """The loads an uploaded file names (its column headers); None when the
    file cannot be read here."""
    import pandas as pd

    from services import chat_tools, upload_service
    from services.excel_workbook import ExcelImportUnavailable, check_excel_header

    try:
        proj = chat_tools._authorized_project(str(args.get("project_id") or ""))
        file_id = str(args.get("file_id"))
        meta = upload_service.get_upload_meta(
            proj.name, file_id, project_dir=proj.directory
        )
        path = upload_service.get_upload_path(
            proj.name, file_id, project_dir=proj.directory
        )
        excel = str(meta.filename).lower().endswith((".xlsx", ".xls"))
        if excel:
            check_excel_header(path)
        frame = pd.read_excel(path, nrows=0) if excel else pd.read_csv(path, nrows=0)
        return {str(c) for c in frame.columns} & set(loads)
    except ExcelImportUnavailable:
        raise
    except Exception:  # noqa: BLE001 - an unreadable file leaves the points open
        logger.warning("pending read-back: upload header unreadable", exc_info=True)
        return None


def note(tool: str, args: dict) -> dict:
    """The call's request and the stores before it, before the handler runs."""
    from harness import outcomes, series_readback
    from services import dirty_state
    from services.pypsa_service import PyPSAService

    try:
        args = args or {}
        directory, project_name = _pending_dir(str(args.get("project_id") or ""))
        with PyPSAService.get_lock():
            ctx = PyPSAService.get_active_context()
            user_ts = PyPSAService.get_user_ts()
            note_ = {
                "tool": tool,
                "ctx": ctx,
                "dir": directory,
                "want": _requested(tool, args),
                "jobs_before": _jobs(directory),
                "mtimes_before": _mtimes(directory),
                "snapshots": len(ctx.network.snapshots),
                "project": project_name,
                "queued_before": _queued(project_name),
                "revision": dirty_state.revision(ctx),
                "state": outcomes._live_state(ctx),
                "store_before": series_readback._store(user_ts),
                "tables_before": series_readback._tables(ctx.network),
                "meta_before": _meta(ctx),
                "loads": sorted(str(i) for i in ctx.network.loads.index),
            }
        want = note_["want"]
        if want.get("based_on"):
            old = directory / f"{want['based_on']}.json"
            record = json.loads(old.read_text())
            want["old_ops"] = [
                str((o or {}).get("op")) for o in record.get("refinements") or []
            ]
            want["old_based_on"] = record.get("based_on")
            want["old_n"] = _read_artifact(directory, want["based_on"])["rows"]
        if want.get("loads"):
            want["points"] = _file_points(args, note_["loads"])
            want["points_unknown"] = want["points"] is None
        return note_
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("pending read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def _read_artifact(directory, job_id: str) -> dict:
    import numpy as np
    import xarray as xr

    from services.profile_gen.job import pending_io_lock

    record = json.loads((directory / f"{job_id}.json").read_text())
    nc = directory / f"{job_id}.nc"
    columns: dict[str, dict] = {}
    if nc.exists():
        with pending_io_lock(), xr.open_dataset(nc) as ds:
            for name in ds.data_vars:
                v = ds[name].to_numpy().astype(float)
                columns[str(name)] = {
                    "n": int(v.size),
                    "finite": int(np.isfinite(v).sum()),
                    "inf": int(np.isinf(v).sum()),
                }
    rows = {c["n"] for c in columns.values()}
    return {
        "record": record,
        "columns": columns,
        "rows": rows.pop() if len(rows) == 1 else None,
    }


def read(note_: dict | None) -> dict:
    """An independent read of the pending directory, the queue and the network."""
    from harness import outcomes, series_readback
    from services import dirty_state
    from services.pypsa_service import PyPSAService

    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    try:
        ctx = PyPSAService.get_active_context()
        if ctx is not note_["ctx"]:
            return {"error": "other_context"}
        with PyPSAService.get_lock():
            start = dirty_state.revision(ctx)
            jobs = _jobs(note_["dir"])
            new = sorted(set(jobs) - set(note_["jobs_before"]))
            artifacts = {}
            for job_id in new:
                try:
                    artifacts[job_id] = _read_artifact(note_["dir"], job_id)
                except Exception:  # noqa: BLE001 - a half-written pair reads as none
                    logger.warning(
                        "pending read-back: unreadable %s", job_id, exc_info=True
                    )
                    artifacts[job_id] = None
            queued = _queued(note_["project"])
            state = outcomes._live_state(ctx)
            user_ts = PyPSAService.get_user_ts()
            out = {
                "revision_start": start,
                "jobs_after": jobs,
                "artifacts": artifacts,
                "queued_after": queued,
                "state": state,
                "store_after": series_readback._store(user_ts),
                "tables_after": series_readback._tables(ctx.network),
                "meta_after": _meta(ctx),
            }
            out["revision_end"] = dirty_state.revision(ctx)
            return out
    except Exception:  # noqa: BLE001 - an unreadable store reads uncertain
        logger.warning("pending read-back failed", exc_info=True)
        return {"error": "readback_failed"}


def _matches(note_: dict, art: dict | None) -> list[str]:
    """What is wrong with one new artifact against the request (empty: right)."""
    if art is None:
        return ["unreadable"]
    want, record, columns = note_["want"], art["record"], art["columns"]
    points = [str(p) for p in record.get("points") or []]
    bad = []
    if not points or set(points) != set(columns):
        bad.append("points")
    if want.get("points") is not None and set(points) != want["points"]:
        bad.append("points_not_requested")
    if want.get("loads") and not set(points) <= set(note_["loads"]):
        bad.append("not_loads")
    if want.get("target") and list(record.get("target") or []) != want["target"]:
        bad.append("target")
    if want.get("defaults") and not record.get("default"):
        bad.append("not_a_default")
    if want.get("based_on"):
        parents = {want["based_on"]}
        if want.get("undo_index") is not None:
            parents.add(want.get("old_based_on"))  # an undo re-bases on the ancestor
        if record.get("based_on") not in parents:
            bad.append("based_on")
        ops = [str((o or {}).get("op")) for o in record.get("refinements") or []]
        if want.get("undo_index") is None:
            if ops != want["old_ops"] + want["ops"]:
                bad.append("refinements")
        else:
            undone, index, old = (
                record.get("undone") or {},
                want["undo_index"],
                want["old_ops"],
            )
            if not (
                isinstance(index, int)
                and 0 <= index < len(old)
                and undone.get("index") == index
                and undone.get("op") == old[index]
            ):
                bad.append("undone")
        if art["rows"] != want["old_n"]:
            bad.append("rows")
    rows = art["rows"]
    if rows is None or (want.get("rows") == "snapshots" and rows != note_["snapshots"]):
        bad.append("rows")
    elif note_["tool"] in _GENERATED_YEAR and rows < _YEAR_HOURS:
        bad.append("rows")
    upload = note_["tool"] in _UPLOADS
    for name, col in columns.items():
        if col["n"] == 0 or col["inf"] or not col["finite"]:
            bad.append("no_finite_data")
        elif not upload and col["finite"] != col["n"]:
            bad.append("gaps")
    return sorted(set(bad))


def _extra(note_: dict, read_: dict, new: set[str]) -> list[str]:
    """What changed without being asked: the network, the series store or its
    meta, an older job edited (one swept past the keep limit is not an edit)."""
    from harness import outcomes
    from services.profile_gen.job import KEEP_PENDING

    out = []
    diff = outcomes.changed_paths(note_["state"], read_["state"])
    if isinstance(diff, outcomes._Uncomparable):
        out.append("/network")
    else:
        out += [p for p in diff if not p.startswith("/meta")]
    for label, a, b in (
        ("user_ts", note_["store_before"], read_["store_after"]),
        ("user_ts_meta", note_["meta_before"], read_["meta_after"]),
        ("table", note_["tables_before"], read_["tables_after"]),
    ):
        for key in sorted(set(a) | set(b)):
            if a.get(key) != b.get(key):
                out.append(f"/{label}/" + "/".join(key))
    before, after = note_["jobs_before"], read_["jobs_after"]
    # Past the keep limit the oldest jobs go; nothing else may.
    swept = set()
    over = len(before) + len(new) - KEEP_PENDING
    if over > 0:
        oldest = sorted(before, key=lambda j: note_["mtimes_before"].get(j, 0.0))
        swept = set(oldest[:over])
    for job in sorted(before):
        if job not in after:
            if job not in swept:
                out.append(f"/pending/{job}")
        elif after[job] != before[job]:
            out.append(f"/pending/{job}")
    return out


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: completed / partial / failed / uncertain for one pending-store call."""

    def out(outcome, reason=None, **extra):
        return {"outcome": outcome, "reason": reason, **extra}

    if not note_ or note_.get("error"):
        return out("uncertain", "no_submission")
    if not isinstance(read_, dict) or "error" in read_:
        return out("uncertain", "readback_failed")
    if (
        read_.get("revision_start") != note_["revision"]
        or read_.get("revision_end") != note_["revision"]
    ):
        return out("uncertain", "revision_moved")
    want = note_["want"]
    artifacts = read_["artifacts"]
    new = set(artifacts)
    queued_new = sorted(set(read_["queued_after"]) - set(note_["queued_before"]))
    jobs_q = [read_["queued_after"][q] for q in queued_new]
    extra = _extra(note_, read_, new)
    problems = {j: _matches(note_, a) for j, a in artifacts.items()}
    wrong = {j: p for j, p in problems.items() if p}
    right = [j for j, p in problems.items() if not p]
    counts = {"new": len(new), "right": len(right), "wrong": len(wrong)}
    paths = [f"/pending/{j}" for j in sorted(wrong)[:_MAX_PATHS]]

    def done(extra_edits):
        if extra_edits:
            return out(
                "partial",
                "extra_edits",
                counts={**counts, "extra": len(extra_edits)},
                paths_extra=extra_edits[:_MAX_PATHS],
                paths_not_done=paths,
            )
        return out("completed", counts=counts, paths_not_done=[])

    if want.get("queued"):
        # The renewable generator only queues: its effect is the queued job
        # naming the requested points; an artifact it has written must be that
        # job's.
        if not queued_new and not new:
            return out(
                "uncertain" if extra else "failed", counts=counts, paths_not_done=[]
            )
        if len(queued_new) != 1:
            return out("partial", "wrong_count", counts=counts, paths_not_done=[])
        job = jobs_q[0]
        if job["status"] in ("failed", "aborted", "interrupted"):
            return out("partial", "not_as_requested", counts=counts, paths_not_done=[])
        if want["points"] is not None:
            if job["points"] is None:
                return out(
                    "uncertain",
                    "queue_spec_unreadable",
                    counts=counts,
                    paths_not_done=[],
                )
            if job["points"] != want["points"]:
                return out(
                    "partial", "not_as_requested", counts=counts, paths_not_done=[]
                )
        if any(
            (a or {}).get("record", {}).get("job_id") != queued_new[0]
            for a in artifacts.values()
        ):
            return out(
                "partial", "not_as_requested", counts=counts, paths_not_done=paths
            )
        if wrong:
            return out("partial", counts=counts, paths_not_done=paths)
        return done(extra)
    if not new:
        if want.get("defaults"):
            return out("uncertain", "nothing_stored", counts=counts, paths_not_done=[])
        return out("uncertain" if extra else "failed", counts=counts, paths_not_done=[])
    if wrong and not right:
        return out(
            "uncertain" if extra else "failed",
            "not_as_requested",
            counts=counts,
            paths_not_done=paths,
        )
    if want.get("count") is not None and len(new) != want["count"]:
        return out("partial", "wrong_count", counts=counts, paths_not_done=paths)
    if wrong:
        return out("partial", counts=counts, paths_not_done=paths)
    if want.get("points_unknown"):
        # The file's loads could not be read, so "the right subset" is unknown.
        return out(
            "uncertain", "upload_header_unreadable", counts=counts, paths_not_done=[]
        )
    return done(extra)


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when the state is unchanged."""
    from harness import outcomes

    verdict = outcomes.classify_raised(note_, outcomes.read_state(note_))
    if verdict["outcome"] == "failed" and (
        _jobs(note_["dir"]) != note_["jobs_before"]
        or set(_queued(note_["project"])) != set(note_["queued_before"])
    ):
        return {"outcome": "uncertain", "reason": "changed_before_error"}
    return verdict
