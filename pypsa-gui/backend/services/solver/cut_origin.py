"""Which site the applied frequency cuts were found for (engine check E8-35).

A cut is a fixed number for one hour, found for the site as it was. The loop (`services.campus_island_cuts`) writes
beside the cuts what they were found for (`found_for`), in parts:

- ``project``: the input fingerprint of the project as saved, without what the island rows read (the cuts among it).
  No solved size is in it.
- ``time``: the snapshots and periods. A cut names its hour by position, so on another axis it means another hour:
  `solver.island` then leaves it out and records why.
- ``island``: `island_config.json`.
- ``campus``: the campus file, without the sizes the loop refreshes.
- ``rules``: every rule the frequency check records, and the one the plan keeps the frequency by.

`record` compares them at each solve and keeps the answer in ``n.meta``, so a result, its copy and its exports say
what the solve used. Cuts stay in force when the site changed: they can only ask for more than needed.

A solve on sizes it did not choose holds the cuts too (`solver.held_reserves`). They then shape the hours and no size,
so they are kept apart: ``META_KEY`` is about the cuts that chose the sizes, ``HOURS_KEY`` about those the hours keep.
"""

from __future__ import annotations

import hashlib
import json
import logging
import pathlib

logger = logging.getLogger(__name__)

META_KEY = "assistant_solve_frequency_cuts"
HOURS_KEY = "assistant_solve_frequency_cuts_hours"
FOUND_FOR = "found_for"
VERSION = 1  # of the record
MAX_COUNT = 1_000_000  # a record with more cuts is none this app writes
#: The states, for a file that holds cuts.
THIS_SITE, EARLIER_SITE, UNKNOWN = "this_site", "earlier_site", "unknown"
#: The parts in the order they are named, in the user's words.
PART_WORDS = {
    "time": "time steps",
    "project": "project inputs",
    "island": "island settings",
    "campus": "grid study inputs",
    "rules": "frequency check rules",
}
#: The unit fields `campus_island_cuts.refresh_ratings` writes.
REFRESHED = ("p_mw", "s_mva", "e_mwh")
MAY_BE_LARGER = "The design may be larger than needed."
HOURS_KEEP_MORE = "In some hours it may keep more reserve or inertia than needed, so its running cost may be too high."
SEARCH = "Search for new cuts in Grid study > Frequency cuts."
#: What a workbook or report adds to `sentence`; the pages say the same (`FrequencyCutsNote.tsx`).
MEANING = (
    "Frequency cuts: extra reserve or inertia that the solve must keep in single hours, so that the frequency "
    "holds when the site runs without the grid."
)


def _sha(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str).encode()
    ).hexdigest()


def time_digest(snapshots) -> str:
    """The time axis: each snapshot with its period, in order."""

    def text(x):
        return x.isoformat() if hasattr(x, "isoformat") else str(x)

    return _sha(
        [[text(x) for x in s] if isinstance(s, tuple) else text(s) for s in snapshots]
    )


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
        return _sha(spec)
    except (
        yaml.YAMLError,
        OSError,
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        RecursionError,
    ):
        return None


def engine_rules() -> dict | None:
    """The rules of the frequency check and of the plan it reads as the app has them now, by the name a run's summary
    records them under; None in a build without the engine."""
    from services.campus_electrical_service import PLAN_RULE_KEY
    from services.solver.island import SETTLED_RULE

    try:
        from gridspine.static import every_hour, frequency
    except ImportError:
        return None
    return {
        name.lower(): value
        for name, value in {**vars(every_hour), **vars(frequency)}.items()
        if name.endswith("_RULE")
        and not name.startswith("_")
        and isinstance(value, str)
    } | {PLAN_RULE_KEY: SETTLED_RULE}


def _run_rules(project_dir) -> dict | None:
    from services import campus_electrical_service as ce

    path = pathlib.Path(project_dir) / ce.SUBDIR / "run" / ce.cs.FREQ_SUMMARY_JSON
    try:
        summary = json.loads(path.read_text())
        return {k: v for k, v in summary.items() if k.endswith("_rule")}
    except (OSError, ValueError, AttributeError, RecursionError):
        return None


def inputs_of(ctx) -> dict:
    """``{"project", "time", "known"}`` of a project context's current inputs; ``known`` holds the digests older
    recipes give the same inputs (FP-OLD-1)."""
    from services.workflow_tools import digest_set_less_island

    digest, known = digest_set_less_island(ctx)
    return {
        "project": digest,
        "time": time_digest(ctx.network.snapshots),
        "known": known,
    }


