# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
One investment period of a solved network as plain arrays, for the simulation of what a system delivers while machines
are out (issue 16, part 1).

``read_system`` says what can fail (generators, links, product stores) with its outage data, what every hour allows, what
is demanded and in which order it is served. It draws nothing and solves nothing.

* Lines and transformers join their buses without limit while they are active, as ``mc.py``'s single area does.
* Batteries are ``mc.py``'s own (``snapshot_inputs``), reduced by their failure rate.
* What the simulation cannot follow is refused by name (``SystemRefusal``); what is left out is named in ``ProductSystem.notes``.
* A machine or battery without outage data never fails here. Its ``q`` is None, so that a result can name it.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from services.adequacy.metrics import HOURS_PER_YEAR

__all__ = [
    "LATE_SHIPMENT",
    "MAKE_UP_HOURS",
    "WINDOW",
    "BuyIn",
    "Flow",
    "Machine",
    "ProductTerms",
    "ProductSystem",
    "SystemRefusal",
    "Store",
    "Unit",
    "at_ends",
    "ranges_of",
    "read_system",
]

#: Hours one plan looks ahead; a make-up period is at least this long.
WINDOW = 48
#: Make-up period of a missed delivery (LATE-DELIVERY-1). Heat, cooling and what the app can't tell apart from
#: electricity have none until their delivery terms say so (GK A2).
MAKE_UP_HOURS = 720


#: The end of the note on a contract that pauses between shipments. A result that reaches a goal only through late
#: deliveries has to name it (part 2).
LATE_SHIPMENT = "is counted as made up hour by hour, as it is produced. In reality it needs a ship of its own."


class SystemRefusal(ValueError):
    """The network holds something this simulation cannot follow; the message names it."""


@dataclass(frozen=True)
class ProductTerms:
    """The delivery terms of the product at ``bus``. ``make_up_hours`` None: what is usual for the product, which
    ``read_system`` fills in. ``delivery_limit``: the most its delivery connection carries in an hour, in the bus's
    unit; None when nobody has said."""

    bus: str
    make_up_hours: int | None = None
    delivery_limit: float | None = None


@dataclass(frozen=True)
class Machine:
    """What can fail: ``name`` as the simulation draws it. ``q`` None: no failure data, so it never fails here.
    ``range``: the ``assumed_ranges.Range`` its data come from; ``q`` and ``mttr_hours`` are then its bad end."""

    name: str
    q: float | None
    mttr_hours: float
    source: str
    range: object = None


@dataclass(frozen=True)
class Unit:
    """How a link may run that is either off or above a minimum load. Shares are of its full size."""

    load: float  # MW at ``ports[0]`` it takes at least while it runs
    size: float  # MW
    least_on: int  # hours it runs at least once started
    least_off: int  # hours from a stop to the next start
    up: float  # share by which it can rise in an hour
    down: float
    start: float  # share it can reach in the hour it starts
    stop: float  # share from which it can stop on purpose


@dataclass(frozen=True)
class Flow:
    """A generator or link: MW at ``ports[0]`` between ``low`` and ``high``, and what it gives (+) or takes (-).
    ``unit``: None for one that can run at any load."""

    machine: str
    ports: tuple  # ((bus index, factor per hour (H,)), ...)
    low: np.ndarray
    high: np.ndarray
    unit: Unit | None = None


@dataclass(frozen=True)
class Store:
    machine: str | None  # None: a battery, which mc.py reduces instead of drawing
    bus: int
    floor: np.ndarray
    size: np.ndarray
    power_in: float
    power_out: float
    eff_in: float
    eff_out: float
    keeps: float  # share of the content left after an hour
    reduced_by: Machine | None = (
        None  # a battery's failure data, already in its size and power
    )

    @property
    def battery(self) -> bool:
        return self.machine is None


@dataclass(frozen=True)
class BuyIn:
    """Product that can be bought at ``bus``: at most ``high`` an hour, for ``price`` EUR per unit of the bus."""

    name: str
    bus: int
    high: np.ndarray
    price: np.ndarray  # NaN where the design states none


@dataclass(frozen=True)
class ProductSystem:
    """One period of a system, per modelled hour. ``year``: the modelled hours that make up the year, in order."""

    buses: tuple
    flows: tuple
    stores: tuple
    demand: dict  # {bus index: (H,)}
    ranks: tuple  # groups of bus indices, the first group is served first
    products: dict  # {bus name: (bus index, ProductTerms)}
    machines: tuple
    year: np.ndarray
    notes: tuple = ()
    buy_ins: tuple = ()  # never part of what the system delivers
    #: Planned stops that are counted: ``((machine, hours of the year it is out), ...)``. They are in the limits of
    #: each hour, so a year without outages has them and a failure in one counts nothing twice.
    planned: tuple = ()
    #: A sentence for each planned stop that is not counted. A result with one cannot show that a goal is reached.
    not_counted: tuple = ()


