# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The hours short of a set of units, against known answers, and the range around a mean of few events."""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pypsa
import pytest

import project_templates.eh_templates as T
from services.adequacy import mc, run_up
from services.adequacy.copt import CoptUnit
from services.integrated_design import contracts as C
from services.integrated_design import reliability as R
from services.integrated_design import search as S
from services.integrated_design.candidates import offer
from services.integrated_design.search import Stopped
from services.solver_service import SolverConfig

HOURS = 168
NONE = C.UnitSet()
G1 = CoptUnit(name="g1", capacity_mw=10.0, q=0.0, mttr_hours=12.0)


def unit(name, q, mw=10.0, mttr=12.0):
    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=mttr)


def battery(name="b", mw=4.0, mwh=40.0):
    return mc.StorageSpec(name, mw, mwh, 1.0, 1.0)


def behind(*feeders, load=4.0, **own):
    """A must-stay-on bus of 4 MW behind ``feeders``."""
    return mc.PocketSpec("crit", tuple(feeders), np.full(HOURS, load), **own)


def fleet(units=(G1,), load=10.0, pockets=(), stores=(), parks=None, members=None, imports=(), **kw):  # fmt: skip
    """One bus, a week, each hour standing for 52 of a year."""
    inputs = mc.MCInputs(
        units=tuple(units),
        residual=np.full(HOURS, load),
        weights=np.full(HOURS, 8760 / HOURS),
        periods=(("ALL", 0, HOURS),),
        storage=tuple(stores),
        nyears=1.0,
        pockets=tuple(pockets),
        vre_profiles=parks or {},
        import_idx=tuple(imports),
    )
    return R.Fleet(inputs, members or {}, demand_mwh=load * 8760, **kw)


def holds(figure, true):
    assert figure.held.low <= true <= figure.held.high


# --- the range ------------------------------------------------------------------------------------------------------


def test_no_event_leaves_the_exact_upper_end_of_a_poisson_count():
    """No event in n draws: the rate is under -ln(chance) / n, here times the whole horizon."""
    got = R.range_of(R.sums_of(np.zeros(1000)), most=8760, chance=0.025)
    assert (got.value, got.low) == (0.0, 0.0)
    assert got.high == pytest.approx(8760 * -math.log(0.025) / 1000)


def test_events_of_one_size_have_the_range_of_a_poisson_count():
    """12 events: Garwood's exact interval, 6.20 to 20.96."""
    got = R.range_of(R.sums_of(np.r_[np.ones(12), np.zeros(988)]), 1.0, 0.025)
    assert (got.low * 1000, got.high * 1000) == pytest.approx((6.201, 20.962), abs=1e-3)


def test_under_ten_events_the_next_one_can_be_the_worst_there_is():
    nine = R.sums_of(np.r_[np.ones(9), np.zeros(991)])
    ten = R.sums_of(np.r_[np.ones(10), np.zeros(990)])
    assert R.range_of(nine, 100.0, 0.025).high > 5 * R.range_of(ten, 100.0, 0.025).high


def test_the_range_is_never_more_than_everything():
    got = R.range_of(R.sums_of(np.full(5, 8760.0)), 8760.0, 0.025)
    assert got.value == got.high == 8760.0


@pytest.mark.parametrize("rate", [0.0005, 0.002, 0.02])
def test_the_true_mean_is_seldom_outside_the_range(rate):
    """300 seeds with 10, 40 or 400 events of very different sizes: at most 5 % miss on either side of a 95 % range."""
    above = below = 0
    for seed in range(300):
        rng = np.random.default_rng(seed)
        x = np.where(rng.random(20_000) < rate, rng.exponential(1.0, 20_000), 0.0)
        got = R.range_of(R.sums_of(x), 50.0, 0.025)
        above += rate > got.high
        below += rate < got.low
    assert above <= 15 and below <= 15


def test_two_parts_of_the_draws_add_up():
    x = np.random.default_rng(1).exponential(1.0, 100) * (np.arange(100) % 3 == 0)
    a, b, both = R.sums_of(x[:30]), R.sums_of(x[30:]), R.sums_of(x)
    assert (a + b).total == pytest.approx(both.total)
    assert (a + b).squares == pytest.approx(both.squares)
    assert [(s.draws, s.heaviest, s.short) for s in (a + b, both)] == [
        (100, x.max(), 34)
    ] * 2


