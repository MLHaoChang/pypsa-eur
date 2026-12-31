"""
Grid-to-process ticket 08 (design §1.2, §5): an outage of the electricity supply turned into tonnes, then EUR.

``outage_loss(n, period, start, hours, units=None)`` is the feed-forward of design §5, on a SOLVED network and
with no re-solve. An outage of ``hours`` (elapsed, by ``snapshot_weightings.stores``) starts at snapshot
``start`` of ``period``. It stops ``units`` (the process units whose supply is lost; default every one).

Per unit, by its criticality tier (``models.process_unit.CRITICALITY_TIERS``):

* ``safety``: no tonnes. Its electricity draw over the outage is unserved MWh, priced at VoLL by the caller.
* ``process_critical``: down for the outage plus its restart. The restart is ``min_down_time``, which PyPSA
  counts in SNAPSHOTS, so it is converted to hours by the weights of the snapshots after the outage and
  reported as ``restart_h``.
* ``process_flexible``: down for the outage only. It catches up from inventory.
* ``deferrable``: 0 t. It shifts within the day.
* no tier: as ``process_critical``, flagged ``tier_unset:<unit>``.

``gross_t`` is what the unit would have made while down: its solved output over those hours.

Per product (the units' output bus) the rest is priced on UNDELIVERED tonnes, since the lost-production value is
the offtake's shortfall penalty (gatekeeper). The tank lags behind its planned level by the output lost so far; what
the lag cannot take, because the planned level is lower, is not delivered (``_Lag``):

    undelivered = the largest of (output lost so far - planned usable level) until the last unit is back, never < 0

* The planned level is that of the product's Stores in the solved dispatch over the whole time, above
  e_min_pu(t)·e_nom_opt. PyPSA's e(t) is end-of-snapshot, wrapped cyclically within the period. Units still running
  and a buy-in deliver as planned.
* A product that a stopped unit would have taken is not missed: its draw comes off the output lost. Only what the
  product's Loads miss counts, never more than their whole demand.
* Units sharing a tank are capped together.
* Left out: what the units catch up later. Once they are back nothing more is counted, although the tank is still
  below its plan. ``gross_t`` beside it is all the output lost.
* ``covered_t`` = Σ gross_t − undelivered_t is information. So is ``gross_t``.
* ``lost_eur`` = undelivered_t × the product's lost-production value, per t, from the one accessor
  (``process_products.shortfalls``: its shortfall Generator's value, else the bus's ``lost_production_value``;
  ``lost_load`` is the solve's capture record). Never VoLL and never 0. With no value it is None, flagged
  ``lost_production_value_missing`` (ADR-0001).

Snapshots run cyclically within the period (each period is one representative week that repeats).

The failure-mode sweep's link outages (ticket 08b) use ``expected_outage_loss``: the units an outage cuts off
(``units_cut_off``, per period, following feedstocks), each period's mean event, times the occurrence per year. An
outage's length is spread around the mean repair time as in the reliability simulation: the chance of a repair is the
same in every hour (E4-16; assumed, as nobody enters the spread). A tank of one mean repair time therefore does not
cover every outage. The event of exactly the mean length stands beside it.

Flags (the module's constants): ``tier_unset:<unit>`` (``TIER_UNSET``), ``mttr_missing`` (``MTTR_MISSING``: no
per-year figure), ``tank_standing_loss_counted`` (``TANK_LOSES``: a tank below its plan loses less than planned,
which is not credited, conservative), ``tank_level_not_repeating`` (``TANK_NOT_REPEATING``: a tank does not end the period at the level it
starts from, though the period is taken to repeat) and
``feedstock_inventory_not_credited`` (``FEEDSTOCK_INVENTORY_NOT_CREDITED``: a unit stops on a feedstock whose tank
is not counted, conservative). Imports no router.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from models.process_unit import CRITICALITY_TIERS
from services.adequacy.demand import loads_in_service
from services.adequacy.metrics import HOURS_PER_YEAR
from services import process_products as PP
from services.solver import minimum_times
from services.solver.process_uc import process_mask

#: The flags this module raises (module docstring).
TANK_NOT_REPEATING = "tank_level_not_repeating"
TANK_LOSES = "tank_standing_loss_counted"
#: The repair time is so long against the modelled period, or so short against its steps, that the tank is not
#: followed: the outage's own hours count at the largest output (``_Lag.MOST``, ``_Lag._ceiling``).
REPAIR_TOO_LONG = "repair_time_too_long_counted_in_full"
REPAIR_TOO_SHORT = "repair_time_too_short_counted_in_full"
MTTR_MISSING = "mttr_missing"
TIER_UNSET = "tier_unset"
FEEDSTOCK_INVENTORY_NOT_CREDITED = "feedstock_inventory_not_credited"

#: MW (MWh for a store) from which an asset the solve sizes counts as built. `sweep.freeze_capacities` lets a frozen
#: solve add 1e-6 MW to an asset that was never built, and a solver leaves traces of that size.
BUILT = 1e-5


def _period_index(n, period) -> pd.Index:
    sns = n.snapshots
    if isinstance(sns, pd.MultiIndex):
        return sns[sns.get_level_values(0) == period]
    return sns


def _weights(n, sns) -> np.ndarray:
    return n.snapshot_weightings.stores.reindex(sns).to_numpy(dtype=float)


def _span(w: np.ndarray, start: int, hours: float) -> int:
    """How many snapshots from `start` (cyclic) cover `hours` of elapsed time."""
    k, acc = 0, 0.0
    while acc < hours - 1e-9:
        acc += w[(start + k) % len(w)]
        k += 1
    return k


def _output(n, unit: str, sns) -> np.ndarray:
    """The unit's product output per snapshot (bus units per hour): −p1, never negative."""
    return np.clip(-n.links_t.p1[unit].reindex(sns).fillna(0.0).to_numpy(dtype=float), 0.0, None)


