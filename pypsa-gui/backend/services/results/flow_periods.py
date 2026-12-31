# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""What a reader of the AC power flow has to know when the flow ran per investment period (issue 43, STAGED-AC-1).

Such a flow leaves a part that does not stand in a period at 0 MW and 0 Mvar, and a period that was refused empty.
A reader that took those as figures would show a line that is not built as lightly loaded, and a plan with a period
missing as a pass. This module is the one place that says which part stands in which snapshot (the flow's own rule,
`adequacy.activity.active_mask`), which periods have no result, and the words for both.
"""

from __future__ import annotations

import pandas as pd

from services.adequacy.activity import active_mask
from services.period_utils import has_stages, is_multi_period
from services.solver.pf_stages import BY_PERIOD

#: What a part reads in a period in which it does not stand.
NOT_IN_SERVICE = "not in service"


def by_period(n) -> bool:
    """Whether the flow stored with ``n`` ran once per investment period."""
    return bool(n.meta.get(BY_PERIOD)) and is_multi_period(n) and has_stages(n)


def _periods(index) -> list:
    return list(dict.fromkeys(index.get_level_values(0)))


def standing(n, component: str, index=None) -> pd.DataFrame:
    """Per snapshot of ``index`` and part of ``component``: whether the part stands in that snapshot's period.
    All true when the flow did not run per period."""
    index = n.snapshots if index is None else index
    names = n.c[component].static.index
    out = pd.DataFrame(True, index=index, columns=names)
    if not by_period(n) or not len(names):
        return out
    level = index.get_level_values(0)
    for period in _periods(index):
        mask = active_mask(n, component, int(period)).reindex(names, fill_value=False)
        out.loc[level == period, :] = mask.to_numpy(bool)
    return out


def buses_standing(n, index=None) -> pd.DataFrame:
    """The same for the buses: a bus stands where a part on it stands. The flow gives the others no voltage."""
    index = n.snapshots if index is None else index
    out = pd.DataFrame(True, index=index, columns=n.buses.index)
    if not by_period(n):
        return out
    level = index.get_level_values(0)
    for period in _periods(index):
        used: set = set()
        for c in n.components:
            static = c.static
            if c.name in ("Bus", "SubNetwork") or static.empty or "active" not in static:
                continue
            on = static[active_mask(n, c.name, int(period)).reindex(static.index, fill_value=False).to_numpy(bool)]
            for column in on.columns[on.columns.str.fullmatch(r"bus\d*")]:
                used.update(on[column])
        out.loc[level == period, :] = n.buses.index.isin(list(used))
    return out


def missing(notes) -> list[dict]:
    """``{"period", "reason"}`` of each period that was not calculated, from the flow's checked notes
    (`stored_flow.notes`)."""
    periods = (notes or {}).get("periods") or []
    return [{"period": one["period"], "reason": one["refused"]} for one in periods if one.get("refused")]


def named(periods) -> str:
    """``2030``, ``2030 and 2040``, ``2030, 2040 and 2050``."""
    names = [str(p) for p in periods]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def without(notes) -> str | None:
    """``without 2030``: what stands beside a total when a period has no result; None when every period has one."""
    gone = [one["period"] for one in missing(notes)]
    return f"without {named(gone)}" if gone else None


def not_calculated(notes) -> list[str]:
    """One sentence per period that was not calculated, with the flow's reason."""
    return [f"Period {one['period']} was not calculated: {one['reason']}" for one in missing(notes)]
