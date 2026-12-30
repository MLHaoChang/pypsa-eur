# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Wind farms and solar parks on an assumed range (ASSUMED-RANGE-1, conditions of GK A2 of 23 December 2026)."""

import dataclasses
import math

import numpy as np
import pandas as pd
import pypsa
import pytest
from services.adequacy import assumed_ranges as R
from services.adequacy import mc
from services.adequacy import range_certificate as C
from services.adequacy.common_cause import CommonCauseGroup, mc_inputs
from services.adequacy.common_cause import SharedEvent as CommonCauseEvent
from services.adequacy.copt import CoptUnit, fleet_and_residual
from services.adequacy.link_supply import sampled_fleet
from services.adequacy.rare_outages import rare_outages

H = 400


def _net(p_nom, cls="wind_farm", **more):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=H, freq="h"))
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=10.0)
    n.add(
        "Generator",
        "gas",
        bus="b",
        carrier="x",
        p_nom=8.0,
        outage_rate_value=0.05,
        mttr_hours=20.0,
    )
    n.add(
        "Generator", "park", bus="b", carrier="y", p_nom=p_nom, outage_range=cls, **more
    )
    n.add(
        "Generator",
        "late",
        bus="b",
        carrier="x",
        p_nom=3.0,
        outage_rate_value=0.1,
        mttr_hours=10.0,
    )
    return n


def _park(n):
    units, _residual, _w = fleet_and_residual(n)
    return next(u for u in units if u.name == "park")


def test_the_number_of_machines_rounds_down_and_is_at_least_one():
    size = R.CLASSES["wind_farm"].machine_mw
    assert size == 5.2
    assert [R.machines(mw, size) for mw in (0.0, 6.0, 10.3, 10.4, 51.9, 52.0)] == [
        1,
        1,
        1,
        2,
        9,
        10,
    ]
    assert R.machines(500.0, None) == R.machines(500.0, float("nan")) == 1


@pytest.mark.parametrize("mw", [1e8, 1e25])
def test_a_huge_park_has_no_more_than_the_most_machines(mw):
    """1e8 MW would be a billion inverters, too many for a list with one entry each."""
    from services.adequacy import joint_outages as J
    from services.adequacy.mc import MCInputs

    assert R.machines(mw, 0.1) == R.MAX_MACHINES == 100_000
    assert R.machines(9_999.9, 0.1) == 99_999
    park = _park(_net(mw, cls="solar_park"))
    assert (park.machines, park.capacity_mw) == (100_000, mw)
    site = MCInputs(
        units=(park,),
        residual=np.full(24, 10.0),
        weights=np.ones(24),
        periods=(("ALL", 0, 24),),
    )
    [(short, _mwh)] = J.figures(site)
    assert short == pytest.approx(0.0, abs=1e-6)
    states = J._park_states(park.machines, park.q)
    assert len(states) <= J.PARK_LEVELS and sum(x for _, x in states) == pytest.approx(1.0)  # fmt: skip


@pytest.mark.parametrize("mw", [math.inf, math.nan])
def test_a_size_that_is_no_finite_number_is_refused(mw):
    with pytest.raises(R.AssumedRangeError, match="not a finite number"):
        R.machines(mw, 0.1)
    # The fleet counts such a size as nothing, so no study gets that far.
    assert "park" not in {u.name for u in fleet_and_residual(_net(mw))[0]}


def test_a_park_of_any_size_keeps_its_rate_and_its_capacity():
    out = R.CLASSES["wind_farm"].range.bad.out
    for mw, machines in ((20.8, 4), (52.0, 10), (520.0, 100)):
        park = _park(_net(mw))
        assert (park.machines, park.q, park.capacity_mw) == (machines, out, mw)


def test_an_output_that_holds_its_outages_already_gets_neither():
    for mw in (20.8, 52.0):
        unit = _park(_net(mw, p_max_pu=0.5, p_max_pu_includes_outages=True))
        assert (unit.machines, unit.q) == (1, 0.0)
        assert unit.capacity_mw == mw * 0.5


