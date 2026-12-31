"""
The frequency cuts of a hub project (campus island plan I7; owner Q6:
manual, with a preview).

The campus Run proposes the cuts: gridspine's ``cuts_campus`` turns each
I6 failure, at any hour, into the 0⁺ quantity that passes
(``campus_freq_cuts.csv``, ``CUT_COLUMNS``): inertia M (MW·s), headroom
either way (MW) or the droop gain ΣK (MW/Hz). Here they are:

- previewed (``get_cuts``): each one the hub LP can take, a ``seamless``
  feasible cut, with its primal estimate (``solver.island.cut_estimates``);
  the others with the reason they have no row;
- applied (``apply_loop``, owner QA: one click runs the loop): the proposed
  cuts are written to the project's ``island_cuts.json`` (owner QB), which
  the solve reads with the sidecar; the hub is re-solved and the campus
  study rerun, which proposes the next cuts; until nothing fails, nothing
  more can be cut, or ``MAX_TRIALS``. What fails is read from the rerun's
  own checks (``campus_island_verdict``), never from the cuts: some
  failures have none. Every trial is kept, as C11's loop;
- taken back (``remove_cut``, ``clear_cuts``).

The cuts are heuristic where gridspine says so, and the estimate is primal:
neither is a certificate. What never gets a cut is in ``LIMIT``.
"""
from __future__ import annotations

import functools
import json
import math

import pandas as pd
from fastapi import HTTPException

from services import project_registry, project_write_gate
from services.request_text import sendable
from services.solver import cut_origin
from services.solver.island import (
    CUTS_FILE,
    IslandRefusal,
    aside_mark,
    campus_f_hz,
    cut_estimates,
    read_cuts_file,
)

#: gridspine's frozen contract (``frequency.CUT_COLUMNS``,
#: ``campus_study.FREQ_CUTS_CSV``).
CUT_COLUMNS = ("period", "hour", "scenario", "event", "kind", "required", "current", "delta", "unit",
               "binding", "derivation", "heuristic", "feasible", "note", "outcome")
FREQ_CUTS_CSV = "campus_freq_cuts.csv"
FREQ_CUTS_SUMMARY_JSON = "campus_freq_cuts_summary.json"
MAX_TRIALS = 3
LIMIT = ("There are no cuts for a lack of stored energy, a UPS that runs empty, a start from a dead bus or planned "
         "islanding: a cut is made only for the moment the grid opens, a load step, a unit trip or a loss of PV.")
#: What identifies an applied cut: one per hour, scenario and kind.
_KEY = ("period", "hour", "scenario", "kind")


def _key(cut) -> tuple:
    return (int(cut["period"]), int(cut["hour"]), cut["scenario"], cut["kind"])


def _cuts_path(project):
    return project_registry.project_dir(project) / CUTS_FILE


def _state(project) -> dict:
    try:
        data = read_cuts_file(_cuts_path(project).parent)
    except IslandRefusal as exc:
        raise HTTPException(422, {"error_kind": "island_cuts_unreadable", "message": str(exc)}) from None
    trials = data.get("trials")
    found = {cut_origin.FOUND_FOR: data[cut_origin.FOUND_FOR]} if data.get(cut_origin.FOUND_FOR) else {}
    return {"cuts": data.get("cuts") or [], "trials": sendable(trials) if isinstance(trials, list) else [], **found}


def _origin(project) -> dict | None:
    """Which site the applied cuts were found for (``cut_origin.of_project``); None without cuts."""
    return cut_origin.of_project(project_registry.project_dir(project), lambda: _inputs(project))


def _inputs(project) -> dict:
    """The saved project's current inputs, edited since its last solve or not (``cut_origin.inputs_of``)."""
    from services.workflow_tools import _load_context

    return cut_origin.inputs_of(_load_context(project))


def _found_for(project) -> dict:
    return cut_origin.found_for(project_registry.project_dir(project), _inputs(project))


def _of_another_site(origin) -> bool:
    """Whether a search has to start without the applied cuts: they are not known to be found for this site."""
    return origin is not None and origin["state"] != cut_origin.THIS_SITE


def _write(project, state) -> None:
    from services.atomic_io import atomic_write_text

    atomic_write_text(_cuts_path(project), json.dumps(state, indent=2))


def _closed(project) -> str | None:
    """Why the campus gets no cuts at all: its file has switches, which the island checks do not support."""
    from services import campus_electrical_service as ce

    closed = ce.closed_now(ce.campus_dir(project) / "run")
    return closed["error"] if closed else None


