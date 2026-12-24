# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Several units of one plant down at once, so seldom that the draws hardly hold it (E4-56)."""

import dataclasses

import numpy as np
import pytest

from services.adequacy import mc, plant_chain
from services.adequacy.copt import CoptUnit
from services.adequacy.elcc import baseline_key
from services.adequacy.rare_outages import rare_outages, with_rare_outages

H = 600
BLOCKS = (("ALL", 0, H),)


def _plant(shares=(0.3, 0.3, 0.3, 0.1), q=0.02, mttr=20.0, **kw):
    return CoptUnit(
        name="plant",
        capacity_mw=40.0,
        q=q,
        mttr_hours=mttr,
        shares=shares,
        joint="mean",
        **kw,
    )


def _paths(u, draws, *, seed=1, step_h=None, blocks=BLOCKS):
    """The part of the plant that is up, ``(draws, H)``."""
    return (
        mc.sample_capacity([u], H, draws, seed, periods=blocks, step_h=step_h)
        / u.capacity_mw
    )


def _inputs(u, load, **kw):
    return mc.MCInputs(
        units=(u,),
        residual=np.full(H, float(load)),
        weights=np.ones(H),
        periods=BLOCKS,
        nyears=1.0,
        **kw,
    )


@pytest.mark.parametrize("step", [None, 3.0])
@pytest.mark.parametrize("level", [1, 2, 3])
def test_the_chance_and_the_share_match_plain_draws(level, step):
    u = _plant(shares=(0.25,) * 4)
    step_h = None if step is None else np.full(H, step)
    chance, share = plant_chain.reach_probability(u, level, 0, H, step_h)
    down = _paths(u, 20_000, step_h=step_h) <= 1.0 - 0.25 * level + 1e-9
    hit = down.any(axis=1)
    assert abs(hit.mean() - chance) < 3.5 * np.sqrt(chance * (1 - chance) / 20_000)
    per_draw = down.mean(axis=1)
    assert abs(per_draw.mean() - share) < 3.5 * per_draw.std() / np.sqrt(20_000)


def test_forced_draws_are_the_plain_draws_that_hold_it():
    """Same share of time at every level, and the same choice of units, as in plain draws with three units out."""
    u = _plant()
    plain = _paths(u, 60_000)
    # Three or more out: at most the largest unit is left.
    plain = plain[(plain <= 0.3 + 1e-9).any(axis=1)]
    forced = _paths(mc.with_certain_outage(u, (3,)), 6_000, seed=2)
    assert (forced <= 0.3 + 1e-9).any(axis=1).all()
    for at in np.unique(np.round(plain, 6)):
        a, b = (np.isclose(x, at, atol=1e-6).mean(axis=1) for x in (plain, forced))
        error = np.hypot(a.std() / np.sqrt(len(a)), b.std() / np.sqrt(len(b)))
        assert abs(a.mean() - b.mean()) < 4 * error, at
    first, late = ((np.argmax(x <= 0.3 + 1e-9, axis=1)) for x in (plain, forced))
    error = np.hypot(first.std() / np.sqrt(len(first)), late.std() / np.sqrt(len(late)))
    assert abs(first.mean() - late.mean()) < 4 * error


def test_forced_draws_start_down_as_often_as_they_should():
    """Given that three or more units are out at some step, how often they are at the first one."""
    u = _plant(shares=(0.25,) * 4)
    chance, _share = plant_chain.reach_probability(u, 3, 0, H, None)
    # The share of time in each state is also the chance to start in it.
    at_start, _share = plant_chain.reach_probability(u, 3, 0, 1, None)
    forced = _paths(mc.with_certain_outage(u, (3,)), 20_000, seed=3)
    want = at_start / chance
    got = (forced[:, 0] <= 0.25 + 1e-9).mean()
    assert abs(got - want) < 3.5 * np.sqrt(want * (1 - want) / 20_000)


