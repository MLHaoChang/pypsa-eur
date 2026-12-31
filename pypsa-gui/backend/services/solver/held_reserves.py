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
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Any

from services.solver import island as rows

#: ``{"state": one of these, "why": words or None}``. Dispatches from before this have none: nobody knows then.
META_KEY = "island_reserves"
HELD, NOT_HELD, OFF = "held", "not_held", "off"
#: The settings, not the sizes, are why they are not held.
WRONG_SETTINGS = "wrong_settings"

#: A campus run's copy of it, from the network the run was made of.
RUN_FILE = "island_reserves_kept.json"

#: Shown beside the island results that read such a dispatch.
NOT_HELD_TEXT = "These sizes can't keep the reserves for running without the grid, so the hours shown are run without them."
SETTINGS_TEXT = (
    "The hours shown are run without the reserves for running without the grid."
)
#: The same two beside the cost of the plan.
NOT_HELD_COST = "The sizes can't keep the reserves for running without the grid, so this cost is without them and can look too low."
SETTINGS_COST = "This cost is without the reserves for running without the grid."
UNKNOWN_TEXT = (
    "It is not known whether these hours keep the reserves for running without the grid. Run the optimisation again, "
    "then the grid study."
)
SWITCH = "“Island limits in the optimisation” (Solver settings › Off-grid constraints, in Expert)"

INFEASIBLE = ("infeasible", "infeasible_or_unbounded")
#: A sentence names this many plans.
NAMED = 5
#: MWh of load; under it is what a solver leaves of a zero.
SHED_MWH = 1e-3

_ANOTHER = "Add a generator or a battery, or let the optimisation choose a size"
NO_PLAN = (
    f"No way to run these sizes serves every load and keeps the reserves. {_ANOTHER}"
)
LESS_SHED = f"With the reserves, less of the load is served. {_ANOTHER}"
CUTS_TOO = ". The frequency cuts you applied can be the cause: take them back in Grid study (Expert) to check"
#: Behind ``other_frequency``, which ends with the limits to enter.
WHERE = " in the Island block of Grid study (Expert), and run the optimisation again"
#: Behind a limit named by a refusal, which stops at the first.
FIRST_FOUND = ". Other limits can fail too"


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
        return _without(n, attempt, say, why + WHERE, WRONG_SETTINGS)
    from services.solver.built_rings import _results_stay

    try:
        with _results_stay(n):
            with _holding(n, settings):
                ended = attempt()
            if ended[1] in INFEASIBLE:
                raise _NotKept
    except rows.CannotHold as exc:
        from services.integrated_design.normal_operation import plain_reason

        told = str(exc)
        cut = CUTS_TOO if told.startswith("Island-cut-") else ""
        return _without(n, attempt, say, plain_reason(told) + FIRST_FOUND + cut)
    except rows.IslandRefusal as exc:
        # Such a solve ran before there were held reserves, and not every reason can be put right in the settings.
        raise rows.IslandRefusal(f"{str(exc).rstrip('. ')}. {SWITCH} switches them off.") from exc  # fmt: skip
    except _NotKept:
        return _without(n, attempt, say, _no_plan(n))  # fmt: skip
    if "limit" in str(ended[1]):
        say(f"This solve kept the reserves for running without the grid, which takes longer. {SWITCH} switches them off.")  # fmt: skip
    if not _ok(ended):
        return ended
    # A plan in hand when the time was up gets no second solve either.
    shed = _shed(n) if ended[1] == "optimal" else 0.0
    if shed > SHED_MWH and (better := _serves_more_without(n, attempt, shed)):
        return _not_held(n, better, say, LESS_SHED)
    _mark(n, HELD)
    kept = (
        "Every size is fixed. The plan keeps the reserves for running without the grid"
    )
    facts = getattr(n, "_island_facts", None)
    if fuel := rows.fuel_shortfall(facts):
        say(f"{kept}, but not the fuel: {fuel}.")
    elif assumed := rows.fuel_if_assumed(facts):
        say(f"{kept}. Fuel: {assumed}")
    else:
        say(f"{kept}.")
    return ended


