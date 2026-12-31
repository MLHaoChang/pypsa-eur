# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
What the island check of the last campus run says about a loss that separates the site (E8-41).

On a site with one grid transformer the control strategy holds for the connected case only
(ONE-TRAFO-1). ``judge_loss`` reads the run's own island check (``campus_island_verdict``) for that
loss. It counts for a sudden loss (seamless or UPS-bridged, not planned), at hours with the
connection closed, and only when the loss takes the whole site and not its earthing
(``gridspine.static.separation``). A fail of the check stays a fail.

``keep_old`` keeps the values from before an apply in ``KEPT_FILE``. The record of
``campus_island_tuning`` goes with the next hub solve, and the study that shows whether the new
settings hold comes after it (APPLY-LOSS-1).
"""

from __future__ import annotations

import hashlib
import json
import time

import pandas as pd

from services import campus_electrical_service as ce
from services import campus_island_verdict as civ
from services.solver import held_reserves

try:
    from gridspine.static.separation import separations
except (
    ImportError
):  # pragma: no cover - a build without gridspine answers 503 before this
    separations = None

#: The scenarios in which the grid is lost, not left on purpose.
SUDDEN = ("seamless", "ups_bridged")
_COVERS = {
    ("seamless",): "It checks that the site keeps running without the grid (seamless).",
    (
        "ups_bridged",
    ): "It checks a restart: the site goes dark, the UPS carries only the loads behind it, and "
    "the gensets restart the rest (UPS-bridged).",
    SUDDEN: "It checks two cases: the site keeps running without the grid (seamless), and the site goes dark, the "
    "UPS carries only the loads behind it, and the gensets restart the rest (UPS-bridged).",
}
_NOT_COVERED = "It does not check the fault that trips the connection: the voltage dip and riding through it."
#: ``cause -> (verdict, sentence)`` (UX (68), 24 December 2026).
WORDS = {
    "passes": (
        "passes",
        "The island screening of the last campus study passes for this loss.",
    ),
    "fails": (
        "fails",
        "The island screening of the last campus study fails for this loss.",
    ),
    "fails_part": (
        "fails",
        "The island screening of the last campus study fails. It checks the whole site; this loss cuts off only a "
        "part of it.",
    ),
    "no_check": (
        "not_judged",
        "This loss is not judged, because the last campus study has no island check. Add the island data in the "
        "campus file, then run the campus study again.",
    ),
    "settings": (
        "not_judged",
        "This loss is not judged for the proposed settings, because the last campus study ran with other ones. "
        "Apply them, then run the campus study again.",
    ),
    "part": (
        "not_judged",
        "This loss is not judged. It cuts off only a part of the site, and the island check is for the whole site. "
        "The app has no check for this yet.",
    ),
    "earthing": (
        "not_judged",
        "This loss is not judged. It also takes away the earthing of the site, which the island check still counts. "
        "The app has no check for this yet.",
    ),
    "planned_only": (
        "not_judged",
        "This loss is not judged, because the last campus study checks only a planned separation, not a sudden loss. "
        "Tick Seamless or UPS-bridged under Scenarios in the island data, then run the campus study again.",
    ),
    "always_open": (
        "not_judged",
        "This loss is not judged, because the connection to the grid is open at every hour that the last campus "
        "study checked.",
    ),
    "gaps": (
        "not_judged",
        "This loss is not judged, because the island check could not judge everything.",
    ),
    "out_of_date": (
        "not_judged",
        "This loss is not judged, because the last campus study is out of date. Run it again.",
    ),
}
#: Not judged whatever the settings: another study after an apply says the same.
_ANY_SETTINGS = ("no_check", "part", "earthing", "planned_only")
_IN_USE = {
    "passes": "passes for this loss.",
    "fails": "fails for this loss.",
    "fails_part": "fails. It checks the whole site; this loss cuts off only a part of it.",
}
NO_UNDO = "This can't be undone with one click. The table shows the values in use now; to go back, enter them again."
KEPT_FILE = "control_applied.json"


def answer(cause: str, *more) -> dict:
    verdict, words = WORDS[cause]
    return {
        "verdict": verdict,
        "cause": cause,
        "reason": " ".join([words, *filter(None, more)]),
    }


def _hours_closed(run) -> bool:
    """Whether the connection was closed in an hour of the plan; the check goes through every one."""
    pcc = pd.read_csv(run / ce.cs.PCC_CSV)
    if "tie_open" not in pcc.columns:
        return True
    hours = {(int(p), int(h)) for p, h in zip(pcc["period"], pcc["hour"])}
    return bool(hours - ce.cs._tie_open_hours(pcc))


def judge_loss(run, outages) -> dict:
    """``{verdict, cause, reason}`` of the loss of any of ``outages``, for the settings of ``run``."""
    found = civ.judge(run, only=SUDDEN)
    if found.gaps == [civ.NO_FREQUENCY_CHECK]:
        return answer("no_check")
    if civ.old_rule(run):
        return answer("out_of_date")
    try:
        summary = json.loads((run / ce.cs.FREQ_SUMMARY_JSON).read_text())
        checked = tuple(s for s in SUDDEN if s in summary["scenarios"])
        if not checked:
            return answer("planned_only")
        if not _hours_closed(run):
            return answer("always_open")
    except (OSError, ValueError, KeyError, TypeError):
        return answer("gaps")
    covers = _COVERS[checked]
    try:
        campus = ce.cs.load_run_campus(run)
        periods = sorted({int(p) for p in pd.read_csv(run / ce.cs.PCC_CSV)["period"]})
        lost = [separations(campus, o, periods) for o in outages]
    except ce.ContractError:  # a campus the earthing check cannot read
        return answer("fails", covers) if found.fails else answer("gaps")
    if found.fails:  # a fail stays a fail, also of a loss that the check is not for
        return answer(
            "fails_part"
            if all(s.grid_side for each in lost for s in each)
            else "fails",
            covers,
        )
    for cause, found_at in (
        (
            "part",
            [o for o, each in zip(outages, lost) if any(s.grid_side for s in each)],
        ),
        (
            "earthing",
            [o for o, each in zip(outages, lost) if any(s.unearthed for s in each)],
        ),
    ):
        if found_at:
            out = answer(cause)
            if len(outages) > 1:  # say which of them it is about
                which = f"The loss of {_either(found_at)}"
                out["reason"] = out["reason"].replace("This loss", which, 1)
            return out
    if not found.passes:
        return answer("gaps")
    open_time = held_reserves.time_unchecked(run, summary["scenarios"])
    also = f"{open_time[:1].upper()}{open_time[1:]}." if open_time else None
    return answer("passes", covers, _NOT_COVERED, also)


def loss(run, cut_off, changes_control: bool) -> dict | None:
    """What the proposal says of the losses in ``cut_off``: ``judge_loss`` when it changes no control
    (``current``, the settings in use), else not judged, for the reason that would still hold after an apply first. None when no outage cuts a converter's bus off."""
    outages = sorted({o for c in cut_off for o in c["outages"]})
    if not outages:
        return None
    current = judge_loss(run, outages)
    judged_anew = changes_control and current["cause"] not in _ANY_SETTINGS
    return {
        **(answer("settings") if judged_anew else current),
        "outages": outages,
        "current": current,
    }


