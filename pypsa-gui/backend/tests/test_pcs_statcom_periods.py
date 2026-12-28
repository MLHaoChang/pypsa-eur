"""Integrated-design issue 39, PR 2: the converter (PCS) and STATCOM rows in one solve over several investment periods, and the grid
checks that read them.

A converter's oversize counts in the periods its battery stands in, the STATCOM is bought per period and stays,
each row reads its own period's hours, and every size costs its typed annual cost in the periods it stands, at the
period's weight. The hand values use the constants of `test_pcs_statcom` (generic, "assumed").
"""

from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from project_templates import eh_templates
from services.adequacy import sizing_loop_runner as slr
from services.solver import pcs_statcom as ps
from services.solver import solve_rules
from services.solver.pcs_statcom import PcsStatcomRefusal, solution, standing, tag_pcs
from services.solver.sizing_cuts import tag_gfm
from tests import test_pcs_statcom as flat

EARLY, LATE = 2030, 2035
WEIGHTS = {EARLY: 5.0, LATE: 10.0}
#: Mvar needed per MW of load when the grid Link carries exactly the load.
NEED = flat.TAN_LOAD + flat.K_LOSS - flat.TAN_REQ
#: Mvar of a 10 MW converter at its full oversize, 2 MVA.
PCS_MVAR = 2.0 * math.sqrt(11.0)


def _site(loads: dict, *, battery=(), weights=None):
    """The campus with the hours `loads` gives each period, together one year. `battery` = (build_year, lifetime)
    of a 10 MW battery that never dispatches."""
    hours = [(p, h) for p, values in loads.items() for h in range(len(values))]
    values = [v for p in loads for v in loads[p]]
    n = flat._campus(values, [v * flat.TAN_LOAD for v in values])
    n.set_snapshots(pd.MultiIndex.from_tuples(hours, names=["period", "timestep"]))
    n.investment_periods = list(loads)
    n.loads_t.p_set["dc"] = np.asarray(values, dtype=float)
    n.loads_t.q_set["dc"] = np.asarray(values, dtype=float) * flat.TAN_LOAD
    n.snapshot_weightings.loc[:, :] = [[8760.0 / len(loads[p])] * 3 for p, _ in hours]
    for p in loads:
        n.investment_period_weightings.loc[p, ["objective", "years"]] = (
            weights or WEIGHTS
        )[p]
    if battery:
        flat._bess(n, "small", 10.0)
        n.stores.loc["small", ["build_year", "lifetime"]] = battery
        for end in ("charger", "discharger"):
            n.links.loc[f"small {end}", ["build_year", "lifetime"]] = battery
    return n


def _solve(n, after=None):
    status, condition = n.optimize(
        solver_name="highs",
        extra_functionality=flat._then(n, after),
        multi_investment_periods=True,
    )
    assert status == "ok", condition
    return solution(n)


def _sizes(n):
    return {
        p: (at["q_ss"], at["s_x"].to_dict())
        for p, at in ((p, standing(n, p)) for p in n.investment_periods)
    }


def _equipment_cost(n):
    """The converter and STATCOM part of the solved objective: all of it but the energy at 10 EUR/MWh."""
    w = n.snapshot_weightings.objective.mul(
        n.investment_period_weightings.objective, level=0
    )
    energy = float((n.generators_t.p["import"] * w).sum()) * 10.0
    return float(n.objective) - energy


# ── by hand ──────────────────────────────────────────────────────────────────


def check_a_retired_converter():
    """100 MW then 105 MW; the battery stands in 2030 only. 2030: 24.807 - 6.633 = 18.174 Mvar of STATCOM; 2035:
    all 26.048 Mvar."""
    n = _site({EARLY: [100.0], LATE: [105.0]}, battery=(EARLY, 5.0))
    _solve(n)
    got = _sizes(n)
    assert got[EARLY] == (
        pytest.approx(100 * NEED - PCS_MVAR, rel=1e-6),
        {"small": pytest.approx(2.0, rel=1e-6)},
    )
    assert got[LATE] == (pytest.approx(105 * NEED, rel=1e-6), {})
    assert got[EARLY][0] == pytest.approx(18.174, abs=1e-3) and got[LATE][
        0
    ] == pytest.approx(26.047, abs=1e-3)
    e_nom = float(
        n.stores.at["small", "e_nom_opt"]
    )  # its energy costs 1 EUR/MWh a year, in 2030 only
    assert _equipment_cost(n) == pytest.approx(
        flat.C_STATCOM * (5 * got[EARLY][0] + 10 * got[LATE][0])
        + 5 * flat.C_PCS * 2.0
        + 5 * e_nom,
        rel=1e-6,
    )


def check_a_converter_bought_later():
    """60 MW then 105 MW; the battery stands from 2035. 2030: all 14.884 Mvar; 2035: 26.048 - 6.633 = 19.415."""
    n = _site({EARLY: [60.0], LATE: [105.0]}, battery=(LATE, 25.0))
    _solve(n)
    got = _sizes(n)
    assert got[EARLY] == (pytest.approx(60 * NEED, rel=1e-6), {})
    assert got[LATE] == (
        pytest.approx(105 * NEED - PCS_MVAR, rel=1e-6),
        {"small": pytest.approx(2.0, rel=1e-6)},
    )
    e_nom = float(n.stores.at["small", "e_nom_opt"])
    assert _equipment_cost(n) == pytest.approx(
        flat.C_STATCOM * (5 * got[EARLY][0] + 10 * got[LATE][0])
        + 10 * (flat.C_PCS * 2.0 + e_nom),
        rel=1e-6,
    )


