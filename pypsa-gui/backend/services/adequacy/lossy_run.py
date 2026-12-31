"""
The losses inside a site in the hour loop of the outage simulation (E4-41).

``losses`` says what share of a MW arrives at a bus and back at the reference.
Per step and draw a part of the site first uses what it has: its generators, then
its stores. What it still lacks costs the reference ``1 / into``, what it has left
brings ``back``. ``PartRun`` does that beside the must-stay-on pockets
(``mc._PocketRun``), of which it is one kind more, for both hour loops.

**In MW of the reference.** The dispatch itself (``mc._dispatch``,
``mc._fullest_first``) stays as it is: it sees a store of a part with the power
and the efficiency that it has as seen from the reference. A store that gives
10 MW beside a load that lacks 10 MW behind a feeder of 95 % takes 10.53 MW off
the reference; charging it with 10 MW over that feeder needs 10.53 MW there.

**Order.** A part's stores serve it before the stores of the reference do, and
help elsewhere after them: that is where they lose least.
"""

from __future__ import annotations

import dataclasses

import numpy as np

from services.adequacy.mc import (
    _block_store_names,
    _discharge_by_power,
    _dispatch,
    _fullest_first,
    _now_by_power,
    _PocketRun,
    _served,
    _store_mw,
    _within_room,
)

__all__ = [
    "LossyPart",
    "PartRun",
    "in_reference",
    "site_parts",
    "with_part_pockets",
    "worst_ways",
]


@dataclasses.dataclass(frozen=True, eq=False)
class Section:
    """What of the must-stay-on section ``name`` lies in one part, where the
    section lies in several. ``inner``: the way out of this part, towards the
    reference, leads through the section as well."""

    name: str
    load: np.ndarray
    units: tuple = ()
    inner: bool = False


@dataclasses.dataclass(frozen=True, eq=False)
class LossyPart:
    """A part of the site behind a loss. ``load``: its demand less what its
    must-take supply gives, MW per step (below 0: a surplus). ``units`` and
    ``stores`` by name. ``into`` and ``back``: ``losses.Part``'s. ``pockets``:
    the must-stay-on pockets inside it, by name; ``sections``: what of one that
    lies in several parts is here."""

    name: str
    load: np.ndarray
    units: tuple[str, ...]
    stores: tuple[str, ...]
    into: np.ndarray
    back: np.ndarray
    pockets: tuple[str, ...] = ()
    sections: tuple[Section, ...] = ()
    buses: frozenset = frozenset()
    #: Its must-take supply, already taken off ``load``, by name.
    netted: tuple[str, ...] = ()
    #: ``losses.Part``'s: the shares over the open way that loses most, or None.
    worst: tuple | None = None
    #: Position in ``MCInputs.parts`` of the part it hangs on, which stands
    #: after it; None: the reference.
    parent: int | None = None

    def __post_init__(self):
        for x in (self.into, self.back):
            if np.shape(x) != np.shape(self.load) or not np.all((x >= 0) & (x <= 1)):
                raise ValueError(
                    f"part {self.name}: a share per step from 0 to 1 is needed"
                )

    def key(self) -> bytes:
        """What a study's fingerprint reads of it."""
        names = "\x1f".join((self.name, *self.units, "\x1e", *self.stores))
        names = names.encode(errors="surrogatepass")
        series = (self.load, self.into, self.back, *(self.worst or ()))
        return (
            names
            + f"\x1f{self.parent}".encode()
            + b"".join(x.tobytes() for x in series)
        )

    def at(self, index) -> LossyPart:
        """The same on the steps ``index`` (``run_up.extend``)."""
        return dataclasses.replace(
            self,
            load=self.load[index],
            into=self.into[index],
            back=self.back[index],
            worst=self.worst and tuple(x[index] for x in self.worst),
            sections=tuple(
                dataclasses.replace(x, load=x.load[index]) for x in self.sections
            ),
        )


def site_parts(n, inputs, seen, netted_mw, beside, firm=(), cfg=None) -> tuple:
    """``(parts, notes)``: the parts of the site ``n`` behind a loss, for
    ``inputs`` (``MCInputs``), and what the result says about them. ``seen``:
    ``connected``'s; ``netted_mw``: MW per step of the must-take generators; ``beside``: ``(name, bus, MW)`` of the Links that
    supply the site, and which of them never fail (``firm``)."""
    from services.adequacy.losses import site_losses
    from services.carrier_kind import electric_buses
    from services.solver.storage_inventory import list_storages

    if seen is None:
        return (), []
    steps = len(n.snapshots)
    load: dict = {}
    for _name, bus, mw in seen.wants:
        load[bus] = load.get(bus, 0.0) + mw
    peaks = {bus: float(np.max(mw)) for bus, mw in load.items()}
    at = {str(g): str(b) for g, b in n.generators["bus"].items()}
    taken = {}
    for g, mw in netted_mw.items():
        when = seen.at(at[g])
        taken[g] = (at[g], mw if when is None else mw * when)
    for name, bus, mw in beside:
        at[f"link:{name}"] = str(bus)
        if name in firm:
            taken[name] = (str(bus), np.broadcast_to(np.asarray(mw, float), (steps,)))
    supply: dict = {}
    units = [(u.name, at[u.name]) for u in inputs.units if u.name in at]
    size = {
        u.name: float(
            np.max(u.capacity_mw if u.capacity_series is None else u.capacity_series)
        )
        for u in inputs.units
    }
    for name, bus in units:
        supply[bus] = supply.get(bus, 0.0) + size[name]
    for bus, mw in taken.values():
        supply[bus] = supply.get(bus, 0.0) + float(np.max(mw, initial=0.0))
    place = {str(e.name): str(e.bus) for e in list_storages(n)}
    stores: dict = {}
    for s in inputs.storage:
        bus = place[s.name]
        stores[bus] = stores.get(bus, 0.0) + float(s.p_nom_mw)
    found = site_losses(n, [str(b) for b in electric_buses(n)], supply, peaks, stores)
    if found is None:
        return (), []
    out = []
    for p in found.parts:
        mine = [name for name, (bus, _mw) in taken.items() if bus in p.buses]
        need = sum((mw for bus, mw in load.items() if bus in p.buses), np.zeros(steps))
        out.append(
            LossyPart(
                name=min(p.buses),
                load=need - sum((taken[x][1] for x in mine), np.zeros(steps)),
                units=tuple(name for name, bus in units if bus in p.buses),
                stores=tuple(
                    s.name for s in inputs.storage if place[s.name] in p.buses
                ),
                into=p.into,
                back=p.back,
                buses=p.buses,
                netted=tuple(mine),
                worst=p.worst,
                parent=p.parent,
            )
        )
    return tuple(out), loss_notes(found, cfg)


