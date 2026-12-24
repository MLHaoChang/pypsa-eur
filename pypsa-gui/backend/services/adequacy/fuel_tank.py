# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-43: a fuel tank that can run empty in the outage simulation.

The units on the tank (``Tank.units``) run after every other unit and before the
batteries. They burn fuel for what is still missing then, and, with
``Tank.charges``, for what the batteries take beyond the other units' surplus.

* The tank starts full. The first fuel burnt from a full tank orders a delivery;
  ``delivery_h`` later it is full again, whatever its size, and the next fuel
  burnt orders the next one.
* Before hours that are repeated to stand for a year, the run-up starts with a
  delivery on its way, due at a random time: units that run nearly every hour
  would otherwise meet the same part of the delivery cycle in every draw. The
  run-up is longer than a delivery, so the tank's first level is forgotten.
* With the tank empty its units give nothing until then.
* Units that run share the load in proportion to their size, each at one
  efficiency at any load. Between places the hub's units run before those of a
  pocket without ``charges``, and stand back first for a surplus with it; with
  different efficiencies that changes the fuel burnt a little.
* With two pockets behind lossy feeders the units may burn more than the least
  that serves the load: up to 5.6 MW of fuel in the random sites tried (GK A2).
  The tank is empty earlier then, never later.
* In steps of one hour the fuel limits the hour's energy; longer steps are
  followed to the moment the tank runs empty or is filled (``mc._follow_step``).

A run without a tank, or with one that never runs empty, is the same bit for bit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np


@dataclass(frozen=True)
class Tank:
    """The site's fuel tank: ``fuel_mwh`` usable MWh of fuel; ``units``: ``((name
    in MCInputs.units, MWh of electricity per MWh of fuel), ...)``."""

    name: str
    fuel_mwh: float
    units: tuple
    delivery_h: float
    #: Whether its units run to charge batteries.
    charges: bool = True
    #: Whether nobody entered the size, or the delivery time.
    size_assumed: bool = False
    delivery_assumed: bool = False

    def __post_init__(self):
        if not (math.isfinite(self.fuel_mwh) and self.fuel_mwh > 0):
            raise ValueError(f"tank {self.name}: its fuel must be above 0 MWh")
        if not (math.isfinite(self.delivery_h) and self.delivery_h >= 1):
            raise ValueError(f"tank {self.name}: a delivery takes at least 1 h")
        names = [x for x, _ in self.units]
        if not names or len(set(names)) != len(names):
            raise ValueError(f"tank {self.name}: name each of its units once")
        for x, eta in self.units:
            if not 0 < eta <= 1:
                raise ValueError(
                    f"tank {self.name}: the efficiency of {x} must be above 0 and "
                    "at most 1"
                )


#: The spawn key of the stream ``TankRun.phases`` draws from.
_PHASE_KEY = 0x0FEED43

#: What a result says while fuel is taken as endless, and which way it errs.
ENDLESS = (
    "It assumes the fuel lasts through every outage, so the shortfall can be too low."
)
#: What a met goal rests on then, on every surface that shows the verdict.
IF_LASTS = "if the fuel lasts through every outage"
#: Hours at full power of all its units that a tank holds whose size nobody
#: entered (BBK, Praxis im Bevölkerungsschutz 13, 2nd ed. 2019, p. 17).
ASSUMED_H = 72.0
ASSUMED_SIZE = (
    f"Nobody entered the tank's size, so it holds at least what all gensets on it burn in "
    f"{ASSUMED_H:g} h at full power, those the plan adds included. The cost has no tank in it."
)
NEVER_EMPTY = (
    "With this size and this delivery time, both assumed, the fuel never runs out. Enter your "
    "own values to check it."
)
#: How a tank is followed, for the result.
RULES = (
    "The tank starts full. The first fuel burnt from a full tank orders a delivery, "
    "which fills it whatever its size.",
    "A genset burns the same fuel per MWh at part load as at full load.",
)


def fuel_units(n, units) -> tuple:
    """The generators that serve the site (its ``units`` and those that count as
    never failing) and burn a fuel somebody has to supply: gas by a pipeline, oil
    from a tank (``bop.fuel_kind``)."""
    from services.adequacy.bop import fuel_kind
    from services.adequacy.copt import must_take_generators

    carrier = n.generators.carrier
    names = dict.fromkeys(
        [*(u.name for u in units), *map(str, must_take_generators(n))]
    )
    return tuple(x for x in names if x in carrier.index and fuel_kind(carrier[x]))


