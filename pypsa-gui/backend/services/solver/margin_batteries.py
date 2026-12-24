"""What a battery counts for in the planning reserve margin (BATTERY-RELIEF).

The margin is the reserve for failures, so it counts a battery as the reliability simulation does after one: from the
same ``grid_connection.battery_uses``. A control that starts it by itself counts, less its chance to fail; without
one, or where the app can't tell which connection limits the site, the battery counts for nothing; off the grid it
counts in full. A credit for the planned peak it can shave would change nothing under a margin above 0: that lifts the
sum to the peak at most, and the reserve above it has to come from the rest either way.

This is read before the solve, so a connection is in use in a period when it is in service then and its size, or the
largest one the solve may choose, lets power through in some hour. In the solve an asset with limits per period stands
as its stages (``cable@2030``); they count as the asset they come from.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from services.adequacy.grid_connection import (
    CONTROLLED,
    HELD,
    NOT_COUNTED,
    NOTES_MAX,
    OFF_GRID,
    UNKNOWN,
    BatteryUse,
    battery_uses,
    unknown_causes,
)
from services.adequacy.grid_connection import _cause_text as cause_text
from services.adequacy.grid_connection import _quoted as quoted

RULE = (
    "The reserve margin is the reserve for failures. A battery without an automatic control can shave the planned "
    "peak, but the reserve above the peak has to come from what starts after a failure, so it counts as 0 MW."
)


def factor(use: BatteryUse | None) -> float:
    """What share of its credit a battery keeps; all of it where the rule has nothing to say about it."""
    if use is None or use.use == OFF_GRID:
        return 1.0
    return 1.0 - use.failure_on_demand if use.use == CONTROLLED else 0.0


@dataclass(frozen=True)
class MarginBatteries:
    """Each battery's use per period, by the name the user gave it."""

    uses: dict  # {period: {battery: BatteryUse}}
    causes: tuple  # `unknown_causes`
    original: dict  # {stage: the battery it comes from}
    unreadable: str = ""  # why the connections could not be read

    def use(self, name: str, period) -> BatteryUse | None:
        return self.uses[period].get(self.original.get(name, name))

    def reason(self, name: str, period) -> str | None:
        """Why it counts for less than in full in this period; None where it does not."""
        use = self.use(name, period)
        if use is None or factor(use) == 1.0:
            return None
        if use.use == CONTROLLED:
            return f"Its automatic control fails in {100 * use.failure_on_demand:g} % of its starts."
        return use.reason

    def _shown(self) -> list[BatteryUse]:
        """One use per battery: the one that counts least, with its periods where they differ."""
        shown = []
        for name in dict.fromkeys(b for uses in self.uses.values() for b in uses):
            by = {P: uses[name] for P, uses in self.uses.items() if name in uses}
            least = min(by.values(), key=factor)
            where = [
                str(P)
                for P, use in by.items()
                if (use.use, use.code) == (least.use, least.code)
            ]
            if len(where) < len(by) and least.reason:
                least = replace(
                    least, reason=f"{least.reason} This holds in {', '.join(where)}."
                )
            shown.append(least)
        return shown

    def field(self) -> dict:
        """The block of the result, in the form of the simulation's (``grid_connection.battery_field``)."""
        uses = self._shown()
        judged = [u for u in uses if u.use in (HELD, CONTROLLED)]
        return {
            "uses": [u.as_payload() for u in uses],
            "connection_unknown": [
                {"cause": cause, "names": list(names), "beside": beside or None}
                for cause, names, beside in self.causes
            ],
            "notes": ([RULE] if judged else []) + self._notes(uses),
            "rule_notes": 1 if judged else 0,
        }

    def _notes(self, uses) -> list[str]:
        unknown = [u.battery for u in uses if u.use == UNKNOWN]
        if unknown:
            what = quoted(unknown) if len(unknown) == 1 else "the batteries"
            why = (
                [self.unreadable]
                if self.unreadable
                else [cause_text(*cause) for cause in self.causes]
            )
            return [
                f"The app can't tell which connection limits this site, so the reserve margin does not count {what}.",
                *why,
            ]
        off_grid = [u.battery for u in uses if u.use == OFF_GRID]
        if off_grid and len(off_grid) == len([u for u in uses if u.use != NOT_COUNTED]):
            what = (
                f"{quoted(off_grid)} counts"
                if len(off_grid) == 1
                else "the batteries count"
            )
            return [
                f"No grid connection in use: treated as off the grid, so {what} in full. "
                "If the site has a grid connection, add it or enter its capacity."
            ]
        held = [u.reason for u in uses if u.use == HELD]
        starts = [
            f"“{u.battery}” counts through its automatic control, which fails in {100 * u.failure_on_demand:g} % of its "
            "starts."
            for u in uses
            if u.use == CONTROLLED
        ]
        notes = [*held, *starts]
        if (more := len(notes) - NOTES_MAX) > 0:
            notes[NOTES_MAX:] = [
                f"{more} more {'battery is' if more == 1 else 'batteries are'} in the table."
            ]
        return notes