def test_a_typed_rate_makes_no_park():
    n = _net(52.0, outage_rate_value=0.03, mttr_hours=50.0)
    assert (_park(n).machines, _park(n).q) == (1, 0.03)


def test_the_other_units_keep_their_outages_whatever_the_number_of_machines():
    inputs = sampled_fleet(_net(20.8))
    event = (CommonCauseEvent(name="e", members=(0,), q=0.02, mttr_hours=30.0),)

    def others(k):
        units = tuple(
            dataclasses.replace(u, machines=k, capacity_mw=0.0)
            if u.name == "park"
            else u
            for u in inputs.units
        )
        return mc.sample_capacity(units, H, 60, 5, common_cause=event)

    assert np.array_equal(others(1), others(2))
    assert np.array_equal(others(1), others(9))


def test_the_machines_of_a_park_follow_the_exact_distribution():
    q, draws = 0.2, 4000
    unit = CoptUnit("p", 10.0, q, mttr_hours=5.0, machines=2)
    got = mc.sample_capacity((unit,), 24, draws, 1)
    for mw, share in ((0.0, q * q), (5.0, 2 * q * (1 - q)), (10.0, (1 - q) ** 2)):
        seen = (got[:, ::23] == mw).mean()
        assert abs(seen - share) < 4 * math.sqrt(share * (1 - share) / draws), mw


def test_a_common_cause_and_a_maintenance_window_take_every_machine():
    unit = CoptUnit("p", 12.0, 0.1, mttr_hours=5.0, machines=3)
    event = CommonCauseEvent(name="e", members=(0,), q=0.3, mttr_hours=6.0)
    window = np.zeros(H, dtype=bool)
    window[100:120] = True
    got = mc.sample_capacity(
        (unit,), H, 50, 3, common_cause=(event,), planned_out=((0, window),)
    )
    assert not got[:, 100:120].any()
    alone = mc.sample_capacity((unit,), H, 50, 3)
    assert set(np.unique(alone - got)) <= {0.0, 4.0, 8.0, 12.0}
    assert (got == 0.0).mean() > 0.25


@pytest.mark.parametrize("p_nom, machines", [(46.8, 9), (52.0, 10)])
def test_a_shared_failure_reaches_parks_on_both_sides_of_ten_machines(p_nom, machines):
    """A group's rate is that of its members' machines, however many there are."""
    n = _net(p_nom)
    n.add("Generator", "park2", bus="b", carrier="y", p_nom=p_nom)
    n.generators.loc["park2", "outage_range"] = "wind_farm"
    inputs = sampled_fleet(n)
    parks = [u for u in inputs.units if u.name.startswith("park")]
    assert [u.machines for u in parks] == [machines] * 2
    group = CommonCauseGroup("board", "shared_switchgear", ("park", "park2"), 0.5)
    shared = mc_inputs(inputs, [group])
    [event] = shared.common_cause
    # Half the rate of one machine, with its repair time: q/(1-q) is rate x repair.
    odds = parks[0].q / (1 - parks[0].q)
    assert event.q == pytest.approx(0.5 * odds / (1 + 0.5 * odds))
    out = mc.sample_capacity(
        shared.units, H, 20000, 3, common_cause=shared.common_cause
    )
    others = [u for u in shared.units if not u.name.startswith("park")]
    # Every machine of both parks down at once: the event, or 2 x 9 machines each on its own, which is as good as never.
    both_out = (out <= sum(u.capacity_mw for u in others)).mean()
    assert both_out == pytest.approx(event.q, rel=0.15)


def _one_by_one(k, q, mttr, steps, draws, seed):
    """The number of ``k`` machines that are up, each simulated on its own."""
    t = mc.transition_probs(q, mttr)
    rng = np.random.default_rng(seed)
    up = rng.random((draws, k)) >= q
    out = np.empty((draws, steps))
    out[:, 0] = up.sum(axis=1)
    for h in range(1, steps):
        x = rng.random((draws, k))
        up = np.where(up, x >= t.p_fail, x < t.p_repair)
        out[:, h] = up.sum(axis=1)
    return out