def _refuse_closed(project) -> None:
    if closed := _closed(project):
        raise HTTPException(status_code=422, detail=closed)


def _proposed_rows(project) -> list[dict]:
    """The last campus run's proposed cuts, each with whether the hub LP can
    take it (``applicable``) and, where not, why. None for a campus with
    switches: a file of cuts is then of a run from before them."""
    from services.campus_electrical_service import campus_dir

    path = campus_dir(project) / "run" / FREQ_CUTS_CSV
    if not path.is_file() or _closed(project):
        return []
    df = pd.read_csv(path)
    if list(df.columns) == [c for c in CUT_COLUMNS if c != "outcome"]:
        df["outcome"] = None                                # a run from before the column
    if list(df.columns) != list(CUT_COLUMNS):
        raise HTTPException(status_code=422, detail=f"{FREQ_CUTS_CSV} does not have the cut "
                                                    f"contract's columns {', '.join(CUT_COLUMNS)}")
    rows = []
    for rec in df.astype(object).where(pd.notna(df), None).to_dict("records"):
        feasible = str(rec["feasible"]).lower() in ("true", "1")
        required = float(rec["required"]) if rec["required"] is not None else math.inf
        rec.update(period=int(rec["period"]), hour=int(rec["hour"]), required=required,
                   current=float(rec["current"]) if rec["current"] is not None else None,
                   feasible=feasible)
        if not feasible or not math.isfinite(required):
            rec.update(applicable=False, reason=rec.get("note") or "no addition fixes this event")
        elif rec["scenario"] != "seamless":
            rec.update(applicable=False, reason=f"{rec['scenario']}: only seamless cuts have rows "
                                                "(the 0⁺ rows I2b builds)")
        else:
            rec.update(applicable=True, reason="")
        rows.append(rec)
    return rows


def _applied(rec) -> dict:
    return {"period": rec["period"], "hour": rec["hour"], "scenario": rec["scenario"],
            "kind": rec["kind"], "required": float(rec["required"])}


def _new_cuts(proposed, applied) -> list[dict]:
    """The applicable proposed cuts no applied cut already meets, the
    tightest per hour, scenario and kind."""
    have = {_key(c): c["required"] for c in applied}
    out: dict = {}
    for rec in proposed:
        if not rec["applicable"]:
            continue
        cut = _applied(rec)
        k = _key(cut)
        if have.get(k, -math.inf) >= cut["required"]:
            continue
        if k not in out or cut["required"] > out[k]["required"]:
            out[k] = cut
    return list(out.values())


def _merge(applied, new) -> list[dict]:
    by = {_key(c): c for c in applied}
    for cut in new:
        by[_key(cut)] = cut
    return [by[k] for k in sorted(by)]


def hours_note(project) -> str:
    """The hours at which a cut may be missing, and why, as sentences; "" when
    every event was judged at every hour, or when no campus run gave cuts."""
    from services.campus_electrical_service import campus_dir
    from services.campus_island_verdict import not_checked_words

    run = campus_dir(project) / "run"
    if not (run / FREQ_CUTS_CSV).is_file():
        return ""
    try:
        said = json.loads((run / FREQ_CUTS_SUMMARY_JSON).read_text())
        complete, total = said["hours_complete"], said["hours_total"]
        if type(complete) is not int or type(total) is not int or not 0 <= complete <= total or not total:
            raise ValueError(complete, total)
    except (OSError, ValueError, KeyError, TypeError):
        return ("At how many hours every event was judged is not recorded, so more cuts may be needed. "
                "Run the campus study again.")
    if complete == total:
        return ""
    what = ("At no hour was every event judged, so whether the cuts are enough is not known." if not complete else
            f"Every event was judged at {complete} of {total} hours, so more cuts may be needed.")
    return f"{what} {not_checked_words(said.get('not_checked'), 'not fully checked')}"


