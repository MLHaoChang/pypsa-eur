"""DC chain issue 15: common-cause groups (beta factor) in the RBD and the
adequacy MC (``services/adequacy/common_cause.py``).

Every expected value is a hand literal or a pin of master's output, never
the module's own constants (GK A plan conditions C1–C5 on issue 15)."""

from __future__ import annotations

import hashlib

import numpy as np
import pytest

from services.adequacy import common_cause as cc
from services.adequacy import copt, mc, rbd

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
    # E4-02: float64 sums; whole-MW sizes, so master's values and its digest.
    cap = mc.sample_capacity(units, 300, 8, 11)
    assert cap.dtype == np.float64 and np.array_equal(cap, cap.astype(np.float32))
    assert _sha(cap.astype(np.float32)) == "45df83929214f086"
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
        ([_gas(members=("A", "Z"))], "“Z” in group “gas” is not in the diagram"),
        ([_gas(members=("A",))], "two or more"),
        ([_gas(members=("A", "A"))], "names “A” twice"),
        (
            [_gas(), _gas(name="gas2", kind="shared_cooling")],
            "“A” is in groups “gas” and “gas2”",
        ),
        ([_gas(beta=1.0)], "from 0 to below 1"),
        ([_gas(beta=-0.1)], "from 0 to below 1"),
        ([_gas(beta=float("nan"))], "from 0 to below 1"),
        ([_gas(beta=float("inf"))], "from 0 to below 1"),
        ([_gas(beta=True)], "from 0 to below 1"),
        ([_gas(kind="lightning")], "“lightning”, which is not one of"),
        ([_gas(), _gas()], "“gas” and “gas” are one name"),
        (["gas"], "an entry is not a group"),
    ],
)
def test_bad_groups_are_refused(groups, match):
    with pytest.raises(cc.CommonCauseError, match=match):
        cc.availability(_pair(), groups)


def test_standby_member_is_refused():
    sb = rbd.Series("s", (rbd.Standby("sb", C("A", Q, MTTR), C("B", Q, MTTR)),))
    with pytest.raises(
        cc.CommonCauseError, match="“A” in group .* is in a standby block"
    ):
        cc.availability(sb, [_gas()])


def test_unknown_reliability_member_is_refused():
    dead = rbd.Parallel("p", (C("A", 1.0, MTTR), C("B", Q, MTTR)))
    with pytest.raises(
        cc.CommonCauseError, match="“A” in group .* has no failure data"
    ):
        cc.availability(dead, [_gas()])


def test_more_than_ten_groups_are_refused():
    comps = tuple(C(f"u{i}", Q, MTTR) for i in range(22))
    groups = [
        _gas(members=(f"u{2 * i}", f"u{2 * i + 1}"), name=f"g{i}") for i in range(11)
    ]
    with pytest.raises(cc.CommonCauseError, match="Groups: 11 given, at most 10"):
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
        cc.CommonCauseError,
        match=r"“C” in group .* is not credited in the model \(variable",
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
    with pytest.raises(
        cc.CommonCauseError,
        match="“B” in group .* has its outages in its availability profile",
    ):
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
    twice = (cc.SharedEvent("g", 0.1, 5, (0, 1, 1)),)
    for sample in (mc.sample_unit_states, mc.sample_capacity):
        with pytest.raises(ValueError, match="event g: unit B is a member twice"):
            sample(units, 10, 2, 0, common_cause=twice)


def test_rbd_paths_refuse_unknown_shock_members():
    with pytest.raises(ValueError, match="not components"):
        rbd.component_paths(
            _pair(),
            hours=10,
            draws=2,
            shocks=(cc.SharedEvent("g", 0.1, 5, ("A", "Z")),),
        )


# ── C5: one group, both engines, closed form inside both bands ─────────────


def test_two_unit_case_matches_closed_form_in_both_engines():
    # Tolerance: each engine's 95 % normal band, mean ± 1.96·SE over its
    # draws (mc._mean_ci). Both run a fixed 200 draws (no adaptive stop) at
    # a pinned seed; the same group, resolved by name, drives both.
    group = [_gas()]
    x = cc.cross_check(_pair(), group, hours=8760, draws=200, seed=1)
    assert x.closed_form == pytest.approx(1 - U_PAIR, rel=1e-12)
    assert x.agrees
    assert x.mc_ci[0] <= 1 - U_PAIR <= x.mc_ci[1]
    assert x.mc_ci[1] < 0.9996  # the band excludes the independent pair

    # The fleet is the diagram's own components, so the group's names
    # resolve to the same units in both engines.
    units = tuple(
        copt.CoptUnit(c.name, 10.0, c.q, mttr_hours=c.mttr_hours)
        for c in rbd.components(_pair())
    )
    lole, _ = mc.simulate(cc.mc_inputs(_fleet(units=units), group), draws=200, seed=5)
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
    with pytest.raises(
        cc.CommonCauseError, match="Beta: group .* must be from 0 to below 1"
    ):
        cc.availability(_pair(), [_gas(beta=beta)])


def test_mc_inputs_scales_members_only():
    units = _units(3)
    out = cc.mc_inputs(_fleet(units=units), [_gas()])
    assert [u.q for u in out.units] == pytest.approx([Q_IND, Q_IND, Q])
    assert out.common_cause[0].members == (0, 1)
    assert out.common_cause[0].q == pytest.approx(Q_CC, rel=1e-12)


def test_mc_member_index_one_past_the_fleet_is_refused():
    with pytest.raises(ValueError, match="member index 2 is not a unit"):
        mc.sample_capacity(
            _units(), 10, 2, 0, common_cause=(cc.SharedEvent("g", 0.1, 5, (0, 2)),)
        )


def test_rbd_group_stream_leaves_non_members_alone():
    trio = rbd.Parallel(
        "1oo3", (C("A", 0.2, 10.0), C("B", 0.2, 10.0), C("X", 0.2, 10.0))
    )
    tree, events = cc.split_tree(trio, [_gas()])
    alone, _ = rbd.component_paths(tree, hours=400, draws=6, seed=9)
    shared, _ = rbd.component_paths(tree, hours=400, draws=6, seed=9, shocks=events)
    assert np.array_equal(shared["X"], alone["X"])
    for m in ("A", "B"):
        assert not (shared[m] & ~alone[m]).any()


def test_mc_inputs_refuses_a_second_application():
    once = cc.mc_inputs(_fleet(), [_gas()])
    with pytest.raises(cc.CommonCauseError, match="already carry common-cause events"):
        cc.mc_inputs(once, [_gas()])


def test_zonal_mc_fails_closed_on_common_cause_in_the_grid():
    from services.adequacy import mc_zonal

    grid = cc.mc_inputs(_fleet(H=24), [_gas()])
    area = mc_zonal.GridArea(
        grid=grid,
        import_idx=(),
        firm_import_mw=np.zeros(24),
        delivery_ratio=np.ones(24),
        firm_links=(),
        stream=0,
    )
    z = mc_zonal.ZonalInputs(hub=_fleet(H=24), areas=(area,))
    with pytest.raises(ValueError, match="zonal adequacy does not model common-cause"):
        mc_zonal.simulate_zonal_blocks(z, draws=2, seed=0)