def _hours(n, start: int, end: int, notes: list) -> tuple[np.ndarray, np.ndarray]:
    """``(steps, year)``: the snapshot behind every modelled hour of the period, and the hours that make up a year.

    A step of several hours becomes that many equal hours. A window is a run of steps with one weight and no jump in
    the dates. It is repeated as often as it stands for before the next one begins, so stores and outages go on
    through the repeats."""
    from services.adequacy.activity import period_blocks
    from services.adequacy.mc import step_clock

    stores = n.snapshot_weightings["stores"].to_numpy(dtype=float)
    weight = n.snapshot_weightings["generators"].to_numpy(dtype=float)[start:end]
    step_h, _clock = step_clock(n.snapshots, stores, period_blocks(n.snapshots))
    length = np.ones(end - start) if step_h is None else np.asarray(step_h)[start:end]
    whole = np.round(length).astype(int)
    if np.any(whole < 1) or not np.allclose(length, whole):
        raise SystemRefusal(
            "The product simulation needs time steps of whole hours. This project has steps of "
            f"{length.min():g} h."
        )
    steps = np.repeat(np.arange(start, end), whole)
    times = np.repeat(weight / whole, whole)
    if np.any(times <= 0.0):
        raise SystemRefusal(
            "The product simulation needs a weight above 0 in every time step."
        )
    jump = np.zeros(steps.size - 1, dtype=bool)
    dates = n.snapshots
    if isinstance(dates, pd.MultiIndex):
        dates = dates.get_level_values(-1)
    if isinstance(dates, pd.DatetimeIndex):
        gap = np.diff(dates[start:end].to_numpy()) / np.timedelta64(1, "h")
        jump[np.cumsum(whole)[:-1] - 1] = ~np.isclose(gap, whole[:-1])
    cut = np.flatnonzero(jump | ~np.isclose(times[1:], times[:-1])) + 1
    year, done, left_out = [], 0.0, 0
    for part in np.split(np.arange(steps.size), cut):
        # Rounded on the running total, so that many parts still add up to a year.
        begin = round(done)
        done += times[part[0]] * part.size
        stands_for = round(done) - begin
        left_out += max(0, part.size - stands_for)
        if stands_for > part.size and part.size < 24:
            raise SystemRefusal(
                "The product simulation repeats modelled hours as they follow each other, so the weights have to stay "
                f"the same for a day or longer. Here they change after {part.size} h."
            )
        if stands_for > part.size and part.size % 24:
            notes.append(
                f"A window of {part.size:,} modelled hours is repeated. It is not made of whole days, so the time of "
                "day jumps at every repeat."
            )
        year.append(np.resize(part, stands_for))
    if left_out > 48:
        raise SystemRefusal(
            f"The weights are so far below 1 that {left_out:,} modelled hours would be left out. The product "
            "simulation follows one year at a time."
        )
    year = np.concatenate(year)
    # A year of 52 weeks, a leap year, and a day of rounding.
    if not HOURS_PER_YEAR - 24 <= year.size <= HOURS_PER_YEAR + 48:
        raise SystemRefusal(
            f"The modelled hours stand for {year.size:,} h with their weights. The product simulation needs a "
            f"year of {HOURS_PER_YEAR:,.0f} h."
        )
    return steps, year


def _joined(n, label, notes: list) -> dict:
    """``{bus: the bus that stands for it}``: buses joined by lines and transformers of the period with any
    capacity are one place."""
    from services.adequacy.activity import active_mask

    root, joined = {str(b): str(b) for b in n.buses.index}, False

    def find(b):
        while root[b] != b:
            root[b] = root[root[b]]
            b = root[b]
        return b

    for component in ("lines", "transformers"):
        frame, there = getattr(n, component), active_mask(n, component, label)
        for x in frame.index[there.reindex(frame.index).to_numpy(dtype=bool)]:
            built = bool(frame.at[x, "s_nom_extendable"])
            if not float(frame.at[x, "s_nom_opt" if built else "s_nom"]) > 0.0:
                continue
            root[find(str(frame.at[x, "bus1"]))] = find(str(frame.at[x, "bus0"]))
            joined = True
    if joined:
        notes.append(
            "Lines and transformers carry any amount and never fail in this simulation."
        )
    return {b: find(b) for b in root}


def _failure(params, component: str, name: str, drawn_as: str) -> Machine:
    from services.adequacy.occurrence import (
        OutageRateError,
        basis_refusal,
        rate_is_usable,
        refuse_bases,
    )

    row = params[component].loc[name]
    source = str(row["source"])
    if source == "missing":
        return Machine(drawn_as, None, math.nan, source)
    if (why := basis_refusal(row)) is not None:
        refuse_bases([f"{name} ({why})"], component)
    if not rate_is_usable(row["rate"]):
        raise OutageRateError(
            f"The outage rate of “{name}” is {row['rate']}. It has to be from 0 to below 1."
        )
    q, mttr = float(row["rate"]), float(row["mttr_hours"])
    if bool(row["outages_in_availability"]):
        q = 0.0  # its availability series already holds them
    if q > 0.0 and not (math.isfinite(mttr) and mttr > 0.0):
        raise OutageRateError(f"“{name}” has an outage rate but no repair time.")
    known = None if bool(row["outages_in_availability"]) else row["range"]
    return Machine(drawn_as, q, mttr if q > 0.0 else 1.0, source, known)