def check_each_period_reads_its_own_hours():
    """The peak hour is the second of 2030 and the first of 2035."""
    n = _site({EARLY: [40.0, 60.0], LATE: [105.0, 50.0]})
    _solve(n)
    assert {p: q for p, (q, _) in _sizes(n).items()} == {
        EARLY: pytest.approx(60 * NEED, rel=1e-6),
        LATE: pytest.approx(105 * NEED, rel=1e-6),
    }


HAND = [
    check_a_retired_converter,
    check_a_converter_bought_later,
    check_each_period_reads_its_own_hours,
]


@pytest.mark.parametrize("check", HAND)
def test_by_hand(check):
    check()


def _all_stand(n, periods):
    stores, _ = ps.pcs_statcom_tags(n)
    return {p: [] if stores is None else list(stores.index) for p in periods}


@pytest.mark.parametrize(
    "attr, mutant, check",
    [
        ("_standing_stores", _all_stand, check_a_retired_converter),
        ("_standing_stores", _all_stand, check_a_converter_bought_later),
        (
            "hours_in",
            lambda index, period: np.arange(len(index)),
            check_each_period_reads_its_own_hours,
        ),
        (
            "hours_in",
            lambda index, period: np.flatnonzero(
                index.get_level_values(0) == index[0][0]
            ),
            check_each_period_reads_its_own_hours,
        ),
    ],
)
def test_a_wrong_period_fails_the_hand_case(monkeypatch, attr, mutant, check):
    monkeypatch.setattr(ps, attr, mutant)
    with pytest.raises(AssertionError):
        check()


def test_a_statcom_once_bought_stays_and_is_paid_for():
    n = _site({EARLY: [105.0], LATE: [60.0]})
    sol = _solve(n)
    assert {p: at["q_ss"] + at["q_dyn"] for p, at in sol["by_period"].items()} == {
        p: pytest.approx(105 * NEED, rel=1e-6) for p in WEIGHTS
    }
    assert sol["q_ss"] + sol["q_dyn"] == pytest.approx(105 * NEED, rel=1e-6)
    assert _equipment_cost(n) == pytest.approx(
        15 * flat.C_STATCOM * 105 * NEED, rel=1e-6
    )


def _late_grid_link():
    """The grid Link stands from 2035; a unit on site carries 2030."""
    n = _site({EARLY: [60.0], LATE: [105.0]})
    n.links.loc["trafo", ["build_year", "lifetime"]] = (LATE, 25.0)
    n.add(
        "Generator",
        "own",
        bus="campus",
        p_nom=60.0,
        build_year=EARLY,
        lifetime=5.0,
        marginal_cost=50.0,
    )
    _solve(n)
    return n


def test_no_statcom_before_the_grid_link_stands():
    n = _late_grid_link()
    assert {p: q for p, (q, _) in _sizes(n).items()} == {
        EARLY: 0.0,
        LATE: pytest.approx(105 * NEED, rel=1e-6),
    }


def test_no_statcom_after_the_grid_link_retired():
    n = _site({EARLY: [105.0], LATE: [60.0]})
    n.links.loc["trafo", ["build_year", "lifetime"]] = (EARLY, 5.0)
    n.add(
        "Generator",
        "own",
        bus="campus",
        p_nom=60.0,
        build_year=LATE,
        lifetime=25.0,
        marginal_cost=50.0,
    )
    _solve(n)
    assert {p: q for p, (q, _) in _sizes(n).items()} == {
        EARLY: pytest.approx(105 * NEED, rel=1e-6),
        LATE: 0.0,
    }


def test_a_dynamic_floor_counts_per_period():
    """A floor on the dynamic slice in 2035 leaves 2030 without one."""
    n = _site({EARLY: [60.0], LATE: [105.0]})

    def floor(n, sns):
        n.model.add_constraints(
            ps._at(n.model["Statcom-q_dyn"], LATE) >= 3.0, name="Test-q_dyn"
        )

    _solve(n, floor)
    assert (standing(n, EARLY)["q_dyn"], standing(n, LATE)["q_dyn"]) == (
        0.0,
        pytest.approx(3.0, abs=1e-9),
    )

    # The flicker check gets the Mvar free in the worst period: what the loss chord leaves over the exact loss,
    # 3.75 Mvar at 60 MW, and 1.84 at 105 MW with the 3 Mvar on top.
    def spare(mw):
        return flat.K_LOSS * mw - flat.X_TR * (mw / flat.PF_TR) ** 2 / flat.S_N

    _, free = slr._pq(n, _inputs(), STATE, n.links_t.p0["trafo"], flat.S_N)
    assert spare(60) < spare(105) + 3.0
    assert min(free.values()) == free[EARLY] == pytest.approx(spare(60), rel=1e-6)


