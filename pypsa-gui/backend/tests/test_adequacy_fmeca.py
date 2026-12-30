"""FMECA worksheet rows from the RBD (issue 16): cut sets, SPOFs, criticality."""

from __future__ import annotations

import itertools
import math
import random
import time

import pytest

from services.adequacy import fmeca, rbd
from services.adequacy.metrics import HOURS_PER_YEAR
from services.adequacy.rbd import Component, KofN, Parallel, Series, Standby


def _c(name, q, mttr=10.0, cap=0.0):
    return Component(name, q, mttr, cap)


def _down(b, failed, shocks):
    """Is ``b`` down with the elements ``failed``? Read straight off the blocks'
    definitions, with nothing of ``fmeca`` but the names."""
    if isinstance(b, Component):
        return b.name in failed or any(s in failed for s in shocks.get(b.name, ()))
    if isinstance(b, Standby):
        return _down(b.primary, failed, shocks) and (
            _down(b.spare, failed, shocks) or fmeca.changeover_name(b) in failed
        )
    up = [c for c in b.children if not _down(c, failed, shocks)]
    if isinstance(b, Series):
        return len(up) < len(b.children)
    if isinstance(b, Parallel):
        return not up
    if b.k is not None:
        return len(up) < b.k
    return sum(rbd.capacity_mw(c) for c in up) < b.threshold_mw - rbd.MW_TOL


def _elements(b, shocks):
    changeovers = [
        fmeca.changeover_name(s) for s in rbd._standbys(b) if s.switch_failure_prob > 0
    ]
    names = [c.name for c in rbd.components(b)]
    return names + changeovers + sorted({s for own in shocks.values() for s in own})


def _cut_sets(b, shocks=None, max_order=3):
    """Every minimal cut set up to ``max_order``, by trying every combination."""
    shocks = shocks or {}
    return [
        frozenset(some)
        for size in range(1, max_order + 1)
        for some in itertools.combinations(_elements(b, shocks), size)
        if _down(b, set(some), shocks)
        and not any(_down(b, set(some) - {x}, shocks) for x in some)
    ]


def _orders(b, shocks=None, max_order=3):
    """``fmeca.lowest_orders``, checked against every combination."""
    got = fmeca.lowest_orders(b, max_order, shocks=shocks)
    want = {}
    for cut in _cut_sets(b, shocks, max_order):
        for x in cut:
            want[x] = min(want.get(x, len(cut)), len(cut))
    assert got == want
    return got


# ── Lowest cut-set orders: textbook cases ────────────────────────────────


def test_every_element_in_series_is_order_1():
    b = Series("s", (_c("a", 0.01), _c("b", 0.02)))
    assert _orders(b) == {"a": 1, "b": 1}


def test_parallel_order_is_the_number_of_children():
    b = Parallel("p", (_c("a", 0.01), _c("b", 0.02), _c("c", 0.03)))
    assert _orders(b) == {"a": 3, "b": 3, "c": 3}


def test_two_of_three_is_order_2():
    b = KofN("k", (_c("a", 0.01), _c("b", 0.01), _c("c", 0.01)), k=2)
    assert _orders(b) == {"a": 2, "b": 2, "c": 2}


def test_capacity_k_of_n_orders_are_the_minimal_shortfalls():
    # 60 MW needed from 50 + 30 + 20: losing the 50 alone leaves 50 (short);
    # losing 30 + 20 leaves 50 (short); 30 or 20 alone leaves enough.
    b = KofN(
        "k",
        (_c("big", 0.01, cap=50), _c("mid", 0.01, cap=30), _c("small", 0.01, cap=20)),
        threshold_mw=60,
    )
    assert _orders(b) == {"big": 1, "mid": 2, "small": 2}


def test_capacity_exactly_met_is_not_a_cut():
    # 50 MW needed, 30 + 20 left after losing the 50: exactly enough.
    b = KofN(
        "k",
        (_c("big", 0.01, cap=50), _c("mid", 0.01, cap=30), _c("small", 0.01, cap=20)),
        threshold_mw=50,
    )
    assert _orders(b) == {"big": 2, "mid": 2, "small": 2}


def test_capacity_met_but_for_rounding_is_not_a_cut():
    # 0.7 MW needed and 0.7 left after losing the 0.1. In floating point
    # 0.1 + 0.7 - 0.7 is just under 0.1.
    b = KofN("k", (_c("a", 0.01, cap=0.1), _c("b", 0.01, cap=0.7)), threshold_mw=0.7)
    assert _orders(b) == {"b": 1}


def test_standby_orders_include_the_changeover():
    sb = Standby("sb", _c("p", 0.01), _c("s", 0.02), switch_failure_prob=0.05)
    assert _orders(sb) == {"p": 2, "s": 2, "sb changeover": 2}
    no_switch = Standby("sb", _c("p", 0.01), _c("s", 0.02))
    assert _orders(no_switch) == {"p": 2, "s": 2}


