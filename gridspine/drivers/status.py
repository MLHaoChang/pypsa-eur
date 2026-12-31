"""What a study directory says about itself — read from the artifacts, only.

Increment 4, task 2. The backend asks three questions between runs: how far
did this get, which hours did it pick, what did it assume. All three are
answered here from files on disk, with no reference to the job that wrote
them, because the process that ran the study is usually gone by the time
someone asks — a restarted backend, a recycled container, a study opened a
week later. The spec makes it a contract rather than a nicety: a stage failure
is a typed artifact in the study directory, and "runs resume from the last
valid artifact".

The state machine is deliberately dull. Each stage has ONE completion signal
on disk; a stage is `done` when its signal is there, `running` when the stage
before it is done and its own signal is not, and `pending` otherwise — so a
directory missing an early artifact never claims a late stage. An
`error_<stage>.json` artifact overrides the stage it names (`failed`, or
`aborted` when the cause is a `StudyAborted`) and leaves everything after it
`pending`.

Only the standard library, pandas, and the schema layer: this module is on the
boundary the backend calls, and it must not import an engine to answer "how
far did this get".
"""
import json
import math
import time
from pathlib import Path

import pandas as pd

from gridspine.drivers.freshness import compare as _compare_inputs
from gridspine.drivers.freshness import project_now, project_of, read_balance, read_record, said_of_dispatch
from gridspine.drivers.progress import PROGRESS_RECORD, PROGRESS_RUN
from gridspine.drivers.year_study import REASON_SEP, STAGES, with_project_note
from gridspine.schema.contracts import ContractError

#: A live record whose `updated_at` is older than this belongs to a dead run.
#: Its heartbeat (`drivers.progress.HEARTBEAT_S`) beats ten times in it; the
#: writer and this reader share the host's clock. The solver releases the GIL
#: while it solves (highspy), so a long solve does not stall the heartbeat.
STALE_AFTER_S = 300.0

#: The five states a stage can be in, in the order they appear in a run.
STAGE_STATES = ("pending", "running", "done", "failed", "aborted")