def _ramps(n, component: str, name: str) -> tuple:
    """The share of its size by which ``name`` can rise and fall from one step to the next, at least; 1 is no limit."""
    out = []
    for attr in ("ramp_limit_up", "ramp_limit_down"):
        over_time = getattr(n, f"{component}_t").get(attr)
        if over_time is not None and name in over_time.columns:
            limit = over_time[name].min()
        else:
            limit = getattr(n, component)[attr].get(name, math.nan)
        out.append(min(1.0, limit) if limit == limit else 1.0)
    return tuple(out)


def _unit(row, size: float, load: np.ndarray, ramps: tuple, steps) -> Unit | None:
    """``row``'s limits per hour: PyPSA counts its times and ramps in steps. None when nothing holds it back."""
    fixed = bool(row["committable"])
    up, down = ramps
    if not fixed and min(up, down) >= 1.0 and not np.any(load > 0.0):
        return None
    lasts = np.unique(np.bincount(steps)[steps])
    if lasts.size > 1:
        raise SystemRefusal(
            f"“{row.name}” has a minimum load or a ramp limit, which the product simulation cannot follow in steps of "
            "different length."
        )
    if np.ptp(load) > 0.0:
        raise SystemRefusal(
            f"The minimum load of “{row.name}” changes over time, which the product simulation cannot follow yet."
        )
    hours = int(lasts[0])
    # A link without on/off states rises from nothing at its ramp, as in the plan, and never stops on purpose. No start
    # stays below the minimum.
    start, stop = up / hours, 0.0
    if fixed:
        start, stop = (
            1.0 if math.isnan(x := float(row[f"ramp_limit_{end}"])) else x
            for end in ("start_up", "shut_down")
        )
    return Unit(
        load=float(load.max()),
        size=size,
        least_on=hours * int(row["min_up_time"]) if fixed else 0,
        least_off=hours * int(row["min_down_time"]) if fixed else 0,
        up=min(1.0, up / hours),
        down=min(1.0, down / hours),
        start=min(1.0, max(start, load.max() / size)),
        stop=min(1.0, stop),
    )


def _connections(n, machines: dict) -> dict:
    """``{link: the machine that stands for it}`` where links are one physical connection."""
    if "physical_connection" not in n.links.columns:
        return {}
    groups: dict = {}
    for link, text in n.links["physical_connection"].items():
        name = text.strip() if isinstance(text, str) else ""
        if name and f"link:{link}" in machines:
            groups.setdefault(name, []).append(f"link:{link}")
    stands: dict = {}
    for name, links in groups.items():
        first = machines[links[0]]
        for link in links:
            other = machines[link]
            if (first.q, first.q and first.mttr_hours, first.range) != (
                other.q,
                other.q and other.mttr_hours,
                other.range,
            ):
                raise SystemRefusal(
                    f"“{first.name.removeprefix('link:')}” and “{link.removeprefix('link:')}” are one connection "
                    f"(“{name}”) but have different outage data. Give both the same."
                )
            stands[link] = first.name
    return stands