def _site(project_dir, inputs: dict) -> dict:
    return {
        "project": inputs["project"],
        "time": inputs["time"],
        "island": _island_digest(project_dir),
        "campus": campus_digest(project_dir),
    }


def found_for(project_dir, inputs: dict) -> dict:
    """What the cuts of the last campus run were found for; ``inputs`` (`inputs_of`) is the project that run stands
    on."""
    return {**_site(project_dir, inputs), "rules": _run_rules(project_dir)}


def compare(found, now: dict, *, project_known=()) -> tuple[str, list[str]]:
    """``(state, changed parts)``. A part that either side cannot tell makes it unknown, unless another part is known
    to have changed. ``project_known``: further digests of the current inputs (`inputs_of`)."""
    if not isinstance(found, dict):
        return UNKNOWN, []
    changed, untold = [], False
    for part in PART_WORDS:
        was, is_now = found.get(part), now.get(part)
        if was is None or is_now is None:
            untold = True
        elif was != is_now and not (
            part == "project" and isinstance(was, str) and was in project_known
        ):
            changed.append(part)
    if "time" in changed and "project" in changed:
        changed.remove(
            "project"
        )  # it holds the time axis too, so it says nothing of its own here
    return (EARLIER_SITE if changed else UNKNOWN if untold else THIS_SITE), changed


def _read(project_dir) -> dict:
    from services.solver.island import read_cuts_file

    return read_cuts_file(project_dir)


def _against(project_dir, found, inputs) -> dict:
    """The state of cuts found for ``found`` against the project whose `inputs_of` ``inputs()`` gives. A project whose
    files cannot be compared makes it unknown: this only words a result, so it never fails a solve or a page."""
    try:
        now = inputs()
        state, changed = compare(
            found,
            {**_site(project_dir, now), "rules": engine_rules()},
            project_known=now["known"],
        )
    except Exception:  # noqa: BLE001
        logger.warning(
            "the site of the frequency cuts could not be compared", exc_info=True
        )
        state, changed = UNKNOWN, []
    return {"state": state, "changed": changed}


def of_project(project_dir, inputs) -> dict | None:
    """The state of the cuts in the project's file against the project as it is now; None without cuts. ``inputs()``
    gives `inputs_of` the project, and is only asked when there are cuts."""
    data = _read(project_dir)
    cuts = data.get("cuts") or []
    if not cuts:
        return None
    return {
        **_against(project_dir, data.get(FOUND_FOR), inputs),
        "applied": len(cuts),
        "not_applied": 0,
    }


def record(network, config, ctx) -> None:
    """Keep in ``network.meta`` which cuts chose the sizes and which the hours keep, with their state. ``ctx`` is the
    context the solve's own fingerprints were made with. Sizes that no cut chose say so while the project has any, or
    the solve would read as one from before the record."""
    from services.solver.island import OPERATIONAL_ATTR

    if getattr(network, OPERATIONAL_ATTR, False):
        return  # a study's re-solve of an earlier run: that run's record stands
    storage = getattr(ctx, "storage_dir", None)
    used, held = _used(network, config, ctx)
    network.meta.pop(HOURS_KEY, None)
    if used and held:
        network.meta[HOURS_KEY] = used
    if getattr(config, "fixed_sizes", "off") == "capacity_run":
        return  # it keeps the sizes of an earlier run, so what chose them stands
    network.meta.pop(META_KEY, None)
    if used and not held:
        network.meta[META_KEY] = used
    elif storage and _has_cuts(storage):
        network.meta[META_KEY] = {"version": VERSION, "applied": 0, "not_applied": 0}


def _used(network, config, ctx) -> tuple[dict | None, bool]:
    """The record of the cuts this solve was given, None without any (the rows were off, or not held), and whether it
    held them on sizes it did not choose."""
    from services.solver.island import CUTS_USED_ATTR

    used = getattr(network, CUTS_USED_ATTR, None)
    if not _rows_on(config) or used is None or not used["given"]:
        return None, False
    storage, found = getattr(ctx, "storage_dir", None), used[FOUND_FOR]
    record = {
        "version": VERSION,
        "applied": used["given"] - used["not_applied"],
        "not_applied": used["not_applied"],
        **(
            _against(storage, found, lambda: inputs_of(ctx))
            if storage
            else {"state": UNKNOWN, "changed": []}
        ),
    }
    return record, bool(used.get("held"))