def _to_hold(n, cfg) -> dict | None:
    """The settings to hold this solve to; None where the rows are off, size the site, or are held already."""
    if (
        not getattr(cfg, "island_constraints", False)
        or getattr(cfg, "mode", "lopf") != "lopf"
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


def _without(n, attempt, say, why: str, state: str = NOT_HELD) -> tuple[str, str]:
    """As before there were held reserves. The reserves are named only where this solve ends well: else they weren't the
    cause."""
    ended = attempt()
    return _not_held(n, ended, say, why, state) if _ok(ended) else ended


def _not_held(n, ended, say, why: str, state: str = NOT_HELD) -> tuple[str, str]:
    _mark(n, state, why)
    say(said(n.meta))
    return ended


def _no_plan(n) -> str:
    fuel = rows.fuel_level_words(getattr(n, "_island_facts", None))
    return NO_PLAN + (f". {fuel.rstrip('.')}" if fuel else "") + (CUTS_TOO if _cuts_applied(n) else "")  # fmt: skip


def _cuts_applied(n) -> bool:
    facts = getattr(n, "_island_facts", None) or {}
    return bool((facts.get("cuts") or {}).get("applied"))


def _serves_more_without(n, attempt, shed: float) -> tuple[str, str] | None:
    """Solves again without the rows and gives how that ended, where it serves more load. Else the first result stays,
    and None."""
    from services.solver.built_rings import _results_stay

    reserve = n.meta.get(rows.RESERVE_META)
    facts = getattr(n, "_island_facts", None)
    try:
        with _results_stay(n):
            ended = attempt()
            if not _ok(ended) or _shed(n) > shed - SHED_MWH:
                raise _NotKept
    except _NotKept:
        if reserve is not None:
            n.meta[rows.RESERVE_META] = reserve
        n._island_facts = facts
        return None
    return ended


def _ok(ended: tuple[str, str]) -> bool:
    return ended[0] in ("ok", "optimal")


def _shed(n) -> float:
    """The load not served, in MWh as the solve weighs its hours."""
    from services.adequacy.slack import involuntary_slack_mask

    names = n.generators.index[involuntary_slack_mask(n.generators)]
    p = n.generators_t.p.reindex(columns=names, fill_value=0.0)
    return float(p.sum(axis=1).mul(n.snapshot_weightings["generators"]).sum())


def _mark(n, state: str, why: str | None = None) -> None:
    n.meta[META_KEY] = {"state": state, "why": why}


def switched_off(n) -> None:
    """The solve that starts now holds none, because the project doesn't ask for them."""
    _mark(n, OFF)


def flow_solved(n) -> None:
    """A power flow has written the dispatch anew: whether that one keeps them, nobody knows."""
    n.meta.pop(META_KEY, None)
    n.meta.pop(rows.RESERVE_META, None)


def state(n) -> str | None:
    """How the dispatch in ``n`` stands to them, for a study that puts it beside others; None: nobody knows."""
    mark = (getattr(n, "meta", None) or {}).get(META_KEY)
    how = mark.get("state") if isinstance(mark, Mapping) else None
    return how if isinstance(how, str) else None  # a project file can hold anything


def said_of_costs(plans: Iterable[tuple[str, str | None]]) -> str | None:
    """What stands beside the costs of solved ``plans``, each a name and its ``state``, where only some keep them."""
    plans = list(plans)
    without = [(name, how) for name, how in plans if how != HELD]
    if len(without) in (0, len(plans)):
        return None
    one = len(without) == 1
    named = ", ".join(f"“{name}”" for name, _ in without[:NAMED])
    more = f" and {len(without) - NAMED} more" if len(without) > NAMED else ""
    text = (
        "Compare these costs with care: only some of these plans keep the reserves for running without the grid, and "
        f"keeping them costs money. {'Plan' if one else 'Plans'} without the reserves: {named}{more}."
    )
    if any(how != NOT_HELD for _, how in without):
        return text  # the sizes aren't why, or nobody knows
    return text + (
        " Its sizes can't keep them, so it can look too cheap."
        if one
        else " Their sizes can't keep them, so they can look too cheap."
    )


def said(meta: Any) -> str | None:
    """What stands beside an island result of a dispatch whose ``n.meta`` this is; None where there is nothing to say:
    the reserves are held, or the project does not ask for them."""
    mark = meta.get(META_KEY) if isinstance(meta, Mapping) else None
    state = mark.get("state") if isinstance(mark, Mapping) else None
    if state in (HELD, OFF):
        return None
    if state not in (NOT_HELD, WRONG_SETTINGS):
        return UNKNOWN_TEXT
    return _with_reason(NOT_HELD_TEXT if state == NOT_HELD else SETTINGS_TEXT, mark)


def _with_reason(text: str, mark: Mapping) -> str:
    why = mark.get("why")
    if not isinstance(why, str) or not why:
        return text
    why = why.encode("utf-8", "replace").decode()  # a project file brings it along
    return f"{text} Why: {why[:1].upper()}{why[1:600].rstrip('. ')}."


def said_in_short(told: str, where: str) -> str:
    """``told`` for a table below the one, ``where``, that has it in full."""
    if told == UNKNOWN_TEXT:
        return f"It is not known whether the hours judged here keep the reserves for running without the grid: see “{where}” above."
    return f"The hours judged here are run without the reserves for running without the grid. Why: see “{where}” above."


def said_of_run(run_dir) -> str | None:
    """``said`` for the campus run in ``run_dir``."""
    return said({META_KEY: _of_run(run_dir)})


def _of_run(run_dir) -> Any:
    try:
        return json.loads((run_dir / RUN_FILE).read_text())
    except (OSError, ValueError, RecursionError):
        return None


def said_of_solve(n) -> str | None:
    """What stands beside the result of the project's own solve: nothing where nobody asked for the reserves."""
    text = {NOT_HELD: NOT_HELD_COST, WRONG_SETTINGS: SETTINGS_COST}.get(state(n))
    return text and _with_reason(text, n.meta[META_KEY])


def time_unchecked(run_dir, scenarios: Iterable[str]) -> str | None:
    """What a campus run leaves open, so that it is no "pass": how long the site runs without the grid. Only the
    reserves in the plan hold that time, and in the campus check only what follows a restart from the UPS (E4)."""
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config

    try:
        if "outage" in json.loads((run_dir / "campus_freq_summary.json").read_text()):
            return None  # the run checks it itself (``gridspine.static.outage_check``)
    except (OSError, ValueError, TypeError):
        pass
    mark = _of_run(run_dir)
    held = isinstance(mark, Mapping) and mark.get("state") == HELD
    if held or "ups_bridged" in scenarios:
        return None
    try:
        island = load_island_config(run_dir / SIDECAR_NAME) or {}
    except (OSError, ValueError, RecursionError):
        island = {}  # the sentence stands without the hours
    asked = (island.get("requirements") or {}).get("values") or {}

    def hours(name: str) -> str:
        return f"the {asked[name]:g} h asked" if asked.get(name) else "the time asked"

    told = f"whether the site can run without the grid for {hours('sustained_h')}"
    if asked.get("fuel_autonomy_h"):
        told += f", and whether its fuel lasts for {hours('fuel_autonomy_h')},"
    told += " is not checked"
    # Elsewhere the sizes, or a run again, are what helps, and the note beside this one says so.
    if isinstance(mark, Mapping) and mark.get("state") == OFF:
        told += f". To have the time checked, switch on {SWITCH}, then run the optimisation and this check again"
    if asked.get("fuel_autonomy_h"):
        told += ". This check does not look at the fuel; Readiness › Grid readiness says what is known about it"
    return told


def reaches(n, cfg) -> bool:
    """For ``solve_rules``: whether a plan from before this could be another one now."""
    if getattr(cfg, "fixed_sizes", "off") != "off":
        return bool(getattr(cfg, "island_constraints", False))
    return _to_hold(n, cfg) is not None
