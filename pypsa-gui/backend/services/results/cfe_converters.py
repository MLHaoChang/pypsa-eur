"""The site electricity that makes something else (hydrogen, heat, ammonia,
ore), for the hourly carbon-free share (`services.results.cfe_score`) and its
LP rows (`services.solver.cfe_constraint`).

A CONVERTER is a Link behind the meter with a port on an electric site bus and
a port on a non-electric one. Per unit of its ``p`` it takes

    e_t = Σ over its electric site ports of (+1 for bus0, −efficiency_k for bus k)

off the electric buses. While ``p · e`` is positive the Link DRAWS: use, in the
hour it draws. While it is negative the Link gives electricity back; the part
of its input that site electricity made (hydrogen from the electrolyser) is
electricity RETURNED: the site used it once, when it was drawn, as with a
battery, so the share takes it off (`cfe_score`).

What a unit on a non-electric bus took in electricity is the DEAREST way there:
the lowest efficiency of every step, compressor and storage unit included, so
the share is never overstated. A standing loss is not in it.

A battery's own charger and discharger Links (the split form) are no
converters: storage charging is not use.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from services.commercial import lp_bindings as _lp


@dataclass
class Converters:
    electric: dict = field(default_factory=dict)  # {link: e_t}
    returned: dict = field(
        default_factory=dict
    )  # {link: r_t}, the electricity behind its input per unit of p
    reversible: list = field(default_factory=list)
    mixed: list = field(
        default_factory=list
    )  # returning links that burn bought fuel too
    unfollowed: list = field(
        default_factory=list
    )  # links between product buses, joined in too many ways to follow
    product: dict = field(
        default_factory=dict
    )  # {non-electric bus: electricity per unit on it}


def _ports(n, link: str, seen) -> list[tuple[str, np.ndarray]]:
    """[(site bus, what the Link takes off it per unit of p)]."""
    from services.solver import renewable_fraction as RF

    one = np.ones(len(n.snapshots))
    return [
        (
            bus,
            one
            if k == 0
            else -RF._efficiency(n, link, n.snapshots, RF._eff_attr(k)).to_numpy(
                dtype=float
            ),
        )
        for k, bus in RF._bus_ports(n, link)
        if bus in seen
    ]


def _storage_cost(n) -> dict:
    """{bus: units put in per unit out} of the least efficient StorageUnit there."""
    out: dict = {}
    for s in n.storage_units.index:
        r = n.storage_units.loc[s]
        eff = float(r["efficiency_store"]) * float(r["efficiency_dispatch"])
        if eff > 0:
            out[str(r["bus"])] = max(out.get(str(r["bus"]), 1.0), 1.0 / eff)
    return out


# The ways round a net of two-way pipes multiply with each bus: ten joined to each other take minutes.
MAX_STEPS = 250_000
# A longer row of product buses would run into Python's own limit on nested calls.
MAX_DEPTH = 200


class TooManyPaths(ValueError):
    """The product buses are joined in more ways than `MAX_STEPS`, or in a longer row than `MAX_DEPTH`, follows."""


def _electricity_per_unit(ways, storage_cost) -> dict:
    """{bus: the most electricity a unit there can have taken}, over ``ways``
    [(electricity drawn, {bus: input}, {bus: output})], never round a loop."""

    into: dict = {}
    for way in ways:
        for b in way[2]:
            into.setdefault(b, []).append(way)
    left = MAX_STEPS

    def cost(bus: str, path: frozenset) -> float:
        nonlocal left
        if len(path) > MAX_DEPTH:
            raise TooManyPaths
        best = 0.0
        for drawn, ins, outs in into.get(bus, ()):
            left -= 1 + len(ins)
            if left < 0:
                raise TooManyPaths
            total = drawn + sum(
                q * cost(b, path | {b}) for b, q in ins.items() if b not in path
            )
            best = max(best, total / outs[bus])
        return best * storage_cost.get(bus, 1.0)

    got = {b: cost(b, frozenset({b})) for b in into}
    return {b: v for b, v in got.items() if v > 0}


def converters(n, c, site_buses) -> Converters:
    """The site's converters on ``n`` for the parsed commercial config ``c``."""
    from services.adequacy.archetypes import min_p_min_pu
    from services.solver.renewable_fraction import _active
    from services.solver.storage_inventory import SPLIT, list_storages

    out = Converters()
    electric = _lp._electric_bus_test(n, c)
    skip = set(_lp.import_links(c)) | {c.export_link}
    for s in list_storages(n):
        if s.layout == SPLIT:
            skip |= {s.charger, s.discharger}

    links: dict = {}
    ways: list = []
    for link in map(str, n.links.index):
        if link in skip or not _active(n.links, link):
            continue
        ports = _ports(n, link, site_buses)
        products = [(b, v) for b, v in ports if not electric(b)]
        if not products:
            continue
        e = sum((v for b, v in ports if electric(b)), np.zeros(len(n.snapshots)))
        back = min_p_min_pu(n, link) < 0
        links[link] = (products, back)
        if len(products) < len(ports):
            out.electric[link] = e
            if back:
                out.reversible.append(link)
        for sign in (1.0, -1.0) if back else (1.0,):
            ins: dict = {}
            outs: dict = {}
            for b, v in products:
                taken, made = (sign * v).max(), -sign * v
                if taken > 0:
                    ins[b] = ins.get(b, 0.0) + taken
                if (made > 0).any():
                    outs[b] = outs.get(b, 0.0) + made[made > 0].min()
            ways.append((max((sign * e).max(), 0.0), ins, outs))
    try:
        out.product = _electricity_per_unit(ways, _storage_cost(n))
    except TooManyPaths:
        out.unfollowed = [k for k, (products, _) in links.items() if len(products) > 1]
        return out

    fuel = _lp._converting_links(n, c)
    for link, e in out.electric.items():
        products, back = links[link]
        r = sum((v * out.product.get(b, 0.0) for b, v in products), np.zeros(len(e)))
        if back or ((e < 0) & (r > 0)).any():
            out.returned[link] = r
            if link in fuel:
                out.mixed.append(link)
    return out