def get_cuts(project) -> dict:
    """``{limit, max_trials, proposed, hours_note, applied, trials}`` (see the module), and ``not_calculated``: why
    there are no proposed cuts for a campus with switches, else None."""
    from services import campus_electrical_service as ce
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config

    proposed = _proposed_rows(project)
    applicable = [r for r in proposed if r["applicable"]]
    estimates = {}
    if applicable:
        island = load_island_config(project_registry.project_dir(project) / SIDECAR_NAME)
        if island is not None:
            try:
                island["f_hz"] = campus_f_hz(project_registry.project_dir(project))
            except IslandRefusal as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            with ce._netcdf_lock():
                n = ce.cs.load_solved_network(ce._network(project))
            for rec, est in zip(applicable, cut_estimates(n, island, applicable, ce._solver_config(project))):
                estimates[id(rec)] = est
    for rec in proposed:
        est = estimates.get(id(rec))
        rec.update(candidate=est["candidate"] if est else None,
                   added_mw=est["added_mw"] if est else None,
                   estimate=est["estimate"] if est else None,
                   label=est["label"] if est else "",
                   estimate_note=est["estimate_note"] if est else "")
    state = _state(project)
    for trial in state["trials"]:
        # the file can come with an imported project: an entry that is no object is served as it is
        if isinstance(trial, dict) and "judged" not in trial and trial.get("verdict") == OLD_PASS:
            trial["verdict"] = NO_CUT      # it read the cuts alone, never what fails without one
    origin, closed = _origin(project), _closed(project)
    if origin is not None:
        origin["note"] = cut_origin.in_force_sentence(origin, can_search=closed is None)
    out = {"limit": LIMIT, "max_trials": MAX_TRIALS, "proposed": proposed, "hours_note": hours_note(project),
           "applied": state["cuts"], "trials": state["trials"], "origin": origin,
           "new_search": closed is None and _of_another_site(origin), "not_calculated": closed}
    from services.campus_island_report import _finite

    return _finite(json.loads(json.dumps(out, default=ce._jsonable)))


#: The verdict an older trial (without ``judged``) stored when no cut was
#: proposed, and how it reads now.
OLD_PASS = "pass"
NO_CUT = "no cut proposed. Whether everything passes was not checked."


def _judge(project, proposed, new):
    """What the last campus run's own tables say (``campus_island_verdict``)."""
    from services import campus_island_verdict
    from services.campus_electrical_service import campus_dir

    return campus_island_verdict.judge(campus_dir(project) / "run", proposed, new)


def _cuts_to_apply(project, applied) -> list[dict]:
    """The new cuts of the last campus run; refused with none (422), naming
    what fails all the same."""
    from services import campus_island_verdict
    from services.campus_electrical_service import campus_dir

    if campus_island_verdict.old_rule(campus_dir(project) / "run"):
        raise HTTPException(status_code=422, detail={
            "error_kind": "campus_cuts_out_of_date",
            "message": f"The proposed cuts are out of date: {campus_island_verdict.OLD_RULE}. Run the campus study "
                       "again."})
    if campus_island_verdict.older_plan(campus_dir(project) / "run"):
        raise HTTPException(status_code=422, detail={
            "error_kind": "campus_cuts_out_of_date",
            "message": f"The proposed cuts are out of date: {campus_island_verdict.OLDER_PLAN}. Run the campus study "
                       "again."})
    proposed = _proposed_rows(project)
    new = _new_cuts(proposed, applied)
    if not new:
        raise HTTPException(status_code=422, detail=(
            "Nothing to apply: the last campus run proposes no new cut that the hub solve can take"
            + _judge(project, proposed, new).refusal))
    return new


def _refuse_an_older_plan(project) -> None:
    """The cuts of a campus run whose plan the app now solves otherwise: they fix hours the new plan may not fail in."""
    from services import campus_electrical_service as ce, saved_solve
    from services.provenance_graph.runs import RULES_CHANGED

    try:
        ce.checked_solve(project, ce._network(project))
    except HTTPException as exc:
        if exc.status_code == 409 and RULES_CHANGED in saved_solve.sentence(exc):
            raise saved_solve.out_of_date(
                project.name, RULES_CHANGED, "Solve the project again and save it, run the campus study again, then "
                                             "apply its cuts.") from exc


def _idle_growth(project, cuts, proposed, refreshed) -> dict:
    """The ``cuts`` of a trial that the solve met only by enlarging gensets
    whose new units do not run at the cut's hour (its tie open), so that the
    same hour and kind is proposed again: ``{cut key: [(unit, MW before, MW
    now)]}``. A hub row counts a genset at its whole rating, the frequency
    check off the grid only the units that run. Left out: an hour where any
    enlarged genset or battery does respond, since a further trial may help
    there."""
    from services import campus_electrical_service as ce

    before = {r["unit"]: 0.0 for r in refreshed if r.get("added")}
    before |= {r["unit"]: float(r["from"] or 0.0) for r in refreshed if r.get("field") == "p_mw"}
    again = sorted({_key(c) for c in cuts} & {_key(c) for c in proposed if c["applicable"]})
    if not before or not again:
        return {}
    at = ce.cs.responding_mw(ce.campus_dir(project) / "run", {key[:2] for key in again})
    out = {}
    for key in again:
        grown = {u: (was, *at[key[:2]][u]) for u, was in before.items() if u in at.get(key[:2], ())}
        grown = {u: g for u, g in grown.items() if g[2] > g[0] + 1e-9}
        if grown and all(responds <= was + 1e-9 for was, responds, _ in grown.values()):
            out[key] = [(u, was, now) for u, (was, _, now) in sorted(grown.items())]
    return out


