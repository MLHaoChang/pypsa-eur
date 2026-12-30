# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Outages drawn too rarely to have been seen go on the upper end of the range (``rare_outages``)."""

from __future__ import annotations

import dataclasses
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from services.adequacy import mc
from services.adequacy import mc_zonal as Z
from services.adequacy import rare_outages as R
from services.adequacy.copt import CoptUnit
from tests._against_goal import against_goal
from services.adequacy.lole_verdict import (
    deciding_outages,
    lole_verdict,
    not_confident_copy,
)

Q, REPAIR = 0.002100973, 509.2


def _unit(name="link:connection", cap=10.0, q=Q, mttr=REPAIR, **kw):
    return CoptUnit(name, cap, q, "FOR", mttr_hours=mttr, **kw)


def _store(name="bess", p=5.0, e=20.0, eff=0.95):
    return mc.StorageSpec(name, p, e, eff, eff)


def _inputs(units, *, hours=168, periods=1, weight=None, nyears=1.0, **kw):
    size = hours * periods
    return mc.MCInputs(
        units=tuple(units),
        residual=np.full(size, 4.0),
        weights=np.full(size, 8760.0 / size if weight is None else weight),
        periods=tuple((k, k * hours, (k + 1) * hours) for k in range(periods)),
        nyears=nyears,
        **kw,
    )


@pytest.mark.parametrize("step", [None, 3.0])
def test_the_chance_is_the_share_of_drawn_paths_with_an_outage(step):
    unit = _unit(q=0.02, mttr=30.0)
    step_h = None if step is None else np.full(56, step)
    path = np.empty((56, 60_000), dtype=bool)
    mc._unit_chain(
        np.random.default_rng(7), unit, 56, 60_000, (("ALL", 0, 56),), path, step_h
    )
    drawn = float((~path).any(axis=0).mean())
    p = R.touch_probability(0.02, 30.0, 56, step_h)
    assert p == pytest.approx(drawn, abs=4 * (p * (1 - p) / 60_000) ** 0.5)


def test_the_chance_follows_steps_of_different_length():
    # Out at the start, or failing over the two steps that follow: 1 h, then 5 h.
    fail = lambda d: mc.transition_probs(0.02, 30.0, step_h=d).p_fail  # noqa: E731
    expected = 1 - 0.98 * (1 - fail(1.0)) * (1 - fail(5.0))
    got = R.touch_probability(0.02, 30.0, 3, np.array([1.0, 5.0, 24.0]))
    assert got == pytest.approx(expected)


def test_the_grid_connection_is_drawn_in_six_of_two_thousand_weeks():
    [line] = R.rare_outages(_inputs([_unit()], storage=(_store(),)), 2000)
    assert line.counted[0] == pytest.approx(0.0027898, abs=1e-7)
    assert line.draws_needed == 3585
    # E4-35: with a store an outage in the weeks before counts too: 16 of them
    # for 5 x 509.2 h of repair and one to refill. Up in the first of 18 x 168
    # hours and through the other 3,023, 1 - (1 - q) (1 - q / (1 - q) / 509.2)^3023.
    assert line.chance[0] == pytest.approx(
        1 - (1 - Q) * (1 - Q / (1 - Q) / REPAIR) ** 3023, abs=1e-9
    )
    assert line.chance[0] == pytest.approx(0.0144964, abs=1e-7)
    # That chance x all hours, and x the load of the period.
    assert line.hours[0] == pytest.approx(126.988, abs=1e-3)
    assert line.mwh[0] == pytest.approx(4.0 * line.hours[0])
    inputs = _inputs([_unit()], storage=(_store(),))
    assert R.rare_outages(inputs, 3585) == [] != R.rare_outages(inputs, 3584)


def test_without_a_store_only_the_hours_out_count():
    [line] = R.rare_outages(_inputs([_unit()]), 2000)
    assert line.hours[0] == pytest.approx(Q * 8760)
    assert line.draws_needed == 3585


def test_a_frequent_unit_leaves_the_result_untouched():
    inputs = _inputs([_unit("genset", q=0.03, mttr=24.0), _unit("never", q=0.0)])
    res = mc.mc_adequacy(inputs, draws=200, seed=1, max_draws=200)
    assert R.raise_upper_end(res, R.rare_outages(inputs, 200), inputs) is res


def test_the_line_goes_on_the_upper_end_and_the_estimate_stays():
    inputs = _inputs([_unit()])
    res = {
        "lole_hours": 1.0,
        "lole_ci": (0.5, 2.0),
        "eue_mwh": 4.0,
        "eue_ci": (2.0, 8.0),
        "n_samples": 500,
        "by_period": {0: {"lole_ci": (0.5, 2.0), "eue_ci": (2.0, 8.0)}},
    }
    out = R.raise_upper_end(res, R.rare_outages(inputs, 500), inputs)
    assert out["lole_hours"] == 1.0 and out["eue_mwh"] == 4.0
    assert out["lole_ci"] == pytest.approx([0.5, 2.0 + Q * 8760])
    assert out["eue_ci"] == pytest.approx([2.0, 8.0 + Q * 8760 * 4.0])
    assert out["by_period"][0]["lole_ci"] == pytest.approx(out["lole_ci"])
    [line] = out["rare_outages"]
    assert (line["name"], line["draws_needed"]) == ("connection", 3585)
    assert line["expected_draws"] == pytest.approx(1.3949, abs=1e-4)
    assert line["upper_h_per_year"] == pytest.approx(Q * 8760)
    assert res["lole_ci"] == (0.5, 2.0)


