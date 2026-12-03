"""DC chain issue 15: common-cause groups (beta factor) and maintenance
windows coupled to failures (``services/adequacy/common_cause.py``)."""

from __future__ import annotations

import numpy as np
import pytest

from services.adequacy import common_cause as cc
from services.adequacy import copt, mc, rbd

C = rbd.Component
Q, MTTR, BETA = 0.02, 24.0, 0.1


def _pair():
    return rbd.Parallel("N+1", (C("A", Q, MTTR, 1.0), C("B", Q, MTTR, 1.0)))


def _gas(beta=BETA, members=("A", "B"), name="gas"):
    return cc.CommonCauseGroup(name, "gas_supply", members, beta)


# ── Closed form ────────────────────────────────────────────────────────────


def test_group_lowers_n_plus_1_availability_as_beta_factor_predicts():
    lam = Q / (MTTR * (1 - Q))
    q_ind = (1 - BETA) * lam * MTTR / (1 + (1 - BETA) * lam * MTTR)
    q_cc = BETA * lam * MTTR / (1 + BETA * lam * MTTR)
    expected = (1 - q_cc) * (1 - q_ind**2)
    got = cc.availability(_pair(), [_gas()])
    assert got == pytest.approx(expected, rel=1e-12)
    assert 1 - got == pytest.approx(
        cc.n_plus_1_unavailability(Q, MTTR, BETA), rel=1e-12
    )
    # The textbook first-order form U ≈ q² + β·q, and a real loss against N+1.
    assert 1 - got == pytest.approx(Q**2 + BETA * Q, rel=0.02)
    independent = rbd.availability(_pair())
    assert independent == pytest.approx(1 - Q**2)
    assert (1 - got) / (1 - independent) > 5


def test_beta_zero_is_the_independent_diagram():
    b = _pair()
    assert cc.availability(b, [_gas(beta=0.0)]) == pytest.approx(rbd.availability(b))
    assert cc.availability(b) == rbd.availability(b)


def test_series_member_keeps_its_availability_to_first_order():
    # A group on two units in series hardly changes the series: the shared
    # event takes down what one failure already took down.
    b = rbd.Series("chain", (C("A", Q, MTTR), C("B", Q, MTTR)))
    assert cc.availability(b, [_gas()]) == pytest.approx(rbd.availability(b), rel=2e-3)
    assert cc.availability(b, [_gas()]) > rbd.availability(b)


def test_pivot_is_exact_for_a_group_inside_a_wider_k_of_n():
    # 2-of-3 where only A and B share a cause: brute force over all states.
    b = rbd.KofN("2oo3", (C("A", Q, MTTR), C("B", Q, MTTR), C("X", 0.05, 10.0)), k=2)
    tree, (ev,) = cc.split_tree(b, [_gas()])
    qa = next(c.q for c in rbd.components(tree) if c.name == "A")
    up = 0.0
    for cc_up in (True, False):
        for a in (True, False):
            for bb in (True, False):
                for x in (True, False):
                    p = (1 - ev.q if cc_up else ev.q) * (1 - qa if a else qa)
                    p *= (1 - qa if bb else qa) * (0.95 if x else 0.05)
                    if (a and cc_up) + (bb and cc_up) + x >= 2:
                        up += p
    assert cc.availability(b, [_gas()]) == pytest.approx(up, rel=1e-12)


def test_unequal_members_use_the_mean_rate():
    b = rbd.Parallel("p", (C("A", 0.01, 10.0), C("B", 0.03, 30.0)))
    _, (ev,) = cc.split_tree(b, [_gas()])
    la, lb = 0.01 / (10 * 0.99), 0.03 / (30 * 0.97)
    lam_cc, mttr = BETA * (la + lb) / 2, 20.0
    assert ev.mttr_hours == pytest.approx(mttr)
    assert ev.q == pytest.approx(lam_cc * mttr / (1 + lam_cc * mttr))
    assert ev.members == ("A", "B")


@pytest.mark.parametrize(
    "groups, match",
    [
        ([_gas(members=("A",))], "two or more"),
        ([_gas(members=("A", "A"))], "two or more"),
        ([_gas(members=("A", "Z"))], "not in the diagram"),
        ([_gas(beta=1.0)], r"\[0, 1\)"),
        ([_gas(beta=-0.1)], r"\[0, 1\)"),
        ([_gas(beta=float("nan"))], r"\[0, 1\)"),
        ([_gas(beta=True)], r"\[0, 1\)"),
        ([cc.CommonCauseGroup("g", "lightning", ("A", "B"), 0.1)], "kind"),
        ([_gas(), _gas(name="gas2")], "disjoint"),
        ([_gas(), _gas()], "name used twice"),
        (["gas"], "not a CommonCauseGroup"),
    ],
)
def test_bad_groups_are_refused(groups, match):
    with pytest.raises(cc.CommonCauseError, match=match):
        cc.availability(_pair(), groups)