def _envelope(swing, **by_year):
    """A swing for the whole plan, or one a load phase: ``y2030=40.0``."""
    return {
        "max": {
            "swing_mw": swing,
            "oscillation_amplitude_mw": 0.0,
            "oscillation_period_s": 1.0,
        },
        "phases": [
            {"cod": f"{year[1:]}-01-01", "swing_mw": mw} for year, mw in by_year.items()
        ],
    }


def _flicker_site(it_load=None):
    """A swing of 10 MW and 4 Mvar at the grid Link, of which only the 10 MW may stay: 4 Mvar of dynamic power."""
    from services.solver import sizing_cuts as SC

    n = _site({EARLY: [60.0], LATE: [105.0]})
    if it_load is not None:
        n.add("Load", "it_load", bus=n.loads.at["dc", "bus"], p_set=it_load)
    psi = math.atan(4.0)
    SC.tag_cuts(
        n,
        "trafo",
        {"pst_rhs_mva": 10.0 * math.cos(psi)},
        swing_mw=10.0,
        tan_phi_swing=0.4,
        xr=4.0,
    )
    _solve(n, lambda n, sns: SC._add_rows(n, sns, *SC._check(n), lambda said: None))
    return n


@pytest.mark.parametrize(
    ("it_load", "early"),
    [(None, 4.0), ([1e-3, 1e-3], 4.0), ([0.0, 1e-3], 0.0)],
)
def test_flicker_counts_the_dynamic_power_that_stands_in_each_period_the_load_swings(
    it_load, early
):
    """The STATCOM grows with the load, so 2035 has more of it: 2030 still needs its own 4 Mvar, unless the IT
    load takes nothing then."""
    n = _flicker_site(it_load)
    cfg = SimpleNamespace(envelope_floors={})
    # A plan from before held 4 Mvar in 2030 too, so it is out of date where 2030 is left out now.
    assert solve_rules._smoothing_per_period(n, cfg) is (early == 0.0)
    n.links["pst_tan_phi_swing"] = (
        0.0  # no reactive swing: no dynamic power in any period, then or now
    )
    assert solve_rules._smoothing_per_period(n, cfg) is False
    n.links["pst_tan_phi_swing"] = 0.4
    n.model.solver_model = None
    late_link = n.copy()
    late_link.links.loc["trafo", "build_year"] = LATE
    assert solve_rules._smoothing_per_period(late_link, cfg) is True
    late_link.links["cut_pst_rhs_mva"] = np.nan  # no flicker limit
    assert solve_rules._smoothing_per_period(late_link, cfg) is False
    at = {p: standing(n, p)["q_dyn"] for p in (EARLY, LATE)}
    assert at == {EARLY: pytest.approx(early, abs=1e-6), LATE: pytest.approx(4.0)}
    _, free = slr._pq(n, _inputs(), STATE, n.links_t.p0["trafo"], flat.S_N)
    assert set(free) == {EARLY, LATE} and free[LATE] >= 4.0
    inp = _inputs(envelope=_envelope(10.0))
    assert [p for p, *_ in slr._pst_pairs(n, inp, {}, free)] == (
        [EARLY, LATE] if early else [LATE]
    )


def _pst_of(n, envelope, tan_phi, xr, limit_mva, free):
    """The runner's flicker check with a limit of ``limit_mva``, at the envelope's 60 steps a minute."""
    from services.solver import sizing_cuts as SC

    rate = slr._gridspine()[1].changes_per_min(60.0)
    inp = _inputs(
        envelope=envelope,
        ramp_mw_per_min=10.0,
        simulated_floors=None,
        xr=xr,
        pst_limit=limit_mva / SC.pst_rhs_mva(1.0, rate, 200.0),
        xr_source=slr.XR_SOURCE_PROJECT,
    )
    with pytest.MonkeyPatch.context() as m:
        m.setattr(slr, "_tan_phi", lambda inp: tan_phi)
        return slr._pst(n, inp, STATE, {}, free)


@pytest.mark.parametrize("limit, ok", [(80.0, True), (70.0, False)])
def test_what_one_period_lacks_is_not_added_to_what_another_lacks(
    monkeypatch, limit, ok
):
    """GK A2, by hand: a swing of 100 MW and 50 Mvar at X/R 1. 2030 has a battery of 100 MW and no STATCOM, 50 / √2 =
    35.4 MVA; 2035 has 50 Mvar and no battery, 100 / √2 = 70.7 MVA. Together they would read 106.1."""
    n = _site({EARLY: [60.0], LATE: [105.0]})
    monkeypatch.setattr(
        slr, "smoothing_held", lambda n, slices: {EARLY: 100.0, LATE: 0.0}
    )
    monkeypatch.setattr(slr, "_slices", lambda n, var: {})
    monkeypatch.setattr(
        slr, "standing", lambda n, p: {"q_dyn": {EARLY: 0.0, LATE: 50.0}[p]}
    )
    monkeypatch.setattr(slr, "has_smoothing_battery", lambda n: True)
    monkeypatch.setattr(slr, "smoothing_reaches", lambda n: {EARLY: (100.0, 0.0)})
    out = _pst_of(n, _envelope(100.0), 0.5, 1.0, limit, {EARLY: 0.0, LATE: 50.0})
    assert out["ok"] is ok
    assert out["value"] / out["limit"] == pytest.approx(100.0 / math.sqrt(2) / limit)


