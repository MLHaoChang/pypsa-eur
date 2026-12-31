# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""What a reader of the AC power flow has to know when the flow ran per investment period (issue 43, STAGED-AC-1).

Such a flow leaves a part that does not stand in a period at 0 MW and 0 Mvar, and a period that was refused empty.
A reader that took those as figures would show a line that is not built as lightly loaded, and a plan with a period
missing as a pass. This module is the one place that says which part stood in which snapshot, which periods have
no result, and the words for both. It reads the record that the flow stores with the network (`pf_stages._record`),
after a solve and after a flow alone, so an edit of a build year after the flow changes nothing here.
"""

from __future__ import annotations

import pandas as pd

from services.solver import pf_stages
from services.solver.pf_stages import BY_PERIOD

#: What a part reads in a period in which it does not stand.
NOT_IN_SERVICE = "not in service"


def by_period(n) -> bool:
    """Whether the flow stored with ``n`` ran once per investment period."""
    return bool(n.meta.get(BY_PERIOD)) and pf_stages.periods(n) is not None


def record(n) -> dict | None:
    """The flow's own record of its periods (`pf_stages._record`), stored with the network after a solve and after
    a flow alone. Whole or not at all: None when it is missing or cannot be read, which every reader takes as
    "not known", never as "every period calculated"."""
    stored = n.meta.get(BY_PERIOD)
    if not isinstance(stored, dict) or not isinstance(stored.get("out"), dict):
        return None
    if not isinstance(stored.get("alone"), bool):
        return None
    periods = stored.get("periods")
    if not isinstance(periods, list) or not periods:
        return None
    for one in periods:
        if (
            not isinstance(one, dict)
            or isinstance(one.get("period"), bool)
            or not isinstance(one.get("period"), int)
        ):
            return None
        if not (
            one.get("refused") is None
            or (isinstance(one["refused"], str) and one["refused"])
        ):
            return None
        if not all(
            isinstance(one.get(key), int) and one[key] >= 0
            for key in ("snapshots", "unconverged")
        ):
            return None
        if not isinstance(one.get("slacks"), list) or not all(
            isinstance(s, dict) for s in one["slacks"]
        ):
            return None
    for parts in stored["out"].values():
        if not isinstance(parts, dict) or not all(
            isinstance(names, list) for names in parts.values()
        ):
            return None
    # The record is of this network's periods, each with its snapshots and what was out: one that lacks a period
    # (or is of fewer snapshots, or of a network that has since got another period) does not say "all calculated".
    mine = pf_stages.periods(n)
    if mine is None or [(one["period"], one["snapshots"]) for one in periods] != [
        (period, len(hours)) for period, hours in mine
    ]:
        return None
    if set(stored["out"]) != {str(period) for period, _hours in mine}:
        return None
    return stored


def _periods(index) -> list:
    return list(dict.fromkeys(index.get_level_values(0)))


def _out(n, component: str, index, names) -> pd.DataFrame:
    stored = record(n) if by_period(n) else None
    table = pd.DataFrame(True, index=index, columns=names)
    if stored is None or not len(names):
        return table
    level = index.get_level_values(0)
    for period in _periods(index):
        gone = stored["out"].get(str(int(period)), {}).get(component, [])
        table.loc[level == period, :] = ~names.astype(str).isin(gone)
    return table


def standing(n, component: str, index=None) -> pd.DataFrame:
    """Per snapshot of ``index`` and part of ``component``: whether the part was in service in that snapshot's
    period, as the flow recorded it (out of its years, or switched off). All true when the flow did not run per
    period."""
    return _out(
        n,
        component,
        n.snapshots if index is None else index,
        n.c[component].static.index,
    )


def buses_standing(n, index=None) -> pd.DataFrame:
    """The same for the buses: a bus stands where a part on it stands. The flow gives the others no voltage."""
    return _out(n, "Bus", n.snapshots if index is None else index, n.buses.index)


#: The parts whose loading, power or voltage a page shows.
SHOWN = (
    "Line",
    "Transformer",
    "Link",
    "Generator",
    "StorageUnit",
    "Store",
    "Load",
    "Bus",
)
#: Beside a total when the record of a per-period flow cannot be read: nothing says every period is in it.
UNKNOWN = "the periods that were calculated are not recorded"


def out_of_service(n) -> dict | None:
    """``{period: {component: [names]}}`` of the parts and buses that were out in a period, for the pages; None
    when the flow did not run per period or left no record."""
    stored = record(n) if by_period(n) else None
    if stored is None:
        return None
    out = {
        period: {
            c: list(map(str, names))
            for c, names in parts.items()
            if c in SHOWN and names
        }
        for period, parts in stored["out"].items()
    }
    return {period: parts for period, parts in out.items() if parts}


def missing(n) -> list[dict] | None:
    """``{"period", "reason"}`` of each period that was not calculated. None when the record does not say."""
    stored = record(n)
    if stored is None:
        return None
    return [
        {"period": one["period"], "reason": one["refused"]}
        for one in stored["periods"]
        if one["refused"]
    ]


def unconverged(n) -> list[dict] | None:
    """``{"period", "snapshots", "of", "first"}`` of each calculated period with snapshots that did not converge."""
    stored = record(n)
    if stored is None:
        return None
    return [
        {
            "period": one["period"],
            "snapshots": one["unconverged"],
            "of": one["snapshots"],
            "first": one.get("first_unconverged"),
        }
        for one in stored["periods"]
        if not one["refused"] and one["unconverged"]
    ]


def over_size(n) -> list[dict] | None:
    """``{"period", "generator", "bus"}`` where the unit that balanced a period gave more than its size, or the
    flow wrote no figure for it: not known is not within its size."""
    stored = record(n)
    if stored is None:
        return None
    return [
        {
            "period": one["period"],
            "generator": slack.get("generator"),
            "bus": slack.get("bus"),
        }
        for one in stored["periods"]
        for slack in one["slacks"]
        if slack.get("over_size") is not False
    ]


def named(periods) -> str:
    """``2030``, ``2030 and 2040``, ``2030, 2040 and 2050``."""
    names = [str(p) for p in periods]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def without(n) -> str | None:
    """``without 2030``: what stands beside a total when a period has no result; None when every period has one."""
    gone = missing(n)
    if gone is None:
        return UNKNOWN
    return f"without {named([one['period'] for one in gone])}" if gone else None


def not_calculated(n) -> list[str]:
    """One sentence per period that has no whole result, with the flow's reason."""
    gone, failed = missing(n), unconverged(n)
    if gone is None:
        return [f"Investment periods: {UNKNOWN}."]
    return [
        f"Period {one['period']} was not calculated: {one['reason']}" for one in gone
    ] + [
        f"Period {one['period']} did not converge in {one['snapshots']} of {one['of']} snapshots"
        + (f", the first at {one['first']}." if one["first"] else ".")
        for one in failed
    ]