def read_system(
    n,
    *,
    period=None,
    terms: Sequence[ProductTerms] = (),
    priority: Sequence[str] = (),
    cfg=None,
    windows: Sequence = (),
) -> ProductSystem:
    """One investment period of the solved network ``n`` (None on a network without periods), copied under the caller's
    lock. ``terms``: delivery terms that differ from the default. ``priority``: load buses, the first is served first;
    those left out follow, electricity before products and products by their lost-production value. ``windows``: the
    project's planned stops (``ram_inputs.Window``), by the name of the generator, link or store."""
    from services.adequacy.activity import ActivityContext, period_blocks
    from services.adequacy.demand import demand_frame_for
    from services.adequacy.energization import capped_mw
    from services.adequacy.occurrence import resolve_outage_params
    from services.adequacy.slack import slack_generator_mask
    from services.process_products import generator_role

    blocks = period_blocks(n.snapshots)
    at = {b[0]: (i, *b[1:]) for i, b in enumerate(blocks)}
    label = "ALL" if period is None else period
    if label not in at:
        raise SystemRefusal(
            f"The project has no period {period}; it has {', '.join(map(str, at))}."
        )
    block, start, end = at[label]
    notes: list[str] = []
    steps, year = _hours(n, start, end, notes)

    place = _joined(n, label, notes)
    buses = tuple(dict.fromkeys(place.values()))
    index = {b: buses.index(p) for b, p in place.items()}
    unread, loaded = _unread(n), set(n.loads["bus"].astype(str))
    if served := sorted(unread & loaded):
        notes.append(
            f"The carrier of {', '.join(f'“{b}”' for b in served)} is not known, so what is delivered there counts as a "
            "product, not as electricity. Naming the carrier settles it."
        )
    electric = {index[b] for b in _electric(n, unread) if b in index}
    params = {
        c: resolve_outage_params(n, c)
        for c in ("generators", "links", "stores", "storage_units")
    }

    def series(component: str, attr: str, name: str) -> np.ndarray:
        return dense[component, attr][name].to_numpy(dtype=float)[steps]

    ports = [
        "",
        *(
            c[3:]
            for c in n.links.columns
            if c.startswith("bus") and c[3:].isdigit() and int(c[3:]) > 1
        ),
    ]
    dense = {
        (component, attr): n.get_switchable_as_dense(component, attr)
        for component, attrs in (
            ("Generator", ("p_max_pu", "p_min_pu", "marginal_cost")),
            ("Link", ("p_max_pu", "p_min_pu", *(f"efficiency{p}" for p in ports))),
            ("Store", ("e_max_pu", "e_min_pu", "standing_loss")),
            ("StorageUnit", ("p_max_pu", "p_min_pu")),
        )
        for attr in attrs
    }

    def numbers(values: np.ndarray, name: str, what: str) -> np.ndarray:
        if not np.all(np.isfinite(values)):
            raise SystemRefusal(
                f"The {what} of “{name}” is not a number in every hour."
            )
        return values

    notes += _limits_of_the_plan(n, cfg)

    flows: list[Flow] = []
    stores: list[Store] = []
    machines: dict[str, Machine] = {}
    absent: set[str] = set()  # no size in this period

    # Generators: no slack and no missing product; bought-in product stands apart.
    offers: list[BuyIn] = []
    gens = n.generators
    slack = slack_generator_mask(gens)
    active = ActivityContext(n, "generators", blocks)
    for g in map(str, gens.index):
        size = active.capacity_by_period(g, gens.loc[g])[block]
        if size <= 0.0:
            absent.add(g)
        if size <= 0.0 or bool(slack[g]):
            continue
        if role := generator_role(n, g)[0]:
            if role == "shortfall":
                continue
            if math.isfinite(float(gens.at[g, "e_sum_max"])):
                notes.append(
                    f"“{g}” buys product in up to an amount for the year. That is not counted yet, so what it could "
                    "supply is left out."
                )
                continue
            high = numbers(size * series("Generator", "p_max_pu", g), g, "capacity")
            price = series("Generator", "marginal_cost", g)
            priced = np.isfinite(price) & (price > 0.0)
            offers.append(
                BuyIn(
                    g,
                    index[str(gens.at[g, "bus"])],
                    np.clip(high, 0.0, None),
                    np.where(priced, price, math.nan),
                )
            )
            continue
        if float(gens.at[g, "sign"]) != 1.0:
            raise SystemRefusal(
                f"“{g}” takes power instead of giving it. Enter it as a load."
            )
        if (
            bool(gens.at[g, "committable"])
            or series("Generator", "p_min_pu", g).max() > 0.0
            or min(_ramps(n, "generators", g)) < 1.0
        ):
            notes.append(
                f"The minimum load, start-up and ramp limits of “{g}” are not counted, as in the electricity simulation."
            )
        if math.isfinite(float(gens.at[g, "e_sum_max"])):
            raise SystemRefusal(
                f"“{g}” has an energy limit for the year, which the product simulation cannot follow yet."
            )
        machines[g] = _failure(params, "generators", g, g)
        high = numbers(size * series("Generator", "p_max_pu", g), g, "available power")
        high = np.clip(high, 0.0, None)
        flows.append(
            Flow(
                g,
                ((index[str(gens.at[g, "bus"])], np.ones(steps.size)),),
                np.zeros(steps.size),
                high,
            )
        )

    batteries, their_rows = _batteries(n, cfg, steps, index, electric, params, notes)
    stores += batteries

    links = n.links
    active = ActivityContext(n, "links", blocks)
    for x in map(str, links.index):
        size = active.capacity_by_period(x, links.loc[x])[block]
        if size <= 0.0:
            absent.add(x)
        if size <= 0.0 or ("links", x) in their_rows:
            continue
        high = capped_mw(
            n, x, size * dense["Link", "p_max_pu"][x].to_numpy(dtype=float)
        )[steps]
        numbers(high, x, "available power")
        low = numbers(size * series("Link", "p_min_pu", x), x, "minimum load")
        unit = _unit(
            links.loc[x], size, np.clip(low, 0.0, None), _ramps(n, "links", x), steps
        )
        if unit and np.any(low < 0.0):
            raise SystemRefusal(
                f"“{x}” runs in both directions and has on/off states or a ramp limit, which the product simulation "
                "cannot follow."
            )
        there = [(index[str(links.at[x, "bus0"])], -np.ones(steps.size))]
        for p in ports:
            bus = str(links.at[x, f"bus{p or 1}"] or "")
            if bus in index:
                factor = numbers(series("Link", f"efficiency{p}", x), x, "efficiency")
                there.append((index[bus], factor))
        machines[f"link:{x}"] = _failure(params, "links", x, f"link:{x}")
        flows.append(
            Flow(
                f"link:{x}",
                tuple(there),
                np.minimum(low, 0.0),
                np.clip(high, 0.0, None),
                unit,
            )
        )

    frame = n.stores
    active = ActivityContext(n, "stores", blocks)
    for x in map(str, frame.index):
        if ("stores", x) in their_rows:
            continue
        row = frame.loc[x]
        if not math.isfinite(row["e_nom_opt" if row["e_nom_extendable"] else "e_nom"]):
            raise SystemRefusal(f"The size of “{x}” is not a number.")
        size = float(active.capacity_by_period(x, row)[block])
        if size <= 0.0:
            continue
        bus = index[str(row["bus"])]
        if bus in electric:
            notes.append(
                f"“{x}” stores electricity but has no power rating, so it is left out."
            )
            continue
        name = f"store:{x}"
        floor = size * series("Store", "e_min_pu", x)
        if np.any(floor < 0.0):
            raise SystemRefusal(
                f"The lowest level of “{x}” is below 0. The product simulation needs 0 or more."
            )
        loss = numbers(series("Store", "standing_loss", x), x, "standing loss")
        if np.ptp(loss) > 0.0:
            raise SystemRefusal(
                f"The standing loss of “{x}” changes over time, which the product simulation cannot follow yet."
            )
        if float(row["sign"]) != 1.0:
            raise SystemRefusal(f"“{x}” has a sign other than 1. Set it to 1.")
        machines[name] = _failure(params, "stores", x, name)
        stores.append(
            Store(
                machine=name,
                bus=bus,
                floor=floor,
                size=size * series("Store", "e_max_pu", x),
                power_in=math.inf,
                power_out=math.inf,
                eff_in=1.0,
                eff_out=1.0,
                keeps=1.0 - float(loss[0]),
            )
        )

    demand: dict[int, np.ndarray] = {}
    scaled = demand_frame_for(n, cfg, demand_scaled_in_place=False)
    for x in n.loads.index:
        if not bool(n.loads.at[x, "active"]):
            continue
        mw = (
            scaled[x].to_numpy(dtype=float)[steps]
            if scaled is not None and x in scaled.columns
            else np.full(steps.size, float(n.loads.at[x, "p_set"]))
        )
        if np.any(mw < 0.0) or not np.all(np.isfinite(mw)):
            raise SystemRefusal(
                f"The demand of “{x}” has to be 0 or more in every hour."
            )
        if mw.any() and float(n.loads.at[x, "sign"]) != -1.0:
            raise SystemRefusal(
                f"“{x}” is a load with a sign other than -1. Set it to -1, or enter what it supplies as a generator."
            )
        if mw.any():
            bus = index[str(n.loads.at[x, "bus"])]
            demand[bus] = demand.get(bus, 0.0) + mw

    ranks = _ranks(n, buses, index, electric, demand, priority, notes)
    given = {t.bus: t for t in terms}
    products = {}
    none_late = {index[b] for b in (unread | _served_at_once(n)) & loaded if b in index}
    for bus in (b for group in ranks for b in group):
        if bus in electric:
            continue
        t = given.pop(buses[bus], ProductTerms(buses[bus]))
        if t.make_up_hours is None:
            t = replace(t, make_up_hours=0 if bus in none_late else MAKE_UP_HOURS)
            if bus in none_late:
                notes.append(
                    f"What is missed at “{t.bus}” can't come in late, as no delivery terms say that it may."
                )
        if t.make_up_hours != int(t.make_up_hours) or not (
            t.make_up_hours == 0 or t.make_up_hours >= WINDOW
        ):
            raise SystemRefusal(
                f"The make-up period of “{t.bus}” has to be 0 h or a whole number of hours from {WINDOW} on."
            )
        if t.delivery_limit is not None and not t.delivery_limit >= demand[bus].max():
            raise SystemRefusal(
                f"The delivery connection of “{t.bus}” carries {t.delivery_limit:g} an hour, less than the "
                f"contract's {demand[bus].max():g}."
            )
        if t.make_up_hours and demand[bus].min() <= 0.0 < demand[bus].max():
            notes.append(f"What a shipment of “{t.bus}” misses {LATE_SHIPMENT}")
        products[t.bus] = (bus, t)
    if given:
        raise SystemRefusal(
            f"No product is delivered at {', '.join(f'“{b}”' for b in given)}."
        )

    stands = _connections(n, machines)
    named = [f.machine for f in flows]
    flows = [replace(f, machine=stands.get(f.machine, f.machine)) for f in flows]
    kept = tuple(m for name, m in machines.items() if stands.get(name, name) == name)
    bought = _buy_ins(offers, products, buses, notes)
    system = ProductSystem(
        buses,
        tuple(flows),
        tuple(stores),
        demand,
        ranks,
        products,
        kept,
        year,
        tuple(notes),
        bought,
    )
    if not windows:
        return system
    hours = _hours_of_the_year(n, start, steps, year)
    from services.solver.process_uc import process_mask

    process = frozenset(links.index[process_mask(links)].astype(str))
    return _with_stops(system, windows, named, hours, absent, process)