# --- known answers --------------------------------------------------------------------------------------------------


def test_one_unit_that_fails_a_tenth_of_the_time():
    got = fleet([unit("g1", 0.1)]).look(NONE, 1)
    holds(got.hours, 876.0)
    holds(got.energy, 8760.0)
    assert got.hours.held.value == pytest.approx(876.0, rel=0.05)
    assert not got.hours.matters
    assert got.draws == C.Draws(20_000, 0, 0.95, 5)


def test_a_generator_behind_the_feeder_is_short_only_when_both_are_out():
    own = behind(("f", 0.05, 24.0), units=("g2",))
    got = fleet([G1, unit("g2", 0.1, mw=4.0)], pockets=[own]).look(NONE, 1)
    holds(got.hours, 8760 * 0.05 * 0.1)
    assert got.hours.held.value == pytest.approx(43.8, rel=0.15)


def test_a_second_feeder_on_offer_joins_the_first():
    pair = behind(("f", 0.05, 24.0), ("f2", 0.05, 24.0))
    f = fleet(pockets=[pair], members={"f2": ("f2",)})
    holds(f.look(NONE, 1).hours, 438.0)
    holds(f.look(C.UnitSet({"f2": 1}), 1).hours, 8760 * 0.05**2)


def test_a_feeder_left_out_takes_its_size_with_it():
    """The second feeder alone could carry the bus; the first cannot, so without the second it is short all year."""
    size = (np.full(HOURS, 1.0), np.full(HOURS, 9.0))
    pair = behind(("f", 0.0, 1.0), ("f2", 0.0, 1.0), feeder_mw=size)
    f = fleet(pockets=[pair], members={"f2": ("f2",)})
    assert f.look(NONE, 1).hours.held.value == pytest.approx(8760)
    assert f.look(C.UnitSet({"f2": 1}), 1).hours.held.value == 0


def test_a_feeder_left_out_takes_its_way_back_with_it():
    size = (np.full(HOURS, 9.0), np.full(HOURS, 8.0))
    back = (np.full(HOURS, 5.0), np.full(HOURS, 2.0))
    eff = (np.full(HOURS, 0.97), np.full(HOURS, 0.9))
    pair = behind(("f", 0.0, 1.0), ("f2", 0.0, 1.0), feeder_mw=size, back_mw=back, back_eff=eff)  # fmt: skip
    f = fleet(pockets=[pair], members={"f2": ("f2",)})
    (alone,) = [f._without(p, frozenset({"f2"}), False) for p in f.inputs.pockets]
    assert [x[0] for x in alone.feeders] == ["f"]
    lists = alone.feeder_mw, alone.back_mw, alone.back_eff
    assert [[x[0] for x in found] for found in lists] == [[9.0], [5.0], [0.97]]
    assert f.look(NONE, 1).hours.held.value == 0


def test_a_unit_left_out_does_not_change_the_draws_of_the_others():
    three = [unit(f"g{k}", 0.1) for k in range(3)]
    f = fleet(three, members={"g": ("g1", "g2")})
    alone = fleet(three[:1]).look(NONE, 1)
    assert f.look(NONE, 1).hours == alone.hours
    assert f.look(C.UnitSet({"g": 1}), 1).hours.held.high < alone.hours.held.low


def test_a_park_that_is_not_there_gives_the_load_back():
    """What a park gives is taken off the load beforehand: 10 MW of load, 4 of them from a park on offer."""
    f = fleet(
        [unit("g1", 0.0, mw=6.0)],
        load=6.0,
        parks={"sun": np.full(HOURS, 4.0)},
        members={"sun": ("sun",)},
    )
    assert f.look(NONE, 1).hours.held.value == pytest.approx(8760)
    assert f.look(C.UnitSet({"sun": 1}), 1).hours.held.value == 0


# --- a battery ------------------------------------------------------------------------------------------------------


