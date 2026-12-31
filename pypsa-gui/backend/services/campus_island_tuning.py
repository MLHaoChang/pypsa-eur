"""
Recommended grid-forming settings of a hub project (E2E demo plan
2026-10-14 §7.2, slice 5, GFM-b; owner Q7(b)).

gridspine's ``gfm_settings_campus`` searches one droop and one equivalent
inertia per GFM converter that make the last campus run's events pass at
every hour with margin, or, when none within the bounds does, the capacity I7 would
buy. Here it is:

- run on demand, never inside the campus Run, as a ``campus`` job of the
  solve queue (``enqueue_settings``; the gatekeeper: on the solver's job and
  progress path): one job per project (and none while the I7 cuts are being
  applied, since their trials rerun the campus study), its stage on
  ``run_job_state``, its
  failure recorded. The search caps its own simulations (``max_sims``), and
  an abort stops it before its next simulation, writing nothing;
- read back (``get_settings``) with whether it is still the run's: a campus
  run after it, or a campus file, network or library the run is stale
  against (``campus_electrical_service._stale``), makes it ``stale`` (and a
  rerun of the island checks removes it,
  ``campus_electrical_service._island_hours_files``).

- applied (``apply_settings``): the recommended droop, τ_f or H_v (and
  i_max when the search could raise it) written into the island sidecar and
  the campus file, tagged ``assumed``; an element a DC 14 layout splits
  over several units gets it in every unit's block and its one sidecar
  entry, the units agreeing or the apply refused. The island study goes with the old
  inputs; the campus results go stale by their hash of the campus file; the
  hub must be re-solved, since droop, τ_f and H_v change its island rows
  (I2b): the applied record (``APPLIED_FILE``, beside the campus file, so a
  campus run keeps it) says so until the re-solved hub is saved.

The result is heuristic screening, labelled so.
"""
from __future__ import annotations

import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

import logging

from fastapi import HTTPException

from services import campus_electrical_service as ce, campus_island_sync, campus_island_verdict
from services.adequacy.lole_verdict import finite

logger = logging.getLogger(__name__)

#: The job's one stage, as ``run_job_state`` names it.
STAGE = "gfm_settings"
#: The campus job's action (in the job's settings); without it the job is the run.
ACTION = "gfm_settings"
#: The search's simulation cap. 1500 (was 400): the staged microgrid's search
#: needs about 1,200 to finish at k=1 (45 cases, each passing step re-checks
#: all of them); at the Guided default k=3 (136 cases) the search and its
#: verification finish inside it and the GFM/GFL comparison stops at it, said
#: in a note (2026-10-16). At about 0.23 s a simulation the cap is about 6
#: minutes of the job.
MAX_SIMS = 1500


def recommend(run_dir: Path, *, allow_i_max: bool = False, max_sims: int = MAX_SIMS,
              should_stop=None, progress=None) -> dict:
    """gridspine's recommender on a run directory (replaced in tests);
    ``should_stop`` is asked before every simulation and, in the check on
    every hour, between the events."""
    return ce.cs.gfm_settings_campus(run_dir, allow_i_max=allow_i_max, max_sims=max_sims,
                                     should_stop=should_stop, workers=ce.parallel.workers(), progress=progress)


def _run_dir(project) -> Path:
    return ce.campus_dir(project) / "run"


def get_settings(project) -> dict:
    """``_state(project)`` plus ``applied``: the last apply's record while the
    hub has not been re-solved since (``applied_record``), whatever became of
    the recommendation; None otherwise; and ``island_rows_now``, whether the
    solver settings have the island rows on."""
    out = _state(project)
    out["applied"] = applied_record(project)
    # Read-only (UX review N7): whether the hub solve reads the island rows as the solver settings
    # stand now, so a "capacity is needed" verdict can say it will not show in any result while they
    # are off. Not "when the hub was last solved": the name says now.
    out["island_rows_now"] = _island_rows_on(project)
    # When the recommendation was made (UTC, ISO 8601), for the Results tab's "run <date>".
    path = _run_dir(project) / ce.cs.GFM_SETTINGS_JSON
    out["recommended_at"] = (datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(timespec="seconds")
                             if path.is_file() else None)
    return out