#: Why a pass is withheld when only the way that loses most breaks the goal.
HELD = (
    "The goal holds if power takes the cable or transformer that loses least, but not if it takes the one that loses "
    "most. Plan more supply, or reduce the losses of that way."
)
#: The same where only the losses inside a cut-off section break it.
HELD_INSIDE = (
    "The goal holds without what is lost inside a section that must stay on while its feeders are out, but not with the "
    "most that can be. Give that section more supply of its own, or reduce its losses."
)
#: The same where one run counts both.
HELD_BOTH = (
    "The goal holds for the expected losses, but not with the most that can be lost: on the way that loses most, and "
    "inside a section that must stay on while its feeders are out. Plan more supply, give that section more of its own, "
    "or reduce these losses."
)


#: ... where the result for the expected losses is still open too.
HELD_OPEN = (
    "So the goal can't be called met, whatever the result for the expected losses turns out to be. Plan more supply, or "
    "reduce the losses inside the site."
)
#: ... and where they may hold it with the most as well.
UNSURE = (
    "The goal holds for the expected losses, but it isn't certain with the most that can be lost. Plan more supply, or "
    "reduce these losses."
)


def worst_ways(inputs):
    """``inputs`` with all power on the open way that loses most, and with what
    the cables inside a section lose while it is on its own
    (``PocketSpec.lossy_load``); None where neither makes a difference."""
    ways = any(p.worst for p in inputs.parts)
    inside = any(
        p.lossy_load is not None and not p.counts_inner for p in inputs.pockets
    )
    if not ways and not inside:
        return None
    parts = tuple(
        dataclasses.replace(p, into=p.worst[0], back=p.worst[1], worst=None)
        if p.worst
        else p
        for p in inputs.parts
    )
    pockets = tuple(
        p if p.lossy_load is None else dataclasses.replace(p, counts_inner=True)
        for p in inputs.pockets
    )
    return dataclasses.replace(inputs, parts=parts, pockets=pockets)


def raised_by(res: dict, other: dict, inputs, inside=()) -> dict:
    """``res`` bounded by ``other``, the same study with the most that can be
    lost, whose hours go out as ``worst_ways``."""
    from services.adequacy.start_range import bounded_by

    years = float(inputs.nyears) or 1.0
    there, usual = (float(x["lole_hours"]) / years for x in (other, res))
    said = worst_ways_said(inputs, there, usual, inside)
    return {
        **bounded_by(res, other),
        "worst_ways": {
            "lole_hours": float(other["lole_hours"]),
            "lole_h_per_year": there,
            "text": said["text"],
        },
    }


def held_text(goal: dict, target: float) -> str:
    """Why the most that can be lost holds back a pass (``enough_draws``), and
    what helps; ``target`` in h/yr."""
    held = goal["held_ways"]
    return (
        f"with the most that can be lost inside the site, {held['h_per_year']:.3g} h/yr without electricity are "
        f"expected, and the goal is {target:.3g} h/yr. "
        + (held["why"] if held["missed"] else UNSURE)
    )


def worst_ways_said(inputs, per_year: float, usual: float, inside=()) -> dict:
    """What a result says about the run of ``worst_ways(inputs)``: ``text`` and
    why a pass is ``held``. ``usual``: the hours a year without it. ``inside``:
    the sections without supply of their own that lose power inside."""
    from services.adequacy.critical_feeders import _quoted

    ways = any(p.worst for p in inputs.parts)
    names = [p.name for p in inputs.pockets if p.lossy_load is not None]
    names = [*names, *inside]
    sections = _quoted(names)
    text = []
    if ways:
        text.append(
            "Power can reach some loads over more than one cable or transformer, and which one carries it changes with "
            "the outages. The expected hours count the one that loses least, the upper end of the range the one that "
            "loses most."
        )
    if names:
        text.append(
            f"What cables and transformers inside {sections} lose while {'their' if len(names) > 1 else 'its'} feeders "
            "are out is only in the upper end of the range, at the most it can be."
        )
    # More losses never help, so fewer hours are chance.
    text.append(
        "This simulation can't show any difference."
        if per_year < usual
        else f"At that end {per_year:.3g} h/yr would be expected."
    )
    return {
        "text": " ".join(text),
        "held": HELD_INSIDE if not ways else HELD_BOTH if names else HELD,
    }


