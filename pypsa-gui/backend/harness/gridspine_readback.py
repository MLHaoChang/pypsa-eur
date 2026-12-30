"""Read-back for the nine gridspine write tools (AA 40, PR c).

A planning -> dynamics study keeps its state under `<project folder>/gridspine/`
(`config.json`, `templates_overlay.json`, `uploads/`, `run/`, `bundle_h<hour>.zip`).
Each tool is read back from there, never from the handler's result
(RESULT-KEY-NOT-EVIDENCE-1). Where the expected value comes from, per tool:

- update_config, set_dispatch_source: `config.json` against the bytes the
  service's own pure planner gives (`planned_config_update`,
  `planned_dispatch_source`) on the files read before the call;
- create_study: the project row (kind planning_dynamics) and `config.json`
  against the config the service builds from the request;
- edit_template_param: the whole overlay against `planned_template_edit`; the
  entry's `at` time stamp is only checked to be a non-empty string;
- upload_external_dispatch: the stored tables are the uploaded bytes under the
  names the service derives, and `config.json` points at them;
- upload_readback: the uploads under `uploads/h<hour>/` and the copies in the
  bundle are the uploaded bytes. The bundle's comparison files
  (`readback.json`, `readback_*.csv`) are written by the engine: their
  presence is checked, their content is not derivable here;
- export_handoff_bundle: the zip's entry names and each entry's content hash
  against the files under `run/bundle_h<hour>/` (never the zip's own hash: it
  carries time stamps);
- compute_capacity: `run/capacity.csv` (and the bundle copies) hold, for the
  requested (bus, kind), an `ac` row at every hour of the screen's table, the
  table is valid, and no other (bus, hour, kind) row changed. The numbers are
  engine-computed: only the request-derived part (the keys and the method) is
  checked;
- assess_connection: `run/connection.csv` (and the bundle copies) hold the
  assessment the request gives (`assessment_id`) at every selected hour with
  exactly the facility columns of the request, the table is valid, and no
  other assessment changed. The check columns are engine-computed.

The whole `gridspine/` tree is hashed (bytes read once), so any file outside
the tool's own targets that changed is an extra edit named by its relative
path. Only a missing file or folder is absent; any other read error reads
uncertain (MARKER-UNREADABLE-1).

Known limits: the service writes `config.json` and `templates_overlay.json`
with no lock and not atomically (only `_capacity_lock(run_dir)` exists, for
compute and assess), so a read racing such a write can see half a file; it then
reads as not as requested (uncertain), never as completed. A call the service
would refuse (a planner raises) is noted as refused and reads failed when the
tree did not change.
"""

from __future__ import annotations

import contextlib
import fnmatch
import hashlib
import io
import json
import logging
import math
import os
import zipfile
from pathlib import PurePosixPath

from fastapi import HTTPException

from harness.campus_file_readback import _held, _sha, _Unreadable
from services import out_of_date

logger = logging.getLogger(__name__)

_MAX_PATHS = 5
_PROJECT = "@project"  # the project row, as a pseudo file in the hashes
_SELECTED = "run/selected.csv"
_BUNDLE_FILES = (
    "pf_bus.csv",
    "pf_branches.csv",
    "readback_bus.csv",
    "readback_branches.csv",
    "readback.json",
)


def _root(project):
    from services import gridspine_service as gs
    from services import project_registry

    # Not `gridspine_dir(project)`: that creates the folder.
    return project_registry.project_dir(project) / gs.GRIDSPINE_SUBDIR


def _tree(root, keep) -> dict:
    """Relative posix path -> (sha256, bytes or None) for every file under
    `root` (none when the folder is missing). Bytes are kept for the paths
    `keep` accepts."""
    out = {}

    def fail(exc):
        if not isinstance(exc, FileNotFoundError):
            raise _Unreadable("walk") from exc

    for here, _dirs, names in os.walk(root, onerror=fail):
        for name in names:
            path = os.path.join(here, name)
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise _Unreadable(name) from exc
            rel = str(PurePosixPath(os.path.relpath(path, root).replace(os.sep, "/")))
            out[rel] = (hashlib.sha256(data).hexdigest(), data if keep(rel) else None)
    return out