def _either(names) -> str:
    return " or ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def _no_undo(changes) -> str:
    """The unit's Controls block sets a control mode; it cannot take one away again."""
    bare = [c["unit"] for c in changes if c["field"] == "control" and c["from"] is None]
    if not bare:
        return NO_UNDO
    has = "has" if len(bare) == 1 else "have"
    return f"{NO_UNDO} {', '.join(bare)} {has} no control mode now, and that can't be entered again."


def card_notes(found, changes) -> list[dict]:
    """The edit card's notes, ``{note, tone?}``: the loss, the settings in use when they differ (``tone`` warn
    for a fail), and that nothing undoes it."""
    undo = {"note": _no_undo(changes)}
    if found is None:
        return [undo]
    lost = f"The loss of {_either(found['outages'])} cuts converters off from the grid."
    warn = {"tone": "warn"}
    notes = [
        {
            "note": f"{lost} {found['reason']}",
            **(warn if found["verdict"] == "fails" else {}),
        }
    ]
    if found["cause"] == "settings":
        now = found["current"]
        words = f"With the settings in use now, the island screening {_IN_USE.get(now['cause'], 'is not judged for this loss.')}"
        # a pass or a fail says it in ``words``; what it covers follows
        rest = now["reason"]
        if now["verdict"] != "not_judged":
            rest = rest.removeprefix(WORDS[now["cause"]][1]).strip()
        notes.append(
            {
                "note": f"{words} {rest}".strip(),
                **(warn if now["verdict"] == "fails" else {}),
            }
        )
    return [*notes, undo]


