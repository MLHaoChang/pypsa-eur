# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A verdict on a plant of several units holds for both ends of how often they fail together (E4-56)."""

import dataclasses
import threading

import numpy as np
import pypsa
import pytest

from services.adequacy import joint_ends, mc, range_certificate, range_text
from services.adequacy.copt import CoptUnit
from services.adequacy.link_supply import assemble_fleet, loop_scope, sampled_fleet

H = 8760


def _inputs(load, n=4, **kw):
    u = CoptUnit(
        name="plant",
        capacity_mw=10.0 * n,
        q=0.1,
        mttr_hours=50.0,
        shares=(1 / n,) * n,
        joint="mean",
        **kw,
    )
    return mc.MCInputs(
        units=(u,),
        residual=np.full(H, float(load)),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        nyears=1.0,
    )


@pytest.mark.parametrize("load, bad", [(30.0, "high"), (40.0, "low")])
def test_the_bad_end_is_the_one_with_more_hours_short(load, bad):
    """With a spare unit joint failures cost hours; where all four are needed they bunch the outages."""
    inputs = _inputs(load)
    ends = joint_ends.plant_ends(inputs)["plant"]
    assert (ends.bad, ends.units) == (bad, 4)
    assert {ends.good, ends.bad} == {"low", "high"}
    good, mean, worst = (
        joint_ends._hours_short(
            inputs, joint_ends.fleet_with(inputs, {("plants", "plant"): e}).units
        )
        for e in (ends.good, "mean", ends.bad)
    )
    assert good < mean < worst


def _check(goal, inputs, stop=None):
    ranged = joint_ends.ranged_plants([inputs])

    def at(ends):
        return mc.mc_adequacy(
            joint_ends.fleet_with(inputs, ends), draws=2000, seed=1, max_draws=2000
        )

    def goal_of(m):
        lo, hi = m["lole_ci"]
        verdict = "pass" if hi <= goal else "miss" if lo > goal else "not_confident"
        return {"verdict": verdict, "confident": verdict != "not_confident"}

    bad = {k: r.bad for k, (r, _key) in ranged.items()}
    return range_certificate.check(
        at(bad),
        at,
        ranged,
        alike={k: k for k in ranged},
        goal_of=goal_of,
        inputs=inputs,
        stop_event=threading.Event(),
    )


def test_reached_has_to_survive_the_bad_end():
    inputs = _inputs(30.0)
    ends = joint_ends.plant_ends(inputs)["plant"]
    low, high = (
        joint_ends._hours_short(
            inputs, joint_ends.fleet_with(inputs, {("plants", "plant"): e}).units
        )
        for e in (ends.good, ends.bad)
    )
    _m, goal, said = _check((low + high) / 2, inputs)
    assert goal["verdict"] == "not_confident"
    assert said["text"] == (
        "Not decided. It depends on how often several units of “plant” fail at the same time: in the good case the goal "
        "is reached, in the bad case it is missed. Plan spare supply on the site to settle it."
    )
    assert said["units"] == []
    metrics, goal, said = _check(high * 1.2, inputs)
    assert goal["verdict"] == "pass"
    assert said["text"] == (
        "Reached even in the bad case. This rests on an assumption on how often several units of “plant” fail at the "
        "same time."
    )
    assert metrics["lole_ci"][0] < low + 20 and metrics["lole_ci"][1] > high - 20
    assert any(
        "emergency diesel engines" in x and "independently" in x for x in said["notes"]
    )
    assert _check(low * 0.8, inputs)[1]["verdict"] == "miss"


def test_more_units_than_the_survey_knows_are_said():
    big = [{"name": "plant", "units": 12, "good": "low", "bad": "high"}]
    assert "The survey ends at 8 units" in range_text.plant_note(big)
    assert "The survey ends" not in range_text.plant_note([{**big[0], "units": 8}])


def _net(load):
    n = pypsa.Network()
    n.set_snapshots(range(24))
    n.add("Bus", "site", carrier="AC")
    n.add("Load", "load", bus="site", p_set=load)
    n.add(
        "Generator", "plant", bus="site", carrier="gas", p_nom=40.0, p_nom_mod=10.0, outage_rate_value=0.1,
        outage_rate_basis="FOR", mttr_hours=50.0,
    )  # fmt: skip
    return n


def test_a_loop_sizes_on_the_bad_end_and_says_so():
    n = _net(30.0)
    assert [u.joint for u in assemble_fleet(n, loop_scope(n)).units] == ["mean"]
    fleet = sampled_fleet(n)
    assert [u.joint for u in fleet.units] == ["high"]
    assert range_text.sizing_note(n, fleet) == (
        " For how often several units of “plant” fail at the same time, the bad case is used throughout."
    )


def test_the_study_changes_both_sides_of_its_grid_link():
    @dataclasses.dataclass(frozen=True)
    class Area:
        grid: object

    @dataclasses.dataclass(frozen=True)
    class Zonal:
        hub: object
        areas: tuple

    @dataclasses.dataclass
    class Frozen:
        mc_inputs: object
        zonal_inputs: object

    side = _inputs(30.0)
    frozen = joint_ends.frozen_with(
        Frozen(side, Zonal(side, (Area(side), Area(None)))),
        {("plants", "plant"): "high"},
    )
    found = [
        frozen.mc_inputs,
        frozen.zonal_inputs.hub,
        frozen.zonal_inputs.areas[0].grid,
    ]
    assert [x.units[0].joint for x in found] == ["high"] * 3
    assert frozen.zonal_inputs.areas[1].grid is None