def not_counted_text(stash: dict, period=None) -> str:
    """The batteries that the margin counts for nothing, by name and why, for a margin that is not reached; "" with
    none."""
    rows = [
        r
        for r in stash.get("assets") or []
        if r.get("battery_reason")
        and r["derate"] == 0
        and period in (None, r["period"])
    ]
    why = list(dict.fromkeys(r["battery_reason"] for r in rows))
    if not why:
        return ""
    names = quoted(dict.fromkeys(r["name"] for r in rows))
    more = f" And {len(why) - 3} more." if len(why) > 3 else ""
    return (
        f"The reserve margin counts {names} as 0 MW, because a reserve has to start by itself after a failure. "
        f"{' '.join(why[:3])}{more}"
    )


class _Planned:
    """``n`` with each link at the largest size the solve may choose. It is only read; the network itself has the
    solver's model attached and is not copied."""

    def __init__(self, n, links):
        self._n = n
        self.links = links
        self.meta = {k: v for k, v in (n.meta or {}).items() if k != "vintage_results"}

    def __getattr__(self, name):
        return getattr(self._n, name)


def _limits(n, component: str) -> dict:
    """``{asset: {period: {"p_nom_max": ...}}}``: the limits per period that the user set."""
    found = (n.meta or {}).get("vintage_bounds")
    by_asset = found.get(component) if isinstance(found, dict) else None
    return by_asset if isinstance(by_asset, dict) else {}


def _stages(n, component: str, names) -> dict[str, str]:
    """``{stage: asset}`` for each of ``names`` that the solve made from an asset's limits per period."""
    names = {str(x) for x in names}
    return {
        f"{asset}@{period}": asset
        for asset, periods in _limits(n, component).items()
        for period in periods
        if asset in names and f"{asset}@{period}" in names
    }


def _most(value) -> float:
    try:
        mw = float(value)
    except (TypeError, ValueError):
        return math.inf
    return math.inf if math.isnan(mw) else max(mw, 0.0)


def _planned_links(n, stages: dict[str, str]):
    """``(links, first)``: the links at the largest size the solve may choose, and for one that is yet to be split into
    stages the first period in which it can have a size."""
    links = n.links.copy()
    first: dict[str, int] = {}
    limits = _limits(n, "Link") if len(n.investment_periods) else {}
    size = {}
    for name in links.index:
        mw = float(np.nan_to_num(links.at[name, "p_nom"], posinf=0.0))
        if name in limits and name not in stages.values():
            opens = [
                int(P)
                for P, limit in limits[name].items()
                if limit and _most(limit.get("p_nom_max")) > 0
            ]
            if mw <= 0 and opens:
                first[str(name)] = min(opens)
            mw = mw if mw > 0 else float(bool(opens))
        elif bool(links.at[name, "p_nom_extendable"]):
            most = _most(links.at[name, "p_nom_max"])
            mw = most if math.isfinite(most) else max(mw, 1.0)
        size[name] = mw
    links["p_nom"] = links["p_nom_opt"] = [size[name] for name in links.index]
    links["p_nom_extendable"] = False
    return links, first


def margin_batteries(n, names, periods) -> MarginBatteries | None:
    """How the margin counts the storage units ``names``; None without one. ``periods``: "ALL" or the years."""
    from services.adequacy.activity import period_blocks
    from services.adequacy.link_supply import loop_scope
    from services.adequacy.occurrence import OutageRateError

    stages = _stages(n, "StorageUnit", n.storage_units.index)
    batteries = list(dict.fromkeys(stages.get(str(x), str(x)) for x in names))
    if not batteries:
        return None
    link_stages = _stages(n, "Link", n.links.index)
    links, first = _planned_links(n, link_stages)
    planned = _Planned(n, links)
    try:
        scope = loop_scope(planned)
        causes = unknown_causes(planned, scope)
    except OutageRateError as exc:
        words = "The app can't tell which connection limits this site."
        held = {
            x: BatteryUse(
                x, UNKNOWN, "connection_unknown", words, component="StorageUnit"
            )
            for x in batteries
        }
        return MarginBatteries(
            {P: held for P in periods}, (), stages, unreadable=str(exc)
        )

    def of(links) -> list[str]:
        return list(dict.fromkeys(link_stages.get(str(x), str(x)) for x in links))

    causes = tuple((cause, tuple(of(found)), beside) for cause, found, beside in causes)
    grid_side = set(scope.excluded_buses or ()) if scope.mode == "hub_side" else set()
    fleet = [
        _Battery(x)
        for x in batteries
        if str(n.storage_units.at[x, "bus"]) not in grid_side
    ]
    known = of(scope.import_links or ())
    delivered = {}
    for m in scope.link_models or ():
        if m.name in (scope.link_grid or {}):
            mw = np.broadcast_to(scope.link_grid[m.name]["delivered"], len(n.snapshots))
            delivered.setdefault(m.drawn_with or m.name, []).append((m.name, mw))
    uses = {}
    for label, start, end in period_blocks(n.snapshots):
        in_use = [
            lead
            for lead, group in delivered.items()
            if any(
                mw[start:end].max(initial=0.0) > 0
                and not (name in first and label < first[name])
                for name, mw in group
            )
        ]
        _specs, found = battery_uses(n, n, fleet, of(in_use), known, causes)
        uses[label] = {u.battery: u for u in found if u.battery not in stages}
    return MarginBatteries({P: uses[P] for P in periods}, causes, stages)


@dataclass(frozen=True)
class _Battery:
    """What ``battery_uses`` reads of the fleet's battery. Its size is open, so any above 0 stands for it."""

    name: str
    p_nom_mw: float = 1.0
    control: object = None