def test_nested_orders_and_their_limits():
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
    assert _orders(b) == {"x": 1, "a": 2, "b": 2, "c": 2}
    assert _orders(b, max_order=1) == {"x": 1}
    # Above 3 the search would need more than pairs of blocks: refused, not cut short.
    for order in (0, 4):
        with pytest.raises(ValueError, match="1 to 3"):
            fmeca.lowest_orders(b, order)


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
    order_one = {x for x, order in _orders(root).items() if order == 1}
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
    assert _orders(_wide()) == {"feeder": 1, "a": 2, "b": 2}
    assert frozenset({"u0", "u1", "u2", "u3"}) in _cut_sets(_wide(), max_order=4)
    t3, r3 = _rows(_wide())
    assert t3["truncated"]
    assert r3["u0"]["lowest_cut_order"] == ">3"
    t2 = fmeca.fmeca_table(
        _wide(), critical_peak_mw=1.0, voll_eur_per_mwh=1.0, max_order=2
    )
    assert {r["name"]: r for r in t2["rows"]}["u0"]["lowest_cut_order"] == ">2"
    assert [r["name"] for r in t2["rows"]] == [r["name"] for r in t3["rows"]]
    assert {n for n, r in r3.items() if r["spof"]} == {"feeder"}
    # Not truncated: an absent order is "in no minimal cut set", never ">N".
    assert not _rows(Series("r", (_c("x", 0.1),)))[0]["truncated"]


def test_capacity_k_of_n_wider_than_the_order_is_disclosed():
    b = KofN("k", tuple(_c(f"u{i}", 0.01, cap=10) for i in range(5)), threshold_mw=10)
    assert _orders(b) == {}
    t, rows = _rows(b)
    assert t["truncated"] and {r["lowest_cut_order"] for r in rows.values()} == {">3"}
    assert _cut_sets(b, max_order=5) == [frozenset(f"u{i}" for i in range(5))]


def test_k_of_n_needing_more_failures_than_the_order_is_disclosed():
    b = KofN("k", tuple(_c(f"u{i}", 0.01) for i in range(5)), k=1)
    assert _orders(b) == {}
    assert _rows(b)[0]["truncated"]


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
    shocks = {"g1": (shock,), "g2": (shock,)}
    assert _orders(root, shocks) == {"feeder": 1, shock: 1, "g1": 2, "g2": 2}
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
def test_a_shock_over_every_leg_of_a_wide_bank_is_a_spof(width):
    # Review finding: a 13-of-25 bank fails in C(25, 13) ways, over 5 million;
    # the shock that takes every leg is one failure.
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
    from services.adequacy import common_cause

    pair = Parallel("p", tuple(_c(f"g{i}", 0.05) for i in range(1, 5)))
    shock = fmeca.shock_name("s")
    shocks = {"g1": (shock,), "g2": (shock,)}
    assert _orders(pair, shocks) == {shock: 3, "g3": 3, "g4": 3}
    # The all-four set itself is past the order, and that is disclosed.
    g = common_cause.CommonCauseGroup("s", "gas_supply", ("g1", "g2"), 0.1)
    t, rows = _rows(pair, (g,))
    assert t["truncated"] and rows["g1"]["lowest_cut_order"] == ">3"


def test_a_shock_lets_a_capacity_bank_wider_than_the_exact_width_cut_within_the_order():
    # 13 x 1 MW for 8.5 MW: five units must fail, past order 3 and wider than
    # EXACT_WIDTH. A shock over three units leaves two more to an order-3 cut.
    assert 13 > fmeca.EXACT_WIDTH
    bank = KofN(
        "b", tuple(_c(f"u{i}", 0.01, cap=1.0) for i in range(13)), threshold_mw=8.5
    )
    shock = fmeca.shock_name("s")
    shocks = {f"u{i}": (shock,) for i in range(3)}
    assert _orders(bank, shocks) == {shock: 3} | {f"u{i}": 3 for i in range(3, 13)}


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
    assert _orders(bank) == {f"u{i}": 1 for i in range(width)}
    assert not _rows(bank)[0]["truncated"]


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


def _rows(root, groups=()):
    t = fmeca.fmeca_table(
        root, critical_peak_mw=1.0, voll_eur_per_mwh=1.0, groups=groups
    )
    return t, {r["name"]: r for r in t["rows"]}