#: The ratings a trial refreshes from the re-solved hub (owner, 2026-10-14):
#: the size of each unit. Every other field, and every other part of the
#: campus file, is the user's and stays.
RATING_FIELDS = ("p_mw", "s_mva", "e_mwh")        # p_mw first: s_mva is worked out from it


def _same_split(a: dict, b: dict) -> bool:
    """Two ``{unit id: share}`` splits of one element: the same units at the same shares."""
    return set(a) == set(b) and all(math.isclose(a[u], b[u], rel_tol=0.0, abs_tol=1e-9) for u in a)


def _split_words(split: dict) -> str:
    return ", ".join(f"{u} ({s:g})" for u, s in sorted(split.items()))


def _under_the_campus_file_lock(work):
    """`work(project)` under the campus file's lock, so an edit saved meanwhile is not written over."""

    @functools.wraps(work)
    def locked(project):
        from services import campus_electrical_service as ce

        with ce.campus_file_lock(project):
            return work(project)

    return locked


@_under_the_campus_file_lock
def refresh_ratings(project) -> list[dict]:
    """Bring the campus file's unit sizes up to the re-solved hub: re-draft
    in memory (with the project's DC 14 layout, as ``planned_draft`` does),
    copy each unit's ``RATING_FIELDS`` by ``pypsa_name``, and add the units
    the solve newly built. The MVA is the new MW over the rated power factor
    the campus file holds, so the two agree in that file also while the
    island settings state another one. An element split over several units is matched
    by campus id, so each split unit gets its own share-sized rating; a
    split the campus file and the layout draw differently is refused (422:
    draft the campus again). Saved (validated) only when something
    changed. Returns what changed: ``{unit, field, from, to}`` per rating,
    ``{unit, added: True}`` per new unit, ``{unit, added: False, reason}``
    for one that cannot be added. A unit of the file that this solve does not
    build is ``{unit, built: False, reason}``: the file keeps it, with what the
    user entered, and the study counts it out of service (``campus_hourly``)."""
    import yaml

    from services import campus_electrical_service as ce
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config

    path = ce.campus_dir(project) / ce.CAMPUS_FILE
    spec = ce.stored_campus(path)
    campus = spec["campus"]
    island = load_island_config(project_registry.project_dir(project) / SIDECAR_NAME)
    from services import dc_layout

    nc = ce._network(project)
    solve = ce.checked_solve(project, nc)
    with ce._netcdf_lock():
        try:
            layout = ce.project_layout(project)
        except dc_layout.DcLayoutError as exc:
            raise HTTPException(status_code=422, detail=f"refreshing the ratings: {exc}") from exc
        draft = ce.cs.draft_from_project(nc, island=island, layout=layout).spec["campus"]
    ce.state_load_kinds(project, draft["units"])
    ce._solve_unchanged(project, nc, solve)
    try:
        mine = {name: dict(ids) for name, ids in ce.cs.units_by_pypsa_name(campus["units"]).items()}
        drafted = {name: dict(ids) for name, ids in ce.cs.units_by_pypsa_name(draft["units"]).items()}
    except ce.ContractError as exc:
        raise HTTPException(status_code=422, detail=ce.clip(f"refreshing the ratings: {exc}")) from exc
    for name, ids in sorted(drafted.items()):
        if name in mine and len(ids) + len(mine[name]) > 2 and not _same_split(ids, mine[name]):
            raise HTTPException(status_code=422, detail=(
                f"refreshing the ratings: the campus file splits {name} as {_split_words(mine[name])}, "
                f"but the project's layout drafts {_split_words(ids)}; draft the campus again"))
    changed = []
    for uid, unit in draft["units"].items():
        name = unit.get("pypsa_name")
        if name is None:
            continue
        if name in mine:
            # one unit on both sides: by pypsa_name, as ever; split units: by campus id
            tid = next(iter(mine[name])) if len(mine[name]) == 1 else uid
            target = campus["units"][tid]
            for field in RATING_FIELDS:
                if field not in unit:
                    continue
                old, new = (target.get(field) or {}).get("value"), unit[field]["value"]
                if field == "s_mva":     # the MW just written over the power factor this file keeps
                    new = ce.cs.rated_mva(target)
                if old is None or not math.isclose(float(old), float(new), rel_tol=1e-9, abs_tol=1e-9):
                    # with its source: the new number is the solve's, not the old one's, and a derived MVA is never a
                    # datasheet value
                    target[field] = {**unit[field], "value": new}
                    changed.append({"unit": tid, "field": field, "from": old, "to": new})
        elif unit.get("bus") not in campus["buses"]:
            changed.append({"unit": uid, "added": False,
                            "reason": f"its bus {unit.get('bus')} is not in the campus file"})
        else:
            new_id = uid if uid not in campus["units"] else f"{uid}_{name}"
            campus["units"][new_id] = unit
            changed.append({"unit": new_id, "added": True})
    if changed:
        text = yaml.safe_dump(spec, sort_keys=False)
        ce.check_campus_text(text)
        before = _campus_digest(project)
        ce._write_campus(project, text)
        _restamp_campus(project, before)
    gone = [name for name in mine if name not in drafted]
    if gone:
        with ce._netcdf_lock():
            n = ce.cs.load_solved_network(ce._network(project))
        changed += [{"unit": uid, "built": False,
                     "reason": f"this solve does not build {name}, so the study counts it out of service"}
                    for name in gone if ce.cs.not_built(n, name) for uid in mine[name]]
    return changed