def test_a_battery_is_held_and_its_help_stands_beside():
    # The 2 MW that the engine has to spare refill the battery.
    f = fleet([unit("g1", 0.1)], load=8.0, stores=[battery(mw=10.0)], members={"b": ("b",)})  # fmt: skip
    without, with_it = f.look(NONE, 1).hours, f.look(C.UnitSet({"b": 1}), 1).hours
    assert with_it.held == without.held
    assert with_it.matters and not without.matters
    assert with_it.helped.value < 0.9 * without.held.value
    assert with_it.low == with_it.helped.low < with_it.held.low


@pytest.mark.parametrize("best", [True, False])
def test_the_full_help_of_a_battery_does_not_wait_for_a_control(best):
    """5 MW of grid and an 8 MW engine serve 10 MW, and the 3 MW to spare refill the battery. With a battery that helps whenever load is short, the site is short
    only when both are out: 0.001 × 0.2 of the year. Without a control it helps no grid connection in service."""
    f = fleet(
        [unit("grid", 0.001, mw=5.0), unit("engine", 0.2, mw=8.0, mttr=6.0)],
        stores=[battery(mw=5.0, mwh=500.0)],
        imports=(0,),
        full_help=best,
    )
    got = f.look(NONE, 1).hours
    assert got.held.value == pytest.approx((1 - 0.999 * 0.8) * 8760, rel=0.05)
    if best:
        assert 0.5 < got.helped.value < 5
    else:
        assert got.helped.value > 1_500


def test_a_battery_that_nothing_refills_does_not_help():
    """The week follows itself all year. Without anything to spare, the first outage empties the battery for good."""
    got = fleet([unit("g1", 0.1)], stores=[battery(mw=10.0)]).look(NONE, 1).hours
    assert not got.matters and got.helped.value == got.held.value


def a_long_repair(**kw):
    """The engine is out a tenth of the time, for a year on average. A full battery serves the load for 250 h."""
    return fleet([unit("g1", 0.1, mttr=8760.0)], load=8.0, stores=[battery(mw=10.0, mwh=2000.0)], a_look=200, **kw)  # fmt: skip


def test_where_the_run_up_is_cut_the_range_covers_empty_and_full_storage(monkeypatch):
    monkeypatch.setattr(run_up, "STEPS_MAX", 168)
    seen, real = [], mc.simulate

    def simulate(inputs, **kw):
        seen.append(kw["initial_soc_frac"])
        return real(inputs, **kw)

    monkeypatch.setattr(mc, "simulate", simulate)
    f = a_long_repair()
    got = f.look(NONE, 1)
    assert seen == [None, None, 1.0]
    out, part = frozenset(), (0, 0)
    for k, figure in enumerate((got.hours, got.energy)):
        empty, full = (f._a_year(f._part(out, part, 200, False, x)[k], f.most[k], R.AT_A_LOOK) for x in (False, True))  # fmt: skip
        assert full.value < empty.value and full.low < empty.low
        assert figure.helped == R.Range(empty.value, full.low, empty.high)


@pytest.mark.parametrize("cut, refills, both", [(True, True, True), (False, False, True), (False, True, False)])  # fmt: skip
def test_a_store_that_does_not_settle_runs_from_both_starts_too(monkeypatch, cut, refills, both):  # fmt: skip
    f = fleet([unit("g1", 0.1)], load=8.0, stores=[battery(mw=10.0)], a_look=50)
    plan = dataclasses.replace(f._plan(frozenset(), False), shortened=cut, refills=refills)  # fmt: skip
    monkeypatch.setattr(f, "_plan", lambda *_: plan)
    f.look(NONE, 1)
    assert any(full for *_, full in f._found) is both


def test_the_reason_can_come_from_the_critical_load_alone(monkeypatch):
    others = {"": np.full(HOURS, 4.0)}
    f = fleet([unit("g1", 0.1)], load=8.0, stores=[battery(mw=10.0)], a_look=50, others=others, critical_mwh=4.0 * 8760)  # fmt: skip
    assert f.look(NONE, 1).start_unknown is None and f.start_unknown() is None
    sure = f._plan(frozenset(), False)
    cut = dataclasses.replace(sure, shortened=True)
    open_ = dataclasses.replace(sure, refills=False)
    for plans, named in (((sure, cut), cut), ((cut, open_), open_), ((open_, cut), open_)):  # fmt: skip
        monkeypatch.setattr(f, "_plan", lambda _out, critical, plans=plans: plans[critical])  # fmt: skip
        assert f.look(NONE, 1).start_unknown is named and f.start_unknown() is named