FAIL, NOT_JUDGED, PASS = "fail", "not judged", "pass"


def status(n, broken: bool) -> str:
    """The status of the whole plan for one check of the flow: a limit broken in a calculated period is a failure;
    otherwise the plan is not judged while a period has no result, has snapshots that did not converge, was
    balanced beyond a unit's size, or the record does not say; else it passes. fail > not judged > pass."""
    if broken:
        return FAIL
    if not by_period(n):
        return PASS
    if missing(n) is None or missing(n) or unconverged(n) or over_size(n):
        return NOT_JUDGED
    return PASS


def summary(n) -> dict:
    """What every reader of a per-period flow carries beside its figures."""
    return {
        "not_calculated": missing(n),
        "unconverged": unconverged(n),
        "over_size": over_size(n),
        "without": without(n),
    }


def partial(n) -> dict | None:
    """For a run of the flow alone on a project built in stages whose periods do not all have a whole result: the
    summary that every answer of that run carries. None for every other run. After a flow alone the network's own
    tables are the flow's, and a period without a result is empty there: a reader that summed them would show 0.

    Whether the flow ran alone is the flow's own record, not the settings, which change without a run. A record
    that cannot be read does not say whose tables these are, so it counts as such a run."""
    # No mark of a flow per period: a flow stored before that, which is not shown at all (`counted_every_period`).
    if not by_period(n):
        return None
    stored = record(n)
    if stored is not None and not stored["alone"]:
        return None
    gaps = summary(n)
    if stored is None or gaps["not_calculated"] or gaps["unconverged"]:
        return gaps
    return None


def refusal(n) -> str | None:
    """Why a reader that cannot leave a period out gives nothing for such a run; None when it can answer."""
    if partial(n) is None:
        return None
    return (
        "The AC power flow has no whole result for every investment period, so this figure is not shown. "
        + " ".join(not_calculated(n))
        + " Correct that and run the power flow again."
    )


def said(gaps: dict) -> str | None:
    """The sentence a report prints for a `summary` with a period that was not calculated; None when there is
    none."""
    gone = gaps.get("not_calculated")
    if gone is None:
        return f"the figures may leave out an investment period: {UNKNOWN}."
    if not gone:
        return None
    verb = "was" if len(gone) == 1 else "were"
    return f"the figures are without {named([one['period'] for one in gone])}, which {verb} not calculated."
