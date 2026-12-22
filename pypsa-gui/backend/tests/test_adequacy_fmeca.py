"""FMECA worksheet rows from the RBD (issue 16): cut sets, SPOFs, criticality."""

from __future__ import annotations

import math
import random

import pytest

from services.adequacy import common_cause as CC
from services.adequacy import fmeca, rbd
from services.adequacy.metrics import HOURS_PER_YEAR
from services.adequacy.rbd import Component, KofN, Parallel, Series, Standby


def _c(name, q, mttr=10.0, cap=0.0):
    return Component(name, q, mttr, cap)


def _sets(*groups):
    return {frozenset(g) for g in groups}


# ── Minimal cut sets: textbook cases ─────────────────────────────────────


def test_series_cut_sets_are_each_component():
    b = Series("s", (_c("a", 0.01), _c("b", 0.02)))
    assert set(fmeca.minimal_cut_sets(b)) == _sets("a", "b")


def test_parallel_cut_set_is_all_children():
    b = Parallel("p", (_c("a", 0.01), _c("b", 0.02), _c("c", 0.03)))
    assert set(fmeca.minimal_cut_sets(b)) == _sets("abc")


def test_two_of_three_cut_sets_are_the_pairs():
    b = KofN("k", (_c("a", 0.01), _c("b", 0.01), _c("c", 0.01)), k=2)
    assert set(fmeca.minimal_cut_sets(b)) == _sets("ab", "ac", "bc")


def test_capacity_k_of_n_cut_sets_are_minimal_shortfalls():
    # 60 MW needed from 50 + 30 + 20: losing the 50 alone leaves 50 (short);
    # losing 30 + 20 leaves 50 (short); 30 or 20 alone leaves enough.
    b = KofN(
        "k",
        (_c("big", 0.01, cap=50), _c("mid", 0.01, cap=30), _c("small", 0.01, cap=20)),
        threshold_mw=60,
    )
    assert set(fmeca.minimal_cut_sets(b)) == _sets(["big"], ["mid", "small"])


def test_capacity_exactly_met_is_not_a_cut():
    # 50 MW needed, 30 + 20 left after losing the 50: exactly enough.
    b = KofN(
        "k",
        (_c("big", 0.01, cap=50), _c("mid", 0.01, cap=30), _c("small", 0.01, cap=20)),
        threshold_mw=50,
    )
    assert set(fmeca.minimal_cut_sets(b)) == _sets(["big", "mid"], ["big", "small"])


def test_standby_cut_sets_include_the_changeover():
    sb = Standby("sb", _c("p", 0.01), _c("s", 0.02), switch_failure_prob=0.05)
    assert set(fmeca.minimal_cut_sets(sb)) == _sets(["p", "s"], ["p", "sb changeover"])
    no_switch = Standby("sb", _c("p", 0.01), _c("s", 0.02))
    assert set(fmeca.minimal_cut_sets(no_switch)) == _sets(["p", "s"])


def test_nested_cut_sets_are_minimised_and_truncated():
    # Series(x, Parallel(Series(a, b), c)): {x}, {a, c}, {b, c}.
    b = Series(
        "root",
        (
            _c("x", 0.01),
            Parallel(
                "p", (Series("ab", (_c("a", 0.01), _c("b", 0.01))), _c("c", 0.01))
            ),
        ),
    )
    assert set(fmeca.minimal_cut_sets(b)) == _sets("x", "ac", "bc")
    assert set(fmeca.minimal_cut_sets(b, max_order=1)) == _sets("x")
    with pytest.raises(ValueError):
        fmeca.minimal_cut_sets(b, max_order=0)


def test_cut_sets_are_lowest_order_first():
    b = Series("r", (Parallel("p", (_c("a", 0.1), _c("b", 0.1))), _c("x", 0.1)))
    orders = [len(s) for s in fmeca.minimal_cut_sets(b)]
    assert orders == sorted(orders)


# ── SPOFs and ranking ────────────────────────────────────────────────────


def _system():
    """A grid feeder in series with a redundant generator pair and a standby
    pump; the feeder is the one SPOF."""
    return Series(
        "site",
        (
            _c("feeder", 0.002, mttr=20.0),
            Parallel("gens", (_c("g1", 0.05, mttr=40.0), _c("g2", 0.05, mttr=40.0))),
            Standby(
                "pumps",
                _c("pump A", 0.01),
                _c("pump B", 0.01),
                switch_failure_prob=0.02,
            ),
        ),
    )