def supply_of(n, units, stores, inputs) -> tuple:
    """``({bus: MW}, {bus: MW})`` of the ``units`` and the ``stores`` named."""
    from services.solver.storage_inventory import list_storages

    gives, holds = {}, {}
    for u in inputs.units:
        if u.name in units:
            link = u.name.removeprefix("link:")
            at = (
                n.generators.at[u.name, "bus"]
                if link == u.name
                else n.links.at[link, "bus1"]
            )
            size = u.capacity_mw if u.capacity_series is None else u.capacity_series
            gives[str(at)] = gives.get(str(at), 0.0) + float(np.max(size))
    place = {str(e.name): str(e.bus) for e in list_storages(n)} if stores else {}
    for s in inputs.storage:
        if s.name in stores:
            holds[place[s.name]] = holds.get(place[s.name], 0.0) + float(s.p_nom_mw)
    return gives, holds


def raised_load(n, buses, loads, gives, holds={}):
    """What the ``loads`` (MW per step and bus) at ``buses`` need with the most
    that the cables between them lose, or None where nothing loses any: every
    load over the worst way from any bus that ``gives`` or ``holds`` MW (GK A2:
    a bound, not a balance)."""
    from services.adequacy.losses import site_losses

    here = {str(b): np.asarray(loads[b], dtype=float) for b in buses if b in loads}
    if not here:
        return None
    peaks = {bus: float(np.max(mw, initial=0.0)) for bus, mw in here.items()}
    found = site_losses(n, {str(b) for b in buses}, gives, peaks, holds)
    if found is None:
        return None
    of = {b: j for j, p in enumerate(found.parts) for b in p.buses}

    def way(j) -> list:
        out = []
        while j is not None:
            out.append(j)
            j = found.parts[j].parent
        return out

    def arrives(start, end):
        up, down = way(of.get(start)), way(of.get(end))
        out = 1.0
        for k, which in ((1, up), (0, down)):
            for j in which:
                if not (j in up and j in down):
                    p = found.parts[j]
                    out = out * (p.worst or (p.into, p.back))[k]
        return out

    raised, more = 0.0, False
    for bus, mw in here.items():
        worst = np.ones(len(mw))
        for b in {*gives, *holds}:
            share = arrives(b, bus)
            # From where nothing arrives, nothing is lost on the way.
            worst = np.minimum(worst, np.where(share > 0.0, share, 1.0))
        need = np.where(mw > 0.0, mw / worst, mw)
        more = more or bool((need > mw).any())
        raised = raised + need
    return raised if more else None


def loss_notes(found, cfg) -> list[str]:
    """What a result says about the losses it counts. ``found``: ``losses.Losses``."""
    out = []
    if found.meshes:
        grids = " and ".join(f"a grid of {k} buses" for k in found.meshes)
        out.append(
            f"The losses inside {grids} depend on the way the power takes. The expected hours count none of them. The "
            "upper end of the range counts them with any one cable or transformer out; two that are out there at once "
            "can lose more."
        )
    if found.wide:
        grids = " and ".join(f"a grid of {k} buses" for k in found.wide)
        out.append(
            f"The losses inside {grids} depend on the way the power takes, and there are too many ways to go through "
            "them all. The expected hours count none of these losses. The upper end of the range counts at least as "
            "much as any way can lose, so a goal can stay undecided here."
        )
    if found.resistive and not getattr(cfg, "transmission_losses", 0):
        out.append(
            "The study counts what cables and transformers lose, but the plan was sized without these losses. Switch on "
            "“Enable transmission losses” in the solver settings and solve again to size for them."
        )
    return out


def crossed(net, into, back):
    """MW that a part's ``net`` need asks of the part it hangs on; below 0, what
    it brings there. No open way in: nothing there can help, the need stays."""
    return np.where(net > 0.0, net / np.where(into > 0.0, into, 1.0), net * back)


def uncrossed(mw, into, back):
    """The ``net`` that ``crossed`` turns into ``mw``; 0 where nothing gets back."""
    given = np.divide(mw, back, out=np.zeros(np.shape(mw)), where=back > 0.0)
    return np.where(mw > 0.0, mw * np.where(into > 0.0, into, 1.0), given)


