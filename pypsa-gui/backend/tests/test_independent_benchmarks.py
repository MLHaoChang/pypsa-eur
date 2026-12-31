"""
Benchmarks written from the method, apart from the engines they judge (issue
22 of the integrated design, package P12).

* The simulation of today against an exact chain with outages, a shared cause
  and a battery together.
* The case files of the parts still to be built (branch outages, switches, the
  search) against hand arithmetic and published figures, so that the package
  that builds one can point its engine at an expected value it did not write.

A figure counts only for what moves it: each benchmark also shows the figure
with the feature switched off, and that it differs.
"""

from __future__ import annotations

import itertools
import math

import numpy as np
import pytest

from services.adequacy import common_cause as CC
from services.adequacy import mc as MC
from services.adequacy.copt import CoptUnit
from tests.benchmark_data import rbts_network as RBTS
from tests.benchmark_data import site_cases as S
from tests.benchmark_data import site_reference as R


def _per_year(result):
    return (
        result["probability"] * R.HOURS,
        result["cut_mw"] * R.HOURS,
        result["per_year"],
    )


# ── the simulation of today ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "name, beta, battery",
    [
        ("units", S.UNIT_BETA, S.UNIT_BATTERY),
        ("units, no battery", S.UNIT_BETA, (0.0, 0.0)),
        ("units, no shared cause", 0.0, S.UNIT_BATTERY),
    ],
)
def test_the_simulation_meets_the_exact_chain(name, beta, battery):
    exact = R.hourly(
        S.unit_elements(beta),
        len(S.UNIT_LOAD),
        battery[1],
        S.units_step(battery=battery),
    )
    assert tuple(exact.values()) == pytest.approx(S.EXPECTED[name], abs=1e-7)

    load = np.array(S.UNIT_LOAD)
    inputs = MC.MCInputs(
        units=tuple(CoptUnit(n, mw, q, mttr_hours=mttr) for n, mw, q, mttr in S.UNITS),
        residual=load,
        weights=np.ones(load.size),
        periods=(("ALL", 0, load.size),),
        storage=(MC.StorageSpec("battery", *battery, 1.0, 1.0),) if battery[0] else (),
        nyears=load.size / R.HOURS,
    )
    if beta:
        group = CC.CommonCauseGroup("a and b", "gas_supply", ("a", "b"), beta)
        inputs = CC.mc_inputs(inputs, [group])
    draws = 60_000
    drawn = MC.simulate(inputs, draws=draws, seed=22)
    for got, key, place in zip(drawn, ("hours", "mwh"), (0, 1)):
        error = got.std(ddof=1) / math.sqrt(draws)
        assert abs(got.mean() - exact[key]) < 4 * error, key
        # The figure tells this case from the other two.
        for other, value in S.EXPECTED.items():
            if other.startswith("units") and other != name:
                assert abs(got.mean() - value[place]) > 10 * error, (key, other)


# ── two transformers and a tie ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "name, cut",
    [
        ("parallel, light", S.parallel_cut(S.LIGHT)),
        ("parallel, heavy", S.parallel_cut(S.HEAVY)),
        ("tie closes, light", S.tie_cut(S.LIGHT, True)),
        ("tie fails, light", S.tie_cut(S.LIGHT, False)),
        ("tie closes, heavy", S.tie_cut(S.HEAVY, True)),
        ("tie fails, heavy", S.tie_cut(S.HEAVY, False)),
    ],
)
def test_two_transformers_by_hand(name, cut):
    """One outage a year of 50 h each, so q = 50/8810."""
    assert _per_year(R.still(S.TRANSFORMERS, cut)) == pytest.approx(S.EXPECTED[name])

    q = 50 / 8810
    both, one = q * q, 2 * q * (1 - q)
    load = S.LIGHT if "light" in name else S.HEAVY
    lost_with_one = load / 2 if "fails" in name else max(0.0, load - S.RATING)
    hours = R.HOURS * (both + (one if lost_with_one else 0.0))
    mwh = R.HOURS * (both * load + one * lost_with_one)
    # A shortfall begins with the first outage, or only with the second.
    begins = 2 * (1 - q) ** 2 if lost_with_one else 2 * q * (1 - q)
    assert (hours, mwh, begins) == pytest.approx(S.EXPECTED[name])


def test_a_tie_that_fails_sometimes_lies_between():
    """The chance of a failed changeover mixes the two positions; at 0 and 1
    it is one of them. The open tie loses 351 times the hours at 45 %."""
    closes, fails = (S.EXPECTED[f"tie {w}, light"][0] for w in ("closes", "fails"))
    assert fails / closes == pytest.approx(351.4, abs=0.1)

    def cut(up):
        return S.tie_cut(S.LIGHT, up[2])(up[:2])

    # As its own element: the tie is unable to close 1 % of the time.
    tie = R.Element.of("tie", 0.01, 1.0)
    mixed = R.still((*S.TRANSFORMERS, tie), cut)["probability"] * R.HOURS
    assert mixed == pytest.approx(0.99 * closes + 0.01 * fails)


