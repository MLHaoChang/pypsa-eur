"""DC chain issue 15: common-cause groups (beta factor) and maintenance
windows coupled to failures (``services/adequacy/common_cause.py``).

Every expected value is a hand literal or a pin of master's output, never
the module's own constants (GK A plan conditions C1–C10 on issue 15)."""

from __future__ import annotations

import hashlib

import numpy as np
import pytest

from services.adequacy import common_cause as cc
from services.adequacy import copt, mc, ram, rbd

C = rbd.Component
Q, MTTR, BETA = 0.02, 24.0, 0.1

# Hand values for an equal pair (q = 0.02, MTTR = 24 h, β = 0.1):
# λ = q / (MTTR·(1 − q)); q′ = (1−β)λ·MTTR / (1 + (1−β)λ·MTTR);
# q_cc = βλ·MTTR / (1 + βλ·MTTR); U = 1 − (1 − q_cc)(1 − q′²).
Q_IND = 0.018036072144288578
Q_CC = 0.0020366598778004076
U_PAIR = 0.0023612972509431396


def _sha(a) -> str:
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()[:16]


def _pair(q=Q):
    return rbd.Parallel("N+1", (C("A", q, MTTR, 1.0), C("B", q, MTTR, 1.0)))


def _gas(beta=BETA, members=("A", "B"), name="gas", kind="gas_supply"):
    return cc.CommonCauseGroup(name, kind, members, beta)


def _units(n=2, q=Q):
    names = "ABCDEFGH"
    return tuple(copt.CoptUnit(names[i], 10.0, q, mttr_hours=MTTR) for i in range(n))


def _fleet(H=8760, units=None):
    return mc.MCInputs(
        units=units or _units(),
        residual=np.full(H, 10.0),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
    )


# ── C1: no groups is master, bit for bit ───────────────────────────────────


def test_rbd_without_groups_is_masters_output():
    # Literals recorded from master 0fee749d on this exact call.
    pair = _pair(q=0.2)
    assert _sha(rbd.simulate(pair, hours=500, draws=20, seed=3)) == "2451c27d0fc2f7fa"
    x = rbd.cross_check(pair, hours=500, draws=20, seed=3)
    assert (x.mc_mean, x.mc_sem) == (0.9441, 0.010373523991392703)


def test_mc_without_groups_is_masters_output():
    units = _units()
    assert _sha(mc.sample_capacity(units, 300, 8, 11)) == "45df83929214f086"
    assert _sha(mc.sample_unit_states(units, 300, 8, 11)) == "26179e8c988d024b"
    lole, eue = mc.simulate(_fleet(H=2000), draws=20, seed=5)
    assert (float(lole.sum()), float(eue.sum())) == (43.0, 430.0)
    assert _sha(lole) == "495c78200b9e551c"


def test_group_streams_leave_every_units_own_stream_alone():
    units = _units(3, q=0.2)
    alone = mc.sample_unit_states(units, 400, 6, 7)
    ev = cc.SharedEvent("gas", 0.3, 24.0, (0, 1))
    shared = mc.sample_unit_states(units, 400, 6, 7, common_cause=(ev,))
    assert np.array_equal(shared[2], alone[2])  # not a member: untouched
    for i in (0, 1):  # a member is its own path AND the event's
        assert not (shared[i] & ~alone[i]).any()
        assert (alone[i] & ~shared[i]).any()
    # The event's path is the same for both members.
    assert np.array_equal(shared[0] | alone[0] != alone[0], np.zeros_like(alone[0]))
    down_by_event = alone[0] & ~shared[0]
    assert not (down_by_event & shared[1]).any()


def test_template_pins_are_untouched():
    # The BoP pins live in tests/test_adequacy_bop.py; this module adds no
    # default group, so with groups=() the closed form is rbd's.
    b = _pair()
    assert cc.availability(b) == rbd.availability(b) == pytest.approx(0.9996)


# ── C2/C3: the closed form ─────────────────────────────────────────────────