def in_reference(units, residual, parts) -> tuple:
    """``(units, residual)`` for the table of outage states, which adds up MW and
    knows no parts: all in MW at the reference, at the bad end.

    What the sets of a part save the reference grows more slowly the more of
    them run: 1/into per MW up to the part's own need, then ``back``. Each set
    counts with the average over all of them, which is never above what it saves
    together with fewer. A share that changes with the hour is a profile, and
    where the table has no room for another one, the lowest share of any hour."""
    from services.adequacy.copt import K_EXACT, _availability_mw, rate_is_zero

    units, residual = list(units), np.array(residual, dtype=np.float64)
    steps = residual.size
    room = K_EXACT - sum(u.profile is not None and not rate_is_zero(u) for u in units)
    # Per part what it needs with none of the sets behind it running and with
    # all; what arrives grows with that, so the line between the two is never
    # below it.
    none = [np.array(p.load, dtype=np.float64) for p in parts]
    every, slope, own = [x.copy() for x in none], [], []
    for j, part in enumerate(parts):
        into, back = part.worst or (part.into, part.back)
        mine = [i for i, u in enumerate(units) if u.name in part.units]
        most = sum((_availability_mw(units[i], steps) for i in mine), np.zeros(steps))
        every[j] -= most
        high, low = (crossed(x[j], into, back) for x in (none, every))
        residual += high - none[j]
        if part.parent is not None:
            none[part.parent] += high
            every[part.parent] += low
        gap = none[j] - every[j]
        slope.append(np.divide(high - low, gap, out=np.zeros(steps), where=gap > 0.0))
        own.append((mine, most > 0.0))
    shares: dict = {}
    for j in reversed(range(len(parts))):
        if parts[j].parent is not None:
            slope[j] = slope[j] * slope[parts[j].parent]
        shares.update({i: (slope[j], own[j][1]) for i in own[j][0]})
    # The largest get the profiles.
    for i in sorted(shares, key=lambda i: (-units[i].capacity_mw, units[i].name)):
        u, (share, on) = units[i], shares[i]
        if not on.any():
            continue
        low = float(share[on].min())
        if float(share[on].max()) - low <= 1e-9:
            least = low
        elif u.profile is not None or rate_is_zero(u) or room > 0:
            room -= u.profile is None and not rate_is_zero(u)
            base = np.ones(steps) if u.profile is None else np.asarray(u.profile, float)
            units[i] = dataclasses.replace(u, profile=base * share)
            continue
        else:
            least = low
        units[i] = dataclasses.replace(
            u,
            capacity_mw=u.capacity_mw * least,
            capacity_series=None
            if u.capacity_series is None
            else np.asarray(u.capacity_series, float) * least,
        )
    return units, residual


SCREENING = (
    "What cables, transformers and converters lose is counted at its high end here, so the outage hours are rather too "
    "high than too low. The simulation counts it hour by hour."
)


def with_losses_in_limits(n, inputs, seen):
    """``inputs`` whose stores may also give what is lost on the way to the loads
    they reach (``connected.store_limits``)."""
    from services.adequacy.connected import _full_mw, store_limits
    from services.solver.storage_inventory import list_storages

    if not inputs.parts or not any(s.limits for s in inputs.storage):
        return inputs
    of = {bus: j for j, p in enumerate(inputs.parts) for bus in p.buses}

    def way(j) -> list:
        """Part ``j`` and those it hangs on."""
        out = []
        while j is not None:
            out.append(j)
            j = inputs.parts[j].parent
        return out

    def costs(at, to):
        up, down = way(of.get(at)), way(of.get(to))
        shares = [inputs.parts[j].back for j in up if j not in down]
        shares += [inputs.parts[j].into for j in down if j not in up]
        out = 1.0
        for share in shares:
            out = out / np.where(share > 0.0, share, 1.0)
        return out

    place = {str(e.name): str(e.bus) for e in list_storages(n)}
    steps = len(n.snapshots)
    mine = [(s.name, place[s.name], np.broadcast_to(np.asarray(_full_mw(s), float), (steps,))) for s in inputs.storage]  # fmt: skip
    limits = store_limits(n, seen, mine, costs)
    storage = tuple(
        dataclasses.replace(s, limits=limits.get(s.name, ())) for s in inputs.storage
    )
    return dataclasses.replace(inputs, storage=storage)


def with_part_pockets(parts, pockets) -> tuple:
    """``(parts, pockets)`` that know of each other. The parts hold every loss inside the site, that of a pocket's
    feeders too, also where the pocket is the reference: its own (``back_eff``) must not be taken as well."""
    held = {}
    split: dict = {}
    for p in pockets:
        here = [j for j, part in enumerate(parts) if part.buses & set(p.buses)]
        centre = not set(p.buses) <= frozenset().union(*(parts[j].buses for j in here))
        if len(here) + centre < 2:
            continue
        for j in here:
            up = parts[j].parent
            mine = [mw for bus, mw in p.loads if bus in parts[j].buses]
            split.setdefault(j, []).append(
                Section(
                    p.name,
                    sum(mine, np.zeros(len(p.load))),
                    tuple(x for x in parts[j].units if x in p.units),
                    centre if up is None else up in here,
                )
            )
    for j, part in enumerate(parts):
        for p in pockets:
            if p.buses and set(p.buses) <= part.buses:
                held.setdefault(j, []).append(p.name)
    return (
        tuple(
            dataclasses.replace(
                part,
                pockets=tuple(held.get(j, ())),
                sections=tuple(split.get(j, ())),
            )
            for j, part in enumerate(parts)
        ),
        tuple(dataclasses.replace(p, back_eff=()) for p in pockets),
    )


def landing(parts, areas, units) -> list:
    """Per grid area ``{part: (share of its import that ends there, share of
    its firm import)}``, by the size of its Links; the rest ends at the
    reference. Where an import ends in several places, ``links_into`` tells
    the simulation which of its Links are in service."""
    out = []
    for a in areas:
        links = [
            (units[int(i)].name, float(units[int(i)].capacity_mw)) for i in a.import_idx
        ]
        firm = [(str(x), float(mw)) for x, mw in a.firm_links]
        here = {}
        for j, p in enumerate(parts):
            mine = {*p.units, *p.netted}
            shares = []
            for found in (links + firm, firm):
                whole = sum(mw for _x, mw in found)
                part = sum(mw for x, mw in found if x in mine)
                shares.append(part / whole if whole > 0.0 else 0.0)
            if any(shares):
                here[j] = tuple(shares)
        out.append(here)
    return out