def _matches(rel: str, pattern: str) -> bool:
    """`pattern` against `rel`, a `*` standing for part of one path segment
    (fnmatch's own `*` would also match a `/`)."""
    a, b = rel.split("/"), pattern.split("/")
    return len(a) == len(b) and all(fnmatch.fnmatchcase(x, y) for x, y in zip(a, b))


def _keeper(targets):
    return lambda rel: (
        rel == _SELECTED or any(_matches(rel, pattern) for pattern in targets)
    )


def _snapshot(root, lock, targets, project_kind=None) -> dict:
    with _held([lock] if lock is not None else []):
        tree = _tree(root, _keeper(targets))
    if project_kind is not None:
        tree[_PROJECT] = (project_kind, None)
    return tree


def _hashes(tree: dict) -> dict:
    return {rel: h for rel, (h, _data) in tree.items()}


def _data(tree: dict, rel: str):
    return tree[rel][1] if rel in tree else None


def _config_bytes(config) -> bytes:
    # The `_write_config` form.
    return json.dumps(config.to_json(), indent=2).encode()


def _hour(args: dict) -> int:
    from services import gridspine_service as gs

    return gs._hour(args.get("hour"))


def _upload(args: dict, key: str):
    """`(filename, bytes)` of the active project's upload the argument names."""
    from services import chat_tools, upload_service

    active = chat_tools._require_active_project()
    file_id = str(args[key])
    meta = upload_service.get_upload_meta(active, file_id)
    return meta.filename, upload_service.get_upload_bytes(active, file_id)