def test_two_rare_units_add_up_to_no_more_than_the_period():
    inputs = _inputs([_unit("a"), _unit("b")], hours=8760)
    res = {"lole_hours": 0.0, "lole_ci": (0.0, 0.0), "n_samples": 20}
    out = R.raise_upper_end(res, R.rare_outages(inputs, 20), inputs)
    assert out["lole_ci"][1] == pytest.approx(2 * Q * 8760)
    res["lole_ci"] = (0.0, 8750.0)
    out = R.raise_upper_end(res, R.rare_outages(inputs, 20), inputs)
    assert out["lole_ci"][1] == pytest.approx(8760.0)


def test_a_unit_that_starts_later_counts_only_from_there():
    size = np.array([0.0] * 168 + [10.0] * 168)
    inputs = _inputs([_unit(capacity_series=size)], periods=2, weight=52.0, nyears=2.0)
    [line] = R.rare_outages(inputs, 500)
    assert line.chance[0] == line.hours[0] == 0.0
    assert line.hours[1] == pytest.approx(Q * 52.0 * 168)
    res = {
        "lole_hours": 0.0,
        "lole_ci": (0.0, 0.0),
        "n_samples": 500,
        "by_period": {k: {"lole_ci": (0.0, 0.0)} for k in (0, 1)},
    }
    out = R.raise_upper_end(res, [line], inputs)
    assert out["by_period"][0]["lole_ci"][1] == 0.0
    assert out["by_period"][1]["lole_ci"][1] == pytest.approx(line.hours[1])
    assert out["rare_outages"][0]["upper_h_per_year"] == pytest.approx(
        line.hours[1] / 2
    )


def test_common_events_and_the_grid_side_are_read_too():
    event = lambda name, **kw: SimpleNamespace(  # noqa: E731
        name=name, q=1e-4, mttr_hours=8.0, **kw
    )
    hub = _inputs(
        [_unit("import", q=0.0), _unit("g1", q=0.0)],
        common_cause=(event("both", members=(0, 1)),),
    )
    grid = _inputs([_unit("supply", q=1e-5, mttr=1.0)])
    area = SimpleNamespace(
        grid=grid,
        import_idx=(0,),
        firm_import_mw=np.zeros(168),
        common_mode=(event("x", link="import"),),
    )
    lines = {r.name: r for r in R.rare_outages(hub, 500, areas=(area,))}
    assert lines["both"].place == ("common_cause", 0)
    assert lines["supply"].place == ("grid", 0, 0)
    assert lines["common-mode event of import"].place == ("common_mode", 0, 0)
    # An import Link of the firm block has no unit behind the event.
    area.import_idx, area.firm_import_mw = (), np.full(168, 100.0)
    firm = R.rare_outages(hub, 500, areas=(area,))
    assert "common-mode event of import" in {r.name for r in firm}
    assert len(lines) == 3


def test_a_battery_on_the_grid_side_counts_as_a_store():
    # With a store anywhere, the line is the chance x all hours, not the hours out.
    hub = _inputs([_unit()])
    area = Z.GridArea(
        grid=_inputs([], storage=(_store(),)),
        import_idx=(),
        firm_import_mw=np.zeros(168),
        delivery_ratio=np.zeros(168),
    )
    [alone] = R.rare_outages(hub, 500)
    [line] = R.rare_outages(hub, 500, areas=(area,))
    assert alone.hours[0] == pytest.approx(Q * 8760)
    assert line.hours[0] == pytest.approx(line.chance[0] * 8760)


def test_an_event_behind_an_import_that_is_never_built_has_no_line():
    event = SimpleNamespace(link="import", q=1e-4, mttr_hours=8.0)
    area = SimpleNamespace(
        grid=None,
        import_idx=(0,),
        firm_import_mw=np.zeros(168),
        common_mode=(event,),
    )
    hub = _inputs([_unit("import", cap=0.0, q=0.0)])
    assert R.rare_outages(hub, 500, areas=(area,)) == []


def test_a_range_below_the_goal_passes_without_the_length_of_an_event():
    assert lole_verdict(1.0, (0.0, 3.0), 3.0, None, 500, 2000)["verdict"] == "pass"


