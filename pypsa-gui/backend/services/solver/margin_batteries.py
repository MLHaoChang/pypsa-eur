"""What a battery counts for in the planning reserve margin (BATTERY-RELIEF).

The margin is the reserve for failures, so it counts a battery as the reliability simulation does after one: from the
same ``grid_connection.battery_uses``. A control that starts it by itself counts, less its chance to fail; without
one, or where the app can't tell which connection limits the site, the battery counts for nothing; off the grid it
counts in full. A credit for the planned peak it can shave would change nothing under a margin above 0: that lifts the
sum to the peak at most, and the reserve above it has to come from the rest either way.

This is read before the solve, so a connection is in use in a period when it is in service then and its size, or the
largest one the solve may choose, lets power through in some hour. In the solve an asset with limits per period stands
as its stages (``cable@2030``), each in service from its own year; they count as the asset they come from, and before
the solve the asset is read as if it already stood as them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from services.adequacy.grid_connection import (
    CONTROLLED,
    HELD,
    NOTES_MAX,
    CHECK_FEED,
    NOT_FED,
    OFF_GRID,
    UNKNOWN,
    BatteryUse,
    battery_uses,
    not_fed,
    unknown_causes,
)
from services.adequacy.grid_connection import _cause_text as cause_text
from services.adequacy.grid_connection import _quoted as quoted

RULE = (
    "The reserve margin is the reserve for failures. A battery without an automatic control can shave the planned "
    "peak, but the reserve above the peak has to come from what starts after a failure, so it counts as 0 MW."
)


#: The reasons that a stated automatic control would settle; any other names the field that is wrong or missing.
NOT_STATED = ("no_control", "no_control_stated")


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
    serves: dict  # {period: the batteries with a size that are in service}
    unreadable: str = ""  # why the connections could not be read

    def use(self, name: str, period) -> BatteryUse | None:
        return self.uses[period].get(self.original.get(name, name))

    def reason(self, name: str, period) -> str | None:
        """Why it counts for less than in full in this period; None where it does not, or without a size."""
        use = self.use(name, period)
        if use is None or factor(use) == 1.0 or use.battery not in self.serves[period]:
            return None
        if use.use == CONTROLLED:
            return f"Its automatic control fails in {100 * use.failure_on_demand:g} % of its starts."
        return use.reason

    def _shown(self) -> list[BatteryUse]:
        """One use per battery: the one that counts least, with its periods where they differ."""
        shown = []
        for name in dict.fromkeys(
            b for P, uses in self.uses.items() for b in uses if b in self.serves[P]
        ):
            by = {
                P: uses[name]
                for P, uses in self.uses.items()
                if name in uses and name in self.serves[P]
            }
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
            # Folded where every battery counts; the reason itself where one does not.
            "rule_notes": 1
            if judged and all(u.use == CONTROLLED for u in judged)
            else 0,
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
        if off_grid and len(off_grid) == len(uses):
            what = (
                f"{quoted(off_grid)} counts"
                if len(off_grid) == 1
                else "the batteries count"
            )
            if why := next((u.reason for u in uses if u.code == NOT_FED), None):
                return [
                    f"{why} The site is treated as off the grid, so {what} in full. {CHECK_FEED}"
                ]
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


def not_counted_text(stash: dict, period=None, *, unreached=False) -> str:
    """The batteries that the margin counts for nothing, by name and why; "" with none. ``unreached``: the margin
    can't be reached, so it ends with what to do."""
    rows = [
        r
        for r in stash.get("assets") or []
        if r.get("battery_factor") == 0 and period in (None, r["period"])
    ]
    why = list(dict.fromkeys(r["battery_reason"] for r in rows))
    if not why:
        return ""
    names = quoted(dict.fromkeys(r["battery"] for r in rows))
    more = f" And {len(why) - 3} more." if len(why) > 3 else ""
    left_out = {r["battery"] for r in rows}
    uses = (stash.get("batteries") or {}).get("uses") or []
    settle = unreached and any(
        u["code"] in NOT_STATED and u["battery"] in left_out for u in uses
    )
    return (
        f"The reserve margin counts {names} as 0 MW, because a reserve has to start by itself after a failure. "
        f"{' '.join(why[:3])}{more}{' State an automatic control, or add other supply.' if settle else ''}"
    )