def test_a_shared_cause_ends_the_second_transformers_use():
    members, shared = R.share_cause("both", S.TRANSFORMERS, S.TRANSFORMER_BETA)
    got = _per_year(R.still((*members, shared), S.parallel_cut(S.LIGHT, True)))
    assert got == pytest.approx(S.EXPECTED["parallel, light, shared cause"])
    # 0.1 outages a year of 50 h, plus both out on their own at 0.9 a year.
    q, both = 0.9 * 50 / (8760 + 0.9 * 50), 0.1 * 50 / (8760 + 0.1 * 50)
    assert got[0] == pytest.approx(R.HOURS * (both + (1 - both) * q * q))
    assert got[0] > 18 * S.EXPECTED["parallel, light"][0]


# ── the board with a genset and a battery ──────────────────────────────────


@pytest.mark.parametrize(
    "rule, control, battery",
    [
        ("battery held", False, S.BATTERY),
        ("stated control", True, S.BATTERY),
        ("no battery", False, (0.0, 0.0)),
    ],
)
@pytest.mark.parametrize("board, units", [("board", (S.GENSET,)), ("bare board", ())])
def test_a_battery_relieves_an_overload_only_with_a_control(
    board, units, rule, control, battery
):
    got = R.hourly(
        (*S.BOARD_TRANSFORMERS, *units),
        S.WEEK,
        battery[1],
        S.board_step(control, battery=battery),
    )
    assert tuple(got.values()) == pytest.approx(
        S.EXPECTED[f"{board}, {rule}"], abs=1e-7
    )


def test_the_boards_first_hour_by_hand():
    """One transformer over its rating by 2 MW; none left and the genset up: 2
    MW missing, which the battery covers whatever the rule; none left and the
    genset down: 12 MW missing, 4 covered."""
    elements = (*S.BOARD_TRANSFORMERS, S.GENSET)
    q = S.BOARD_TRANSFORMERS[0].q
    one, none = 2 * q * (1 - q), q * q
    held = R.hourly(elements, 1, S.BATTERY[1], S.board_step(False))
    relieved = R.hourly(elements, 1, S.BATTERY[1], S.board_step(True))
    assert held["mwh"] == pytest.approx(one * 2 + none * 0.05 * 8)
    assert relieved["mwh"] == pytest.approx(none * 0.05 * 8)
    assert held["hours"] == pytest.approx(one + none * 0.05)


# ── networks ───────────────────────────────────────────────────────────────


def _loss(net, unavailable, first, second, *, limits=True, only=None):
    """``(probability that the load is not fully served, mean MW lost)``;
    ``only`` keeps the states with exactly those lines out."""
    total = np.zeros(2)
    a, b = R.supply(first), R.supply(second)
    for up in itertools.product((True, False), repeat=len(unavailable)):
        out = {i for i, u in enumerate(up) if not u}
        if only is not None and out != only:
            continue
        p = math.prod(1 - q if u else q for u, q in zip(up, unavailable))
        for (i, x), (j, y) in itertools.product(a.items(), b.items()):
            if not net.holds(up, i, j, limits):
                total += p * x * y * np.array([1.0, _cut(net, up, i, j, limits)])
    return total


def _cut(net, up, first, second, limits):
    # With limits only for the four buses: RBTS has 20,000 such states.
    if limits and len(net.lines) > 4:
        return math.nan
    return net.cut(up, first, second, limits)


def _four_buses(**kwargs):
    net = R.Net(S.FOUR_BUS_LINES, S.FOUR_BUS_LOAD, (1, 2))
    q = [n * h / (8760 + n * h) for n, h in S.FOUR_BUS_LINE_OUTAGES]
    if kwargs.pop("lines_never_fail", False):
        q = [0.0] * len(q)
    return R.HOURS * _loss(net, q, S.FOUR_BUS_UNITS[1], S.FOUR_BUS_UNITS[2], **kwargs)


def test_four_buses_with_and_without_line_limits():
    """Lines out with every line held to its limit, against the same without
    limits and the same with lines that never fail: three different figures.
    The units may be moved freely, as in the published benchmarks."""
    assert _four_buses() == pytest.approx(S.EXPECTED["four buses"])
    assert _four_buses(limits=False) == pytest.approx(
        S.EXPECTED["four buses, no limits"]
    )
    # 50 MW of load, 3 units of 30: at most one may be out.
    p = (0.05, 0.05, 0.04)
    enough = math.prod(1 - q for q in p) * (1 + sum(q / (1 - q) for q in p))
    alone = _four_buses(lines_never_fail=True)
    assert alone == pytest.approx(S.EXPECTED["four buses, no line outages"])
    assert alone[0] == pytest.approx(R.HOURS * (1 - enough))