def test_two_rare_units_keep_their_joint_hours_beside_unlike_batteries():
    # Either unit alone carries the load, and the batteries last for minutes. No run with one outage forced holds
    # the other one here, so only the line of the one still to come counts the hours with both out.
    stores = (_store("s1", p=0.1, e=0.1), _store("s2", p=0.2, e=0.1))
    inputs = _inputs([_unit("a"), _unit("b")], storage=stores)
    quiet = _simulate(_inputs([_unit("a", q=0.0)], storage=stores), 200)
    assert quiet["lole_ci"][1] == 0.0
    out = R.with_rare_outages(quiet, inputs, lambda *_: quiet, passes=_goal(0.0))
    assert out["lole_ci"][1] >= Q * Q * 8760


def test_a_range_says_whether_it_leaves_an_outage_out():
    assert R.left_out(_inputs([_unit()]), 500) is True
    assert R.left_out(_inputs([_unit(q=0.05, mttr=50.0)]), 500) is False
    for q, out in ((Q, True), (0.0, False), (0.05, False)):
        feeder = (("f", q, 50.0),)
        pocket = mc.PocketSpec("crit", feeder, np.ones(168))
        assert R.left_out(_inputs([], pockets=(pocket,)), 500) is out


def _touched(unit, *, steps=168, draws=100_000, step_h=None, seed=11):
    path = np.empty((steps, draws), dtype=bool)
    mc._unit_chain(
        np.random.default_rng(seed),
        mc.with_certain_outage(unit),
        steps,
        draws,
        (("ALL", 0, steps),),
        path,
        step_h,
    )
    return ~path


@pytest.mark.parametrize(
    "q,repair,p,out_h,share",
    # 0.487 h: 7.506e-6 / 0.487 = 1.5413e-5 failures an hour, 168 chances of one, and each lasts the hour (E4-12).
    [(Q, REPAIR, 0.0027898, 126.6, Q), (7.506e-6, 0.487, 0.0025860, 1.0, 1.5412e-5)],
)
def test_every_draw_holds_an_outage_and_the_hours_out_add_up(
    q, repair, p, out_h, share
):
    down = _touched(_unit(q=q, mttr=repair))
    assert down.any(axis=0).all()
    hours = down.sum(axis=0)
    spread = 4 * hours.std() / hours.size**0.5
    assert hours.mean() == pytest.approx(out_h, abs=0.1 + spread)
    # The chance x the hours of such a draw is exactly the chain's share of time out.
    assert mc.transition_probs(q, repair).q == pytest.approx(share, rel=1e-4)
    got = R.touch_probability(q, repair, 168)
    assert got == pytest.approx(p, rel=1e-3)
    assert got * hours.mean() == pytest.approx(share * 168, abs=got * spread)


@pytest.mark.parametrize("step_h", [None, np.array([1.0, 6.0, 2.0, 3.0] * 6)])
def test_the_certain_outage_is_the_plain_chain_given_an_outage(step_h):
    unit, draws = _unit(q=0.05, mttr=8.0), 400_000
    plain = np.empty((24, draws), dtype=bool)
    mc._unit_chain(
        np.random.default_rng(3), unit, 24, draws, (("ALL", 0, 24),), plain, step_h
    )
    given = ~plain[:, (~plain).any(axis=0)]
    certain = _touched(unit, steps=24, draws=draws, step_h=step_h)
    assert certain.mean(axis=1) == pytest.approx(given.mean(axis=1), abs=0.01)
    assert certain.argmax(axis=0).mean() == pytest.approx(
        given.argmax(axis=0).mean(), abs=0.1
    )


def test_an_outage_is_certain_in_each_period_and_other_units_keep_their_draws():
    units = (_unit("a"), _unit("b", q=0.05, mttr=20.0))
    blocks = ((0, 0, 100), (1, 100, 200))
    states = mc.sample_unit_states(units, 200, 500, 5, periods=blocks)
    marked = (mc.with_certain_outage(units[0]), units[1])
    forced = mc.sample_unit_states(marked, 200, 500, 5, periods=blocks)
    assert np.array_equal(states[1], forced[1])
    assert (~forced[0][:100]).any(axis=0).all() and (~forced[0][100:]).any(axis=0).all()


def _simulate(inputs, draws, seed=0):
    return mc.mc_adequacy(inputs, draws=draws, seed=seed, max_draws=draws)


def _run(inputs, _areas, draws):
    return _simulate(inputs, draws)


def _raw(res, inputs):
    return R.raise_upper_end(res, R.rare_outages(inputs, res["n_samples"]), inputs)


def test_a_rare_unit_that_cannot_matter_does_not_take_the_pass_away():
    # The site covers its 4 MW without the connection.
    units = [_unit(), _unit("own", cap=5.0, q=0.0)]
    inputs = _inputs(units, storage=(_store(), _store("other", e=9.0)))
    res = _simulate(inputs, 500)
    passes = lambda r: r["lole_ci"][1] <= 3.0  # noqa: E731
    assert _raw(res, inputs)["lole_ci"][1] == pytest.approx(126.988, abs=1e-3)
    out = R.with_rare_outages(res, inputs, _run, passes=passes)
    assert out["lole_ci"] == pytest.approx([0.0, 0.0])
    assert out["rare_outages"][0]["upper_h_per_year"] == 0.0