def test_group_lowers_n_plus_1_availability_as_beta_factor_predicts():
    got = cc.availability(_pair(), [_gas()])
    assert 1 - got == pytest.approx(U_PAIR, rel=1e-12)
    # Textbook first order, U ≈ q′² + β·q = 0.000325 + 0.002.
    assert 1 - got == pytest.approx(0.002325, rel=0.02)
    assert rbd.availability(_pair()) == pytest.approx(0.9996)  # N+1 without


def test_split_gives_the_hand_rates():
    tree, (ev,) = cc.split_tree(_pair(), [_gas()])
    assert [c.q for c in rbd.components(tree)] == pytest.approx([Q_IND, Q_IND])
    assert ev.q == pytest.approx(Q_CC, rel=1e-12)
    assert ev.mttr_hours == 24.0 and ev.members == ("A", "B")


def test_unequal_members_use_the_mean_rate():
    b = rbd.Parallel("p", (C("A", 0.01, 10.0), C("B", 0.03, 30.0)))
    _, (ev,) = cc.split_tree(b, [_gas()])
    # λ_A = 0.01/9.9, λ_B = 0.03/29.1; λ_cc = 0.1·mean = 1.0205e-4 /h;
    # MTTR = 20 h; q_cc = λ_cc·20 / (1 + λ_cc·20).
    assert ev.mttr_hours == 20.0
    lam_cc = 0.1 * (0.01 / 9.9 + 0.03 / 29.1) / 2
    assert ev.q == pytest.approx(lam_cc * 20 / (1 + lam_cc * 20), rel=1e-12)
    assert ev.q == pytest.approx(0.0020369, rel=1e-4)


def test_beta_zero_is_the_independent_diagram():
    assert cc.availability(_pair(), [_gas(beta=0.0)]) == pytest.approx(0.9996)


def test_pivot_is_exact_for_a_group_inside_a_2_of_3():
    # 2-of-3 where only A and B share a cause: brute force over 16 states
    # with the hand q′ and q_cc above; X is independent at q = 0.05.
    b = rbd.KofN("2oo3", (C("A", Q, MTTR), C("B", Q, MTTR), C("X", 0.05, 10.0)), k=2)
    up = 0.0
    for e in (True, False):
        for a in (True, False):
            for bb in (True, False):
                for x in (True, False):
                    p = (1 - Q_CC if e else Q_CC) * (1 - Q_IND if a else Q_IND)
                    p *= (1 - Q_IND if bb else Q_IND) * (0.95 if x else 0.05)
                    if (a and e) + (bb and e) + x >= 2:
                        up += p
    assert cc.availability(b, [_gas()]) == pytest.approx(up, rel=1e-12)


def test_series_pair_hardly_changes():
    b = rbd.Series("chain", (C("A", Q, MTTR), C("B", Q, MTTR)))
    assert cc.availability(b, [_gas()]) == pytest.approx(0.9604, rel=2e-3)
    assert cc.availability(b, [_gas()]) > 0.9604


# ── C4: validation fails closed by name ────────────────────────────────────


@pytest.mark.parametrize(
    "groups, match",
    [
        ([_gas(members=("A", "Z"))], "Z is not in the diagram"),
        ([_gas(members=("A",))], "two or more"),
        ([_gas(members=("A", "A"))], "two or more"),
        (
            [_gas(), _gas(name="gas2", kind="shared_cooling")],
            "A is in groups gas and gas2",
        ),
        ([_gas(beta=1.0)], r"\[0, 1\)"),
        ([_gas(beta=-0.1)], r"\[0, 1\)"),
        ([_gas(beta=float("nan"))], r"\[0, 1\)"),
        ([_gas(beta=float("inf"))], r"\[0, 1\)"),
        ([_gas(beta=True)], r"\[0, 1\)"),
        ([_gas(kind="lightning")], "kind lightning"),
        ([_gas(), _gas()], "name used twice"),
        (["gas"], "not a CommonCauseGroup"),
    ],
)
def test_bad_groups_are_refused(groups, match):
    with pytest.raises(cc.CommonCauseError, match=match):
        cc.availability(_pair(), groups)


def test_standby_member_is_refused():
    sb = rbd.Series("s", (rbd.Standby("sb", C("A", Q, MTTR), C("B", Q, MTTR)),))
    with pytest.raises(cc.CommonCauseError, match="A is in a standby block"):
        cc.availability(sb, [_gas()])


