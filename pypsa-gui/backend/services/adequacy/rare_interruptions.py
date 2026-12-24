# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Interruptions by outages too rare for the simulated years (integrated design, issue
04, part 3).

``rare_outages`` finds the units, events and feeders a simulation draws in fewer than
``rare_outages.MIN_DRAWN`` of its draws. Each one adds a line of its own to the upper
end of the count, never to the count: the chance of such an outage in the simulated
hours times the upper end of a simulation that holds one in every draw. A line that is
not simulated takes the most one outage can give (``unseen_outage``).

Every line has a simulation of its own. Unlike the hours, the count of a simulation
with all of them out at once is no bound: outages that overlap interrupt less often.
"""

from __future__ import annotations

from services.adequacy import run_up
from services.adequacy.outage_range import weighted_range
from services.adequacy.rare_outages import (
    MAX_EXTRA_RUNS,
    _stores,
    _with_certain,
    rare_outages,
    touch_probability,
)

__all__ = ["rare_lines"]


def _chances(chain, inputs, before: int, alone: float) -> list[float]:
    """Per period, the chance of an outage of ``chain`` in the hours a count simulates
    for it: ``mc._certain_outage_chain`` puts one somewhere in those."""
    longer = run_up.extend(inputs, before, alone=alone)
    return [
        touch_probability(
            chain.q,
            chain.mttr_hours,
            end - start,
            None if longer.step_h is None else longer.step_h[start:end],
        )
        for _label, start, end in longer.periods
    ]


def rare_lines(inputs, areas, draws: int, one, simulate) -> list[dict]:
    """``[{"name", "kind", "simulated", "most": {period: {subject: interruptions}}}]``
    in the period's weights, the largest first. ``one``: per period and subject the most
    one outage can give (``unseen_outage``). ``simulate(inputs, areas)`` returns the
    ``outage_frequency.Count`` of a run, or None where it was stopped."""
    lines = rare_outages(inputs, draws, areas=areas)
    lines.sort(key=lambda x: -max(x.chance))
    out = []
    for i, line in enumerate(lines):
        count = None
        if i < MAX_EXTRA_RUNS:
            hub, sides = _with_certain(inputs, areas, line.place)
            count = simulate(hub, sides)
        if count is not None:
            plan = run_up.plan_of(hub, sides) if _stores(inputs, areas) else None
            before = max(0 if plan is None else plan.repeats, 1)
            alone = run_up.before_alone(inputs, stores=bool(_stores(inputs, areas)))
            chances = _chances(line.chain, inputs, before, alone)
        most = {}
        for k, (label, _a, _b) in enumerate(inputs.periods):
            if count is None:
                most[label] = {s: line.chance[k] * x for s, x in one[label].items()}
                continue
            most[label] = {
                # No chance in a period that holds enough of these outages already.
                s: min(
                    line.chance[k] * max(one[label][s], float(x.max())),
                    chances[k] * weighted_range(x, one[label][s])[1],
                )
                for s, x in count.draws(label, "events").items()
            }
        out.append(
            {
                "name": line.name.removeprefix("link:"),
                "kind": line.kind,
                "simulated": count is not None,
                "most": most,
            }
        )
    return out