def _trial_files(project) -> list:
    """The files a trial changes that a refused trial puts back: the cuts
    file and the campus YAML (project-viewer-role 02)."""
    from services import campus_electrical_service as ce

    return [_cuts_path(project), ce.campus_dir(project) / ce.CAMPUS_FILE]


def _snapshot(paths) -> dict:
    return {p: (p.read_bytes() if p.is_file() else None) for p in paths}


def _restore(snapshot: dict) -> None:
    from services.atomic_io import atomic_write_bytes

    for path, data in snapshot.items():
        if data is None:
            path.unlink(missing_ok=True)
        elif not path.is_file() or path.read_bytes() != data:
            atomic_write_bytes(path, data)


CUTS_CHANGED = ("The frequency cuts were changed while the search ran, so it stopped. Those changes are kept. "
                "Search again if you still need new cuts.")
SITE_CHANGED = ("The project was changed while the search ran, so the next cuts would not fit the ones in force. Run the "
                "campus study, then search again.")


def _search_without(project, state, *, solve, rerun, may_write) -> dict:
    """The round a search starts with when the applied cuts are not known to be this site's: solve and run the campus
    without them. The file keeps them, marked as set aside (``island.aside_mark``), until that solve is saved, so a
    round that does not get there, whatever ends it, leaves them in force. Returns the round's entry of the history.
    Not one of the ``MAX_TRIALS``."""
    path = _cuts_path(project)
    before = path.read_bytes()
    trial = {"trial": len(state["trials"]) + 1, "added": [], "without_cuts": True, "objective": None, "refreshed": [],
             "verdict": UNFINISHED}
    may_write()
    _write(project, {**json.loads(before), "set_aside": aside_mark(path.parent)})
    own = path.read_bytes()
    try:
        may_write()
        trial["objective"] = solve(project)
    except BaseException:
        if path.is_file() and path.read_bytes() == own:     # else someone took a cut back meanwhile: theirs stays
            _restore({path: before})
        raise
    if not path.is_file() or path.read_bytes() != own:
        raise RuntimeError(CUTS_CHANGED)
    state.pop(cut_origin.FOUND_FOR, None)
    state["cuts"] = []
    state["trials"].append(trial)
    _write(project, state)              # the saved design was made without them
    try:
        may_write()
        trial["refreshed"] = rerun(project) or []
    except project_write_gate.RequesterViewOnly:
        raise
    except Exception as exc:  # noqa: BLE001 - said with what the project holds now
        raise RuntimeError("The site was solved without the earlier frequency cuts, and those cuts are gone. The campus "
                           f"study after it failed: {getattr(exc, 'detail', None) or exc}. Run the campus study, then "
                           "search again.") from exc
    return trial


#: A trial written with its cuts before its solve, until the trial ends.
UNFINISHED = "not finished"