def test_what_the_start_can_still_change_is_on_the_upper_end(monkeypatch):
    f = fleet([unit("g1", 0.1)], load=8.0, stores=[battery(mw=10.0)], a_look=500)
    plain = f.look(NONE, 1)
    plan = f._plan(frozenset(), False)
    more = dataclasses.replace(plan, left={"ALL": (3.0, 7.0)})
    monkeypatch.setattr(f, "_plan", lambda *_: more)
    raised = f.look(NONE, 1)
    was = plan.left.get("ALL", (0.0, 0.0))
    for a, b, old, new in zip((plain.hours, plain.energy), (raised.hours, raised.energy), was, (3.0, 7.0), strict=True):  # fmt: skip
        assert b.helped.high == pytest.approx(a.helped.high + new - old)
        assert (b.held, b.helped.low) == (a.held, a.helped.low)


def test_a_batch_has_room_for_the_longest_run_up_of_any_set(monkeypatch):
    """168 h with a repair of 336 h: 10 repeats for five repair times, and 53 for a year."""
    units = [unit("g1", 0.1), unit("g2", 0.1, mttr=336.0)]
    assert run_up.most_repeats(fleet(units).inputs) == 0
    stores = [battery()]
    f = fleet(units, load=8.0, stores=stores)
    assert run_up.most_repeats(f.inputs) == 63
    for out in (frozenset(), frozenset({"g2"})):
        assert f._plan(out, False).repeats <= 63
    monkeypatch.setattr(run_up, "CELLS_MAX", 64 * 168 * 100)
    assert fleet(units, load=8.0, stores=stores)._batch == 100
    assert fleet(units, load=8.0)._batch == 64 * 100


def test_a_stop_inside_the_simulation_ends_the_search():
    asked = []

    def stopped():
        asked.append(1)
        return len(asked) > 20

    f = fleet([unit("g1", 0.1)], load=8.0, stores=[battery()], stopped=stopped)
    with pytest.raises(S.Stopped):
        f.look(NONE, 1)
    assert len(asked) == 21
    with pytest.raises(S.Stopped):
        f._plan(frozenset(), False)


def test_the_help_of_a_battery_behind_a_feeder_against_the_chain():
    """4 MW and 40 MWh serve the 4 MW bus for ten hours. An hour in an outage is short when the ten before it were in
    it too: q * (1 - 1/24)**10. The first ten of the week never are."""
    own = behind(("f", 0.05, 24.0), stores=("b",))
    got = fleet(
        [unit("g1", 0.0, mw=20.0)],
        pockets=[own],
        stores=[battery()],
        members={"b": ("b",)},
    ).look(C.UnitSet({"b": 1}), 1)
    back = mc.transition_probs(0.05, 24.0).p_repair
    true = 8760 * 0.05 * (1 - back) ** 10 * (HOURS - 10) / HOURS
    assert got.hours.helped.value == pytest.approx(true, rel=0.1)
    holds(got.hours, 438.0)


# --- the draws ------------------------------------------------------------------------------------------------------


def test_a_later_look_keeps_the_draws_of_the_earlier_ones():
    f = fleet([unit("g1", 0.001)], a_look=500)
    one, two, both = f._part(frozenset(), (0, 0), 500), f._part(frozenset(), (0, 1), 500), f.look(NONE, 2)  # fmt: skip
    assert one != two
    assert both.hours.held.value == pytest.approx((one[0] + two[0]).total / 1000)
    assert both.draws.count == 1000


def test_the_batches_of_one_look_are_different_draws():
    f = fleet([unit("g1", 0.1)], a_look=100)
    f._batch = 50
    seen = []
    draw = f._draw
    f._draw = lambda *a: seen.append(draw(*a)) or seen[-1]
    assert f.look(NONE, 1).draws.count == 100
    # Once with and once without the batteries, of which there are none: the second is the first.
    assert len(seen) == 2 and not np.array_equal(seen[0][0], seen[1][0])