def full_burn(inputs, on_tank) -> float:
    """MW of fuel that the units ``on_tank`` (as ``Tank.units``) burn at most, all
    of them running at full power in the period where they are largest."""

    def most(series):
        return 1.0 if series is None else float(np.max(series, initial=0.0))

    burns = dict(on_tank)
    return sum(
        (u.capacity_mw if u.capacity_series is None else most(u.capacity_series))
        * most(u.profile)
        / burns[u.name]
        for u in inputs.units
        if u.name in burns
    )


def lasts(inputs) -> bool:
    """Whether the tank can never run empty: it holds the fuel that all its units
    burn at full power until the delivery that the first of it ordered. That comes
    at the end of an hour; a longer step is followed to the moment it comes. The
    tank starts full, also in a run-up, and every delivery fills it."""
    tank = inputs.tank
    need = full_burn(inputs, tank.units) * math.ceil(tank.delivery_h)
    return need <= tank.fuel_mwh * (1.0 + 1e-9)


def endless(inputs) -> list:
    """The units of ``inputs`` whose fuel is taken as endless."""
    held = {x for x, _ in inputs.tank.units} if inputs.tank else set()
    return [x for x in inputs.fuel_units if x not in held]


def only_if(inputs, met: bool = True) -> str:
    """What a goal that is ``met`` rests on: fuel that is taken as endless, or a
    tank size or delivery time nobody entered. A missed one names the assumed tank
    alone (owner, FUEL-TANK-3): endless fuel only helps it. "" where it rests on
    neither."""
    said = [IF_LASTS] if met and endless(inputs) else []
    tank = inputs.tank
    if tank and tank.size_assumed:
        said.append(f"if the tank holds {tank.fuel_mwh:,.0f} MWh (assumed)")
    if tank and tank.delivery_assumed:
        said.append(f"if a fuel delivery takes {tank.delivery_h:g} h (assumed)")
    return " and ".join(said)


def stored_if(payload) -> str:
    """``only_if`` as a stored result holds it (``fuel_if``), beside a goal that is
    met or missed; one from before the tank was read from the project lists the
    units with endless fuel alone."""
    if payload.get("verdict") not in ("pass", "fail"):
        return ""
    said = payload.get("fuel_if") or (IF_LASTS if payload.get("fuel_assumed") else "")
    return "" if payload["verdict"] == "fail" and said == IF_LASTS else said


def undecided(inputs, met: bool, still_missed) -> str:
    """Why a goal that is met, or missed, is not decided all the same because of
    the fuel; "" where it is decided. The one place for that rule.

    Met with the fuel of a tank taken as endless, because its size or the time to
    a delivery is not entered: not decided. Missed: not decided where the same
    draws meet it once the gensets no longer charge the batteries, which
    ``still_missed(tank)`` says."""
    if met:
        return (
            f"The goal is met only {IF_LASTS}. {inputs.fuel_why}"
            if inputs.fuel_why
            else ""
        )
    tank = inputs.tank
    if tank and tank.charges and inputs.storage:
        if not still_missed(replace(tank, charges=False)):
            return (
                "The goal is missed when the gensets also charge the batteries, but not when "
                "they only serve the load."
            )
    return ""


def missed_on(inputs, still_missed) -> str:
    """What a missed goal rests on: a tank size or a delivery time that is only
    assumed, where the same draws meet the goal with endless fuel. The goal is
    missed all the same (owner, FUEL-TANK-2); "" where the fuel changes nothing."""
    tank = inputs.tank
    if tank is None or not (tank.size_assumed or tank.delivery_assumed):
        return ""
    if still_missed(None):
        return ""
    enter = " and ".join(
        x
        for x, on in (
            ("the size of your tank", tank.size_assumed),
            ("how long a delivery takes", tank.delivery_assumed),
        )
        if on
    )
    return f"If the fuel always lasted, the goal would not be missed. Enter {enter} to check your own."


def followed(inputs) -> dict | None:
    """What a result says of the fuel it followed, or why it did not; None where
    no unit burns from a tank."""
    tank = inputs.tank
    if tank is None:
        return {"why_not": inputs.fuel_why} if inputs.fuel_why else None
    return {
        "tank_mwh": tank.fuel_mwh,
        "tank_assumed": tank.size_assumed,
        "delivery_h": tank.delivery_h,
        "delivery_assumed": tank.delivery_assumed,
        "units": [x for x, _ in tank.units],
    }


