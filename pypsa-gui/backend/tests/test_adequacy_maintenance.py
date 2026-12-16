"""DC chain issue 15: maintenance windows coupled to failures
(``services/adequacy/maintenance.py``).

Every expected value is a hand literal, never the module's own constants
(GK A plan conditions C6–C9 on issue 15)."""

from __future__ import annotations

import numpy as np
import pytest

from services.adequacy import common_cause as cc
from services.adequacy import maintenance as mt
from services.adequacy import ram, rbd

C = rbd.Component
Q, MTTR, BETA = 0.02, 24.0, 0.1
# The equal pair's hand values (see test_adequacy_common_cause.py).
U_PAIR = 0.0023612972509431396


def _pair(q=Q):
    return rbd.Parallel("N+1", (C("A", q, MTTR, 1.0), C("B", q, MTTR, 1.0)))


def _gas(beta=BETA, members=("A", "B"), name="gas", kind="gas_supply"):
    return cc.CommonCauseGroup(name, kind, members, beta)


# ── C6/C7: maintenance windows ─────────────────────────────────────────────


def _trio():
    return rbd.Parallel("1oo3", tuple(C(n, 0.1, 10.0) for n in "ABX"))


def test_calendar_with_two_overlapping_windows_is_the_hand_figure():
    # 1-of-3 at q = 0.1: A out [0, 100), B out [50, 150). Spans: A alone
    # 50 h, A and B 50 h, B alone 50 h, nobody 8610 h.
    a, ov = mt.calendar_availability(
        _trio(), {"A": [(0, 100)], "B": [(50, 150)]}, support={}
    )
    assert a == pytest.approx((8610 * 0.999 + 100 * 0.99 + 50 * 0.9) / 8760, rel=1e-12)
    # Overlap: alone, the out unit's two others, one at least down with
    # 1 − 0.9² = 0.19 (100 h); with A and B both out, only X counts, 0.1
    # (50 h): a unit already out adds nothing by also failing.
    assert ov == pytest.approx(100 * 0.19 + 50 * 0.1, rel=1e-12)
    o = mt.maintenance_overlap(
        _trio(),
        {"A": [(0, 100)], "B": [(50, 150)]},
        draws=400,
        seed=6,
        hours=2000,
        support={},
    )
    assert o.overlap_h == pytest.approx(24.0, rel=1e-12)
    assert o.mc_overlap_ci[0] <= 24.0 <= o.mc_overlap_ci[1]


def test_year_end_wrap_is_two_windows():
    wrap = mt.calendar_availability(_trio(), {"A": [(8700, 8760), (0, 40)]}, support={})
    plain = mt.calendar_availability(_trio(), {"A": [(0, 100)]}, support={})
    assert wrap == pytest.approx(plain, rel=1e-12)


@pytest.mark.parametrize(
    "windows, match",
    [
        ({"Z": [(0, 5)]}, "window for Z, not in the diagram"),
        ({"A": [(5, 5)]}, r"A: window \(5, 5\)"),
        ({"A": [(-1, 5)]}, r"A: window \(-1, 5\)"),
        ({"A": [(8700, 8800)]}, "two windows"),
        ({"A": [(0.5, 5)]}, "whole hours"),
        ({"A": [(0, 10), (5, 20)]}, r"\(5, 20\) overlaps another of its windows"),
    ],
)
def test_bad_windows_are_refused(windows, match):
    with pytest.raises(mt.MaintenanceError, match=match):
        mt.calendar_availability(_trio(), windows, support={})


def test_standby_member_window_is_refused():
    sb = rbd.Series("s", (rbd.Standby("sb", C("A", Q, MTTR), C("B", Q, MTTR)),))
    with pytest.raises(mt.MaintenanceError, match="A is in a standby block"):
        mt.calendar_availability(sb, {"A": [(0, 5)]}, support={})
    beside = rbd.Parallel(
        "p", (C("X", Q, MTTR), rbd.Standby("sb", C("A", Q, MTTR), C("B", Q, MTTR)))
    )
    with pytest.raises(
        mt.MaintenanceError, match=r"standby block members \['A', 'B'\]"
    ):
        mt.calendar_availability(beside, {"X": [(0, 5)]}, support={})


