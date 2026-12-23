# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
One investment period of a solved network as plain arrays, for the simulation of what a site delivers while machines
are out (issue 16, part 1).

``read_site`` says what can fail (generators, links, product stores) with its outage data, what every hour allows, what
is demanded and in which order it is served. It draws nothing and solves nothing.

* Lines and transformers join their buses, as ``mc.py``'s single area does.
* Batteries are ``mc.py``'s own (``snapshot_inputs``), reduced by their failure rate.
* What the simulation cannot follow is refused by name (``SiteRefusal``); what is left out is named in ``Site.notes``.
* A machine without outage data never fails here. Its ``q`` is None, so that a result can name it.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from services.adequacy.metrics import HOURS_PER_YEAR

__all__ = [
    "MAKE_UP_HOURS",
    "WINDOW",
    "Flow",
    "Machine",
    "ProductTerms",
    "Site",
    "SiteRefusal",
    "Store",
    "read_site",
]

#: Hours one plan looks ahead; a make-up period is at least this long.
WINDOW = 48
#: Make-up period of a missed delivery (LATE-DELIVERY-1).
MAKE_UP_HOURS = 720


class SiteRefusal(ValueError):
    """The network holds something this simulation cannot follow; the message names it."""


@dataclass(frozen=True)
class ProductTerms:
    """The delivery terms of the product at ``bus``. ``delivery_limit``: the most its delivery connection carries in
    an hour, in the bus's unit; None when nobody has said."""

    bus: str
    make_up_hours: int = MAKE_UP_HOURS
    delivery_limit: float | None = None


@dataclass(frozen=True)
class Machine:
    """What can fail: ``name`` as the simulation draws it. ``q`` None: no failure data, so it never fails here."""

    name: str
    q: float | None
    mttr_hours: float
    source: str


@dataclass(frozen=True)
class Flow:
    """A generator or link: MW at ``ports[0]`` between ``low`` and ``high``, and what it gives (+) or takes (-)."""

    machine: str
    ports: tuple  # ((bus index, factor per hour (H,)), ...)
    low: np.ndarray
    high: np.ndarray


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
    battery: bool


@dataclass(frozen=True)
class Site:
    """One period of a site, per modelled hour. ``year``: the modelled hours that make up the year, in order."""

    buses: tuple
    flows: tuple
    stores: tuple
    demand: dict  # {bus index: (H,)}
    ranks: tuple  # groups of bus indices, the first group is served first
    products: dict  # {bus name: (bus index, ProductTerms)}
    machines: tuple
    year: np.ndarray
    notes: tuple = ()


def _hours(n, start: int, end: int) -> tuple[np.ndarray, np.ndarray]:
    """``(steps, year)``: the snapshot behind every modelled hour of the period, and the hours that make up a year.

    A step of several hours becomes that many equal hours. A run of steps with one weight is repeated as often as it
    stands for, one after the other, so stores and outages go on through the repeats."""
    from services.adequacy.activity import period_blocks
    from services.adequacy.mc import step_clock

    stores = n.snapshot_weightings["stores"].to_numpy(dtype=float)
    weight = n.snapshot_weightings["generators"].to_numpy(dtype=float)[start:end]
    step_h, _clock = step_clock(n.snapshots, stores, period_blocks(n.snapshots))
    length = np.ones(end - start) if step_h is None else np.asarray(step_h)[start:end]
    whole = np.round(length).astype(int)
    if np.any(whole < 1) or not np.allclose(length, whole):
        raise SiteRefusal(
            "The product simulation needs time steps of whole hours. This project has steps of "
            f"{length.min():g} h."
        )
    steps = np.repeat(np.arange(start, end), whole)
    times = np.repeat(weight / whole, whole)
    if np.any(times <= 0.0):
        raise SiteRefusal(
            "The product simulation needs a weight above 0 in every time step."
        )
    cut = np.flatnonzero(~np.isclose(times[1:], times[:-1])) + 1
    year, done = [], 0.0
    for part in np.split(np.arange(steps.size), cut):
        # Rounded on the running total, so that many parts still add up to a year.
        begin = round(done)
        done += times[part[0]] * part.size
        year.append(np.resize(part, round(done) - begin))
    year = np.concatenate(year)
    if not HOURS_PER_YEAR - 24 <= year.size <= HOURS_PER_YEAR + 48:
        raise SiteRefusal(
            f"The modelled hours stand for {year.size:,} h with their weights. The product simulation needs a "
            f"year of {HOURS_PER_YEAR:,.0f} h."
        )
    return steps, year


