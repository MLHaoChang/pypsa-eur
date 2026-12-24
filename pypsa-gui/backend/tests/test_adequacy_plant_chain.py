# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The units of one plant (E4-56), against every state of every unit."""

import itertools
import math

import numpy as np
import pytest

from services.adequacy import plant_chain as P

#: "Fail to run" of four units at the high end (INL/EXT-21-62940, p. 387).
HIGH = {2: 1.62e-2, 3: 1.20e-2, 4: 5.99e-3}


def _shares(alphas, m):
    first = 1.0 - sum(alphas.values())
    total = first + sum(k * a for k, a in alphas.items())
    return {k: m * a / total for k, a in ({1: first} | alphas).items()}


def _every_state(m, by_size, p_fail, p_repair):
    """The stationary chance of each set of units down, from the chain over all 2^m sets."""
    joint = sum(k * r for k, r in by_size.items() if k > 1) * p_fail / m
    alone = (p_fail - joint) / (1.0 - joint)
    states = list(itertools.product((0, 1), repeat=m))  # 1: down
    step = np.zeros((2**m, 2**m))
    hits = [((), 1.0 - sum(r * p_fail for k, r in by_size.items() if k > 1))]
    for k, r in by_size.items():
        if k > 1:
            sets = list(itertools.combinations(range(m), k))
            hits += [(s, r * p_fail / len(sets)) for s in sets]
    for a, old in enumerate(states):
        for hit, chance in hits:
            for b, new in enumerate(states):
                p = chance
                for i in range(m):
                    if old[i]:
                        p *= 1.0 - p_repair if new[i] else p_repair
                    elif i in hit:
                        p *= new[i]
                    else:
                        p *= alone if new[i] else 1.0 - alone
                step[a, b] += p
    pi = np.full(2**m, 2.0**-m)
    for _ in range(20_000):
        pi = pi @ step
    return dict(zip(states, pi, strict=True))


def _probs(q, mttr):
    return q / (1.0 - q) / mttr, 1.0 / mttr


@pytest.mark.parametrize("by_size", [{1: 4.0}, _shares(HIGH, 4)])
def test_four_units_equal_every_state_counted(by_size):
    p_fail, p_repair = _probs(0.1, 50.0)
    law = P.plant_law(4, by_size, p_fail, p_repair)
    every = _every_state(4, by_size, p_fail, p_repair)
    counted = [sum(p for s, p in every.items() if sum(s) == j) for j in range(5)]
    assert law.stationary == pytest.approx(counted, abs=1e-12)
    # Each unit alone keeps its own time out of service.
    assert law.stationary @ np.arange(5) / 4 == pytest.approx(0.1, rel=1e-12)


def test_an_odd_sized_unit_equals_every_state_counted():
    sizes = (10.0, 10.0, 10.0, 6.67)
    by_size = _shares(HIGH, 4)
    law = P.plant_law(4, by_size, *_probs(0.1, 50.0))
    want: dict[float, float] = {}
    for s, p in _every_state(4, by_size, *_probs(0.1, 50.0)).items():
        up = round(sum(x for x, down in zip(sizes, s, strict=True) if not down), 9)
        want[up] = want.get(up, 0.0) + p
    got = {round(up, 9): p for up, p in P.levels(sizes, law.stationary)}
    assert got == pytest.approx(want, abs=1e-12)


def test_the_hours_of_four_units_by_hand():
    law = P.plant_law(4, {1: 4.0}, *_probs(0.1, 50.0))
    pi = law.stationary
    assert 8760 * (1.0 - pi[0]) == pytest.approx(
        3012.6, abs=0.05
    )  # all four are needed
    assert 8760 * (1.0 - pi[0] - pi[1]) == pytest.approx(
        458.1, abs=0.05
    )  # one is spare


def test_joint_failures_use_up_the_spare_unit():
    by_size = _shares(HIGH, 4)
    joint = P.plant_law(4, by_size, *_probs(0.1, 50.0)).stationary
    every = _every_state(4, by_size, *_probs(0.1, 50.0))
    short = sum(p for s, p in every.items() if sum(s) > 1)
    assert (
        8760 * sum(joint[2:])
        == pytest.approx(8760 * short)
        == pytest.approx(494.06, abs=0.01)
    )
    assert (
        joint[4] > 9 * 0.1**4
    )  # all four at once: more than nine times as often as by chance


def test_one_unit_is_the_two_state_chain():
    law = P.plant_law(1, {1: 1.0}, *_probs(0.1, 50.0))
    assert law.stationary == pytest.approx([0.9, 0.1], rel=1e-12)
    assert P.levels((1.0,), law.stationary) == [
        (0.0, pytest.approx(0.1)),
        (1.0, pytest.approx(0.9)),
    ]


def test_a_large_plant_sums_to_one():
    law = P.plant_law(200, {1: 200.0}, *_probs(0.05, 50.0))
    assert law.stationary.sum() == pytest.approx(1.0, abs=1e-12)
    assert law.stationary[10] == pytest.approx(
        math.comb(200, 10) * 0.05**10 * 0.95**190, rel=1e-6
    )


@pytest.mark.parametrize(
    "by_size, says",
    [
        ({1: 3.0}, "times its own failure rate"),
        ({5: 0.8}, "more than the plant's 4 units"),
    ],
)
def test_shares_that_do_not_fit_the_plant_are_refused(by_size, says):
    with pytest.raises(ValueError, match=says):
        P.plant_law(4, by_size, 0.001, 0.02)


def test_joint_failures_of_more_than_one_a_step_are_refused():
    with pytest.raises(ValueError, match="more than one a step"):
        P.plant_law(2, {1: 0.0, 2: 1.0}, 1.0, 0.5)


@pytest.mark.parametrize(
    "built, parts",
    [
        (1.0, (0.25,) * 4),
        (0.5, (0.5, 0.5)),
        (0.4, (0.625, 0.375)),
        (0.25, ()),
        (0.0, ()),
    ],
)
def test_the_units_that_stand_when_part_of_a_plant_is_built(built, parts):
    assert P.built_shares((0.25,) * 4, built) == pytest.approx(parts)


def test_the_largest_plants_take_no_noticeable_time(monkeypatch):
    """Security, #3377: one plant of 1,000 units took 36 s, as each chance of "k of n units" was worked out again in
    every inner step. Now once for each n, for the failures and for the repairs."""
    from services.adequacy.unit_sizes import MAX_UNITS

    calls = []
    once = P._binomial
    monkeypatch.setattr(
        P, "_binomial", lambda n, p: calls.append(n) or once(n, p)
    )
    law = P._law_of(0.05, 47.0, "mean", MAX_UNITS, None)
    down = law.stationary
    assert len(calls) == 2 * (MAX_UNITS + 1)
    # Whatever fails together, each unit is out for its own share of the time.
    assert float(down @ range(MAX_UNITS + 1)) / MAX_UNITS == pytest.approx(0.05)


def test_the_chance_of_k_of_n_units_is_the_exact_one():
    from fractions import Fraction

    p = Fraction(3, 1000)
    got = P._binomial(1000, float(p))
    exact = [
        float(math.comb(1000, k) * p**k * (1 - p) ** (1000 - k)) for k in range(40)
    ]
    assert got[:40] == pytest.approx(exact, rel=1e-10) and got.sum() == pytest.approx(1)
    assert P._binomial(3, 0.0).tolist() == [1.0, 0.0, 0.0, 0.0]
    assert P._binomial(3, 1.0).tolist() == [0.0, 0.0, 0.0, 1.0]