def test_windows_and_planned_hours_on_one_member_are_refused():
    support = {
        "A": ram.Support(planned_hours_per_year=48.0, planned_events_per_year=1.0)
    }
    with pytest.raises(
        mt.MaintenanceError, match="A: it has dated windows AND 48.0 h/yr"
    ):
        mt.calendar_availability(_trio(), {"A": [(0, 48)]}, support=support)
    # Planned hours on a member without windows are ram.py's, not refused.
    mt.calendar_availability(_trio(), {"B": [(0, 48)]}, support=support)


def test_no_windows_is_the_steady_state():
    a, ov = mt.calendar_availability(_pair(), {}, [_gas()], support={})
    assert a == pytest.approx(1 - U_PAIR, rel=1e-12) and ov == 0.0


# ── C8: failure during maintenance, counted ────────────────────────────────


def test_failure_during_maintenance_is_counted():
    # A out [0, 720): B (its redundant set) is down by its own or the gas
    # event with 1 − (1 − q_cc)(1 − q′) = 0.0200359986775996, so the
    # overlap is 720 × that = 14.425919047871743 h, all of them shortfall.
    o = mt.maintenance_overlap(
        _pair(), {"A": [(0, 720)]}, [_gas()], draws=200, seed=2, support={}
    )
    assert o.overlap_h == pytest.approx(14.425919047871743, rel=1e-12)
    assert o.mc_overlap_ci[0] <= 14.425919047871743 <= o.mc_overlap_ci[1]
    assert o.mc_shortfall_ci[0] <= 14.425919047871743 <= o.mc_shortfall_ci[1]
    assert o.mc_overlap_h > 0 and o.maintenance_h == 720
    assert o.availability == pytest.approx(
        (8040 * (1 - U_PAIR) + 720 * 0.9799640013224004) / 8760, rel=1e-12
    )
    assert abs(o.mc_availability - o.availability) < 1e-3


def test_overlap_is_not_shortfall_when_a_third_leg_carries():
    # 1-of-3: A out, B down is an overlap hour but X still carries.
    o = mt.maintenance_overlap(
        _trio(), {"A": [(0, 2000)]}, draws=100, seed=4, hours=4000, support={}
    )
    assert o.overlap_h == pytest.approx(2000 * 0.19, rel=1e-12)
    assert o.mc_overlap_ci[0] <= 380.0 <= o.mc_overlap_ci[1]
    assert o.mc_shortfall_ci[0] <= 2000 * 0.01 <= o.mc_shortfall_ci[1]


def test_redundant_sets_come_from_the_tree():
    tree = rbd.Series(
        "site",
        (
            C("bus", Q, MTTR),
            rbd.Parallel(
                "p",
                (
                    rbd.Series("leg1", (C("A", Q, MTTR), C("T1", Q, MTTR))),
                    C("B", Q, MTTR),
                ),
            ),
        ),
    )
    red = mt.redundant_sets(tree)
    assert red["A"] == red["T1"] == {"B"}
    assert red["B"] == {"A", "T1"}
    assert red["bus"] == frozenset()


# ── C9: placement ──────────────────────────────────────────────────────────


def test_place_maintenance_avoids_stress_and_never_overlaps():
    stress = np.ones(8760)
    stress[:4000] = 5.0  # a stress season
    stress[6000:6168] = 0.1  # the quietest week
    b = rbd.Series("s", (_pair(), C("C", Q, MTTR)))
    placed = mt.place_maintenance(b, {"A": 336, "B": 168, "C": 168}, stress)
    # A (longest, first) takes the 336 h holding the quiet week; B, A's
    # redundant leg, the first clear week after the season; C (alone in
    # series) the cheapest week.
    assert placed == {"A": (5880, 6216), "B": (4032, 4200), "C": (6048, 6216)}