def test_a_rare_unit_that_matters_takes_it_away_at_its_own_hours():
    inputs = _inputs([_unit()], storage=(_store(e=8.0),))
    res = _simulate(inputs, 200, seed=2)
    assert res["lole_hours"] == 0.0
    passes = lambda r: r["lole_ci"][1] <= 3.0  # noqa: E731
    out = R.with_rare_outages(res, inputs, _run, passes=passes)
    # 18.40 h/yr out, less at most two hours of battery per outage. The upper
    # end of 580 draws, of which one in 5.2 is out in the counted week and not
    # only before it: 1.96 / sqrt(111) of their spread, about 3 h.
    assert 17.5 < out["lole_ci"][1] < 22.0


def _goal(hours):
    return lambda r: r["lole_ci"][1] <= hours


def test_two_rare_units_that_only_matter_together_keep_their_joint_hours():
    # Either unit alone carries the load. Out together: q squared of the year.
    inputs = _inputs([_unit("a", cap=5.0), _unit("b", cap=5.0)], storage=(_store(),))
    res = _simulate(inputs, 200, seed=2)
    assert res["lole_hours"] == 0.0
    end = R.with_rare_outages(res, inputs, _run, passes=_goal(0.0))["lole_ci"][1]
    assert Q * Q * 8760 * 0.95 < end < 1.0  # 0.039; the lines alone: 49


def test_rare_units_that_cannot_matter_even_together_take_one_run():
    own = _unit("own", cap=5.0, q=0.0)
    units = [own, *(_unit(f"r{i}", cap=1.0) for i in range(4))]
    inputs = _inputs(units, storage=(_store(),))
    runs = []

    def run(*a):
        runs.append(a)
        return _run(*a)

    res = _simulate(inputs, 500)
    out = R.with_rare_outages(res, inputs, run, passes=_goal(1.0))
    assert out["lole_ci"][1] == 0.0 and len(runs) == 1


@pytest.mark.parametrize(
    "stores, together",
    [
        ((), True),
        ((_store("a"), _store("b")), True),
        ((_store("a"), _store("b", p=3.0)), False),
        ((_store("a"), _store("b", e=6.0)), False),
        ((_store("a"), _store("b", eff=0.9)), False),
    ],
)
def test_all_outages_run_together_only_where_the_stores_are_alike(stores, together):
    inputs = _inputs([_unit("a"), _unit("b")], storage=stores)
    marks = []

    def run(hub, _areas, draws):
        marks.append([u.name for u in hub.units if getattr(u, "certain_outage", 0)])
        return _run(hub, _areas, draws)

    R.with_rare_outages(_simulate(inputs, 200, seed=2), inputs, run, passes=_goal(0.0))
    assert sorted(marks[0]) == (["a", "b"] if together else marks[0][:1])
    assert (len(marks[0]) == 2) is together and all(len(m) == 1 for m in marks[1:])


def test_outages_never_run_together_where_an_outage_may_let_the_battery_help():
    """BATTERY-RELIEF-2: with the connection out as well a battery may help, so that run bounds nothing."""
    inputs = _inputs([_unit("a"), _unit("b")], storage=(_store(),), import_idx=(0,))
    marks = []

    def run(hub, _areas, draws):
        marks.append([u.name for u in hub.units if getattr(u, "certain_outage", 0)])
        return _run(hub, _areas, draws)

    R.with_rare_outages(_simulate(inputs, 200, seed=2), inputs, run, passes=_goal(0.0))
    assert marks and all(len(m) == 1 for m in marks)


def test_a_stop_starts_no_further_run():
    inputs = _inputs([_unit("a"), _unit("b")], storage=(_store(),))
    res = _simulate(inputs, 200, seed=2)
    stop = threading.Event()

    def run(*a):
        stop.set()
        return _run(*a)

    runs = []
    counted = lambda *a: runs.append(a) or run(*a)  # noqa: E731
    R.with_rare_outages(res, inputs, counted, passes=_goal(0.0), stop_event=stop)
    assert len(runs) == 1


@pytest.mark.parametrize("cut", ["raises", "fewer draws"])
def test_an_extra_run_cut_short_is_thrown_away_and_its_line_stays(cut):
    """With one rare unit, with two (together first), and with two beside unlike batteries (one by one)."""
    fleets = [
        ([_unit("a", cap=1.0)], (_store(),)),
        ([_unit("a", cap=1.0), _unit("b", cap=1.0)], (_store(),)),
        ([_unit("a", cap=1.0), _unit("b", cap=1.0)], (_store("x"), _store("y", p=3.0))),
    ]
    for units, storage in fleets:
        inputs = _inputs([_unit("own", cap=5.0, q=0.0), *units], storage=storage)
        res = _simulate(inputs, 200, seed=2)
        runs = []

        def run(hub, areas, draws):
            runs.append(1)
            if cut == "raises":
                raise mc.BatchStopped
            return {**_run(hub, areas, draws), "n_samples": draws - 1}

        out = R.with_rare_outages(res, inputs, run, passes=_goal(0.0))
        assert len(runs) == 1
        assert out["lole_ci"] == _raw(res, inputs)["lole_ci"] and out["rare_outages"]


