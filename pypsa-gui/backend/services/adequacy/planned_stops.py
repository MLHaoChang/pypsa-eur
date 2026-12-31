# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Planned stops of process units in the plan (task 83, PR 1b).

A maintenance window that names a process unit (``ram_inputs.process_units``) takes the unit out of the optimisation for
its hours, for one solve:

* ``apply`` writes ``p_max_pu`` = ``p_min_pu`` = 0 on the unit's Link in the snapshots the window touches and returns
  the undo, which gives every series back as it was. A limit that is already lower stays. The stages of a Link built
  in steps copy the series of their Link, so they stop with it.
* ``wrap_lp`` holds a unit with on/off states *off* in the stop, not only at 0 MW: else its running time would count
  on through the stop and the start after it would be free (GK A2 (14)).

Every solve path calls both, where it applies the energization schedule (``energization.apply_energization``,
``energization.wrap_lp``). Nobody passes the windows: they come from the network when it carries them (``carry``), else
from the folder of the solve (``PyPSAService.solve_target_context``).

What is not placed is said, never dropped: ``result_notes`` reads the lines that ``apply`` keeps with the network.
A plan with such a line cannot show that a goal is reached.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import secrets
from collections.abc import Callable, Sequence

import numpy as np
import pandas as pd

__all__ = [
    "NOT_PLACED_KEY",
    "apply",
    "carry",
    "causes",
    "carry_from",
    "fingerprint_part",
    "lines_of_plan",
    "moved",
    "placed",
    "read_now",
    "result_notes",
    "stops_of",
    "study_note",
    "wrap_lp",
]

#: ``n.meta``: the lines about stops that this plan does not hold. Written anew by each ``apply``.
NOT_PLACED_KEY = "planned_stops_not_in_plan"
#: ``n.meta``: the windows a network carries with it (``carry``).
_CARRIED_KEY = "planned_stop_windows"
#: ``n.meta`` is saved with a network and comes in with an imported project, so both are taken only from this
#: process (``_own``): a file cannot bring a stop that no page shows.
_TOKEN = secrets.token_hex(16)
#: A saved line longer than this, or more lines than these, is not one of ``apply``.
_LINE_MAX, _LINES_MAX = 600, 3
#: ``n.meta``: what ``apply`` placed, ``{link: [the snapshots of its stops, as text]}``, until its undo.
_PLACED_KEY = "planned_stops_placed"
#: ``n.meta``: the fingerprint part of what the last ``apply`` read, until ``as_read`` takes it.
_READ_KEY = "planned_stops_read"
_AS_READ: contextvars.ContextVar = contextvars.ContextVar(
    "planned_stops_as_read", default=()
)
#: The rows of ``wrap_lp``, one block per unit: ``Planned-stop-<link>``.
ROW = "Planned-stop"

REPEATED = (
    "Planned stops of process units are not in this plan: its modelled hours stand for the whole year, so a stop has "
    "no dates in them. This is about {}. Sizes, energy and cost are those of a year without these stops."
)
NO_DATES = "Planned stops of process units are not in this plan: {} This is about {}."
UNREADABLE = "The saved planned stops cannot be read, so none of them is in this plan."
WHOLE_STEPS = "A time step that a planned stop touches is out in full in the plan, as the steps are longer than an hour."


def process_token() -> str:
    return _TOKEN


def adopt_token(token: str) -> None:
    """In a solve's own worker process: read what the parent put in ``n.meta``."""
    global _TOKEN
    _TOKEN = token


def _keep(n, key: str, value) -> None:
    n.meta[key] = {"by": _TOKEN, "value": value}


def _own(n, key: str):
    """What ``_keep`` wrote under ``key`` in this process; None for anything else."""
    kept = n.meta.get(key)
    if isinstance(kept, dict) and kept.get("by") == _TOKEN:
        return kept["value"]
    return None