def test_the_confirmation_uses_draws_no_look_has_seen():
    f = fleet([unit("g1", 0.1)], a_look=200, confirming=200)
    seen, fresh = f.look(NONE, 5), f.confirm(NONE)
    assert fresh.draws == C.Draws(200, 1, 0.95, 1)
    parts = {f._part(frozenset(), (0, k), 200)[0].total for k in range(5)}
    assert fresh.hours.held.value * 200 not in parts
    assert seen.draws.count == 1000


def test_a_stopped_run_gives_no_figure():
    with pytest.raises(Stopped):
        fleet(stopped=lambda: True).look(NONE, 1)


def test_the_true_hours_are_seldom_outside_the_range():
    """A generator behind a feeder, 300 seeds with some ten short weeks each: at most 5 % miss on either side."""
    own = behind(("f", 0.01, 24.0), units=("g2",))
    units = [G1, unit("g2", 0.05, mw=4.0)]
    true, above, below = 8760 * 0.01 * 0.05, 0, 0
    for seed in range(300):
        f = fleet(units, pockets=[own], seed=2 * seed, confirming=1000)
        got = f.confirm(NONE).hours.held
        above += true > got.high
        below += true < got.low
    assert above <= 15 and below <= 15


def test_the_critical_load_against_the_exact_hours():
    """5 MW critical and 5 MW that are not, two machines of 5 MW: the site is short with one out, the critical load
    with both."""
    units = [unit(x, 0.1, mw=5.0) for x in ("a", "b")]
    f = fleet(units, others={"": np.full(HOURS, 5.0)}, critical_mwh=5.0 * 8760)
    got = f.look(NONE, 1)
    hours, energy = got.critical
    for held, exact in (
        (got.hours.held, 0.19 * 8760),
        (hours.held, 0.01 * 8760),
        (energy.held, 0.01 * 8760 * 5),
    ):
        assert held.low <= exact <= held.high
    assert fleet(units).look(NONE, 1).critical is None
    # The figures of the whole site are those of a run that asks for nothing else.
    assert fleet(units).look(NONE, 1).hours == got.hours


# --- from a network -------------------------------------------------------------------------------------------------


def test_the_feeders_of_every_load_leave_those_of_the_marked_bus():
    """Two transformers in parallel feed the marked bus, and the other loads hang on the bus in front of them."""
    n, cfg = T.BUILDERS["eh_datacenter"](), SolverConfig()
    got = offer(n, cfg)
    loads = {x: np.ones(len(n.snapshots)) for x in n.loads.index}
    kw = dict(demand_mwh=438_000, batteries_fail=True)
    plain = R.fleet_of(got.network, cfg, got.members, **kw)
    every = R.fleet_of(got.network, cfg, got.members, loads=loads, **kw)

    def feeders(f):
        return [(p.name, [x[0] for x in p.feeders]) for p in f.inputs.pockets]

    assert feeders(every) == feeders(plain) == [("it_bus", ["site_transformer", "site_transformer (2)"])]  # fmt: skip
    assert every.undrawn == ()


@pytest.fixture(scope="module")
def dc():
    n = T.BUILDERS["eh_datacenter"]()
    cfg = SolverConfig()
    got = offer(n, cfg)
    return got, R.fleet_of(
        got.network, cfg, got.members, demand_mwh=438_000, batteries_fail=True
    )


def test_a_transformer_that_alone_feeds_a_bus_is_drawn_and_a_second_one_relieves_it(dc):
    offered, f = dc
    (second,) = (c.id for c in offered.candidates if c.kind == "transformer")
    one, two = f.look(NONE, 1), f.look(C.UnitSet({second: 1}), 1)
    gone = one.hours.held.value - two.hours.held.value
    (pocket,) = f.inputs.pockets
    q = pocket.feeders[0][1]
    assert gone == pytest.approx(8760 * q, rel=0.5)
    assert two.hours.held.high < one.hours.held.low