def test_unknown_reliability_member_is_refused():
    dead = rbd.Parallel("p", (C("A", 1.0, MTTR), C("B", Q, MTTR)))
    with pytest.raises(cc.CommonCauseError, match="A has unknown reliability"):
        cc.availability(dead, [_gas()])


def test_more_than_ten_groups_are_refused():
    comps = tuple(C(f"u{i}", Q, MTTR) for i in range(22))
    groups = [
        _gas(members=(f"u{2 * i}", f"u{2 * i + 1}"), name=f"g{i}") for i in range(11)
    ]
    with pytest.raises(cc.CommonCauseError, match="11 common-cause groups; at most 10"):
        cc.availability(rbd.Parallel("p", comps), groups)


def test_not_credited_member_is_refused():
    model = rbd.RBDModel(
        root=rbd.Series("site", (_pair(),)),
        not_credited=(
            {
                "name": "C",
                "component": "Generator",
                "capacity_mw": 1.0,
                "note": "variable output: no firm credit",
            },
        ),
    )
    with pytest.raises(
        cc.CommonCauseError, match=r"C is not credited in the model \(variable"
    ):
        cc.availability(model, [_gas(members=("A", "C"))])
    assert cc.availability(model, [_gas()]) == pytest.approx(1 - U_PAIR, rel=1e-12)


def test_member_with_outages_in_p_max_pu_is_refused():
    a, b = _units()
    inputs = _fleet(
        units=(
            a,
            copt.CoptUnit(
                "B", 10.0, 0.0, mttr_hours=MTTR, outages_in_availability=True
            ),
        )
    )
    with pytest.raises(cc.CommonCauseError, match="B has its outages inside p_max_pu"):
        cc.mc_inputs(inputs, [_gas()])


def test_duplicate_unit_names_are_refused():
    u = _units()[0]
    with pytest.raises(cc.CommonCauseError, match="unit name A is not unique"):
        cc.mc_inputs(_fleet(units=(u, u)), [_gas()])


def test_mc_refuses_bad_member_indices():
    units = _units()
    with pytest.raises(ValueError, match="member index 7 is not a unit"):
        mc.sample_capacity(
            units, 10, 2, 0, common_cause=(cc.SharedEvent("g", 0.1, 5, (0, 7)),)
        )
    two = (cc.SharedEvent("g", 0.1, 5, (0, 1)), cc.SharedEvent("h", 0.1, 5, (1,)))
    with pytest.raises(ValueError, match="unit B is in more than one"):
        mc.sample_unit_states(units, 10, 2, 0, common_cause=two)


def test_rbd_paths_refuse_unknown_names_and_misshaped_masks():
    with pytest.raises(ValueError, match="not components"):
        rbd.component_paths(
            _pair(),
            hours=10,
            draws=2,
            shocks=(cc.SharedEvent("g", 0.1, 5, ("A", "Z")),),
        )
    with pytest.raises(ValueError, match="Z is not a component"):
        rbd.system_paths(
            _pair(), hours=10, draws=2, planned_down={"Z": np.zeros(10, bool)}
        )
    with pytest.raises(ValueError, match="shape"):
        rbd.system_paths(
            _pair(), hours=10, draws=2, planned_down={"A": np.zeros(9, bool)}
        )


# ── C5: one group, both engines, closed form inside both bands ─────────────


def test_two_unit_case_matches_closed_form_in_both_engines():
    # Tolerance: each engine's 95 % normal band, mean ± 1.96·SE over its
    # draws (mc._mean_ci). Both run a fixed 200 draws (no adaptive stop) at
    # a pinned seed; the same group, resolved by name, drives both.
    group = [_gas()]
    x = cc.cross_check(_pair(), group, hours=8760, draws=200, seed=1)
    assert x.mc_ci[0] <= 1 - U_PAIR <= x.mc_ci[1]
    assert x.mc_ci[1] < 0.9996  # the band excludes the independent pair

    lole, _ = mc.simulate(cc.mc_inputs(_fleet(), group), draws=200, seed=5)
    _, (lo, hi), _ = mc._mean_ci(lole / 8760)
    assert lo <= U_PAIR <= hi
    assert lo > 0.0004  # and the independent LOLP q² = 0.0004 is below it