def with_fuel(warning: str, inputs) -> str:
    """A study's standing warning, with what it says of the fuel: the tank it
    follows and how, and ``ENDLESS`` where that holds."""
    said = [warning]
    if tank := inputs.tank:
        said.append(
            f"It follows the site's fuel tank: {_tank_words(tank)}. {' '.join(RULES)}"
        )
        grown = ASSUMED_H * full_burn(inputs, tank.units) <= tank.fuel_mwh * (1 + 1e-9)
        if tank.size_assumed and grown:
            said.append(ASSUMED_SIZE)
        if tank.size_assumed and tank.delivery_assumed and lasts(inputs):
            said.append(NEVER_EMPTY)
        if tank.charges and inputs.storage:
            said.append("The gensets also run to charge the batteries.")
    if endless(inputs):
        said += [ENDLESS, inputs.fuel_why]
    return " ".join(filter(None, said))


def _tank_words(tank) -> str:
    return (
        f"{tank.fuel_mwh:,.0f} MWh{' (assumed)' * tank.size_assumed} and "
        f"a delivery in {tank.delivery_h:g} h{' (assumed)' * tank.delivery_assumed}"
    )


def goal_note(status: str, inputs) -> str:
    """The sentence a loop adds: what a plan that met its goal rests on, or that
    the fuel may be why none did."""
    tank = inputs.tank
    if status == "unreachable" and tank:
        return (
            f" The fuel tank ({_tank_words(tank)}) is counted; with a larger tank or faster "
            "deliveries the goal may be within reach."
        )
    rests = only_if(inputs) if status == "met" else ""
    return f" It meets the goal only {rests}." if rests else ""


def check(tank: Tank | None, units) -> None:
    if tank is None:
        return
    fleet = {u.name for u in units}
    for x, _ in tank.units:
        if x not in fleet:
            raise ValueError(f"tank {tank.name}: unit {x} is not in the fleet")


