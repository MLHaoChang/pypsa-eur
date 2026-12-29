# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
A solve in which every size is fixed keeps the reserves for running without the grid, where these sizes can
(FIXED-RESERVES-1). ``island.dispatch_only`` says when the rows size nothing; here such a solve is held to them all the
same, with ``island.HELD_ATTR``. Where the sizes can't hold them, one more solve runs without, as before, and
``n.meta[META_KEY]`` says so to everyone who reads the dispatch, also from the saved file.

Not for a re-solve of a study (``island.OPERATIONAL_ATTR``), and not where the caller holds the rows itself.
"""

from __future__ import annotations

import contextlib
import json
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from services.solver import island as rows

#: ``{"state": one of STATES, "why": words or None, "rows": the rows known not to fit}``. Dispatches from before this
#: have none: nobody knows then.
META_KEY = "island_reserves"
HELD, NOT_HELD, OFF = STATES = ("held", "not_held", "off")

#: A campus run's copy of it, from the network the run was made of.
RUN_FILE = "island_reserves_kept.json"

#: Shown beside every island result that reads such a dispatch.
NOT_HELD_TEXT = "These sizes can't keep the reserves for running without the grid. The hours shown are run without them."
UNKNOWN_TEXT = "It is not known whether this dispatch keeps the reserves for running without the grid."
SWITCH = "“Island limits in the optimisation” in the solver settings"

INFEASIBLE = ("infeasible", "infeasible_or_unbounded")
#: MWh of load; under it is what a solver leaves of a zero.
SHED_MWH = 1e-3

NO_PLAN = "no way to run serves every load and keeps them"
CUTS_TOO = ". The frequency cuts that were applied are among them, and can be the cause"
LESS_SHED = "with them, more load is not served"


class _NotKept(Exception):
    """This solve's result is not the one to keep."""


def solve(
    n, cfg, attempt: Callable[[], tuple[str, str]], say: Callable[[str], None]
) -> tuple[str, str]:
    """``attempt()``, with the reserves held where every size is fixed. It solves ``n`` once and gives how that ended.
    Runs it again without them only where the reserves can be the cause."""
    if getattr(n, rows.OPERATIONAL_ATTR, False) or not getattr(
        cfg, "island_constraints", False
    ):
        return attempt()
    n.meta.pop(META_KEY, None)
    settings = _to_hold(n, cfg)
    if settings is None:
        ended = attempt()
        if _ok(ended):
            _mark(n, HELD)
        return ended
    if why := rows.other_frequency(settings, settings.get("f_hz", rows.F0_HZ)):
        return _without(n, attempt, say, why)
    from services.solver.built_rings import _results_stay

    try:
        with _results_stay(n):
            with _holding(n, settings):
                ended = attempt()
            if ended[1] in INFEASIBLE:
                raise _NotKept
    except rows.CannotHold as exc:
        return _without(n, attempt, say, rows.refused_row(str(exc)), exc.rows)
    except _NotKept:
        return _without(
            n, attempt, say, NO_PLAN + (CUTS_TOO if settings.get("cuts") else "")
        )
    if not _ok(ended):
        if "limit" in str(ended[1]):
            say(f"This solve kept the reserves for running without the grid, which takes longer. {SWITCH} switches them off.")  # fmt: skip
        return ended
    shed = _shed(n)
    if shed > SHED_MWH and _serves_more_without(n, attempt, shed):
        _mark(n, NOT_HELD, LESS_SHED)
        say(f"{NOT_HELD_TEXT} Why: {LESS_SHED}.")
    else:
        _mark(n, HELD)
        say("Every size is fixed. The dispatch keeps the reserves for running without the grid.")  # fmt: skip
    return ended


def _to_hold(n, cfg) -> dict | None:
    """The settings to hold this solve to; None where the rows are off, size the site, or are held already."""
    if (
        not getattr(cfg, "island_constraints", False)
        or getattr(cfg, "mode", "lopf") != "lopf"
        or getattr(n, rows.HELD_ATTR, None) is not None
    ):
        return None
    settings = rows._settings_of(n)
    return settings if settings and rows.dispatch_only(n, settings) else None


@contextlib.contextmanager
def _holding(n, settings: Mapping) -> Iterator[None]:
    setattr(n, rows.HELD_ATTR, settings)
    # Which units this solve switches on and off was settled before it, and stays.
    if not getattr(n, rows.FIXED_DESIGN_ATTR, None):
        setattr(n, rows.UNCOMMITTED_ATTR, True)
    try:
        yield
    finally:
        for name in (rows.HELD_ATTR, rows.UNCOMMITTED_ATTR):
            if hasattr(n, name):
                delattr(n, name)


def _without(n, attempt, say, why: str, broken=()) -> tuple[str, str]:
    """As before there were held reserves. The reserves are named only where this solve ends well: else they weren't the
    cause."""
    ended = attempt()
    if _ok(ended):
        _mark(n, NOT_HELD, why, broken)
        say(f"{NOT_HELD_TEXT} Why: {why.rstrip('. ')}.")
    return ended


def _serves_more_without(n, attempt, shed: float) -> bool:
    """Solves again without the rows, and keeps that only where it serves more load."""
    from services.solver.built_rings import _results_stay

    kept = {k: n.meta[k] for k in (rows.RESERVE_META,) if k in n.meta}
    facts = getattr(n, "_island_facts", None)
    try:
        with _results_stay(n):
            if not _ok(attempt()) or _shed(n) > shed - SHED_MWH:
                raise _NotKept
    except _NotKept:
        n.meta.update(kept)
        n._island_facts = facts
        return False
    return True


def _ok(ended: tuple[str, str]) -> bool:
    return ended[0] in ("ok", "optimal")


def _shed(n) -> float:
    """The load not served, in MWh as the solve weighs its hours."""
    from services.solver.assumptions import INVOLUNTARY_SLACK_CARRIER

    names = n.generators.index[n.generators.carrier == INVOLUNTARY_SLACK_CARRIER]
    p = n.generators_t.p.reindex(columns=names, fill_value=0.0)
    return float(p.sum(axis=1).mul(n.snapshot_weightings["generators"]).sum())


def _mark(n, state: str, why: str | None = None, broken=()) -> None:
    n.meta[META_KEY] = {"state": state, "why": why, "rows": list(broken)}


def switched_off(n) -> None:
    """The solve that starts now holds none, because the project doesn't ask for them."""
    _mark(n, OFF)


def said(meta: Any) -> str | None:
    """What stands beside an island result of a dispatch whose ``n.meta`` this is; None where there is nothing to say:
    the reserves are held, or the project does not ask for them."""
    mark = meta.get(META_KEY) if isinstance(meta, Mapping) else None
    state = mark.get("state") if isinstance(mark, Mapping) else None
    if state in (HELD, OFF):
        return None
    if state != NOT_HELD:
        return UNKNOWN_TEXT
    why = mark.get("why")
    return f"{NOT_HELD_TEXT} Why: {why[:300].rstrip('. ')}." if isinstance(why, str) and why else NOT_HELD_TEXT  # fmt: skip


def said_of_run(run_dir) -> str | None:
    """``said`` for the campus run in ``run_dir``."""
    try:
        mark = json.loads((run_dir / RUN_FILE).read_text())
    except (OSError, ValueError):
        mark = None
    return said({META_KEY: mark})


def reaches(n, cfg) -> bool:
    """For ``solve_rules``: whether a plan from before this could be another one now."""
    if getattr(cfg, "fixed_sizes", "off") != "off":
        return bool(getattr(cfg, "island_constraints", False))
    return _to_hold(n, cfg) is not None