@pytest.mark.parametrize(
    "stores, first",
    [((_store("x"), _store("y", p=3.0)), 1), ((_store("x"),), 40)],
    ids=["one by one", "together first"],
)
def test_the_extra_runs_have_a_limit_and_take_the_largest_lines_first(stores, first):
    # The more hours out, the larger the line: r39 is the largest.
    units = [_unit(f"r{i}", cap=1.0, q=1e-5 * (i + 1)) for i in range(40)]
    inputs = _inputs([_unit("own", cap=5.0, q=0.0), *units], storage=stores)
    res = _simulate(inputs, 100)
    seen = []

    def run(hub, _areas, draws):
        seen.append([u.name for u in hub.units if getattr(u, "certain_outage", 0)])
        # As if a shortfall were still there, so that no run settles it.
        again = _simulate(inputs, draws)
        ends = {
            k: {**v, "lole_ci": [0.0, 8760.0]} for k, v in again["by_period"].items()
        }
        return {**again, "by_period": ends}

    out = R.with_rare_outages(res, inputs, run, passes=_goal(-1.0))
    assert len(seen) == R.MAX_EXTRA_RUNS and len(seen[0]) == first
    alone = [x for [x] in seen[first > 1 :]]
    assert alone == [f"r{39 - i}" for i in range(len(alone))]
    assert len(out["rare_outages"]) == 40
    # The lines without a run of their own stay on the upper end.
    left = sum(x["upper_h"] for x in out["rare_outages"] if x["name"] not in alone)
    assert left > 0.0 and out["lole_ci"][1] >= min(left, 8760.0)


@pytest.mark.parametrize("step_h", [None, np.array([1.0, 6.0, 2.0, 3.0] * 6)])
def test_the_chance_that_all_feeders_are_out_together(step_h):
    feeders = (("a", 0.2, 8.0), ("b", 0.1, 20.0))
    load = np.array([0.0] * 6 + [1.0] * 18)
    [one] = [R.joint_chance(feeders[:1], np.ones(24), step_h)]
    assert one == pytest.approx(R.touch_probability(0.2, 8.0, 24, step_h))
    draws, paths = 400_000, []
    for k, (name, q, mttr) in enumerate(feeders):
        path = np.empty((24, draws), dtype=bool)
        unit = _unit(name, q=q, mttr=mttr)
        rng = np.random.default_rng(k)
        mc._unit_chain(rng, unit, 24, draws, (("ALL", 0, 24),), path, step_h)
        paths.append(~path)
    seen = (paths[0] & paths[1])[load > 0].any(axis=0).mean()
    assert R.joint_chance(feeders, load, step_h) == pytest.approx(seen, abs=0.003)


def test_no_run_is_made_when_the_result_is_a_pass_anyway():
    inputs = _inputs([_unit()])
    res = _simulate(inputs, 200, seed=2)

    def never(*_a):
        raise AssertionError("simulated again")

    R.with_rare_outages(res, inputs, never, passes=lambda r: True)


def test_the_range_is_sharp_without_a_pass_at_stake():
    units = [_unit(), _unit("own", cap=5.0, q=0.0)]
    inputs = _inputs(units, storage=(_store(),))
    res = _simulate(inputs, 500)
    for passes in (None, lambda r: False):
        out = R.with_rare_outages(res, inputs, _run, passes=passes)
        assert out["lole_ci"] == pytest.approx([0.0, 0.0])


def test_a_loop_does_not_pass_on_an_outage_it_never_drew():
    inputs = _inputs([_unit()])
    res = _simulate(inputs, 500, seed=22)
    assert res["lole_hours"] == 0.0
    judge = lambda m, goal: lole_verdict(  # noqa: E731
        m["lole_hours"],
        m["lole_ci"],
        goal,
        m["event_h"],
        500,
        2000,
        m.get("rare_outages"),
    )
    assert judge(res, 3.0)["verdict"] == "pass"
    got = judge(against_goal(res, inputs, 3.0, seed=22), 3.0)
    assert got["verdict"] == "not_confident"
    assert got["settle_draws"] is None and "2000" in got["settle_reason"]
    assert judge(against_goal(res, inputs, 20.0, seed=22), 20.0)["verdict"] == "pass"
    # One more draw as heavy as the heaviest seen is no help either.
    heavy = {
        **res,
        "lole_ci": (0.0, 30.0),
        "rare_outages": [{"name": "grid", "upper_h": 18.4, "draws_needed": 1500}],
    }
    assert judge(heavy, 18.0)["verdict"] == "not_confident"
    assert judge(heavy, 18.6)["verdict"] == "pass"
    assert judge(heavy, 18.0)["settle_draws"] == 1500