def test_forty_machines_behave_as_forty_simulated_one_by_one():
    q, mttr, draws = 0.1, 5.0, 6000
    drawn = mc.sample_capacity(
        (CoptUnit("p", 40.0, q, mttr_hours=mttr, machines=40),), 24, draws, 4
    )
    each = _one_by_one(40, q, mttr, 24, draws, 5)
    decay = 1 - 1 / mttr - q / (1 - q) / mttr
    for seen in (drawn, each):
        at, later = seen[:, 12], seen[:, 16]
        # Four standard errors of a mean, a variance and a correlation.
        assert at.mean() == pytest.approx(36.0, abs=4 * math.sqrt(3.6 / draws))
        assert at.var() == pytest.approx(3.6, abs=4 * 3.6 * math.sqrt(2 / draws))
        assert np.corrcoef(at, later)[0, 1] == pytest.approx(
            decay**4, abs=4 / math.sqrt(draws)
        )
    for n in range(30, 41):
        a, b = (drawn == n).mean(), (each == n).mean()
        assert a == pytest.approx(b, abs=0.01), n


def test_a_park_at_constant_output_can_fall_short_where_its_average_never_does():
    """95 of 100 machines are needed and 98 run on average: only the drawn number shows the short hours."""
    q, k, draws = 0.02, 100, 4000
    unit = CoptUnit("p", float(k), q, mttr_hours=50.0, machines=k)
    short = (mc.sample_capacity((unit,), 24, draws, 6)[:, ::23] < 95 - 1e-6).mean()
    want = sum(math.comb(k, d) * q**d * (1 - q) ** (k - d) for d in range(6, k + 1))
    assert want == pytest.approx(0.0155, abs=1e-4)
    assert short == pytest.approx(want, abs=5 * math.sqrt(want / draws))


def test_steps_of_several_lengths_keep_the_share_out_and_the_memory():
    q, mttr, draws = 0.2, 6.0, 6000
    step_h = np.array([1.0, 3.0] * 12)
    got = mc.sample_capacity(
        (CoptUnit("p", 20.0, q, mttr_hours=mttr, machines=20),),
        24,
        draws,
        7,
        step_h=step_h,
    )
    assert got.mean(axis=0) == pytest.approx(
        np.full(24, 16.0), abs=5 * math.sqrt(3.2 / draws)
    )
    for h, hours in ((10, 1.0), (11, 3.0)):
        t = mc.transition_probs(q, mttr, step_h=hours)
        assert np.corrcoef(got[:, h], got[:, h + 1])[0, 1] == pytest.approx(
            1 - t.p_fail - t.p_repair, abs=0.05
        )


def test_a_park_that_grows_has_the_machines_of_each_stage():
    """One machine in stage 1, eight in stage 2: stage 1 is that single machine, hour by hour."""
    blocks = ((2030, 0, 100), (2040, 100, 200))
    size = np.where(np.arange(200) < 100, 5.2, 41.6)
    by_step = np.where(np.arange(200) < 100, 1, 8)
    park = CoptUnit(
        "p",
        41.6,
        0.2,
        mttr_hours=5.0,
        capacity_series=size,
        machines=8,
        machines_by_step=by_step,
    )
    single = CoptUnit("p", 5.2, 0.2, mttr_hours=5.0)
    got = mc.sample_capacity((park,), 200, 3000, 8, periods=blocks)
    alone = mc.sample_capacity((single,), 200, 3000, 8, periods=blocks)
    assert np.array_equal(got[:, :100], alone[:, :100])
    assert set(np.unique(got[:, :100])) == {0.0, 5.2}
    all_up = (got[:, 100:] > 41.6 - 1e-6).mean()
    assert all_up == pytest.approx(0.8**8, abs=0.02)