def apply_loop(project, *, solve, rerun, stop_event, may_write=lambda: None) -> dict:
    """Apply, re-solve, rerun, until nothing fails, nothing more can be cut,
    ``MAX_TRIALS``, or ``stop_event`` (owner QA). ``solve(project)`` re-solves
    and saves the hub and returns its objective; ``rerun(project)`` brings
    the campus file's ratings up to it and reruns the campus study, which
    proposes the next cuts, and returns what it refreshed.

    Each trial is written with its cuts (verdict ``UNFINISHED``) before its
    solve and completed after its rerun, so cuts on disk always have their
    trial in the history.

    ``may_write()`` raises ``RequesterViewOnly`` once the requester may no
    longer write the project; it is asked before each write and each solve
    (project-viewer-role 02). A refusal in trial N stops the loop with
    ``stopped == "project_view_only"`` and ``refused`` naming the trial and
    the step it did not take. Every saved result keeps the files it was made
    from: the files trial N changed are put back to their bytes after trial
    N-1 only while no saved result has read them. Once the hub solve has
    read the cuts and the campus YAML (both solve inputs), they stay, and so
    does trial N, unfinished, in the history; a rerun's YAML stays with the
    campus results made from it."""
    from services import campus_island_verdict

    _refuse_closed(project)
    state = _state(project)
    trials, stopped, refused = [], f"all {MAX_TRIALS} trials were used", None
    if _of_another_site(_origin(project)):
        first, trial = len(state["trials"]) + 1, None
        try:
            trial = _search_without(project, state, solve=solve, rerun=rerun, may_write=may_write)
            may_write()
        except project_write_gate.RequesterViewOnly:
            return {"trials": [], "stopped": project_write_gate.KIND, "applied": _state(project)["cuts"],
                    "refused": {"trial": first, "before": "record" if trial else
                                "rerun" if len(state["trials"]) == first else "solve"}}
        proposed = _proposed_rows(project)
        new = _new_cuts(proposed, [])
        found = _judge(project, proposed, new)
        trial.update(verdict=found.verdict, judged=found.record)
        trials.append(trial)
        _write(project, state)
        if not found.fails or not new or stop_event.is_set():
            stopped = (found.stopped if not found.fails else found.dead_end if not new else "stopped by the user")
            return {"trials": trials, "stopped": stopped, "applied": [], "refused": None}
    else:
        new = _cuts_to_apply(project, state["cuts"])
    if not state["cuts"]:
        state[cut_origin.FOUND_FOR] = _found_for(project)
    idle: dict = {}     # the cuts that only units that do not run have met: applying them again buys more of the same
    files = _trial_files(project)
    for i in range(MAX_TRIALS):
        before, read, step = _snapshot(files), set(), "cuts"
        try:
            may_write()
            if _moved(state, project):
                stopped = SITE_CHANGED
                break
            state["cuts"] = _merge(state["cuts"], new)
            trial = {"trial": len(state["trials"]) + 1, "added": new, "objective": None,
                     "refreshed": [], "verdict": UNFINISHED}
            state["trials"].append(trial)
            _write(project, state)
            step = "solve"
            may_write()
            objective = solve(project)
            read.update(files)  # the saved hub read the cuts and the campus YAML
            step = "rerun"
            may_write()
            refreshed = rerun(project) or []
            state[cut_origin.FOUND_FOR] = _state(project).get(cut_origin.FOUND_FOR)     # `_restamp_campus`
            proposed = _proposed_rows(project)
            here = _idle_growth(project, new, proposed, refreshed)
            idle |= here
            new = [c for c in _new_cuts(proposed, state["cuts"]) if _key(c) not in idle]
            found = _judge(project, proposed, new)
            verdict = ". ".join([found.verdict, *campus_island_verdict.idle_growth_notes(here)])
            trial.update(objective=objective, refreshed=refreshed, verdict=verdict, judged=found.record)
            step = "record"
            may_write()
        except project_write_gate.RequesterViewOnly:
            _restore({path: data for path, data in before.items() if path not in read})
            stopped = project_write_gate.KIND
            refused = {"trial": len(state["trials"]) + (step == "cuts"), "before": step}
            break
        trials.append(trial)
        _write(project, state)
        if not found.fails:
            stopped = found.stopped
            break
        if not new:
            only_idle = found.fails <= {key[:2] for key in idle} and not found.beyond_running
            stopped = campus_island_verdict.idle_growth_end(idle) if only_idle else found.dead_end
            break
        if stop_event.is_set():
            stopped = "stopped by the user"
            break
    return {"trials": trials, "stopped": stopped, "applied": state["cuts"], "refused": refused}


def _campus_digest(project) -> str | None:
    return cut_origin.campus_digest(project_registry.project_dir(project))


def _restamp_campus(project, before) -> None:
    """After a refresh wrote the campus file: a size or unit it took from the solve makes no cut old. ``before`` is the
    file's digest just before it, so a user's edit stays one."""
    state = _state(project)
    found = state.get(cut_origin.FOUND_FOR)
    if state["cuts"] and isinstance(found, dict) and found.get("campus") == before:
        found["campus"] = _campus_digest(project)
        _write(project, state)


