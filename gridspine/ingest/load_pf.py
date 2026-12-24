"""
The power factor of a project's loads: what the project states, else a default by load kind (LOAD-PF-1).

One rule for everything that needs a load's reactive power, so that two load flows of one project never rest on
different loads. A reactive demand the project gives (``q_set``, a value or a profile) always wins; it is never
replaced by the default. A default is an assumption and is tagged so by the caller.

PyPSA gives every load ``q_set`` 0 and leaves an all-default column out of a saved network, so a 0 says nothing by
itself. It is stated only where ``Q_SET_SOURCE`` has an entry for that load. Another load's demand does not count: a
demand typed on one load must not move the others to power factor 1. An importer that reads demands from a file says so
in that column. A Link that draws power (an electrolyser,
a mill) has no reactive demand in PyPSA, so for it only ``default_load_pf`` applies.
"""

import math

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
#: Hours at or below this share of a load's peak MW say nothing about its power factor.
PART_LOAD_FROM = 0.1
#: A demand up to this share of the load's peak MW is rounding, not a demand.
ROUNDING = 0.001
#: Two power factors closer than this are the same one.
PF_SAME = 1e-6
DEMAND_COLUMNS = ["p_mw", "q_mvar", "pf", "pf_lowest", "q_leading_mvar"]


def default_load_pf(kind) -> float:
    """
    The assumed power factor of a load of ``kind`` (``ingest.campus.LOAD_KINDS``); a kind nobody stated, or one
    this code does not know, gets the common value.
    """
    return IT_LOAD_PF if kind == IT_LOAD else LOAD_PF


def stated_loads(n) -> pd.Series:
    """Per Load of ``n``: whether the project states its reactive demand (module docstring)."""
    q = n.get_switchable_as_dense("Load", "q_set").fillna(0.0)
    given = (q != 0.0).any().reindex(n.loads.index, fill_value=False).astype(bool)
    if Q_SET_SOURCE in n.loads:
        given |= n.loads[Q_SET_SOURCE].fillna("").astype(str).str.strip() != ""
    return given


def stated_demands(n) -> pd.DataFrame:
    """
    The loads whose reactive demand the project states, by name; a load that never draws MW is left out.

    ``p_mw``, ``q_mvar``, ``pf``: at the load's peak MW (of several equal peaks, the hour with the most Mvar). ``pf``
    is negative for a leading demand. ``pf_lowest``: the lowest lagging power factor of its hours above
    ``PART_LOAD_FROM`` of the peak, below ``pf`` where the Mvar do not follow the MW. ``q_leading_mvar``: the largest
    leading demand of any hour, 0 up to ``ROUNDING`` of the peak MW.
    """
    stated = stated_loads(n)
    p_all = n.get_switchable_as_dense("Load", "p_set")
    q_all = n.get_switchable_as_dense("Load", "q_set").fillna(0.0)
    rows = {}
    for name in stated.index[stated]:
        p, q = p_all[name].astype(float), q_all[name].astype(float)
        peak = float(p.max())
        if not peak > 0:
            continue
        q = q.where(q.abs() > ROUNDING * peak, 0.0)
        at_peak = q[p == peak]
        demand = float(at_peak.max() if (at_peak >= 0).any() else at_peak.min())
        drawn = p > PART_LOAD_FROM * peak
        rows[str(name)] = {
            "p_mw": peak,
            "q_mvar": demand,
            "pf": math.copysign(peak / math.hypot(peak, demand), demand or 1.0),
            "pf_lowest": float((p / np.hypot(p, q.clip(lower=0.0)))[drawn].min()),
            "q_leading_mvar": max(float(-q.min()), 0.0),
        }
    return pd.DataFrame.from_dict(rows, orient="index", columns=DEMAND_COLUMNS)


def left_out_mvar(n, name, pf) -> float:
    """The largest Mvar of any hour that load ``name`` states above what the constant power factor ``pf`` gives it."""
    p = n.get_switchable_as_dense("Load", "p_set", inds=[name])[name]
    q = n.get_switchable_as_dense("Load", "q_set", inds=[name]).fillna(0.0)[name]
    return max(float((q - p.clip(lower=0.0) * math.tan(math.acos(pf))).max()), 0.0)