def test_the_number_of_machines_is_read_from_each_stages_size():
    n = _net(41.6)
    n.set_investment_periods([2030, 2040])
    n.generators.loc["park", ["p_nom", "build_year", "lifetime"]] = [5.2, 2030, 100]
    n.add(
        "Generator",
        "park 2",
        bus="b",
        carrier="y",
        p_nom=41.6,
        outage_range="wind_farm",
        build_year=2040,
        lifetime=100,
    )
    units, _r, _w = fleet_and_residual(n)
    late = next(u for u in units if u.name == "park 2")
    assert (late.machines, _park(n).machines) == (8, 1)
    assert R.machines_in(late, 0, H) == 1
    assert R.machines_in(late, H, 2 * H) == 8


def test_an_outage_of_any_machine_is_bounded_by_the_sum_over_them():
    inputs = sampled_fleet(_net(20.8))

    def at(k):
        units = tuple(
            dataclasses.replace(u, machines=k, q=1e-5, mttr_hours=50.0)
            for u in inputs.units
            if u.name == "park"
        )
        return rare_outages(dataclasses.replace(inputs, units=units), 500)[0]

    assert at(4).chance[0] == pytest.approx(4 * at(1).chance[0])
    assert at(4).hours[0] == pytest.approx(4 * at(1).hours[0])
    assert at(4).draws_needed == pytest.approx(at(1).draws_needed / 4, abs=1)
    marked = mc.with_certain_outage(
        CoptUnit("p", 8.0, 1e-6, mttr_hours=5.0, machines=4)
    )
    got = mc.sample_capacity((marked,), 50, 200, 1)
    assert (got.min(axis=1) == 6.0).all()


def test_each_case_of_a_study_keeps_the_park():
    n = _net(20.8)
    units = C.ranged_units(n)
    key = ("generators", "park")
    good = units[key][0].good
    for end in (good, units[key][0].bad):
        on_copy = _park(C.network_at(n, {key: end}))
        assert (on_copy.machines, on_copy.q) == (4, end.out)
    large = _net(52.0)
    typed = _park(C.network_at(large, {key: good}))
    inputs = C.fleet_at(sampled_fleet(large), {key: good})
    swapped = next(u for u in inputs.units if u.name == "park")
    assert (typed.q, typed.machines) == (swapped.q, swapped.machines) == (good.out, 10)
    assert typed.capacity_mw == swapped.capacity_mw == 52.0


def test_the_reserve_margin_and_the_capacity_table_take_the_bad_case_off_once():
    from services.adequacy.copt import build_copt, split_fleet
    from services.solver.adequacy import firm_walk

    out = R.CLASSES["wind_farm"].range.bad.out
    for mw in (20.8, 52.0):
        n = _net(mw)
        row = next(m for m in firm_walk(n, {"b"}) if m["name"] == "park")
        assert (row["p_nom"], row["rate"]) == (mw, out)
        assert build_copt(list(split_fleet([_park(n)]).table)).mean() == pytest.approx(
            mw * (1 - out)
        )


def test_the_check_before_a_run_says_what_an_assumed_range_does_to_an_output_over_time():
    from services.validation_service import _check_profiled_occurrence_units

    n = _net(52.0)
    n.generators_t.p_max_pu["park"] = np.linspace(0.1, 0.9, H)
    (said,) = [
        i.message
        for i in _check_profiled_occurrence_units(n)
        if i.code == "profile_and_outage_modelled"
    ]
    assert said == (
        "“park” has an availability over time and failure data, and the reliability runs apply both. That is right if the "
        "availability comes from weather data. If it comes from measured output, which already contains outages, tick "
        "“Availability includes outages” on the asset, so that they are not counted twice."
    )


def test_the_row_of_the_capacity_table_says_how_it_counts_a_park():
    from services.adequacy.copt import (
        AVERAGE_ROW_NOTE,
        BLOCK_ROW_NOTE,
        screening_analysis,
    )

    for mw, note in ((20.8, BLOCK_ROW_NOTE), (52.0, AVERAGE_ROW_NOTE)):
        units, residual, w = fleet_and_residual(_net(mw))
        out = screening_analysis(units, residual, weights=w, voll=1.0)
        row = next(r for r in out["rows"] if r["name"] == "park")
        assert row["note"] == note


# ── parks beside plants, the run-up and outages that come together ──────────