def _hours_of_the_year(n, start: int, steps, year) -> np.ndarray | str:
    """The hour of the 365-day year behind every position of ``year`` (-1: none), or why there is none.

    A modelled hour on its date keeps it the first time it comes (``ram_inputs._step_starts``; 29 February reads as
    28 February there). Every other position has no season: hours that stand for more time than they last, and a
    stretch that is repeated to fill the year. These count on from the position before them, the first one from the
    first modelled hour of the period, as ``ram_inputs.window_copies`` does it for the electricity simulation. An
    hour of the year is given once at most that way, so a year of more than 8,760 positions repeats no stop."""
    from services.adequacy.maintenance import MaintenanceError
    from services.adequacy.ram_inputs import YEAR_H, _step_starts

    try:
        hoy, _step, weighted = _step_starts(
            n.snapshots, n.snapshot_weightings["generators"].to_numpy(dtype=float)
        )
    except MaintenanceError as why:
        return str(why)
    first = np.zeros(year.size, dtype=bool)
    first[np.unique(year, return_index=True)[1]] = True
    on_date = first & ~weighted[steps[year]]
    dated = (hoy[steps[year]] + year - np.searchsorted(steps, steps[year])) % YEAR_H
    given = np.zeros(YEAR_H, dtype=bool)
    given[dated[on_date]] = True
    out, hour = np.full(year.size, -1), int(hoy[start]) - 1
    for p in range(year.size):
        if on_date[p]:
            out[p] = hour = int(dated[p])
            continue
        hour = (hour + 1) % YEAR_H
        if not given[hour]:
            given[hour] = True
            out[p] = hour
    return out