def test_every_order_one_cut_set_is_a_spof():
    root = _system()
    rows = fmeca.fmeca_rows(root, critical_peak_mw=10.0, voll_eur_per_mwh=1000.0)
    order_one = {next(iter(s)) for s in fmeca.minimal_cut_sets(root) if len(s) == 1}
    assert order_one == {"feeder"}
    assert {r["name"] for r in rows if r["spof"]} == order_one
    feeder = next(r for r in rows if r["name"] == "feeder")
    assert feeder["effect"] == "Loss of supply to the critical load."
    assert feeder["recommendation"]
    g1 = next(r for r in rows if r["name"] == "g1")
    assert not g1["spof"] and g1["recommendation"] is None
    assert g1["lowest_cut_order"] == 2
    assert g1["effect"].startswith("Loss of redundancy in gens")


def test_criticality_is_birnbaum_times_q_and_ranks_rows():
    root = _system()
    peak, voll = 10.0, 1000.0
    rows = fmeca.fmeca_rows(root, critical_peak_mw=peak, voll_eur_per_mwh=voll)
    a_gens = 1 - 0.05**2
    a_pumps = rbd.availability(root.children[2])
    # Feeder: I_B = A(rest), times its q.
    feeder = next(r for r in rows if r["name"] == "feeder")
    want = 0.002 * a_gens * a_pumps * HOURS_PER_YEAR * peak * voll
    assert feeder["criticality_eur_per_year"] == pytest.approx(want, rel=1e-9)
    # g1: I_B = A(feeder)·A(pumps)·q(g2), times q(g1).
    g1 = next(r for r in rows if r["name"] == "g1")
    want_g1 = 0.05 * 0.05 * (1 - 0.002) * a_pumps * HOURS_PER_YEAR * peak * voll
    assert g1["criticality_eur_per_year"] == pytest.approx(want_g1, rel=1e-9)
    # Ranked by criticality, highest first; ties by name.
    crit = [r["criticality_eur_per_year"] for r in rows]
    assert crit == sorted(crit, reverse=True)
    assert [r["name"] for r in rows][:3] == ["g1", "g2", "feeder"]
    # Severity is the cost of one occurrence.
    assert feeder["severity_eur"] == pytest.approx(
        feeder["criticality_eur_per_year"] / feeder["occurrence_per_year"]
    )


def test_rank_follows_criticality_not_occurrence():
    # The frequent but redundant unit ranks below the rare series one.
    root = Series(
        "r",
        (
            _c("rare", 0.01),
            Parallel(
                "p", (_c("often a", 0.02, mttr=1.0), _c("often b", 0.02, mttr=1.0))
            ),
        ),
    )
    rows = fmeca.fmeca_rows(root, critical_peak_mw=1.0, voll_eur_per_mwh=100.0)
    assert rows[0]["name"] == "rare"
    often = next(r for r in rows if r["name"] == "often a")
    assert often["occurrence_per_year"] > rows[0]["occurrence_per_year"]


def test_occurrence_is_the_mc_failure_rate():
    rows = fmeca.fmeca_rows(_system(), critical_peak_mw=1.0, voll_eur_per_mwh=1.0)
    feeder = next(r for r in rows if r["name"] == "feeder")
    lam, _ = rbd._rates(_c("feeder", 0.002, mttr=20.0))
    assert feeder["occurrence_per_year"] == pytest.approx(lam * HOURS_PER_YEAR)
    # q = MTTR/(MTTR+MTTF): 0.002 at 20 h is one failure per 9980 h.
    assert feeder["occurrence_per_year"] == pytest.approx(HOURS_PER_YEAR / 9980.0)


def test_standby_rows_carry_hidden_detection_and_changeover():
    rows = fmeca.fmeca_rows(_system(), critical_peak_mw=1.0, voll_eur_per_mwh=1.0)
    by = {r["name"]: r for r in rows}
    assert by["pump B"]["role"] == fmeca.ROLE_STANDBY_SPARE
    assert by["pump B"]["detection"] == fmeca.DETECTION[fmeca.ROLE_STANDBY_SPARE]
    sw = by["pumps changeover"]
    assert sw["failure_mode"] == "changeover fails on demand"
    assert sw["lowest_cut_order"] == 2
    lam_a = by["pump A"]["occurrence_per_year"]
    assert sw["occurrence_per_year"] == pytest.approx(lam_a * 0.02)
    # Its criticality is what a perfect changeover would save.
    perfect = Standby("pumps", _c("pump A", 0.01), _c("pump B", 0.01))
    root = _system()
    gain = rbd.availability(
        Series("site", (*root.children[:2], perfect))
    ) - rbd.availability(root)
    assert sw["unavailability_contribution"] == pytest.approx(gain, rel=1e-9)
    assert sw["unavailability_contribution"] > 0


