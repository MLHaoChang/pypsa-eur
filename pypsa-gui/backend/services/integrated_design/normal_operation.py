# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What a set of units does when nothing fails: whether the site serves every load, what a year of running costs, and
whether the set holds the project's own rule for running without the grid.

The project's own optimisation runs on a private copy in which every size is fixed, with the files of the run's private
folder. The rule for running without the grid sizes the site in the project's solve; with fixed sizes it would be
skipped there, so it is checked on its own (``island_survival``).
"""

from __future__ import annotations

import copy
import dataclasses
import logging
import math
import queue
import re
from collections.abc import Mapping
from dataclasses import dataclass

from services.integrated_design import contracts as C
from services.integrated_design.search import Stopped

logger = logging.getLogger(__name__)

NO_REASON = "It gave no reason."

#: MWh that count as lost load; under it is what a solver leaves of a zero.
SHED = 1e-3
INFEASIBLE = ("infeasible", "infeasible_or_unbounded")
ISLAND = "without_grid"


@dataclass(frozen=True)
class Normal:
    """``running_eur``: the running cost a year, None where there is no dispatch. ``wear_eur``: what of it is the wear of
    battery cells, None where that cannot be read. ``solved``: the network with it."""

    state: str
    reason: str | None = None
    running_eur: float | None = None
    wear_eur: float | None = 0.0
    solved: object = None
    #: What the check before the solve refused, in its words.
    refused: str | None = None


def dispatch(n, cfg, folder, *, island: bool = False, stop=None) -> Normal:
    """The dispatch of ``n``, whose sizes are all fixed. ``n`` is changed. ``island``: held to the project's rule for
    running without the grid, when it has one; its settings are in ``folder``. ``stop``: the event that ends the solve
    under way, which then raises ``search.Stopped``."""
    from services.adequacy.front import _objective_years
    from services.adequacy.sweep import _solve_once
    from services.pypsa_service import PyPSAService
    from services.solver import battery_wear

    own = dataclasses.replace(
        cfg,
        run_ac_pf_after_lopf=False,
        island_constraints=island and cfg.island_constraints,
        design_goal=None,
    )
    ctx = PyPSAService.build_context()
    ctx.storage_dir, ctx.network = str(folder), n
    ctx.solver_state["solver_config"] = own
    told: dict = {}
    log: queue.SimpleQueue = queue.SimpleQueue()
    try:
        with PyPSAService.solving_context(ctx):
            _solve_once(own, n, ctx.mutation_lock, log, told, stop)
    except Exception:  # noqa: BLE001 - one set that cannot be solved must not lose the others
        if stop is not None and stop.is_set():
            raise Stopped from None
        logger.exception("integrated design: a dispatch raised")
        return Normal(C.NOT_SOLVED, "The optimisation stopped on an internal error.")
    if stop is not None and stop.is_set():
        raise Stopped
    word = str(told.get("_condition") or told.get("_status") or "failed")
    if word in INFEASIBLE:
        why = "The site cannot run with these units when nothing fails: some load is not served, or a rule of the project is broken."
        return Normal(C.NOT_SERVED, why)
    if word == "validation_failed":
        why = _first_refusal(log)
        return Normal(C.NOT_SOLVED, f"The site was not calculated. {why}", refused=why)
    if not word.startswith("optimal"):
        return Normal(
            C.NOT_SOLVED, f"The optimisation ended without an answer: {word}."
        )
    lost = told.get("last_lost_load") or {}
    shed = float(lost.get("lost_load_total_mwh") or 0.0)
    if shed > SHED:
        return Normal(
            C.NOT_SERVED, f"{shed:,.0f} MWh of load are not served when nothing fails."
        )
    years = _objective_years(n)
    wear = None
    if not battery_wear.unreadable(n):
        wear = math.fsum(x["objective_eur"] for x in battery_wear.charged(n)) / years
    return Normal(C.SERVED, None, float(n.objective) / years, wear, n)


def _first_refusal(log) -> str:
    """The first thing the check before a solve found wrong."""
    while not log.empty():
        found = re.fullmatch(
            r"\[VALIDATION\] ERROR: (.*) \[\w+\]", str(log.get()), re.S
        )
        if found:
            return f"{found[1].rstrip('.')}."
    return NO_REASON


def island_of(island: Mapping, members: Mapping[str, tuple[str, ...]], units: C.UnitSet) -> dict:  # fmt: skip
    """The project's settings for running without the grid, with each built unit in the place of the one on offer."""
    out = copy.deepcopy(dict(island))
    there = {cid: members[cid][:k] for cid, k in units.counts.items()}
    for cid in members:
        settings = out["units"].pop(cid, None)
        if settings is not None:
            out["units"].update(
                {name: copy.deepcopy(settings) for name in there.get(cid, ())}
            )
    needs = out["requirements"]
    if "ride_through_storage" in needs:
        needs["ride_through_storage"] = [
            name
            for x in needs["ride_through_storage"]
            for name in (there.get(x, ()) if x in members else (x,))
        ]
    return out


def holds_island(normal: Normal, island: Mapping) -> C.LimitCheck:
    """Whether the set can run without the grid as the project asks."""
    from services.adequacy.island_survival import FAILS, SURVIVES, survival

    if normal.solved is None:
        return C.LimitCheck(
            ISLAND, C.NOT_JUDGED, "The set has no dispatch to check it on."
        )
    found = survival(normal.solved, island)
    if found["state"] == SURVIVES:
        return C.LimitCheck(ISLAND, C.HELD)
    state = C.BROKEN if found["state"] == FAILS else C.NOT_JUDGED
    return C.LimitCheck(ISLAND, state, found["reason"] or "no reason was given")