def _plan(tool: str, args: dict, project, root, tree: dict) -> dict:
    """The tool's targets (path patterns relative to the gridspine folder) and
    what the tree must hold afterwards, from the request and the files read
    before the call."""
    from services import chat_tools
    from services import gridspine_service as gs

    if tool in ("gridspine_update_config", "gridspine_set_dispatch_source"):
        with chat_tools._acting() as (db, user):
            if tool == "gridspine_update_config":
                patch = {
                    k: v for k, v in args.items() if k != "project_id" and v is not None
                }
                _old, new = gs.planned_config_update(project, patch, db=db, user=user)
            else:
                source = chat_tools.dispatch_source_arg(
                    args.get("from_dispatch"), args.get("from_project")
                )
                _old, new = gs.planned_dispatch_source(db, project, source, user)
        return {
            "targets": ["config.json"],
            "bytes": {"config.json": _sha(_config_bytes(new))},
        }
    if tool == "gridspine_edit_template_param":
        overlay, entry = gs.planned_template_edit(
            project,
            str(args["unit_id"]),
            str(args["param"]),
            args["value"],
            args["source"],
            "chat",
        )
        return {
            "targets": ["templates_overlay.json"],
            "overlay": (overlay, str(args["unit_id"]), str(args["param"])),
        }
    if tool == "gridspine_upload_external_dispatch":
        name, data = _upload(args, "dispatch_file_id")
        dispatch = gs._safe_table_name(name, "dispatch.csv")
        files = {f"uploads/external/{dispatch}": _sha(data)}
        loads = None
        if args.get("loads_file_id"):
            lname, ldata = _upload(args, "loads_file_id")
            loads = gs._distinct_name(
                gs._safe_table_name(lname, "loads.csv"), {dispatch}
            )
            files[f"uploads/external/{loads}"] = _sha(ldata)
        base = {
            **gs.stored_config(project).to_json(),
            "from_dispatch": None,
            "from_network": None,
            "from_external": str(root / "uploads" / "external" / dispatch),
            "from_external_loads": (
                None if loads is None else str(root / "uploads" / "external" / loads)
            ),
        }
        config = gs.StudyConfig.from_json(base)
        files["config.json"] = _sha(_config_bytes(config))
        return {
            "targets": list(files),
            "bytes": files,
        }
    if tool == "gridspine_upload_readback":
        hour = _hour(args)
        name, data = _upload(args, "bus_file_id")
        bus = gs._safe_filename(name, "pf_bus.csv")
        bundle = f"run/bundle_h{hour}"
        files = {
            f"uploads/h{hour}/{bus}": _sha(data),
            f"{bundle}/pf_bus.csv": _sha(data),
        }
        present = [f"{bundle}/readback_bus.csv", f"{bundle}/readback.json"]
        absent = []
        if args.get("branches_file_id"):
            bname, bdata = _upload(args, "branches_file_id")
            branch = gs._distinct_name(
                gs._safe_filename(bname, "pf_branches.csv"), {bus}
            )
            files[f"uploads/h{hour}/{branch}"] = _sha(bdata)
            files[f"{bundle}/pf_branches.csv"] = _sha(bdata)
            present.append(f"{bundle}/readback_branches.csv")
        else:
            absent = [f"{bundle}/pf_branches.csv", f"{bundle}/readback_branches.csv"]
        return {
            "targets": [*files, *present, *absent],
            "bytes": {**files, **{rel: None for rel in absent}},
            "present": present,
        }
    if tool == "gridspine_export_handoff_bundle":
        hour = _hour(args)
        return {
            "targets": [f"bundle_h{hour}.zip"],
            "zip_of": (f"bundle_h{hour}.zip", f"run/bundle_h{hour}"),
        }
    if tool == "gridspine_compute_capacity":
        before = _data(tree, "run/capacity.csv")
        return {
            "targets": ["run/capacity.csv", "run/bundle_h*/capacity.csv"],
            "capacity": (str(args["bus"]), str(args["kind"]), before),
        }
    if tool == "gridspine_assess_connection":
        try:
            from gridspine.drivers.connection import _facility, assessment_id
        except ImportError as exc:  # a build without gridspine
            raise _Unreadable("gridspine") from exc

        fac, profile = _facility(
            {
                "bus": args["bus"],
                "load_mw": float(args["load_mw"]),
                "load_pf": float(args.get("load_pf", 0.98)),
                "onsite_mw": float(args.get("onsite_mw", 0.0)),
                "onsite_converter": bool(args.get("onsite_converter", True)),
                "profile": args.get("profile", "eu_rfg_dcc_ce"),
            }
        )
        return {
            "targets": ["run/connection.csv", "run/bundle_h*/connection.csv"],
            "connection": (
                assessment_id(fac, profile),
                {
                    "bus": fac.bus,
                    "load_mw": fac.load_mw,
                    "load_pf": fac.load_pf,
                    "onsite_mw": fac.onsite_mw,
                    "onsite_converter": fac.onsite_converter,
                    "profile": profile,
                },
                _data(tree, "run/connection.csv"),
            ),
        }
    raise KeyError(tool)


def _lock_for(tool: str, project):
    if tool not in ("gridspine_compute_capacity", "gridspine_assess_connection"):
        return None
    from services import gridspine_service as gs

    return gs._capacity_lock(_root(project) / "run")


def _create_note(args: dict) -> dict:
    """`gridspine_create_study`: the project does not exist yet, so its folder
    is found after the call, by name."""
    name = str(args.get("name") or "")
    data = dict(args.get("config") or {})
    data["outdir"] = "."
    existing = _find_project(name)
    before = {}
    if existing is not None:  # the call is refused; nothing may change
        project, kind = existing
        before = _hashes(_snapshot(_root(project), None, [], project_kind=kind))
    return {
        "tool": "gridspine_create_study",
        "name": name,
        "data": data,
        "root": None,
        "lock": None,
        "targets": ["config.json", _PROJECT],
        "want": {"created": True, **({"refused": True} if existing else {})},
        "before": before,
    }