def _rows_on(config) -> bool:
    return (
        bool(getattr(config, "island_constraints", False))
        and getattr(config, "mode", "lopf") == "lopf"
    )


def _has_cuts(project_dir) -> bool:
    from services.solver.island import IslandRefusal

    try:
        return bool(_read(project_dir).get("cuts"))
    except IslandRefusal:
        return False  # a file no solve can read: the solve refuses it by name


def _recorded(meta, key=META_KEY) -> dict | None:
    """The record in ``n.meta`` (which can come with an uploaded file), or None unless it is one this app writes."""
    rec = (meta or {}).get(key)
    if not isinstance(rec, dict) or rec.get("version") != VERSION:
        return None
    if not all(
        type(rec.get(k)) is int and 0 <= rec[k] <= MAX_COUNT
        for k in ("applied", "not_applied")
    ):
        return None
    changed = rec.get("changed", [])
    if rec.get("state") not in (
        None,
        THIS_SITE,
        EARLIER_SITE,
        UNKNOWN,
    ) or not isinstance(changed, list):
        return None
    return {
        **rec,
        "changed": [p for p in changed if isinstance(p, str) and p in PART_WORDS],
    }


def _cuts(count: int) -> str:
    return f"{count} frequency cut" + ("" if count == 1 else "s")


def sentence(rec, hours=None) -> str | None:
    """What a result says about the cuts it rests on: ``rec`` on those that chose its sizes, ``hours`` on those its
    hours keep where the solve chose no size. None when they were found for this site and all were used, or when there
    were none."""
    rec, hours = (
        r
        if isinstance(r, dict) and r.get("state") in (THIS_SITE, EARLIER_SITE, UNKNOWN)
        else None
        for r in (rec, hours)
    )
    out = [
        *_old_cuts(rec, "This design", MAY_BE_LARGER),
        *_old_cuts(hours, "This hourly plan", HOURS_KEEP_MORE),
        *_left_out(hours or rec),  # the hours are those of the last solve
    ]
    if out:
        out.append(SEARCH)
    return " ".join(out) or None


def _old_cuts(rec, what: str, may: str) -> list[str]:
    applied = (rec or {}).get("applied") or 0
    if not applied or rec["state"] == THIS_SITE:
        return []
    if rec["state"] == EARLIER_SITE:
        return [
            f"{what} was solved with {_cuts(applied)} found for an earlier version of this project. "
            f"Changed since then: {_changed(rec)}. {may}"
        ]
    return [
        f"{what} was solved with {_cuts(applied)}, and it is not known for which version of this "
        f"project {'it was' if applied == 1 else 'they were'} found. {may}"
    ]


def _left_out(rec) -> list[str]:
    left_out = (rec or {}).get("not_applied") or 0
    out = []
    if left_out:
        one = left_out == 1
        why = (
            f", because the time steps changed since {'it was' if one else 'they were'} found"
            if "time" in (rec.get("changed") or ())
            else ""
        )
        out.append(
            f"{_cuts(left_out)} {'was' if one else 'were'} not used in this solve{why}. In "
            f"{'that hour' if one else 'those hours'} the frequency may not hold."
        )
    return out


def _changed(rec) -> str:
    what = [PART_WORDS[p] for p in PART_WORDS if p in (rec.get("changed") or ())]
    return (
        " and ".join([", ".join(what[:-1]), what[-1]] if len(what) > 1 else what)
        or "the project"
    )


def in_force_sentence(rec, *, can_search=True) -> str | None:
    """What the page that lists the project's cuts says about them (`of_project`): the cuts, not a solve.
    ``can_search``: whether that page offers a new search."""
    if not rec or rec["state"] == THIS_SITE:
        return None
    one = rec["applied"] == 1
    cuts = "frequency cut below" if one else f"{rec['applied']} frequency cuts below"
    was = "was" if one else "were"
    if "time" in rec["changed"]:
        said = (
            f"The {cuts} {was} found for other time steps, so a solve no longer uses {'it' if one else 'them'}. "
            f"In {'that hour' if one else 'those hours'} the frequency may not hold."
        )
    elif rec["state"] == EARLIER_SITE:
        said = (
            f"The {cuts} {was} found for an earlier version of this project. "
            f"Changed since then: {_changed(rec)}. {MAY_BE_LARGER}"
        )
    else:
        said = f"It is not known for which version of this project the {cuts} {was} found. {MAY_BE_LARGER}"
    return f"{said} Search for new cuts below." if can_search else said