def test_the_run_up_of_a_park_leaves_its_counted_hours_and_follows_them():
    """The run-up is drawn back from the counted hours (E4-35): they stay bit for bit, and what is before them has the
    same share out and the same memory."""
    q, mttr, draws = 0.2, 6.0, 6000
    park = CoptUnit("p", 20.0, q, mttr_hours=mttr, machines=20)
    plain = mc.sample_capacity((park,), 10, draws, 7)
    got = mc.sample_capacity((park,), 30, draws, 7, run_up=((0, 20),))
    assert np.array_equal(got[:, 20:], plain)
    assert got.mean(axis=0) == pytest.approx(
        np.full(30, 16.0), abs=5 * math.sqrt(3.2 / draws)
    )
    t = mc.transition_probs(q, mttr)
    for h in (5, 19):
        assert np.corrcoef(got[:, h], got[:, h + 1])[0, 1] == pytest.approx(
            1 - t.p_fail - t.p_repair, abs=0.05
        )


def test_a_growing_park_keeps_its_machines_in_the_run_up():
    from services.adequacy import run_up

    n = _net(41.6)
    n.set_investment_periods([2030, 2040])
    n.generators.loc["park", ["build_year", "lifetime"]] = [2040, 100]
    n.snapshot_weightings.loc[:, :] = 8760 / H
    inputs = sampled_fleet(n)
    longer = run_up.extend(inputs, 2)
    late = next(u for u in longer.units if u.name == "park")
    assert [R.machines_in(late, a, b) for _p, a, b in longer.periods] == [1, 8]
    assert len(late.machines_by_step) == len(longer.residual)


def test_a_unit_size_somebody_entered_comes_before_the_class():
    """52 MW: ten machines of 5.2 MW by the class, or four units of 13 MW where that was entered. Never both, and the
    class's own size is no missing entry."""
    n = _net(52.0)
    by_class = _park(n)
    assert (by_class.machines, by_class.shares, by_class.size_assumed) == (
        10,
        (),
        False,
    )
    n.generators.loc["park", "p_nom_mod"] = 13.0
    entered = _park(n)
    assert (entered.machines, len(entered.shares)) == (1, 4)
    assert entered.machines_by_step is None


def test_no_result_asks_for_the_size_of_a_machine_the_class_gives():
    from services.adequacy.one_unit import assumed_rows
    from services.adequacy.run_assumptions import unit_size_rows

    n = _net(52.0)
    assert [r["name"] for r in assumed_rows(sampled_fleet(n).units)] == ["gas", "late"]
    said = [r["key"] for r in unit_size_rows(n, None, None)]
    assert said == ["unit_size:Generator:gas", "unit_size:Generator:late"]


@pytest.mark.parametrize("machines", [3, 60])
def test_outages_that_come_together_count_the_machines_of_a_park(machines):
    """Without storage the figure is the true one, so it is never below the binomial chance of too few machines; as one
    block it would be: the park is short once more than a tenth of its machines are out."""
    from services.adequacy import joint_outages as J
    from services.adequacy.mc import MCInputs

    q, hours = 0.05, 24
    need = 0.9 * machines
    park = CoptUnit("park", float(machines), q, mttr_hours=50.0, machines=machines)
    site = MCInputs(
        units=(park,),
        residual=np.full(hours, need),
        weights=np.ones(hours),
        periods=(("ALL", 0, hours),),
    )
    true = sum(
        math.comb(machines, d) * q**d * (1 - q) ** (machines - d)
        for d in range(machines + 1)
        if machines - d < need - 1e-6
    )
    roughly: set = set()
    [(short, _mwh)] = J.figures(site, roughly=roughly)
    if machines == 3:
        assert short / hours == pytest.approx(true)
        assert true > q  # one block would be out with the chance q
        assert not roughly
    else:
        assert true <= short / hours <= 0.2 + true
        assert roughly == {"park"}