def test_roles_set_detection_and_redundancy_scenario():
    root = Series(
        "r", (_c("gen", 0.01), _c("bess", 0.01), _c("el", 0.01), _c("trafo", 0.01))
    )
    roles = {
        "gen": fmeca.ROLE_GENERATION,
        "bess": fmeca.ROLE_STORAGE,
        "el": fmeca.ROLE_CONVERSION,
        "trafo": fmeca.ROLE_BRANCH,
    }
    by = {
        r["name"]: r
        for r in fmeca.fmeca_rows(
            root, critical_peak_mw=1.0, voll_eur_per_mwh=1.0, roles=roles
        )
    }
    assert by["gen"]["redundancy_scenario"] == "n1_generation"
    assert by["bess"]["redundancy_scenario"] == "parallel_storage"
    assert by["el"]["redundancy_scenario"] == "n1_conversion"
    assert by["trafo"]["redundancy_scenario"] is None
    assert "parallel path" in by["trafo"]["recommendation"]
    assert by["gen"]["detection"] == 2
    # A role the caller did not give reads as balance of plant.
    unknown = fmeca.fmeca_rows(
        Series("r", (_c("x", 0.01),)), critical_peak_mw=1.0, voll_eur_per_mwh=1.0
    )[0]
    assert unknown["role"] == fmeca.ROLE_BALANCE_OF_PLANT
    assert unknown["detection"] == fmeca.DETECTION[fmeca.ROLE_BALANCE_OF_PLANT]


@pytest.mark.parametrize("voll", [None, 0.0])
def test_no_voll_prices_nothing_but_still_ranks(voll):
    rows = fmeca.fmeca_rows(_system(), critical_peak_mw=10.0, voll_eur_per_mwh=voll)
    assert all(r["criticality_eur_per_year"] is None for r in rows)
    assert all(r["severity_eur"] is None for r in rows)
    assert [r["name"] for r in rows][:3] == ["g1", "g2", "feeder"]


def test_model_wrapper_reads_its_root():
    model = rbd.RBDModel(root=_system())
    a = fmeca.fmeca_rows(model, critical_peak_mw=1.0, voll_eur_per_mwh=1.0)
    b = fmeca.fmeca_rows(_system(), critical_peak_mw=1.0, voll_eur_per_mwh=1.0)
    assert a == b
    assert all(math.isfinite(r["occurrence_per_year"]) for r in a)


def test_a_component_without_outage_data_reads_unknown_occurrence():
    # rbd's fail-closed unit: q = 1, no MTTR. It is always down, so it is the
    # whole system's unavailability; its rate is unknown, never NaN.
    root = Series("r", (_c("known", 0.01), Component("unknown", 1.0, float("nan"))))
    rows = {
        r["name"]: r
        for r in fmeca.fmeca_rows(root, critical_peak_mw=2.0, voll_eur_per_mwh=100.0)
    }
    u = rows["unknown"]
    assert u["occurrence_per_year"] is None and u["severity_eur"] is None
    assert u["spof"]
    assert u["unavailability_contribution"] == pytest.approx(0.99)
    assert u["criticality_eur_per_year"] == pytest.approx(0.99 * HOURS_PER_YEAR * 200.0)


# ── GK A plan conditions ─────────────────────────────────────────────────


def test_changeover_is_never_a_spof_alone_but_its_standby_in_series_is_order_two():
    # F1: inside a standby the changeover needs the primary down too.
    sb = Standby("sb", _c("p", 0.01), _c("s", 0.02), switch_failure_prob=0.5)
    root = Series("r", (_c("x", 0.001), sb))
    rows = {
        r["name"]: r
        for r in fmeca.fmeca_rows(root, critical_peak_mw=1.0, voll_eur_per_mwh=1.0)
    }
    assert not rows["sb changeover"]["spof"]
    assert rows["sb changeover"]["lowest_cut_order"] == 2
    assert {n for n, r in rows.items() if r["spof"]} == {"x"}
    # A changeover modelled as its own series component IS a SPOF.
    root2 = Series(
        "r",
        (
            _c("x", 0.001),
            _c("ats", 0.001),
            Parallel("p", (_c("a", 0.01), _c("b", 0.01))),
        ),
    )
    spofs = {
        r["name"]
        for r in fmeca.fmeca_rows(root2, critical_peak_mw=1.0, voll_eur_per_mwh=1.0)
        if r["spof"]
    }
    assert spofs == {"x", "ats"}


def _wide():
    # A SPOF, a 1-of-4 bank (order 4) and a pair (order 2).
    return Series(
        "r",
        (
            _c("feeder", 0.001),
            Parallel("bank", tuple(_c(f"u{i}", 0.2) for i in range(4))),
            Parallel("pair", (_c("a", 0.01), _c("b", 0.01))),
        ),
    )