def drawn_as_stores(n, periods) -> list[str]:
    """The batteries drawn as a store with a charger and a discharger that could deliver in ``periods``. The margin
    reads storage units only, so it leaves them out."""
    from services.carrier_kind import electric_buses
    from services.solver import bess_roles
    from services.solver.split_storage import _tagged

    def shifts(name) -> bool:
        try:
            return bess_roles.hourly_credit(bess_roles.store_role(n.stores, name))
        except ValueError:  # the solve refuses such a role by name
            return True

    tagged = _tagged(n)
    electric = electric_buses(n)
    links = n.links
    ways = {}
    for x in n.stores.index:
        if not (
            bess_roles.is_battery(n.stores.at[x, "carrier"])
            or (tagged is not None and x in tagged.index)
        ):
            continue
        bus = n.stores.at[x, "bus"]
        charging = set(links.index[links["bus1"] == bus])
        discharging = set(
            links.index[(links["bus0"] == bus) & links["bus1"].isin(electric)]
        )
        if charging and discharging and shifts(x):
            ways[x] = charging, discharging
    if not ways:
        return []
    stages = _stages(n, "Store", n.stores.index)
    _size, stores = _planned(n, "Store", "stores", stages)
    _size, flows = _planned(n, "Link", "links", _stages(n, "Link", links.index))
    on = [
        (set(stores[P].index[stores[P]]), set(flows[P].index[flows[P]]))
        for P in periods
    ]
    return list(
        dict.fromkeys(
            stages.get(str(x), str(x))
            for x, (charging, discharging) in ways.items()
            if any(x in held and f & charging and f & discharging for held, f in on)
        )
    )


class _Planned:
    """``n`` as the solve may build it: each link at the largest size it may choose, in service while a stage of it is.
    It is only read; the network itself has the solver's model attached and is not copied."""

    def __init__(self, n, links, active):
        self._n = n
        self.links = links
        self.components = _Components(n.components, active)

    def __getattr__(self, name):
        return getattr(self._n, name)


class _Components:
    """The network's components, with the links in service as planned."""

    def __init__(self, components, active):
        self._components = components
        self.links = _Active(active)

    def __getattr__(self, name):
        return getattr(self._components, name)

    def __getitem__(self, name):
        return self.links if name in ("Link", "links") else self._components[name]


@dataclass(frozen=True)
class _Active:
    by_period: dict
    #: Without build years: `by_period` has them counted already (`period_utils.active_assets`).
    static: pd.DataFrame = field(default_factory=pd.DataFrame)

    def get_active_assets(self, period="ALL"):
        return self.by_period[period]


def _limits(n, component: str) -> dict:
    """``{asset: {year: limit}}``: the limits per period that the solve makes a stage of."""
    found = (n.meta or {}).get("vintage_bounds")
    by_asset = found.get(component) if isinstance(found, dict) else None
    if not isinstance(by_asset, dict):
        return {}
    years = {str(int(P)): int(P) for P in n.investment_periods}
    return {
        asset: {
            years[P]: limit
            for P, limit in periods.items()
            if P in years
            and isinstance(limit, dict)
            and ("p_nom_min" in limit or "p_nom_max" in limit)
        }
        for asset, periods in by_asset.items()
        if isinstance(periods, dict)
    }


def _stages(n, component: str, names) -> dict[str, str]:
    """``{stage: asset}`` for each of ``names`` that the solve made from an asset's limits per period."""
    names = {str(x) for x in names}
    return {
        f"{asset}@{year}": asset
        for asset, years in _limits(n, component).items()
        for year in years
        if asset in names and f"{asset}@{year}" in names
    }