def _each_hour_of_the_year(system: ProductSystem) -> ProductSystem:
    """``system`` with a modelled hour of its own for every hour of the year, so that hours which repeat can differ."""
    at = system.year
    if np.array_equal(at, np.arange(at.size)) and at.size == system.flows[0].high.size:
        return system
    return replace(
        system,
        flows=tuple(
            replace(
                f,
                ports=tuple((bus, factor[at]) for bus, factor in f.ports),
                low=f.low[at],
                high=f.high[at],
            )
            for f in system.flows
        ),
        stores=tuple(
            replace(s, floor=s.floor[at], size=s.size[at]) for s in system.stores
        ),
        demand={bus: mw[at] for bus, mw in system.demand.items()},
        buy_ins=tuple(
            replace(b, high=b.high[at], price=b.price[at]) for b in system.buy_ins
        ),
        year=np.arange(at.size),
    )


def _with_stops(
    system: ProductSystem,
    windows,
    named: Sequence[str],
    hours,
    absent=frozenset(),
    process=frozenset(),
) -> ProductSystem:
    """``system`` with the planned stops ``windows`` (task 83). ``named``: each flow's own machine, before links of one
    connection were joined. ``hours``: ``_hours_of_the_year``. ``absent``: generators and links that have no size in
    this period, so that a stop of one changes nothing. ``process``: the links that are process units; a name that a
    generator shares with one means the process unit.

    A generator or link is out in the hours of its windows: its limits are 0 there, which the plan knows ahead like
    the weather. Links that are one connection stop together. What cannot be counted is named in ``not_counted``,
    never dropped. Hours are placed one by one: a window is out for its own hours, not for a whole time step."""
    from services.adequacy.ram_inputs import YEAR_H, windows_map

    spans = windows_map(windows)
    if isinstance(hours, str):
        why = f"Planned stops are not counted here: {hours}"
        return replace(system, not_counted=(why,))
    flows = {name: k for k, name in enumerate(named)}
    stores = {s.machine for s in system.stores if s.machine}
    out, planned, not_counted = {}, [], []
    for name in sorted(spans):
        both = name in flows and f"link:{name}" in flows
        if both and name not in process:
            not_counted.append(
                f"The planned stop of “{name}” is not counted: a generator and a link have this name, and neither "
                "is a process unit. Give them different names."
            )
            continue
        # A process unit owns its name, also in a period in which it has no size yet (SP18).
        mine = name in process or both
        order = (f"link:{name}",) if mine else (name, f"link:{name}")
        machine = next((m for m in order if m in flows), None)
        if machine is None and name in absent:
            continue
        if machine is None:
            what = (
                "is a store, and a planned stop of a store is not counted yet"
                if f"store:{name}" in stores
                else "is not a unit of this simulation (it stops generators and links; a planned stop of a battery, "
                "a line or a feeder is not counted here)"
            )
            not_counted.append(
                f"The planned stop of “{name}” is not counted: “{name}” {what}."
            )
            continue
        in_year = np.zeros(YEAR_H + 1, dtype=bool)  # the last one for no hour (-1)
        for a, z in spans[name]:
            in_year[a:z] = True
        off = in_year[hours]
        if left := int(in_year.sum() - np.unique(hours[off]).size):
            not_counted.append(
                f"Of the planned stop of “{name}”, {left:,} h are not counted: the modelled hours stand for "
                f"{hours.size:,} h and do not hold them."
            )
        if not off.any():
            continue
        joined = system.flows[flows[machine]].machine
        for k, f in enumerate(system.flows):
            if f.machine == joined:
                out[k] = out.get(k, False) | off
        planned.append((machine, int(off.sum())))
    if not out:
        return replace(system, not_counted=tuple(not_counted))
    system = _each_hour_of_the_year(system)
    stopped = list(system.flows)
    for k, off in out.items():
        f = stopped[k]
        stopped[k] = replace(
            f, low=np.where(off, 0.0, f.low), high=np.where(off, 0.0, f.high)
        )
    return replace(
        system,
        flows=tuple(stopped),
        planned=tuple(planned),
        not_counted=tuple(not_counted),
    )


