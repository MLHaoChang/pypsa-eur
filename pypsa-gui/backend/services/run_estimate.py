"""
How long a project's next run will take, from its own past runs.

Run progress spec (`.scratch/run-progress/spec.md` §2, slice 1). The estimate
is the median wall time (`finished_at - started_at`) of the project's last
`SAMPLE_SIZE` completed runs of the same kind and the same solver mode. With
fewer than `MIN_SAMPLES` such runs it is unknown, and it says so: `seconds`
is None, never 0. It always carries its basis (`samples`, the run ids), so a
screen says "based on the last n runs of this project" and never a promise.

Only this project's runs count (GK B, slice 1 plan (a)): another project's
model can be any size. Queue waiting time is not part of it.

What makes up "mode" (`mode_key`), per kind:

- `solve`: the solver config's `mode`, `solver_name` and
  `multi_investment_periods`, read through the same parser the queue uses for
  a job's snapshot (`routers.projects._solver_config_from_dict`).
- `campus` and `profile_gen`: the job's whole settings snapshot (canonical
  JSON). Those jobs store their own settings, not a solver config: a campus
  run's island checks and investment switches, or an island-tuning action,
  change its length far more than anything else, so only identical settings
  compare.
- `gridspine`: no snapshot, so every run of the project compares.

Network size and snapshot count are not part of the key. The `solve_jobs` row
does not record them, and a project's size rarely changes between runs; when
it does, the median of five moves within a few runs, and the status line says
"longer than usual" for a run past its estimate.

Known limit: the store reads the latest `COMPLETED_RUNS_LIMIT` (50) completed
runs of the project and kind, and the mode match happens here, after that
cut. A project with more than 50 newer runs in another mode reads as unknown
(or fewer samples) in the old mode until it has run twice in it again.
"""

from __future__ import annotations

import json
import logging
import math
import statistics
import uuid
from datetime import datetime, UTC
from typing import Any

logger = logging.getLogger(__name__)

#: How many of the latest eligible runs the median is taken over.
SAMPLE_SIZE = 5
#: Fewer eligible runs than this, and the estimate is unknown.
MIN_SAMPLES = 2

#: The solver-config fields that make two runs comparable.
MODE_FIELDS = ("mode", "solver_name", "multi_investment_periods")

#: Marker for a row whose solver config cannot be read: never equal to any key.
_UNREADABLE = object()


def mode_key(kind: str, solver_config: str | None) -> Any:
    """
    The comparable part of a `kind` job's settings snapshot.

    None (no snapshot) is its own key, so such runs compare with each other.
    A snapshot that does not parse returns `_UNREADABLE`, which matches
    nothing, so the row is left out rather than failing the request.
    """
    if solver_config is None:
        return None
    try:
        data = json.loads(solver_config)
        if not isinstance(data, dict):
            return _UNREADABLE
        if kind != "solve":
            return json.dumps(data, sort_keys=True)
        from routers.projects import _solver_config_from_dict

        config = _solver_config_from_dict(data)
        return tuple(getattr(config, f) for f in MODE_FIELDS)
    except Exception:  # noqa: BLE001 — an unreadable snapshot is excluded, never a 500
        # Debug, not warning: the status line polls this, so a warning would
        # repeat for every unreadable past row on every poll.
        logger.debug("run_estimate: unreadable %s settings snapshot excluded", kind)
        return _UNREADABLE


def _utc(value: Any) -> datetime | None:
    """A timezone-aware datetime in UTC, or None for anything else (naive included)."""
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        return None
    return value.astimezone(UTC)


def duration_s(row: dict) -> float | None:
    """A completed row's wall time in seconds, or None when it cannot count."""
    if row.get("status") != "completed":
        return None
    started, finished = _utc(row.get("started_at")), _utc(row.get("finished_at"))
    if started is None or finished is None:
        return None
    seconds = (finished - started).total_seconds()
    if seconds <= 0:
        return None
    return seconds


def unknown() -> dict:
    """The estimate when there is nothing to base it on."""
    return {"seconds": None, "samples": 0, "run_ids": []}


def estimate(rows: list[dict], kind: str, key: Any) -> dict:
    """
    The estimate from `rows` (one project's runs of one kind, any order).

    Keeps the rows that are completed, have a positive UTC duration and match
    `key`; takes the latest `SAMPLE_SIZE` by `finished_at`; returns the median
    of their durations. For an even count that is the mean of the two middle
    values (`statistics.median`).
    """
    if key is _UNREADABLE:
        return unknown()
    eligible = []
    for row in rows:
        seconds = duration_s(row)
        row_key = mode_key(kind, row.get("solver_config"))
        if seconds is None or row_key is _UNREADABLE or row_key != key:
            continue
        eligible.append((_utc(row["finished_at"]), seconds, str(row.get("id"))))
    eligible.sort(key=lambda e: e[0], reverse=True)
    used = eligible[:SAMPLE_SIZE]
    if len(used) < MIN_SAMPLES:
        return {"seconds": None, "samples": len(used), "run_ids": [r[2] for r in used]}
    return {
        "seconds": statistics.median(r[1] for r in used),
        "samples": len(used),
        "run_ids": [r[2] for r in used],
    }