@pytest.mark.parametrize("limit, ok", [(29.0, True), (28.0, False)])
def test_flicker_reads_the_swing_of_each_periods_load_phase(monkeypatch, limit, ok):
    """GK A2: 40 MW from 2030, 100 MW from 2035, X/R 1. Without a battery 2030 leaves 40 / √2 = 28.3 MVA; 2035 has 100 MW
    of batteries and leaves nothing. With 100 MW in 2030 too, it read 70.7."""
    n = _site({EARLY: [60.0], LATE: [105.0]})
    monkeypatch.setattr(slr, "smoothing_held", lambda n, s: {EARLY: 0.0, LATE: 100.0})
    monkeypatch.setattr(slr, "_slices", lambda n, var: {})
    monkeypatch.setattr(slr, "standing", lambda n, p: {"q_dyn": 0.0})
    monkeypatch.setattr(slr, "has_smoothing_battery", lambda n: True)
    monkeypatch.setattr(slr, "_none_in_service", lambda n: None)
    monkeypatch.setattr(
        slr, "smoothing_reaches", lambda n: {EARLY: (5.0, 0.0), LATE: (100.0, 0.0)}
    )
    envelope = _envelope(100.0, y2030=40.0, y2035=100.0)
    out = _pst_of(n, envelope, 0.0, 1.0, limit, {EARLY: 0.0, LATE: 0.0})
    assert out["ok"] is ok
    assert out["value"] / out["limit"] == pytest.approx(40.0 / math.sqrt(2) / limit)
    if not ok:  # 5 MW help in 2030, so a cut is handed on, down to what that leaves
        assert out["cut"]["pst_rhs_mva"] >= 35.0 / math.sqrt(2)
    out = _pst_of(n, envelope, 0.0, 1.0, 20.0, {EARLY: 0.0, LATE: 0.0})
    assert out["lever"] == "none" and out["note"].startswith(
        "The load's swing of 40 MW leaves a step of at least 24.75 MVA, and the limit allows 20 MVA. "
        "The smoothing batteries reach 5 MW at most in 2030."
    )


def test_the_flicker_row_takes_the_swing_of_each_period():
    """40 MW and 20 Mvar in 2030, 100 MW and 50 Mvar in 2035, no battery and no active part allowed for: each period's
    STATCOM covers what its own swing leaves above the limit."""
    from services.solver import sizing_cuts as SC

    n = _site({EARLY: [60.0], LATE: [105.0]})
    SC.tag_cuts(
        n,
        "trafo",
        {"pst_rhs_mva": 80.0},
        swing_mw=100.0,
        tan_phi_swing=2.0,
        xr=1.0,
        swing_by_period={EARLY: 40.0},
    )
    _solve(n, lambda n, sns: SC._add_rows(n, sns, *SC._check(n), lambda said: None))
    # 0.7071 (P + Q - q) <= 80, so q >= 3 P - 113.14: 6.9 Mvar in 2030 and 186.9 in 2035
    room = 80.0 * math.sqrt(2)
    assert standing(n, EARLY)["q_dyn"] == pytest.approx(3 * 40.0 - room)
    assert standing(n, LATE)["q_dyn"] == pytest.approx(3 * 100.0 - room)
    SC.tag_cuts(n, "trafo", {}, swing_mw=100.0)
    assert SC.pst_swing(n, EARLY, 100.0) == 100.0  # the next round starts afresh


def test_the_flicker_row_pairs_what_each_period_has():
    """The same table in the solve: at 80 MVA nothing more is bought than 2030's battery and 2035's Mvar."""
    from services.solver import sizing_cuts as SC

    n = _site({EARLY: [60.0], LATE: [105.0]})
    SC.tag_cuts(
        n, "trafo", {"pst_rhs_mva": 80.0}, swing_mw=100.0, tan_phi_swing=0.5, xr=1.0
    )

    def rows(n, sns):
        m = n.model
        held = m.add_variables(
            lower=0,
            coords=[pd.Index(["b"], name="name")],
            name="EnvelopeFloor-p_smooth",
        )
        SC._add_rows(n, sns, *SC._check(n), log.append)
        m.add_constraints(held.sum() == 0, name="Test-no_battery")

    log = []
    _solve(n, rows)
    assert log == ["6 sizing-cut rows on link trafo"]
    # without a battery 70.7 MVA of the 80 are the active swing: each period needs 50 - 9.3 * sqrt(2) = 36.9 Mvar itself
    need = 50.0 - (80.0 - 100.0 / math.sqrt(2)) * math.sqrt(2)
    for p in (EARLY, LATE):
        assert standing(n, p)["q_dyn"] == pytest.approx(need)
    names = [c for c in n.model.constraints if c.startswith("Sizing-pst")]
    assert len(names) == 6 and "Sizing-pst" not in names


@pytest.mark.parametrize(
    "since, until, periods",
    [
        (EARLY, 99, [EARLY, LATE]),
        (LATE, 99, [LATE]),
        (EARLY, LATE - EARLY, [EARLY]),
        (LATE + 50, 99, [EARLY, LATE]),  # in no period: none is left out
    ],
)
def test_flicker_is_limited_where_the_grid_link_stands(since, until, periods):
    from services.solver import sizing_cuts as SC

    n = _site({EARLY: [60.0], LATE: [105.0]})
    n.links.loc["trafo", ["build_year", "lifetime"]] = [since, until]
    assert SC.pst_periods(n, "trafo") == periods


