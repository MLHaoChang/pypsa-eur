# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-02 and E4-03: the Monte Carlo against hand sums, enumeration and the LP.

E4-02: capacity that exactly covers the load is not short. E4-03: batteries
and repairs run on the time index's steps, not on one hour per step.
"""

import dataclasses
import itertools
import time
import types

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import mc as M
from services.adequacy import mc_zonal as Z
from services.adequacy.copt import CoptUnit
from services.adequacy.elcc import baseline_key
from services.adequacy.occurrence import MissingRepairTimeError
from services.adequacy.link_supply import sampled_fleet

STEPS = [("15min", 0.25), ("h", 1.0), ("3h", 3.0)]


# ── E4-03: a battery through 12 h without sun ──────────────────────────────


def _night(freq, step, energy_mwh=40.0, tiny=True):
    """10 MW load, sun except hours 12 to 24, a full 10 MW battery."""
    n = pypsa.Network()
    k = int(48 / step)
    n.set_snapshots(pd.date_range("2030-01-01", periods=k, freq=freq))
    n.snapshot_weightings.loc[:, :] = step
    hour = np.arange(k) * step
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=10.0)
    sun = pd.Series(np.where((hour >= 12) & (hour < 24), 0.0, 1.0), index=n.snapshots)
    n.add("Generator", "sun", bus="b", p_nom=20.0, carrier="solar", p_max_pu=sun)
    # The study needs one sampled unit; it never fails and gives nothing.
    if tiny:
        n.add(
            "Generator", "tiny", bus="b", p_nom=1e-9, carrier="x",
            outage_rate_value=0.0, outage_rate_basis="FOR", mttr_hours=10.0,
        )  # fmt: skip
    n.add(
        "StorageUnit", "bat", bus="b", p_nom=10.0, max_hours=energy_mwh / 10.0,
        carrier="x", state_of_charge_initial=energy_mwh,
    )  # fmt: skip
    return n


@pytest.mark.parametrize(
    "freq, step, energy, lole, eue",
    [
        # 40 MWh carry 10 MW for 4 h: 8 h and 80 MWh are lost. The battery
        # runs empty inside the second 3 h step, 1 h in.
        ("15min", 0.25, 40.0, 8.0, 80.0),
        ("h", 1.0, 40.0, 8.0, 80.0),
        ("3h", 3.0, 40.0, 8.0, 80.0),
        # F4: 30 MWh end on a step's edge at every step length.
        ("15min", 0.25, 30.0, 9.0, 90.0),
        ("h", 1.0, 30.0, 9.0, 90.0),
        ("3h", 3.0, 30.0, 9.0, 90.0),
        # 45 MWh last 4.5 h; the whole-hour axis counts the split hour whole.
        ("15min", 0.25, 45.0, 7.5, 75.0),
        ("h", 1.0, 45.0, 8.0, 75.0),
        ("3h", 3.0, 45.0, 7.5, 75.0),
    ],
)
def test_a_battery_holds_the_same_energy_at_every_step(freq, step, energy, lole, eue):
    inp = sampled_fleet(_night(freq, step, energy))
    res = M.mc_adequacy(inp, draws=4, max_draws=4, seed=1)
    assert res["lole_hours"] == pytest.approx(lole, abs=1e-9)
    assert res["eue_mwh"] == pytest.approx(eue, abs=1e-6)


@pytest.mark.parametrize("freq, step", STEPS)
def test_without_outages_the_eue_is_the_lps_unserved_energy(freq, step):
    # F3. The battery starts full and need not end full, in both.
    n = _night(freq, step)
    res = M.mc_adequacy(sampled_fleet(n), draws=4, max_draws=4, seed=1)
    n.add("Generator", "voll", bus="b", p_nom=100.0, marginal_cost=1000.0)
    status, _ = n.optimize(solver_name="highs", log_to_console=False)
    assert status == "ok"
    unserved = (n.generators_t.p["voll"] * n.snapshot_weightings.generators).sum()
    assert unserved == pytest.approx(80.0, abs=1e-4)
    assert res["eue_mwh"] == pytest.approx(unserved, abs=1e-4)


@pytest.mark.parametrize("freq, step", STEPS)
def test_a_battery_charges_step_times_power(freq, step):
    # 12 h of 5 MW surplus into an empty 10 MW / 100 MWh store at 80 %, then
    # 12 h of 10 MW need at 50 %: 60 x 0.8 x 0.5 = 24 MWh served of 120.
    k = int(24 / step)
    half = k // 2
    inp = M.MCInputs(
        units=(CoptUnit("u", 5.0, 0.0, mttr_hours=5.0),),
        residual=np.r_[np.zeros(half), np.full(k - half, 15.0)],
        weights=np.full(k, step),
        periods=(("ALL", 0, k),),
        storage=(M.StorageSpec("s", 10.0, 100.0, 0.8, 0.5),),
        nyears=1.0,
        step_h=None if step == 1.0 else np.full(k, step),
    )
    _, eue = M.simulate(inp, draws=2, seed=0, initial_soc_frac=0.0)
    assert eue == pytest.approx([96.0, 96.0], abs=1e-9)


def test_steps_of_different_lengths_use_their_own():
    # 40 MWh against 10 MW over steps of 1, 3 and 2 h (6 h): 20 MWh missing,
    # all of it in the last step.
    assert _lost([1.0, 3.0, 2.0], 10.0, [(10.0, 40.0)]) == (2.0, 20.0)
    # On such an axis a 1 h step counts by time too: 5 MWh carry half of it.
    assert _lost([1.0, 3.0], 10.0, [(10.0, 5.0)]) == (3.5, 35.0)


def _lost(step, load, stores, eff=1.0, weights=None):
    """``(hours, MWh)`` lost over steps of ``step`` hours at ``load`` MW."""
    step = np.asarray(step, dtype=float)
    inp = M.MCInputs(
        units=(CoptUnit("u", 1.0, 0.0, mttr_hours=5.0),),
        residual=np.full(step.size, load + 1.0),
        weights=step if weights is None else np.asarray(weights, dtype=float),
        periods=(("ALL", 0, step.size),),
        storage=tuple(
            M.StorageSpec(f"s{i}", p, e, eff, eff) for i, (p, e) in enumerate(stores)
        ),
        nyears=1.0,
        step_h=None if np.all(step == 1.0) else step,
    )
    # One pass over these steps from full stores, whatever they stand for.
    lole, eue = M._run_blocks(inp, draws=1, seed=0)["ALL"]
    return pytest.approx(lole[0], abs=1e-9), pytest.approx(eue[0], abs=1e-9)


def _by_the_minute(hours, load, stores, eff=1.0):
    return _lost(np.full(hours * 60, 1 / 60), load, stores, eff)


@pytest.mark.parametrize(
    "load, stores, hours, energy",
    [
        # The small store is empty after 1 h; the other then lacks 4 MW.
        (12.0, [(8.0, 60.0), (4.0, 4.0)], 2.0, 8.0),
        # Both last the step but lack 2 MW all along: the whole step counts.
        (14.0, [(8.0, 60.0), (4.0, 12.0)], 3.0, 6.0),
        # One empties while the other still carries the load alone.
        (8.0, [(8.0, 60.0), (4.0, 4.0)], 0.0, 0.0),
        # Both run empty, 1 h and 2 h in; short from the first one on.
        (12.0, [(8.0, 16.0), (4.0, 4.0)], 2.0, 16.0),
        # Both empty at different times, and only the second one matters.
        (4.0, [(4.0, 6.0), (4.0, 4.0)], 0.5, 2.0),
    ],
)
def test_two_stores_count_from_when_their_power_falls_short(
    load, stores, hours, energy
):
    assert _lost([3.0], load, stores) == (hours, energy)
    lole, eue = _by_the_minute(3, load, stores)
    assert (hours, energy) == (
        pytest.approx(lole.expected, abs=2 / 60),
        pytest.approx(eue.expected, abs=1e-6),
    )


def _short_parts(inp, k):
    """``inp`` (3 h steps) as ``k`` parts per step on the whole-hour path: the
    order of the stores set anew in each part, energies counted in parts."""
    n = len(inp.residual) * k
    return dataclasses.replace(
        inp,
        residual=np.repeat(inp.residual, k),
        weights=np.full(n, 3 / k),
        periods=(("ALL", 0, n),),
        step_h=None,
        storage=tuple(
            dataclasses.replace(s, e_nom_mwh=s.e_nom_mwh * k / 3) for s in inp.storage
        ),
        pockets=tuple(
            dataclasses.replace(p, load=np.repeat(p.load, k)) for p in inp.pockets
        ),
    )


def _random_stores(rng, tag, count):
    one = [
        M.StorageSpec(f"{tag}{i}", p, p * rng.uniform(0.5, 6), *rng.uniform(0.8, 1, 2))
        for i, p in enumerate(rng.uniform(5, 40, count))
    ]
    if rng.random() < 0.3:  # equal batteries stay level with each other
        one = [dataclasses.replace(one[0], name=s.name) for s in one]
    return tuple(one)


def _random_inputs(rng, tag, count, low, high, steps=6):
    return M.MCInputs(
        units=(CoptUnit("u", 100.0, 0.0, mttr_hours=5.0),),
        residual=rng.uniform(low, high, steps) + 100.0,
        weights=np.full(steps, 3.0),
        periods=(("ALL", 0, steps),),
        storage=_random_stores(rng, tag, count),
        nyears=1.0,
        step_h=np.full(steps, 3.0),
    )


def _random_case(kind, seed, steps=6):
    """``run(k)``: ``(hours, MWh)`` of one random case, ``k`` None for the 3 h
    steps, else in ``k`` parts per step (``_short_parts``)."""
    rng = np.random.default_rng(seed)
    count = 2 if kind == "two stores" else 3
    inp = _random_inputs(rng, "s", count, -40.0, 95.0, steps)
    if kind == "pocket":  # always cut off, with two of the three batteries
        load = np.full(steps, rng.uniform(5, 30))
        pocket = M.PocketSpec("P", (("f", 1 - 1e-9, 1e12),), load, stores=("s0", "s1"))
        inp = dataclasses.replace(inp, residual=inp.residual + load, pockets=(pocket,))
    link = rng.uniform(10, 50)
    grid = _random_inputs(rng, "g", 2, -60.0, 40.0, steps)

    def run(k=None):
        parts = (lambda x: x) if k is None else (lambda x: _short_parts(x, k))
        if kind != "two areas":
            lole, eue = M.simulate(parts(inp), draws=1, seed=0)
            return lole[0], eue[0]
        hub = parts(inp)
        hub = dataclasses.replace(
            hub,
            units=(*hub.units, CoptUnit("link:i", link, 0.0, mttr_hours=5.0)),
            residual=hub.residual + link,
        )
        n = len(hub.residual)
        area = Z.GridArea(
            import_idx=(1,), firm_import_mw=np.zeros(n),
            delivery_ratio=np.full(n, 0.9), grid=parts(grid),
        )  # fmt: skip
        z = Z.ZonalInputs(hub=hub, areas=(area,))
        lole, eue = Z.simulate_zonal_blocks(z, draws=1, seed=0)["ALL"]
        return lole[0], eue[0]

    return run


@pytest.mark.parametrize("kind", ["two stores", "three stores", "pocket", "two areas"])
def test_a_step_is_the_limit_of_ever_shorter_parts(kind):
    # 30 random cases per kind. The parts' own error shrinks with them.
    runs = [_random_case(kind, seed, steps=4) for seed in range(30)]
    exact = np.array([run() for run in runs])
    apart = {
        seconds: np.abs(exact - [run(3 * 3600 // seconds) for run in runs]).max(axis=0)
        for seconds in (60, 10)
    }
    assert (exact[:, 1] > 0.0).sum() >= 20
    assert apart[10][0] < 0.01  # hours
    assert apart[10][1] < 0.05  # MWh
    assert (apart[10] < apart[60] / 3 + 1e-6).all()


def _both_ways(monkeypatch, run):
    """``run()`` with every pair of stores compared, and with neighbours only."""
    monkeypatch.setattr(M, "FEW_STORES", 10**9)
    pairs = run()
    monkeypatch.setattr(M, "FEW_STORES", 1)
    return pairs, run()


@pytest.mark.parametrize("kind", ["two stores", "three stores", "pocket", "two areas"])
def test_neighbours_alone_give_the_answer_of_every_pair(kind, monkeypatch):
    for seed in range(30):
        pairs, neighbours = _both_ways(monkeypatch, _random_case(kind, seed, steps=8))
        assert neighbours == pytest.approx(pairs, rel=1e-9, abs=1e-6)


def _many(rng, count, draws):
    """Stores with their energies, many of them level, empty, full, or apart by
    about the tolerance; a surplus or a deficit per draw."""
    e_nom = rng.choice([1.0, 40.0, 1e6], count) * rng.uniform(0.5, 1.0, count)
    some = rng.uniform(0.0, 1.0, (4, draws))[rng.integers(0, 4, (count, draws)),
                                             np.arange(draws)]  # fmt: skip
    soc = np.where(rng.random((count, draws)) < 0.3, some * 0.4,
                   some * e_nom[:, None])  # fmt: skip
    soc = np.where(rng.random((count, draws)) < 0.1, e_nom[:, None], soc)
    soc += rng.integers(-3, 4, (count, draws)) * 0.3e-9 * np.maximum(soc, 1.0)
    soc = np.clip(soc, 0.0, e_nom[:, None])
    p = rng.uniform(0.0, 10.0, (count, 1)) * (rng.random((count, draws)) < 0.9)
    eff = rng.uniform(0.8, 1.0, (2, count))
    need = rng.uniform(-6.0, 6.0, draws) * count
    return need, soc, p, e_nom, *eff


def test_many_stores_share_and_meet_as_every_pair_says(monkeypatch):
    rng = np.random.default_rng(4)
    for _ in range(60):
        need, soc, p, e_nom, *eff = _many(rng, int(rng.integers(9, 40)), 50)

        def run():
            rest, slope = M._fullest_first(need, soc, p, e_nom, *eff)  # noqa: B023
            return rest, slope, M._next_change(soc, slope, e_nom)  # noqa: B023

        pairs, neighbours = _both_ways(monkeypatch, run)
        for a, b in zip(pairs[:2], neighbours[:2], strict=True):
            np.testing.assert_allclose(b, a, atol=1e-7)
        # A meeting may be read early or late by the tolerance's width, no more.
        fast = np.abs(neighbours[1]).max(axis=0)
        width = 2e-9 * np.maximum(soc.max(axis=0), 1.0)
        closing = np.maximum(fast, 1e-6)
        assert (np.abs(pairs[2] - neighbours[2]) * closing <= 10 * width)[
            np.isfinite(pairs[2])
        ].all()
        assert (np.isfinite(pairs[2]) == np.isfinite(neighbours[2])).all()


def test_many_huge_stores_level_within_rounding_share():
    # Twelve stores of a million MWh, 1e-4 MWh apart: one level, 1 MW each.
    soc = 9e5 + np.arange(12.0)[:, None] * 1e-5
    rest, slope = M._fullest_first(np.array([12.0]), soc, np.full((12, 1), 10.0),
                                   np.full(12, 1e6), *np.ones((2, 12)))  # fmt: skip
    assert rest.tolist() == [0.0]
    assert slope[:, 0] == pytest.approx([-1.0] * 12)


def test_each_draw_still_in_the_step_keeps_its_own_store_power():
    # The first store stands behind a feeder that is out in draws 0 and 2, so
    # the hub cannot use it there. Draw 0 has finished the step.
    power = np.array([[0.0, 6.0, 0.0, 6.0], [4.0, 4.0, 4.0, 4.0]])
    soc, need = np.full((2, 4), 8.0), np.full(4, 10.0)
    fixed = np.full(2, 8.0), np.ones(2), np.ones(2)
    busy = np.array([1, 2, 3])
    rest, slope = M._fullest_first(need, soc, power, *fixed, busy)
    assert rest.tolist() == [10.0, 0.0, 6.0, 0.0]
    assert slope.tolist() == [[0.0, -6.0, 0.0, -6.0], [0.0, -4.0, -4.0, -4.0]]


def test_a_store_does_not_pass_a_row_of_near_ones_unseen():
    # Each is level with the next (4e-8 MWh of 100), the first and the third not.
    soc = 100.0 + np.arange(12.0)[:, None] * 4e-8
    slope = np.zeros((12, 1))
    slope[-1] = -1.0
    assert 0.0 < M._next_change(soc, slope, np.full(12, 200.0))[0] < 1e-6


def test_a_hundred_stores_on_long_steps_run_in_seconds():
    # Comparing every pair took over 4 minutes for these 80 steps.
    rng = np.random.default_rng(1)
    k = 80
    inp = M.MCInputs(
        units=tuple(CoptUnit(f"u{i}", 11.0, 0.06, mttr_hours=40.0) for i in range(10)),
        residual=85 + 25 * np.sin(np.arange(k) * np.pi / 4) + rng.normal(0, 6, k),
        weights=np.full(k, 3.0),
        periods=(("ALL", 0, k),),
        storage=tuple(
            M.StorageSpec(f"s{i}", p, p * h, 0.95, 0.9)
            for i, (p, h) in enumerate(zip(rng.uniform(0.6, 2.4, 100),
                                           rng.uniform(1, 8, 100), strict=True))
        ),
        nyears=1.0,
        step_h=np.full(k, 3.0),
    )  # fmt: skip
    start = time.process_time()
    M.simulate(inp, draws=250, seed=1)
    assert time.process_time() - start < 60.0


def test_the_order_of_the_stores_is_not_kept_from_the_steps_start():
    # 10 MW for 3 h. The 20 MWh store serves first; at 15 MWh, 0.5 h in, it is
    # level with the 4 MW one, which then helps. Kept in order it would be
    # empty after 2 h, and 1 h short of 6 MW.
    assert _lost([3.0], 10.0, [(10.0, 20.0), (4.0, 15.0)]) == (0.0, 0.0)


def test_an_endless_run_of_changes_stops_with_an_error():
    calls = []

    def flows(_busy):  # full, then empty, then full again: never the end of the step
        calls.append(1)
        assert len(calls) <= 10 * M.MAX_CHANGES, "no guard"
        slope = 1e9 if soc[0, 0] <= 0.0 else -1e9
        return np.zeros(1), np.zeros(1, dtype=bool), [np.array([[slope]])]

    soc = np.array([[1.0]])
    with pytest.raises(RuntimeError, match="within one 3 h time step"):
        M._follow_step(3.0, 1, [(soc, np.array([1.0]))], flows)


def test_level_stores_share_so_that_they_stay_level():
    level = np.array([[20.0], [20.0], [5.0]])
    args = (np.array([[10.0], [10.0], [10.0]]), np.array([20.0, 30.0, 30.0]))
    one = np.ones(3)
    # Two at 20 MWh share 6 MW; at 34 MW all three are at full power.
    rest, slope = M._fullest_first(np.array([6.0]), level, *args, one, one)
    assert (rest.tolist(), slope[:, 0].tolist()) == ([0.0], [-3.0, -3.0, 0.0])
    rest, slope = M._fullest_first(np.array([34.0]), level, *args, one, one)
    assert (rest.tolist(), slope[:, 0].tolist()) == ([4.0], [-10.0] * 3)
    # At 80 % the second loses more energy per MW, so it gives less.
    eff = np.array([1.0, 0.8, 1.0])
    rest, slope = M._fullest_first(np.array([9.0]), level, *args, one, eff)
    assert slope[:, 0] == pytest.approx([-5.0, -5.0, 0.0])
    # A surplus goes to the emptiest first; the first one is full.
    rest, slope = M._fullest_first(np.array([-14.0]), level, *args, one, one)
    assert (rest.tolist(), slope[:, 0].tolist()) == ([0.0], [0.0, 4.0, 10.0])


def test_a_store_is_empty_within_rounding_of_its_own_size():
    # 1e-5 MWh is rounding in a million MWh, and energy in 1 MWh.
    one = np.ones(1)
    for size, rest in ((1e6, 5.0), (1.0, 0.0)):
        left, _ = M._fullest_first(
            np.array([5.0]), np.array([[1e-5]]), np.array([[10.0]]),
            np.array([size]), one, one,
        )  # fmt: skip
        assert left.tolist() == [rest]


def test_the_time_without_supply_uses_the_stores_efficiency():
    # 20 MWh stored give 10 MWh at the load: 1 h of 3.
    assert _lost([3.0], 10.0, [(10.0, 20.0)], eff=0.5) == (2.0, 20.0)


def test_a_part_of_a_step_carries_that_part_of_its_weight():
    # A 3 h step that stands for 156 h, two thirds of it without supply.
    assert _lost([3.0], 10.0, [(10.0, 10.0)], weights=[156.0])[0] == 104.0


def test_whole_hours_stay_whole():
    assert _lost([1.0, 1.0], 10.0, [(10.0, 5.0)])[0] == 2.0


# ── E4-03: repairs ─────────────────────────────────────────────────────────


def _outage_hours(step, mttr, q=0.2, hours=60_000):
    k = int(hours / step)
    unit = CoptUnit("u", 10.0, q, mttr_hours=mttr)
    up = M.sample_unit_states(
        (unit,), k, 8, 3, step_h=None if step == 1.0 else np.full(k, step)
    )[0]
    down = ~up
    starts = (down[:, 1:] & up[:, :-1]).sum()
    return down.sum() * step / starts, down.mean()


@pytest.mark.parametrize("step", [0.25, 1.0, 3.0])
def test_outages_last_the_repair_time_in_hours(step):
    length, share = _outage_hours(step, mttr=12.0)
    assert length == pytest.approx(12.0, rel=0.03)
    assert share == pytest.approx(0.2, rel=0.03)


def test_a_simulation_draws_its_outages_on_the_step():
    k, step = 400, np.full(400, 3.0)
    unit = CoptUnit("u", 10.0, 0.2, mttr_hours=12.0)
    inp = M.MCInputs(
        units=(unit,), residual=np.full(k, 10.0), weights=step,
        periods=(("ALL", 0, k),), nyears=1.0, step_h=step,
    )  # fmt: skip
    up = M.sample_unit_states((unit,), k, 5, 3, step_h=step)[0]
    lole, eue = M.simulate(inp, draws=5, seed=3)
    assert lole.tolist() == ((~up).sum(axis=1) * 3.0).tolist()
    assert eue == pytest.approx(lole * 10.0)


@pytest.mark.parametrize("step", [1.0, 2.0, 3.0])
def test_a_repair_shorter_than_the_step_fails_as_often_as_entered(step):
    """E4-12, q = 0.01 and 0.487 h: one failure per 48.2 h up. Each outage lasts one step."""
    up_hours = 0.487 * 0.99 / 0.01
    length, share = _outage_hours(step, mttr=0.487, q=0.01, hours=400_000)
    assert length == pytest.approx(step, rel=0.03)
    assert share == pytest.approx(step / (step + up_hours), rel=0.03)
    assert share > 0.01


@pytest.mark.parametrize("step", [1.0, 2.0])
def test_a_block_starts_from_the_chain_s_own_share_out(step):
    unit = CoptUnit("u", 10.0, 0.2, mttr_hours=0.5)  # one failure per 2 h up
    up = M.sample_unit_states(
        (unit,), 2, 60_000, 3, step_h=None if step == 1.0 else np.full(2, step)
    )[0]
    out = step / (step + 2.0)
    assert (~up).mean(axis=0) == pytest.approx([out, out], rel=0.03)
    chances = M.first_outage_chances(
        0.2, 0.5, 2, step_h=None if step == 1.0 else np.full(2, step)
    )
    fail = step / 2.0
    assert chances == pytest.approx([out, 1 - (1 - out) * (1 - fail)])
    assert (~up).any(axis=1).mean() == pytest.approx(chances[1], rel=0.03)


@pytest.mark.parametrize(
    "q, mttr, step, repair, fail",
    [
        (0.2, 12.0, 3.0, 0.25, 0.0625),  # step/MTTR
        (0.2, 0.5, 0.25, 0.5, 0.125),  # an MTTR under 1 h is not floored
        (0.2, 1.0, 3.0, 1.0, 0.75),  # shorter than the step: 3 h / 4 h up
        (0.2, 0.5, 3.0, 1.0, 1.0),  # never above 1
        (0.2, 3.0, 3.0, 1.0, 0.25),  # a whole step keeps q
        (0.8, 6.0, 3.0, 0.25, 1.0),  # (1-q)/q keeps the failure at most 1
        (0.0, 12.0, 3.0, 0.25, 0.0),
    ],
)
def test_the_hazards_per_step(q, mttr, step, repair, fail):
    t = M.transition_probs(q, mttr, step_h=step)
    assert (t.p_repair, t.p_fail) == (pytest.approx(repair), pytest.approx(fail))
    assert t.mttr_hours == pytest.approx(step / repair)
    assert t.mttf_hours == (float("inf") if fail == 0 else pytest.approx(step / fail))


@pytest.mark.parametrize("mttr", [np.nan, np.inf, 0.0, -5.0])
def test_a_repair_time_that_is_none_is_refused_on_every_step(mttr):
    for step in (0.25, 1.0, 3.0):
        with pytest.raises(MissingRepairTimeError, match="“u”"):
            M.transition_probs(0.2, mttr, name="u", step_h=step)
        assert M.transition_probs(0.0, mttr, step_h=step).p_fail == 0.0


def test_the_mttf_refusal_does_not_depend_on_the_step():
    for step in (0.25, 1.0, 3.0):
        with pytest.raises(ValueError, match="implied MTTF"):
            M.transition_probs(0.9, 2.0, step_h=step)


def test_the_step_before_decides_the_change():
    # 400 h steps repair for certain and 1e-6 h steps never: a unit down in a
    # long step is up after it, and keeps its state through a short one.
    unit = CoptUnit("u", 1.0, 0.5, mttr_hours=100.0)
    step = np.array([1e-6, 400.0, 1e-6, 400.0])
    up = M.sample_unit_states((unit,), 4, 400, 5, step_h=step)[0]
    assert np.array_equal(up[:, 0], up[:, 1])
    assert np.array_equal(up[:, 2], ~up[:, 1])
    assert np.array_equal(up[:, 3], up[:, 2])


def test_shared_events_and_feeders_run_on_the_step():
    k = 20_000
    step = np.full(k, 3.0)
    event = types.SimpleNamespace(name="ev", q=0.2, mttr_hours=12.0, members=(0,))
    unit = CoptUnit("u", 10.0, 0.0, mttr_hours=12.0)
    up = M.sample_unit_states((unit,), k, 8, 3, common_cause=(event,), step_h=step)[0]
    cut = M._pocket_cuts(
        (M.PocketSpec("P", (("f", 0.2, 12.0),), np.ones(k)),),
        k, 8, 3, (("ALL", 0, k),), step,
    )[0].T  # fmt: skip
    for down in (~up, cut):
        starts = (down[:, 1:] & ~down[:, :-1]).sum()
        assert down.sum() * 3.0 / starts == pytest.approx(12.0, rel=0.05)


# ── E4-03: the step read from the index ────────────────────────────────────


def _clock(index, weights, blocks=None):
    return M.step_clock(index, weights, blocks or (("ALL", 0, len(index)),))


def test_an_hourly_axis_says_nothing():
    t = pd.date_range("2030-01-01", periods=5, freq="h")
    assert _clock(t, np.ones(5)) == (None, None)
    assert _clock(pd.Index(range(5)), np.ones(5)) == (None, None)
    assert _clock(t[:0], np.ones(0)) == (None, None)


def test_a_three_hour_axis():
    t = pd.date_range("2030-01-01", periods=5, freq="3h")
    step, clock = _clock(t, np.full(5, 3.0))
    assert step.tolist() == [3.0] * 5
    assert clock["step_hours"] == [3.0] and len(clock["notes"]) == 1
    assert clock["notes"] == [
        "The time steps are 3 h long. Within a step, only the time without supply "
        "counts as lost load."
    ]


def test_a_weighted_week_keeps_one_hour_and_names_the_difference():
    t = pd.date_range("2030-01-01", periods=5, freq="h")
    step, clock = _clock(t, np.full(5, 52.0))
    assert step is None
    assert clock["stores_weight_hours"] == [52.0]
    assert clock["notes"] == [
        "Batteries and repairs run in steps of 1 h here. The solve counted each "
        "step as 52 h for the batteries, so the two can differ."
    ]


def test_a_jump_between_typical_days_is_not_a_long_step():
    a = pd.date_range("2030-01-01", periods=4, freq="3h")
    b = pd.date_range("2030-07-01", periods=4, freq="3h")
    step, _ = _clock(a.append(b), np.full(8, 3.0))
    assert step.tolist() == [3.0] * 8


def test_a_segmented_axis_follows_its_stores_weights():
    t = pd.DatetimeIndex(
        ["2030-01-01 00:00", "2030-01-01 01:00", "2030-01-01 02:00",
         "2030-01-01 07:00"]
    )  # fmt: skip
    step, clock = _clock(t, np.array([1.0, 1.0, 5.0, 4.0]))
    assert step.tolist() == [1.0, 1.0, 5.0, 4.0]
    assert len(clock["notes"]) == 1 and "are up to 5 h long" in clock["notes"][0]


def test_a_long_last_segment_after_equal_gaps():
    t = pd.date_range("2030-01-01", periods=3, freq="3h")
    assert _clock(t, np.array([3.0, 3.0, 18.0]))[0].tolist() == [3.0, 3.0, 18.0]
    # A last weight of 0 gives no length: the usual step.
    assert _clock(t, np.array([3.0, 3.0, 0.0]))[0].tolist() == [3.0, 3.0, 3.0]


def test_one_snapshot_or_times_that_do_not_rise_run_as_hours():
    one = pd.date_range("2030-01-01", periods=1, freq="h")
    assert _clock(one, np.ones(1)) == (None, None)
    twice = pd.DatetimeIndex(["2030-01-01", "2030-01-01", "2030-01-02"])
    assert _clock(twice, np.ones(3)) == (None, None)


def test_a_huge_store_does_not_empty_a_small_one():
    assert _lost([3.0] * 4, 10.001, [(10.0, 40.0), (0.001, 1e12)])[0] == 8.0


def test_each_period_has_its_own_steps():
    t = pd.date_range("2030-01-01", periods=4, freq="3h")
    h = pd.date_range("2040-01-01", periods=4, freq="h")
    index = pd.MultiIndex.from_arrays([[2030] * 4 + [2040] * 4, t.append(h)])
    step, _ = _clock(index, np.ones(8), ((2030, 0, 4), (2040, 4, 8)))
    assert step.tolist() == [3.0] * 4 + [1.0] * 4


@pytest.mark.parametrize("bad", [[1.0], [1.0, 0.0], [1.0, np.nan], [1.0, -3.0]])
def test_bad_steps_are_refused(bad):
    with pytest.raises(ValueError, match="step_h must be 2 finite"):
        M.MCInputs(
            units=(), residual=np.zeros(2), weights=np.ones(2),
            periods=(("ALL", 0, 2),), nyears=1.0, step_h=np.array(bad),
        )  # fmt: skip


def test_the_result_names_the_step_only_when_it_is_not_one_hour():
    assert "clock" not in M.mc_adequacy(sampled_fleet(_night("h", 1.0)), draws=2)
    n = _night("3h", 3.0)
    n.add(
        "Generator", "quick", bus="b", p_nom=0.001, carrier="x",
        outage_rate_value=0.01, outage_rate_basis="FOR", mttr_hours=2.0,
    )  # fmt: skip
    clock = M.mc_adequacy(sampled_fleet(n), draws=2, max_draws=2)["clock"]
    assert clock["step_hours"] == [3.0]
    assert "only the time without supply" in clock["notes"][0]
    assert "quick" in clock["notes"][1] and "tiny" not in clock["notes"][1]


def test_an_hourly_result_names_a_repair_under_an_hour():
    n = _night("h", 1.0)
    n.generators.loc["tiny", ["outage_rate_value", "mttr_hours"]] = 0.05, 0.5
    clock = M.mc_adequacy(sampled_fleet(n), draws=2, max_draws=2)["clock"]
    assert clock["step_hours"] == clock["stores_weight_hours"] == [1.0]
    [note] = clock["notes"]
    assert "shorter than the 1 h step" in note


def test_the_step_note_names_every_fast_repair():
    # Events, feeders and the grid side repair on their own chains too.
    z = _zonal(3.0)
    fast = CoptUnit("grid-gen", 1.0, 0.1, mttr_hours=2.0)
    slow = CoptUnit("slow-gen", 1.0, 0.1, mttr_hours=3.0)  # not under a step
    k = len(z.hub.step_h)
    clock = {"step_hours": [3.0], "stores_weight_hours": [3.0], "notes": ["first"]}
    hub = dataclasses.replace(
        z.hub, clock=clock,
        pockets=(M.PocketSpec("P", (("feeder", 0.1, 1.0),), np.ones(k)),),
    )  # fmt: skip
    grid = dataclasses.replace(z.areas[0].grid, units=(fast, slow))
    area = dataclasses.replace(
        z.areas[0], grid=grid,
        common_mode=(Z.CommonMode(link="imp", q=0.1, mttr_hours=1.0, stream=0),),
    )  # fmt: skip
    res = Z.zonal_mc_adequacy(Z.ZonalInputs(hub, (area,)), draws=2, max_draws=2)
    first, second = res["clock"]["notes"]
    assert first == "first"
    assert second == (
        "Repairs of “grid-gen”, “common-mode event of imp” and “feeder” are "
        "shorter than the 3 h step. They fail as often as entered, and each of their "
        "outages lasts at least one step here. So their total outage time comes out "
        "too long, not too short."
    )
    event = types.SimpleNamespace(name="ev", q=0.1, mttr_hours=1.0, members=(0,))
    single = dataclasses.replace(z.hub, clock=clock, common_cause=(event,))
    assert M.clock_field(single)["clock"]["notes"][1] == (
        "The repair of “ev” is shorter than the 3 h step. It fails as often as "
        "entered, and each of its outages lasts at least one step here. So its total "
        "outage time comes out too long, not too short."
    )
    many = [
        types.SimpleNamespace(name=f"u{i}", q=0.1, mttr_hours=1.0) for i in range(7)
    ]
    note = M.clock_field(dataclasses.replace(z.hub, clock=clock), many)["clock"][
        "notes"
    ][1]
    assert "“u3”, “u4” and 2 more are" in note and "u5" not in note

    def notes(*extra):
        plain = dataclasses.replace(z.hub, clock=clock)
        return M.clock_field(plain, extra)["clock"]["notes"]

    # Five are all named, none is "more".
    assert "“u3” and “u4” are" in notes(*many[:5])[1]
    # No fast repair: the input's own clock stays, and a unit that never fails is not named.
    assert notes() == ["first"]
    assert notes(types.SimpleNamespace(name="never", q=0.0, mttr_hours=1.0)) == [
        "first"
    ]


def test_the_baseline_key_reads_the_step():
    kw = dict(draws=10, seed=0, cov_target=0.05, max_draws=10, batch=10)
    inp = sampled_fleet(_night("3h", 3.0))
    hourly = dataclasses.replace(inp, step_h=None)
    keys = {
        baseline_key(i, **kw)
        for i in (inp, hourly, dataclasses.replace(inp, step_h=inp.step_h * 2))
    }
    assert len(keys) == 3
    # Master's key for this fixed input: without a step the key is unmoved.
    fixed = M.MCInputs(
        units=(CoptUnit("u", 10.0, 0.1, mttr_hours=5.0),),
        residual=np.arange(4.0), weights=np.ones(4),
        periods=(("ALL", 0, 4),), nyears=1.0,
    )  # fmt: skip
    assert baseline_key(fixed, **kw) == MASTER_KEY


MASTER_KEY = "3083cdf728bc3c7fd616eb56c6ca0a9a9d1aecd69fedf7e9e24253a9067c0d63"


# ── E4-03 in the two-area engine and the pockets ───────────────────────────


def _zonal(step, grid_step=...):
    """A 10 MW hub fed over a perfect 10 MW link by a grid whose own unit is
    gone; its 40 MWh battery is all there is for 12 h."""
    k = int(12 / step)
    s = None if step == 1.0 else np.full(k, step)
    base = dict(weights=np.full(k, step), periods=(("ALL", 0, k),), nyears=1.0)
    hub = M.MCInputs(
        units=(CoptUnit("link:imp", 10.0, 0.0, mttr_hours=5.0),),
        residual=np.full(k, 10.0), step_h=s, **base,
    )  # fmt: skip
    grid = M.MCInputs(
        units=(CoptUnit("g", 1.0, 0.0, mttr_hours=5.0),),
        residual=np.full(k, 1.0),
        storage=(M.StorageSpec("gs", 10.0, 40.0, 1.0, 1.0),),
        step_h=s if grid_step is ... else grid_step, **base,
    )  # fmt: skip
    area = Z.GridArea(
        import_idx=(0,), firm_import_mw=np.zeros(k),
        delivery_ratio=np.ones(k), grid=grid,
    )  # fmt: skip
    return Z.ZonalInputs(hub=hub, areas=(area,))


@pytest.mark.parametrize("step", [0.25, 1.0, 3.0])
def test_a_grid_battery_holds_the_same_energy_at_every_step(step):
    trace: dict = {}
    out = Z.simulate_zonal_blocks(_zonal(step), draws=2, seed=0, trace=trace)
    got_lole, got_eue = out["ALL"]
    assert got_lole == pytest.approx([8.0, 8.0])
    assert got_eue == pytest.approx([80.0, 80.0])
    assert trace["areas"][0]["support_mwh"] == pytest.approx(80.0)  # 2 draws x 40


@pytest.mark.parametrize(
    "hub_mw, hub_mwh, link, ratio, hours, energy",
    [
        # Hub and grid battery side by side: 15 + 40 MWh of the 120 needed.
        (10.0, 15.0, 10.0, 1.0, 6.5, 65.0),
        # A 4 MW Link: with the hub's 6 MW, 10 MW until its 12 MWh are gone,
        # 2 h in; the Link's 4 MW go on until 40 MWh are used at 10 h.
        (6.0, 12.0, 4.0, 1.0, 10.0, 68.0),
        # The Link delivers 80 %: 8 MW of the grid battery's 10, for 4 h.
        (2.0, 100.0, 10.0, 0.8, 8.0, 64.0),
    ],
)
def test_the_hubs_and_the_grids_batteries_count_together(
    hub_mw, hub_mwh, link, ratio, hours, energy
):
    for step in (3.0, 1 / 60):
        z = _zonal(step)
        k = len(z.hub.residual)
        units = (dataclasses.replace(z.hub.units[0], capacity_mw=link),)
        store = (M.StorageSpec("hs", hub_mw, hub_mwh, 1.0, 1.0),)
        hub = dataclasses.replace(z.hub, units=units, storage=store)
        area = dataclasses.replace(z.areas[0], delivery_ratio=np.full(k, ratio))
        lole, eue = Z.simulate_zonal_blocks(
            Z.ZonalInputs(hub, (area,)), draws=1, seed=0
        )["ALL"]
        assert lole[0] == pytest.approx(hours, abs=1e-9 if step == 3.0 else 2 / 60)
        assert eue[0] == pytest.approx(energy, abs=1e-6)


@pytest.mark.parametrize("source", ["common mode", "link", "grid"])
@pytest.mark.parametrize("step", [0.25, 1.0, 3.0])
def test_a_connections_outages_last_the_repair_time_in_hours(step, source):
    # The whole connection's common-mode event, its Link, the grid's own unit.
    z = _zonal(step)
    k, draws = int(60_000 / step), 20
    fails = CoptUnit("u", 10.0, 0.2, mttr_hours=12.0)
    never = dataclasses.replace(fails, q=0.0)
    step_h = None if step == 1.0 else np.full(k, step)
    same = dict(residual=np.zeros(k), weights=np.full(k, step), step_h=step_h,
                periods=(("ALL", 0, k),), storage=())  # fmt: skip
    hub = dataclasses.replace(z.hub, **same)
    grid = dataclasses.replace(
        z.areas[0].grid, units=(fails if source == "grid" else never,), **same)  # fmt: skip
    event = Z.CommonMode(link="imp", q=0.2, mttr_hours=12.0, stream=0)
    area = dataclasses.replace(
        z.areas[0], grid=grid, firm_import_mw=np.zeros(k), delivery_ratio=np.ones(k),
        common_mode=(event,) if source == "common mode" else (),
    )  # fmt: skip
    state = Z._AreaState(area, hub, (fails if source == "link" else never,),
                         Z._seed_sequence(7), k, draws, False, 1.0)  # fmt: skip
    out = {"common mode": state.cm_up, "link": state.link_t, "grid": state.grid_t}[
        source
    ]
    down = np.asarray(out).T == 0.0
    starts = (down[:, 1:] & ~down[:, :-1]).sum()
    assert down.sum() * step / starts == pytest.approx(12.0, rel=0.03)
    assert down.mean() == pytest.approx(0.2, rel=0.03)


def test_the_hubs_own_outages_are_the_single_bus_engines():
    z = _zonal(3.0)
    k = z.hub.residual.size
    unit = CoptUnit("u", 10.0, 0.3, mttr_hours=12.0)
    hub = dataclasses.replace(
        z.hub, units=(unit,), residual=np.full(k, 10.0), storage=())  # fmt: skip
    area = dataclasses.replace(z.areas[0], import_idx=(), grid=None)
    lole, eue = Z.simulate_zonal_blocks(Z.ZonalInputs(hub, (area,)), draws=50, seed=3)[
        "ALL"
    ]
    want_lole, want_eue = M.simulate(hub, draws=50, seed=3)
    assert want_lole.sum() > 0.0
    assert lole == pytest.approx(want_lole) and eue == pytest.approx(want_eue)


def test_the_grid_and_the_hub_must_share_their_steps():
    for bad in (None, np.full(4, 2.0)):
        with pytest.raises(ValueError, match="length of the time steps"):
            Z.simulate_zonal_blocks(_zonal(3.0, grid_step=bad), draws=2, seed=0)


@pytest.mark.parametrize("zonal", [False, True])
@pytest.mark.parametrize(
    "hub_load, hub_mwh, hours, energy",
    [
        (10.0, 0.0, 8.0, 80.0),  # the hub lacks nothing
        (60.0, 0.0, 12.0, 200.0),  # it lacks 10 MW all along
        (60.0, 50.0, 8.0, 150.0),  # it lacks them after 5 h, the pocket after 4
        (60.0, 20.0, 10.0, 180.0),  # and here before the pocket
    ],
)
@pytest.mark.parametrize("step", [0.25, 1.0, 3.0])
def test_a_cut_off_pocket_runs_its_battery_on_the_step(
    step, hub_load, hub_mwh, hours, energy, zonal
):
    # The pocket's one feeder is (almost) always out; its 40 MWh carry its
    # 10 MW for 4 h of 12. Hub and pocket short at once count once.
    k = int(12 / step)
    pocket = M.PocketSpec(
        "P", (("f", 1 - 1e-9, 1e12),), np.full(k, 10.0), stores=("s",)
    )  # fmt: skip
    inp = M.MCInputs(
        units=(CoptUnit("u", 50.0, 0.0, mttr_hours=5.0),),
        residual=np.full(k, hub_load + 10.0), weights=np.full(k, step),
        periods=(("ALL", 0, k),), nyears=1.0,
        storage=(M.StorageSpec("s", 10.0, 40.0, 1.0, 1.0),
                 M.StorageSpec("h", 10.0, hub_mwh, 1.0, 1.0)),
        pockets=(pocket,), step_h=None if step == 1.0 else np.full(k, step),
    )  # fmt: skip
    if zonal:
        out = Z.simulate_zonal_blocks(Z.ZonalInputs(inp, ()), draws=2, seed=0)["ALL"]
    else:
        out = M.simulate(inp, draws=2, seed=0)
    assert out[0] == pytest.approx([hours] * 2)
    assert out[1] == pytest.approx([energy] * 2)


# ── E4-02: capacity that exactly covers the load ───────────────────────────


def _fleet_net(caps, q, load, hours=8760):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=load)
    for i, c in enumerate(caps):
        n.add(
            "Generator", f"g{i}", bus="b", p_nom=c, carrier="genset",
            outage_rate_value=q, outage_rate_basis="FOR", mttr_hours=50.0,
        )  # fmt: skip
    return n


def _enumerated_lole(caps, q, load, hours=8760):
    total = 0.0
    for up in itertools.product((0, 1), repeat=len(caps)):
        if load - sum(c * u for c, u in zip(caps, up)) > 1e-9:
            total += hours * np.prod([1 - q if u else q for u in up])
    return total


@pytest.mark.parametrize(
    "caps, q, load, draws",
    [
        ([33.3] * 4, 0.02, 99.9, 300),
        ([100.1] * 2, 0.01, 100.1, 3000),  # 0.9 h/yr: rare, so more draws
        ([100.1], 0.0, 100.1, 300),
        ([33.28471] * 3, 0.03, 66.56942, 300),
    ],
)
def test_a_fleet_that_exactly_covers_the_load_is_not_short(caps, q, load, draws):
    res = M.mc_adequacy(sampled_fleet(_fleet_net(caps, q, load)), draws=300,
                        max_draws=draws, cov_target=0.0, seed=1)  # fmt: skip
    lo, hi = res["lole_ci"]
    assert lo <= _enumerated_lole(caps, q, load) <= hi


def test_a_profile_and_a_series_add_up_exactly_too():
    H = 24  # noqa: N806
    prof = np.full(H, 1 / 3)
    series = np.full(H, 33.3)
    units = (
        CoptUnit("p", 99.9, 0.0, mttr_hours=5.0, profile=prof),
        CoptUnit("s", 33.3, 0.0, mttr_hours=5.0, capacity_series=series),
        CoptUnit("x", 33.3, 0.0, mttr_hours=5.0),
    )
    inp = M.MCInputs(
        units=units, residual=np.full(H, 99.9), weights=np.ones(H),
        periods=(("ALL", 0, H),), nyears=1.0,
    )  # fmt: skip
    assert M.simulate(inp, draws=2, seed=0)[0].tolist() == [0.0, 0.0]


def test_an_import_that_exactly_covers_the_hub_is_not_short():
    H = 24  # noqa: N806
    base = dict(weights=np.ones(H), periods=(("ALL", 0, H),), nyears=1.0)
    hub = M.MCInputs(
        units=(
            CoptUnit("link:imp", 33.3, 0.0, mttr_hours=5.0),
            CoptUnit("h", 66.6, 0.0, mttr_hours=5.0),
        ),
        residual=np.full(H, 99.9), **base,
    )  # fmt: skip
    grid = M.MCInputs(
        units=(CoptUnit("g", 50.1, 0.0, mttr_hours=5.0),),
        residual=np.full(H, 16.8), **base,
    )  # fmt: skip
    area = Z.GridArea(
        import_idx=(0,), firm_import_mw=np.zeros(H),
        delivery_ratio=np.ones(H), grid=grid,
    )  # fmt: skip
    out = Z.simulate_zonal_blocks(Z.ZonalInputs(hub, (area,)), draws=2, seed=0)
    assert out["ALL"][0].tolist() == [0.0, 0.0]


@pytest.mark.parametrize("peak", [99.9, 100.1, 66.56942, 1234.567])
def test_sizes_a_solve_wrote_cover_the_load_they_were_sized_for(peak):
    # F6: a least-cost solve sizes the fleet to the peak exactly. Nothing
    # fails here, so any hour of LOLE is rounding.
    hours = 48
    n = _fleet_net([33.3], 0.0, peak, hours)
    shape = 0.7 + 0.3 * np.sin(np.arange(hours) / 24 * 2 * np.pi)
    n.loads_t.p_set["l"] = pd.Series(peak * shape / shape.max(), index=n.snapshots)
    for name, capex, opex in (("base", 60.0, 1.0), ("peak", 20.0, 3.0)):
        n.add(
            "Generator", name, bus="b", p_nom_extendable=True, carrier="genset",
            capital_cost=capex, marginal_cost=opex,
            outage_rate_value=0.0, outage_rate_basis="FOR", mttr_hours=50.0,
        )  # fmt: skip
    n.generators.loc["g0", "marginal_cost"] = 2.0
    status, _ = n.optimize(solver_name="highs", log_to_console=False)
    assert status == "ok"
    assert (n.generators.p_nom_opt[["base", "peak"]] > 0.1).all()
    gap = peak - n.generators.p_nom_opt.sum()
    print("LP size below the peak, MW:", gap)
    assert abs(gap) < M.SHORTFALL_TOL
    res = M.mc_adequacy(sampled_fleet(n), draws=4, max_draws=4, seed=1)
    assert (res["lole_hours"], res["eue_mwh"]) == (0.0, 0.0)
