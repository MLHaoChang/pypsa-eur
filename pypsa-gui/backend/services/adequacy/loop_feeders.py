# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The feeders of must-stay-on buses in the sizing loops (E4-49).

The reliability study adds the hours in which such a bus is cut off (``critical_feeders``). A loop that leaves them out
calls a plan "met" that the study then rejects. So each plan a loop prices goes through the study's own functions:

* a pocket with supply of its own is drawn with the fleet (``mc_pocket_specs``);
* one without is added in closed form (``compose``);
* one that can be neither drawn nor added holds a "met" back (``bounded_verdict``).

More supply does not help a bus that is cut off. Where the feeders alone miss the goal, ``feeders_alone`` says so before
the first solve; where only the bad case of their assumed failure data does, it says that their own data must be
entered first.
"""

from __future__ import annotations

import dataclasses
import hashlib
from dataclasses import dataclass, field

import numpy as np

from services.adequacy import critical_feeders as cf
from services.adequacy import feeder_pairs

__all__ = ["Plan", "feeders_alone", "judged", "snapshot"]


@dataclass(frozen=True)
class Plan:
    """What the simulation reads of one plan (``inputs``, with the pockets it draws), and its feeders."""

    inputs: object
    rows: list = field(default_factory=list)
    pockets: list = field(default_factory=list)
    #: The same plan without the machines whose gas contract is not stated; None without one.
    without_gas: Plan | None = None
    #: The same plan with feeders that may fail together as one, without gas that may be cut; None without such feeders
    #: and where they can't be taken as one (``feeder_pairs.as_one``).
    together: Plan | None = None
    #: Those feeders (``feeder_pairs.in_doubt``).
    doubt: dict = field(default_factory=dict)
    #: What a loop says of its gas machines when it ends without a plan.
    gas_note: str | None = None

    @property
    def added(self) -> list:
        """The pockets whose hours are added in closed form."""
        return [p for p in self.pockets if not p.bound and not p.sampled]

    @property
    def added_h(self) -> float:
        """Their hours over the horizon."""
        return self._hours(self.added)

    def _hours(self, pockets) -> float:
        return cf.pocket_terms(pockets, np.asarray(self.inputs.weights, dtype=float))[0]

    def digest(self, of_inputs: str) -> str:
        """``of_inputs`` (the fleet's hash) with everything read of the feeders: equal means the same result."""
        if not self.rows:
            return of_inputs
        h = hashlib.sha256(of_inputs.encode())
        for r in self.rows:
            h.update(f"{r['name']}\x1f{r['model']}\x1f{r.get('q')}\x1f{r.get('mttr_hours')}\x1f"
                     f"{r.get('chained')}\x1e".encode())  # fmt: skip
        # Every field, so that one added later counts too: ``feeder_mw``, what each feeder carries, was forgotten once.
        for p in (*self.pockets, *getattr(self.inputs, "pockets", ())):
            for f in dataclasses.fields(p):
                _feed(h, getattr(p, f.name))
        return h.hexdigest()


def _feed(h, value) -> None:
    """``value`` (a field of a pocket) into the hash ``h``, with where it starts and ends."""
    if isinstance(value, np.ndarray):
        h.update(f"{value.shape}\x1f".encode())
        h.update(np.asarray(value, dtype=np.float64).tobytes())
    elif isinstance(value, dict | list | tuple):
        h.update(f"{len(value)}\x1f".encode())
        for x in value.items() if isinstance(value, dict) else value:
            _feed(h, x)
    else:
        h.update(repr(value).encode())
    h.update(b"\x1e")


def snapshot(n, *, cfg=None) -> Plan:
    """The plan ``n`` holds now. Machines whose gas the supplier may cut count as nothing (GAS-CONTRACT-1). The
    solve may still buy them; a loop that ends without a plan says so (``gas_line.not_counted_in_a_loop``). Call under the PyPSAService lock."""
    from services.adequacy.gas_line import without_gas
    from services.adequacy.link_supply import loop_scope

    away = loop_scope(n, keep_zero_capacity=True).excluded_buses
    side = [str(b) for b in n.buses.index if str(b) not in away]
    plan = _gas_plan(n, side, cfg)
    doubt = feeder_pairs.in_doubt(n, plan.rows)
    if not doubt:
        return plan
    one = feeder_pairs.as_one(without_gas(n, side), doubt)
    together = None if one is None else _snapshot(one, cfg)
    return dataclasses.replace(plan, doubt=doubt, together=together)


def _gas_plan(n, side: list[str], cfg) -> Plan:
    from services.adequacy.gas_line import (
        in_doubt,
        not_counted_in_a_loop,
        off_site,
        without_gas,
    )

    plan = dataclasses.replace(
        _snapshot(without_gas(n, side, ("yes",)), cfg),
        gas_note=not_counted_in_a_loop(n),
    )
    if said := off_site(n, plan.inputs.units, side):
        inputs = dataclasses.replace(
            plan.inputs, fleet_notes=(*plan.inputs.fleet_notes, said)
        )
        return dataclasses.replace(plan, inputs=inputs)
    if "" in in_doubt(n, plan.inputs, side).values():
        return dataclasses.replace(
            plan, without_gas=_snapshot(without_gas(n, side), cfg)
        )
    return plan


def _snapshot(n, cfg) -> Plan:
    from services.adequacy.eh_stages import _critical_pockets
    from services.adequacy.link_supply import assemble_fleet, loop_scope

    scope = loop_scope(n, keep_zero_capacity=True)
    rows = scope.critical_feeders
    scope.loop_note = cf.counted_note(rows)
    inputs = assemble_fleet(n, scope, keep_zero_capacity=True, cfg=cfg)
    if not rows:
        return Plan(inputs)
    pockets = _critical_pockets(n, scope, inputs, cfg=cfg)
    drawn = cf.mc_pocket_specs(n, rows, pockets, inputs)
    if drawn:
        inputs = dataclasses.replace(inputs, pockets=drawn)
    return Plan(inputs, rows, pockets)


def _can_change(n, pocket) -> bool:
    """Whether the loop may build something at the pocket: another feeder, or supply of its own."""
    buses = set(pocket.pocket_buses)
    for frame, size in (
        ("generators", "p_nom"),
        ("storage_units", "p_nom"),
        ("stores", "e_nom"),
        ("links", "p_nom"),
        ("lines", "s_nom"),
        ("transformers", "s_nom"),
    ):
        df = getattr(n, frame)
        if df.empty:
            continue
        # Every port: a CHP may give its electricity at bus2.
        ends = [
            c for c in df.columns if c == "bus" or c[:3] == "bus" and c[3:].isdigit()
        ]
        can = df[f"{size}_extendable"].astype(bool) & ~df.index.isin(pocket.feeders)
        if any(df.loc[can, end].astype(str).isin(buses).any() for end in ends):
            return True
    return False


def _good_case_hours(n, plan: Plan, pockets) -> float:
    """The hours behind ``pockets`` with their feeders at the good end of their assumed failure data."""
    from services.adequacy.range_certificate import network_at, ranged_units

    feeders = {f for p in pockets for f in p.feeders}
    ends = {
        k: r.good
        for k, (r, _key) in ranged_units(n).items()
        if k[0] == "links" and k[1] in feeders
    }
    if not ends:
        return plan._hours(pockets)
    good = snapshot(network_at(n, ends))
    same = {tuple(p.buses) for p in pockets}
    return good._hours([p for p in good.added if tuple(p.buses) in same])


def without_a_plan(status: str, plan: Plan) -> str:
    """The sentence a loop adds to its verdict when it ends without a plan while gas that may be cut is in it."""
    ended = status in ("unreachable", "budget_exhausted", "not_confident")
    return f" {plan.gas_note}" if ended and plan.gas_note else ""


def feeders_alone(n, plan: Plan, target_h: float, years: float) -> str | None:
    """Why no plan of this loop can reach the goal, or be shown to, where the feeders alone miss it; else None. Hours
    per horizon."""
    fixed = [p for p in plan.added if not _can_change(n, p)]
    hours = plan._hours(fixed)
    per_year = years if years > 0 else 1.0
    if not hours > target_h:
        if plan.together is None:
            return None
        same = {tuple(p.buses) for p in fixed}
        one = [p for p in plan.together.added if tuple(p.buses) in same]
        together = plan.together._hours(one)
        if not together > target_h:
            return None
        why = feeder_pairs.held(plan.doubt, hours / per_year, together / per_year)
        return (
            f"No plan can be shown to reach the goal of at most {target_h / per_year:g} h a year. "
            + why["text"]
        )
    from services.adequacy.rare_outages import quoted

    feeders = [f for p in fixed for f in p.feeders]
    buses = [b for p in fixed for b in p.buses]
    one = len(feeders) == 1
    good = _good_case_hours(n, plan, fixed)
    if good <= target_h:
        # GK A2: only the bad case misses, so nothing says that the goal can't be reached.
        return (
            f"No plan can be shown to reach the goal of at most {target_h / per_year:g} h a year until you enter the failure "
            f"rate{'' if one else 's'} and repair time{'' if one else 's'} of {quoted(feeders)}. The load at "
            f"{quoted(buses)} depends on {'this feeder' if one else 'these feeders'}, whatever is built elsewhere. With the "
            f"assumed failure data the load is without electricity {good / per_year:.3g} h a year in the good case and "
            f"{hours / per_year:.3g} h in the bad case. A second feeder can settle it too."
        )
    return (
        f"More supply can't reach the goal of at most {target_h / per_year:g} h a year. The load at {quoted(buses)} depends "
        f"on {quoted(feeders)}, and {'this feeder is' if one else 'these feeders are'} out so often that the load is "
        f"without electricity {hours / per_year:.3g} h a year, whatever is built elsewhere. Add a second feeder, or enter "
        f"{'its failure rate and repair time' if one else 'their failure rates and repair times'} if you know "
        "better ones."
    )


def judged(res: dict, plan: Plan, target_h: float) -> dict:
    """A plan's result (``enough_draws.draw_plan``) with the feeders the draws leave out. ``goal`` was decided against
    the goal less ``added_h``; its range gets those hours back. A "pass" goes through ``bounded_verdict``."""
    if not plan.rows:
        return res
    inputs, added = plan.inputs, plan.added_h
    goal = dict(res["goal"])
    goal["range_h"] = [None if x is None else x + added for x in goal["range_h"]]
    high = goal["range_h"][1]
    if goal["verdict"] == "pass":
        verdict, _note, held = cf.bounded_verdict(
            "pass",
            None,
            hi=high,
            pockets=plan.pockets,
            rows=plan.rows,
            weights=inputs.weights,
            target_h=target_h,
            years=float(inputs.nyears),
        )
        if verdict != "pass":
            names = [f for p in held["pockets"] for f in p["feeders"]]
            goal.update(
                verdict="not_confident",
                confident=False,
                held_by=sorted({*names, *held["chained"]}),
                feeder_bound=held,
                settle_draws=None,
                settle_reason="the hours behind a feeder can't be simulated",
            )
    return {**res, "lole_ci": goal["range_h"], "goal": goal}


def only_apart(goal: dict, one: dict | None, plan: Plan, apart_h: float) -> dict:
    """``goal`` of a plan that reaches it only while feeders of the same loads never fail together. ``one``: its result
    with them as a single one (None: not calculated), ``apart_h``: the hours over the horizon while they fail independently."""
    years = float(plan.inputs.nyears) or 1.0
    why = feeder_pairs.held(
        plan.doubt, apart_h / years, one and float(one["lole_hours"]) / years
    )
    return {
        **goal,
        "verdict": "not_confident",
        "confident": False,
        "settle_draws": None,
        "settle_reason": "it is not known whether these feeders can fail together",
        "feeders_together": why["text"],
    }


def only_with_gas(goal: dict, dry: dict) -> dict:
    """``goal`` of a plan that reaches it only while the gas flows, which nobody has stated. ``dry``: its result without."""
    from services.adequacy.gas_line import REACHED_IF

    return {
        **goal,
        "verdict": "not_confident",
        "confident": False,
        "settle_draws": None,
        "settle_reason": "it is not stated whether the supplier may cut the gas",
        "without_gas_h": float(dry["lole_hours"]),
        "reached_if": REACHED_IF,
    }
