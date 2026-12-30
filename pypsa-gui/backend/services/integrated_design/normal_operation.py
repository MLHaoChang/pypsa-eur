# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What a set of units does when nothing fails: whether the site serves every load, what a year of running costs, and
whether the set holds the project's own rule for running without the grid.

The project's own optimisation runs on a private copy in which every size is fixed, with the files of the run's private
folder. The rule for running without the grid sizes the site in the project's solve, which skips it where nothing can be
sized; here the dispatch is held to it all the same, as it says what the generators and batteries keep in reserve. A set
that cannot keep it gets the dispatch without it, and the reason. Whether a set holds the rule is ``island_survival``'s.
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
    #: The solver's own word for how it ended, where there is no dispatch.
    ended: str = ""
    #: Why this dispatch does not keep the project's rule for running without the grid, None where it does or was not
    #: asked to. ``impossible``: no dispatch of these units keeps it; else nobody knows.
    without_rule: str | None = None
    impossible: bool = False


def dispatch(n, cfg, folder, *, island: Mapping | None = None, stop=None) -> Normal:
    """The dispatch of ``n``, whose sizes are all fixed. ``n`` is changed; the result is in ``solved``. ``island``: the
    settings for running without the grid, for this set; the dispatch is held to them where the project's optimisation
    is. ``stop``: the event that ends the solve under way, which then raises ``search.Stopped``."""
    if island is None or not cfg.island_constraints:
        return _dispatch(n, cfg, folder, False, stop)
    from services.solver import island as rows

    held = n.copy()
    try:
        setattr(held, rows.HELD_ATTR, {**island, "f_hz": rows.campus_f_hz(folder)})
    except rows.IslandRefusal as exc:
        found = Normal(C.NOT_SOLVED, ended=f"{_REFUSED}{exc}")
    else:
        found = _dispatch(held, cfg, folder, True, stop)
        delattr(held, rows.HELD_ATTR)
    if found.state == C.SERVED or found.refused:
        return found
    # Whether it is the rule or the site itself, the dispatch without the rule tells.
    plain = _dispatch(n, cfg, folder, False, stop)
    if plain.solved is None:
        return plain
    why, impossible = _not_kept(found)
    return dataclasses.replace(plain, without_rule=why, impossible=impossible)


#: How the solve's word starts when the rows of the rule could not be built.
_REFUSED = "island_refused: "
#: A limit that these units fall short of, as the rows of the rule say it: which, and by how much.
_SHORT = re.compile(r"^(.+?): short by ([0-9.e+-]+)", re.S)
_MORE_OR_SMALLER = "Add a generator, or switch the load on in smaller blocks"
_ANOTHER = "Add a generator or a battery"
#: The start of a row, what one of its shortfall is, the unit, what happens on the site, and what helps. The row of the
#: rate of change counts twice the inertia.
_LIMITS = (
    ("RoCoF on the largest pickup block", 0.5, "MWs", "When the largest block of load is switched on, the frequency changes too fast: the generators have too little inertia", _MORE_OR_SMALLER),
    ("genset pickup blocks", 1, "MW", "The generators cannot take on the largest block of load at once", _MORE_OR_SMALLER),
    ("quasi-steady-state frequency", 1, "MW", "After the largest block of load is switched on, the generators cannot hold the frequency", _MORE_OR_SMALLER),
    ("grid-forming MVA in the steady island", 1, "MVA", "Without the grid, the units that can hold the voltage are too small for the critical load", _ANOTHER),
    ("seamless islanding needs grid-forming MVA", 1, "MVA", "At the moment the grid is lost, the running units that can hold the voltage are too small for the critical load", _ANOTHER),
    ("battery ", 1, "MWh", "The energy stored in a battery at the start leaves too little reserve", "Change its energy at the start, or add a battery"),
    ("Island-n1-up", 1, "MW", "When one unit fails, the others have too little power in reserve", _ANOTHER),
    ("Island-n1-down", 1, "MW", "When one unit fails, the others cannot reduce their power enough", "Add a battery"),
    ("Island-e2-up", 1, "MW", "When the largest load is switched on, too little power is in reserve", _ANOTHER),
    ("Island-e5-up", 1, "MW", "When the solar output is lost, too little power is in reserve", _ANOTHER),
    ("Island-headroom-up", 1, "MW", "When the grid is lost, too little power is in reserve", _ANOTHER),
    ("Island-headroom-down", 1, "MW", "When the grid is lost, the units cannot reduce their power enough", "Add a battery"),
    ("Island-ups-bridge", 1, "MWh", "A backup battery stores too little to carry its load until the generators run", "Give it more energy"),
    ("Island-gfm-bridge", 1, "MWh", "The batteries store too little to carry the load until the generators run", "Add a battery"),
    ("Island-energy", 1, "MWh", "The batteries store too little to carry the load for as long as asked", _ANOTHER),
    ("Island-soc-room", 1, "MWh", "When the grid is lost, the batteries have too little room for the surplus", "Add a battery"),
)  # fmt: skip