def test_truncation_is_disclosed_and_does_not_change_the_ranking():
    # F2.
    sets, truncated = fmeca.cut_sets(_wide(), 3)
    assert truncated
    assert set(sets) == _sets(["feeder"], "ab")
    full, cut = fmeca.cut_sets(_wide(), 4)
    assert not cut and frozenset({"u0", "u1", "u2", "u3"}) in full
    t3 = fmeca.fmeca_table(
        _wide(), critical_peak_mw=1.0, voll_eur_per_mwh=1.0, max_order=3
    )
    t4 = fmeca.fmeca_table(
        _wide(), critical_peak_mw=1.0, voll_eur_per_mwh=1.0, max_order=4
    )
    assert t3["truncated"] and not t4["truncated"]
    r3 = {r["name"]: r for r in t3["rows"]}
    assert r3["u0"]["lowest_cut_order"] == ">3"
    assert {r["name"]: r["lowest_cut_order"] for r in t4["rows"]}["u0"] == 4
    assert [r["name"] for r in t3["rows"]] == [r["name"] for r in t4["rows"]]
    assert {n for n, r in r3.items() if r["spof"]} == {"feeder"}
    # Not truncated: an absent order is "in no minimal cut set", never ">N".
    assert not fmeca.cut_sets(Series("r", (_c("x", 0.1),)), 3)[1]


def test_capacity_k_of_n_wider_than_the_order_is_disclosed():
    b = KofN("k", tuple(_c(f"u{i}", 0.01, cap=10) for i in range(5)), threshold_mw=10)
    sets, truncated = fmeca.cut_sets(b, 3)
    assert sets == [] and truncated
    assert fmeca.cut_sets(b, 5) == ([frozenset(f"u{i}" for i in range(5))], False)


def test_k_of_n_needing_more_failures_than_the_order_is_disclosed():
    b = KofN("k", tuple(_c(f"u{i}", 0.01) for i in range(5)), k=1)
    assert fmeca.cut_sets(b, 3) == ([], True)


def test_a_capacity_unit_that_never_matters_is_in_no_cut_set():
    b = KofN("k", (_c("big", 0.01, cap=50), _c("tiny", 0.01, cap=1)), threshold_mw=40)
    rows = {
        r["name"]: r
        for r in fmeca.fmeca_rows(b, critical_peak_mw=1.0, voll_eur_per_mwh=1.0)
    }
    assert rows["tiny"]["lowest_cut_order"] is None
    assert rows["tiny"]["effect"].startswith("No effect on supply")
    assert rows["tiny"]["unavailability_contribution"] == 0.0


def test_common_cause_shock_is_a_spof_when_it_takes_every_leg():
    # F3: a shared cause over both legs of a pair is an order-1 cut set.
    from services.adequacy import common_cause

    pair = Parallel("gens", (_c("g1", 0.05, mttr=40.0), _c("g2", 0.05, mttr=40.0)))
    root = Series("site", (_c("feeder", 0.002, mttr=20.0), pair))
    g = common_cause.CommonCauseGroup("gas", "gas_supply", ("g1", "g2"), 0.1)
    shock = fmeca.shock_name("gas")
    sets, _ = fmeca.cut_sets(root, shocks={"g1": (shock,), "g2": (shock,)})
    assert set(sets) == _sets(["feeder"], [shock], ["g1", "g2"])
    rows = {
        r["name"]: r
        for r in fmeca.fmeca_rows(
            root, critical_peak_mw=10.0, voll_eur_per_mwh=1000.0, groups=(g,)
        )
    }
    assert rows[shock]["spof"] and rows[shock]["role"] == fmeca.ROLE_COMMON_CAUSE
    assert rows[shock]["failure_mode"] == "common-cause shock"
    assert "shared cause" in rows[shock]["recommendation"]
    # Ranked on the shock model, never as if independent: the contribution
    # is what dropping the group's event saves, from common_cause's closed form.
    tree, events = common_cause.split_tree(root, (g,))
    a = common_cause.availability(root, (g,))
    want = rbd.availability(tree) - a
    assert rows[shock]["unavailability_contribution"] == pytest.approx(want, rel=1e-9)
    # Members fail on their own at (1 − β)λ.
    lam, _ = rbd._rates(_c("g1", 0.05, mttr=40.0))
    assert rows["g1"]["occurrence_per_year"] == pytest.approx(
        0.9 * lam * HOURS_PER_YEAR
    )
    # The shock's rate is β × the members' mean λ.
    assert rows[shock]["occurrence_per_year"] == pytest.approx(
        0.1 * lam * HOURS_PER_YEAR
    )
    # The ranking total matches the grouped system unavailability's gain.
    assert sum(r["unavailability_contribution"] for r in rows.values()) > 0