def _line(name="grid_import", drawn=0.558, need=3585, hours=18.404):
    return {
        "name": name,
        "expected_draws": drawn,
        "draws_needed": need,
        "upper_h_per_year": hours,
    }


def test_the_reason_says_what_settles_it():
    assert R.rare_text([_line()], 200, 2000) == (
        "An outage of “grid_import” is so rare that, on average, fewer than one of the 200 draws holds one. The "
        "upper end of the range therefore counts what it may add: up to 18.4 h/yr. More draws than the app "
        "can make would be needed. Check the outage data of “grid_import”, or plan enough supply "
        "on the site for such an outage."
    )
    text = R.rare_text([_line(drawn=5.58, need=2000)], 2000, 2000)
    assert "so rare that only about 6 of the 2,000 draws hold one." in text
    assert text.endswith(
        "Run the study again to the end: at least 2,000 draws can settle it."
    )
    assert "about 1 of the 200 draws holds one" in R.rare_text(
        [_line(drawn=1.0)], 200, 2000
    )


def test_the_reason_names_at_most_five_outages():
    two = R.rare_text([_line("a"), _line("b")], 200, 2000)
    assert two.startswith(
        "Outages of “a” and “b” are so rare that the 200 draws hold too few of them. The upper end of the range "
        "therefore counts what they may add: up to 36.8 h/yr."
    )
    assert R.quoted("abc") == "“a”, “b” and “c”"
    assert R.quoted("abcde") == "“a”, “b”, “c”, “d” and “e”"
    assert R.quoted("abcdefg") == "“a”, “b”, “c”, “d”, “e” and 2 more"


def test_no_run_reports_less_than_the_connection_is_out():
    # 200 draws: more than half of the runs hold no outage at all.
    inputs = _inputs([_unit()])
    runs = [_simulate(inputs, 200, seed=s) for s in range(40)]
    ends = [_raw(r, inputs)["lole_ci"][1] for r in runs]
    assert sum(r["lole_ci"][1] < Q * 8760 for r in runs) > 10
    assert min(ends) >= Q * 8760


def test_only_the_outages_that_hold_the_pass_back_are_named():
    small, large = ({"name": n, "upper_h": h} for n, h in (("s", 0.07), ("l", 18.4)))
    names = lambda excess: [  # noqa: E731
        x["name"] for x in deciding_outages([small, large], excess)
    ]
    assert names(18.4) == ["l"] and names(18.45) == ["l", "s"] and names(0.0) == []


def test_a_plan_that_misses_the_goal_is_not_simulated_again(monkeypatch):
    inputs = _inputs([_unit(q=0.02, mttr=400.0)])
    res = _simulate(inputs, 100)
    assert R.rare_outages(inputs, 100) and res["lole_hours"] > 3.0
    monkeypatch.setattr(mc, "mc_adequacy", None)
    assert against_goal(res, inputs, 3.0, seed=0) is res


def test_the_reliability_check_shows_the_line_beside_a_missed_goal():
    # Its range is what the user reads, so it counts the outage there too.
    inputs = _inputs([_unit("own", cap=5.0, q=0.3, mttr=4.0), _unit("grid")])
    res = _simulate(inputs, 200, seed=2)
    out = against_goal(res, inputs, 1e-9, seed=2, skip_miss=False)
    assert [x["name"] for x in out["rare_outages"]] == ["grid"]
    assert out["lole_hours"] == res["lole_hours"]


def test_thejoint_chance_of_two_feeders_by_hand():
    # Two steps, repair 2 h: up fails with 1/18 (q 0.1) and 1/8 (q 0.2), down stays with 1/2.
    a, b = 1 / 18, 1 / 8
    first = 0.1 * 0.2
    later = 0.9 * 0.8 * a * b + 0.9 * 0.2 * a / 2 + 0.1 * 0.8 * b / 2
    feeders = (("x", 0.1, 2.0), ("y", 0.2, 2.0))
    got = R.joint_chance(feeders, np.ones(2))
    assert got == pytest.approx(first + later, rel=1e-12)
    assert R.joint_chance(feeders, np.array([1.0, 0.0])) == pytest.approx(first)
    # Without load at the first step, it counts at the second only.
    assert R.joint_chance(feeders, np.array([0.0, 1.0])) == pytest.approx(0.02)


def test_the_loops_text_blames_a_rare_outage_only_when_it_decides():
    line = {"name": "grid", "upper_h": 5.0, "draws_needed": 3585}
    mc_block = lambda hi, event: {  # noqa: E731
        "lole_hours": 1.0,
        "lole_ci": (0.0, hi),
        "rare_outages": [line],
        "goal": lole_verdict(1.0, (0.0, hi), 3.0, event, 500, 2000, [line]),
    }
    held = mc_block(7.0, None)
    assert held["goal"]["held_by"] == ["grid"]
    assert "too few outages of “grid”" in not_confident_copy(held, 3.0, "x")
    # 15 h without the line, and one more draw adds 9 h: it fails to pass either way.
    own = mc_block(20.0, 9.0)
    assert "held_by" not in own["goal"]
    assert "grid" not in not_confident_copy(own, 3.0, "x")