def converters_per_period(n, c, sites: dict) -> Converters:
    """`converters` where a branch is built or retired between the periods: ``sites`` is {period: the buses behind the
    meter in it}, and a Link draws and gives back only in the periods in which it does so behind the meter."""
    if len({frozenset(site) for site in sites.values()}) == 1:
        return converters(n, c, next(iter(sites.values())))
    out = Converters()
    level = n.snapshots.get_level_values(0)
    for period, site in sites.items():
        part = converters(n, c, site)
        there = np.asarray(level == period)
        for whole, own in (
            (out.electric, part.electric),
            (out.returned, part.returned),
        ):
            for link, values in own.items():
                whole[link] = np.where(there, values, whole.get(link, 0.0))
        for whole, own in (
            (out.reversible, part.reversible),
            (out.mixed, part.mixed),
            (out.unfollowed, part.unfollowed),
        ):
            whole += [link for link in own if link not in whole]
        for bus, cost in part.product.items():
            out.product[bus] = max(cost, out.product.get(bus, 0.0))
    return out


def drawn(p: np.ndarray, e: np.ndarray) -> np.ndarray:
    """MW a converter takes off the electric buses at the dispatch ``p``."""
    return np.maximum(p * e, 0.0)


def returned(p: np.ndarray, e: np.ndarray, r: np.ndarray) -> np.ndarray:
    """MW of site electricity behind what it puts back at the dispatch ``p``."""
    return np.where(p * e < 0, np.maximum(p * r, 0.0), 0.0)


def thrown_away(n, product: dict) -> np.ndarray:
    """MW of site electricity behind the product a generator with a negative output takes away."""
    out = np.zeros(len(n.snapshots))
    p = n.generators_t.p
    for g in n.generators.index:
        cost = product.get(str(n.generators.at[g, "bus"]))
        if cost and g in p.columns:
            out += cost * np.maximum(
                -np.nan_to_num(p[g].reindex(n.snapshots).to_numpy(dtype=float)), 0.0
            )
    return out


def left_in_stores(n, product: dict, starts: np.ndarray) -> np.ndarray:
    """MWh of site electricity each snapshot adds to the stores that need not
    end where they began. ``starts`` marks the first snapshot of each period."""
    out = np.zeros(len(n.snapshots))
    for component, level, initial, cyclic in (
        ("stores", "e", "e_initial", "e_cyclic"),
        (
            "storage_units",
            "state_of_charge",
            "state_of_charge_initial",
            "cyclic_state_of_charge",
        ),
    ):
        df = getattr(n, component)
        t = getattr(n, f"{component}_t")[level]
        for s in df.index:
            cost = product.get(str(df.at[s, "bus"]))
            if not cost or s not in t.columns or bool(df.at[s, cyclic]):
                continue
            v = np.nan_to_num(t[s].reindex(n.snapshots).to_numpy(dtype=float))
            before = np.roll(v, 1)
            before[0] = float(df.at[s, initial])
            if bool(df.at[s, f"{initial}_per_period"]):
                before[starts] = float(df.at[s, initial])
            out += cost * (v - before)
    return out
