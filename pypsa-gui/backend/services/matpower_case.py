"""What one MATPOWER case holds of a network: the exporter writes it, the assistant's read-back checks it."""

from __future__ import annotations


def operating_point(n) -> tuple:
    """(hour, P of each load, Q of each load, size of each generator).

    A case file holds one moment: the hour with the highest load, at the sizes the solve chose. The hour
    is None for a network without loads or snapshots, which gives the entered values."""
    load = n.get_switchable_as_dense("Load", "p_set")
    hour = load.sum(axis=1).idxmax() if len(load.columns) and len(load) else None
    p = n.loads.p_set if hour is None else load.loc[hour]
    q = (
        n.loads.q_set
        if hour is None
        else n.get_switchable_as_dense("Load", "q_set").loc[hour]
    )
    size = n.generators.p_nom
    if n.is_solved:
        size = size.where(
            ~n.generators.p_nom_extendable.astype(bool), n.generators.p_nom_opt
        )
    return hour, p, q, size
