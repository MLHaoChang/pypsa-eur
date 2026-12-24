# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The network of each stage of a plan built in stages, for the reliability diagram and
the failure table (E4-55): the stage's own load, and only what stands in that stage."""

from __future__ import annotations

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


def goal_undecided(n, model) -> str | None:
    """Why ``model``, one diagram of the whole plan ``n``, can't decide an availability
    goal, or None when it can: a unit in it does not stand, or not at its full size, in
    the period with the highest critical load (GK A2 on E4-55)."""
    from services.adequacy import rbd

    stages = stage_networks(n)
    if not stages:
        return None
    peaks = []
    for stage, _, net in stages:
        try:
            peak = rbd.template_rbd(net).assumptions["critical_peak_mw"]
        except ValueError as exc:
            return (
                f"The goal is not decided: {stage} has no reliability diagram of its own. "
                f"{rbd.plain_refusal(exc)}"
            )
        peaks.append((stage, net, float(peak)))
    top = max(p for _, _, p in peaks)
    in_diagram = {c.name for c in rbd.components(model.root)}
    missing: dict = {}
    for stage, net, peak in peaks:
        if peak < top * (1.0 - 1e-9):
            continue
        for comp in _CLASSES:
            here = getattr(net, comp)
            for name, row in getattr(n, comp).iterrows():
                if name not in in_diagram or name in missing:
                    continue
                if name not in here.index:
                    missing[name] = stage
                elif comp in _SIZED:
                    nom, opt = _SIZED[comp]
                    col = opt if bool(row[f"{nom}_extendable"]) else nom
                    if here.at[name, col] < row[col] * (1.0 - 1e-6) - 1e-6:
                        missing[name] = stage
    if not missing:
        return None
    units = ", ".join(f"{name} ({stage})" for name, stage in missing.items())
    return (
        "The goal is not decided: the diagram counts equipment that does not stand, or "
        f"not at its full size, in a period with the highest critical load: {units}. "
        "The failure table has a diagram for each period."
    )