def test_a_wide_count_bank_reads_its_exact_order():
    # 58-of-60: every 3 units are a cut, one of 34,220. The search once stopped
    # at 20,000 and the rows read "not established".
    bank = KofN("bank", tuple(_c(f"u{i}", 0.01) for i in range(60)), k=58)
    t, rows = _rows(bank)
    assert not t["truncated"] and not t["capped"]
    assert {r["lowest_cut_order"] for r in rows.values()} == {3}
    assert {r["effect"] for r in rows.values()} == {
        "Loss of redundancy in bank: 2 more failures cut supply."
    }
    assert not rows["u0"]["spof"]


def test_an_element_beside_a_wide_bank_reads_its_exact_order():
    # Issue 38: x with any two of the 201 units cuts supply. The bank has 20,100
    # pairs, past the old stop at 20,000, and x read ">3".
    bank = KofN("bank", tuple(_c(f"u{i}", 0.001) for i in range(201)), k=200)
    root = Parallel("site", (_c("x", 0.01), bank))
    t, rows = _rows(root)
    assert {r["lowest_cut_order"] for r in rows.values()} == {3}
    assert rows["x"]["effect"] == (
        "Loss of redundancy in site: 2 more failures cut supply."
    )
    assert not t["truncated"]


def test_a_wide_capacity_pool_reads_its_exact_orders():
    # 57 x 1 MW + 3 x 10 MW for 58 MW: 29 MW to spare. The three 10 MW units
    # together are an order-3 cut; a 1 MW unit needs two of them and more.
    units = tuple(_c(f"s{i}", 0.01, cap=1.0) for i in range(57)) + tuple(
        _c(f"b{i}", 0.01, cap=10.0) for i in range(3)
    )
    pool = KofN("pool", units, threshold_mw=58.0)
    t, rows = _rows(pool)
    assert t["truncated"] and not t["capped"]
    assert {rows[f"b{i}"]["lowest_cut_order"] for i in range(3)} == {3}
    assert {rows[f"s{i}"]["lowest_cut_order"] for i in range(57)} == {">3"}
    assert "Larger ones were not checked" in rows["s0"]["effect"]


def test_a_spof_in_a_wide_pool_is_exact():
    # A unit that alone takes the pool short is order 1 and a SPOF.
    units = (_c("big", 0.01, cap=100.0),) + tuple(
        _c(f"s{i}", 0.01, cap=1.0) for i in range(59)
    )
    pool = KofN("pool", units, threshold_mw=150.0)
    t, rows = _rows(pool)
    assert not t["capped"]
    assert rows["big"]["lowest_cut_order"] == 1 and rows["big"]["spof"]
    assert not any(rows[f"s{i}"]["spof"] for i in range(59))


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
    assert _orders(bank) == {f"u{i}": 1 for i in range(width)}
    assert _rows(bank)[0]["truncated"]


def test_a_wide_pool_that_is_short_from_the_start():
    # 13 x 1 MW for 20 MW: every unit reads as a single point of failure, and a
    # pool this wide is disclosed as truncated whatever it can spare.
    pool = KofN(
        "p", tuple(_c(f"u{i}", 0.01, cap=1.0) for i in range(13)), threshold_mw=20.0
    )
    t, rows = _rows(pool)
    assert {r["lowest_cut_order"] for r in rows.values()} == {1}
    assert t["truncated"]


# ── Exact orders against every combination (issue 38) ────────────────────


def _random_diagram(rng):
    count = itertools.count()

    def unit():
        cap = float(rng.choice([1, 1, 2, 3, 5]))
        return _c(f"c{next(count)}", 0.1, cap=cap)

    def block(depth):
        if depth == 0 or rng.random() < 0.35:
            return unit()
        name, kind = f"b{next(count)}", rng.choice("spkct")
        own = float(rng.choice([1, 2, 4]))
        if kind == "t":
            return Standby(name, unit(), unit(), rng.choice([0, 0.1]), capacity_mw=own)
        kids = tuple(block(depth - 1) for _ in range(rng.randint(2, 4)))
        if kind == "s":
            return Series(name, kids, capacity_mw=own)
        if kind == "p":
            return Parallel(name, kids, capacity_mw=own)
        if kind == "k":
            return KofN(name, kids, k=rng.randint(1, len(kids)), capacity_mw=own)
        most = sum(rbd.capacity_mw(c) for c in kids)
        need = max(0.5, rng.random() * most)
        return KofN(name, kids, threshold_mw=need, capacity_mw=own)

    b = Series("site", (block(3), block(2)))
    spares = {c.name for s in rbd._standbys(b) for c in (s.primary, s.spare)}
    free = [c.name for c in rbd.components(b) if c.name not in spares]
    shocks = {}
    for g in range(rng.randint(0, 3)):
        for m in rng.sample(free, min(len(free), rng.randint(2, 4))):
            shocks[m] = (*shocks.get(m, ()), f"shock {g}")
    return b, shocks