def _state(project) -> dict:
    """``{state, reason, recommendation}``: ``state`` is ``not_run`` (no
    recommendation for this run), ``ready``, or ``stale`` (the run's frequency
    check is newer than it); ``recommendation`` is gridspine's
    ``campus_gfm_settings.json`` as written."""
    ce.require_capacity_expansion(project)
    run = _run_dir(project)
    path, events = run / ce.cs.GFM_SETTINGS_JSON, run / ce.cs.FREQ_EVENTS_CSV
    if not path.is_file():
        reason = ("Recommend GFM settings: it reads the last campus run's frequency check"
                  if events.is_file() else
                  "Run the campus study with island requirements first, then Recommend GFM settings")
        return {"state": "not_run", "reason": reason, "recommendation": None}
    try:
        rec = _finite(json.loads(path.read_text()))
    except (OSError, ValueError):
        return {"state": "stale", "recommendation": None,
                "reason": "The last recommendation could not be read; recommend GFM settings again"}
    if isinstance(rec, dict):
        if rec.get("status") == "unchanged" and not rec.get("cases"):
            rec = {**rec, "status": NOTHING_CHECKED, "achievable": None}      # written before E8-20
        said = {"hours_limit": hours_limit(rec), "hours_why": hours_why(rec), "left_out": left_out(rec)}
        rec = {**rec, **{key: words for key, words in said.items() if words}}
    if isinstance(rec, dict) and isinstance(rec.get("ledger"), list):
        rec = {**rec, "ledger": [*rec["ledger"], *_limit_lines(run)]}
    again = "recommend them again"
    if not events.is_file() or events.stat().st_mtime > path.stat().st_mtime:
        return {"state": "stale", "recommendation": rec,
                "reason": f"The campus run changed since these settings were recommended; {again}"}
    if campus_island_verdict.older_plan(run):
        return {"state": "stale", "recommendation": rec,
                "reason": f"These settings are out of date: {campus_island_verdict.OLDER_PLAN}. Run the campus study, then "
                          f"{again}"}
    if ce._stale(project, ce.campus_dir(project)):
        return {"state": "stale", "recommendation": rec,
                "reason": "The campus file, the island settings, the network or the library changed since the campus run "
                          f"these settings come from; run the campus study, then {again}"}
    return {"state": "ready", "reason": "", "recommendation": rec}


#: The status of a search that had no event to run (E8-20).
NOTHING_CHECKED = "nothing_checked"


#: What fails outside the search, by its ``failing_left_out`` event.
_LEFT_OUT_WORDS = {"E4": "The start from a dead bus (E4) fails", "E6": "Planned islanding (E6) fails",
                   "bridge": "A UPS or battery does not last until the gensets have taken over",
                   "island": "The running units cannot form an island"}
LEFT_OUT_UNKNOWN = ("This result is from an earlier version and does not say whether events outside the search fail. "
                    "Recommend again to see them.")


def left_out(rec: dict) -> str:
    """The failing and the not judged events that the search does not cover,
    and what to do, as sentences; that they are not known, for a recommendation written before
    E8-20; "" when none fails."""
    from services.campus_island_verdict import NEXT_STEP

    found = rec.get("failing_left_out")
    if not isinstance(found, list):
        return LEFT_OUT_UNKNOWN
    if not found:
        return ""
    said = []
    for r in found:
        (period, hour), n, of = r["first"], r["hours"], r["of"]
        why = "" if r["event"] == "island" else f" ({r['why']})"
        what = _LEFT_OUT_WORDS[r["event"]]
        if not r.get("judged", True):
            what = f"{what.removesuffix(' fails')} is not judged"
        said.append(f"{what} in {n} of {of} hour{'' if of == 1 else 's'}, "
                    f"first at hour {hour} of {period}{why}.")
    return " ".join([*said, f"This search does not cover {'it' if len(said) == 1 else 'them'}.", NEXT_STEP])