def test_shared_event_takes_a_zero_rate_member_down():
    units = (
        copt.CoptUnit("A", 10.0, 0.0, mttr_hours=MTTR),
        copt.CoptUnit("B", 10.0, Q, mttr_hours=MTTR),
    )
    ev = cc.SharedEvent("gas", 0.3, 24.0, (0, 1))
    s = mc.sample_unit_states(units, 2000, 4, 2, common_cause=(ev,))
    assert not s[0].all()
    assert not (s[1] & ~s[0]).any()  # B is never up while the event holds A down
    cap = mc.sample_capacity(units, 2000, 4, 2, common_cause=(ev,))
    assert np.array_equal((s * 10.0).sum(0), cap)


# ── C6/C7: maintenance windows ─────────────────────────────────────────────


def _trio():
    return rbd.Parallel("1oo3", tuple(C(n, 0.1, 10.0) for n in "ABX"))


def test_calendar_with_two_overlapping_windows_is_the_hand_figure():
    # 1-of-3 at q = 0.1: A out [0, 100), B out [50, 150). Spans: A alone
    # 50 h, A and B 50 h, B alone 50 h, nobody 8610 h.
    a, ov = cc.calendar_availability(_trio(), {"A": [(0, 100)], "B": [(50, 150)]})
    assert a == pytest.approx((8610 * 0.999 + 100 * 0.99 + 50 * 0.9) / 8760, rel=1e-12)
    # Overlap: alone, the out unit's two others, one at least down with
    # 1 − 0.9² = 0.19 (100 h); with A and B both out, only X counts, 0.1
    # (50 h): a unit already out adds nothing by also failing.
    assert ov == pytest.approx(100 * 0.19 + 50 * 0.1, rel=1e-12)
    o = cc.maintenance_overlap(
        _trio(), {"A": [(0, 100)], "B": [(50, 150)]}, draws=400, seed=6, hours=2000
    )
    assert o.overlap_h == pytest.approx(24.0, rel=1e-12)
    assert o.mc_overlap_ci[0] <= 24.0 <= o.mc_overlap_ci[1]


def test_year_end_wrap_is_two_windows():
    wrap = cc.calendar_availability(_trio(), {"A": [(8700, 8760), (0, 40)]})
    plain = cc.calendar_availability(_trio(), {"A": [(0, 100)]})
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
    with pytest.raises(cc.CommonCauseError, match=match):
        cc.calendar_availability(_trio(), windows)


def test_standby_member_window_is_refused():
    sb = rbd.Series("s", (rbd.Standby("sb", C("A", Q, MTTR), C("B", Q, MTTR)),))
    with pytest.raises(cc.CommonCauseError, match="A is in a standby block"):
        cc.calendar_availability(sb, {"A": [(0, 5)]})
    beside = rbd.Parallel(
        "p", (C("X", Q, MTTR), rbd.Standby("sb", C("A", Q, MTTR), C("B", Q, MTTR)))
    )
    with pytest.raises(
        cc.CommonCauseError, match=r"standby block members \['A', 'B'\]"
    ):
        cc.calendar_availability(beside, {"X": [(0, 5)]})


def test_windows_and_planned_hours_on_one_member_are_refused():
    support = {
        "A": ram.Support(planned_hours_per_year=48.0, planned_events_per_year=1.0)
    }
    with pytest.raises(
        cc.CommonCauseError, match="A: it has dated windows AND 48.0 h/yr"
    ):
        cc.calendar_availability(_trio(), {"A": [(0, 48)]}, support=support)
    # Planned hours on a member without windows are ram.py's, not refused.
    cc.calendar_availability(_trio(), {"B": [(0, 48)]}, support=support)


def test_no_windows_is_the_steady_state():
    a, ov = cc.calendar_availability(_pair(), {}, [_gas()])
    assert a == pytest.approx(1 - U_PAIR, rel=1e-12) and ov == 0.0


# ── C8: failure during maintenance, counted ────────────────────────────────