def test_standby_and_unknown_reliability_members_are_refused():
    sb = rbd.Standby("sb", C("A", Q, MTTR), C("B", Q, MTTR))
    with pytest.raises(cc.CommonCauseError, match="standby"):
        cc.availability(rbd.Series("s", (sb,)), [_gas()])
    dead = rbd.Parallel("p", (C("A", 1.0, MTTR), C("B", Q, MTTR)))
    with pytest.raises(cc.CommonCauseError, match="q = 1"):
        cc.availability(dead, [_gas()])


def test_too_many_groups_are_refused():
    comps = tuple(C(f"u{i}", Q, MTTR) for i in range(2 * (cc.MAX_GROUPS + 1)))
    groups = [
        _gas(members=(f"u{2 * i}", f"u{2 * i + 1}"), name=f"g{i}")
        for i in range(cc.MAX_GROUPS + 1)
    ]
    with pytest.raises(cc.CommonCauseError, match="at most"):
        cc.availability(rbd.Parallel("p", comps), groups)


# ── Monte Carlo ────────────────────────────────────────────────────────────


def test_rbd_mc_with_common_cause_matches_closed_form_on_two_units():
    x = cc.cross_check(_pair(), [_gas()], hours=8760, draws=200, seed=1)
    assert x.agrees
    assert x.closed_form == pytest.approx(1 - cc.n_plus_1_unavailability(Q, MTTR, BETA))
    # The band excludes the independent figure: the MC sees the shared event.
    assert x.mc_ci[1] < rbd.availability(_pair())


def test_rbd_without_shocks_is_bit_identical():
    b = _pair()
    assert np.array_equal(
        rbd.simulate(b, hours=500, draws=20, seed=3),
        rbd.system_paths(b, hours=500, draws=20, seed=3, shocks=()).mean(axis=1),
    )


def test_system_paths_refuses_unknown_and_misshaped_inputs():
    with pytest.raises(ValueError, match="not components"):
        rbd.system_paths(
            _pair(), hours=10, draws=2, planned_down={"Z": np.zeros(10, bool)}
        )
    with pytest.raises(ValueError, match="shape"):
        rbd.system_paths(
            _pair(), hours=10, draws=2, planned_down={"A": np.zeros(9, bool)}
        )


def _fleet(q=Q):
    units = (
        copt.CoptUnit("A", 10.0, q, mttr_hours=MTTR),
        copt.CoptUnit("B", 10.0, q, mttr_hours=MTTR),
    )
    H = 8760
    return mc.MCInputs(
        units=units,
        residual=np.full(H, 10.0),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
    )


def test_adequacy_mc_with_common_cause_matches_closed_form_on_two_units():
    inputs = cc.mc_inputs(_fleet(), [_gas()])
    lole, _ = mc.simulate(inputs, draws=200, seed=5)
    m, (lo, hi), _ = mc._mean_ci(lole / 8760)
    u = cc.n_plus_1_unavailability(Q, MTTR, BETA)
    assert lo <= u <= hi
    base, _ = mc.simulate(_fleet(), draws=200, seed=5)
    assert base.mean() / 8760 < lo  # independent LOLP Q² is far below


def test_adequacy_mc_without_groups_is_bit_identical():
    a = mc.sample_capacity(_fleet().units, 300, 8, 11)
    b = mc.sample_capacity(_fleet().units, 300, 8, 11, common_cause=())
    assert np.array_equal(a, b)
    s = mc.sample_unit_states(_fleet().units, 300, 8, 11)
    assert np.array_equal((s * 10.0).sum(0), a)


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


def test_mc_refuses_bad_member_indices():
    units = _fleet().units
    with pytest.raises(ValueError, match="not a unit"):
        mc.sample_capacity(
            units, 10, 2, 0, common_cause=(cc.SharedEvent("g", 0.1, 5, (0, 7)),)
        )
    two = (cc.SharedEvent("g", 0.1, 5, (0, 1)), cc.SharedEvent("h", 0.1, 5, (1,)))
    with pytest.raises(ValueError, match="more than one"):
        mc.sample_unit_states(units, 10, 2, 0, common_cause=two)


