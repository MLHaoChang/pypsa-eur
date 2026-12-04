"""FMECA worksheet rows from the RBD (issue 16): cut sets, SPOFs, criticality."""

from __future__ import annotations

import math

import pytest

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
        (_c("x", 0.01), Parallel("p", (Series("ab", (_c("a", 0.01), _c("b", 0.01))), _c("c", 0.01)))),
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
            Standby("pumps", _c("pump A", 0.01), _c("pump B", 0.01), switch_failure_prob=0.02),
        ),
    )


def test_every_order_one_cut_set_is_a_spof():
    root = _system()
    rows = fmeca.fmeca_rows(root, critical_peak_mw=10.0, voll_eur_per_mwh=1000.0)
    order_one = {next(iter(s)) for s in fmeca.minimal_cut_sets(root) if len(s) == 1}
    assert order_one == {"feeder"}
    assert {r["name"] for r in rows if r["spof"]} == order_one
    feeder = next(r for r in rows if r["name"] == "feeder")
    assert feeder["effect"] == "loss of supply to the critical load"
    assert feeder["recommendation"]
    g1 = next(r for r in rows if r["name"] == "g1")
    assert not g1["spof"] and g1["recommendation"] is None
    assert g1["lowest_cut_order"] == 2
    assert g1["effect"].startswith("loss of redundancy in gens")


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
        (_c("rare", 0.01), Parallel("p", (_c("often a", 0.02, mttr=1.0), _c("often b", 0.02, mttr=1.0)))),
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
    root = Series("r", (_c("gen", 0.01), _c("bess", 0.01), _c("el", 0.01), _c("trafo", 0.01)))
    roles = {"gen": fmeca.ROLE_GENERATION, "bess": fmeca.ROLE_STORAGE,
             "el": fmeca.ROLE_CONVERSION, "trafo": fmeca.ROLE_BRANCH}
    by = {r["name"]: r for r in fmeca.fmeca_rows(
        root, critical_peak_mw=1.0, voll_eur_per_mwh=1.0, roles=roles)}
    assert by["gen"]["redundancy_scenario"] == "n1_generation"
    assert by["bess"]["redundancy_scenario"] == "parallel_storage"
    assert by["el"]["redundancy_scenario"] == "n1_conversion"
    assert by["trafo"]["redundancy_scenario"] is None
    assert "parallel path" in by["trafo"]["recommendation"]
    assert by["gen"]["detection"] == 2
    # A role the caller did not give reads as balance of plant.
    unknown = fmeca.fmeca_rows(Series("r", (_c("x", 0.01),)), critical_peak_mw=1.0,
                               voll_eur_per_mwh=1.0)[0]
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
