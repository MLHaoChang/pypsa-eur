# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What the reliability stage hands to planning, worked out from one network: the firm floor and the block derates
(``adequacy.ram_exchange``), with the stage record and the table that hold them. A "Three futures" copy
(``bundle_chain``) and the project's own reliability study (``study_record``) both take it from here.

``exchange`` reads the network it is given and writes nothing.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field

from services.study_chain import record as R

logger = logging.getLogger(__name__)

#: Planning repeats the reason as its note, so each starts with NO_FLOOR_HELD (UX (48) on #2690).
NO_FLOOR_HELD = "No firm floor is held"
NO_DIAGRAM = f"{NO_FLOOR_HELD}: there is no reliability diagram for this network."
NO_FLOOR = (
    f"{NO_FLOOR_HELD}: every unit in the diagram would have to be assumed out "
    "to meet the goal."
)
NEEDS_DIAGRAM = (
    "The diagram needs one bus marked “Critical bus”, with a load on it and one source that feeds it. "
    "Set that in the bus's properties, then run the optimisation and the study again."
)
NEEDS_DIAGRAM_THEN = (
    "In every investment period the diagram needs one bus marked “Critical bus”, with a load on it and one source that "
    "feeds it. Check the build years and lifetimes, then run the optimisation and the study again."
)
LOWER_GOAL = "Set a less strict goal, then run the study again."
NEEDS_OUTAGE_DATA = (
    "Enter failure rates and repair times for the machines without failure data, then run the optimisation and the "
    "study again. Or set a less strict goal and run the study again."
)


class NothingHeld(Exception):
    """There is no floor to hand on: the ``reason`` in one sentence, and what the record of a skipped stage keeps."""

    def __init__(
        self,
        reason: str,
        by_period: dict | None,
        counted: dict,
        next_step: str = NEEDS_DIAGRAM,
        missed: str | None = None,
    ):
        super().__init__(reason)
        #: ``counted``: ``record_stage``'s arguments that say what the diagram counted.
        self.reason, self.by_period, self.counted = reason, by_period, counted
        #: The diagram's own word on the goal in the periods that have one. The project's own study gives its verdict.
        self.missed = missed
        #: What the user can do about it, and whether that changes the network.
        self.next_step, self.network_edit = next_step, next_step != LOWER_GOAL


@dataclass
class Exchange:
    #: The table's content, without the notes on what the diagram leaves out.
    table: dict
    #: ``record_stage``'s arguments that come from the exchange.
    record: dict
    #: The diagram of each period.
    models: Mapping = field(repr=False, default_factory=dict)


def _no_floor_in(refused: Mapping) -> str:
    """The reason naming every period that refuses the firm floor, and the units whose missing outage data caused
    it."""
    from services.adequacy import ram_exchange as X
    from services.reports.evidence import _and

    said = []
    for p, why in refused.items():
        rest = str(why)[len(X.FLEET_ALL_OUT) :].strip()
        said.append(f"{p} {rest}" if rest else str(p))
    return (
        f"{NO_FLOOR_HELD}: in {_and(said)}, every unit in the diagram "
        "would have to be assumed out to meet the goal."
    )


def _what_helps(refusals) -> str:
    """The next step where every unit counts as out: failure data where a refusal names units without."""
    named = any("no outage data for " in str(why) for why in refusals)
    return NEEDS_OUTAGE_DATA if named else LOWER_GOAL


def exchange(n, target: float, artefact_id: str, run_id: str) -> Exchange:
    """The exchange of ``n`` for the availability ``target``. NothingHeld when it has no diagram or no floor;
    ValueError or RamExchangeError when it cannot be built."""
    from services.adequacy import ram_exchange as X
    from services.adequacy.activity import period_blocks
    from services.adequacy.energization import has_flat_schedule
    from services.adequacy.rbd import (
        PeriodDiagramError,
        has_limited_branch,
        period_rbds,
    )
    from services.reports.evidence import _and
    from services.study_chain import availability as AV

    scheduled, limited = has_flat_schedule(n), has_limited_branch(n)
    counted = {"schedule_counted": scheduled, "limits_counted": limited}
    labels = [b[0] for b in period_blocks(n.snapshots)]
    try:
        models = period_rbds(n)
    except PeriodDiagramError as exc:
        logger.info("no reliability diagram: %s", exc)
        years = _and([str(p) for p in exc.causes])
        raise NothingHeld(
            f"{NO_FLOOR_HELD}: there is no reliability diagram for {years}.",
            AV.undrawn_periods(labels, exc.models, exc.causes, target=target),
            counted,
            NEEDS_DIAGRAM_THEN,
            AV.missed_beside_a_gap(exc.models, exc.causes, target),
        ) from exc
    except ValueError as exc:
        # The cause is for the log, never the note (UX (48) on #2690, 1).
        logger.info("no reliability diagram: %s", exc)
        listed = None
        if labels != ["ALL"]:  # a staged network with no critical load at all
            listed = AV.undrawn_periods(labels, {}, ())
        raise NothingHeld(NO_DIAGRAM, listed, counted) from exc
    ex = X.constraints_out_by_period(n, models, target, artefact_id)
    by_period = X.by_period(ex)
    if by_period is not None and ex["floor"]["refused"]:
        logger.info("no firm floor: %s", ex["floor"]["refused"])
        raise NothingHeld(
            _no_floor_in(ex["floor"]["refused_periods"]),
            by_period,
            counted,
            _what_helps(ex["floor"]["refused_periods"].values()),
        )
    if ex["floor"]["refused"]:
        # No floor can be handed on: never done without its floor (GK A (53) on #2690, 2).
        refused = str(ex["floor"]["refused"])
        logger.info("no firm floor: %s", refused)
        # The units with no outage data are a cause the user can act on.
        head = " (no outage data for "
        rest = refused[len(X.FLEET_ALL_OUT) :]
        reason = NO_FLOOR
        if rest.startswith(head) and rest.endswith(")"):
            reason += f" There is no outage data for {rest[len(head) : -1]}."
        raise NothingHeld(reason, None, counted, _what_helps([refused]))
    return Exchange(
        table={
            "artefact_id": artefact_id,
            "run_id": run_id,
            "target_availability": target,
            "floor": ex["floor"],
            "check": ex["check"],
            "rows": ex["rows"],
            **({"by_period": by_period} if by_period is not None else {}),
            **({R.SCHEDULE_KEY: True} if scheduled else {}),
            **({R.LIMITS_KEY: True} if limited else {}),
            "basis_note": X.basis_note(models.values()),
        },
        record={
            "constraints_out": ex["rows"],
            "by_period": by_period,
            **counted,
        },
        models=models,
    )


def not_modelled(project_dir) -> tuple[list[dict], dict]:
    """What the diagram leaves out of the project's own reliability inputs, common-cause groups (DC chain 72 1b) and
    maintenance windows (2b): as assumptions of the record and as fields of the table. Named, never ignored."""
    from services.adequacy.ram_inputs import (
        maintenance_note,
        mw_note_field,
        not_modelled_note,
        note_field,
    )

    groups, windows = not_modelled_note(project_dir), maintenance_note(project_dir)
    return (
        [
            {"item": note, "provenance": "assumed", "moves_result": True}
            for note in (groups, windows)
            if note
        ],
        {**note_field(groups), **mw_note_field(windows)},
    )