def _moved(state, project) -> bool:
    """Whether the site changed since the run that proposes the next cuts read it, or since the cuts in force."""
    from services import campus_electrical_service as ce

    if ce._stale(project, ce.campus_dir(project)):
        return True
    if not state["cuts"]:
        return False
    inputs = _inputs(project)
    return cut_origin.compare(state.get(cut_origin.FOUND_FOR),
                              cut_origin.found_for(project_registry.project_dir(project), inputs),
                              project_known=inputs["known"])[0] == cut_origin.EARLIER_SITE


def remove_cut(project, *, period, hour, kind, scenario="seamless") -> dict:
    """Take one applied cut back (the next solve no longer has it)."""
    state = _state(project)
    key = (int(period), int(hour), scenario, kind)
    kept = [c for c in state["cuts"] if _key(c) != key]
    if len(kept) == len(state["cuts"]):
        raise HTTPException(status_code=404, detail=f"no applied {kind} cut at period {period} hour {hour}")
    state["cuts"] = kept
    _write(project, state)
    return get_cuts(project)


def clear_cuts(project) -> dict:
    """Take every cut back, and the trials with them."""
    _cuts_path(project).unlink(missing_ok=True)
    return get_cuts(project)


# ── the apply loop as a background job ──────────────────────────────────────
#
# As the campus MILP job: a ``record`` per project, served without ``thread``
# and ``stop_event``; in memory, so after a restart there is no status and the
# trials on disk still read back. One job per project: the solves themselves
# queue behind every other solve (``services.solve_queue``).

import contextvars  # noqa: E402
import logging  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

logger = logging.getLogger(__name__)
THREAD_NAME = "campus-island-cuts"
_LOCK = threading.Lock()
_JOBS: dict = {}


def _job_key(project) -> str:
    return str(project_registry.project_dir(project))


def _public(record):
    if not record:
        return None
    with _LOCK:
        return {k: v for k, v in record.items() if k not in ("thread", "stop_event")}


def _running(record) -> bool:
    if not record or record.get("state") != "running":
        return False
    t = record.get("thread")
    return t is None or t.ident is None or t.is_alive()


def _queue_solve(project, user_id, stop_event) -> float | None:
    """Re-solve the hub and save it, through the solve queue: it hydrates the
    project, binds its directory (so the solve reads the sidecar and the
    applied cuts), solves and saves. Returns the objective."""
    from services.solve_queue import solve_queue
    from services.study.runner import _wait

    d = project_registry.project_dir(project)
    cfg = d / "solver_config.json"
    job, created = solve_queue.enqueue_unique(
        project.name, project_key=project_registry.registry_key(project), storage_dir=str(d),
        solver_config_json=cfg.read_text() if cfg.is_file() else None, enqueued_by_user_id=user_id)
    if not created:
        # another job of the project (a campus run, a GFM search) holds the
        # queue: never wait on it as if it were this solve
        raise RuntimeError(f"the project already has a {job.kind} job {job.status}; the hub solve "
                           "was not queued")
    _wait(job, stop_event)
    if job.status != "completed" and str(job.error or "").startswith(project_write_gate.KIND):
        # the queue's worker read the requester's role and refused the solve
        raise project_write_gate.RequesterViewOnly()
    if job.status != "completed":
        raise RuntimeError(f"the hub solve ended {job.status}" + (f": {job.error}" if job.error else ""))
    return job.objective


def _rerun(project, settings) -> list[dict]:
    """The campus file's ratings brought up to the re-solved hub, then the
    campus study again with its last settings: I3a, I3b, I4–I6 and the cuts
    the new sizes still need. Returns what was refreshed."""
    from services import campus_electrical_service as ce

    refreshed = refresh_ratings(project)
    ce.run(project, settings)
    return refreshed


def _run_job(project, user_id, settings, record, project_id) -> None:
    stop = record["stop_event"]

    def rerun(p):
        refreshed = _rerun(p, settings)
        with _LOCK:
            record["without_cuts"] = False
        return refreshed

    try:
        out = apply_loop(project, solve=lambda p: _queue_solve(p, user_id, stop),
                         rerun=rerun, stop_event=stop,
                         may_write=lambda: project_write_gate.check_requester(user_id, project_id))
        refused = out["stopped"] == project_write_gate.KIND
        with _LOCK:
            if refused:
                # project-viewer-role 02: the requester lost edit access mid-run
                record.update(state="failed", finished_at=time.time(), stopped=out["stopped"],
                              trials=len(out["trials"]), error=project_write_gate.REFUSAL,
                              error_code=project_write_gate.KIND, message="failed",
                              refused_trial=out["refused"]["trial"],
                              refused_before=out["refused"]["before"])
            else:
                record.update(state="cancelled" if out["stopped"] == "stopped by the user" else "done",
                              finished_at=time.time(), stopped=out["stopped"],
                              trials=len(out["trials"]), message=out["stopped"])
    except Exception as exc:                                    # noqa: BLE001 - recorded on the job
        logger.exception("campus island cuts job failed")
        detail = getattr(exc, "detail", None) or str(exc) or type(exc).__name__
        if isinstance(detail, dict) and detail.get("message"):
            detail = detail["message"]
        with _LOCK:
            record.update(state="failed", finished_at=time.time(), error=str(detail), message="failed")