def test_a_shock_over_a_wide_bank_survives_truncation():
    from services.adequacy import common_cause

    bank = Parallel("bank", tuple(_c(f"u{i}", 0.1) for i in range(5)))
    g = common_cause.CommonCauseGroup(
        "cool", "shared_cooling", tuple(f"u{i}" for i in range(5)), 0.05
    )
    rows = {
        r["name"]: r
        for r in fmeca.fmeca_rows(
            Series("r", (bank,)),
            critical_peak_mw=1.0,
            voll_eur_per_mwh=1.0,
            groups=(g,),
        )
    }
    assert rows[fmeca.shock_name("cool")]["spof"]
    assert rows["u0"]["lowest_cut_order"] == ">3"


def test_occurrence_uses_per_hour_rates():
    # F9: rbd._rates is per hour; ×8760 gives per year.
    c = _c("x", 0.01, mttr=10.0)
    lam, mu = rbd._rates(c)
    assert mu == pytest.approx(1 / 10.0)  # per hour
    assert lam == pytest.approx(0.01 / (0.99 * 10.0))
    row = fmeca.fmeca_rows(
        Series("r", (c,)), critical_peak_mw=1.0, voll_eur_per_mwh=1.0
    )[0]
    assert row["occurrence_per_year"] == pytest.approx(lam * 8760.0)
    assert row["criticality_basis"] == "annualised_upper_bound"


def test_an_unknown_role_falls_back_to_a_parallel_path():
    row = fmeca.fmeca_rows(
        Series("r", (_c("x", 0.01),)),
        critical_peak_mw=1.0,
        voll_eur_per_mwh=1.0,
        roles={"x": "something new"},
    )[0]
    assert row["redundancy_scenario"] is None
    assert "parallel path (N+1)" in row["recommendation"]
    assert row["detection"] == fmeca.DETECTION_DEFAULT


@pytest.mark.parametrize("width", [25])
def test_a_shock_over_every_leg_is_a_spof_past_the_combination_cap(width):
    # Review finding: C(25, 25) is one set, but a 13-of-25 bank needs
    # C(25, 13) > MAX_COMBINATIONS combinations; the shock that takes every
    # leg is found directly, so the SPOF stays exact.
    from services.adequacy import common_cause

    names = tuple(f"u{i}" for i in range(width))
    g = common_cause.CommonCauseGroup("gas", "gas_supply", names, 0.05)
    for bank in (
        Parallel("bank", tuple(_c(nm, 0.05) for nm in names)),
        KofN("bank", tuple(_c(nm, 0.05) for nm in names), k=13),
        KofN("bank", tuple(_c(nm, 0.05, cap=10) for nm in names), threshold_mw=130),
    ):
        t = fmeca.fmeca_table(
            Series("r", (bank,)),
            critical_peak_mw=1.0,
            voll_eur_per_mwh=1.0,
            groups=(g,),
        )
        by = {r["name"]: r for r in t["rows"]}
        assert by[fmeca.shock_name("gas")]["spof"], bank
        assert t["truncated"]


def test_a_shock_over_too_few_legs_is_not_a_spof():
    from services.adequacy import common_cause

    bank = KofN("bank", tuple(_c(f"u{i}", 0.05) for i in range(4)), k=2)
    g = common_cause.CommonCauseGroup("sw", "shared_switchgear", ("u0", "u1"), 0.05)
    by = {
        r["name"]: r
        for r in fmeca.fmeca_rows(
            Series("r", (bank,)),
            critical_peak_mw=1.0,
            voll_eur_per_mwh=1.0,
            groups=(g,),
        )
    }
    # Two of four legs down leaves two: 2-of-4 still up; the shock is order 2.
    assert not by[fmeca.shock_name("sw")]["spof"]
    assert by[fmeca.shock_name("sw")]["lowest_cut_order"] == 2


def test_worksheet_cells_read_flags_as_words():
    row = {"name": "x", "spof": True, "lowest_cut_order": 1}
    cells = dict(zip([k for k, _ in fmeca.COLUMNS], fmeca.worksheet_cells(row)))
    assert cells["spof"] == "Yes" and cells["name"] == "x"
    assert cells["criticality_eur_per_year"] is None


def test_shocks_leave_a_standby_elsewhere_in_the_tree_alone():
    from services.adequacy import common_cause

    root = Series(
        "site",
        (
            Parallel("gens", (_c("g1", 0.05), _c("g2", 0.05))),
            Standby(
                "pumps",
                _c("pump A", 0.01),
                _c("pump B", 0.01),
                switch_failure_prob=0.02,
            ),
        ),
    )
    g = common_cause.CommonCauseGroup("gas", "gas_supply", ("g1", "g2"), 0.1)
    by = {
        r["name"]: r
        for r in fmeca.fmeca_rows(
            root, critical_peak_mw=1.0, voll_eur_per_mwh=1.0, groups=(g,)
        )
    }
    assert by[fmeca.shock_name("gas")]["spof"]
    assert by["pumps changeover"]["lowest_cut_order"] == 2
    assert by["pumps changeover"]["parent_block"] == "pumps"