def hours_limit(rec: dict) -> str:
    """Where a passing ``rec`` holds when the campus run could not check every
    hour, as words that follow "pass with margin"; "" when it covers them all,
    or when it is no pass. ``hours_why`` says why not."""
    if rec.get("status") not in ("recommended", "unchanged"):
        return ""
    checked, total = rec.get("hours_checked"), rec.get("hours_total")
    if type(checked) is not int or type(total) is not int or not 0 <= checked <= total or not total:
        return "at the hours that could be checked; how many that is was not recorded, so recommend them again"
    return "" if checked == total else f"at the {checked} of {total} hours that could be checked"


def hours_why(rec: dict) -> str:
    """Why the hours that ``hours_limit`` leaves out were not checked, as
    sentences; also for a search with nothing to check at any hour."""
    from services.campus_island_verdict import not_checked_words

    if rec.get("status") == NOTHING_CHECKED:
        return not_checked_words(rec["not_checked"]) if rec.get("not_checked") else ""
    return not_checked_words(rec.get("not_checked")) if hours_limit(rec) else ""


def _finite(value):
    """``value`` with each non-finite float as None: a recommendation written
    before gridspine wrote strict JSON can hold ``Infinity`` (a collapse),
    which the route's JSON response refuses."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_finite(v) for v in value]
    return value


_LIMIT_WORDS = {"rocof_hz_per_s": ("RoCoF", "Hz/s"), "f_min_hz": ("f min", "Hz"),
                "f_max_hz": ("f max", "Hz"), "qss_band_hz": ("quasi-steady band", "Hz")}


def _number(v):
    """``v`` when it is a finite number (not a bool), else None."""
    return v if finite(v) is not None else None


def _limit_lines(run: Path) -> list[str]:
    """The frequency limits the search judged against, from the run's campus
    file, as ledger lines (a relaxed demo limit is then shown beside the
    recommendation it allowed); none when the file cannot be read, and a
    field that is not a number is left out (the panel never fails on it)."""
    import yaml

    try:
        island = (ce.load_yaml((run / ce.cs.CAMPUS_YAML).read_bytes()) or {})["campus"]["island"]
        limits, window = island["frequency_limits"], island.get("rocof_window_ms")
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
        return []
    if not isinstance(limits, dict):
        return []
    ms = _number(window.get("value")) if isinstance(window, dict) else None
    out = []
    for name in sorted(limits, key=str):
        lim = limits[name]
        if not isinstance(lim, dict):
            continue
        parts = []
        for field, (word, unit) in _LIMIT_WORDS.items():
            v = lim.get(field)
            x = _number(v.get("value")) if isinstance(v, dict) else None
            if x is None:
                continue
            over = f" over {ms:g} ms" if field == "rocof_hz_per_s" and ms is not None else ""
            parts.append(f"{word} {x:g} {unit}{over} ({v.get('source', 'assumed')})")
        if parts:
            out.append(f"judged against the {str(name).replace('_', ' ')} limits: " + ", ".join(parts))
    return out


def enqueue_settings(project, user=None, *, allow_i_max: bool = False) -> dict:
    """Queue the recommendation for ``project`` and answer the queue job's
    public view. Refused in the request (422) when the last campus run has no
    frequency check to read; a 409 while the project has a queued or running
    job of any kind (the queue's one-active-job rule)."""
    from services import project_registry
    from services import solve_queue as sq

    from services import campus_island_cuts as cic

    ce.require_capacity_expansion(project)
    if cic._running(cic._JOBS.get(cic._job_key(project))):
        # its trials rerun the campus study outside the queue, replacing the
        # frequency check this would read
        raise HTTPException(status_code=409, detail="the frequency cuts are being applied to this "
                                                    "project; wait for them or cancel them")
    if not (_run_dir(project) / ce.cs.FREQ_EVENTS_CSV).is_file():
        raise HTTPException(status_code=422, detail="the last campus run has no frequency check; run "
                                                    "the campus study with island requirements first")
    if campus_island_verdict.older_plan(_run_dir(project)):
        raise HTTPException(status_code=422, detail=f"The last campus run is out of date: {campus_island_verdict.OLDER_PLAN}. "
                                                    "Run the campus study again first")
    job, created = sq.solve_queue.enqueue_unique(
        project.name, project_key=project_registry.registry_key(project),
        storage_dir=str(project_registry.ensure_project_dir(project)),
        solver_config_json=json.dumps({"action": ACTION, "allow_i_max": bool(allow_i_max)}),
        enqueued_by_user_id=getattr(user, "id", None), kind=sq.KIND_CAMPUS)
    if not created:
        raise HTTPException(status_code=409, detail=f"project '{project.name}' already has a {job.kind} job "
                                                    f"{job.status}; wait for it or abort it")
    return sq.solve_queue.get_job(job.id) or job.to_public(None)


def run_queued(project, settings: dict, *, progress, should_stop, hour_progress=None) -> None:
    """The ``campus`` job's body for ``ACTION``: the recommender on the run."""
    try:
        from gridspine.static.gfm_tuning import SearchStopped
    except ImportError:            # without gridspine the recommender refuses first (503)
        SearchStopped = ()

    if should_stop():
        raise ce.CampusRunAborted(f"aborted before {STAGE}")
    progress(STAGE, 0, 1)
    try:
        recommend(_run_dir(project), allow_i_max=bool(settings.get("allow_i_max")), max_sims=MAX_SIMS,
                  should_stop=should_stop, progress=hour_progress)
    except SearchStopped as exc:
        raise ce.CampusRunAborted(f"aborted during {STAGE}") from exc
    progress(STAGE, 1, 1)


#: The fields a recommendation writes; ``H_equivalent_s`` is derived, never written.
WRITTEN = ("droop_pct", "tau_f_s", "H_v_s", "i_max_pu")
_REFUSE = {
    "not_achievable": "no setting within the bounds passes: capacity is needed (I7), so there is "
                      "nothing to apply",
    "unchanged": "the current settings already pass with margin: nothing to apply",
    "incomplete": "the recommendation is incomplete (the search hit its simulation cap); recommend "
                  "again",
    NOTHING_CHECKED: "nothing was checked: this run has no event these settings can change, so there is "
                     "nothing to apply",
}


def _same(a, b) -> bool:
    import math

    return a is not None and b is not None and math.isclose(float(a), float(b), rel_tol=1e-9,
                                                             abs_tol=1e-12)


#: The applied record (owner decision 2026-10-15: no hub marker, the record
#: says it). Beside the campus file, not in the run directory, so a campus run
#: (which removes the run's recommendation) keeps it; cleared when a hub solve
#: of the project, started after the apply, completes (``_hub_solved_since``).
APPLIED_FILE = "gfm_applied.json"


def _applied_path(project) -> Path:
    return ce.campus_dir(project) / APPLIED_FILE


def _epoch(value) -> float | None:
    """An epoch float from a queue record (already one) or a persisted row's
    datetime. SQLite reads ``DateTime(timezone=True)`` back NAIVE and a naive
    ``.timestamp()`` assumes local time, so a naive value is UTC (as
    ``solve_queue._row_epoch``; None stays None: not started)."""
    if value is None:
        return None
    if not hasattr(value, "timestamp"):
        return float(value)
    if value.tzinfo is None:
        from datetime import timezone

        value = value.replace(tzinfo=timezone.utc)
    return value.timestamp()


def _hub_solved_since(project, at: float) -> bool:
    """A ``solve`` job of the project (the Solve button and the solve queue
    are one path) that started after ``at`` and completed: the resident
    queue's records, then the persisted ones, so a restart keeps the answer.
    Neither a save (Ctrl+S, autosave, the pre-run save, a restore) nor an
    identical network counts: only the solve does."""
    from services import project_registry
    from services import solve_queue as sq

    key = project_registry.registry_key(project)
    rows = list(sq.solve_queue.list_jobs())
    try:
        from services import solve_job_store

        rows += solve_job_store.load_by_status(("completed",),
                                               project_key_prefix=key.partition(":")[0] + ":")
    except Exception:                       # noqa: BLE001 - no store (tests, a broken DB): resident only
        pass
    for job in rows:
        started = _epoch(job.get("started_at"))
        if (job.get("project_key") == key and (job.get("kind") or sq.KIND_SOLVE) == sq.KIND_SOLVE
                and job.get("status") == "completed" and started is not None and started > at):
            return True
    return False


def applied_record(project) -> dict | None:
    """The last apply's record until a hub solve started after it completes
    (``_hub_solved_since``); None then, and the record goes."""
    path = _applied_path(project)
    if not path.is_file():
        return None
    try:
        rec = _finite(json.loads(path.read_text()))
    except (OSError, ValueError):
        return None
    if _hub_solved_since(project, float(rec.get("at") or 0.0)):
        path.unlink(missing_ok=True)
        return None
    return rec


def _island_rows_on(project) -> bool:
    """Whether the hub solve reads the island sidecar (``island_constraints``
    in the project's solver config)."""
    from services import project_registry

    cfg = project_registry.project_dir(project) / "solver_config.json"
    try:
        return bool(json.loads(cfg.read_text()).get("island_constraints")) if cfg.is_file() else False
    except (OSError, ValueError):
        return False


def _project_busy(project) -> str | None:
    """Why an apply cannot run now: the I7 cuts loop rewrites the campus file,
    and a queued or running job of the project (a campus run, a GFM search, a
    hub solve) reads or rewrites what an apply writes."""
    from services import campus_island_cuts as cic
    from services import project_registry
    from services import solve_queue as sq

    if cic._running(cic._JOBS.get(cic._job_key(project))):
        return "the frequency cuts are being applied to this project"
    key = project_registry.registry_key(project)
    for job in sq.solve_queue.list_jobs():
        if (job.get("project_key") == key and job.get("status") in ("queued", "running")
                and not sq.has_own_lane(job.get("kind"))):
            return f"the project has a {job.get('kind')} job {job.get('status')}"
    return None


def _plan_apply(project) -> dict:
    """Everything ``apply_settings`` decides before it writes, with nothing written: the
    recommendation, the files' paths, and the new texts, validated. The edit card shows
    these changes; the apply writes these texts. A refusal is the apply's own."""
    import yaml

    from services.adequacy.island_config import validate

    state = get_settings(project)
    if state["state"] == "stale":  # a recommendation exists; say why it no longer holds (ticket 28)
        raise HTTPException(status_code=409, detail=state["reason"])
    if state["state"] != "ready":
        raise HTTPException(status_code=409, detail="no recommendation for the last campus run; "
                                                    "recommend GFM settings again")
    rec = state["recommendation"]
    rec_path = _run_dir(project) / ce.cs.GFM_SETTINGS_JSON
    if state.get("applied") and state["applied"].get("recommendation_mtime") == rec_path.stat().st_mtime:
        raise HTTPException(status_code=409, detail="these settings are already applied; re-solve the hub, "
                                                    "run the campus study and recommend again")
    status = rec.get("status")
    if status == "unchanged" and rec.get("hours_limit"):
        raise HTTPException(status_code=422, detail=f"the current settings pass with margin {rec['hours_limit']}: "
                                                    f"nothing to apply. {rec['hours_why']}")
    if status != "recommended":
        raise HTTPException(status_code=422, detail=_REFUSE.get(status, f"status {status!r}: nothing to apply"))
    campus_path = ce.campus_dir(project) / ce.CAMPUS_FILE
    sidecar_path, study_path = ce._island_paths(project)
    old_sidecar = sidecar_path.read_text() if sidecar_path.is_file() else None
    spec = ce.load_yaml(campus_path.read_bytes())
    units = spec["campus"]["units"]
    config = json.loads(old_sidecar) if old_sidecar is not None else None
    if config is None:
        raise HTTPException(status_code=422, detail="the project has no island sidecar to write into")
    changes = []
    # A DC 14 layout splits one element over several units, all with its one sidecar
    # entry: a setting is written to every split unit, and they must agree on it.
    try:
        split = ce.cs.units_by_pypsa_name(units)
    except ce.ContractError as exc:
        raise ce._unprocessable(exc)
    planned = {}
    for uid, s in sorted((rec.get("settings") or {}).items()):
        unit = units.get(uid)
        name = (unit or {}).get("pypsa_name")
        side = config["units"].get(name)
        targets = [x for x, _ in split[name]] if name in split else [uid]
        blocks = {t: (units.get(t) or {}).get("island") for t in targets}
        if blocks.get(uid) is None or side is None:
            raise HTTPException(status_code=422, detail=f"unit {uid!r} has no island block in the campus "
                                                        "file and the sidecar; draft the campus again")
        model = s.get("model")
        for t, block in blocks.items():
            if block is None or block.get("control") != model or side.get("control") != model:
                raise HTTPException(status_code=422, detail=(
                    f"unit {t} is {side.get('control')} in the island data and "
                    f"{(block or {}).get('control')} in the campus file, but the settings were "
                    f"recommended for {model}; recommend again"))
        for field in WRITTEN:                # split units are one element: one value for each setting
            held = [(b.get(field) or {}).get("value") for b in blocks.values()]
            if any(not (v == held[0] or _same(v, held[0])) for v in held):
                raise HTTPException(status_code=422, detail=(
                    f"the units of {name} ({', '.join(sorted(blocks))}) hold different {field} in the campus "
                    "file; draft the campus again"))
        writes = {}
        for field in WRITTEN:
            if field == "i_max_pu" and not rec.get("allow_i_max"):
                continue                     # i_max is hardware: written only when the search could raise it
            new, old = s["recommended"].get(field), s["current"].get(field)
            if new is None or _same(new, old):
                continue
            if field not in side or any(field not in b for b in blocks.values()):
                raise HTTPException(status_code=422, detail=(
                    f"unit {uid!r} has no {field} in the island data or the campus file; the droop and "
                    "inertia were verified together, so neither is written; recommend again"))
            writes[field] = (old, float(new))
        if name in planned:
            if planned[name][2] != writes:
                raise HTTPException(status_code=422, detail=(
                    f"the units of {name} share one island entry, but the settings recommended "
                    "for them differ; recommend again"))
            continue                         # one write covers every unit of the element
        planned[name] = (side, blocks, writes)
    for name, (side, blocks, writes) in planned.items():   # every check made: now write
        for field, (old, new) in writes.items():
            tagged = {"value": new, "source": "assumed"}
            side[field] = dict(tagged)
            for t, block in blocks.items():
                block[field] = dict(tagged)
                changes.append({"unit": t, "pypsa_name": name, "field": field, "from": old, "to": new})
    if not changes:
        raise HTTPException(status_code=422, detail="the recommendation changes no setting the files carry")
    campus_text = yaml.safe_dump(spec, sort_keys=False)
    sidecar_text = json.dumps(config, indent=2)
    for text, cap, what in ((sidecar_text, ce.MAX_ISLAND_BYTES, "island config"),
                            (campus_text, ce.MAX_CAMPUS_BYTES, "campus file")):
        if len(text.encode()) > cap:
            raise HTTPException(status_code=422, detail=f"the {what} would be larger than {cap} bytes")
    try:
        validate(config)
        ce.cs.check_campus(spec)
    except ce.ContractError as exc:
        raise ce._unprocessable(exc)
    return {"rec": rec, "rec_path": rec_path, "campus_path": campus_path, "sidecar_path": sidecar_path,
            "study_path": study_path, "old_sidecar": old_sidecar, "changes": changes,
            "campus_text": campus_text, "sidecar_text": sidecar_text}


def apply_settings(project) -> dict:
    """Write a ``recommended`` result that is still the run's into the island
    sidecar and the campus file (see the module docstring). Returns
    ``{changes, hub_resolve_needed}``, each change ``{unit, pypsa_name, field,
    from, to}``, ``from`` being the recommendation's ``current`` (what the
    search started from, which the ready state guarantees the files still
    hold). Refused, with nothing written:

    - 409 while a job of the project runs or is queued, or the cuts loop runs;
      when there is no recommendation for this run, it is stale, or it was
      already applied;
    - 422 for a result other than ``recommended``, a unit either file lacks, a
      unit whose control in either file is not the recommendation's model, a
      recommended field either file lacks, a value the schema refuses, or a
      file over its size cap.

    Both texts are built, size-checked and validated first; the sidecar is
    written atomically, then the campus file (temp and rename), and the old
    sidecar is put back if that fails; the island study made with the old
    inputs goes only after both are written. The campus file is re-dumped as
    YAML, so its comments go (as the cuts loop's refresh does).

    The busy check shares no lock with ``enqueue_settings`` or the queue: a
    job enqueued in the milliseconds between the check and the writes can
    still start. Both writes are atomic renames, so such a job reads either
    file whole, old or new; accepted.

    The record (``APPLIED_FILE``) says the hub must be re-solved only when its
    solve reads the island rows (``island_constraints``); an apply before an
    earlier one was re-solved merges its changes in."""
    busy = _project_busy(project)
    if busy:
        raise HTTPException(status_code=409, detail=f"{busy}; wait for it before applying GFM settings")
    with ce.campus_file_lock(project):       # an edit saved meanwhile is not written over
        plan = _plan_apply(project)
        write_island_files(plan["sidecar_path"], plan["campus_path"], plan["study_path"], plan["old_sidecar"],
                           plan["sidecar_text"], plan["campus_text"])
    record = record_applied(project, plan["changes"], from_basis="the recommendation's current value",
                            recommendation_mtime=plan["rec_path"].stat().st_mtime)
    return {"changes": plan["changes"], "hub_resolve_needed": record["hub_resolve_needed"]}


def write_island_files(sidecar_path: Path, campus_path: Path, study_path: Path, old_sidecar: str | None,
                       sidecar_text: str, campus_text: str) -> None:
    """Both files or neither: the sidecar is written atomically, then the campus file (temp and
    rename), and the old sidecar is put back if that fails; the island study made with the old
    inputs goes only after both are written. Shared by every apply into the island data
    (``apply_settings``, ``services.control_strategy.apply``)."""
    from services.atomic_io import atomic_write_text

    atomic_write_text(sidecar_path, sidecar_text)
    try:
        atomic_write_text(campus_path, campus_text)
    except BaseException:
        try:
            if old_sidecar is None:
                sidecar_path.unlink(missing_ok=True)
            else:
                atomic_write_text(sidecar_path, old_sidecar)  # both or neither
        except Exception:                                     # noqa: BLE001 - the original error wins
            logger.exception("GFM apply: the campus file write failed and the island sidecar could "
                             "not be restored; the two files may disagree")
        raise
    study_path.unlink(missing_ok=True)                        # made with the old inputs
    campus_island_sync.follow_apply(campus_path.parent / campus_island_sync.SYNC_FILE, old_sidecar, sidecar_text)


def record_applied(project, changes: list, *, ledger=(), **fields) -> dict:
    """Write the applied record (``APPLIED_FILE``) and return it: the hub must be re-solved only
    when its solve reads the island rows (``island_constraints``); an apply before an earlier one
    was re-solved merges its changes in (``_merge_changes``) and keeps every ledger line of both,
    in order. ``fields`` are the apply's own keys (``from_basis``, ``recommendation_mtime``)."""
    from services.atomic_io import atomic_write_text

    island_rows = _island_rows_on(project)
    prior = applied_record(project)                           # an earlier apply not yet re-solved
    # the prior apply's own keys stay unless this apply gives them (an apply of another kind
    # keeps the GFM settings' recommendation_mtime, which its "already applied" check reads)
    kept = {k: v for k, v in (prior or {}).items()
            if k not in ("at", "changes", "hub_resolve_needed", "island_rows", "ledger")}
    record = {**kept, "at": time.time(), "changes": _merge_changes((prior or {}).get("changes"), changes),
              # with island constraints off the hub solve does not read these settings
              "hub_resolve_needed": island_rows, "island_rows": island_rows, **fields}
    lines = list(dict.fromkeys([*((prior or {}).get("ledger") or []), *ledger]))
    if lines:
        record["ledger"] = lines
    atomic_write_text(_applied_path(project), json.dumps(record, indent=2))
    return record


def _merge_changes(prior: list | None, new: list) -> list:
    """One change per unit and field across applies not yet re-solved: the
    first ``from``, the latest ``to``."""
    by = {(c["unit"], c["field"]): dict(c) for c in prior or []}
    for c in new:
        k = (c["unit"], c["field"])
        by[k] = {**c, "from": by[k]["from"]} if k in by else dict(c)
    return [by[k] for k in sorted(by)]


# ── the edit card (LC-04): one card for the panel and the copilot ────────────

_FIELD_WORDS = {"droop_pct": ("Droop", "%"), "tau_f_s": ("Frequency filter time τ_f", "s"),
                "H_v_s": ("Virtual inertia H_v", "s"), "i_max_pu": ("Current limit i_max", "pu")}


def _round_for_reading(value):
    """``0.526130756579`` as ``0.526``: three significant figures, for the card; the stored value is unchanged."""
    return float(f"{value:.3g}") if isinstance(value, (int, float)) and not isinstance(value, bool) else value


def _card_refusal(exc: HTTPException) -> HTTPException:
    """The apply's own refusal as the card's: a stale or missing recommendation (409) is
    ``edit_preview_stale``, nothing to change ``nothing_to_change``, any other 422 ``invalid_edit_value``.
    A refusal that already names its kind (a ``{"error_kind", "message"}`` detail) keeps it."""
    if isinstance(exc.detail, dict) and "error_kind" in exc.detail:
        return HTTPException(exc.status_code, {"error_kind": exc.detail["error_kind"],
                                               "message": str(exc.detail.get("message", ""))})
    text = str(exc.detail)
    if exc.status_code == 409:
        kind = "edit_preview_stale"
    elif "nothing to apply" in text or "changes no setting" in text or text in _REFUSE.values():
        kind = "nothing_to_change"
    else:
        kind = "invalid_edit_value"
    return HTTPException(exc.status_code, {"error_kind": kind, "message": text})


def card_rows(project) -> list[dict]:
    """The edit card's rows for applying the recommendation: one typed row per setting it
    changes (current → recommended, per unit), then the consequences as notes. The recommendation's
    time is in the first note, so a newer recommendation is a different card (the digest binds it).
    Writes nothing; refuses as ``apply_settings`` would, except for a busy project, which the apply
    itself checks."""
    try:
        plan = _plan_apply(project)
    except HTTPException as exc:
        raise _card_refusal(exc) from exc
    rows = []
    for c in plan["changes"]:
        label, unit = _FIELD_WORDS[c["field"]]
        rows.append({"component_class": "Settings", "name": c["unit"], "field": c["field"], "label": label,
                     "says_name": f"{c['unit']} {label}", "old": c["from"], "new": c["to"], "unit": unit,
                     "role": "typed",
                     # the search's raw float, rounded for reading; the card shows this (same unit)
                     "display": {"old": _round_for_reading(c["from"]), "new": _round_for_reading(c["to"]),
                                 "unit": unit}})
    when = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(plan["rec_path"].stat().st_mtime))
    notes = [f"From the grid-forming recommendation made {when}: heuristic screening, not a certificate; "
             "the values are written tagged assumed to the island data and the campus file.",
             "The island study made with the current settings is discarded."]
    notes.append("The hub must be re-solved: these settings change its island rows." if _island_rows_on(project)
                 else "Island constraints are off, so the hub solve does not read these settings.")
    if plan["rec"].get("hours_limit"):
        notes.append(f"These settings pass {plan['rec']['hours_limit']}. {plan['rec']['hours_why']}")
    rows += [{"component_class": "Settings", "name": "Island study", "field": f"note_{i}", "label": "Note",
              "old": None, "new": None, "unit": "", "role": "note", "note": text}
             for i, text in enumerate(notes)]
    return rows


def card_readback(project, rows: list[dict]) -> list:
    """Each row's value as the files now hold it: the island sidecar's, only when the campus file
    holds the same (the two are written together); None for a note or a disagreement."""
    import yaml

    try:
        units = ce.load_yaml((ce.campus_dir(project) / ce.CAMPUS_FILE).read_bytes())["campus"]["units"]
        sidecar = json.loads(ce._island_paths(project)[0].read_text())["units"]
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
        return [None] * len(rows)
    out = []
    for row in rows:
        if row["role"] != "typed":
            out.append(None)
            continue
        unit = units.get(row["name"]) or {}
        side = sidecar.get(unit.get("pypsa_name")) or {}
        value = (side.get(row["field"]) or {}).get("value")
        same = (value is not None and
                _same(value, ((unit.get("island") or {}).get(row["field"]) or {}).get("value")))
        out.append(value if same else None)
    return out
