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
the first solve.
"""

from __future__ import annotations

import dataclasses
import hashlib
from dataclasses import dataclass, field

import numpy as np

from services.adequacy import critical_feeders as cf

__all__ = ["Plan", "feeders_alone", "judged", "snapshot"]


@dataclass(frozen=True)
class Plan:
    """What the simulation reads of one plan (``inputs``, with the pockets it draws), and its feeders."""

    inputs: object
    rows: list = field(default_factory=list)
    pockets: list = field(default_factory=list)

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
        for p in self.pockets:
            h.update(f"{p.feeders}\x1f{p.u}\x1f{p.bound}\x1e".encode())
            h.update(np.asarray(p.load, dtype=np.float64).tobytes())
        return h.hexdigest()


def snapshot(n, *, cfg=None) -> Plan:
    """The plan ``n`` holds now. Call under the PyPSAService lock."""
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
    for frame, size, ends in (
        ("generators", "p_nom", ("bus",)),
        ("storage_units", "p_nom", ("bus",)),
        ("stores", "e_nom", ("bus",)),
        ("links", "p_nom", ("bus0", "bus1")),
        ("lines", "s_nom", ("bus0", "bus1")),
        ("transformers", "s_nom", ("bus0", "bus1")),
    ):
        df = getattr(n, frame)
        if df.empty:
            continue
        can = df[f"{size}_extendable"].astype(bool) & ~df.index.isin(pocket.feeders)
        if any(df.loc[can, end].astype(str).isin(buses).any() for end in ends):
            return True
    return False


def feeders_alone(n, plan: Plan, target_h: float, years: float) -> str | None:
    """Why no plan of this loop can reach the goal, where the feeders alone miss it; else None. Hours per horizon."""
    fixed = [p for p in plan.added if not _can_change(n, p)]
    hours = plan._hours(fixed)
    if not hours > target_h:
        return None
    from services.adequacy.rare_outages import quoted

    per_year = years if years > 0 else 1.0
    feeders = [f for p in fixed for f in p.feeders]
    buses = [b for p in fixed for b in p.buses]
    one = len(feeders) == 1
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