def test_the_period_with_the_least_dynamic_power_sets_the_step_the_next_cut_starts_from():
    """2035 has the larger STATCOM and 8 Mvar of dynamic power, 2030 its 4: the step the row allowed is that of 2030."""
    from services.solver import sizing_cuts as SC

    n = _flicker_site()
    seen = []

    def later(n, sns):
        SC._add_rows(n, sns, *SC._check(n), lambda said: None)
        n.model.add_constraints(
            ps._at(n.model["Statcom-q_dyn"], LATE) >= 8.0, name="Test-q_dyn"
        )

    _solve(n, later)
    assert solution(n)["q_dyn"] == pytest.approx(8.0)
    real = SC.pst_step_mva
    with pytest.MonkeyPatch.context() as m:
        m.setattr(SC, "pst_step_mva", lambda *a: seen.append(a[2]) or real(*a))
        m.setattr(slr, "_tan_phi", lambda inp: 0.4)
        # A limit just above what 10 MW alone would cause, so that a tighter row can help.
        rate = slr._gridspine()[1].changes_per_min(60.0)
        limit = (10.0 * math.cos(math.atan(4.0)) + 0.1) / SC.pst_rhs_mva(
            1.0, rate, 200.0
        )
        inp = _inputs(
            envelope=_envelope(10.0),
            xr=4.0,
            pst_limit=limit,
            xr_source=slr.XR_SOURCE_PROJECT,
        )
        out = slr._pst(
            n, inp, STATE, {"p_sm": 0.0, "q_dyn": 8.0}, {EARLY: 1.0, LATE: 5.0}
        )
    assert not out["ok"] and seen[0] == 1.0 and seen[-1] == pytest.approx(4.0)


def test_freed_steady_mvar_serve_as_dynamic_mvar():
    """100 MW in both periods, a converter from 2035 and a dynamic floor of 5 Mvar then: 2035 needs 18.174 steady
    + 5 dynamic, less than the 24.807 Mvar bought in 2030, so nothing is bought in 2035."""
    n = _site({EARLY: [100.0], LATE: [100.0]}, battery=(LATE, 25.0))

    def floor(n, sns):
        n.model.add_constraints(
            ps._at(n.model["Statcom-q_dyn"], LATE) >= 5.0, name="Test-q_dyn"
        )

    _solve(n, floor)
    late = standing(n, LATE)
    assert (
        late["q_ss"] + late["q_dyn"] == pytest.approx(100 * NEED, rel=1e-6)
        and late["q_dyn"] >= 5.0 - 1e-9
    )


# ── one period alone ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("weight", [1.0, 5.0])
def test_one_period_alone_equals_the_flat_network(weight):
    one = _site({EARLY: [105.0, 60.0]}, battery=(EARLY, 25.0), weights={EARLY: weight})
    got = _solve(one)
    n = flat._campus([105.0, 60.0], [105.0 * flat.TAN_LOAD, 60.0 * flat.TAN_LOAD])
    flat._bess(n, "small", 10.0)
    want = flat._solve(n)
    assert (got["q_ss"], got["q_dyn"], got["s_x"].to_dict()) == (
        want["q_ss"],
        want["q_dyn"],
        want["s_x"].to_dict(),
    )
    assert float(one.objective) == pytest.approx(weight * float(n.objective), rel=1e-12)


# ── the record and the cost ──────────────────────────────────────────────────


@pytest.mark.parametrize("discounted", [False, True])
def test_the_cost_of_each_period_is_reported_and_the_objective_reconciles(
    tmp_path, discounted
):
    from services.results.cost_breakdown import compute_cost_breakdown
    from services.results.objective_decomposition import compute_objective_decomposition
    from services.solver_service import SolverConfig

    n = _site({EARLY: [100.0], LATE: [105.0]}, battery=(EARLY, 5.0))
    cfg = flat._run(
        n, SolverConfig(multi_investment_periods=True, auto_discount_periods=discounted)
    )
    for net in (n, flat._round_trip(n, tmp_path)):
        assert net.stores.at["small", "pcs_s_x_opt"] == pytest.approx(2.0, rel=1e-6)
        assert net.links.at["trafo", "statcom_q_ss_opt"] == pytest.approx(
            105 * NEED, rel=1e-6
        )
        cb = compute_cost_breakdown(net, cfg)
        _, by_period = flat._pq_rows(cb)
        assert by_period[EARLY]["PCS/STATCOM"] == pytest.approx(
            5 * (flat.C_STATCOM * (100 * NEED - PCS_MVAR) + flat.C_PCS * 2.0), rel=1e-6
        )
        assert by_period[LATE]["PCS/STATCOM"] == pytest.approx(
            10 * flat.C_STATCOM * 105 * NEED, rel=1e-6
        )
        dec = compute_objective_decomposition(net, cb, cfg)
        assert abs(dec["residual_gap_eur"]) <= 1e-6 * abs(dec["lp_total"]), dec
    ps.clear_solution(n)
    assert ps.STANDING_KEY not in n.meta