@pytest.mark.parametrize("rare", ["supply", "common mode"])
def test_an_outage_on_the_grid_side_is_forced_there(rare):
    # A sure Link in front of the grid's one unit: the hub is short while that unit, or the event, is out.
    flat = np.full(168, 4.0)
    events = (Z.CommonMode("link", Q, REPAIR, 0),) if rare == "common mode" else ()
    area = Z.GridArea(
        grid=dataclasses.replace(
            _inputs([_unit("supply", cap=9.0, q=0.0 if events else Q)]),
            residual=np.zeros(168),
        ),
        import_idx=(0,),
        firm_import_mw=np.zeros(168),
        delivery_ratio=np.ones(168),
        common_mode=events,
    )
    hub = dataclasses.replace(_inputs([_unit("link:l", q=0.0)]), residual=flat)

    def run(hub, areas, draws):
        z = Z.ZonalInputs(hub=hub, areas=tuple(areas))
        return Z.zonal_mc_adequacy(z, draws=draws, max_draws=draws, seed=2)

    res = run(hub, (area,), 200)
    [line] = R.rare_outages(hub, 200, areas=(area,))
    forced = run(*R._with_certain(hub, (area,), line.place), 200)
    # Each draw holds an outage: 126.6 h of 168, against 1.4 % of that in the plain run.
    assert forced["lole_hours"] / 8760 == pytest.approx(126.6 / 168, abs=0.06)
    assert res["lole_hours"] < 0.02 * forced["lole_hours"]


def test_a_unit_that_cannot_fail_or_serves_nothing_has_no_line():
    units = [_unit("sure", q=0.0), _unit("none", cap=0.0), _unit("rare")]
    assert [r.name for r in R.rare_outages(_inputs(units), 500)] == ["rare"]
    assert R.touch_probability(0.0, REPAIR, 168) == 0.0


def test_one_rare_unit_takes_one_run_and_a_pass_with_the_lines_none():
    runs = []

    def run(*a):
        runs.append(a)
        return _run(*a)

    one = _inputs([_unit()])
    R.with_rare_outages(_simulate(one, 200), one, run)
    assert len(runs) == 1
    two = _inputs([_unit("a"), _unit("b")])
    R.with_rare_outages(_simulate(two, 200), two, run, passes=lambda r: True)
    assert len(runs) == 1


def test_without_a_goal_the_range_still_counts_the_outage():
    inputs = _inputs([_unit()])
    out = against_goal(_simulate(inputs, 500, seed=22), inputs, None, seed=22)
    assert out["lole_ci"][1] >= Q * 8760 * 0.9


def test_the_energy_line_is_the_load_at_risk():
    inputs = _inputs([_unit()], weight=2.0)
    [line] = R.rare_outages(inputs, 500)
    # 168 steps of weight 2 with 4 MW.
    assert line.hours[0] == pytest.approx(Q * 336)
    assert line.mwh[0] == pytest.approx(Q * 336 * 4)
    out = R.raise_upper_end({**_simulate(inputs, 500, seed=22)}, [line], inputs)
    assert out["eue_ci"][1] == pytest.approx(Q * 336 * 4)


def test_the_energy_line_stops_at_all_the_load_of_the_period():
    inputs = _inputs([_unit()], weight=2.0)
    [line] = R.rare_outages(inputs, 500)
    line = dataclasses.replace(line, mwh=(1e9,))
    out = R.raise_upper_end({**_simulate(inputs, 500, seed=22)}, [line], inputs)
    # 168 steps of weight 2 with 4 MW.
    assert out["eue_ci"][1] == pytest.approx(1344.0)


def test_stores_built_in_different_years_are_not_alike():
    early, late = (
        dataclasses.replace(_store(), capacity_series=np.array(mw, dtype=float))
        for mw in ([5, 5], [0, 5])
    )
    assert R._stores_alike([early, early]) is True
    assert R._stores_alike([early, late]) is False
    # Nor are two that differ in their energy per period alone.
    small, large = (
        dataclasses.replace(early, energy_series=np.array(mwh, dtype=float))
        for mwh in ([10, 20], [20, 20])
    )
    assert R._stores_alike([small, large]) is False


def test_a_pockets_expected_joint_outages_follow_the_period_with_the_fewest():
    feeders = (("a", 0.2, 8.0), ("b", 0.1, 20.0))
    load = np.concatenate([np.ones(24), np.zeros(24), np.r_[1.0, np.zeros(23)]])
    steps = np.tile([1.0, 2.0], 36)
    inputs = SimpleNamespace(
        pockets=(SimpleNamespace(name="p", feeders=feeders, load=load),),
        periods=((0, 0, 24), (1, 24, 48), (2, 48, 72)),
        step_h=steps,
    )
    # The second period never cuts it off; the third has load at its first step only.
    assert R.expected_pocket_outages(inputs, 500)["p"] == pytest.approx(500 * 0.02)
    inputs.periods = ((0, 0, 24),)
    want = 500 * R.joint_chance(feeders, np.ones(24), steps[:24])
    assert R.expected_pocket_outages(inputs, 500)["p"] == pytest.approx(want)


