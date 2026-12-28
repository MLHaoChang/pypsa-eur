"""Which site the applied frequency cuts were found for (engine check E8-35).

A cut is a fixed number for one hour, found for the site as it was. The loop (`services.campus_island_cuts`) writes
beside the cuts what they were found for (`found_for`), in parts:

- ``project``: the solve's own input fingerprint, of the solve the campus run stands on. No solved size is in it.
- ``time``: the snapshots and periods. A cut names its hour by position, so on another axis it means another hour:
  `solver.island` then leaves it out and records why.
- ``island``: `island_config.json`.
- ``campus``: the campus file, without the sizes the loop refreshes.
- ``rules``: every rule the frequency check records.

`record` compares them at each solve and keeps the answer in ``n.meta``, so a result, its copy and its exports say
what the solve used. Cuts stay in force when the site changed: they can only ask for more than needed.
"""

from __future__ import annotations

import hashlib
import json
import pathlib

META_KEY = "assistant_solve_frequency_cuts"
FOUND_FOR = "found_for"
#: The states, for a file that holds cuts.
THIS_SITE, EARLIER_SITE, UNKNOWN = "this_site", "earlier_site", "unknown"
#: The parts in the order they are named, in the user's words.
PART_WORDS = {"time": "time steps", "project": "project inputs", "island": "island settings",
              "campus": "grid study inputs", "rules": "frequency check rules"}
#: The unit fields `campus_island_cuts.refresh_ratings` writes.
REFRESHED = ("p_mw", "s_mva", "e_mwh")
MAY_BE_LARGER = "The design may be larger than needed."
SEARCH = "Search for new cuts in Grid study › Frequency cuts."
#: What a workbook or report adds to `sentence`; the pages say the same (`FrequencyCutsNote.tsx`).
MEANING = ("Frequency cuts: extra reserve or inertia that the solve must keep in single hours, so that the frequency "
           "holds when the site runs without the grid.")