def _joined(n) -> dict:
    """``{bus: the bus that stands for it}``: buses joined by lines and transformers are one place."""
    root = {str(b): str(b) for b in n.buses.index}

    def find(b):
        while root[b] != b:
            root[b] = root[root[b]]
            b = root[b]
        return b

    for frame in (n.lines, n.transformers):
        for a, b in zip(frame.get("bus0", ()), frame.get("bus1", ())):
            root[find(str(b))] = find(str(a))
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
    return Machine(drawn_as, q, mttr if q > 0.0 else 1.0, source)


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
            if (first.q, first.q and first.mttr_hours) != (
                other.q,
                other.q and other.mttr_hours,
            ):
                raise SiteRefusal(
                    f"“{first.name.removeprefix('link:')}” and “{link.removeprefix('link:')}” are one connection "
                    f"(“{name}”) but have different outage data. Give both the same."
                )
            stands[link] = first.name
    return stands


def read_site(
    n,
    *,
    period=None,
    terms: Sequence[ProductTerms] = (),
    priority: Sequence[str] = (),
    cfg=None,
) -> Site:
    """One investment period of the solved network ``n`` (None on a network without periods), copied under the caller's
    lock. ``terms``: delivery terms that differ from the default. ``priority``: load buses, the first is served first;
    those left out follow, electricity before products and products by their lost-production value."""
    from services.adequacy.activity import ActivityContext, period_blocks
    from services.adequacy.demand import demand_frame_for
    from services.adequacy.energization import capped_mw
    from services.adequacy.metrics import electrical_columns
    from services.adequacy.occurrence import resolve_outage_params
    from services.adequacy.slack import slack_generator_mask
    from services.process_products import generator_role

    blocks = period_blocks(n.snapshots)
    at = {b[0]: (i, *b[1:]) for i, b in enumerate(blocks)}
    label = "ALL" if period is None else period
    if label not in at:
        raise SiteRefusal(
            f"The project has no period {period}; it has {', '.join(map(str, at))}."
        )
    block, start, end = at[label]
    steps, year = _hours(n, start, end)
    notes: list[str] = []

    place = _joined(n)
    buses = tuple(dict.fromkeys(place.values()))
    index = {b: buses.index(p) for b, p in place.items()}
    electric = {index[b] for b in electrical_columns(n, list(n.buses.index))}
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
            ("Generator", ("p_max_pu",)),
            ("Link", ("p_max_pu", "p_min_pu", *(f"efficiency{p}" for p in ports))),
            ("Store", ("e_max_pu", "e_min_pu")),
            ("StorageUnit", ("p_max_pu", "p_min_pu")),
        )
        for attr in attrs
    }

    flows: list[Flow] = []
    stores: list[Store] = []
    machines: dict[str, Machine] = {}

    # Generators: no slack, and no bought-in or missing product.
    gens = n.generators
    slack = slack_generator_mask(gens)
    active = ActivityContext(n, "generators", blocks)
    for g in map(str, gens.index):
        size = active.capacity_by_period(g, gens.loc[g])[block]
        if size <= 0.0 or bool(slack[g]) or generator_role(n, g)[0]:
            continue
        if math.isfinite(float(gens.at[g, "e_sum_max"])):
            raise SiteRefusal(
                f"“{g}” has an energy limit for the year, which the product simulation cannot follow yet."
            )
        machines[g] = _failure(params, "generators", g, g)
        high = np.clip(size * series("Generator", "p_max_pu", g), 0.0, None)
        flows.append(
            Flow(
                g,
                ((index[str(gens.at[g, "bus"])], np.ones(steps.size)),),
                np.zeros(steps.size),
                high,
            )
        )

    batteries, their_rows = _batteries(n, cfg, steps, index, notes)
    stores += batteries

    links = n.links
    active = ActivityContext(n, "links", blocks)
    for x in map(str, links.index):
        size = active.capacity_by_period(x, links.loc[x])[block]
        if size <= 0.0 or ("links", x) in their_rows:
            continue
        high = capped_mw(
            n, x, size * dense["Link", "p_max_pu"][x].to_numpy(dtype=float)
        )[steps]
        low = size * series("Link", "p_min_pu", x)
        if bool(links.at[x, "committable"]) or np.any(low > 0.0):
            raise SiteRefusal(
                f"“{x}” has a minimum load, which the product simulation cannot follow yet."
            )
        there = [(index[str(links.at[x, "bus0"])], -np.ones(steps.size))]
        for p in ports:
            bus = str(links.at[x, f"bus{p or 1}"] or "")
            if bus in index:
                there.append((index[bus], series("Link", f"efficiency{p}", x)))
        machines[f"link:{x}"] = _failure(params, "links", x, f"link:{x}")
        flows.append(
            Flow(
                f"link:{x}",
                tuple(there),
                np.minimum(low, 0.0),
                np.clip(high, 0.0, None),
            )
        )

    frame = n.stores
    active = ActivityContext(n, "stores", blocks)
    for x in map(str, frame.index):
        if ("stores", x) in their_rows or not active.is_active(x, label):
            continue
        row = frame.loc[x]
        size = float(
            row["e_nom_opt"] if bool(row["e_nom_extendable"]) else row["e_nom"]
        )
        if not size > 0.0:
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
            raise SiteRefusal(
                f"The lowest level of “{x}” is below 0. The product simulation needs 0 or more."
            )
        machines[name] = _failure(params, "stores", x, name)
        stores.append(
            Store(
                name,
                bus,
                floor,
                size * series("Store", "e_max_pu", x),
                math.inf,
                math.inf,
                1.0,
                1.0,
                1.0 - float(row["standing_loss"]),
                False,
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
            raise SiteRefusal(f"The demand of “{x}” has to be 0 or more in every hour.")
        if mw.any():
            bus = index[str(n.loads.at[x, "bus"])]
            demand[bus] = demand.get(bus, 0.0) + mw

    ranks = _ranks(n, buses, index, electric, demand, priority, notes)
    given = {t.bus: t for t in terms}
    products = {}
    for bus in (b for group in ranks for b in group):
        if bus in electric:
            continue
        t = given.pop(buses[bus], ProductTerms(buses[bus]))
        if t.make_up_hours != int(t.make_up_hours) or not (
            t.make_up_hours == 0 or t.make_up_hours >= WINDOW
        ):
            raise SiteRefusal(
                f"The make-up period of “{t.bus}” has to be 0 h or a whole number of hours from {WINDOW} on."
            )
        if t.delivery_limit is not None and not t.delivery_limit >= demand[bus].max():
            raise SiteRefusal(
                f"The delivery connection of “{t.bus}” carries {t.delivery_limit:g} an hour, less than the "
                f"contract's {demand[bus].max():g}."
            )
        products[t.bus] = (bus, t)
    if given:
        raise SiteRefusal(
            f"No product is delivered at {', '.join(f'“{b}”' for b in given)}."
        )

    stands = _connections(n, machines)
    flows = [
        Flow(stands.get(f.machine, f.machine), f.ports, f.low, f.high) for f in flows
    ]
    kept = tuple(m for name, m in machines.items() if stands.get(name, name) == name)
    return Site(
        buses,
        tuple(flows),
        tuple(stores),
        demand,
        ranks,
        products,
        kept,
        year,
        tuple(notes),
    )


def _batteries(n, cfg, steps, index, notes: list) -> tuple[list, set]:
    """``mc.py``'s stores at this period's size, and the rows they are made of."""
    from services.adequacy.activity import block_capacity
    from services.adequacy.copt import solved_capacity
    from services.adequacy.mc import snapshot_inputs
    from services.solver.storage_inventory import SPLIT, list_storages

    entries = {e.name: e for e in list_storages(n)}
    rows = set()
    for e in entries.values():
        if e.layout == SPLIT:
            rows |= {("stores", e.name), ("links", e.charger), ("links", e.discharger)}
    inputs = snapshot_inputs(n, cfg=cfg)
    notes += inputs.storage_notes
    out = []
    first, last = int(steps[0]), int(steps[-1]) + 1
    for s in inputs.storage:
        power = block_capacity(s.p_nom_mw, s.capacity_series, first, last)
        if power <= 0.0:
            continue
        up = 1.0 - s.q
        energy = s.e_nom_mwh * power / s.p_nom_mw * up
        size = np.full(steps.size, energy)
        out.append(
            Store(
                None,
                index[entries[s.name].bus],
                np.zeros(steps.size),
                size,
                power * up,
                power * up,
                s.eff_store,
                s.eff_dispatch,
                1.0,
                True,
            )
        )
    counted = {s.name for s in inputs.storage}
    for x in n.storage_units.index:
        if x not in counted and solved_capacity(n.storage_units.loc[x]) > 0.0:
            notes.append(f"“{x}” is not counted as a store.")
    return out, rows


def _ranks(n, buses, index, electric, demand, priority, notes: list) -> tuple:
    from models.process_unit import bus_values
    from services.process_products import generator_role, lost_production_value

    asked = []
    for name in priority:
        if index.get(name) not in demand:
            raise SiteRefusal(f"“{name}” has no load, so it has no place in the order.")
        asked.append(index[name])
    value = {index[b]: v for b, v in bus_values(n).items()}
    for g in n.generators.index:
        if (
            generator_role(n, g)[0] == "shortfall"
            and (v := lost_production_value(n, g)) is not None
        ):
            value.setdefault(index[str(n.generators.at[g, "bus"])], v)
    rest = [b for b in demand if b not in asked]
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
    return tuple(out)