def test_the_second_of_two_areas_is_the_one_forced():
    area = lambda name: Z.GridArea(  # noqa: E731
        grid=_inputs([_unit(name)]),
        import_idx=(),
        firm_import_mw=np.zeros(168),
        delivery_ratio=np.ones(168),
    )
    hub, areas = R._with_certain(_inputs([]), (area("a"), area("b")), ("grid", 1, 0))
    marked = [getattr(a.grid.units[0], "certain_outage", False) for a in areas]
    assert marked == [False, True] and [a.grid.units[0].name for a in areas] == [
        "a",
        "b",
    ]


def test_a_loop_stops_simulating_once_the_goal_holds(monkeypatch):
    # The connection's plain line, 127.0 h, is within a goal of 130 h.
    inputs = _inputs([_unit()], storage=(_store(),))
    res = _simulate(inputs, 500, seed=22)
    monkeypatch.setattr(mc, "mc_adequacy", None)
    out = against_goal(res, inputs, 130.0, seed=22)
    assert out["lole_ci"][1] == pytest.approx(126.988, abs=1e-3)


@pytest.mark.parametrize(
    "own_hi, needed, settle",
    [
        (2.0, 1500, 1500),  # the draws' own range is within the goal
        (2.0, 2000, 2000),  # the limit itself is allowed
        (2.0, 2001, None),
        (4.0, 600, "own"),  # both hold it back: the larger number
        (4.0, 1900, 1900),
        (20.0, 600, None),  # the draws' own range needs more than the limit
    ],
)
def test_the_draws_that_would_settle_it(own_hi, needed, settle):
    line = {"name": "grid", "upper_h": 5.0, "draws_needed": needed}
    own = lole_verdict(1.0, (0.0, own_hi), 3.0, None, 500, 2000)["settle_draws"]
    got = lole_verdict(1.0, (0.0, own_hi + 5.0), 3.0, None, 500, 2000, [line])
    assert got["verdict"] == "not_confident"
    assert got["settle_draws"] == (own if settle == "own" else settle)
    assert (got["settle_reason"] is None) == (settle is not None)
    if settle == "own":
        assert 600 < own < 1900


def test_a_pocket_with_many_feeders_counts_as_too_rarely_drawn_at_once():
    def expected(feeders, load, draws=2000):
        inputs = SimpleNamespace(
            pockets=(SimpleNamespace(name="p", feeders=feeders, load=load),),
            periods=((0, 0, 8760),),
            step_h=None,
        )
        return R.expected_pocket_outages(inputs, draws)["p"]

    load, most = np.ones(8760), R.MAX_JOINT_FEEDERS
    for q in (0.002, 1e-12):
        many = [(f"f{i}", q, 24.0) for i in range(40)]
        # Above 0: a pocket that is never cut off has no line.
        assert 0.0 < expected(many, load) < R.MIN_DRAWN
    assert expected(many, np.zeros(8760)) == 0.0
    assert expected([*many[:39], ("sure", 0.0, 24.0)], load) == 0.0
    # The short way out is never above the exact chance, and one feeder fewer is still exact.
    feeders = [(f"f{i}", 0.6, 5.0) for i in range(most + 1)]
    assert R.joint_chance(feeders, load) == pytest.approx(0.6 ** (most + 1))
    assert R.joint_chance(feeders[:most], np.ones(200)) > 5 * 0.6**most


def test_a_stop_reaches_the_runs_a_loop_makes(monkeypatch):
    inputs = _inputs(
        [_unit("a", cap=1.0), _unit("own", cap=5.0, q=0.0)], storage=(_store(),)
    )
    res = _simulate(inputs, 200, seed=2)
    stop, real, seen = threading.Event(), mc.mc_adequacy, []

    def pressed(*a, **kw):
        seen.append(kw["stop_event"])
        stop.set()
        return real(*a, **kw)

    monkeypatch.setattr(mc, "mc_adequacy", pressed)
    out = against_goal(res, inputs, 1e-9, seed=2, stop_event=stop, skip_miss=False)
    assert seen == [stop]
    # The stopped run is thrown away, so the line of the outage stays.
    [line, joint] = out["rare_outages"]
    assert line["upper_h"] == pytest.approx(_raw(res, inputs)["lole_ci"][1])
    # What outages that come together may add isn't worked out any more: none of 200 years is short, so up to
    # 1 - 0.00625 ** (1 / 200) of them may be, each all the time.
    end = (1.0 - 0.00625 ** (1 / 200)) * 8760.0
    assert out["lole_ci"] == pytest.approx([0.0, end])
    assert joint["roughly"] == ["the whole site"]