def _report(n, strategy):
    """The solved network's PCS/STATCOM cost per period in the cost report, EUR."""
    from services.results.cost_breakdown import compute_cost_breakdown
    from services.solver_service import SolverConfig

    cfg = flat._run(
        n, SolverConfig(solve_strategy=strategy, multi_investment_periods=True)
    )
    _, by_period = flat._pq_rows(compute_cost_breakdown(n, cfg))
    return {p: row.get("PCS/STATCOM", 0.0) for p, row in by_period.items()}


@pytest.mark.parametrize(
    "loads, battery, want",
    [
        # 26.048 Mvar from 2030 on, though 2035 needs only 14.884: 8,000 EUR a year, 5 and 10 years.
        ((105.0, 60.0), (), {EARLY: 1_041_900, LATE: 2_083_800}),
        # 14.884 Mvar in 2030, 26.048 in 2035.
        ((60.0, 105.0), (), {EARLY: 595_400, LATE: 2_083_800}),
        # 18.174 Mvar and 2 MVA of converter in 2030; the battery is gone in 2035: 26.048 Mvar alone.
        ((100.0, 105.0), (EARLY, 5.0), {EARLY: 786_950, LATE: 2_083_800}),
    ],
)
def test_one_solve_per_period_reports_what_one_solve_over_both_does(
    loads, battery, want
):
    def site():
        return _site({EARLY: [loads[0]], LATE: [loads[1]]}, battery=battery)

    together, each = _report(site(), "full"), _report(site(), "myopic")
    assert each == pytest.approx(want, rel=1e-4)
    assert each == pytest.approx(together, rel=1e-6)


def test_the_largest_size_so_far_is_held_only_while_it_stands():
    n = _site({EARLY: [100.0], LATE: [105.0]}, battery=(EARLY, 5.0))

    def lp(q_ss, q_dyn, s_x):
        return {"q_ss": q_ss, "q_dyn": q_dyn, "s_x": pd.Series({"small": s_x})}

    readings = [(EARLY, lp(5.0, 1.0, 1.0)), (EARLY, lp(4.0, 2.0, 2.0))]
    readings += [(LATE, lp(3.0, 0.0, 9.0))]
    assert ps._held_record(n, readings) == {
        "statcom": [[EARLY, 7.0], [LATE, 7.0]],
        "stores": {"small": [[EARLY, 2.0]]},
    }
    n.links.loc["trafo", ["build_year", "lifetime"]] = (EARLY, 5.0)
    assert ps._held_record(n, readings)["statcom"] == [[EARLY, 7.0], [LATE, 0.0]]
    # A converter that stands on keeps the 2 MVA it was bought with when 2035 needs only 1.
    for c, name in ((n.stores, "small"), (n.links, "small charger")):
        c.loc[name, "lifetime"] = 25.0
    readings[-1] = (LATE, lp(3.0, 0.0, 1.0))
    held = ps._held_record(n, readings)["stores"]
    assert held == {"small": [[EARLY, 2.0], [LATE, 2.0]]}


@pytest.mark.parametrize("flag, recorded", [(False, True), (True, False)])
def test_no_record_per_period_without_the_flag_or_the_period_of_each_solve(
    flag, recorded
):
    """Windows rolled over period hours without the flag, or solves the wrap did not see: one size, one year."""
    n = _site({EARLY: [100.0]})
    n.optimize(
        solver_name="highs",
        extra_functionality=flat._then(n, None),
        multi_investment_periods=flag,
    )
    if not recorded:
        ps._wrap_with_pcs_statcom(n, None)
    ps.persist_solution(n, basis=ps.MAX_BASIS)
    assert ps.STANDING_KEY not in n.meta
    assert ps.cost_terms(n)["STATCOM"] == pytest.approx(
        100 * NEED * flat.C_STATCOM, rel=1e-6
    )


def test_a_period_by_period_plan_from_before_reads_out_of_date():
    from services.solver import solve_rules
    from services.solver_service import SolverConfig

    def cfg(strategy, several=True):
        return SolverConfig(solve_strategy=strategy, multi_investment_periods=several)

    rule = "converter_period_weights"
    n = _site({EARLY: [100.0], LATE: [105.0]})
    assert rule in solve_rules.outdated(n, cfg("myopic"))
    solve_rules.record(n, cfg("myopic"))
    assert rule not in solve_rules.outdated(n, cfg("myopic"))
    assert rule not in solve_rules.touching(n, cfg("full"))
    assert rule not in solve_rules.touching(n, cfg("myopic", several=False))
    n.links = n.links.drop(columns=list(ps.LINK_COLUMNS))
    assert rule not in solve_rules.touching(n, cfg("myopic"))


def test_periods_of_half_a_year_book_half_the_yearly_cost():
    n = _site({EARLY: [100.0], LATE: [105.0]}, battery=(EARLY, 5.0))
    n.snapshot_weightings *= 0.5
    _solve(n)
    ps.persist_solution(n)
    booked = ps.cost_terms(n, WEIGHTS.get)
    assert booked["PCS oversize"] == pytest.approx(0.5 * 5 * 2.0 * flat.C_PCS, rel=1e-6)
    # The battery's own 2.5 MWh at 1 EUR add 12.5 EUR to the objective.
    assert sum(booked.values()) == pytest.approx(_equipment_cost(n) - 12.5, rel=1e-9)