def test_failure_during_maintenance_is_counted():
    # A out [0, 720): B (its redundant set) is down by its own or the gas
    # event with 1 − (1 − q_cc)(1 − q′) = 0.0200359986775996, so the
    # overlap is 720 × that = 14.425919047871743 h, all of them shortfall.
    o = cc.maintenance_overlap(_pair(), {"A": [(0, 720)]}, [_gas()], draws=200, seed=2)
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
    o = cc.maintenance_overlap(
        _trio(), {"A": [(0, 2000)]}, draws=100, seed=4, hours=4000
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
    red = cc.redundant_sets(tree)
    assert red["A"] == red["T1"] == {"B"}
    assert red["B"] == {"A", "T1"}
    assert red["bus"] == frozenset()


# ── C9: placement ──────────────────────────────────────────────────────────


def test_place_maintenance_avoids_stress_and_never_overlaps():
    stress = np.ones(8760)
    stress[:4000] = 5.0  # a stress season
    stress[6000:6168] = 0.1  # the quietest week
    b = rbd.Series("s", (_pair(), C("C", Q, MTTR)))
    placed = cc.place_maintenance(b, {"A": 336, "B": 168, "C": 168}, stress)
    # A (longest, first) takes the 336 h holding the quiet week; B, A's
    # redundant leg, the first clear week after the season; C (alone in
    # series) the cheapest week.
    assert placed == {"A": (5880, 6216), "B": (4032, 4200), "C": (6048, 6216)}


def test_place_maintenance_keeps_a_group_apart():
    b = rbd.Series("s", (C("A", Q, MTTR), C("B", Q, MTTR)))  # no redundancy
    stress = np.arange(1000, dtype=float)
    free = cc.place_maintenance(b, {"A": 100, "B": 100}, stress, step_h=100)
    assert free == {"A": (0, 100), "B": (0, 100)}
    apart = cc.place_maintenance(b, {"A": 100, "B": 100}, stress, [_gas()], step_h=100)
    assert apart == {"A": (0, 100), "B": (100, 200)}


def test_place_maintenance_takes_the_cheapest_week():
    stress = np.arange(8760, dtype=float)[::-1]
    assert cc.place_maintenance(_pair(), {"A": 168}, stress) == {"A": (8568, 8736)}


def test_place_maintenance_refuses_what_cannot_fit():
    with pytest.raises(cc.CommonCauseError, match=r"B: no 6 h window clear of \['A'\]"):
        cc.place_maintenance(_pair(), {"A": 6, "B": 6}, np.ones(10), step_h=1)
    for bad in ({"A": 0}, {"A": 11}, {"A": 2.5}, {"A": True}):
        with pytest.raises(cc.CommonCauseError, match="duration"):
            cc.place_maintenance(_pair(), bad, np.ones(10))
    with pytest.raises(cc.CommonCauseError, match="Z: not in the diagram"):
        cc.place_maintenance(_pair(), {"Z": 1}, np.ones(10))
    with pytest.raises(cc.CommonCauseError, match="stress"):
        cc.place_maintenance(_pair(), {"A": 1}, [1.0, float("nan")])
    with pytest.raises(cc.CommonCauseError, match="step"):
        cc.place_maintenance(_pair(), {"A": 1}, np.ones(10), step_h=0)


# ── Edges the mutation run found untested ─────────────────────────────────


def test_groups_and_shocks_may_be_generators():
    want = 1 - U_PAIR
    assert cc.availability(_pair(), (g for g in [_gas()])) == pytest.approx(
        want, rel=1e-12
    )
    tree, events = cc.split_tree(_pair(), [_gas()])
    a = rbd.component_paths(tree, hours=300, draws=4, seed=1, shocks=events)[0]
    b = rbd.component_paths(tree, hours=300, draws=4, seed=1, shocks=iter(events))[0]
    assert all(np.array_equal(a[k], b[k]) for k in a)
    ev = cc.SharedEvent("gas", 0.3, 24.0, (0, 1))
    units = _units(q=0.2)
    assert np.array_equal(
        mc.sample_capacity(units, 300, 4, 2, common_cause=(ev,)),
        mc.sample_capacity(units, 300, 4, 2, common_cause=iter([ev])),
    )


def test_exactly_ten_groups_are_allowed():
    comps = tuple(C(f"u{i}", Q, MTTR) for i in range(20))
    groups = [
        _gas(members=(f"u{2 * i}", f"u{2 * i + 1}"), name=f"g{i}") for i in range(10)
    ]
    assert 0.0 < cc.availability(rbd.Parallel("p", comps), groups) <= 1.0


@pytest.mark.parametrize("beta", [False, "0.1"])
def test_beta_must_be_a_real_number(beta):
    with pytest.raises(cc.CommonCauseError, match=r"beta .* must be in \[0, 1\)"):
        cc.availability(_pair(), [_gas(beta=beta)])


def test_mc_inputs_scales_members_only():
    units = _units(3)
    out = cc.mc_inputs(_fleet(units=units), [_gas()])
    assert [u.q for u in out.units] == pytest.approx([Q_IND, Q_IND, Q])
    assert out.common_cause[0].members == (0, 1)
    assert out.common_cause[0].q == pytest.approx(Q_CC, rel=1e-12)


def test_hours_may_be_a_float():
    a, ov = cc.calendar_availability(_trio(), {"A": [(0, 100)]}, hours=2000.0)
    assert ov == pytest.approx(100 * 0.19, rel=1e-12)
    o = cc.maintenance_overlap(_trio(), {"A": [(0, 100)]}, hours=200.0, draws=4)
    assert o.hours == 200 and o.maintenance_h == 100


@pytest.mark.parametrize("span", [(True, 5), (0, True)])
def test_window_ends_may_not_be_booleans(span):
    with pytest.raises(cc.CommonCauseError, match="whole hours"):
        cc.calendar_availability(_trio(), {"A": [span]})


def test_zero_planned_hours_beside_a_window_is_allowed():
    support = {"A": ram.Support()}
    a, _ = cc.calendar_availability(_trio(), {"A": [(0, 48)]}, support=support)
    assert a == pytest.approx((8712 * 0.999 + 48 * 0.99) / 8760, rel=1e-12)


def test_place_maintenance_validates_its_groups():
    with pytest.raises(cc.CommonCauseError, match="Z is not in the diagram"):
        cc.place_maintenance(_pair(), {"A": 1}, np.ones(10), [_gas(members=("A", "Z"))])


@pytest.mark.parametrize("stress", [np.ones((2, 5)), np.array([])])
def test_stress_must_be_one_non_empty_series(stress):
    with pytest.raises(cc.CommonCauseError, match="stress must be"):
        cc.place_maintenance(_pair(), {"A": 1}, stress)


@pytest.mark.parametrize("step", [True, 1.5])
def test_step_must_be_a_whole_number(step):
    with pytest.raises(cc.CommonCauseError, match="step"):
        cc.place_maintenance(_pair(), {"A": 1}, np.ones(10), step_h=step)


def test_a_window_may_fill_the_horizon_and_windows_may_touch():
    assert cc.place_maintenance(_pair(), {"A": 10}, np.ones(10)) == {"A": (0, 10)}
    # A takes the cheap half first; B, its redundant leg, ends where A starts.
    stress = np.array([2.0] * 5 + [1.0] * 5)
    assert cc.place_maintenance(_pair(), {"A": 5, "B": 5}, stress, step_h=5) == {
        "A": (5, 10),
        "B": (0, 5),
    }


def test_planned_mask_must_have_the_horizon_shape():
    with pytest.raises(ValueError, match=r"planned outage mask of A has shape \(9,\)"):
        rbd.system_paths(
            _pair(), hours=10, draws=2, planned_down={"A": np.zeros(9, bool)}
        )
    # A plain list of hours is read as a mask.
    up = rbd.system_paths(_pair(), hours=4, draws=2, planned_down={"A": [1, 1, 0, 0]})
    assert up.shape == (2, 4)


def test_mc_member_index_one_past_the_fleet_is_refused():
    with pytest.raises(ValueError, match="member index 2 is not a unit"):
        mc.sample_capacity(
            _units(), 10, 2, 0, common_cause=(cc.SharedEvent("g", 0.1, 5, (0, 2)),)
        )