def with_meaning(note: str | None) -> str | None:
    """``note`` for a reader who may not know the word: a workbook or a report."""
    return f"{note} ({MEANING})" if note else None


LABEL = "Frequency cuts"


def infeasible_line(network, config) -> str | None:
    """The cuts as a possible cause of a solve that found no plan. No state: a failed solve keeps no fingerprint."""
    from services.solver.island import CUTS_USED_ATTR, OPERATIONAL_ATTR

    if (
        not _rows_on(config)
        or getattr(network, OPERATIONAL_ATTR, False)
        or getattr(config, "fixed_sizes", "off") != "off"
    ):
        return None  # no cuts in force: fixed sizes without a plan were solved again without them
    used = getattr(network, CUTS_USED_ATTR, None) or {"given": 0, "not_applied": 0}
    count = used["given"] - used["not_applied"]
    if not count:
        return None
    one = count == 1
    return (
        f"{_cuts(count)} of an earlier search {'was' if one else 'were'} in force. If the site changed since then, "
        f"{'it' if one else 'they'} can be the reason that there is no plan. To check, clear the cuts in Grid study > "
        "Frequency cuts and solve again."
    )


def of_solve(network, *, config=None, project_dir=None) -> dict | None:
    """The record of the solve behind ``network``. A solve from before the record, in a project with cuts and the
    island rows on, reads "unknown"; None when no cuts can have been in force."""
    from services.provenance_graph.runs import _SOLVED

    meta = getattr(network, "meta", None) or {}
    rec = _recorded(meta)
    if rec is not None:
        return rec if rec.get("state") else None
    if (
        not meta.get(_SOLVED)
        or not project_dir
        or not _rows_on(config)
        or not _has_cuts(project_dir)
    ):
        return None
    return {
        "state": UNKNOWN,
        "changed": [],
        "applied": len(_read(project_dir)["cuts"]),
        "not_applied": 0,
    }


def of_hours(network) -> dict | None:
    """The record of the cuts that the hours of the solve behind ``network`` keep on sizes it did not choose."""
    rec = _recorded(getattr(network, "meta", None), HOURS_KEY)
    return rec if rec and rec.get("state") else None


def _of_study(ctx, network, key=META_KEY) -> dict | None:
    """The record of a Guided study's solve, which stands for the project while nothing was edited since. The study
    solves a copy with settings of its own, so the cuts are held against the project, not against that copy."""
    rec = _recorded(network.meta, key)
    if (
        rec is None
        or not (rec["applied"] or rec["not_applied"])
        or not getattr(ctx, "storage_dir", None)
    ):
        return rec if rec and rec.get("state") else None
    from services.solver.island import IslandRefusal

    try:
        found = _read(ctx.storage_dir).get(FOUND_FOR)
    except IslandRefusal:
        return {**rec, "state": UNKNOWN, "changed": []}  # cannot tell
    return {**rec, **_against(ctx.storage_dir, found, lambda: inputs_of(ctx))}


def note(ctx) -> str | None:
    """`sentence` for the results a project context shows: its own solve's, else its Guided study's."""
    from services import study_solve

    held = study_solve.fallback(ctx)
    if held is not None:
        study = held["network"]
        return sentence(_of_study(ctx, study), _of_study(ctx, study, HOURS_KEY))
    return note_of(
        ctx.network,
        (ctx.solver_state or {}).get("solver_config"),
        getattr(ctx, "storage_dir", None),
    )


def note_of(network, config, project_dir) -> str | None:
    """`sentence` for one solved network: a saved project's, or a kept run's."""
    return sentence(
        of_solve(network, config=config, project_dir=project_dir), of_hours(network)
    )


STUDIES = (
    "Studies that change the site (sweeps, design options, reliability loops) keep these cuts too, so a design that "
    "such a study sizes may be larger than needed."
)


def results_notes(ctx) -> list[str]:
    """What the results pages say above every figure: `note`, and that studies of a changed site keep the cuts."""
    solved = note(ctx)
    if not solved:
        return []
    storage = getattr(ctx, "storage_dir", None)
    in_force = (
        _rows_on((ctx.solver_state or {}).get("solver_config"))
        and storage
        and _has_cuts(storage)
    )
    return [solved, STUDIES] if in_force else [solved]