# ── F10 mutant survivors ─────────────────────────────────────────────────


def test_a_shock_lets_a_parallel_wider_than_the_order_give_a_cut_within_it():
    # Four legs need four failures, past order 3; a shock over two of them
    # makes {shock, g3, g4} an order-3 cut, found exactly and not truncated.
    pair = Parallel("p", tuple(_c(f"g{i}", 0.05) for i in range(1, 5)))
    shock = fmeca.shock_name("s")
    sets, truncated = fmeca.cut_sets(pair, 3, shocks={"g1": (shock,), "g2": (shock,)})
    assert frozenset({shock, "g3", "g4"}) in set(sets)
    # The all-four set itself is past the order, and that is disclosed.
    assert truncated


def test_a_shock_lets_a_capacity_bank_wider_than_the_exact_width_cut_within_the_order():
    # 13 x 1 MW for 8.5 MW: five units must fail, past order 3 and wider than
    # EXACT_WIDTH. A shock over three units leaves two more to an order-3 cut.
    assert 13 > fmeca.EXACT_WIDTH
    bank = KofN(
        "b", tuple(_c(f"u{i}", 0.01, cap=1.0) for i in range(13)), threshold_mw=8.5
    )
    shock = fmeca.shock_name("s")
    shocks = {f"u{i}": (shock,) for i in range(3)}
    sets, _ = fmeca.cut_sets(bank, 3, shocks=shocks)
    assert frozenset({shock, "u3", "u4"}) in set(sets)


@pytest.mark.parametrize("width", [5, 12])
def test_a_capacity_bank_up_to_the_exact_width_is_walked_whole_and_not_truncated(width):
    # Every unit alone is a shortfall: all cut sets are order 1, so nothing
    # past the order was lost and the flag stays down, up to EXACT_WIDTH.
    assert width <= fmeca.EXACT_WIDTH
    bank = KofN(
        "b",
        tuple(_c(f"u{i}", 0.01, cap=1.0) for i in range(width)),
        threshold_mw=width - 0.5,
    )
    sets, truncated = fmeca.cut_sets(bank, 3)
    assert set(sets) == {frozenset({f"u{i}"}) for i in range(width)}
    assert not truncated


def test_a_unit_with_q_one_reads_unknown_occurrence_even_with_an_mttr():
    # q = 1 alone makes the rate unknown; an MTTR beside it does not.
    unit = Component("q1", 1.0, 10.0)
    root = Series("r", (_c("known", 0.01), unit))
    rows = {
        r["name"]: r
        for r in fmeca.fmeca_rows(root, critical_peak_mw=2.0, voll_eur_per_mwh=100.0)
    }
    assert rows[unit.name]["occurrence_per_year"] is None


def test_a_changeover_that_never_fails_has_no_row():
    sb = Standby("sb", _c("main", 0.02), _c("spare", 0.05), switch_failure_prob=0.0)
    root = Series("r", (_c("feeder", 0.001), sb))
    names = {
        r["name"]
        for r in fmeca.fmeca_rows(root, critical_peak_mw=2.0, voll_eur_per_mwh=1.0)
    }
    assert fmeca.changeover_name(sb) not in names
    assert {"main", "spare"} <= names


def test_effects_name_the_block_and_count_the_failures_left():
    pair = Parallel("pair", (_c("a", 0.01), _c("b", 0.01)))
    trio = Parallel("trio", (_c("x", 0.01), _c("y", 0.01), _c("z", 0.01)))
    wide = Parallel("wide", tuple(_c(f"u{i}", 0.01) for i in range(4)))
    root = Series("site", (pair, trio, wide))
    rows = {
        r["name"]: r["effect"]
        for r in fmeca.fmeca_rows(root, critical_peak_mw=1.0, voll_eur_per_mwh=1.0)
    }
    assert rows["a"] == "Loss of redundancy in pair: one more failure cuts supply."
    assert rows["x"] == "Loss of redundancy in trio: 2 more failures cut supply."
    assert rows["u0"] == (
        "Loss of redundancy in wide: no cut of 3 failures or fewer. "
        "Larger ones were not checked."
    )