def carry(n, windows: Sequence) -> None:
    """Give ``n`` the windows (``ram_inputs.Window``) to solve with, whatever folder its solve runs in; None: those
    of the folder again."""
    n.meta.pop(_CARRIED_KEY, None)
    if windows is not None:
        _keep(
            n,
            _CARRIED_KEY,
            [[w.component, int(w.start_h), int(w.end_h)] for w in windows],
        )


def carry_from(n, folder) -> None:
    """Give ``n`` the windows saved in ``folder`` as they are now: for a copy that is solved in another folder (a
    private study). A file that cannot be read is carried as that, so the plan says it."""
    from services.adequacy import ram_inputs as R

    n.meta.pop(_CARRIED_KEY, None)
    if not folder:
        return
    try:
        carry(n, R.load_windows(folder).windows)
    except R.RamInputError as why:
        _keep(n, _CARRIED_KEY, str(why))


def _folder():
    from services.pypsa_service import PyPSAService

    try:
        return getattr(PyPSAService.solve_target_context(), "storage_dir", None)
    except Exception:  # no context on this thread: nothing stored to read
        return None


def stops_of(n) -> dict:
    """``{process unit: [(start_h, end_h), ...]}`` of the windows ``n`` solves with. ``RamInputError`` when the saved
    file cannot be read."""
    from services.adequacy import ram_inputs as R

    units = R.process_units(n)
    if not units:
        return {}
    carried = _own(n, _CARRIED_KEY)
    if isinstance(carried, str):
        raise R.RamInputError("mw_unreadable", carried)
    if carried is not None:
        windows = [R.Window(c, a, z) for c, a, z in carried]
    else:
        folder = _folder()
        windows = R.load_windows(folder).windows if folder else ()
    return R.windows_map([w for w in windows if w.component in units])


def fingerprint_part(n, storage_dir) -> str | None:
    """What the plan's input fingerprint appends for the planned stops: None while no saved window names a process
    unit (every digest stays byte-identical), else these windows as JSON. Windows on other elements are not in it:
    the plan does not read them. A unit that stops being a process unit, or becomes one, changes it. A file that
    cannot be read hashes as that."""
    from services.adequacy import ram_inputs as R

    if (
        _AS_READ.get()
    ):  # a solve's own record: what its plan read, not the file as it is by now
        return _AS_READ.get()[0]
    if not storage_dir:
        return None
    units = R.process_units(n)
    if not units:
        return None
    try:
        windows = R.load_windows(storage_dir).windows
    except R.RamInputError as why:
        return _invalid(why)
    return _part(w for w in windows if w.component in units)


def _part(windows) -> str | None:
    mine = sorted((w.component, int(w.start_h), int(w.end_h)) for w in windows)
    return json.dumps(mine) if mine else None


def _invalid(why) -> str:
    return json.dumps({"invalid": str(why)})


def read_now(n, folder) -> dict | None:
    """What a study of ``n`` reads of the planned stops saved in ``folder``, for its record: the process units and
    ``fingerprint_part``. None where there is none to read. JSON-safe."""
    from services.adequacy import ram_inputs as R

    units = sorted(R.process_units(n)) if folder else []
    return {"units": units, "part": fingerprint_part(n, folder)} if units else None


def moved(folder, read) -> bool:
    """Whether the stops of the units in ``read`` (``read_now``) differ in ``folder`` now: a stop moved, added or
    deleted since a study read them. Windows on other elements do not count."""
    from services.adequacy import ram_inputs as R

    if read is None or folder is None:
        return False
    # The record is saved with the project, so it can come in with an imported one: what does not read as written
    # by ``read_now`` counts as moved.
    units = read.get("units") if isinstance(read, dict) else None
    if not (
        isinstance(folder, (str, os.PathLike))
        and isinstance(units, list)
        and all(isinstance(u, str) for u in units)
        and isinstance(read.get("part", 0), str | None)
    ):
        return True
    try:
        now = _part(w for w in R.load_windows(folder).windows if w.component in units)
    except R.RamInputError as why:
        now = _invalid(why)
    except (OSError, ValueError):  # a path that is no folder name
        return True
    return now != read["part"]