class TankRun:
    """The tank's part of an hour loop. ``power[k]`` and ``burn[k]``, ``(H,
    draws)``: the MW its units that are up give at most and the MW of fuel they
    burn for it; ``k`` 0 at the hub, then in each pocket."""

    def __init__(self, tank: Tank, power: list, burn: list):
        self.tank = tank
        self.power = power
        self.burn = burn
        draws = power[0].shape[1]
        #: MWh in the tank, and the hours until a delivery (0: none on its way).
        self.level = np.full((1, draws), float(tank.fuel_mwh))
        self.due = np.zeros((1, draws))
        self.size = np.array([float(tank.fuel_mwh)])
        self.wait = np.array([float(tank.delivery_h)])
        self.waiting = np.zeros(draws, dtype=bool)

    @staticmethod
    def groups(tank: Tank, units, pockets) -> list:
        """``(place, efficiency, unit positions)`` per place and efficiency."""
        at = {u.name: i for i, u in enumerate(units)}
        place = {x: k for k, p in enumerate(pockets, 1) for x in p.units}
        out: dict = {}
        for x, eta in tank.units:
            out.setdefault((place.get(x, 0), float(eta)), set()).add(at[x])
        return [(k, eta, frozenset(idx)) for (k, eta), idx in out.items()]

    @classmethod
    def sampled(cls, tank, groups, parts, n_pockets: int) -> TankRun:
        shape = parts[0].shape
        power = [np.zeros(shape) for _ in range(n_pockets + 1)]
        burn = [np.zeros(shape) for _ in range(n_pockets + 1)]
        for (k, eta, _), mw in zip(groups, parts):
            power[k] += mw
            burn[k] += mw / eta
        return cls(tank, power, burn)

    def fill(self, phase=None) -> None:
        """Full. ``phase`` (the start of a run-up): with a delivery already on its
        way, that share of the delivery time from now."""
        self.level[:] = self.size[0]
        self.due[:] = 0.0
        self.waiting[:] = False
        if phase is not None:
            self.due[0] = np.maximum(np.ceil(phase * self.wait[0]), 1.0)
            self.waiting[:] = True

    @staticmethod
    def phases(seed, draws: int):
        """A function that gives each draw's ``phase``, always the same ones for
        ``seed``, on a stream of its own: no outage changes."""
        base = (
            seed
            if isinstance(seed, np.random.SeedSequence)
            else np.random.SeedSequence(seed)
        )
        rng = np.random.default_rng(
            np.random.SeedSequence(
                base.entropy,
                spawn_key=(*base.spawn_key, _PHASE_KEY),
                pool_size=base.pool_size,
            )
        )
        return lambda: rng.random(draws)

    def _share(self, h: int, dt: float | None) -> np.ndarray:
        """The share of its units' power the fuel allows: over ``dt`` hours, or at
        this moment (None)."""
        if dt is None:
            return np.where(self.level[0] > 1e-9 * self.size[0], 1.0, 0.0)
        full = sum(b[h] for b in self.burn) * dt
        return np.divide(
            self.level[0], full, out=np.ones_like(full), where=full > self.level[0]
        )

    def missing(self, h: int, deficit, run=None, dt=None) -> list:
        """Per place the MW that its units do not give although they are up: no
        fuel, or (without ``charges``) no load. ``deficit``: the hub's MW with
        all of them running; ``run``: the pockets (``mc._PocketRun``)."""
        self.offer = [p[h] * self._share(h, dt) for p in self.power]
        out = [p[h] - x for p, x in zip(self.power, self.offer)]
        if self.tank.charges:
            return out
        # What the hub needs without them. A pocket draws from it what its
        # feeders carry; of its surplus only what arrives there counts.
        need = deficit + sum(p[h] for p in self.power)
        used = [np.zeros_like(need) for _ in self.offer]
        ways = []
        for k, x in enumerate(self.offer[1:]):
            gap, carried, back, arrives = run.alone_without(k, h, self.power[k + 1][h])
            alone = np.maximum(gap - carried, 0.0)
            used[k + 1] = np.minimum(alone, x)
            spare = np.maximum(-gap, 0.0)
            sent = np.minimum(spare, back)
            need = need - alone + spare - sent * arrives
            ways.append((np.maximum(gap, 0.0) - alone, back - sent, arrives))
        need = np.maximum(need, 0.0)
        used[0] = np.minimum(self.offer[0], need)
        need = need - used[0]
        for k, (drawn, back, arrives) in enumerate(ways, 1):
            # In place of what the pocket draws, then out of it.
            own = np.minimum(np.minimum(self.offer[k] - used[k], drawn), need)
            need = need - own
            out_of = np.minimum(
                np.minimum(self.offer[k] - used[k] - own, back), need / arrives
            )
            need = need - out_of * arrives
            used[k] = used[k] + own + out_of
        self.offer = used
        return [p[h] - x for p, x in zip(self.power, used)]

    def fuel(self, h: int, rest, run=None) -> np.ndarray:
        """MW of fuel burnt: what is on offer less the surplus that nobody took,
        after the stores. ``rest``: the hub's deficit (its surplus below 0). A
        pocket's units also stand back for the hub's surplus, as far as the
        pocket can take it."""
        spare = np.maximum(-rest, 0.0)
        out = np.zeros(spare.shape)
        for k, x in enumerate(self.offer):
            if k:
                x = np.maximum(x - np.maximum(-run.own_left[k - 1], 0.0), 0.0)
            less = np.minimum(x, spare)
            if k:
                less = np.minimum(less, run.room_left(k - 1))
            spare = spare - less
            full = self.power[k][h]
            out += np.divide(
                (x - less) * self.burn[k][h],
                full,
                out=np.zeros_like(out),
                where=full > 0.0,
            )
        return np.where(out > 1e-9, out, 0.0)

    def after(self, fuel, dt: float) -> None:
        """An hour's end: the fuel is gone, an order may be placed or arrive."""
        self._order(fuel > 0.0)
        self.level[0] = np.maximum(self.level[0] - fuel * dt, 0.0)
        self.due[0] = np.maximum(self.due[0] - dt, 0.0)
        self.arrive()

    def _order(self, burns) -> None:
        new = burns & ~self.waiting
        self.due[0] = np.where(new, self.wait[0], self.due[0])
        self.waiting |= new

    def arrive(self) -> None:
        came = self.waiting & (self.due[0] <= 1e-9)
        self.level[0] = np.where(came, self.size[0], self.level[0])
        self.waiting &= ~came

    def fleets(self) -> tuple:
        """For ``mc._follow_step``: the tank and the time to a delivery, two
        things that run down to 0."""
        return ((self.level, self.size), (self.due, self.wait))

    def slopes(self, fuel, busy=None) -> tuple:
        """How fast they do, ``fuel`` MW being burnt in the draws ``busy``."""
        there = np.ones(fuel.shape, dtype=bool)
        if busy is not None:
            there[:] = False
            there[busy] = True
        self._order(there & (fuel > 0.0))
        return (
            np.where(there, -fuel, 0.0)[None],
            np.where(there & self.waiting, -1.0, 0.0)[None],
        )