def test_a_record_written_before_reads_as_it_did():
    n = _site({EARLY: [100.0], LATE: [105.0]}, battery=(EARLY, 5.0))
    ps._set(n.stores, "small", {"pcs_s_x_opt": 2.0}, ps.RESULT_STORE_COLUMNS)
    ps._set(
        n.links,
        "trafo",
        {"statcom_q_ss_opt": 10.0, "statcom_q_dyn_opt": 0.0},
        ps.RESULT_LINK_COLUMNS,
    )
    n.meta[ps.PERIODS_KEY] = {
        "statcom": [[EARLY, 0.75], [LATE, 0.25]],
        "stores": {"small": [[EARLY, 1.0]]},
    }
    assert ps.cost_items(n) == [
        ("PCS oversize", EARLY, 12_000.0),
        ("STATCOM", EARLY, 60_000.0),
        ("STATCOM", LATE, 20_000.0),
    ]


@pytest.mark.parametrize(
    "bad", ["x", {"statcom": 3}, {"statcom": [[EARLY, "a"]], "stores": {}}, None]
)
def test_a_record_that_cannot_be_read_books_nothing_and_says_so(bad):
    n = _site({EARLY: [100.0], LATE: [105.0]})
    _solve(n)
    ps.persist_solution(n)
    assert ps.cost_terms(n)["STATCOM"] > 0 and ps.cost_notes(n) == []
    n.meta[ps.STANDING_KEY] = bad
    assert ps.cost_terms(n) == {} and any(
        "cannot be read" in s for s in ps.cost_notes(n)
    )


def test_a_look_ahead_over_a_later_period_keeps_only_what_its_own_period_needs():
    """An LP that spans both periods, read as a look-ahead, decides 2030 alone: not the 2035 size."""
    n = _site({EARLY: [60.0], LATE: [105.0]})
    _solve(n)
    ps.persist_solution(n, basis=ps.MAX_BASIS)
    assert n.links.at["trafo", "statcom_q_ss_opt"] == pytest.approx(60 * NEED, rel=1e-6)


# ── refusals ─────────────────────────────────────────────────────────────────


def test_two_stores_on_one_charger_are_refused():
    n = _site({EARLY: [60.0], LATE: [105.0]}, battery=(EARLY, 25.0))
    n.add("Store", "twin", bus="small store", e_nom=1.0)
    n.stores.loc["twin", ["min_hours", "charger"]] = n.stores.loc[
        "small", ["min_hours", "charger"]
    ]
    tag_pcs(n, "twin", r=0.2, capital_cost=1.0)
    with pytest.raises(
        PcsStatcomRefusal, match="“small”.* and “.*share the charger “small charger”"
    ):
        ps._wrap_with_pcs_statcom(n, None)


# ── the grid checks ──────────────────────────────────────────────────────────


def _inputs(**kw):
    return SimpleNamespace(
        **{
            "link": "trafo",
            "p_n_mw": None,
            "sk_mva": 200.0,
            "gfm_credit": 1.2,
            "escr_min": 2.0,
            "rating_assumed": False,
            **kw,
        }
    )


STATE = {"cuts": {}, "frozen": {}}


def check_reactive():
    n = _site({EARLY: [100.0], LATE: [105.0]}, battery=(EARLY, 5.0))
    _solve(n)
    check, _ = slr._pq(n, _inputs(), STATE, n.links_t.p0["trafo"], flat.S_N)
    assert check["ok"] and [r["period"] for r in check["periods"]] == [EARLY, LATE]
    for r, mw in zip(check["periods"], (100.0, 105.0)):
        assert r["value"] == pytest.approx(
            mw * NEED, rel=1e-3
        )  # what stands: the need of the LP's rows
        assert r["limit"] == pytest.approx(
            mw * (flat.TAN_LOAD - flat.TAN_REQ)
            + flat.X_TR * (mw / flat.PF_TR) ** 2 / flat.S_N,
            rel=1e-9,
        )
    # A transformer of 50 MVA loses more than the 125 MVA one the LP was given, in both periods; 2035,
    # with the STATCOM alone, is short by the difference and decides.
    small = 0.4 * flat.S_N
    check, _ = slr._pq(n, _inputs(), STATE, n.links_t.p0["trafo"], small)
    need = (
        105 * (flat.TAN_LOAD - flat.TAN_REQ)
        + flat.X_TR * (105 / flat.PF_TR) ** 2 / small
    )
    assert not check["ok"] and check["limit"] == pytest.approx(need, rel=1e-9)
    assert check["cut"] == {
        "pq_margin_mvar": pytest.approx(need - 105 * NEED, rel=1e-6)
    }


def test_the_reactive_check_judges_each_period_on_what_stands_in_it():
    check_reactive()