@pytest.mark.parametrize("seed", range(8))
def test_orders_equal_every_combination_on_random_diagrams(seed):
    rng = random.Random(seed)
    tried = {"standby": 0, "shocks": 0, "order 3": 0}
    done = 0
    while done < 40:
        b, shocks = _random_diagram(rng)
        if len(_elements(b, shocks)) > 18:
            continue
        orders = _orders(b, shocks)
        done += 1
        tried["standby"] += bool(rbd._standbys(b))
        tried["shocks"] += bool(shocks)
        tried["order 3"] += 3 in orders.values()
    assert min(tried.values()) >= 5, tried


def _pair(name):
    units = (_c(f"{name}1", 0.01), _c(f"{name}2", 0.01))
    return Parallel(name, units, capacity_mw=1.0)


@pytest.mark.parametrize(
    "root, truncated",
    [
        # Two pairs in parallel: the one cut takes all four units.
        (Parallel("p", (_pair("a"), _pair("b"))), True),
        (KofN("p", (_pair("a"), _pair("b"), _c("x", 0.01)), k=2), True),
        # One failing child is enough, and none takes more than two units.
        (KofN("p", (_pair("a"), _pair("b"), _c("x", 0.01)), k=3), False),
        # The two pairs weigh by capacity: both must be lost, four units.
        (KofN("p", (_pair("a"), _pair("b")), threshold_mw=1.0), True),
        (KofN("p", (_pair("a"), _c("x", 0.01, cap=1.0)), threshold_mw=1.0), False),
        # Four units in parallel inside a block that can spare them.
        (
            KofN(
                "p",
                (
                    Parallel(
                        "a", tuple(_c(f"u{i}", 0.01) for i in range(4)), capacity_mw=1.0
                    ),
                    _c("x", 0.01, cap=5.0),
                ),
                threshold_mw=5.0,
            ),
            True,
        ),
    ],
)
def test_truncated_counts_the_units_inside_nested_blocks(root, truncated):
    assert _rows(root)[0]["truncated"] is truncated


@pytest.mark.parametrize("width, truncated", [(14, False), (15, True)])
def test_a_shared_cause_widens_the_pool_that_is_looked_at_whole(width, truncated):
    # Every unit alone is a shortfall, so no cut is larger than one.
    from services.adequacy import common_cause

    units = tuple(_c(f"u{i}", 0.01, cap=1.0) for i in range(width))
    pool = KofN("b", units, threshold_mw=width - 0.5)
    g = common_cause.CommonCauseGroup("g", "gas_supply", ("u0", "u1"), 0.1)
    assert _rows(pool, (g,))[0]["truncated"] is truncated


@pytest.mark.parametrize("seed", range(4))
def test_truncated_is_said_whenever_a_larger_cut_exists(seed):
    rng = random.Random(100 + seed)
    said = {True: 0, False: 0}
    while sum(said.values()) < 40:
        b, shocks = _random_diagram(rng)
        if len(_elements(b, shocks)) > 11:
            continue
        width = fmeca.EXACT_WIDTH_SHARED if shocks else fmeca.EXACT_WIDTH
        truncated = fmeca._largest_cut(b, 3, width) > 3
        larger = [c for c in _cut_sets(b, shocks, max_order=11) if len(c) > 3]
        assert truncated or not larger, (b, larger)
        said[truncated] += 1
    assert min(said.values()) >= 5, said


def test_two_wide_blocks_side_by_side():
    # Two paths in series: x beside a 200-of-201 bank (x and two units are a cut),
    # and a second such bank alone (two units are).
    banks = [
        KofN(f"b{j}", tuple(_c(f"u{j}_{i}", 0.001) for i in range(201)), k=200)
        for j in range(2)
    ]
    root = Series(
        "site",
        (Parallel("p", (_c("x", 0.01), banks[0])), Parallel("q", tuple(banks[1:]))),
    )
    orders = fmeca.lowest_orders(root)
    assert orders.pop("x") == 3
    assert {v for k, v in orders.items() if k.startswith("u0")} == {3}
    assert {v for k, v in orders.items() if k.startswith("u1")} == {2}
    assert len(orders) == 402


def test_three_long_strings_in_parallel_are_quick():
    # 40 x 40 x 40 cut sets: listing them took 54 s, the orders take milliseconds.
    strings = tuple(
        Series(f"s{j}", tuple(_c(f"u{j}_{i}", 0.01) for i in range(40)))
        for j in range(3)
    )
    start = time.perf_counter()
    orders = fmeca.lowest_orders(Parallel("p", strings))
    assert time.perf_counter() - start < 5
    assert set(orders.values()) == {3} and len(orders) == 120


def test_a_search_past_pairs_is_refused():
    view = fmeca._view(_c("a", 0.1), {})
    with pytest.raises(ValueError, match="more than pairs"):
        fmeca._reach(view, "a", frozenset(), 3)