def ranges_of(system: ProductSystem) -> dict:
    """``{name: Range}`` of the machines and batteries whose failure data come from an assumed range."""
    batteries = (s.reduced_by for s in system.stores if s.reduced_by is not None)
    return {m.name: m.range for m in (*system.machines, *batteries) if m.range}


def at_ends(system: ProductSystem, ends: Mapping) -> ProductSystem:
    """``system`` with every machine and battery in ``ends`` at that ``assumed_ranges.End``; None: it never fails."""

    def at(m: Machine) -> Machine:
        if m.name not in ends:
            return m
        end = ends[m.name]
        if end is None or end.out <= 0.0:
            return replace(m, q=0.0)
        return replace(m, q=end.out, mttr_hours=end.hours_to_repair)

    def resized(s: Store) -> Store:
        if s.reduced_by is None or s.reduced_by.name not in ends:
            return s
        m = at(s.reduced_by)
        by = (1.0 - m.q) / (1.0 - (s.reduced_by.q or 0.0))
        return replace(
            s,
            size=s.size * by,
            power_in=s.power_in * by,
            power_out=s.power_out * by,
            reduced_by=m,
        )

    return replace(
        system,
        machines=tuple(at(m) for m in system.machines),
        stores=tuple(resized(s) for s in system.stores),
    )


def _links_of_store(n, store: str) -> list:
    """The links at the bus of ``store`` when it has that bus for itself: nothing else there, and every link leads to
    one and the same other bus. Else none: they serve the rest of the system."""
    bus = str(n.stores.at[store, "bus"])
    others = [n.generators["bus"], n.loads["bus"], n.storage_units["bus"]]
    others += [n.stores["bus"].drop(store)]
    others += [f[end] for f in (n.lines, n.transformers) for end in ("bus0", "bus1")]
    if any((column.astype(str) == bus).any() for column in others):
        return []
    at = n.links[(n.links["bus0"] == bus) | (n.links["bus1"] == bus)]
    ends = {str(b) for b in (*at["bus0"], *at["bus1"])} - {bus}
    return list(at.index) if len(ends) == 1 else []


def _limits_of_the_plan(n, cfg) -> list[str]:
    """What binds the solved plan and not this simulation, one sentence each."""
    said = []
    limits = [f"“{x}”" for x in n.global_constraints.index]
    if getattr(cfg, "co2_limit_t_per_yr", None) is not None:
        limits.append("the CO2 limit of the goals")
    if limits:
        said.append(
            f"Limits over the whole system are not counted: {', '.join(limits)}. The machines can run more here "
            "than the plan allows."
        )
    fixed = []
    for component, attrs in (
        ("generators", ("p_set",)),
        ("links", ("p_set",)),
        ("stores", ("e_set", "p_set")),
        ("storage_units", ("p_set", "state_of_charge_set")),
    ):
        frame, over_time = getattr(n, component), getattr(n, f"{component}_t")
        names: dict = {}
        for attr in attrs:
            if attr in frame:
                names |= dict.fromkeys(frame.index[frame[attr].notna()])
            if over_time.get(attr) is not None:
                has = over_time[attr].notna().any()
                names |= dict.fromkeys(has.index[has])
        fixed += [f"“{x}”" for x in names]
    if fixed:
        said.append(
            f"The fixed operation of {', '.join(fixed)} is not counted. Here it runs as the site needs it."
        )
    return said