def test_place_maintenance_keeps_a_group_apart():
    b = rbd.Series("s", (C("A", Q, MTTR), C("B", Q, MTTR)))  # no redundancy
    stress = np.arange(1000, dtype=float)
    free = mt.place_maintenance(b, {"A": 100, "B": 100}, stress, step_h=100)
    assert free == {"A": (0, 100), "B": (0, 100)}
    apart = mt.place_maintenance(b, {"A": 100, "B": 100}, stress, [_gas()], step_h=100)
    assert apart == {"A": (0, 100), "B": (100, 200)}


def test_place_maintenance_takes_the_cheapest_week():
    stress = np.arange(8760, dtype=float)[::-1]
    assert mt.place_maintenance(_pair(), {"A": 168}, stress) == {"A": (8568, 8736)}


def test_place_maintenance_refuses_what_cannot_fit():
    with pytest.raises(mt.MaintenanceError, match=r"B: no 6 h window clear of \['A'\]"):
        mt.place_maintenance(_pair(), {"A": 6, "B": 6}, np.ones(10), step_h=1)
    for bad in ({"A": 0}, {"A": 11}, {"A": 2.5}, {"A": True}):
        with pytest.raises(mt.MaintenanceError, match="duration"):
            mt.place_maintenance(_pair(), bad, np.ones(10))
    with pytest.raises(mt.MaintenanceError, match="Z: not in the diagram"):
        mt.place_maintenance(_pair(), {"Z": 1}, np.ones(10))
    with pytest.raises(mt.MaintenanceError, match="stress"):
        mt.place_maintenance(_pair(), {"A": 1}, [1.0, float("nan")])
    with pytest.raises(mt.MaintenanceError, match="step"):
        mt.place_maintenance(_pair(), {"A": 1}, np.ones(10), step_h=0)


def test_hours_may_be_a_float():
    a, ov = mt.calendar_availability(
        _trio(), {"A": [(0, 100)]}, hours=2000.0, support={}
    )
    assert ov == pytest.approx(100 * 0.19, rel=1e-12)
    o = mt.maintenance_overlap(
        _trio(), {"A": [(0, 100)]}, hours=200.0, draws=4, support={}
    )
    assert o.hours == 200 and o.maintenance_h == 100


@pytest.mark.parametrize("span", [(True, 5), (0, True)])
def test_window_ends_may_not_be_booleans(span):
    with pytest.raises(mt.MaintenanceError, match="whole hours"):
        mt.calendar_availability(_trio(), {"A": [span]}, support={})


def test_zero_planned_hours_beside_a_window_is_allowed():
    support = {"A": ram.Support()}
    a, _ = mt.calendar_availability(_trio(), {"A": [(0, 48)]}, support=support)
    assert a == pytest.approx((8712 * 0.999 + 48 * 0.99) / 8760, rel=1e-12)


def test_place_maintenance_validates_its_groups():
    with pytest.raises(
        cc.CommonCauseError, match="“Z” in group .* is not in the diagram"
    ):
        mt.place_maintenance(_pair(), {"A": 1}, np.ones(10), [_gas(members=("A", "Z"))])


@pytest.mark.parametrize("stress", [np.ones((2, 5)), np.array([])])
def test_stress_must_be_one_non_empty_series(stress):
    with pytest.raises(mt.MaintenanceError, match="stress must be"):
        mt.place_maintenance(_pair(), {"A": 1}, stress)


@pytest.mark.parametrize("step", [True, 1.5])
def test_step_must_be_a_whole_number(step):
    with pytest.raises(mt.MaintenanceError, match="step"):
        mt.place_maintenance(_pair(), {"A": 1}, np.ones(10), step_h=step)


def test_a_window_may_fill_the_horizon_and_windows_may_touch():
    assert mt.place_maintenance(_pair(), {"A": 10}, np.ones(10)) == {"A": (0, 10)}
    # A takes the cheap half first; B, its redundant leg, ends where A starts.
    stress = np.array([2.0] * 5 + [1.0] * 5)
    assert mt.place_maintenance(_pair(), {"A": 5, "B": 5}, stress, step_h=5) == {
        "A": (5, 10),
        "B": (0, 5),
    }