def _most(value) -> float:
    try:
        mw = float(value)
    except (TypeError, ValueError):
        return math.inf
    return math.inf if math.isnan(mw) else max(mw, 0.0)


def _planned(
    n, component: str, comp: str, stages: dict[str, str]
) -> tuple[pd.Series, dict]:
    """``(size, active)``: for each asset the largest size the solve may choose, and per period whether it is in
    service with one. An asset with limits per period that is not split into its stages yet is in service while it, or
    one of the stages to come, is."""
    from services.adequacy.activity import active_mask, period_blocks

    frame = getattr(n, comp)
    active = {
        P: active_mask(n, comp, P).copy()
        for P, _start, _end in period_blocks(n.snapshots)
    }
    limits = _limits(n, component)
    nom = "e_nom" if component == "Store" else "p_nom"
    size = {}
    for name in frame.index:
        mw = float(np.nan_to_num(frame.at[name, nom], posinf=0.0))
        if limits.get(name) and name not in stages.values():
            life = _most(frame.at[name, "lifetime"]) or math.inf
            opens = (
                [
                    year
                    for year, limit in limits[name].items()
                    if _most(limit.get("p_nom_max", math.inf)) > 0
                ]
                if bool(frame.at[name, "active"])
                else []
            )
            for P, on in active.items():
                on[name] = (mw > 0 and bool(on[name])) or any(
                    year <= P < year + life for year in opens
                )
            mw = mw if mw > 0 else float(bool(opens))
        elif bool(frame.at[name, f"{nom}_extendable"]):
            most = _most(frame.at[name, f"{nom}_max"])
            mw = most if math.isfinite(most) else max(mw, 1.0)
        size[name] = mw
    sizes = pd.Series(size, index=frame.index, dtype=float)
    return sizes, {P: on & (sizes > 0) for P, on in active.items()}


def margin_batteries(n, names, periods) -> MarginBatteries | None:
    """How the margin counts the storage units ``names``; None without one. ``periods``: "ALL" or the years."""
    from services.adequacy.activity import period_blocks
    from services.adequacy.link_supply import loop_scope
    from services.adequacy.occurrence import OutageRateError

    stages = _stages(n, "StorageUnit", n.storage_units.index)
    batteries = list(dict.fromkeys(stages.get(str(x), str(x)) for x in names))
    if not batteries:
        return None
    _size, in_service = _planned(n, "StorageUnit", "storage_units", stages)
    serves = {
        P: {stages.get(str(x), str(x)) for x in in_service[P].index[in_service[P]]}
        for P in periods
    }
    link_stages = _stages(n, "Link", n.links.index)
    size, active = _planned(n, "Link", "links", link_stages)
    links = n.links.assign(p_nom=size, p_nom_opt=size, p_nom_extendable=False)
    planned = _Planned(n, links, active)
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
            {P: held for P in periods}, (), stages, serves, unreadable=str(exc)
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
    counted = {b.name for b in fleet}
    known = of(scope.import_links or ())
    idle = {link_stages.get(x, x): why for x, why in not_fed(scope).items()}
    # One cable or transformer drawn as several links goes by the first one's name, as in the simulation.
    delivered = [
        (
            m.drawn_with or m.name,
            np.broadcast_to(scope.link_grid[m.name]["delivered"], len(n.snapshots)),
        )
        for m in scope.link_models or ()
        if m.name in (scope.link_grid or {})
    ]
    uses = {}
    for label, start, end in period_blocks(n.snapshots):
        in_use = of(
            lead for lead, mw in delivered if mw[start:end].max(initial=0.0) > 0
        )
        _specs, found = battery_uses(n, n, fleet, in_use, known, causes, idle)
        uses[label] = {u.battery: u for u in found if u.battery in counted}
    return MarginBatteries({P: uses[P] for P in periods}, causes, stages, serves)


@dataclass(frozen=True)
class _Battery:
    """What ``battery_uses`` reads of the fleet's battery. Its size is open, so any above 0 stands for it."""

    name: str
    p_nom_mw: float = 1.0
    control: object = None