@contextlib.contextmanager
def as_read(n):
    """Inside, ``fingerprint_part`` is what the last ``apply`` on ``n`` read: a stop saved while the solve ran was
    not solved with, so the result must read as out of date."""
    token = _AS_READ.set((n.meta.pop(_READ_KEY),) if _READ_KEY in n.meta else ())
    try:
        yield
    finally:
        _AS_READ.reset(token)


def _names(units) -> str:
    return ", ".join(f"“{u}”" for u in sorted(units))


def _runs(mask: np.ndarray) -> list:
    """``[[first, one past the last], ...]`` of the True stretches of ``mask``."""
    edges = np.flatnonzero(
        np.diff(np.concatenate([[False], mask, [False]]).astype(int))
    )
    return [[int(a), int(z)] for a, z in zip(edges[::2], edges[1::2])]


def apply(n) -> Callable[[], None]:
    """Take every process unit of ``n`` out in the snapshots of its planned stops, for one solve. Returns the undo
    (idempotent). Call it after ``apply_energization`` and undo it before that."""
    from services.adequacy import ram_inputs as R
    from services.adequacy.maintenance import MaintenanceError

    n.meta.pop(NOT_PLACED_KEY, None)
    n.meta.pop(_PLACED_KEY, None)
    n.meta.pop(_READ_KEY, None)
    try:
        stops = stops_of(n)
        n.meta[_READ_KEY] = _part(
            R.Window(u, a, z) for u, spans in stops.items() for a, z in spans
        )
    except R.RamInputError as why:
        n.meta[_READ_KEY] = _invalid(why)
        n.meta[NOT_PLACED_KEY] = [UNREADABLE]
        return lambda: None
    if not stops:
        return lambda: None
    try:
        hoy, step, weighted = R._step_starts(
            n.snapshots, n.snapshot_weightings["generators"].to_numpy(dtype=float)
        )
    except MaintenanceError as why:
        n.meta[NOT_PLACED_KEY] = [NO_DATES.format(why, _names(stops))[:_LINE_MAX]]
        return lambda: None
    lines = []
    if weighted.any():
        lines.append(REPEATED.format(_names(stops)))
    saved: dict = {}
    held: dict = {}
    for link in sorted(stops):
        off = R.on_steps(stops[link], hoy, step) & ~weighted
        if not off.any():
            continue
        held[link] = [str(x) for x in n.snapshots[off]]
        for attr in ("p_max_pu", "p_min_pu"):
            frame = getattr(n.links_t, attr)
            saved[link, attr] = frame[link].copy() if link in frame.columns else None
            now = n.get_switchable_as_dense("Link", attr, inds=[link])[link].to_numpy(
                dtype=float
            )
            # 0 in the stop; outside it the series as it is, so a limit that is lower already stays.
            frame[link] = np.where(off, 0.0, now)
    if held:
        _keep(n, _PLACED_KEY, held)
        if (
            float(
                step[
                    np.any([_mask(n, labels) for labels in held.values()], axis=0)
                ].max()
            )
            > 1.0
        ):
            lines.append(WHOLE_STEPS)
    if lines:
        n.meta[NOT_PLACED_KEY] = [x[:_LINE_MAX] for x in lines]

    done = {"v": False}

    def undo() -> None:
        if done["v"]:
            return
        for (link, attr), before in saved.items():
            frame = getattr(n.links_t, attr)
            if before is not None:
                frame[link] = before
            elif link in frame.columns:
                setattr(n.links_t, attr, frame.drop(columns=[link]))
        n.meta.pop(_PLACED_KEY, None)
        done["v"] = True

    return undo


def _mask(n, labels) -> np.ndarray:
    """The snapshots of ``n`` among ``labels``. By label, not by position: a copy that holds only some of the
    snapshots (a window of the integer check) keeps each stop on its hours."""
    return pd.Index([str(x) for x in n.snapshots]).isin(labels)