def plain_reason(told: str) -> str:
    """Why the rule cannot be kept, or not be read, in the user's words. ``told``: the reason of ``solver.island``, with
    its own names, which only go to the log."""
    from services.adequacy.front import guided_refusal, refusal_line
    from services.integrated_design import words as W

    if short := _SHORT.match(told):
        row, much = short[1], float(short[2])
        for start, one, unit, what, helps in _LIMITS:
            if row.startswith(start):
                return f"{what} ({W._plain(float(f'{much * one:.3g}'))} {unit} short). {helps}"
        logger.info("integrated design: a limit without words of its own: %s", told)
        return (
            f"These units do not meet a limit for running without the grid. {_ANOTHER}"
        )
    logger.info("integrated design: the rule for running without the grid: %s", told)
    lead, link = guided_refusal(refusal_line(f"{_REFUSED}{told}"))
    # The pages of the design call these settings by one name.
    lead = lead.replace(
        "Island requirements:", "Settings for running without the grid:"
    )
    return f"{lead} {link['label']}" if link else lead.rstrip(".")


def _not_kept(found: Normal) -> tuple[str, bool]:
    """Why the dispatch with the rule gave no answer, and whether that shows that these units cannot keep it."""
    if found.state == C.NOT_SERVED:
        return "No way to run these units serves every load and keeps the reserve for running without the grid", True  # fmt: skip
    if not found.ended.startswith(_REFUSED):
        return "The optimisation that keeps a reserve for running without the grid ended without an answer", False  # fmt: skip
    told = found.ended.removeprefix(_REFUSED)
    return plain_reason(told), _SHORT.match(told) is not None


def _dispatch(n, cfg, folder, rule: bool, stop) -> Normal:
    """One solve of ``n``. ``rule``: with the settings for running without the grid that ``n`` carries."""
    from services.adequacy.front import _objective_years
    from services.adequacy.sweep import _solve_once
    from services.pypsa_service import PyPSAService
    from services.solver import battery_wear

    own = dataclasses.replace(
        cfg,
        run_ac_pf_after_lopf=False,
        island_constraints=rule,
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
            C.NOT_SOLVED,
            f"The optimisation ended without an answer: {word}.",
            ended=word,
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


def other_frequency(island: Mapping, f_hz: float) -> str | None:
    """Why nothing can be judged against the frequency limits in ``island``: they do not lie around the frequency of the
    site. None where they do."""
    for limits in island["requirements"]["frequency_limits"].values():
        low, high = limits["values"]["f_min_hz"], limits["values"]["f_max_hz"]
        if not low < f_hz < high:
            return (
                f"the frequency limits for running without the grid, {low:g} to {high:g} Hz, are for another frequency than "
                f"the {f_hz:g} Hz of the site. Enter limits for {f_hz:g} Hz"
            )
    return None


#: What the running cost of a set that does not keep the rule leaves out.
NO_RESERVE = (
    "The running cost of this set leaves the reserve for running without the grid out"
)


def holds_island(normal: Normal, island: Mapping, folder) -> C.LimitCheck:
    """Whether the set can run without the grid as the project asks. ``folder``: the project's, whose campus file says at
    which frequency."""
    from services.adequacy.island_survival import FAILS, SURVIVES, survival
    from services.solver.island import IslandRefusal, campus_f_hz

    if normal.solved is None:
        return C.LimitCheck(
            ISLAND, C.NOT_JUDGED, "The set has no dispatch to check it on."
        )
    try:
        island = {**island, "f_hz": campus_f_hz(folder)}
    except IslandRefusal as exc:
        return C.LimitCheck(ISLAND, C.NOT_JUDGED, plain_reason(str(exc)))
    kept = f". {NO_RESERVE}" if normal.without_rule else ""
    if why := other_frequency(island, island["f_hz"]):
        return C.LimitCheck(ISLAND, C.NOT_JUDGED, f"{why}{kept}")
    if normal.without_rule:
        state = C.BROKEN if normal.impossible else C.NOT_JUDGED
        return C.LimitCheck(ISLAND, state, f"{normal.without_rule}{kept}")
    found = survival(normal.solved, island)
    if found["state"] == SURVIVES:
        return C.LimitCheck(ISLAND, C.HELD)
    state = C.BROKEN if found["state"] == FAILS else C.NOT_JUDGED
    return C.LimitCheck(ISLAND, state, found["reason"] or "no reason was given")