def _sha(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def time_digest(snapshots) -> str:
    """The time axis: each snapshot with its period, in order."""
    def text(x):
        return x.isoformat() if hasattr(x, "isoformat") else str(x)

    return _sha([[text(x) for x in s] if isinstance(s, tuple) else text(s) for s in snapshots])


def _island_digest(project_dir) -> str:
    from services import campus_island_sync
    from services.adequacy.island_config import SIDECAR_NAME

    return campus_island_sync.fingerprint(pathlib.Path(project_dir) / SIDECAR_NAME)


def campus_digest(project_dir) -> str | None:
    """The campus file without the sizes of the units a refresh writes (those with a ``pypsa_name``); None when it
    cannot be read."""
    import yaml

    from services.campus_electrical_service import CAMPUS_FILE, SUBDIR, load_yaml

    path = pathlib.Path(project_dir) / SUBDIR / CAMPUS_FILE
    if not path.is_file():
        return "none"
    try:
        spec = load_yaml(path.read_bytes())
        units = spec["campus"]["units"]
        for uid, unit in units.items():
            if unit.get("pypsa_name") is not None:
                units[uid] = {k: v for k, v in unit.items() if k not in REFRESHED}
    except (yaml.YAMLError, OSError, KeyError, TypeError, AttributeError):
        return None
    return _sha(spec)


def engine_rules() -> dict | None:
    """The rules of the frequency check as the app has them now, by the name a run's summary records them under;
    None in a build without the engine."""
    try:
        from gridspine.static import frequency as F
    except ImportError:
        return None
    return {name.lower(): value for name, value in vars(F).items()
            if name.endswith("_RULE") and not name.startswith("_") and isinstance(value, str)}


def _run_rules(project_dir) -> dict | None:
    from services import campus_electrical_service as ce

    path = pathlib.Path(project_dir) / ce.SUBDIR / "run" / ce.cs.FREQ_SUMMARY_JSON
    try:
        summary = json.loads(path.read_text())
        return {k: v for k, v in summary.items() if k.endswith("_rule")}
    except (OSError, ValueError, AttributeError):
        return None


def _solved(network_path) -> dict:
    """``{"project", "time"}`` of a saved solve; a part is None when the file does not say."""
    import xarray as xr

    from services.provenance_graph.runs import _SOLVED

    try:
        with xr.open_dataset(network_path) as ds:
            meta = json.loads(ds.attrs.get("meta") or "{}")
    except (OSError, ValueError):
        return {"project": None, "time": None}
    own = meta.get(META_KEY) or {}
    return {"project": own.get("project") or meta.get(_SOLVED), "time": own.get("time")}


def _files(project_dir) -> dict:
    return {"island": _island_digest(project_dir), "campus": campus_digest(project_dir)}


def found_for(project_dir, network_path) -> dict:
    """What the cuts of the last campus run were found for; ``network_path`` is the solve that run stands on."""
    solved = _solved(network_path)
    if solved["project"] and solved["time"] is None:        # a solve from before `record`
        import pypsa

        solved["time"] = time_digest(pypsa.Network(str(network_path)).snapshots)
    return {**solved, **_files(project_dir), "rules": _run_rules(project_dir)}


def compare(found, now: dict, *, project_known=()) -> tuple[str, list[str]]:
    """``(state, changed parts)``. A part that either side cannot tell makes it unknown, unless another part is known
    to have changed. ``project_known``: further digests of the current inputs (older recipes, FP-OLD-1)."""
    if not isinstance(found, dict):
        return UNKNOWN, []
    changed, untold = [], False
    for part in PART_WORDS:
        was, is_now = found.get(part), now.get(part)
        if was is None or is_now is None:
            untold = True
        elif was != is_now and not (part == "project" and was in project_known):
            changed.append(part)
    if "time" in changed and "project" in changed:
        changed.remove("project")       # it holds the time axis too, so it says nothing of its own here
    return (EARLIER_SITE if changed else UNKNOWN if untold else THIS_SITE), changed


def _read(project_dir) -> dict:
    from services.solver.island import read_cuts_file

    return read_cuts_file(project_dir)


def of_project(project_dir, network_path) -> dict | None:
    """The state of the cuts in the project's file against the project as saved and last solved; None without cuts."""
    data = _read(project_dir)
    cuts = data.get("cuts") or []
    if not cuts:
        return None
    state, changed = compare(data.get(FOUND_FOR), {**_solved(network_path), **_files(project_dir),
                                                   "rules": engine_rules()})
    return {"state": state, "changed": changed, "applied": len(cuts), "not_applied": 0}


def record(network, config, ctx, digest: str, known) -> None:
    """Keep in ``network.meta`` what this solve used: the inputs' parts, and the cuts in force with their state.
    ``digest`` and ``known`` are the fingerprint of the inputs, never holding the cuts themselves: a fingerprint that
    did would make every applied cut old."""
    from services.solver.island import CUTS_USED_ATTR, OPERATIONAL_ATTR

    if getattr(network, OPERATIONAL_ATTR, False):
        return                          # it sizes nothing: the record is that of the run that chose the sizes
    network.meta.pop(META_KEY, None)
    on = getattr(config, "island_constraints", False) and getattr(config, "mode", "lopf") == "lopf"
    storage = getattr(ctx, "storage_dir", None)
    used = getattr(network, CUTS_USED_ATTR, None)
    if not on or not storage or used is None:
        return                          # the rows were off, or this solve sized nothing
    rec = {"project": digest, "time": time_digest(network.snapshots)}
    if used["given"]:
        state, changed = compare(used[FOUND_FOR], {**rec, **_files(storage), "rules": engine_rules()},
                                 project_known=known)
        rec |= {"state": state, "changed": changed, "applied": used["given"] - used["not_applied"],
                "not_applied": used["not_applied"]}
    network.meta[META_KEY] = rec


def _cuts(count: int) -> str:
    return f"{count} frequency cut" + ("" if count == 1 else "s")


def sentence(rec) -> str | None:
    """What a result says about the cuts it rests on; None when they were found for this site and all were used, or
    when there were none."""
    if not isinstance(rec, dict) or rec.get("state") not in (THIS_SITE, EARLIER_SITE, UNKNOWN):
        return None
    applied, left_out = rec.get("applied") or 0, rec.get("not_applied") or 0
    out = []
    if applied and rec["state"] == EARLIER_SITE:
        what = [PART_WORDS[p] for p in PART_WORDS if p in (rec.get("changed") or ())]
        listed = " and ".join([", ".join(what[:-1]), what[-1]] if len(what) > 1 else what) or "the project"
        out.append(f"This design was solved with {_cuts(applied)} found for an earlier version of this project. "
                   f"Changed since then: {listed}. {MAY_BE_LARGER}")
    elif applied and rec["state"] == UNKNOWN:
        out.append(f"This design was solved with {_cuts(applied)}, and it is not known for which version of this "
                   f"project {'it was' if applied == 1 else 'they were'} found. {MAY_BE_LARGER}")
    if left_out:
        one = left_out == 1
        why = (f", because the time steps changed since {'it was' if one else 'they were'} found"
               if "time" in (rec.get("changed") or ()) else "")
        out.append(f"{_cuts(left_out)} {'was' if one else 'were'} not used in this solve{why}. In "
                   f"{'that hour' if one else 'those hours'} the frequency may not hold.")
    if out:
        out.append(SEARCH)
    return " ".join(out) or None


def with_meaning(note: str | None) -> str | None:
    """``note`` for a reader who may not know the word: a workbook or a report."""
    return f"{note} ({MEANING})" if note else None


LABEL = "Frequency cuts"


def infeasible_line(network) -> str | None:
    """The cuts as a possible cause of a solve that found no plan. No state: a failed solve keeps no fingerprint."""
    from services.solver.island import CUTS_USED_ATTR

    used = getattr(network, CUTS_USED_ATTR, None) or {"given": 0, "not_applied": 0}
    count = used["given"] - used["not_applied"]
    if not count:
        return None
    one = count == 1
    return (f"{_cuts(count)} of an earlier search {'was' if one else 'were'} in force. If the site changed since then, "
            f"{'it' if one else 'they'} can be the reason that there is no plan. To check, clear the cuts in Grid study › "
            "Frequency cuts and solve again.")


def of_solve(network, *, config=None, project_dir=None) -> dict | None:
    """The record of the solve behind ``network``. A solve from before the record, in a project with cuts and the
    island rows on, reads "unknown"; None when no cuts can have been in force."""
    from services.provenance_graph.runs import _SOLVED
    from services.solver.island import IslandRefusal

    meta = getattr(network, "meta", None) or {}
    rec = meta.get(META_KEY)
    if isinstance(rec, dict):
        return rec if rec.get("state") else None
    if not meta.get(_SOLVED) or not project_dir or not getattr(config, "island_constraints", False):
        return None
    try:
        count = len(_read(project_dir).get("cuts") or [])
    except IslandRefusal:
        return None
    return {"state": UNKNOWN, "changed": [], "applied": count, "not_applied": 0} if count else None


def note(ctx) -> str | None:
    """`sentence` for the results of a project context."""
    return sentence(of_solve(ctx.network, config=(ctx.solver_state or {}).get("solver_config"),
                             project_dir=getattr(ctx, "storage_dir", None)))


STUDIES = ("Studies that change the site (sweeps, design options, reliability loops) keep these cuts too, so a design in "
           "them may also be larger than needed.")


def results_notes(ctx) -> list[str]:
    """What the results pages say above every figure: `note`, and that studies of a changed site keep the cuts."""
    from services.solver.island import IslandRefusal

    solved = note(ctx)
    if not solved:
        return []
    cfg, project_dir = (ctx.solver_state or {}).get("solver_config"), getattr(ctx, "storage_dir", None)
    try:
        in_force = bool(getattr(cfg, "island_constraints", False) and project_dir and _read(project_dir).get("cuts"))
    except IslandRefusal:
        in_force = False                # a file no solve can read: the solve refuses it by name
    return [solved, STUDIES] if in_force else [solved]


def note_of_file(network, config, project_dir) -> str | None:
    """`sentence` for a saved project's network read from its file."""
    return sentence(of_solve(network, config=config, project_dir=project_dir))