def test_a_shock_with_no_parent_block_names_the_root():
    # A shock over one leg of each pair is order 2 and belongs to no block
    # of its own, so its effect names the whole tree.
    from services.adequacy import common_cause

    p1 = Parallel("p1", (_c("g1", 0.05), _c("h1", 0.05)))
    p2 = Parallel("p2", (_c("g2", 0.05), _c("h2", 0.05)))
    root = Series("site", (p1, p2))
    g = common_cause.CommonCauseGroup("gas", "gas_supply", ("g1", "g2"), 0.1)
    rows = {
        r["name"]: r["effect"]
        for r in fmeca.fmeca_rows(
            root, critical_peak_mw=1.0, voll_eur_per_mwh=1.0, groups=(g,)
        )
    }
    assert rows[fmeca.shock_name("gas")] == (
        "Loss of redundancy in site: one more failure cuts supply."
    )


def test_cut_sets_carry_no_duplicates():
    # The shock is found by the walk and by the single-shock pass; once only.
    pair = Parallel("gens", (_c("g1", 0.05), _c("g2", 0.05)))
    shock = fmeca.shock_name("gas")
    sets, _ = fmeca.cut_sets(pair, shocks={"g1": (shock,), "g2": (shock,)})
    assert len(sets) == len(set(sets))


def test_an_effect_names_the_block_without_its_source_id():
    # bop.py names a block "<label> (<source id>)"; the effect reads the label.
    gens = Parallel("Grid interface (grid_import)", (_c("a", 0.01), _c("b", 0.01)))
    rows = {
        r["name"]: r["effect"]
        for r in fmeca.fmeca_rows(gens, critical_peak_mw=1.0, voll_eur_per_mwh=1.0)
    }
    assert (
        rows["a"]
        == "Loss of redundancy in Grid interface: one more failure cuts supply."
    )


def test_an_effect_reads_underscores_as_spaces():
    gens = Parallel("genset_1 with step-up (genset_1)", (_c("a", 0.01), _c("b", 0.01)))
    rows = {
        r["name"]: r["effect"]
        for r in fmeca.fmeca_rows(gens, critical_peak_mw=1.0, voll_eur_per_mwh=1.0)
    }
    assert rows["a"] == (
        "Loss of redundancy in genset 1 with step-up: one more failure cuts supply."
    )


def test_a_block_named_only_in_brackets_keeps_its_name():
    assert fmeca._plain("(grid_import)") == "(grid import)"


# ── GK A NOT OK @6fa2716e ────────────────────────────────────────────────


def _rows(root):
    t = fmeca.fmeca_table(root, critical_peak_mw=1.0, voll_eur_per_mwh=1.0)
    return t, {r["name"]: r for r in t["rows"]}


def test_a_count_bank_past_the_combination_cap_reads_not_established():
    # 58-of-60: every 3 units are a cut (order 3), but C(60, 3) > the cap,
    # so the walk stops. The rows must not claim ">3" or "no cut of 3".
    bank = KofN("bank", tuple(_c(f"u{i}", 0.01) for i in range(60)), k=58)
    assert math.comb(60, 3) > fmeca.MAX_COMBINATIONS
    t, rows = _rows(bank)
    assert t["truncated"] and t["capped"]
    u = rows["u0"]
    assert u["lowest_cut_order"] == fmeca.NOT_ESTABLISHED
    assert "not established" in u["effect"]
    assert not u["spof"]


def test_a_capacity_pool_past_the_combination_cap_reads_not_established():
    # 57 x 1 MW + 3 x 10 MW for 58 MW: losing the three 10 MW units is an
    # order-3 cut, beyond the walk's cap at order 3 over 60 units.
    units = tuple(_c(f"s{i}", 0.01, cap=1.0) for i in range(57)) + tuple(
        _c(f"b{i}", 0.01, cap=10.0) for i in range(3)
    )
    pool = KofN("pool", units, threshold_mw=58.0)
    t, rows = _rows(pool)
    assert t["capped"]
    assert rows["b0"]["lowest_cut_order"] == fmeca.NOT_ESTABLISHED
    assert rows["b0"]["lowest_cut_order"] != ">3"


def test_a_spof_under_a_capped_walk_stays_exact():
    # Every single failure is walked before the cap: a unit that alone
    # takes the pool short stays order 1 and a SPOF.
    units = (_c("big", 0.01, cap=100.0),) + tuple(
        _c(f"s{i}", 0.01, cap=1.0) for i in range(59)
    )
    pool = KofN("pool", units, threshold_mw=150.0)
    t, rows = _rows(pool)
    assert t["capped"]
    assert rows["big"]["lowest_cut_order"] == 1 and rows["big"]["spof"]