def _batteries(n, cfg, steps, index, electric, params, notes: list) -> tuple[list, set]:
    """``mc.py``'s stores at this period's size, and the rows they are made of."""
    from services.adequacy.copt import solved_capacity
    from services.adequacy.mc import block_store_arrays, snapshot_inputs
    from services.solver.storage_inventory import SPLIT, list_storages

    entries = {e.name: e for e in list_storages(n)}
    # Only its storage is read, so no unit size of a plant (the island settings) matters.
    inputs = snapshot_inputs(n, cfg=cfg, island=None)
    # A split store of a product is read as a product store with its two links.
    rows, of_product = set(), []
    for e in entries.values():
        if e.layout == SPLIT and index[e.bus] in electric:
            rows |= {("stores", e.name), ("links", e.charger), ("links", e.discharger)}
        elif e.layout == SPLIT:
            of_product.append(f"{e.name}: ")
    said = [x for x in inputs.storage_notes if not x.startswith(tuple(of_product))]
    notes += said
    for x in map(str, n.stores.index):
        # What mc.py says it leaves out is left out here too, with its links if nothing else is at its bus.
        if any(t.startswith(f"{x}: ") and t.endswith("not counted") for t in said):
            rows |= {("stores", x), *(("links", str(y)) for y in _links_of_store(n, x))}
    out = []
    first, last = int(steps[0]), int(steps[-1]) + 1
    for s in inputs.storage:
        kept, power, energy, *_rest = block_store_arrays(
            [s], first, last, any_series=True
        )
        if not kept or not power[0] > 0.0:
            continue
        row = params[
            "stores" if entries[s.name].layout == SPLIT else "storage_units"
        ].loc[s.name]
        out.append(
            Store(
                machine=None,
                bus=index[entries[s.name].bus],
                floor=np.zeros(steps.size),
                size=np.full(steps.size, energy[0]),
                power_in=float(power[0]),
                power_out=float(power[0]),
                eff_in=s.eff_store,
                eff_out=s.eff_dispatch,
                keeps=1.0,
                reduced_by=Machine(
                    f"battery:{s.name}",
                    None if s.source == "missing" else s.q,
                    float(row["mttr_hours"]),
                    s.source,
                    row["range"],
                ),
            )
        )
    counted = {s.name for s in inputs.storage}
    for x in n.storage_units.index:
        if x not in counted and solved_capacity(n.storage_units.loc[x]) > 0.0:
            notes.append(f"“{x}” is not counted as a store.")
    return out, rows


def _unread(n) -> set[str]:
    """The buses that say nothing the app knows, neither by their own carrier nor by those of their loads."""
    from services.carrier_kind import electric_loads, unknown_bus_carriers

    said = set(n.loads["bus"].astype(str)[electric_loads(n, certain=True)])
    return {b for names in unknown_bus_carriers(n).values() for b in names} - said


def _electric(n, unread: set) -> set[str]:
    """The buses that carry electricity. The app counts the loads of a bus it can't read as electric, so that no target
    gets easier. Here such a bus is a product, whose missed amounts can't come in late until its terms say so."""
    from services.carrier_kind import demand_buses

    return demand_buses(n) - unread


def _served_at_once(n) -> set[str]:
    """The buses of heat and cooling: what is missed there is not wanted a month later (GK A2)."""
    from services.carrier_kind import blank_buses_not_electric, carrier_kind

    kinds = {str(b): carrier_kind(c) for b, c in n.buses["carrier"].items()}
    kinds |= blank_buses_not_electric(n)
    return {b for b, kind in kinds.items() if kind in ("heat", "cooling")}


def _buy_ins(offers: Sequence[BuyIn], products: dict, buses, notes: list) -> tuple:
    """The ``offers`` at a bus where product is delivered; the others are named."""
    delivered = {bus for bus, _terms in products.values()}
    for x in offers:
        if x.bus not in delivered:
            notes.append(
                f"“{x.name}” buys in at “{buses[x.bus]}”, where nothing is delivered, so it is not counted."
            )
    return tuple(x for x in offers if x.bus in delivered)


def _ranks(n, buses, index, electric, demand, priority, notes: list) -> tuple:
    from models.process_unit import bus_values
    from services.process_products import shortfalls

    asked = []
    for name in priority:
        if index.get(name) not in demand:
            raise SystemRefusal(
                f"“{name}” has no load, so it has no place in the order."
            )
        asked.append(index[name])
    value = {index[b]: v for b, v in bus_values(n).items()}
    for lost in shortfalls(n):
        if lost.value is not None:
            value.setdefault(index[lost.bus], lost.value)
    rest = [b for b in demand if b not in asked]
    unknown = [b for b in rest if b not in electric and b not in value]
    # Per unit of its peak hour: a tonne and a MWh are not one amount.
    rest.sort(key=lambda b: (-value.get(b, 0.0) * demand[b].max(), buses[b]))
    together = tuple(b for b in rest if b in electric)
    out = [(b,) for b in dict.fromkeys(asked)] + ([together] if together else [])
    out += [(b,) for b in rest if b not in electric]
    if rest and len(out) > 1:
        said = (" and ".join(f"“{buses[b]}”" for b in group) for group in out)
        notes.append(
            f"Served first when not everything can be: {', then '.join(said)}. This order is assumed."
        )
    if unknown and sum(b not in electric for b in rest) > 1:
        notes.append(
            f"The lost-production value of {', '.join(f'“{buses[b]}”' for b in unknown)} is unavailable, so products "
            "that have one are served first."
        )
    return tuple(out)
