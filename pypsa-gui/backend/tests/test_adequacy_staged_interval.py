# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The range of a staged certificate (``critical_feeders.compose`` and
``bound_undrawn``): the simulation's own range over the horizon, moved by what
the feeders add, not the sum of the stages' ends."""

from __future__ import annotations

import numpy as np
import pytest

from services.adequacy import critical_feeders as cf
from services.adequacy.mc import _mean_ci

HALF = 4380
STAGES = ((2030, 0, HALF), (2040, HALF, 2 * HALF))
ONES = np.ones(2 * HALF)


def _entry(hours):
    lole, ci, _ = _mean_ci(np.asarray(hours, dtype=float))
    return {"lole_hours": lole, "lole_ci": list(ci), "eue_mwh": 0.0}


def _mc(first, second, *, staged=True):
    """What the simulation reports for these hours short per draw and stage."""
    first, second = np.asarray(first, float), np.asarray(second, float)
    return {
        **_entry(first + second),
        "pocket_cut_cells_drawn": {"rare": 0},
        "by_period": {2030: _entry(first), 2040: _entry(second)} if staged else {},
    }


def _draws(seed=0, n=400, chance=0.1, hours=20.0):
    rng = np.random.default_rng(seed)
    return [hours * (rng.random(n) < chance) for _ in range(2)]


def _composed(u=0.0005, load=1.0):
    return cf.Pocket(["ward"], ["feeder"], u, load * ONES)


def _sampled(u=0.0001, load=1.0):
    p = cf.Pocket(["rare"], ["f1", "f2"], u, load * ONES)
    p.sampled = True
    return p


def _both(res, pockets, *, periods=STAGES):
    out = cf.compose(res, pockets, weights=ONES, periods=periods)
    return cf.bound_undrawn(
        out, pockets, [], weights=ONES, periods=periods, years=2.0
    )  # fmt: skip


def _width(m):
    return m["lole_ci"][1] - m["lole_ci"][0]


def _holds_its_estimate(m):
    lo, hi = m["lole_ci"]
    return lo <= m["lole_hours"] <= hi


@pytest.mark.parametrize("load", [0.1, 10.0], ids=["100 kW", "10 MW"])
def test_both_steps_give_a_staged_study_the_flat_studys_range(load):
    pockets = [_composed(load=load), _sampled(load=load)]
    mc = _mc(*_draws())
    staged = _both(mc, pockets)
    flat = _both(_mc(*_draws(), staged=False), pockets, periods=())
    moved = 0.0005 * 8760 * (1 - mc["lole_hours"] / 8760)
    lo, hi = mc["lole_ci"]
    assert staged["lole_ci"] == pytest.approx([lo + moved, hi + moved + 0.876])
    # A flat study takes the exact union of each end, 0.0005 x 1.5 h closer.
    assert staged["lole_ci"] == pytest.approx(flat["lole_ci"], abs=1e-3)
    assert staged["lole_ci"][0] <= flat["lole_ci"][0]
    assert staged["lole_ci"][1] >= flat["lole_ci"][1]
    assert staged["lole_hours"] == pytest.approx(flat["lole_hours"], abs=1e-3)


def test_the_stages_keep_their_own_ranges_and_sum_to_the_estimate():
    pocket = _composed()
    out = cf.compose(_mc(*_draws()), [pocket], weights=ONES, periods=STAGES)
    stages = list(out["by_period"].values())
    assert sum(s["lole_hours"] for s in stages) == pytest.approx(out["lole_hours"])
    for hours, stage in zip(_draws(), stages):
        alone = cf.compose(
            {**_entry(hours), "by_period": {}},
            [cf.Pocket(["ward"], ["feeder"], 0.0005, np.ones(HALF))],
            weights=np.ones(HALF), periods=(),
        )  # fmt: skip
        assert stage["lole_ci"] == pytest.approx(alone["lole_ci"])
    assert _width(out) < sum(_width(s) for s in stages) * 0.8


def test_one_stage_and_its_total_say_the_same():
    hours = _draws()[0]
    res = {**_entry(hours), "pocket_cut_cells_drawn": {"rare": 0},
           "by_period": {2030: _entry(hours)}}  # fmt: skip
    out = _both(res, [_composed(), _sampled()], periods=((2030, 0, 2 * HALF),))
    assert out["lole_ci"] == pytest.approx(out["by_period"][2030]["lole_ci"])


@pytest.mark.parametrize("u", [0.0, 1e-9, 0.0005, 0.37, 0.999, 1.0])
@pytest.mark.parametrize(
    "draws",
    [
        _draws(),
        _draws(n=400, chance=0.002, hours=1.0),  # the lower end is 0
        [np.zeros(400), np.zeros(400)],  # no loss drawn
        [np.full(400, HALF), np.full(400, HALF)],  # short in every hour
        [np.full(400, 0.1), np.full(400, 0.2)],
    ],
    ids=["usual", "near zero", "none", "always", "no spread"],
)
def test_the_range_always_holds_its_estimate_and_ends_with_the_horizon(draws, u):
    for pockets in ([_composed(u)], [_composed(u), _sampled(u)]):
        out = _both(_mc(*draws), pockets)
        assert _holds_its_estimate(out)
        assert out["lole_ci"][1] <= max(8760.0, _mc(*draws)["lole_ci"][1])
        assert all(_holds_its_estimate(s) for s in out["by_period"].values())


def test_the_stages_ends_added_up_would_be_wider():
    out = _both(_mc(*_draws()), [_composed(), _sampled()])
    summed = [sum(s["lole_ci"][k] for s in out["by_period"].values()) for k in (0, 1)]
    lo, hi = out["lole_ci"]
    assert summed[0] < lo and hi < summed[1]
    assert hi - lo < 0.8 * (summed[1] - summed[0])


def test_an_outage_with_a_line_of_its_own_in_one_stage_is_added_for_the_other():
    """E4-37: ``with_rare_outages`` adds that stage's hours itself."""
    pocket, mc = _sampled(), _mc(*_draws())
    line = {cf.mc_pocket_name(pocket): [(frozenset({"f1", "f2"}), (True, False))]}
    out = cf.bound_undrawn(
        mc, [pocket], [], weights=ONES, periods=STAGES, years=2.0, lines=line
    )  # fmt: skip
    lo, hi = mc["lole_ci"]
    assert out["lole_ci"] == pytest.approx([lo, hi + 0.0001 * HALF])