def start_apply_job(project, user_id) -> dict:
    """Start the apply loop (owner QA) as a background job and answer its
    record. Refused, with nothing started, when the project's solve would
    not read the cuts (island constraints off), when there is no campus run
    to rerun, or when the run proposes nothing the hub can take; a 409 while
    the project's job runs."""
    from services import campus_electrical_service as ce

    key = _job_key(project)
    busy = HTTPException(status_code=409, detail="the frequency cuts are already being applied to this "
                                                 "project; wait for it or cancel it")
    if _running(_JOBS.get(key)):                 # first: a running job has already written its cuts
        raise busy
    _refuse_closed(project)
    d = project_registry.project_dir(project)
    cfg_path = d / "solver_config.json"
    cfg = json.loads(cfg_path.read_text()) if cfg_path.is_file() else {}
    if not cfg.get("island_constraints"):
        raise HTTPException(status_code=422, detail="island constraints are off in the solver settings, "
                                                    "so the hub solve would not read the cuts; turn them on")
    settings_path = ce.campus_dir(project) / ce.SETTINGS_FILE
    if not settings_path.is_file():
        raise HTTPException(status_code=422, detail="run the campus study first: the cuts come from its "
                                                    "island check, and each trial reruns it")
    settings = json.loads(settings_path.read_text())
    # GRID-04 (GK A): each trial reruns the campus study with these settings, which a changed grid code
    # would refuse mid-job; refuse here instead, before anything starts, naming both codes.
    from services import grid_code_setting

    try:
        set_code = grid_code_setting.stored(project)
    except grid_code_setting.SettingUnreadable as exc:
        raise HTTPException(status_code=422, detail={"error_kind": "grid_code_setting_unreadable",
                                                     "message": str(exc)})
    if set_code is not None and set_code != settings.get("profile"):
        known = ce.profiles(project)
        raise HTTPException(status_code=422, detail={
            "error_kind": "grid_code_is_project_setting",
            "message": f"The last campus study ran on {known.get(settings.get('profile'), settings.get('profile'))}, "
                       f"and the project's grid code is now {known.get(set_code, set_code)}. Run the campus "
                       "study again first: each trial reruns it."})
    new_search = _of_another_site(_origin(project))
    if not new_search:                              # else the search makes its own campus run first
        if ce._stale(project, ce.campus_dir(project)):
            raise HTTPException(status_code=422, detail={
                "error_kind": "campus_cuts_out_of_date",
                "message": "The proposed cuts are out of date: the project changed after the last campus run. Run the "
                           "campus study again."})
        _cuts_to_apply(project, _state(project)["cuts"])
        _refuse_an_older_plan(project)
    record = {"state": "running", "project": project.name, "started_at": time.time(), "finished_at": None,
              "trials": 0, "max_trials": MAX_TRIALS, "stopped": None, "error": None,
              "without_cuts": new_search,           # True until the round without the earlier cuts is over
              "message": "applying the cuts", "thread": None, "stop_event": threading.Event()}
    with _LOCK:
        if _running(_JOBS.get(key)):
            raise busy
        _JOBS[key] = record
    ctx = contextvars.copy_context()
    project_id = project.id  # captured now; the role is read against it (project-viewer-role 02)
    thread = threading.Thread(target=lambda: ctx.run(_run_job, project, user_id, settings, record,
                                                     project_id),
                              daemon=True, name=THREAD_NAME)
    record["thread"] = thread
    thread.start()
    return _public(record)


def apply_status(project) -> dict | None:
    return _public(_JOBS.get(_job_key(project)))


def cancel_apply_job(project) -> dict | None:
    """Ask the job to stop after the trial in hand (the solve running now
    is aborted in the queue)."""
    record = _JOBS.get(_job_key(project))
    if _running(record):
        record["stop_event"].set()
    return _public(record)
