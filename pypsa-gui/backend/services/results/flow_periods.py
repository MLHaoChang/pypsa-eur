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

import numpy as np
import pandas as pd

from services.results.stored_flow import MAX_REASON, number, reason, text
from services.solver import pf_stages
from services.solver.pf_stages import BY_PERIOD

#: What a part reads in a period in which it does not stand.
NOT_IN_SERVICE = "not in service"


def by_period(n) -> bool:
    """Whether the flow stored with ``n`` ran once per investment period."""
    return bool(n.meta.get(BY_PERIOD)) and pf_stages.periods(n) is not None


def _slack(value) -> dict | None:
    if not isinstance(value, dict) or value.get("over_size") not in (True, False, None):
        return None
    bus, generator = text(value.get("bus")), text(value.get("generator"))
    figures = {key: number(value.get(key)) for key in ("mw", "mvar")}
    if bus is None or generator is None:
        return None
    if any(figures[key] is None and value.get(key) is not None for key in figures):
        return None
    return {
        "bus": bus,
        "generator": generator,
        "over_size": value.get("over_size"),
        **figures,
    }


def _period(one, period: int, hours: int, buses: int) -> dict | None:
    """One period of the record with its values checked, or None."""
    if not isinstance(one, dict):
        return None
    for key, wanted in (("period", period), ("snapshots", hours)):
        if (
            isinstance(one.get(key), bool)
            or not isinstance(one.get(key), int)
            or one[key] != wanted
        ):
            return None
    refused, failed, first = (
        one.get("refused"),
        one.get("unconverged"),
        one.get("first_unconverged"),
    )
    if refused is not None and text(refused) is None:
        return None
    if (
        isinstance(failed, bool)
        or not isinstance(failed, int)
        or not 0 <= failed <= hours
    ):
        return None
    if first is not None and (text(first) is None or len(first) > MAX_REASON):
        return None
    slacks = one.get("slacks")
    if not isinstance(slacks, list) or len(slacks) > buses:
        return None
    slacks = [_slack(s) for s in slacks]
    if None in slacks:
        return None
    return {
        "period": period,
        "refused": refused and reason(refused),
        "snapshots": hours,
        "unconverged": failed,
        "first_unconverged": first,
        "slacks": slacks,
    }


def _parts(n, parts) -> dict | None:
    """What was out in one period, with every name a text and no more names than the network has parts."""
    if not isinstance(parts, dict):
        return None
    known = {c.name for c in n.components}
    for component, names in parts.items():
        if component not in known:
            return None
        if not isinstance(names, list) or len(names) > len(n.c[component].static.index):
            return None
        if any(text(name) is None for name in names):
            return None
    return {component: list(names) for component, names in parts.items()}


def record(n) -> dict | None:
    """The flow's own record of its periods (`pf_stages._record`), stored with the network after a solve and after
    a flow alone. Whole or not at all: None when it is missing or cannot be read, which every reader takes as
    "not known", never as "every period calculated".

    The record comes with the project file, which may be an imported one, and what it says goes into answers. So
    every value is checked (as `stored_flow` checks the flow's notes), and its size is that of the network: the
    periods are exactly the network's, each with its snapshots and what was out in it. A record that lacks a
    period, or is of a network that has since got another one, is not known either."""
    stored = n.meta.get(BY_PERIOD)
    mine = pf_stages.periods(n)
    if not isinstance(stored, dict) or mine is None:
        return None
    periods, out = stored.get("periods"), stored.get("out")
    if not isinstance(stored.get("alone"), bool) or not isinstance(out, dict):
        return None
    if not isinstance(periods, list) or len(periods) != len(mine):
        return None
    if set(out) != {str(period) for period, _hours in mine}:
        return None
    checked = [
        _period(one, period, len(hours), len(n.buses))
        for one, (period, hours) in zip(periods, mine)
    ]
    gone = {key: _parts(n, parts) for key, parts in out.items()}
    if None in checked or None in gone.values():
        return None
    return {"alone": stored["alone"], "periods": checked, "out": gone}


def _periods(index) -> list:
    return list(dict.fromkeys(index.get_level_values(0)))


def _out(n, component: str, index, names) -> pd.DataFrame:
    stored = record(n) if by_period(n) else None
    stands = np.ones((len(index), len(names)), dtype=bool)
    if stored is not None and len(names):
        level = np.asarray(index.get_level_values(0))
        for period in _periods(index):
            gone = stored["out"].get(str(int(period)), {}).get(component, [])
            stands[level == period] = ~names.astype(str).isin(gone)
    return pd.DataFrame(stands, index=index, columns=names)


def standing(n, component: str, index=None, names=None) -> pd.DataFrame:
    """Per snapshot of ``index`` and part of ``component``: whether the part was in service in that snapshot's
    period, as the flow recorded it (out of its years, or switched off). All true when the flow did not run per
    period. ``names``: only these parts, for a reader of one asset (the whole table is parts x snapshots)."""
    return _out(
        n,
        component,
        n.snapshots if index is None else index,
        n.c[component].static.index if names is None else pd.Index(names),
    )


def buses_standing(n, index=None, names=None) -> pd.DataFrame:
    """The same for the buses: a bus stands where a part on it stands. The flow gives the others no voltage."""
    return standing(n, "Bus", index, names)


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
    raw = n.meta[BY_PERIOD]
    if isinstance(raw, dict) and raw.get("alone") is False:
        # read by itself, before the rest of the record: after a solve the tables are the plan's, whatever has
        # since become of the record (a new time axis makes it one of other periods)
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