def links_into(part, area, units) -> frozenset | None:
    """The Links of ``area`` that end in ``part``; None where all of them do,
    or none."""
    mine = {*part.units, *part.netted}
    links = {int(i): units[int(i)].name in mine for i in area.import_idx}
    ends = [*links.values(), *(str(x) in mine for x, _mw in area.firm_links)]
    if all(ends) or not any(ends):
        return None
    return frozenset(i for i, here in links.items() if here)


class PartRun(_PocketRun):
    """``pockets`` may lie inside a part; what they draw and send crosses its
    feeder like the rest of it."""

    def __init__(self, parts, pockets, own_t, cuts, paths=None):
        super().__init__(pockets, own_t[: len(pockets)], cuts, paths)
        self.parts = tuple(parts)
        self.part_t = own_t[len(pockets) :]
        self.section_t = self.part_t[len(self.parts) :]
        #: Per pocket in several parts what of it lies in each, ends first:
        #: ``(part, place in ``section_t``, Section)``; and the part where it
        #: counts while it is on its own (None: the reference).
        self.split_up: dict = {}
        at = {p.name: k for k, p in enumerate(pockets)}
        found = [(j, x) for j, part in enumerate(self.parts) for x in part.sections]
        for i, (j, x) in enumerate(found):
            self.split_up.setdefault(at[x.name], []).append((j, i, x))
        self.top = {
            k: next((j for j, _i, x in mine if not x.inner), None)
            for k, mine in self.split_up.items()
        }
        self.holds = [
            [k for k, p in enumerate(pockets) if p.name in part.pockets]
            for part in parts
        ]
        #: Per such pocket the run of its own parts while nothing else feeds it,
        #: and those parts as in ``split_up``; the one where it counts is the
        #: reference there.
        self.inside = {k: self._inner_run(k) for k in self.split_up}
        #: MW that arrive in a part from a grid simulated beside the site, and
        #: per step with nothing failed.
        self.arrives: dict = {}
        self.arrives_built: dict = {}
        #: Per part those that hang on it, directly or not, with the way there.
        self.behind = [[] for _ in parts]
        for j, p in enumerate(parts):
            up, way = p.parent, [j]
            while up is not None:
                self.behind[up].append((j, tuple(way)))
                way.append(up)
                up = parts[up].parent

    def _inner_run(self, k: int) -> tuple:
        places = [x for x in self.split_up[k] if x[0] != self.top[k]]
        at = {j: n for n, (j, _i, _x) in enumerate(places)}
        parts = [
            dataclasses.replace(
                self.parts[j],
                stores=tuple(
                    s for s in self.parts[j].stores if s in self.pockets[k].stores
                ),
                parent=at.get(self.parts[j].parent) if x.inner else None,
                pockets=(),
                sections=(),
            )
            for j, _i, x in places
        ]
        return PartRun(parts, (), [], ()), places

    def start_block(
        self, stores, start: int, end: int, *, any_series: bool, by_time: bool = False
    ):
        super().start_block(stores, start, end, any_series=any_series, by_time=by_time)
        for run, _places in self.inside.values():
            run.start_block(stores, start, end, any_series=any_series, by_time=by_time)
        names = _block_store_names(stores, start, end, any_series=any_series)
        self.in_part = np.array(
            [[x in p.stores for x in names] for p in self.parts], dtype=bool
        ).reshape(len(self.parts), len(names))

    def _net(self, j: int, h: int):
        """MW part ``j`` lacks (above 0) or has left, before its stores."""
        net = float(self.parts[j].load[h]) - self.part_t[j][h].astype(np.float64)
        for k in self.holds[j]:
            own = float(self.pockets[k].load[h]) - self.own_t[k][h].astype(np.float64)
            net = net - own + self.net[k]
        for k, mine in self.split_up.items():
            for part, i, x in mine:
                if part == j:
                    net = net - np.where(self.alone[k], self._piece(i, x, h), 0.0)
            if self.top[k] == j:
                net = net + np.where(self.alone[k], self.net[k], 0.0)
        return net - self.arrives.get(j, 0.0)

    def _piece(self, i: int, x: Section, h: int):
        return float(x.load[h]) - self.section_t[i][h].astype(np.float64)

    def _piece_built(self, i: int, x: Section, h: int):
        at = len(self.pockets) + len(self.parts) + i
        return float(x.load[h]) - float(self.own_full[at][h])

    def _built_gap(self, k: int, h: int) -> float:
        return float(self._gap(k, h, super()._built_gap(k, h), self._piece_built))

    def planned(self, h: int, whole):
        """With what is lost on the way, nothing failed: ``split``'s nets."""
        whole = super().planned(h, whole)
        built = [
            float(p.load[h])
            - float(self.own_full[len(self.pockets) + j][h])
            - (float(self.arrives_built[j][h]) if j in self.arrives_built else 0.0)
            for j, p in enumerate(self.parts)
        ]
        takes = []
        for k in range(len(self.pockets)):
            net = self._as_built(k, h)
            takes.append(np.where(self.alone[k], np.minimum(self.carried[k], net), net))
        for j, here in enumerate(self.holds):
            for k in here:
                built[j] = built[j] + takes[k] - super()._built_gap(k, h)
        for k, mine in self.split_up.items():
            for j, i, x in mine:
                built[j] = built[j] - np.where(
                    self.alone[k], self._piece_built(i, x, h), 0.0
                )
            if self.top[k] is not None:
                built[self.top[k]] = built[self.top[k]] + np.where(
                    self.alone[k], takes[k], 0.0
                )
        return whole + self._through(h, built)[1]

    def _gap(self, k: int, h: int, plain, piece=None):
        """With what is lost between its own parts."""
        if k not in self.split_up:
            return plain
        nets: dict = {None: plain}
        for j, i, x in self.split_up[k]:
            mine = (piece or self._piece)(i, x, h)
            nets[j] = nets.get(j, 0.0) + mine
            nets[None] = nets[None] - mine
        out = 0.0
        for j, _i, x in self.split_up[k]:
            if x.inner:
                up = self.parts[j].parent
                nets[up] = nets[up] + crossed(nets[j], self.into[j], self.back[j])
            else:
                out = out + nets[j]
        return out + nets[None]

    def _through(self, h: int, nets) -> tuple:
        """``(nets, lost)``: ``nets`` with what the parts behind each bring or
        need, and the MW all of it costs the reference on top of its own."""
        lost = 0.0
        nets = list(nets)
        for j, p in enumerate(self.parts):
            here = crossed(nets[j], self.into[j], self.back[j])
            lost = lost + here - nets[j]
            if p.parent is not None:
                nets[p.parent] = nets[p.parent] + here
        return nets, lost

    def split(self, h: int, deficit):
        self.into = [float(p.into[h]) for p in self.parts]
        self.back = [float(p.back[h]) for p in self.parts]
        deficit = super().split(h, deficit)
        self.nets, lost = self._through(
            h, [self._net(j, h) for j in range(len(self.parts))]
        )
        return deficit + lost

    def lost_without(self, h: int, mw, apart, of_sections):
        """MW lost in step ``h`` when the units give ``mw[j]`` less in each part:
        what the generators that still have to start must cover as well.
        ``apart``: ``starts.Run._apart``'s; ``of_sections``: ``mw`` of the
        sections in several parts, as in ``section_t``."""
        self.into = [float(p.into[h]) for p in self.parts]
        self.back = [float(p.back[h]) for p in self.parts]
        nets = [
            float(p.load[h]) - self.part_t[j][h] + less - self.arrives.get(j, 0.0)
            for j, (p, less) in enumerate(zip(self.parts, mw))
        ]
        for k, (held, net, plain) in apart.items():
            for j, i, x in self.split_up.get(k, ()):
                piece = self._piece(i, x, h) + of_sections[i]
                nets[j] = nets[j] - np.where(held, piece, 0.0)
            for j, here in enumerate(self.holds):
                if k in here:
                    nets[j] = nets[j] - np.where(held, plain, 0.0)
            at = self.top.get(
                k, next((j for j, x in enumerate(self.holds) if k in x), None)
            )
            if at is not None:
                nets[at] = nets[at] + np.where(held, net, 0.0)
        return self._through(h, nets)[1]

    def _allowed(self, j: int, deficit, lack: bool):
        """MW that part ``j``'s need may fall (``lack``) or else rise before the
        reference is even, or no more is gained there."""
        room = np.maximum(deficit if lack else -deficit, 0.0)
        for x in reversed(self._up(j)):
            net, into, back = self.nets[x], self.into[x], self.back[x]
            here = crossed(net, into, back)
            if lack:
                room = np.maximum(net - uncrossed(here - room, into, back), 0.0)
            else:
                # What can't get out is free to use.
                room = np.maximum(uncrossed(here + room, into, back) - net, 0.0)
        return room

    def _settle(self, j: int, net, deficit):
        """``deficit`` once part ``j`` has ``net`` left to cover."""
        while True:
            into, back = self.into[j], self.back[j]
            change = crossed(net, into, back) - crossed(self.nets[j], into, back)
            self.nets[j] = net
            j = self.parts[j].parent
            if j is None:
                return deficit + change
            net = self.nets[j] + change

    def dispatch(
        self, h: int, deficit, soc, p_nom, e_nom, eff_s, eff_d, order, split=None
    ):
        left = np.repeat(p_nom[:, None], deficit.size, axis=1)
        self._alone_first(h, soc, left, p_nom, e_nom, eff_s, eff_d, order)
        work = self._work(soc, e_nom, eff_s, eff_d, order=order, p_nom=p_nom)
        rest, _slope = self._in_order(h, deficit, soc, left, eff_s, eff_d, work, split)
        return rest

    def flow(
        self, h: int, deficit, soc, p_nom, e_nom, eff_s, eff_d, split=None, busy=None
    ) -> tuple:
        # A step asks again at every change in it, each time for all that ``split``
        # found missing, not for what the stores left the last time.
        asked = self.nets, self.own_def
        self.nets, self.own_def = list(self.nets), list(self.own_def)
        power, own_slope, unserved, short = self._alone_flow(
            h, deficit, soc, p_nom, e_nom, eff_s, eff_d, busy
        )
        work = self._work(soc, e_nom, eff_s, eff_d, busy=busy, p_nom=p_nom)
        rest, slope = self._in_order(h, deficit, soc, power, eff_s, eff_d, work, split)
        self.nets, self.own_def = asked
        return rest, slope + own_slope, unserved, short

    def _work(self, soc, e_nom, eff_s, eff_d, *, order=None, busy=None, p_nom=None):
        """``_in_order``'s ``work``: over a whole step with ``order``, else the
        slopes within one. ``p_nom``: the stores' power, which they share a need
        by where ``by_power`` (E4-60)."""

        def size(share):
            return np.broadcast_to((p_nom * share)[:, None], soc.shape)

        def step(need, power, share, limits, by_power=False):
            before = soc.copy()
            if by_power:
                rest = _discharge_by_power(
                    need, soc, power * share[:, None], size(share), eff_d * share, limits
                )  # fmt: skip
                return rest, soc - before
            rest = _dispatch(
                need, soc, power * share[:, None], e_nom, eff_s / share, eff_d * share,
                order, limits, limits,
            )  # fmt: skip
            return rest, soc - before

        def slopes(need, power, share, limits, by_power=False):
            _row, mw = limits
            args = e_nom, eff_s / share, eff_d * share, busy
            power = power * share[:, None]
            if by_power:
                return _now_by_power(
                    need, soc, power, size(share), e_nom, eff_d * share, limits
                )
            rest, slope = _fullest_first(need, soc, power, *args)
            if self.in_pocket.any():
                rest, slope = _within_room(
                    rest, slope, need, soc, power, *args, self.in_pocket, mw, mw
                )
            return rest, slope

        return slopes if order is None else step

    def _mine(self) -> list:
        """A pocket in several parts has its stores serve it in ``_by_itself``."""
        return [
            mine & (k not in self.split_up) for k, mine in enumerate(super()._mine())
        ]

    def _by_itself(self, k: int, h: int, soc, power, eff_s, eff_d, work):
        """The stores of pocket ``k`` for what it lacks or loses on its own, over
        the ways inside it. Returns what they did, as ``work`` does."""
        run, places = self.inside[k]
        alone = self.alone[k]
        run.into = [self.into[j] if x.inner else 1.0 for j, _i, x in places]
        run.back = [self.back[j] if x.inner else 1.0 for j, _i, x in places]
        run.room, run.give, run.export = [], [], []
        run.nets, _lost = run._through(
            h, [np.where(alone, self._piece(i, x, h), 0.0) for _j, i, x in places]
        )
        mine = self.in_pocket[k][:, None] & alone[None, :]
        self.own_def[k], done = run._in_order(
            h, np.where(alone, self.own_def[k], 0.0), soc, np.where(mine, power, 0.0),
            eff_s, eff_d, work,
        )  # fmt: skip
        return done

    def _alone_first(self, h, soc, left, p_nom, e_nom, eff_s, eff_d, order):
        super()._alone_first(h, soc, left, p_nom, e_nom, eff_s, eff_d, order)
        for k, (run, _places) in self.inside.items():
            if self.alone[k].any():
                work = run._work(soc, e_nom, eff_s, eff_d, order=order)
                done = self._by_itself(k, h, soc, left, eff_s, eff_d, work)
                left -= np.abs(_store_mw(done, eff_s, eff_d))

    def _alone_flow(self, h, deficit, soc, p_nom, e_nom, eff_s, eff_d, busy=None):
        slopes = np.zeros(soc.shape)
        full = np.repeat(p_nom[:, None], deficit.size, axis=1)
        for k, (run, _places) in self.inside.items():
            if self.alone[k].any():
                work = run._work(soc, e_nom, eff_s, eff_d, busy=busy)
                slopes += self._by_itself(k, h, soc, full, eff_s, eff_d, work)
        power, own, unserved, short = super()._alone_flow(
            h, deficit, soc, p_nom, e_nom, eff_s, eff_d, busy
        )
        power = np.maximum(power - np.abs(_store_mw(slopes, eff_s, eff_d)), 0.0)
        return power, own + slopes, unserved, short

    def _in_order(
        self, h: int, deficit, soc, left, eff_s, eff_d, work, split=None
    ) -> tuple:
        """``(rest, change of the stores)``: each part's stores for what it lacks
        and with what it has left, then the reference's stores (or, with a
        surplus, all of them), then the parts' stores for what is still missing.

        ``work(need, power, share, limits, by_power)`` runs some stores for ``need`` MW of
        the reference; a MW at a store's bus is ``share`` MW of the reference.
        ``left``: MW each store can still give or take, at its bus. ``split``:
        whose turn it is (``mc._served``); this order holds within each turn."""
        total = np.zeros(soc.shape)
        given = np.zeros(soc.shape)
        free = np.full(deficit.shape, np.inf)
        room = np.array([*self.room, free])
        give = np.array(
            [*(g + r for g, (r, _arrives) in zip(self.give, self.export)), free]
        )
        in_pocket = np.vstack([self.in_pocket, ~self.in_pocket.any(axis=0)[None, :]])
        inside = self.in_part.any(axis=0)

        to_top = self._to_top()

        able, by_power = np.ones((1, 1), dtype=bool), False  # of this turn

        def run(need, which, share, at=None):
            nonlocal left, total, given
            may = which & able
            power = self.gate(
                h, np.where(may, np.maximum(left, 0.0), 0.0), need, soc, given,
                by_power=by_power,
            )  # fmt: skip
            # A pocket's limit counts at its bus too; all of its stores share it.
            lack, spare = (
                np.array([share[x][0] if x.any() else 1.0 for x in in_pocket])[:, None]
                for _ in range(2)
            )
            # Where it lies in several parts, the limit counts where it ends: what
            # its stores give inside it saves what that need draws from there.
            for k in self.split_up:
                used = in_pocket[k] & np.any(which, axis=1)
                if used.any():
                    lack[k] = (share / to_top[1])[used][0]
                    spare[k] = (share * to_top[0])[used][0]
                lack[k] = self._drawn_over(k, at) or lack[k]
            mw = np.where(need > 0.0, give * lack, room * spare)
            rest, slope = work(need, power, share, (self.room_of, mw), by_power)
            at_bus = _store_mw(slope, eff_s, eff_d)
            left = left - np.abs(at_bus)
            given = given + np.maximum(-at_bus, 0.0)
            for k, mine in enumerate(in_pocket[:-1]):
                room[k] = np.maximum(
                    room[k]
                    - (np.maximum(at_bus[mine], 0.0) / to_top[0][mine, None]).sum(
                        axis=0
                    ),
                    0.0,
                )
                gave = np.maximum(-at_bus[mine], 0.0)
                if k in self.split_up:
                    gave = gave * share[mine, None] / lack[k]
                give[k] = np.maximum(give[k] - gave.sum(axis=0), 0.0)
            total = total + slope
            return rest

        one = np.ones(inside.size)
        # The stores of a must-stay-on section wait until all others have given:
        # they are what it lives on when its feeder fails.
        kept = self.in_pocket.any(axis=0)
        reach = [self._shares(j) for j in range(len(self.parts))]

        def serve(j: int, mine, share, deficit, *, lack: bool):
            """Stores ``mine`` for what part ``j`` lacks or has left."""
            net = self.nets[j]
            need = np.minimum(
                np.maximum(net if lack else -net, 0.0), self._allowed(j, deficit, lack)
            )
            if not (mine.any() and (need > 0.0).any()):
                return deficit
            if lack:
                rest = run(need, mine[:, None], share, j)
                return self._settle(j, net - (need - rest), deficit)
            rest = run(-need, mine[:, None], share)
            return self._settle(j, net + (need + rest), deficit)

        into_top, back_top = self._shares(None)
        into_top[~inside] = back_top[~inside] = 1.0

        def last(which, deficit):
            need = np.maximum(deficit, 0.0)
            if not (which.any() and need.any()):
                return deficit
            rest = run(need, which[:, None], np.where(back_top > 0.0, back_top, 1.0))
            return np.where(deficit > 0.0, rest, deficit)

        def once(deficit, those, shared):
            nonlocal able, by_power
            able, by_power = those, shared
            # What is shared by power is a shortfall: the first turn has the surplus.
            for lack, which in ((True, ~kept), (False, one > 0.0))[: 2 - shared]:
                for j, mine in enumerate(self.in_part):
                    deficit = serve(j, mine & which, one, deficit, lack=lack)
                    into, back = reach[j]
                    share = (
                        back
                        if lack
                        else np.divide(1.0, into, out=one.copy(), where=into > 0.0)
                    )
                    behind = (back if lack else into) > 0.0
                    share = np.where(behind, share, 1.0)
                    deficit = serve(j, behind & which, share, deficit, lack=lack)
            # A shortfall: the reference's stores. A surplus: every store it reaches.
            which = np.where(
                deficit > 0.0, (~inside & ~kept)[:, None], into_top[:, None] > 0.0
            )
            deficit = run(deficit, which, 1.0 / np.where(into_top > 0.0, into_top, 1.0))

            deficit = last(inside & ~kept & (back_top > 0.0), deficit)
            if kept.any():
                for j, mine in enumerate(self.in_part):
                    deficit = serve(j, mine & kept, one, deficit, lack=True)
                    there = reach[j][1]
                    share = np.where(there > 0.0, there, 1.0)
                    deficit = serve(j, (there > 0.0) & kept, share, deficit, lack=True)
                deficit = last(kept & (back_top > 0.0), deficit)
            return deficit

        rest = _served(deficit, split, once)
        # What a pocket still draws or could send, for a count of interruptions.
        self.give_left = list(give[:-1])
        self.ways_left = [np.zeros(deficit.shape) for _ in self.pockets]
        return rest, total

    def _drawn_over(self, k: int, j) -> float | None:
        """The share of a MW that reaches part ``j`` of pocket ``k`` from where
        its feeders end; None where ``j`` lies outside it."""
        inner = {i: x.inner for i, _i, x in self.split_up[k]}
        if j not in inner:
            return None
        share = 1.0
        while inner.get(j):
            share *= self.into[j] or 1.0
            j = self.parts[j].parent
        return share

    def _to_top(self) -> tuple:
        """``(into, back)`` per store on the way through its own section, 1
        where it lies in one part."""
        into, back = np.ones(self.in_part.shape[1]), np.ones(self.in_part.shape[1])
        for k, mine in self.split_up.items():
            inner = {j for j, _i, x in mine if x.inner}
            for j, _i, _x in mine:
                here = self.in_part[j] & self.in_pocket[k]
                while j in inner:
                    into[here] *= self.into[j] or 1.0
                    back[here] *= self.back[j] or 1.0
                    j = self.parts[j].parent
        return into, back

    def _shares(self, j) -> tuple:
        """``(into, back)`` per store on the way between part ``j`` (None: the
        reference) and the parts behind it; 0 for every other store."""
        size = self.in_part.shape[1]
        into, back = np.zeros(size), np.zeros(size)
        found = (
            self.behind[j]
            if j is not None
            else [(k, self._up(k)) for k in range(len(self.parts))]
        )
        for k, way in found:
            into[self.in_part[k]] = np.prod([self.into[x] for x in way])
            back[self.in_part[k]] = np.prod([self.back[x] for x in way])
        return into, back

    def _up(self, k: int) -> list:
        way = [k]
        while self.parts[way[-1]].parent is not None:
            way.append(self.parts[way[-1]].parent)
        return way