def _drawn(n, unit: str, bus: str, sns) -> np.ndarray:
    """What the unit takes from ``bus`` per snapshot (bus units per hour)."""
    total = np.zeros(len(sns))
    for col in n.links.columns:
        if col.startswith("bus") and col[3:].isdigit() and str(n.links.at[unit, col]) == bus:
            p = getattr(n.links_t, f"p{col[3:]}", None)
            if p is not None and unit in p.columns:
                total += np.clip(p[unit].reindex(sns).fillna(0.0).to_numpy(dtype=float), 0.0, None)
    return total


def _demand(n, bus: str, sns) -> np.ndarray:
    """What the product's Loads take in the plan. `loads_t.p` keeps a value for a load that is switched off."""
    on = n.loads.loc[loads_in_service(n)]
    loads = on.index[on.bus.astype(str) == bus]
    return n.loads_t.p.reindex(columns=loads).reindex(sns).fillna(0.0).sum(axis=1).to_numpy(dtype=float)


def _usable_level(n, bus: str, sns) -> np.ndarray:
    """The product's Stores' usable level at the end of each snapshot (bus units)."""
    total = np.zeros(len(sns))
    for s in n.stores.index[n.stores.bus.astype(str) == bus]:
        e = n.stores_t.e[s].reindex(sns).fillna(0.0).to_numpy(dtype=float)
        opt = float(n.stores.at[s, "e_nom_opt"]) if "e_nom_opt" in n.stores.columns else float("nan")
        e_nom = opt if bool(n.stores.at[s, "e_nom_extendable"]) and math.isfinite(opt) \
            else float(n.stores.at[s, "e_nom"])
        e_min = n.get_switchable_as_dense("Store", "e_min_pu")[s].reindex(sns).to_numpy(dtype=float)
        total += np.maximum(0.0, e - e_min * e_nom)
    return total


def _repeats(n, bus: str, sns) -> bool:
    """Whether every Store of the product ends the period at the level it starts it from (to 0.1 % of its highest)."""
    w = _weights(n, sns)[0]
    for s in n.stores.index[n.stores.bus.astype(str) == bus]:
        e = n.stores_t.e[s].reindex(sns).fillna(0.0).to_numpy(dtype=float)
        out = float(n.stores_t.p[s].reindex(sns).iloc[0]) if s in n.stores_t.p.columns else 0.0
        first = (e[0] + out * w) / (1.0 - float(n.stores.at[s, "standing_loss"])) ** w
        if abs(first - e[-1]) > 1e-3 * float(np.abs(e).max()):
            return False
    return True


