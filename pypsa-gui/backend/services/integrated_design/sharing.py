# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Equal units share the work. An optimisation puts the output on whichever of several equal units it likes, so one engine
or battery runs high and its loss, or its own current, is the case that fails. This moves no energy between groups: in
every hour the sum of a group stays what the solve found, so does the running cost.

- Equal engines share equally over the smallest number that keeps the room on the grid import and each one's minimum
  load, and never over fewer than the solve had running.
- Equal grid-forming batteries all run at the same share of their rating, the charge of each period included.

Equal: the same bus, sizes, costs, efficiencies, limits in every hour and electrical data. A group that cannot be shared
in this way, or whose sharing would not keep a limit of the units, is left as solved.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping

import numpy as np
import pandas as pd

#: MW under which a unit stands still.
STILL_MW = 1e-4
_TOL = 1e-6
#: What makes running one more engine, or starting it, cost something or tie its hours together: such a group is left.
_TIES = ("start_up_cost", "shut_down_cost", "stand_by_cost", "min_up_time", "min_down_time")  # fmt: skip
#: Columns of a unit that say which one it is, not what it is.
_OWN = ("name", "p_nom_opt", "status")


def share(
    n,
    units: Mapping[str, Mapping] | None,
    room: tuple = (),
    committed: tuple = (),
    campus: Mapping | None = None,
) -> tuple[int, tuple[str, ...]]:
    """Share the work of the equal units of the solved ``n``, in place. ``units``: the electrical data of the units, by
    name, as in the settings for running without the grid. ``campus``: the entries of the units in the campus description
    drafted of the site, by name. ``room``: the parts the solve kept on the grid import.
    ``committed``: the engines the solve committed with the minimum load of their electrical data.

    Returns the number of hours in which a battery charged while one equal to it discharged (shared, each does both),
    and the names of the batteries of the groups where that happened."""
    units, campus = units or {}, campus or {}
    #: What is known of a unit beside the network: a value counts, not where it was taken from.
    data = {
        x: (
            {k: v for k, v in units.get(x, {}).items() if k != "sources"},
            campus.get(x, {}),
        )
        for x in {*units, *campus}
    }
    for names in _groups(n, "Generator", data):
        _engines(n, names, units.get(names[0], {}), room, names[0] in committed)
    mixed = pd.Series(False, index=n.snapshots)
    both: list[str] = []
    for names in _groups(n, "StorageUnit", data):
        if str(units.get(names[0], {}).get("control", "")).startswith("gfm"):
            hours = _batteries(n, names)
            mixed |= hours
            both += names if hours.any() else []
    return int(mixed.sum()), tuple(both)


def _groups(n, component: str, data: Mapping) -> list[list[str]]:
    """The names of the units of ``component`` that are equal, two or more to a group."""
    static = n.components[component].static
    dynamic = n.components[component].dynamic
    inputs = n.components[component].defaults
    given = [a for a in inputs.index if inputs.at[a, "status"].startswith("Input")]
    groups: dict = {}
    for name in static.index:
        row = static.loc[name]
        if not row.get("active", True):
            continue
        key = [repr(row[a]) for a in static.columns if a in given and a not in _OWN]
        key += [
            f"{a}={dynamic[a][name].to_numpy(dtype=float).round(9).tolist()}"
            for a in given
            if a in dynamic and name in dynamic[a]
        ]
        key.append(json.dumps(data.get(str(name)), sort_keys=True, default=str))
        groups.setdefault(tuple(key), []).append(str(name))
    return [x for x in groups.values() if len(x) > 1]