@pytest.mark.parametrize("lengths", [[0, 0, 0], [0, 1, 0]])
@pytest.mark.parametrize(
    "m, repair, fail", [(9, 0.0013, 0.00007), (4, 0.3, 0.1), (5, 1.0, 0.25)]
)
def test_the_machines_out_are_those_of_a_chain_step_by_step(m, repair, fail, lengths):
    """Drawn from change to change; the numbers after each step are those of the two binomials of that step, with
    steps of one length and of two."""
    laws = [mc.Transition(x * fail, repair, 1 / repair, 1 / fail) for x in (1, 3)]
    laws = laws[: max(lengths) + 1]
    draws = 400_000

    def binomial(n, p):
        return [math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(n + 1)]

    for down in (0, 2, m):
        got = mc._machines_out(
            np.random.default_rng(3), laws, m, np.full(draws, down), np.array(lengths)
        )
        want = np.eye(m + 1)[down]
        assert (got[0] == down).all()
        for i, kind in enumerate(lengths):
            one = [
                np.convolve(binomial(d, 1 - repair), binomial(m - d, laws[kind].p_fail))
                for d in range(m + 1)
            ]
            want = want @ np.array(one)
            seen = np.bincount(got[i + 1], minlength=m + 1) / draws
            assert np.all(np.abs(seen - want) <= 5 * np.sqrt(want / draws) + 1e-12)
        # And together: the last two steps as often equal as the chain says.
        same = (got[-1] == got[-2]).mean()
        before = np.bincount(got[-2], minlength=m + 1) / draws
        stay = before @ np.diag(np.array(one))
        assert same == pytest.approx(stay, abs=5 * math.sqrt(0.25 / draws))


def _shut_by_day(n):
    """``n``'s fleet with a store that the park alone reaches in the first half of the day, when it reaches no load."""
    from services.adequacy.aside import Aside

    shut = np.arange(H) % 24 < 12
    inputs = sampled_fleet(n)
    units = tuple(
        dataclasses.replace(u, profile=1.0 - shut, aside=shut * 1.0 * u.capacity_mw)
        if u.name == "park"
        else u
        for u in inputs.units
    )
    behind = (Aside(("park",), (), {"store": shut}),)
    return dataclasses.replace(inputs, units=units, aside=behind), shut


@pytest.mark.parametrize("run_up", [(), ((0, 48),)])
def test_a_park_behind_a_shut_connection_charges_with_the_machines_that_are_up(run_up):
    """E4-38 beside parks: what it gives the loads and the stores is what it gives with the connection open."""
    n = _net(52.0)
    fleet, shut = _shut_by_day(n)
    open_ = tuple(dataclasses.replace(u, profile=None, aside=None) for u in fleet.units)
    draws, at = 300, [u.name for u in fleet.units].index("park")
    into = np.zeros((H, draws))
    more = {"periods": (("ALL", 0, H),), "run_up": run_up}
    given = mc.sample_capacity(
        fleet.units, H, draws, 3, aside=((frozenset({at}), into),), **more
    ).T
    whole = mc.sample_capacity(open_, H, draws, 3, **more).T
    assert fleet.units[at].machines == 10
    np.testing.assert_allclose(given + into, whole, atol=1e-9)
    assert not into[~shut].any()
    # Now and then some of the machines are out, not all of them.
    assert 0.0 < into[shut].min() < into[shut].max() == 52.0


def test_the_chance_of_an_outage_that_matters_counts_every_machine_of_a_park():
    """The hours in which it reaches nothing hold no outage that matters (E4-38), in a park as in one machine."""
    fleet, _shut = _shut_by_day(_net(52.0))
    fleet = dataclasses.replace(fleet, aside=())

    def chance(k):
        units = tuple(
            dataclasses.replace(u, machines=k, q=1e-5, mttr_hours=5.0)
            for u in fleet.units
            if u.name == "park"
        )
        (line,) = rare_outages(dataclasses.replace(fleet, units=units), 500)
        return line.chance[0]

    from services.adequacy.rare_outages import touch_probability

    assert chance(10) == pytest.approx(10 * chance(1))
    assert 0.0 < chance(1) < touch_probability(1e-5, 5.0, H, None)