def test_every_offered_unit_is_known_to_the_simulation(dc):
    offered, f = dc
    n = offered.network
    with pytest.raises(R.NotSupported, match="does not know what “ghost” adds"):
        R.fleet_of(
            n, SolverConfig(), {"x": ("ghost",)}, demand_mwh=1.0, batteries_fail=True
        )
    assert {len(v) for v in f.members.values()} == {
        c.max_units for c in offered.candidates
    }


def test_a_site_in_stages_is_refused_by_name():
    n = T.BUILDERS["eh_microgrid_staged"]()
    with pytest.raises(R.NotSupported, match="in stages"):
        R.fleet_of(n, SolverConfig(), {}, demand_mwh=1.0, batteries_fail=True)


def test_a_feeder_without_failure_data_is_refused_by_name():
    n = T.BUILDERS["eh_datacenter"]()
    (name,) = [x for x in n.links.index if n.links.at[x, "bus1"] == "it_bus"]
    for column in [c for c in n.links if "outage" in c or "mttr" in c.lower()]:
        n.links.loc[name, column] = np.nan
    n.links.loc[name, "carrier"] = "unknown"
    with pytest.raises(R.NotSupported, match=f"“{name}” has no failure data"):
        R.fleet_of(n, SolverConfig(), {}, demand_mwh=1.0, batteries_fail=True)


@pytest.mark.parametrize("fail", [True, False])
def test_the_best_help_is_that_of_batteries_that_never_fail(fail):
    got = offer(T.BUILDERS["eh_datacenter"](), SolverConfig())
    kw = dict(demand_mwh=1.0, batteries_fail=fail)
    f = R.fleet_of(got.network, SolverConfig(), got.members, **kw)
    assert f.inputs.storage and any(s.q > 0 for s in f.inputs.storage) is fail


@pytest.mark.parametrize("feeder_mw", [20.0, 2.0])
def test_a_park_on_offer_behind_a_feeder_against_the_exact_hours(feeder_mw):
    """A bus of 4 MW behind a feeder that is out a twentieth of the time, and a park there that covers it in every
    second hour. The site's one machine never fails. A feeder of 2 MW never carries the bus alone."""
    n = pypsa.Network()
    n.set_snapshots(range(24))
    n.snapshot_weightings.loc[:] = 365.0
    for bus in ("main", "stays_on"):
        n.add("Bus", bus, carrier="AC")
    n.buses["eh_critical"] = n.buses.index == "stays_on"
    data = dict(mttr_hours=24.0, outage_rate_basis="FOR")
    n.add("Generator", "g", bus="main", p_nom=50.0, carrier="e", outage_rate_value=0.0, **data)  # fmt: skip
    n.add("Link", "feeder", bus0="main", bus1="stays_on", p_nom=feeder_mw, outage_rate_value=0.05, **data)  # fmt: skip
    n.add("Load", "rest", bus="main", p_set=6.0)
    n.add("Load", "must_run", bus="stays_on", p_set=4.0)
    n.add("Generator", "park", bus="stays_on", p_nom=4.0, carrier="solar", p_max_pu=[0.0, 1.0] * 12)  # fmt: skip
    f = R.fleet_of(n, SolverConfig(), {"park": ("park",)}, demand_mwh=87_600, batteries_fail=True)  # fmt: skip
    share = 0.05 if feeder_mw > 4 else 1.0
    for units, dark in ((NONE, 8760), (C.UnitSet({"park": 1}), 4380)):
        got = f.look(units, 1).hours.held
        assert got.low <= share * dark <= got.high
        assert got.value == pytest.approx(share * dark, rel=0.08)


def test_a_park_that_gives_more_than_its_bus_takes_is_refused_by_name():
    n = T.BUILDERS["eh_datacenter"]()
    got = offer(n, SolverConfig())
    w = got.network
    w.add("Generator", "park", bus="it_bus", p_nom=500.0, carrier="solar")
    with pytest.raises(
        R.NotSupported,
        match="sends out from “park” through “.*” cannot be simulated yet. Connect it to",
    ):
        R.fleet_of(w, SolverConfig(), got.members, demand_mwh=1.0, batteries_fail=True)