def _find_project(name: str):
    """`(project, kind)` of the project the acting user can open by `name`,
    or None when there is none."""
    from services import chat_tools
    from services import gridspine_service as gs

    with chat_tools._acting() as (db, user):
        try:
            project = chat_tools._gridspine_project(db, user, name)
        except HTTPException as exc:
            if exc.status_code == 404:
                return None
            raise
        return project, gs.kind_of(project)


def note(tool: str, args: dict) -> dict:
    """The request and the folder before the handler runs."""
    try:
        args = dict(args or {})
        if tool == "gridspine_create_study":
            return _create_note(args)
        from harness.campus_file_readback import _project

        project = _project(args)
        root = _root(project)
        try:
            tree0 = _snapshot(root, None, ["run/capacity.csv", "run/connection.csv"])
            plan = _plan(tool, args, project, root, tree0)
        except HTTPException:
            # The service refuses this call: nothing may change.
            tree = _snapshot(root, None, [])
            return {
                "tool": tool,
                "root": root,
                "lock": None,
                "targets": [],
                "want": {"refused": True},
                "before": _hashes(tree),
            }
        lock = _lock_for(tool, project)
        tree = _snapshot(root, lock, plan["targets"])
        want = {k: v for k, v in plan.items() if k != "targets"}
        if "capacity" in want:  # the bytes read under the lock
            want["capacity"] = (*want["capacity"][:2], _data(tree, "run/capacity.csv"))
            screen = _capacity(want["capacity"][2])
            if screen is None or screen.empty:  # no hour to ask for: not evidenced
                want["unevidenced"] = True
        if "connection" in want:
            want["connection"] = (
                *want["connection"][:2],
                _data(tree, "run/connection.csv"),
            )
        return {
            "tool": tool,
            "root": root,
            "lock": lock,
            "targets": plan["targets"],
            "want": want,
            "before": _hashes(tree),
            "tree": tree,
        }
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("gridspine read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def read(note_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    try:
        if note_["tool"] == "gridspine_create_study":
            return _read_created(note_)
        tree = _snapshot(note_["root"], note_["lock"], note_["targets"])
    except (_Unreadable, OSError):
        logger.warning("gridspine read-back failed", exc_info=True)
        return {"error": "readback_failed"}
    return {"after": _hashes(tree), "tree": tree}


def _read_created(note_: dict) -> dict:
    found = _find_project(note_["name"])
    if found is None:
        return {"after": {}, "tree": {}}
    project, kind = found
    root = _root(project)
    tree = _snapshot(root, None, note_["targets"], project_kind=kind)
    return {"after": _hashes(tree), "tree": tree, "project": project}


def _json(raw: bytes | None):
    try:
        return json.loads(raw) if raw is not None else None
    except ValueError:
        return None


def _overlay_not_done(want, tree) -> bool:
    overlay, unit, param = want
    got = _json(_data(tree, "templates_overlay.json"))
    if not isinstance(got, dict):
        return True
    expected = json.loads(json.dumps(overlay))
    entry = got.get(unit, {}).get(param) if isinstance(got.get(unit), dict) else None
    if not isinstance(entry, dict) or not (
        isinstance(entry.get("at"), str) and entry["at"]
    ):
        return True
    expected[unit][param].pop("at", None)
    got = json.loads(json.dumps(got))
    got[unit][param].pop("at")
    return got != expected


def _zip_not_done(want, tree) -> bool:
    zip_rel, bundle = want
    raw = _data(tree, zip_rel)
    if raw is None:
        return True
    prefix = bundle + "/"
    name = PurePosixPath(bundle).name
    expected = {
        f"{name}/{rel[len(prefix) :]}": h
        for rel, (h, _d) in tree.items()
        if rel.startswith(prefix)
    }
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            got = {
                i.filename: _sha(zf.read(i)) for i in zf.infolist() if not i.is_dir()
            }
    except (zipfile.BadZipFile, OSError):
        return True
    # The service adds one note to the zip of a run that is out of date.
    note = f"{name}/{out_of_date.NOTE_FILE}"
    if got.get(note) == _sha(out_of_date.note(out_of_date.STUDY).encode()):
        del got[note]
    return not expected or got != expected


def _csv(raw: bytes | None, validate, **kw):
    """A table the service accepts, or None."""
    import pandas as pd

    if raw is None:
        return None
    try:
        return validate(pd.read_csv(io.BytesIO(raw), **kw))
    except Exception:  # noqa: BLE001 - not a table the service accepts
        return None


def _records(table) -> dict:
    import pandas as pd

    return {
        tuple(r[k] for k in table.attrs["key"]): {
            k: (None if pd.isna(v) else v) for k, v in r.items()
        }
        for r in table.to_dict(orient="records")
    }


def _same_records(a: dict, b: dict) -> bool:
    """`_records` equality, floats to a part in 1e9. The service re-reads and
    re-writes the rows it does not touch, and pandas' default CSV float parser
    can move a value by one ulp each way, so exact equality is false for some
    solves and true for others."""
    if a.keys() != b.keys():
        return False
    for key, row in a.items():
        other = b[key]
        if row.keys() != other.keys():
            return False
        for col, x in row.items():
            y = other[col]
            if x != y and not (
                isinstance(x, float)
                and isinstance(y, float)
                and math.isclose(x, y, rel_tol=1e-9, abs_tol=1e-12)
            ):
                return False
    return True


def _capacity(raw):
    try:
        from gridspine.schema.capacity import validate_capacity
    except ImportError as exc:  # a build without gridspine
        raise _Unreadable("gridspine") from exc

    table = _csv(
        raw,
        validate_capacity,
        dtype={"binding_element": object, "binding_contingency": object},
    )
    if table is not None:
        table.attrs["key"] = ("bus", "hour", "kind")
    return table


def _capacity_not_done(want, tree) -> list[str]:
    bus, kind, before_raw = want
    table, before = _capacity(_data(tree, "run/capacity.csv")), _capacity(before_raw)
    if table is None or before is None:
        return ["run/capacity.csv"]
    hours = sorted(int(h) for h in before["hour"].unique())
    if not hours:  # nothing to ask for: the request is not evidenced
        return ["run/capacity.csv"]
    got, was = _records(table), _records(before)
    bad = []
    for hour in hours:
        row = got.get((bus, hour, kind))
        if row is None or row["method"] != "ac":
            bad.append("run/capacity.csv")
            break
    asked = {(bus, h, kind) for h in hours}
    if not _same_records(
        {k: v for k, v in got.items() if k not in asked},
        {k: v for k, v in was.items() if k not in asked},
    ):
        bad.append("run/capacity.csv")
    bundles = _bundle_hours(tree)
    for hour in sorted(set(hours) & set(bundles)):
        copy = _capacity(_data(tree, f"run/bundle_h{hour}/capacity.csv"))
        row = None if copy is None else _records(copy).get((bus, hour, kind))
        if row is None or row["method"] != "ac":
            bad.append(f"run/bundle_h{hour}/capacity.csv")
    return bad


def _bundle_hours(tree: dict) -> list[int]:
    """The hours with a bundle (a manifest), as the driver counts them."""
    out = []
    for rel in tree:
        parts = rel.split("/")
        if (
            len(parts) == 3
            and parts[0] == "run"
            and parts[1].startswith("bundle_h")
            and parts[2] == "manifest.json"
        ):
            with contextlib.suppress(ValueError):
                out.append(int(parts[1][len("bundle_h") :]))
    return sorted(out)


def _connection(raw):
    try:
        from gridspine.schema.connection import validate_connection
    except ImportError as exc:  # a build without gridspine
        raise _Unreadable("gridspine") from exc

    table = _csv(
        raw,
        lambda df: validate_connection(
            df.astype({"assessment_id": str}), key=("assessment_id", "hour", "check")
        ),
        dtype={"assessment_id": str},
    )
    if table is not None:
        table.attrs["key"] = ("assessment_id", "hour", "check")
    return table


_FACILITY_BOOLS = ("onsite_converter",)


def _connection_not_done(want, tree) -> list[str]:
    aid, facility, before_raw = want
    table = _connection(_data(tree, "run/connection.csv"))
    before = None if before_raw is None else _connection(before_raw)
    if table is None or (before_raw is not None and before is None):
        return ["run/connection.csv"]
    selected = _csv(_data(tree, _SELECTED), lambda df: df)
    bundles = _bundle_hours(tree)
    hours = (
        []
        if selected is None or "hour" not in selected
        else sorted(int(h) for h in selected["hour"] if int(h) in bundles)
    )
    if not hours:
        return ["run/connection.csv"]

    def mine(frame, hour=None):
        sub = frame[frame["assessment_id"] == aid]
        return sub if hour is None else sub[sub["hour"] == hour]

    def facility_ok(rows):
        return len(rows) > 0 and all(
            all(
                (bool(r[k]) == v) if k in _FACILITY_BOOLS else (r[k] == v)
                for k, v in facility.items()
            )
            for r in rows.to_dict(orient="records")
        )

    bad = []
    if sorted(int(h) for h in mine(table)["hour"].unique()) != hours or not facility_ok(
        mine(table)
    ):
        bad.append("run/connection.csv")
    if before is not None and not _same_records(
        _records(table[table["assessment_id"] != aid]),
        _records(before[before["assessment_id"] != aid]),
    ):
        bad.append("run/connection.csv")
    for hour in hours:
        copy = _connection(_data(tree, f"run/bundle_h{hour}/connection.csv"))
        if copy is None or not facility_ok(mine(copy, hour)):
            bad.append(f"run/bundle_h{hour}/connection.csv")
    return bad


def _created_not_done(note_, read_) -> list[str]:
    from services import gridspine_service as gs

    after = read_["after"]
    if after.get(_PROJECT) != gs.PLANNING_DYNAMICS:
        return [_PROJECT]
    want = _config_bytes(gs.config_for_dir(_root(read_["project"]), note_["data"]))
    return [] if after.get("config.json") == _sha(want) else ["config.json"]


def _not_done(note_: dict, read_: dict) -> list[str]:
    want, after, tree = note_["want"], read_["after"], read_["tree"]
    if want.get("refused"):
        return ["(refused)"]
    if want.get("created"):
        return _created_not_done(note_, read_)
    bad = [rel for rel, h in want.get("bytes", {}).items() if after.get(rel) != h]
    bad += [rel for rel in want.get("present", []) if rel not in after]
    if "overlay" in want and _overlay_not_done(want["overlay"], tree):
        bad.append("templates_overlay.json")
    if "zip_of" in want and _zip_not_done(want["zip_of"], tree):
        bad.append(want["zip_of"][0])
    if "capacity" in want:
        bad += _capacity_not_done(want["capacity"], tree)
    if "connection" in want:
        bad += _connection_not_done(want["connection"], tree)
    return bad


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: completed / partial / failed / uncertain for one call."""
    if not note_ or note_.get("error"):
        return {"outcome": "uncertain", "reason": "no_submission"}
    if not isinstance(read_, dict) or "error" in read_:
        return {"outcome": "uncertain", "reason": "readback_failed"}
    before, after = note_["before"], read_["after"]
    try:
        bad = _not_done(note_, read_)
    except (_Unreadable, OSError):  # e.g. a build without gridspine
        logger.warning("gridspine read-back: cannot judge", exc_info=True)
        return {"outcome": "uncertain", "reason": "readback_failed"}
    changed = any(after.get(r) != before.get(r) for r in set(after) | set(before))
    if bad:
        return {
            "outcome": (
                "uncertain" if changed or note_["want"].get("unevidenced") else "failed"
            ),
            "reason": "not_as_requested",
            "paths_not_done": sorted(set(bad)),
        }
    extra = sorted(
        r
        for r in set(after) | set(before)
        if not any(_matches(r, p) for p in note_["targets"])
        and after.get(r) != before.get(r)
    )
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
    """A call whose handler raised: failed only when the folder is unchanged."""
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