def _error_artifacts(outdir: Path) -> dict:
    """stage -> the parsed error artifact, for every `error_<stage>.json` present."""
    out = {}
    for path in sorted(outdir.glob("error_*.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        stage = data.get("stage")
        if stage:
            out[stage] = data
    return out


def _manifest(outdir: Path) -> dict:
    path = outdir / "manifest.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _n_selected(outdir: Path):
    path = outdir / "selected.csv"
    if not path.is_file():
        return None
    try:
        return int(len(pd.read_csv(path)))
    except (OSError, ValueError):
        return None


def _is_progress_file(name: str) -> bool:
    """The progress pair, or the temp file `Progress._write` leaves if a kill
    lands mid-write (`<name>.<random>.tmp`): part of the pair, not an artifact."""
    return name in (PROGRESS_RUN, PROGRESS_RECORD) or any(
        name.startswith(base + ".") and name.endswith(".tmp")
        for base in (PROGRESS_RUN, PROGRESS_RECORD)
    )


def _live_record(outdir: Path) -> dict:
    """The running run's live `progress.json`, or `{}`.

    `{}` when there is none, it is unreadable, or it belongs to another run: its
    nonce must match `progress.run`, which the current run wrote when it began
    (a timestamp compare would trust two clocks).

    `{}` too when the run is dead: a hard kill skips the run's cleanup and
    leaves a record with a matching nonce, but also stops its heartbeat, so a
    record whose `updated_at` is missing, not a finite number, or further than
    `STALE_AFTER_S` from now either way is not overlaid, and no elapsed time grows for a run that is gone (project-io 13).
    """
    try:
        body = json.loads((outdir / PROGRESS_RECORD).read_text())
        run = (outdir / PROGRESS_RUN).read_text().strip()
    except (OSError, ValueError):
        return {}
    if not isinstance(body, dict) or not run or body.get("run") != run:
        return {}
    beat = body.get("updated_at")
    # A finite real number: a bool is not a time (GK A R4), NaN and inf are not
    # a heartbeat. One further ahead than the bound is a clock step, not a beat.
    if isinstance(beat, bool) or not isinstance(beat, (int, float)):
        return {}
    try:
        beat = float(beat)  # an integer too large for a float overflows
    except OverflowError:
        return {}
    if not math.isfinite(beat) or abs(time.time() - beat) > STALE_AFTER_S:
        return {}
    try:
        return {
            "stage": str(body["stage"]),
            "done": int(body["done"]),
            "total": int(body["total"]),
            "stage_started_at": (float(body["stage_started_at"])
                                 if body.get("stage_started_at") is not None else None),
        }
    except (KeyError, TypeError, ValueError):
        return {}


#: Said of a run whose tables have no balance record and may come from a project.
OLD_RUN_NOTE = (
    "Not checked: this run was made before the study checked for batteries, stores and process links, "
    "so some may be missing from it. Run {again} to check it."
)


def _source_notes(outdir: Path, manifest: dict, project_file) -> tuple:
    """`(notes, project)`: what is said about the dispatch, and for a reuse how its project is now
    (`freshness.project_now`).

    From the manifest; for a run that has none yet, or failed before it, from the record the dispatch stage left
    beside its tables. A run made before there was one says so itself, unless no project fed it.
    """
    source = manifest.get("dispatch_source")
    if manifest:
        reuse = isinstance(source, dict) and "path" in source
    else:
        reuse = "from_dispatch" in (read_record(outdir)[0] or {}).get("sources", {})
    said = said_of_dispatch(source) or read_balance(outdir)
    if said is None:
        has_tables = (outdir / "dispatch.csv").is_file() and (outdir / "loads.csv").is_file()
        project = project_of(outdir) if has_tables else {}
        again = "the source study again, then this one," if reuse else "the study again"
        said = {"notes": [], "unchecked": [] if project == {} else [OLD_RUN_NOTE.format(again=again)]}
    else:
        project = said["project"]
    now = project_now(project, project_file) if reuse else "same"
    return {
        # What it leaves out of, or changes from, its source.
        "source_notes": said["notes"],
        # What could not be checked about it.
        "source_unchecked": with_project_note(said["unchecked"], project, now),
    }, now


def dispatch_project(outdir):
    """The `project` (`said_of_dispatch`) behind the run's tables, from its manifest or the record beside them."""
    outdir = Path(outdir)
    said = said_of_dispatch(_manifest(outdir).get("dispatch_source")) or read_balance(outdir)
    return project_of(outdir) if said is None else said["project"]


def stage_status(outdir, inputs: dict | None = None, project_file=None) -> dict:
    """Per-stage state, the selection, and the error artifact if there is one.

    Returns ``{"status", "resumable", "error", "selected_hours",
    "converged_hours", "hours_without_solution", "bundles", "stages": {stage: {"state", "done",
    "total"}}}``. `status` is the run's own: `not started`, `running`,
    `completed`, `failed` or `aborted`.

    `inputs` is `drivers.freshness.run_inputs` of the study's config as it is
    NOW. Given, the answer adds `freshness` (`current`, `stale`, or `unknown`
    when it cannot be judged), `stale_inputs`, what changed since the run
    started, and `freshness_reason` for an unknown
    (`drivers.freshness.compare`); `status` stays the run's own. A stale run is not
    `resumable`: resuming would reuse a dispatch computed from the old inputs.

    `project_file` is the project behind a reused dispatch, as the caller knows
    it. When it is not the one the dispatch was solved in, or cannot be
    compared, the notes say so and the run is not `current`.
    """
    outdir = Path(outdir)
    manifest = _manifest(outdir)
    errors = _error_artifacts(outdir)
    n = _n_selected(outdir)
    screen = manifest.get("screen")

    lf_done = len(list(outdir.glob("lf_*_bus.csv")))
    screen_done = len(list(outdir.glob("screening_h*.csv")))
    bundle_done = len([p for p in outdir.glob("bundle_h*") if (p / "manifest.json").is_file()])
    has_manifest = bool(manifest)

    # (complete?, done, total) per stage — one signal each, all from disk.
    signals = {
        "ingest": ((outdir / "loads.csv").is_file(), None, None),
        "dispatch": ((outdir / "dispatch.csv").is_file(), None, None),
        "ranking": ((outdir / "metrics.csv").is_file() and (outdir / "selected.csv").is_file(), None, None),
        "loadflow": (n is not None and lf_done >= n, lf_done, n),
        "screening": (
            (screen is False) or (n is not None and screen_done >= n),
            screen_done, n,
        ),
        "handoff": (
            has_manifest and (screen is False or (n is not None and bundle_done >= n)),
            bundle_done, n,
        ),
    }

    # A directory with nothing in it has not started; one with any artifact has.
    # Without this the first stage would read `running` for a study that was
    # only ever created — the difference the UI shows as a queued job.
    #
    # The progress pair (`progress.run`, `progress.json`) is written as a run
    # begins, so it counts as started only while the record is live: a run that
    # just began reads `running`. A hard kill (project-io 13) leaves the pair
    # behind with a stopped heartbeat; `_live_record` — the one test of
    # liveness — then says it is dead, and the pair alone must not make the
    # study read as started (project-io 14).
    live = _live_record(outdir)
    started = outdir.is_dir() and (
        bool(live) or any(not _is_progress_file(f.name) for f in outdir.iterdir())
    )

    stages, blocked = {}, False
    for stage in STAGES:
        complete, done, total = signals[stage]
        if stage in errors:
            cause = str(errors[stage].get("cause", ""))
            state = "aborted" if "studyaborted" in cause.lower().replace(" ", "") else "failed"
            blocked = True
        elif blocked:
            state = "pending"
        elif complete or any(later in errors for later in STAGES[STAGES.index(stage) + 1:]):
            state = "done"  # a later stage that failed had this one's result
        else:
            state = "running" if _previous_done(stages, stage, started) else "pending"
            blocked = True
        # The running stage's own artifacts appear only when it ends; the live
        # record (`progress.json`, written by the run) says how far it is.
        # Disk still wins: a stage done on disk, or failed, ignores it.
        record = live if state == "running" and live.get("stage") == stage else {}
        if total is None and record.get("total", 0) > 0:
            # Clamped: a record counts work, it never completes a stage.
            total = record["total"]
            done = min(max(record["done"], 0), total)
        if total is None:
            done, total = (1, 1) if state == "done" else (0, 1)
        stages[stage] = {"state": state, "done": int(done or 0), "total": int(total or 0)}
        if record.get("stage_started_at") is not None:
            stages[stage]["elapsed_s"] = round(max(0.0, time.time() - record["stage_started_at"]), 1)

    failed = next((s for s in STAGES if stages[s]["state"] in ("failed", "aborted")), None)
    if failed is not None:
        status = stages[failed]["state"]
    elif all(stages[s]["state"] == "done" for s in STAGES):
        status = manifest.get("status", "completed")
    elif any(stages[s]["state"] != "pending" for s in STAGES):
        status = "running"
    else:
        status = "not started"

    freshness = _compare_inputs(outdir, inputs) if inputs is not None else None
    source_notes, project = _source_notes(outdir, manifest, project_file)
    if freshness is not None and freshness[0] == "current" and project != "same":
        # The tables it took over are unchanged, but not the project they came from.
        freshness = (
            ("stale", ["from_dispatch"], None) if project == "changed"
            else ("unknown", [], "the project behind the dispatch cannot be compared")
        )
    resumable = (outdir / "dispatch.csv").is_file() and (outdir / "loads.csv").is_file()
    out = {
        "status": status,
        # A run of unknown freshness keeps today's answer (GK A P07-5).
        "resumable": resumable and (freshness is None or freshness[0] != "stale"),
        "error": errors.get(failed) if failed else None,
        "selected_hours": [int(h) for h in manifest.get("selected_hours", _selected_hours(outdir))],
        "converged_hours": [int(h) for h in manifest.get("converged_hours", [])],
        # Hours of the whole year without a load flow solution: never a pass, and not in the severity ranking.
        "hours_without_solution": [
            int(h) for h in (manifest.get("n1_severity_ac_pass") or {}).get("hours_not_converged", [])
        ],
        "bundles": {str(h): p.name for h, p in _bundles(outdir).items()},
        "stages": stages,
        **source_notes,
        # Spec stage 6 (increment 6): per bundle hour, whether the engineer's
        # PowerFactory export has been read back and how it did — the short
        # form; `drivers.readback.readback_status` has the whole summary.
        "readback": _readback_short(outdir),
    }
    if freshness is not None:
        out["freshness"], out["stale_inputs"], out["freshness_reason"] = freshness
    return _encodable(out)


def _encodable(value, depth: int = 0):
    """`value` with "?" for each half of a surrogate pair in its texts. JSON can
    hold one, UTF-8 cannot, and a bundle brings its own files: one such text
    would make every answer with this status fail. So would endless nesting,
    which ends as null: a status is a few levels deep."""
    if isinstance(value, str):
        return value.encode("utf-8", "replace").decode("utf-8")
    if not isinstance(value, (dict, list)):
        return value
    if depth > 50:
        return None
    if isinstance(value, dict):
        return {_encodable(k): _encodable(v, depth + 1) for k, v in value.items()}
    return [_encodable(v, depth + 1) for v in value]


def _readback_short(outdir: Path) -> dict:
    out = {}
    for hour, bundle in _bundles(outdir).items():
        path = bundle / "readback.json"
        if not path.is_file():
            continue
        try:
            summary = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        branches = summary.get("branches")
        out[str(hour)] = {
            "pass": bool(summary.get("pass")),
            "bus": {k: summary["bus"][k] for k in ("n", "n_ok")} if summary.get("bus") else None,
            "branches": {k: branches[k] for k in ("n", "n_ok")} if branches else None,
        }
    return out


def _previous_done(stages: dict, stage: str, started: bool) -> bool:
    i = STAGES.index(stage)
    if i == 0:
        return started
    return stages[STAGES[i - 1]]["state"] == "done"


def _selected_hours(outdir: Path) -> list:
    path = outdir / "selected.csv"
    if not path.is_file():
        return []
    try:
        return [int(h) for h in pd.read_csv(path)["hour"]]
    except (OSError, KeyError, ValueError):
        return []


def _bundles(outdir: Path) -> dict:
    out = {}
    for p in sorted(outdir.glob("bundle_h*")):
        if (p / "manifest.json").is_file():
            try:
                out[int(p.name[len("bundle_h"):])] = p
            except ValueError:
                continue
    return out


def ranked_snapshots(outdir) -> pd.DataFrame:
    """The selection joined to every ranking metric — one row per selected hour.

    `reasons` comes back as a list (the CSV joins it on `REASON_SEP`), which is
    the shape the action layer and the copilot want; the metric columns are
    whatever `metrics.csv` holds, so a new criterion appears here for free.
    """
    outdir = Path(outdir)
    selected, metrics = outdir / "selected.csv", outdir / "metrics.csv"
    for path in (selected, metrics):
        if not path.is_file():
            raise ContractError(f"no ranked snapshots in {outdir}: {path.name} is missing")
    sel = pd.read_csv(selected)
    sel["hour"] = sel["hour"].astype(int)
    sel["reasons"] = [
        [] if not isinstance(r, str) or not r else r.split(REASON_SEP) for r in sel["reasons"]
    ]
    if "reactive_note" in sel.columns:
        sel["reactive_note"] = sel["reactive_note"].fillna("")
    met = pd.read_csv(metrics)
    met["hour"] = met["hour"].astype(int)
    return sel.merge(met, on="hour", how="left", validate="one_to_one")


def ledger_entries(outdir) -> dict:
    """The assumptions ledger AS DATA, from the newest bundle or the manifest.

    A bundle's `ledger.json` is the richer answer (it carries the provenance
    counts and the measurements the study established); before any bundle
    exists the manifest's `ledger` list is all there is.
    """
    outdir = Path(outdir)
    bundles = _bundles(outdir)
    if bundles:
        path = bundles[max(bundles)] / "ledger.json"
        if path.is_file():
            return json.loads(path.read_text())
    manifest = _manifest(outdir)
    if "ledger" in manifest:
        return {"entries": list(manifest["ledger"]), "provenance_counts": {},
                "measurements": {}, "hour": None}
    raise ContractError(f"no ledger in {outdir}: neither a bundle nor a manifest carries one")