def test_a_forced_draw_that_starts_down_goes_on_like_any_other():
    """Its outage is already there, so nothing steers the hours after it."""
    u = _plant(shares=(0.5, 0.5), q=0.1, mttr=5.0)
    blocks = (("ALL", 0, 12),)
    after = []
    for unit in (u, mc.with_certain_outage(u, (1,))):
        up = mc.sample_capacity([unit], 12, 60_000, 4, periods=blocks)
        up = up / unit.capacity_mw
        after.append(up[np.isclose(up[:, 0], 0.5)][:, 6] < 1.0)
    plain, forced = after
    p = plain.mean()
    error = np.sqrt(p * (1 - p) * (1 / len(plain) + 1 / len(forced)))
    assert abs(p - forced.mean()) < 4 * error


def test_the_chance_times_the_forced_draws_gives_the_exact_hours():
    u = _plant(shares=(0.25,) * 4, q=0.002)
    chance, share = plant_chain.reach_probability(u, 4, 0, H)
    hours = (_paths(mc.with_certain_outage(u, (4,)), 8_000) <= 1e-9).sum(axis=1)
    assert chance < 1e-3
    assert abs(chance * hours.mean() - share * H) < 4 * chance * hours.std() / np.sqrt(
        8_000
    )


def test_a_seldom_joint_outage_is_named_and_bounded():
    u = _plant(shares=(0.25,) * 4, q=0.02)
    (line,) = rare_outages(_inputs(u, 25.0), 500)
    chances = [plant_chain.reach_probability(u, j, 0, H)[0] for j in (1, 2, 3, 4)]
    first = next(j for j, p in enumerate(chances, 1) if 500 * p < 10)
    assert 1 < first <= 4
    assert line.name == f"plant, {first} or more units at once"
    assert (line.levels, line.chance) == (
        (first,),
        pytest.approx((chances[first - 1],)),
    )
    assert line.hours[0] == pytest.approx(
        plant_chain.reach_probability(u, first, 0, H)[1] * H
    )


def test_a_link_whose_single_units_hardly_fail_is_named_without_a_number():
    u = dataclasses.replace(_plant(shares=(0.25,) * 4, q=1e-7), name="link:turbine")
    (line,) = rare_outages(_inputs(u, 35.0), 500)
    chance, _share = plant_chain.reach_probability(u, 1, 0, H, None)
    assert line.name == "turbine"
    assert line.chance == pytest.approx((chance,))


def test_the_upper_end_holds_the_exact_hours_behind_a_store():
    """Few draws miss the joint outage; with a store the bound alone would be the whole period."""
    u = _plant(shares=(0.25,) * 4, q=0.004, mttr=60.0)
    store = mc.StorageSpec(
        name="store", p_nom_mw=40.0, e_nom_mwh=80.0, eff_store=1.0, eff_dispatch=1.0
    )
    inputs = _inputs(u, 9.0, storage=(store,))

    def run(hub, _areas, draws, seed=5):
        return mc.mc_adequacy(hub, draws=draws, seed=seed, max_draws=draws)

    few = run(inputs, (), 500)
    (line,) = rare_outages(inputs, 500)
    said = with_rare_outages(few, inputs, run, passes=lambda _res: False)
    many = run(inputs, (), 60_000, seed=9)
    assert said["lole_ci"][1] > many["lole_ci"][0]
    assert said["rare_outages"][0]["upper_h"] < 0.5 * line.hours[0]


def test_two_plants_that_differ_only_in_their_units_have_their_own_key():
    from services.adequacy.coupling import snapshot_hash

    whole = _inputs(_plant(shares=()), 25.0)
    kinds = [
        whole,
        *(_inputs(_plant(shares=s), 25.0) for s in ((0.5, 0.5), (0.25,) * 4)),
    ]
    kinds.append(
        _inputs(dataclasses.replace(_plant(shares=(0.5, 0.5)), joint="high"), 25.0)
    )
    how = {"draws": 500, "seed": 1, "cov_target": 0.05, "max_draws": 500, "batch": 500}
    assert len({baseline_key(x, **how) for x in kinds}) == 4
    assert len({snapshot_hash(x) for x in kinds}) == 4
