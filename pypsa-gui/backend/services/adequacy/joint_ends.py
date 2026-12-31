# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
How often several units of one plant fail at the same time, as an assumption with a good and a bad case (E4-56).

The survey behind ``joint_unit_failures`` gives a mean and the two ends of a 90 % range. A fleet is built with the
mean. A verdict has to hold at both ends (``range_certificate``), and the loops that size a plan use the bad one.

Which end is the bad one depends on the plant: with a spare unit, more joint failures cost hours; where every unit is
needed, they bunch the outages and leave fewer hours short. The outage table says which (``plant_ends``). A verdict
does not lean on that alone: it takes both ends.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace

import numpy as np

#: The component name of a plant's joint failures among the units on a range.
PLANTS = "plants"
#: The largest plant the survey has figures for.
SURVEYED = 8


@dataclass(frozen=True)
class JointEnds:
    """The good and the bad case, "low" or "high" (``CoptUnit.joint``); ``units`` in the plant."""

    good: str
    bad: str
    units: int


def _hours_short(inputs, units) -> float:
    """The hours short by the outage table, stores left out: only to tell two ends apart."""
    from services.adequacy.mc_zonal import _grid_surface

    chance, _mwh = _grid_surface(
        units, np.asarray(inputs.residual, dtype=float), inputs.periods
    )
    return float(chance @ np.asarray(inputs.weights, dtype=float))


def plant_ends(inputs) -> dict[str, JointEnds]:
    """``{unit name: its two ends}`` for the plants of several units in ``inputs``."""
    out = {}
    for i, u in enumerate(inputs.units):
        if not u.joint:
            continue
        low, high = (
            _hours_short(
                inputs,
                [
                    replace(x, joint=end) if j == i else x
                    for j, x in enumerate(inputs.units)
                ],
            )
            for end in ("low", "high")
        )
        out[u.name] = JointEnds(
            *(("low", "high") if high >= low else ("high", "low")), len(u.shares)
        )
    return out


def ranged_plants(sides: Iterable) -> dict[tuple[str, str], tuple[JointEnds, str]]:
    """The plants of the fleets ``sides`` as ``range_certificate.ranged_units`` gives the units on a range."""
    return {
        (PLANTS, name): (ends, "joint")
        for side in sides
        for name, ends in plant_ends(side).items()
    }


def fleet_with(inputs, ends: dict[tuple[str, str], str]):
    """``inputs`` with the plants of ``ends`` at those ends; other keys are left alone."""
    from services.adequacy.starts import unmeasured

    if inputs is None:
        return None
    return replace(
        unmeasured(inputs),
        units=tuple(
            replace(u, joint=ends.get((PLANTS, u.name), u.joint)) for u in inputs.units
        ),
    )


def frozen_with(frozen, ends: dict[tuple[str, str], str]):
    """The same for the study's frozen plan, both sides of its grid Link included."""
    zonal = frozen.zonal_inputs
    if zonal is not None:
        zonal = replace(
            zonal,
            hub=fleet_with(zonal.hub, ends),
            areas=tuple(replace(a, grid=fleet_with(a.grid, ends)) for a in zonal.areas),
        )
    return replace(
        frozen, mc_inputs=fleet_with(frozen.mc_inputs, ends), zonal_inputs=zonal
    )


def sides(frozen) -> list:
    """Both sides of the site ``frozen`` (``eh_stages.FixedPlanSnapshot``)."""
    areas = getattr(frozen.zonal_inputs, "areas", None) or ()
    return [x for x in (frozen.mc_inputs, *(a.grid for a in areas)) if x is not None]


def at_bad_ends(frozen):
    """The site a loop sizes a plan on. It needs no network and can take a while for large plants, so call it without
    the network's lock."""
    bad = {key: ends.bad for key, (ends, _k) in ranged_plants(sides(frozen)).items()}
    return frozen_with(frozen, bad)


def worse_end(frozen, run):
    """``(the site, run(it))`` for a site ``at_bad_ends``. The outage table that chose those ends knows no stores, and
    a store can turn the order round, so with one the plants are also run at their other ends. The worse verdict of the
    two counts, and with the same one the case with more hours short: both must reach the goal, and the draws behind
    each are as many as it takes (E4-27)."""
    first, fleets = run(frozen), sides(frozen)
    plants = [u for x in fleets for u in x.units if u.joint]
    if not plants or not any(x.storage for x in fleets):
        return frozen, first
    other = {"low": "high", "high": "low"}
    turned = frozen_with(
        frozen, {(PLANTS, u.name): other.get(u.joint, u.joint) for u in plants}
    )
    second = run(turned)

    def how_bad(res):
        verdict = (res.get("goal") or {}).get("verdict")
        return ("pass", "not_confident", "miss").index(verdict or "pass"), float(
            res["lole_hours"]
        )

    if how_bad(second) > how_bad(first):
        return turned, second
    return frozen, first