def test_mc_inputs_refuses_duplicate_unit_names():
    inputs = _fleet()
    dup = mc.MCInputs(
        units=(inputs.units[0], inputs.units[0]),
        residual=inputs.residual,
        weights=inputs.weights,
        periods=inputs.periods,
    )
    with pytest.raises(cc.CommonCauseError, match="not unique"):
        cc.mc_inputs(dup, [_gas()])


# ── Maintenance ────────────────────────────────────────────────────────────


def test_maintenance_overlap_is_counted():
    # A out for 720 h: in that span the pair is B alone (with the shared
    # event), so the failure-during-maintenance hours are 720 · (1 − A_B).
    lam = Q / (MTTR * (1 - Q))
    q_ind = (1 - BETA) * lam * MTTR / (1 + (1 - BETA) * lam * MTTR)
    q_cc = BETA * lam * MTTR / (1 + BETA * lam * MTTR)
    a_b = (1 - q_cc) * (1 - q_ind)
    o = cc.maintenance_overlap(_pair(), {"A": [(0, 720)]}, [_gas()], draws=200, seed=2)
    assert o.overlap_h == pytest.approx(720 * (1 - a_b), rel=1e-9)
    lo, hi = o.mc_overlap_ci
    assert lo <= o.overlap_h <= hi and o.mc_overlap_h > 0
    assert o.maintenance_h == 720
    a_out = cc.availability(_pair(), [_gas()])
    assert o.availability == pytest.approx(((8760 - 720) * a_out + 720 * a_b) / 8760)
    assert abs(o.mc_availability - o.availability) < 1e-3


def test_no_windows_is_the_steady_state():
    a, ov = cc.calendar_availability(_pair(), {}, [_gas()])
    assert a == pytest.approx(cc.availability(_pair(), [_gas()])) and ov == 0.0


def test_overlapping_windows_of_a_pair_are_the_worst_case():
    apart = cc.calendar_availability(_pair(), {"A": [(0, 100)], "B": [(100, 200)]})
    together = cc.calendar_availability(_pair(), {"A": [(0, 100)], "B": [(0, 100)]})
    assert together[0] < apart[0]
    assert together[1] == pytest.approx(100.0)  # both out: down every hour


@pytest.mark.parametrize(
    "windows, match",
    [
        ({"Z": [(0, 5)]}, "not in the diagram"),
        ({"A": [(5, 5)]}, "start < end"),
        ({"A": [(0, 9000)]}, "start < end"),
        ({"A": [(0.5, 5)]}, "whole hours"),
    ],
)
def test_bad_windows_are_refused(windows, match):
    with pytest.raises(cc.CommonCauseError, match=match):
        cc.calendar_availability(_pair(), windows)


def test_standby_member_window_is_refused():
    sb = rbd.Series("s", (rbd.Standby("sb", C("A", Q, MTTR), C("B", Q, MTTR)),))
    with pytest.raises(cc.CommonCauseError, match="standby"):
        cc.calendar_availability(sb, {"A": [(0, 5)]})


def test_place_maintenance_avoids_stress_and_never_overlaps_a_pair():
    stress = np.ones(8760)
    stress[:4000] = 5.0  # a stress season
    stress[6000:6168] = 0.1  # the quietest week
    placed = cc.place_maintenance(
        {"A": 336, "B": 168, "C": 168}, stress, apart=[("A", "B")]
    )
    assert all(s >= 4000 for s, _ in placed.values())
    (sa, ea), (sb, eb) = placed["A"], placed["B"]
    assert eb <= sa or ea <= sb
    # A (longest, first) takes the 336 h window holding the quiet week, B the
    # first clear week after the season, C (unconstrained) the cheapest week.
    assert placed == {"A": (5880, 6216), "B": (4032, 4200), "C": (6048, 6216)}


def test_place_maintenance_takes_the_cheapest_week():
    stress = np.arange(8760, dtype=float)[::-1]
    assert cc.place_maintenance({"A": 168}, stress) == {"A": (8568, 8736)}


def test_place_maintenance_refuses_what_cannot_fit():
    with pytest.raises(cc.CommonCauseError, match="clear of"):
        cc.place_maintenance(
            {"A": 6, "B": 6}, np.ones(10), apart=[("A", "B")], step_h=1
        )
    for bad in ({"A": 0}, {"A": 11}, {"A": 2.5}):
        with pytest.raises(cc.CommonCauseError, match="duration"):
            cc.place_maintenance(bad, np.ones(10))
    with pytest.raises(cc.CommonCauseError, match="stress"):
        cc.place_maintenance({"A": 1}, [1.0, float("nan")])
    with pytest.raises(cc.CommonCauseError, match="step"):
        cc.place_maintenance({"A": 1}, np.ones(10), step_h=0)
