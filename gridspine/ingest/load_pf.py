"""
The power factor of a project's loads: what the project states, else a default by load kind (LOAD-PF-1).

One rule for everything that needs a load's reactive power, so that two load flows of one project never rest on
different loads. A reactive demand the project gives (``q_set``, a value or a profile) always wins; it is never
replaced by the default. A default is an assumption and is tagged so by the caller.

PyPSA gives every load ``q_set`` 0 and leaves an all-default column out of a saved network, so a 0 says nothing by
itself. It is read as stated where ``Q_SET_SOURCE`` has an entry for the load, or where another load of the network
has a reactive demand: whoever wrote that one gave this network its demands. A Link that draws power (an electrolyser,
a mill) has no reactive demand in PyPSA, so for it only ``default_load_pf`` applies.
"""

import numpy as np
import pandas as pd

from gridspine.ingest.campus import IT_LOAD

#: Power factor (lagging) of a load nobody gave one: the corrected value large sites aim for and grids ask of
#: them. Motors without compensation are lower, and so is a thyristor rectifier without filters. Sources:
#: ``.scratch/value-sources/load-pf-table.md``.
LOAD_PF = 0.95
#: The same for an IT load, whose power supplies correct theirs. Only for a load that is IT alone.
IT_LOAD_PF = 0.98
#: Column of ``n.loads`` that says who gave the reactive demand; empty: nobody did, or not recorded.
Q_SET_SOURCE = "q_set_source"


def default_load_pf(kind) -> float:
    """
    The assumed power factor of a load of ``kind`` (``ingest.campus.LOAD_KINDS``); a kind nobody stated, or one
    this code does not know, gets the common value.
    """
    return IT_LOAD_PF if kind == IT_LOAD else LOAD_PF


def stated_loads(n) -> pd.Series:
    """Per Load of ``n``: whether the project states its reactive demand (module docstring)."""
    q = n.get_switchable_as_dense("Load", "q_set")
    given = pd.Series(
        (q.fillna(0.0) != 0.0).any().reindex(n.loads.index, fill_value=False),
        dtype=bool,
    )
    if given.any():
        return pd.Series(True, index=n.loads.index)
    if Q_SET_SOURCE in n.loads:
        return n.loads[Q_SET_SOURCE].fillna("").astype(str).str.strip() != ""
    return given


def stated_load_pf(n) -> dict:
    """
    ``{load name: power factor}`` of the loads whose reactive demand the project states, at the load's peak MW
    (of several equal peaks, the one with the largest demand). Negative: leading. A load that never draws MW has
    none, so it is left out.
    """
    stated = stated_loads(n)
    p = n.get_switchable_as_dense("Load", "p_set")
    q = n.get_switchable_as_dense("Load", "q_set").fillna(0.0)
    out = {}
    for name in stated.index[stated]:
        peak = float(p[name].max())
        if not peak > 0:
            continue
        at_peak = q.loc[p[name] == peak, name]
        demand = float(at_peak.iloc[int(np.argmax(at_peak.abs().to_numpy()))])
        out[name] = float(
            np.copysign(peak / np.hypot(peak, demand), demand if demand else 1.0)
        )
    return out