def _engines(n, names: list[str], data: Mapping, room: tuple, committed: bool) -> None:
    g = n.generators.loc[names[0]]
    if any(float(g.get(a, 0.0) or 0.0) for a in _TIES):
        return
    if math.isfinite(float(g.get("e_sum_max", math.inf))) or math.isfinite(
        float(g.get("e_sum_min", -math.inf))
    ):
        return  # each unit has its own energy to use up
    p = n.generators_t.p.reindex(columns=names, fill_value=0.0)
    total = p.sum(axis=1)
    p_nom = float(n.generators.at[names[0], "p_nom_opt"] or g["p_nom"])
    p_max = n.get_switchable_as_dense("Generator", "p_max_pu")[names[0]] * p_nom
    p_min = _minimum(n, names[0], data, committed) * p_nom
    at_least = (p > STILL_MW).sum(axis=1)
    headroom = _headroom(n, names, room)
    new = p.copy()
    for t in n.snapshots[(total > STILL_MW).to_numpy()]:
        most = min(p_max[t], headroom[t])
        if most <= STILL_MW:
            continue
        k = max(math.ceil(total[t] / most - _TOL), int(at_least[t]), 1)
        if k > len(names) or total[t] / k < p_min[t] - _TOL:
            continue
        # Those that ran keep running: no engine is started that need not be.
        order = sorted(names, key=lambda x: (p.at[t, x] <= STILL_MW, names.index(x)))
        new.loc[t] = 0.0
        new.loc[t, order[:k]] = total[t] / k
    if not _ramps_hold(n, g, new, p_nom):
        return
    n.generators_t.p[names] = new[names]
    status = n.generators_t.get("status")
    if bool(g.get("committable", False)) and status is not None and set(names) <= set(status.columns):  # fmt: skip
        status[names] = (new > STILL_MW).astype(float)


def _minimum(n, name: str, data: Mapping, committed: bool) -> pd.Series:
    """The minimum load of an engine per unit, by hour, as the one that held in the solve: for a committed engine the
    one of its electrical data, else the larger of that and the project's."""
    own = n.get_switchable_as_dense("Generator", "p_min_pu")[name]
    stated = data.get("values", {}).get("p_min_pu")
    if stated is None:
        return own
    if committed:
        return pd.Series(float(stated), index=own.index)
    return own.clip(lower=float(stated))


def _headroom(n, names: list[str], room: tuple) -> pd.Series:
    """What one of ``names`` can put out by hour with the grid import able to take it over."""
    from services.solver import import_room

    out = pd.Series(np.inf, index=n.snapshots)
    for part in room:
        for f in part.sources:
            if f.name != names[0]:
                continue
            carried = import_room.carried(n, part)[f.name]
            imported = carried - n.generators_t.p[f.name] * f.share
            out = ((part.limit - imported) / f.share).fillna(np.inf)
    return out


def _ramps_hold(n, g, new: pd.DataFrame, p_nom: float) -> bool:
    for attr, sign in (("ramp_limit_up", 1.0), ("ramp_limit_down", -1.0)):
        limit = g.get(attr)
        if limit is None or pd.isna(limit):
            continue
        if (sign * new.diff().iloc[1:] > float(limit) * p_nom + _TOL).to_numpy().any():
            return False
    return True


def _batteries(n, names: list[str]) -> pd.Series:
    """All of ``names`` alike in every hour: each series the average of theirs. Equal units with equal charge at the
    start keep every limit of theirs that way, and cost no more. Returns the hours in which one charged while another
    discharged."""
    s = n.storage_units.loc[names]
    mixed = pd.Series(False, index=n.snapshots)
    if not s["cyclic_state_of_charge"].all() and s["state_of_charge_initial"].nunique() > 1:  # fmt: skip
        return mixed
    charging, discharging = (n.storage_units_t[a].reindex(index=n.snapshots, columns=names, fill_value=0.0) > STILL_MW for a in ("p_store", "p_dispatch"))  # fmt: skip
    mixed = charging.any(axis=1) & discharging.any(axis=1)
    for frame in n.storage_units_t.values():
        if set(names) <= set(frame.columns) and not frame.empty:
            have = frame[names]
            mean = have.mean(axis=1)
            frame[names] = np.repeat(mean.to_numpy()[:, None], len(names), axis=1)
    return mixed