def placed(n) -> dict:
    """``{link: (snapshots,) bool}`` of the stops ``apply`` holds in ``n`` now; empty after its undo."""
    return {
        link: _mask(n, labels) for link, labels in (_own(n, _PLACED_KEY) or {}).items()
    }


#: What an unsolvable plan says of each stop that was in it (GK A2 (14), Q2: refused, no row is relaxed).
MAY_BE_THE_CAUSE = (
    "The planned stop of “{}” from {} to {} was in this plan and may be why it has no solution: the unit is out in "
    "these hours. Check that a stock or another unit can cover them, and that the stop does not cut a running time "
    "or a ramp that the unit has to keep."
)


def causes(n) -> list[str]:
    """``MAY_BE_THE_CAUSE`` for each stop ``apply`` holds in ``n`` now: read before its undo, said if the solve
    then finds no plan."""
    out = []
    for link, off in sorted(placed(n).items()):
        for a, z in _runs(off):
            first, end = (
                x[-1] if isinstance(x, tuple) else x
                for x in (n.snapshots[a], n.snapshots[z - 1])
            )
            out.append(MAY_BE_THE_CAUSE.format(link, first, end))
    return out


def result_notes(n) -> list[str]:
    """What a result must say about planned stops that its plan does not hold (``apply``)."""
    lines = n.meta.get(NOT_PLACED_KEY)
    if lines is None:
        return []
    # Anything ``apply`` cannot have written still says "not placed", so that no goal reads as reached.
    if (
        isinstance(lines, list)
        and 0 < len(lines) <= _LINES_MAX
        and all(isinstance(x, str) and len(x) <= _LINE_MAX for x in lines)
    ):
        try:
            "".join(lines).encode("utf-8")
            return list(lines)
        except UnicodeEncodeError:
            pass
    return [UNREADABLE]


def lines_of_plan(n, folder) -> str | None:
    """The ``result_notes`` a plan of ``n`` in ``folder`` will carry for stops it cannot place, without a solve;
    None when it places them all. A stop rounded up to whole steps is placed."""
    if not folder:
        return None
    copy = n.copy()
    carry_from(copy, folder)
    apply(copy)
    return " ".join(x for x in result_notes(copy) if x != WHOLE_STEPS) or None


def study_note(n, folder) -> str | None:
    """The maintenance note of a study that solves the plan of ``n``: the stored windows it does not count (those of
    process units are in the plan), and what the plan says of stops it cannot place."""
    from services.adequacy import ram_inputs as R

    counted = R.maintenance_note(folder, R.process_units(n))
    return ". ".join(x for x in (counted, lines_of_plan(n, folder)) if x) or None


def status_rows(n, snapshots) -> None:
    """Hold each unit with on/off states off in its stop: status 0 in every snapshot of it, for the Link and for
    the stages it is built in."""
    stops = placed(n)
    var = (
        n.model.variables["Link-status"] if "Link-status" in n.model.variables else None
    )
    if var is None or not stops:
        return
    names = pd.Index(var.indexes["name"])
    at = pd.Index(var.indexes["snapshot"])
    for link, off in stops.items():
        members = [x for x in names if x == link or str(x).startswith(f"{link}@")]
        hours = np.flatnonzero(at.isin(n.snapshots[off]))
        if members and hours.size:
            n.model.add_constraints(
                var.sel(name=members).isel(snapshot=hours) == 0, name=f"{ROW}-{link}"
            )


def wrap_lp(network, user_fn):
    """Compose ``extra_functionality`` with ``status_rows``; ``user_fn`` itself when no process unit has on/off
    states. The rows are read when the model is built, so the order of ``apply`` and this call does not matter."""
    from services.solver.process_uc import committable_mask, process_mask

    links = network.links
    if not len(links) or not (committable_mask(links) & process_mask(links)).any():
        return user_fn

    def wrapper(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        status_rows(n, snapshots)

    return wrapper