def test_a_flow_split_by_hand():
    """All 50 MW from bus 1 over lines 1-3 (0.2) and 1-2-3 (0.4): 33.3 and
    16.7 MW. With 1-2 out it is 50 MW on one line of 40."""
    net = R.Net(S.FOUR_BUS_LINES, S.FOUR_BUS_LOAD, (1, 2))
    everything, without_12 = (True,) * 4, (True, True, False, True)
    lines = [ln for ln, u in zip(net.lines, everything) if u]
    assert net._flows(lines, {1: 50.0, 3: -35.0, 4: -15.0}) == pytest.approx(
        [100 / 3, 50 / 3, 50 / 3, 15.0]
    )
    assert net.holds(everything, 50.0, 0.0)
    assert not net.holds(without_12, 50.0, 0.0)
    assert net.holds(without_12, 50.0, 0.0, limits=False)
    assert net.holds(without_12, 40.0, 10.0)
    # The least cut there: 10 MW with limits, none without.
    assert net.cut(without_12, 50.0, 0.0) == pytest.approx(10.0)
    assert net.cut(without_12, 50.0, 0.0, limits=False) == 0.0
    # Line 3-4 out: bus 4 loses its 15 MW, limits or not.
    assert net.cut((True, True, True, False), 50.0, 0.0) == pytest.approx(15.0)
    assert net.cut((True, True, True, False), 50.0, 0.0, limits=False) == 15.0


def _rbts(q, **kwargs):
    net = R.Net(
        [(n, a, b, x, mw) for n, a, b, _, _, x, mw in RBTS.LINES],
        RBTS.LOAD_AT_BUS,
        (1, 2),
    )
    units = [[(mw, q_) for b, mw, q_ in RBTS.UNITS if b == bus] for bus in (1, 2)]
    return 100 * _loss(net, q, *units, **kwargs)


def test_rbts_with_line_outages_meets_the_published_figures():
    rates = [(n, h) for _, _, _, n, h, _, _ in RBTS.LINES]
    simple = [n * h / 8760 for n, h in rates]
    exact = [n * h / (8760 + n * h) for n, h in rates]

    # Two papers, two readings of a rate; neither figure needs line limits.
    published = _rbts(simple, limits=False)[0]
    assert published == pytest.approx(RBTS.PUBLISHED_LOSS_PCT, rel=1e-5)
    second_pct, second_mw = _rbts(exact, limits=False)
    assert second_pct == pytest.approx(RBTS.PUBLISHED_LOSS_PCT_2, rel=2e-5)
    assert second_mw / 100 == pytest.approx(RBTS.PUBLISHED_CUT_MW_2, abs=5e-6)
    # Line 9 alone cuts off bus 6, whatever the units do.
    assert 100 * simple[8] == pytest.approx(RBTS.PUBLISHED_LINE_9_PCT, rel=1e-6)

    # Without line outages the figure is 12 % lower, with the ratings 3 % higher.
    assert _rbts([0.0] * 9, limits=False)[0] == pytest.approx(0.83416, abs=1e-5)
    assert _rbts(simple)[0] == pytest.approx(
        RBTS.CALCULATED_LOSS_PCT_WITH_RATINGS, abs=1e-6
    )
    # The added states: chiefly one of the two lines 1-3 out, where the other
    # would carry more than its 85 MW.
    added = sum(
        (_rbts(simple, only={i}) - _rbts(simple, only={i}, limits=False))[0]
        for i in (0, 5)
    )
    assert added > 0.5 * (_rbts(simple)[0] - published)


# ── every set of candidates ────────────────────────────────────────────────


@pytest.mark.parametrize("prices, goal, checked, best", S.BEST_SETS)
def test_the_cheapest_set_is_the_best_of_all_thirty(prices, goal, checked, best):
    allowed = S.fault_level_holds if checked else lambda _: True
    assert S.cheapest(prices, goal, allowed) == best


def test_the_candidates_hours_by_hand():
    q = 200 / 8960
    assert S.site_hours((0, 0, 0)) == pytest.approx(8760 * q)
    assert S.site_hours((0, 0, 1)) == pytest.approx(8760 * q * q)
    assert S.site_hours((2, 0, 0)) == pytest.approx(8760 * q * (1 - 0.95**2))
    assert S.site_hours((0, 2, 0)) == pytest.approx(8760 * q * 0.05**2)


def test_one_more_genset_can_break_a_check_that_held():
    """More units never add hours, but they add fault current: a search that
    takes "more is never worse" for the grid checks keeps a forbidden set."""
    for s, g, t in S.SETS:
        for more in ((s + 1, g, t), (s, g + 1, t), (s, g, t + 1)):
            assert S.site_hours(more) <= S.site_hours((s, g, t)) + 1e-12
    assert S.fault_level_holds((2, 0, 0)) and not S.fault_level_holds((3, 0, 0))
    assert S.fault_level_holds((0, 2, 0)) and not S.fault_level_holds((1, 2, 0))