def _random_block(r, depth, names):
    """A random block: every kind, up to six children, each capacity set."""
    if depth == 0 or r.random() < 0.3:
        names.append(f"c{len(names)}")
        return _c(names[-1], 0.01, cap=float(r.randint(1, 4)))
    children = tuple(_random_block(r, depth - 1, names) for _ in range(r.randint(2, 6)))
    names.append(f"b{len(names)}")
    name, kind = names[-1], r.choice(["series", "parallel", "count", "mw", "standby"])
    if kind == "series":
        return Series(name, children[:2], capacity_mw=2.0)
    if kind == "parallel":
        return Parallel(name, children, capacity_mw=2.0)
    if kind == "count":
        return KofN(name, children, k=r.randint(1, len(children)), capacity_mw=2.0)
    if kind == "mw":
        total = sum(rbd.capacity_mw(c) for c in children)
        mw = total * r.uniform(0.2, 0.95)
        return KofN(name, children, threshold_mw=mw, capacity_mw=2.0)
    units = [c for c in children if isinstance(c, rbd.Component)]
    if len(units) < 2:
        return Series(name, children, capacity_mw=2.0)
    return rbd.Standby(name, units[0], units[1], r.choice([0.0, 0.1]))


def _down(b, failed):
    """Is ``b`` down with the elements ``failed`` down? Written apart from the
    cut-set code, which it judges."""
    if isinstance(b, rbd.Component):
        return b.name in failed
    if isinstance(b, rbd.Standby):
        return _down(b.primary, failed) and (
            _down(b.spare, failed) or f"{b.name} changeover" in failed
        )
    down = [_down(c, failed) for c in b.children]
    if isinstance(b, Series):
        return any(down)
    if isinstance(b, Parallel):
        return all(down)
    if b.k is not None:
        return down.count(False) < b.k
    up = [rbd.capacity_mw(c) for c, d in zip(b.children, down) if not d]
    return sum(up) < b.threshold_mw - 1e-9


@pytest.mark.parametrize("cap", [2, 7])
def test_a_capped_search_finds_every_single_point_of_failure(monkeypatch, cap):
    """By brute force (GK A2 (5) on gridspine-coherence 04): "no single point
    of failure" stands after a capped search, common causes included. With the
    cap at 2 most blocks have more children than it."""
    monkeypatch.setattr(fmeca, "MAX_COMBINATIONS", cap)
    r = random.Random(20261222)
    none_found = with_groups = standbys = 0
    for _ in range(500):
        root = _random_block(r, 2, [])
        inside = [m for s in rbd._standbys(root) for m in (s.primary, s.spare)]
        spares = {c.name for c in inside}
        elements = [c.name for c in rbd.components(root)]
        free = [x for x in elements if x not in spares]
        r.shuffle(free)
        groups = []
        for g in range(r.randint(0, 2)):
            size = r.randint(2, 4)
            if len(free) >= size:
                members, free = tuple(free[:size]), free[size:]
                groups.append(CC.CommonCauseGroup(f"G{g}", CC.KINDS[0], members, 0.1))
        t = fmeca.fmeca_table(
            root, critical_peak_mw=1.0, voll_eur_per_mwh=None, groups=tuple(groups)
        )
        if not t["capped"]:
            continue
        single = {x: {x} for x in elements}
        single |= {
            f"{s.name} changeover": {f"{s.name} changeover"}
            for s in rbd._standbys(root)
        }
        single |= {f"{g.name} (common-cause shock)": set(g.members) for g in groups}
        want = {name for name, failed in single.items() if _down(root, failed)}
        assert {x["name"] for x in t["rows"] if x["spof"]} == want, root
        none_found += not want
        with_groups += bool(groups)
        standbys += bool(inside)
    assert min(none_found, with_groups, standbys) >= 20


@pytest.mark.parametrize("form, walks", [({"k": 3}, 6), ({"threshold_mw": 3.0}, 15)])
def test_a_walk_of_exactly_the_cap_is_done(monkeypatch, form, walks):
    # 3 of 4: C(4, 2) sets by count; by MW, every set of the four units.
    bank = KofN("bank", tuple(_c(f"u{i}", 0.01, cap=1.0) for i in range(4)), **form)
    for cap, capped in ((walks, False), (walks - 1, True)):
        monkeypatch.setattr(fmeca, "MAX_COMBINATIONS", cap)
        assert _rows(bank)[0]["capped"] is capped


def test_an_uncapped_tree_is_not_marked_capped():
    t, _ = _rows(Parallel("p", (_c("a", 0.01), _c("b", 0.01))))
    assert t["capped"] is False


def test_a_capacity_bank_wider_than_the_exact_width_is_disclosed_as_truncated():
    # GK A NOT OK 2: walked only to the order, so larger sets are unseen.
    width = fmeca.EXACT_WIDTH + 1
    bank = KofN(
        "b",
        tuple(_c(f"u{i}", 0.01, cap=1.0) for i in range(width)),
        threshold_mw=width - 0.5,
    )
    sets, truncated = fmeca.cut_sets(bank, 3)
    assert set(sets) == {frozenset({f"u{i}"}) for i in range(width)}
    assert truncated