def test_redundancy_is_symmetric_in_nested_blocks():
    nested = rbd.Parallel(
        "outer",
        (C("A", Q, MTTR), rbd.Parallel("inner", (C("B", Q, MTTR), C("C", Q, MTTR)))),
    )
    red = mt.redundant_sets(nested)
    assert red == {"A": {"B", "C"}, "B": {"A", "C"}, "C": {"A", "B"}}
    # B's window is kept clear of A's too, not only of C's.
    placed = mt.place_maintenance(
        nested, {"A": 200, "B": 100}, np.ones(1000), step_h=100
    )
    assert placed == {"A": (0, 200), "B": (200, 300)}
    # And A failing while B is out counts: B's exposure is {A, C}.
    _, ov = mt.calendar_availability(nested, {"B": [(0, 100)]}, support={})
    assert ov == pytest.approx(100 * (1 - (1 - Q) ** 2), rel=1e-12)


# ── GK A @96650857 on #2359 ────────────────────────────────────────────────


def _two_by_two():
    def leg(x):
        return rbd.Parallel(x, (C(f"{x}1", Q, MTTR), C(f"{x}2", Q, MTTR)))

    return rbd.Parallel("2N", (leg("A"), leg("B")))


def test_redundant_sets_are_the_union_over_every_ancestor():
    red = mt.redundant_sets(_two_by_two())
    assert red["A1"] == {"A2", "B1", "B2"}
    assert red["B2"] == {"A1", "A2", "B1"}
    # A1 and B1 are never placed together: the outer 2N block holds them apart.
    placed = mt.place_maintenance(
        _two_by_two(), {"A1": 100, "B1": 100}, np.ones(1000), step_h=100
    )
    assert placed == {"A1": (0, 100), "B1": (100, 200)}
    # B1 failing while A1 is out counts: A1's exposure is {A2, B1, B2}.
    _, ov = mt.calendar_availability(_two_by_two(), {"A1": [(0, 100)]}, support={})
    assert ov == pytest.approx(100 * (1 - (1 - Q) ** 3), rel=1e-12)


def test_support_is_required_and_none_is_refused():
    with pytest.raises(TypeError, match="support"):
        mt.calendar_availability(_trio(), {"A": [(0, 48)]})
    with pytest.raises(TypeError, match="support"):
        mt.maintenance_overlap(_trio(), {"A": [(0, 48)]}, draws=4)
    with pytest.raises(mt.MaintenanceError, match="pass {} to assert"):
        mt.calendar_availability(_trio(), {"A": [(0, 48)]}, support=None)


def test_a_rival_starting_in_the_last_hour_of_a_window_still_overlaps():
    # A takes (100, 201); B's only other start, 0, ends at 101 and so shares
    # hour 100 with A: B is refused, not placed one hour into A's window.
    stress = np.full(300, 10.0)
    stress[100:200] = 0.0
    with pytest.raises(
        mt.MaintenanceError, match=r"B: no 101 h window clear of \['A'\]"
    ):
        mt.place_maintenance(_pair(), {"A": 101, "B": 101}, stress, step_h=100)


def test_place_maintenance_refuses_standby_and_not_credited_members():
    sb = rbd.Series("s", (rbd.Standby("sb", C("A", Q, MTTR), C("B", Q, MTTR)),))
    with pytest.raises(mt.MaintenanceError, match="A is in a standby block"):
        mt.place_maintenance(sb, {"A": 5}, np.ones(10), step_h=1)
    model = rbd.RBDModel(root=_pair(), not_credited=({"name": "G", "note": "no data"},))
    with pytest.raises(mt.MaintenanceError, match="G is not credited"):
        mt.place_maintenance(model, {"G": 5}, np.ones(10), step_h=1)


def test_durations_are_checked_before_they_are_sorted():
    with pytest.raises(mt.MaintenanceError, match="duration"):
        mt.place_maintenance(_pair(), {"A": 2, "B": "x"}, np.ones(10), step_h=1)


@pytest.mark.parametrize("hours", [2000.5, 0, -1, True, "2000"])
def test_a_non_integral_horizon_is_refused(hours):
    with pytest.raises(mt.MaintenanceError, match="horizon"):
        mt.calendar_availability(_trio(), {"A": [(0, 1)]}, hours=hours, support={})