# ── the values from before an apply ──────────────────────────────────────────


def _kept_path(project):
    return ce.campus_dir(project) / KEPT_FILE


def _run_id(run) -> str | None:
    manifest = run / ce.cs.CAMPUS_MANIFEST
    return (
        hashlib.sha256(manifest.read_bytes()).hexdigest()
        if manifest.is_file()
        else None
    )


def _kept(project) -> dict | None:
    try:
        rec = json.loads(_kept_path(project).read_text())
        return rec if isinstance(rec["changes"], list) and "run" in rec else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _in_use(changes, units, value) -> list:
    """The ``changes`` whose new value ``units`` (the campus file's) still hold. A field that the apply
    took away counts only beside a value it wrote to the same unit: it is also gone without the apply."""
    held = [
        c
        for c in changes
        if value(((units.get(c["unit"]) or {}).get("island") or {}).get(c["field"]))
        == c["to"]
    ]
    wrote = {c["unit"] for c in held if c["to"] is not None}
    return [c for c in held if c["unit"] in wrote]


def keep_old(project, run, changes, units, current, value):
    """Keep the old values of ``changes`` before they are written, with the run they belong to and its
    verdict. A value that an earlier apply wrote keeps that apply's old value, unless a study passed with it
    since: then it is a value to go back to itself. Returns the call that puts
    the earlier record back, for a write that fails. ``units`` are the campus file's before the write."""
    from services.atomic_io import atomic_write_text

    path = _kept_path(project)
    before = path.read_text() if path.is_file() else None
    prior = _kept(project)
    if (
        prior
        and prior["run"] != _run_id(run)
        and current
        and current["verdict"] == "passes"
    ):
        prior = None
    kept = (
        {(c["unit"], c["field"]): c for c in _in_use(prior["changes"], units, value)}
        if prior
        else {}
    )
    first = (
        prior
        if kept
        else {
            "run": _run_id(run),
            "before": current and {k: current[k] for k in ("verdict", "cause")},
        }
    )
    rows = dict(kept)
    for c in changes:
        k = (c["unit"], c["field"])
        rows[k] = {**c, "from": kept[k]["from"]} if k in kept else dict(c)
    record = {
        **first,
        "at": time.time(),
        "changes": [rows[k] for k in sorted(rows) if rows[k]["from"] != rows[k]["to"]],
    }
    atomic_write_text(path, json.dumps(record, indent=2))

    def put_back():
        if before is None:
            path.unlink(missing_ok=True)
        else:
            atomic_write_text(path, before)

    return put_back


def old_values(project, run, units, found, value) -> dict | None:
    """``{at, before, changes}`` (``before``: the verdict from before the apply) when a study made after the last apply fails this loss with the applied
    values still in use; else None."""
    if found is None or found["current"]["verdict"] != "fails":
        return None
    rec = _kept(project)
    if rec is None or rec["run"] == _run_id(run):
        return None
    changes = _in_use(rec["changes"], units, value)
    return (
        {"at": rec.get("at"), "before": rec.get("before"), "changes": changes}
        if changes
        else None
    )
