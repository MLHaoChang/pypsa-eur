# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The network of each stage of a plan built in stages, for the reliability diagram and
the failure table (E4-55): the stage's own load, and only what stands in that stage."""

from __future__ import annotations

from typing import NamedTuple

_CLASSES = {
    "generators": "Generator",
    "links": "Link",
    "lines": "Line",
    "transformers": "Transformer",
    "storage_units": "StorageUnit",
    "stores": "Store",
    "loads": "Load",
}
#: The components whose size may grow by stage (``activity.vintage_breakdown``).
_SIZED = {
    "generators": ("p_nom", "p_nom_opt"),
    "links": ("p_nom", "p_nom_opt"),
    "storage_units": ("p_nom", "p_nom_opt"),
    "stores": ("e_nom", "e_nom_opt"),
}


def stage_networks(n) -> list[tuple[int | str, float, object]]:
    """``[(stage, years it stands for, its network), ...]``; empty for a plan with one
    stage. ``n`` is only read. A row that is not there in the stage is left out; one that
    grows by stage has the stage's size (``activity``, the rule the simulation uses)."""
    from services.adequacy.activity import ActivityContext, period_blocks

    blocks = period_blocks(n.snapshots)
    if len(blocks) < 2:
        return []
    weights = n.investment_period_weightings
    out = []
    contexts = {c: ActivityContext(n, c, blocks) for c in _CLASSES}
    sizes = {
        c: {
            name: contexts[c].capacity_by_period(name, row)
            for name, row in getattr(n, c).iterrows()
        }
        for c in _SIZED
    }
    for i, (stage, start, end) in enumerate(blocks):
        net = n.copy()
        net.set_snapshots(n.snapshots[start:end])
        for comp, cls in _CLASSES.items():
            gone = [
                x
                for x in getattr(net, comp).index
                if not contexts[comp].is_active(x, stage)
            ]
            for name, by_stage in sizes.get(comp, {}).items():
                grows = max(by_stage) - min(by_stage) > 1e-9 and name not in gone
                if grows or (name in gone and by_stage[i] > 0.0):
                    getattr(net, comp).loc[name, list(_SIZED[comp])] = by_stage[i]
            gone = [
                x
                for x in gone
                if not sizes.get(comp, {}).get(x, [0.0] * len(blocks))[i] > 0.0
            ]
            if gone:
                net.remove(cls, gone)
        years = float(weights["years"].get(stage, 1.0)) if "years" in weights else 1.0
        out.append((stage, years, net))
    return out


class Judged(NamedTuple):
    """The diagram an availability goal is held against."""

    model: object
    #: The period it is of; None for a plan with one stage.
    period: int | str | None = None
    #: Why reaching the goal in ``period`` doesn't say that every period reaches it.
    undecided: str | None = None
    #: ``(period, its diagram)`` for each period that has one; empty for one stage.
    periods: tuple = ()
    #: The worst diagram with every generator as one unit, where ``model`` splits any
    #: (``verdict``); None otherwise.
    as_one: object = None


#: Why a goal that only one of the two ways of counting reaches isn't decided (GK A2 on E6-23).
JOINT_FAILURES = (
    "The result depends on how often several units of one generator fail together, "
    "and that isn't counted yet."
)


def judged(n, model, units=None) -> Judged:
    """The diagram of the period with the most hours down: a plan reaches a goal only
    when every period does (STAGE-GOAL-1). ``model``, the diagram of the whole plan
    ``n``, takes everything that is ever built at the highest load of any period; it
    stands for a plan with one stage. ``units``: as ``rbd.template_rbd`` took them for
    ``model``."""
    from services.adequacy import rbd

    def worst(units) -> tuple:
        found, gaps = [], []
        for stage, _, net in stage_networks(n):
            try:
                of_stage = rbd.template_rbd(net, units=units)
            except ValueError as exc:
                gaps.append(
                    f"{stage} has no reliability diagram. {rbd.plain_refusal(exc)}"
                )
                continue
            found.append((rbd.availability(of_stage.root), stage, of_stage))
        return found, gaps

    found, gaps = worst(units)
    as_one = None
    if any(
        c.asset
        for m in (model, *(m for *_, m in found))
        for c in rbd.components(m.root)
    ):
        single = worst(None)[0]
        as_one = min(single, key=lambda x: x[0])[2] if single else rbd.template_rbd(n)
    why = f"The goal is not decided: {' '.join(gaps)}" if gaps else None
    if not found:
        return Judged(model, undecided=why, as_one=as_one)
    _, stage, of_stage = min(found, key=lambda x: x[0])
    return Judged(of_stage, stage, why, tuple((p, m) for _, p, m in found), as_one)