class _Lag:
    """How far a product's tank falls behind its plan while units are down, and what is not delivered then (module
    docstring). ``output``: each unit's planned output per hour and snapshot; ``restart``: the snapshots each stays
    down after the outage; ``level``: the usable level at each snapshot's end; ``taken``: the same units' planned draw
    of this product; ``demand``: what its Loads take. The period repeats."""

    #: Outage lengths looked at in one mean repair time, at least: between two of them the loss is taken as a straight
    #: line, at most 1 / (8 × 192²) of one mean repair time's output off.
    PIECES = 192
    #: The most points one outage is worked out on: the snapshots rolled out, and the outage lengths looked at. A
    #: repair time comes from the user and has no upper limit, so beyond this nothing is built and ``_ceiling`` stands
    #: in; ``limited`` then holds the flag that says why. An hourly year stays below it at any repair time from
    #: minutes to a year.
    MOST = 2_000_000
    #: The most points all the starts of one outage are worked out on together (`expected_outage_loss` looks at one
    #: outage for each snapshot): beyond it ``_ceiling`` stands in for every start.
    ALL = 1_000_000_000
    limited: str | None = None

    def __init__(self, output, restart, level, w, taken=None, demand=None):
        self.output, self.restart = np.atleast_2d(np.asarray(output, dtype=float)), list(restart)
        self.level, self.w = np.asarray(level, dtype=float), np.asarray(w, dtype=float)
        self.net = self.output - (0.0 if taken is None else np.asarray(taken, dtype=float))
        self.demand = np.full(len(self.w), np.inf) if demand is None else np.asarray(demand, dtype=float)

    def _roll_out(self, start: int, cycles: int) -> None:
        """The plan from snapshot ``start`` on: the hours of its snapshots' edges, and at each the output of every unit
        so far, the same less its draw, the demand so far and the level."""
        T = len(self.w)
        at = (start + np.arange(cycles * T)) % T
        self.edges = np.concatenate([[0.0], np.cumsum(self.w[at])])

        def so_far(rate):
            return np.pad(np.cumsum(rate[..., at] * self.w[at], axis=-1), [(0, 0)] * (rate.ndim - 1) + [(1, 0)])

        self.made, self.short = so_far(self.output), so_far(self.net)
        self.wanted = None if np.isinf(self.demand).any() else so_far(self.demand)
        self.planned = self.level[np.concatenate([[(start - 1) % T], at])]
        self.ahead = np.maximum.accumulate(np.maximum(self.short.sum(axis=0) - self.planned, 0.0))

    def _losses(self, hours: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(undelivered, output lost) of outages of these lengths."""
        edges, last = self.edges, len(self.edges) - 1
        ends = np.searchsorted(edges, hours - 1e-9)
        back = np.array([hours + edges[np.minimum(ends + r, last)] - edges[ends] for r in self.restart])
        first, latest = back.min(axis=0), back.max(axis=0)

        def lag(until):
            """The product missing by then, less the planned level."""
            lost = sum(np.interp(np.minimum(until, b), edges, m) for b, m in zip(back, self.short))
            return lost - np.interp(until, edges, self.planned)

        # Until the first unit is back all are down: the largest lag so far is known at every edge.
        edge = np.searchsorted(edges, first + 1e-9) - 1
        found = np.maximum(self.ahead[edge], lag(first))
        for b in back:
            found = np.maximum(found, lag(b))
        step = 1
        while np.any(more := edges[np.minimum(edge + step, last)] < latest):
            found = np.where(more, np.maximum(found, lag(np.minimum(edges[np.minimum(edge + step, last)], latest))), found)
            step += 1
        gross = sum(np.interp(b, edges, m) for b, m in zip(back, self.made))
        if self.wanted is not None:
            found = np.minimum(found, np.interp(latest, edges, self.wanted))
        return np.maximum(found, 0.0), gross

    def _cycles(self, hours: float) -> int:
        span = float(self.w.sum())
        return int(math.ceil(hours / span)) + int(math.ceil((max(self.restart) + 1) / len(self.w))) + 1

    def _ceiling(self, hours: float, why: str) -> tuple[float, float]:
        """No more than this is (undelivered, output lost) in an outage of ``hours``, fixed or on average: its own
        hours, the restart after it and one step more, all at the largest output, and the tank covers nothing."""
        self.limited = why
        step = float(self.w.max())
        long = hours + (max(self.restart) + 1) * step
        gross = long * float(self.output.max(axis=1).sum())
        return min(gross, long * float(self.demand.max())), gross

    def _too_many(self, hours: float) -> bool:
        """Whether rolling the plan out over ``hours`` and the restart would take more than ``MOST`` snapshots."""
        periods = hours / float(self.w.sum())
        return not math.isfinite(periods) or periods > self.MOST or self._cycles(hours) * len(self.w) > self.MOST

    def of(self, start: int, hours: float) -> tuple[float, float]:
        """(undelivered, output lost) of one outage of ``hours`` from snapshot ``start``."""
        if self._too_many(hours):
            return self._ceiling(hours, REPAIR_TOO_LONG)
        self._roll_out(start, self._cycles(hours))
        lost, gross = self._losses(np.array([float(hours)]))
        return float(lost[0]), float(gross[0])

    def _measure(self, mttr: float) -> tuple[int, int] | str:
        """(the periods rolled out, the pieces of a step) that `mean` builds for ``mttr``, or the flag that says why
        nothing is built: counted before any of it is."""
        T, span = len(self.w), float(self.w.sum())
        per_cycle = float((self.net * self.w).sum())
        # Once the tank has fallen as far behind as it can, each further period loses its whole output. Longer than
        # 40 mean repair times lasts no outage.
        until_empty = 1 if per_cycle <= 0.0 else max(1, math.ceil(float(self.level.max()) / per_cycle))
        if per_cycle > float((self.demand * self.w).sum()) * (1.0 + 1e-9):
            until_empty = math.inf  # the demand caps it at some point: look at every length
        # What would be built, counted before any of it is: the snapshots rolled out, and the lengths looked at.
        longest = 40.0 * mttr
        if not math.isfinite(longest) or longest / span > self.MOST:
            if until_empty + 1 > self.MOST:
                return REPAIR_TOO_LONG
            cycles = until_empty + 1
        else:
            cycles = min(until_empty + 1, math.ceil(longest / span))
        if self._too_many(cycles * span):
            return REPAIR_TOO_LONG
        fine = self.PIECES * float(self.w.max()) / mttr
        # The steps inside 40 mean repair times: those with a weight, and those without one in the periods it spans.
        idle = int((self.w <= 0.0).sum()) * (longest / span + 1.0)
        steps = min(float(cycles * T), longest / float(self.w[self.w > 0.0].min()) + 1.0 + idle)
        if not math.isfinite(fine) or math.ceil(fine) * steps > self.MOST:
            return REPAIR_TOO_SHORT
        return cycles, math.ceil(fine)

    def points(self, mttr: float) -> float:
        """The points one start costs in `mean` and `of` together; 0 where ``_ceiling`` stands in anyway."""
        plan = self._measure(mttr)
        if isinstance(plan, str):
            return 0.0
        cycles, pieces = plan
        T, span = len(self.w), float(self.w.sum())
        steps = min(float(cycles * T), 40.0 * mttr / float(self.w[self.w > 0.0].min()) + 1.0)
        fixed = 0.0 if self._too_many(mttr) else float(self._cycles(mttr) * T)
        return self._cycles(cycles * span) * T + pieces * steps + fixed

    def mean(self, start: int, mttr: float) -> tuple[float, float]:
        """The same for outages of ``mttr`` hours on average, with the same chance of a repair in every hour."""
        plan = self._measure(mttr)
        if isinstance(plan, str):
            return self._ceiling(mttr, plan)
        (cycles, pieces), T, span = plan, len(self.w), float(self.w.sum())
        self._roll_out(start, self._cycles(cycles * span))
        last = min(cycles * T, int(np.searchsorted(self.edges, 40.0 * mttr)))
        widths = np.repeat(np.diff(self.edges[: last + 1]) / pieces, pieces)
        hours = np.concatenate([[0.0], np.cumsum(widths)])
        # The chance that the outage still lasts; the mean is the loss at 0 plus its rise times that chance.
        lasts = np.exp(-hours / mttr)
        weight = np.divide(mttr * -np.diff(lasts), widths, out=np.zeros_like(widths), where=widths > 0)
        out = []
        for value in self._losses(hours):
            rise = np.diff(value) * weight
            # Every period after the last one adds the same rise, each less likely by the same factor.
            tail = rise[-T * pieces :].sum() * math.exp(-span / mttr) / -math.expm1(-span / mttr) if last == cycles * T else 0.0
            out.append(float(value[0] + rise.sum() + tail))
        return out[0], out[1]


def _restarts(n, units) -> tuple[dict[str, int], list[str]]:
    """({unit: the snapshots it stays down after the outage}, flags), by tier (module docstring). A unit that loses no
    tonnes (``safety``, ``deferrable``) is not in it."""
    out, flags = {}, []
    for u in units:
        tier = _tier(n, u)
        if tier is None:
            flags.append(f"{TIER_UNSET}:{u}")
        if tier in ("process_critical", None):
            out[u] = minimum_times.snapshots(n.links, u, "min_down_time")
        elif tier == "process_flexible":
            out[u] = 0
    return out, flags


def _tier(n, unit: str) -> str | None:
    tier = str(n.links.at[unit, "criticality_tier"]).strip() if "criticality_tier" in n.links.columns else ""
    return tier if tier in CRITICALITY_TIERS else None


def _lags(n, sns, restarts: dict[str, int]) -> dict[str, _Lag]:
    """One `_Lag` per product of the units that lose tonnes."""
    products: dict[str, list[str]] = {}
    for u in restarts:
        products.setdefault(str(n.links.at[u, "bus1"]), []).append(u)
    lags = {}
    for bus, makers in sorted(products.items()):
        taken = {u: _drawn(n, u, bus, sns) for u in restarts}
        units = [u for u in restarts if u in makers or taken[u].any()]
        nothing = np.zeros(len(sns))
        lags[bus] = _Lag([_output(n, u, sns) if u in makers else nothing for u in units],
                         [restarts[u] for u in units], _usable_level(n, bus, sns), _weights(n, sns),
                         [taken[u] for u in units], _demand(n, bus, sns))
    return lags


def _value(n, bus: str, tpu: float, lost_load) -> float | None:
    """The product's lost-production value, EUR/t; None when there is none."""
    return next((s.value / tpu for s in PP.shortfalls(n, lost_load) if s.bus == bus and s.value is not None), None)


def outage_loss(n, period, start: int, hours: float, units=None, lost_load=None) -> dict:
    """The tonnes and EUR an outage of `hours` from snapshot `start` of `period` costs (module docstring)."""
    links = n.links
    process = [str(u) for u in links.index[process_mask(links)]]
    stopped = process if units is None else [u for u in process if u in set(units)]
    sns = _period_index(n, period)
    w = _weights(n, sns)
    out_span = _span(w, start, hours)
    restarts, flags = _restarts(n, stopped)
    rows: list[dict] = []
    for u in stopped:
        tier, bus = _tier(n, u), str(links.at[u, "bus1"])
        restart_sn = restarts.get(u, 0)
        restart_h = float(sum(w[(start + out_span + i) % len(w)] for i in range(restart_sn)))
        made, tpu = _output(n, u, sns), PP.t_per_unit(n, bus)
        lost = _Lag([made], [restart_sn], np.zeros(len(w)), w).of(start, hours)[1] if u in restarts else 0.0
        unserved = None
        if tier == "safety":
            draw = np.clip(n.links_t.p0[u].reindex(sns).fillna(0.0).to_numpy(dtype=float), 0.0, None)
            unserved = _Lag([draw], [0], np.zeros(len(w)), w).of(start, hours)[1]
        rows.append({"unit": u, "tier": tier, "product": bus,
                     "rate_t_h": None if tpu is None else float(made[start]) * tpu,
                     "restart_snapshots": restart_sn, "restart_h": restart_h,
                     "down_h": hours + restart_h if u in restarts else 0.0,
                     "gross_t": None if tpu is None else lost * tpu, "unserved_mwh": unserved})
    products = []
    for bus, lag in _lags(n, sns, restarts).items():
        tpu = PP.t_per_unit(n, bus)
        row = {"product": bus, "window_h": max(r["down_h"] for r in rows if r["product"] == bus),
               "inventory_t": None, "gross_t": None, "covered_t": None, "undelivered_t": None,
               "value_eur_per_t": None, "lost_eur": None, "flag": None}
        products.append(row)
        if tpu is None:
            row["flag"] = "tonne_factor_missing"
            continue
        undelivered, gross = (x * tpu for x in lag.of(start, hours))
        if lag.limited and lag.limited not in flags:
            flags.append(lag.limited)
        row.update(inventory_t=float(lag.level[(start - 1) % len(w)]) * tpu, gross_t=gross,
                   covered_t=gross - undelivered, undelivered_t=undelivered)
        value = _value(n, bus, tpu, lost_load)
        if value is None:
            row["flag"] = "lost_production_value_missing"
        else:
            row.update(value_eur_per_t=value, lost_eur=undelivered * value)
    return {"period": period, "start": start, "hours": hours, "outage_snapshots": out_span,
            "units": rows, "products": products, "flags": flags}


# ── the failure-mode sweep's link outages (ticket 08b, FMEA class B) ────────


def _year_hours(period) -> float:
    """The period year's hours (24 × 365 or 366); `metrics.HOURS_PER_YEAR` on a single-period network."""
    try:
        return 24.0 * (366 if pd.Timestamp(year=int(period), month=1, day=1).is_leap_year else 365)
    except (TypeError, ValueError):
        return HOURS_PER_YEAR


def _active(n, comp: str, period) -> pd.Series:
    """The frame's assets active in `period` (build_year/lifetime and ``active``; the static column on one period)."""
    from services.adequacy.activity import active_mask

    return active_mask(n, comp, "ALL" if period is None else int(period))


def _with_capacity(df: pd.DataFrame, nom: str) -> pd.Series:
    """Assets with a rating above 0: ``nom``, or its solved ``nom_opt`` when extendable. An unbuilt extendable
    (0 and 0) is no path."""
    fixed = pd.to_numeric(df[nom], errors="coerce").fillna(0.0)
    if f"{nom}_opt" not in df.columns or f"{nom}_extendable" not in df.columns:
        return fixed > 0
    opt = pd.to_numeric(df[f"{nom}_opt"], errors="coerce").fillna(0.0)
    return (fixed > 0) | (df[f"{nom}_extendable"].astype(bool) & (opt > BUILT))


def _usable(n, comp: str, nom: str, period) -> list[str]:
    df = getattr(n, comp.lower() + "s" if comp != "StorageUnit" else "storage_units")
    if df.empty:
        return []
    keep = _active(n, comp, period).reindex(df.index).fillna(False).astype(bool) & _with_capacity(df, nom)
    return [str(x) for x in df.index[keep.to_numpy()]]


def _ports(links: pd.DataFrame, name) -> tuple[list[str], list[str]]:
    """A Link's (inputs, outputs): bus0, then every busN (N ≥ 2) by the sign of its efficiencyN; bus1 is an output."""
    ins, outs = [str(links.at[name, "bus0"])], [str(links.at[name, "bus1"])]
    for col in links.columns:
        if col.startswith("bus") and col[3:].isdigit() and int(col[3:]) >= 2:
            bus = str(links.at[name, col] or "")
            eff = pd.to_numeric(links.at[name, f"efficiency{col[3:]}"], errors="coerce") \
                if f"efficiency{col[3:]}" in links.columns else float("nan")
            if not bus or not math.isfinite(eff) or eff == 0:
                continue
            (ins if eff < 0 else outs).append(bus)
    return ins, outs


def _feedstock_buses(n, unit: str) -> list[str]:
    """A process unit's input product buses: bus0 when it is a product bus, and every busN with efficiencyN < 0."""
    ins, _ = _ports(n.links, unit)
    return [b for i, b in enumerate(ins) if i > 0 or PP.is_product_bus(n, b)]


def _cut_off(n, link: str, period=None) -> tuple[list[str], list[str]]:
    """(units, flags) of `units_cut_off`, with the feedstock-inventory flag."""
    from services.adequacy.slack import slack_generator_mask
    from models.process_unit import product_roles

    links = n.links
    usable_links = _usable(n, "Link", "p_nom", period)
    active = set(usable_links)
    process = [u for u in (str(x) for x in links.index[process_mask(links)]) if u in active]
    feed = {u: _feedstock_buses(n, u) for u in process}
    feedstock = {b for bs in feed.values() for b in bs}
    gens = n.generators
    slack = set(gens.index[slack_generator_mask(gens).to_numpy()]) if len(gens) else set()
    roles = product_roles(n)                      # a buy-in is a producer; the shortfall is an LP term, never one
    sources = {str(gens.at[g, "bus"]) for g in _usable(n, "Generator", "p_nom", period)
               if g not in slack and roles.get(g, PP.BUY_IN) == PP.BUY_IN}
    sources |= {str(n.storage_units.at[s, "bus"]) for s in _usable(n, "StorageUnit", "p_nom", period)}
    stored = {str(n.stores.at[s, "bus"]) for s in _usable(n, "Store", "e_nom", period)}
    sources |= {b for b in stored if b not in feedstock and not PP.is_product_bus(n, b)}
    base: dict[str, set[str]] = {}

    def edge(edges, a, b):
        edges.setdefault(a, set()).add(b)

    for comp, nom in (("Line", "s_nom"), ("Transformer", "s_nom")):
        df = getattr(n, comp.lower() + "s")
        for name in _usable(n, comp, nom, period):
            a, b = str(df.at[name, "bus0"]), str(df.at[name, "bus1"])
            edge(base, a, b)
            edge(base, b, a)
    for name in usable_links:
        if name == link or name in feed:
            continue
        ins, outs = _ports(links, name)
        for b in outs:
            edge(base, ins[0], b)
        if float(links.at[name, "p_min_pu"]) < 0:
            edge(base, outs[0], ins[0])
    # A process unit's own outage stops it; any other stops when an input has no path from a source (its
    # electricity bus0, or a feedstock with no producer left), to a fixed point: a stopped unit starves the next.
    stopped = {link} & set(process)
    while True:
        edges = {a: set(bs) for a, bs in base.items()}
        for u in process:
            if u not in stopped:
                ins, outs = _ports(links, u)
                for b in outs:
                    edge(edges, ins[0], b)
        seen, todo = set(), list(sources)
        while todo:
            b = todo.pop()
            if b in seen:
                continue
            seen.add(b)
            todo.extend(edges.get(b, ()))
        more = {u for u in process if u not in stopped and any(b not in seen for b in _ports(links, u)[0])}
        if not more:
            break
        stopped |= more
    flags = [FEEDSTOCK_INVENTORY_NOT_CREDITED] if any(
        b in stored for u in stopped for b in feed[u]) else []
    return [u for u in process if u in stopped], flags


def units_cut_off(n, link: str, period=None) -> list[str]:
    """The process units a forced outage of `link` leaves with no supply in `period`, first order: an input with no
    path from a source over the components active in that period. Sources are Generators (no LP slack, no
    shortfall), StorageUnits and Stores off product and feedstock buses; paths run over Lines, Transformers (both
    ways) and the remaining Links (inputs → outputs, and back when p_min_pu < 0), each with a rating above 0. A
    unit's inputs are its bus0 and its feedstocks (`_feedstock_buses`); a running process unit carries its inputs to
    its outputs, so a stopped one can starve the next (closed to a fixed point). A process unit's own outage stops
    it. A path is not a capacity: a unit still reachable counts as supplied; a feedstock tank is not credited
    (`FEEDSTOCK_INVENTORY_NOT_CREDITED`, conservative)."""
    return _cut_off(n, link, period)[0]


def expected_outage_loss(n, link: str, mttr_hours: float, q: float, lost_load=None) -> dict:
    """A class-B link outage's lost production per year, per period: the units it cuts off in that period
    (`units_cut_off`), the event = the mean over every start snapshot (stores-weighted) and over the outage's length,
    spread around the mean repair time (module docstring), and per year = occurrence × event, occurrence = the year's
    hours × q / MTTR. Beside it, per year: the same with every outage of exactly the mean length
    (``lost_t_per_year_at_mean_length``) and all the output lost, delivered from the tank or not
    (``gross_t_per_year``)."""
    periods = list(n.snapshots.get_level_values(0).unique()) if isinstance(n.snapshots, pd.MultiIndex) else [None]
    cut = {p: _cut_off(n, link, p) for p in periods}
    stopped = {u for units, _ in cut.values() for u in units}
    out = {"stopped_units": [str(u) for u in n.links.index if str(u) in stopped], "flags": [],
           "source_set": "Generators (no slacks or shortfalls), StorageUnits and Stores off product and feedstock "
                         "buses, active in the period, reached over Lines, Transformers and the remaining Links",
           "by_period": {}}
    if not stopped:
        return out
    if not (mttr_hours and math.isfinite(mttr_hours) and mttr_hours > 0):
        out["flags"].append(MTTR_MISSING)
        return out
    mttr = float(mttr_hours)
    for p in periods:
        units, cut_flags = cut[p]
        if not units:
            continue
        sns = _period_index(n, p)
        share = _weights(n, sns) / _weights(n, sns).sum()
        flags = list(cut_flags)
        occ = _year_hours(p) * q / mttr
        products = []
        for bus, lag in _lags(n, sns, _restarts(n, units)[0]).items():
            tpu = PP.t_per_unit(n, bus)
            row = {"product": bus, "undelivered_t_per_event": None, "lost_t_per_year": None,
                   "lost_t_per_year_at_mean_length": None, "gross_t_per_year": None, "lost_eur_per_year": None,
                   "flag": None}
            products.append(row)
            if tpu is None:
                row["flag"] = "tonne_factor_missing"
                continue
            if not _repeats(n, bus, sns) and TANK_NOT_REPEATING not in flags:
                flags.append(TANK_NOT_REPEATING)
            if (n.stores.loc[n.stores.bus.astype(str) == bus, "standing_loss"] > 0).any() and TANK_LOSES not in flags:
                flags.append(TANK_LOSES)
            starts = [k for k in range(len(sns)) if share[k] > 0]
            if lag.points(mttr) * len(starts) > lag.ALL:
                # Too much for one read of the page: every start at the figure of the outage's own length.
                short = lag.PIECES * float(lag.w.max()) / mttr > len(lag.w)
                bound = lag._ceiling(mttr, REPAIR_TOO_SHORT if short else REPAIR_TOO_LONG)
                at = [(1.0, bound, bound)]
            else:
                at = [(share[k], lag.mean(k, mttr), lag.of(k, mttr)) for k in starts]
            if lag.limited and lag.limited not in flags:
                flags.append(lag.limited)
            if not all(math.isfinite(x) for _, spread, fixed in at for x in (*spread, *fixed)):
                continue  # beyond the largest number: no figure, the flag says why
            event = float(sum(x * spread[0] for x, spread, _ in at)) * tpu
            row.update(undelivered_t_per_event=event, lost_t_per_year=occ * event,
                       lost_t_per_year_at_mean_length=occ * float(sum(x * fixed[0] for x, _, fixed in at)) * tpu,
                       gross_t_per_year=occ * float(sum(x * spread[1] for x, spread, _ in at)) * tpu)
            value = _value(n, bus, tpu, lost_load)
            if value is None:
                row["flag"] = "lost_production_value_missing"
            else:
                row["lost_eur_per_year"] = occ * event * value
        out["by_period"]["_" if p is None else str(int(p))] = {
            "stopped_units": units, "occurrence_per_year": occ, "outage_hours": mttr, "flags": flags,
            "products": products}
    return out


def lost_production_summary(n, lost_load=None) -> list[dict]:
    """A solve's own lost production per product (the shortfall accessor, `process_products.shortfalls`): tonnes on
    `snapshot_weightings.generators`, EUR on `objective` at the price the LP gave it. None and flagged when the
    dispatch is not known (never 0). Empty on a network with no product shortfall."""
    wg = n.snapshot_weightings.generators.reindex(n.snapshots).to_numpy(dtype=float)
    wo = n.snapshot_weightings.objective.reindex(n.snapshots).to_numpy(dtype=float)
    out = []
    for s in PP.shortfalls(n, lost_load):
        tpu = PP.t_per_unit(n, s.bus)
        if s.p is None:
            out.append({"product": s.bus, "source": s.source, "lost_t": None, "lost_eur": None, "flag": s.flag})
            continue
        p = s.p.to_numpy(dtype=float).clip(min=0.0)
        out.append({"product": s.bus, "source": s.source,
                    "lost_t": float((p * wg).sum()) * tpu if tpu is not None else None,
                    "lost_eur": float((p * wo * s.cost.to_numpy(dtype=float)).sum()) if s.value is not None else None,
                    "flag": s.flag or (None if tpu is not None else "tonne_factor_missing")
                    or (None if s.value is not None else "lost_production_value_missing")})
    return out