def check_strength():
    """(200 + 1.2 x 12) / 100 = 2.144 in 2030; 200 / 105 = 1.905 in 2035, after the battery retired: no purchase
    in the solve can cure that, so no cut is asked for."""
    n = _site({EARLY: [100.0], LATE: [105.0]}, battery=(EARLY, 5.0))
    tag_gfm(n, "small")
    _solve(n)
    check = slr._escr(n, _inputs(), SIZES)
    assert [(r["period"], r["ok"], r["value"]) for r in check["periods"]] == [
        (EARLY, True, pytest.approx(2.144)),
        (LATE, False, pytest.approx(200 / 105)),
    ]
    assert not check["ok"] and check["value"] == pytest.approx(200 / 105)
    assert (check["lever"], check["cut"]) == ("none", {}) and "in 2035" in check["note"]


SIZES = {"charger:small": 10.0, "s_x:small": 2.0}


def test_the_strength_check_counts_a_grid_forming_battery_only_while_it_stands():
    check_strength()


def test_the_strength_cut_reads_the_failing_period():
    """The battery stands from 2035: (200 + 14.4) / 120 = 1.787 there; (2 x 120 - 200) / 1.2 = 33.3 MVA asked."""
    n = _site({EARLY: [60.0], LATE: [120.0]}, battery=(LATE, 25.0))
    tag_gfm(n, "small")
    _solve(n)
    check = slr._escr(n, _inputs(), SIZES)
    assert (check["lever"], check["value"]) == ("cut", pytest.approx(214.4 / 120))
    assert check["cut"] == {"gfm_mva_min": pytest.approx(40 / 1.2)}


@pytest.mark.parametrize(
    "attr, mutant, check",
    [
        ("store_stands", lambda n, s, p: True, check_strength),
        ("hours_in", lambda index, period: np.arange(len(index)), check_strength),
        ("standing", lambda n, p: solution(n), check_reactive),
        ("hours_in", lambda index, period: np.arange(len(index)), check_reactive),
    ],
)
def test_a_check_on_the_wrong_period_fails(monkeypatch, attr, mutant, check):
    monkeypatch.setattr(slr, attr, mutant)
    with pytest.raises(AssertionError):
        check()


def test_the_checks_skip_the_periods_before_the_grid_link_stands():
    """2030's load needs 60 x tan(phi) Mvar with nothing at the connection to give it: no shortfall there."""
    n = _late_grid_link()
    reactive, _ = slr._pq(n, _inputs(), STATE, n.links_t.p0["trafo"], flat.S_N)
    strength = slr._escr(n, _inputs(escr_min=1.0), {})
    assert reactive["ok"] and reactive["value"] == pytest.approx(105 * NEED, rel=1e-3)
    assert strength["ok"] and strength["value"] == pytest.approx(200 / 105)
    assert "periods" not in reactive and "periods" not in strength
    n.links.loc["trafo", ["build_year", "lifetime"]] = (2050, 5.0)
    assert slr._link_periods(n, "trafo") == [EARLY, LATE]


def test_the_strength_check_skips_a_period_without_load():
    n = _site({EARLY: [0.0], LATE: [105.0]})
    check = slr._escr(n, _inputs(escr_min=1.0), {})
    assert check["ok"] and check["value"] == pytest.approx(200 / 105)
    n.loads_t.p_set["dc"] = 0.0
    with pytest.raises(slr.SizingLoopRefusal, match="P_n must be > 0"):
        slr._escr(n, _inputs(), {})


def test_one_period_shows_no_period_rows():
    n = flat._hand_case()
    flat._solve(n)
    ps.persist_solution(n)
    assert (
        ps.STANDING_KEY not in n.meta
    )  # a network without periods keeps the record it had
    check, _ = slr._pq(n, _inputs(), STATE, n.links_t.p0["trafo"], flat.S_N)
    assert "periods" not in check and "periods" not in slr._escr(n, _inputs(), {})


def test_no_shipped_template_gets_converter_rows():
    # None carries a converter or connection tag, so every template solves without these rows, as before.
    assert len(eh_templates.BUILDERS) == 9
    fn = object()
    for tid, build in eh_templates.BUILDERS.items():
        n = build()
        assert ps.pcs_statcom_tags(n) == (None, None), tid
        assert ps._wrap_with_pcs_statcom(n, fn) is fn, tid


@pytest.mark.parametrize("c, name", [("links", "small charger"), ("stores", "small")])
def test_a_converter_needs_both_its_battery_and_its_charger(c, name):
    n = _site({EARLY: [100.0], LATE: [105.0]}, battery=(EARLY, 25.0))
    assert [ps.store_stands(n, "small", p) for p in (EARLY, LATE)] == [True, True]
    getattr(n, c).at[name, "lifetime"] = 5.0
    assert [ps.store_stands(n, "small", p) for p in (EARLY, LATE)] == [True, False]


def test_a_solve_without_the_investment_flag_weighs_no_period():
    """PyPSA then charges every investment once, so the STATCOM is not weighed by 2030's 5 either."""
    n = _site({EARLY: [100.0]})
    status, condition = n.optimize(
        solver_name="highs",
        extra_functionality=flat._then(n, None),
        multi_investment_periods=False,
    )
    assert status == "ok", condition
    energy = 100.0 * 8760.0 * 10.0
    assert float(n.objective) - energy == pytest.approx(
        100 * NEED * flat.C_STATCOM, rel=1e-6
    )