def for_job(
    job_id: Any,
    project_key: str,
    kind: str,
    solver_config: str | None,
    history: dict | None = None,
) -> dict:
    """The estimate for job `job_id`: its project's other completed runs of its
    kind under the same mode. The job itself never counts towards its own.

    `history`, when given, caches the store read per `(project_key, kind)`, so
    a listing of several jobs reads each project's runs once."""
    from services import solve_job_store

    cache_key = (project_key, kind)
    if history is not None and cache_key in history:
        runs = history[cache_key]
    else:
        runs = solve_job_store.load_completed_runs(project_key, kind)
        if history is not None:
            history[cache_key] = runs
    rows = [r for r in runs if str(r.get("id")) != str(job_id)]
    return {"kind": kind, **estimate(rows, kind, mode_key(kind, solver_config))}


def for_queue_job(job_id: Any, job: dict, history: dict | None = None) -> dict:
    """
    The estimate for a solve-queue job the caller may already see (`job` is its
    public view): the one source of `GET /api/simulation/queue/{job_id}/estimate`
    and of the assistant's status tools (`estimate_block`).

    Unknown, never an error, for a kind outside the queue's, a job with no
    project key, or a job with no stored row: no stored row means no settings
    snapshot to compare on, and reading that as "no snapshot" would match the
    project's snapshot-less runs, a different mode (GK B 63, R1).
    """
    from services import solve_job_store
    from services.solve_queue import KIND_SOLVE, KINDS

    kind = job.get("kind") or KIND_SOLVE
    project_key = job.get("project_key")
    if kind not in KINDS or not project_key:
        return {"kind": kind, **unknown()}
    try:
        parsed = uuid.UUID(str(job_id))
    except ValueError:
        return {"kind": kind, **unknown()}
    row = solve_job_store.load_job(parsed)
    if row is None:
        return {"kind": kind, **unknown()}
    return for_job(job_id, project_key, kind, row.get("solver_config"), history)


# ── The estimate in the assistant's words (run progress slice 6) ────────────

#: The words for an estimate that does not exist yet (spec §2, "unknown").
UNKNOWN_WORDS = (
    "No estimate yet: fewer than two finished runs of this project with these settings."
)
#: The words when reading the estimate failed: unknown, with its reason.
UNREADABLE_WORDS = "No estimate: the past runs could not be read."


def _round_half_up(x: float) -> int:
    """JavaScript's `Math.round`, so these words match the status line's."""
    return math.floor(x + 0.5)


def about_minutes(seconds: float) -> str:
    """A duration in words, as the run status line says it
    (`frontend/src/utils/runStatus.ts` `aboutMinutes`): "under a minute",
    whole minutes below 10, the nearest 5 minutes above."""
    if seconds < 60:
        return "under a minute"
    minutes = seconds / 60
    if minutes < 10:
        return f"{max(1, _round_half_up(minutes))} min"
    return f"{_round_half_up(minutes / 5) * 5} min"


def _about(seconds: float) -> str:
    """`about_minutes` after "usually": "under a minute" takes no "about"."""
    words = about_minutes(seconds)
    return words if seconds < 60 else f"about {words}"


def progress_words(estimate_s: float, elapsed_s: float) -> str:
    """How far a running job is against its estimate, as the status line's
    `etaText` says it: never a negative time and never "0 min left"."""
    left = estimate_s - elapsed_s
    if left <= 0:
        return f"longer than usual (usually {_about(estimate_s)})"
    if left < 60:
        return "under a minute left"
    return f"about {about_minutes(left)} left"


def basis_words(samples: int) -> str:
    """The estimate's basis: never a promise (GK B 62 (a))."""
    return f"Based on your last {samples} run{'' if samples == 1 else 's'} of this project."


def scope_block(job: dict, open_project_key: str | None) -> dict | None:
    """
    The `not_applicable` estimate when there is none to read, else None: an
    ended run, or a run of another project than the open one. The queue's ACL
    is the organisation's, so a visible job can be another project's; its
    history is never read (GK B2 (5)).
    """
    from services.solve_queue import _TERMINAL

    if job.get("status") in _TERMINAL:
        return {"state": "not_applicable", "words": "The run has ended."}
    key = job.get("project_key")
    if not open_project_key:
        return {"state": "not_applicable", "words": "No estimate: no project is open."}
    if not key or str(key) != str(open_project_key):
        return {
            "state": "not_applicable",
            "words": "No estimate: this run belongs to another project than the open one.",
        }
    return None


def unreadable_block() -> dict:
    """The estimate when reading it failed: unknown, with its reason."""
    return {
        "state": "unknown",
        "seconds": None,
        "samples": 0,
        "run_ids": [],
        "basis": None,
        "words": UNREADABLE_WORDS,
    }


def words_block(est: dict, job: dict, *, now: float) -> dict:
    """
    `est` (a `for_queue_job` result) as a status tool returns it, in plain
    words. `state` is `known` or `unknown` (`seconds` None, never 0, and the
    words say why). It only reads: it never changes a poll, a timeout or the job.
    """
    seconds, samples = est["seconds"], est["samples"]
    base = {"seconds": seconds, "samples": samples, "run_ids": est["run_ids"]}
    if seconds is None or not seconds > 0:
        return {
            "state": "unknown",
            **base,
            "seconds": None,
            "basis": None,
            "words": UNKNOWN_WORDS,
        }
    out = {"state": "known", **base, "basis": basis_words(samples)}
    started = job.get("started_at")
    usual = f"A run like this usually takes {_about(seconds)}."
    if job.get("status") == "running":
        if isinstance(started, (int, float)) and math.isfinite(started):
            out["words"] = progress_words(seconds, max(0.0, now - started))
        else:
            out["words"] = f"Running. {usual}"
    else:
        position = job.get("position")
        where = f" at position {position}" if isinstance(position, int) else ""
        out["words"] = f"Waiting in the queue{where}. {usual}"
    return out
