# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""AS-20 (`.scratch/asset-sizing-loop/issues/20-loop-applies-the-commercial-layer.md`): the sizing loop applies
the commercial layer per solve, as the project solve does (`apply_commercial_for_solve`, undone after the round,
never committed). On the single-year data-centre campus with its synthetic network tariff the loop's solve is the
project solve's: the same objective and import cost."""

from __future__ import annotations

import copy
import pathlib
import queue
import sys
import threading

import numpy as np
import pandas as pd
import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "project_templates"))
import eh_templates as T  # noqa: E402
from services.adequacy import sizing_loop_runner as slr  # noqa: E402
from services.adequacy.sizing_loop_runner import SizingInputs  # noqa: E402
from services.commercial import connection as C  # noqa: E402
from services.commercial import lp_bindings as L  # noqa: E402
from services.pypsa_service import PyPSAService  # noqa: E402
from services.solver.pcs_statcom import tag_pq_link  # noqa: E402
from services.solver_service import SolverConfig, run_simulation  # noqa: E402

ENVELOPE = {
    "phases": [
        {
            "swing_mw": 5.0,
            "oscillation": {"amplitude_mw": 1.0, "period_s": 2.0},
            "checkpoint": {"depth_mw": 2.0, "duration_s": 30.0},
        }
    ],
    "max": {
        "swing_mw": 5.0,
        "oscillation_amplitude_mw": 1.0,
        "oscillation_period_s": 2.0,
        "tan_phi_swing": 0.1,
    },
}
LINK = "grid_import"
NO_CUTS = {"cuts": {}, "frozen": {}}


def _block(n, *, tariff: bool) -> dict:
    """The single-year DC template's shipped `commercial` block, or the same without its tariff."""
    block = copy.deepcopy(T.solver_config("eh_datacenter")["commercial"])
    assert (
        block["import_tariff"]["id"] == T.DC_TARIFF["id"]
    )  # the template ships it (AS-20 slice 2)
    return block if tariff else {**block, "import_tariff": None}


def _campus():
    """The single-year DC template's network, its PoC link carrying the PQ tags the loop reads."""
    n = T.build_eh_datacenter()
    tag_pq_link(
        n,
        LINK,
        x_pu=0.1,
        pf=0.98,
        s_n_mva=60.0,
        p_cap_mw=58.8,
        pf_req=0.95,
        statcom_capital_cost=8_000.0,
    )
    return n


def _inputs(**kw) -> SizingInputs:
    base = dict(
        link=LINK,
        envelope=ENVELOPE,
        ramp_mw_per_min=10.0,
        sk_mva=500.0,
        pst_limit=0.35,
        transformer_library_mva=(40.0, 63.0),
        xr=4.0,
        reduce=False,
    )
    return SizingInputs(**{**base, **kw})


def _project_solve(n, cfg):
    PyPSAService.set_network(n)
    status, condition = run_simulation(
        cfg,
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )
    if getattr(n, "_model", None) is not None:
        n.model.solver_model = None  # as a saved project reloads: no live solver model
    return status, condition


def _import_cost(n, mc: pd.Series) -> float:
    w = n.snapshot_weightings["objective"]
    return float((w * n.links_t.p0[LINK] * mc).sum())


def _applied_mc(n) -> pd.Series:
    return n.get_switchable_as_dense("Link", "marginal_cost")[LINK]


# ── parity: the loop's solve is the project solve ──────────────────────────────────────────────────────


def test_on_the_dc_template_with_its_tariff_the_loops_solve_is_the_project_solve():
    n = _campus()
    cfg = SolverConfig(commercial=_block(n, tariff=True))
    project = n.copy()
    status, condition = _project_solve(project, copy.deepcopy(cfg))
    assert (status, condition) == ("ok", "optimal")
    # The project solve committed the tariff's per-snapshot adder; its own marginal cost is restored.
    adder = project.links_t[L.ENERGY_PRICE_ATTR][LINK]
    assert adder.max() > 0
    project_cost = _import_cost(project, _applied_mc(project) + adder)

    undo: list = []
    try:
        res = slr.solve_once(
            n, cfg, _inputs(), copy.deepcopy(NO_CUTS), reduce=False, undo=undo
        )
        assert res["status"] == "ok", res
        solved = res["network"]
        assert res["cost_eur"] == pytest.approx(float(project.objective), rel=1e-6)
        assert _import_cost(solved, _applied_mc(solved)) == pytest.approx(
            project_cost, rel=1e-6
        )
    finally:
        slr._restore(undo)

    # The control: without the tariff the loop's objective is lower, so the parity above saw the tariff.
    bare = slr.solve_once(
        n,
        SolverConfig(commercial=_block(n, tariff=False)),
        _inputs(),
        copy.deepcopy(NO_CUTS),
        reduce=False,
    )
    assert bare["status"] == "ok"
    assert bare["cost_eur"] < res["cost_eur"] - 1.0


def test_a_reduced_round_carries_the_full_years_adder_at_each_kept_hour():
    pytest.importorskip("tsam")
    n = _campus()
    block = _block(n, tariff=True)
    cfg = SolverConfig(commercial=block, lf_k_periods=2, lf_period_length_h=24)
    full = n.copy()
    applied = C.apply_commercial_for_solve(full, block)
    want = _applied_mc(full)
    applied.undo()
    undo: list = []
    try:
        res = slr.solve_once(
            n, cfg, _inputs(reduce=True), copy.deepcopy(NO_CUTS), reduce=True, undo=undo
        )
        assert res["status"] == "ok", res
        assert res["info"]["basis"] == "reduced_year"
        red = res["network"]
        assert len(red.snapshots) < len(n.snapshots)
        got = _applied_mc(red)
        np.testing.assert_allclose(got.to_numpy(), want.loc[red.snapshots].to_numpy())
        assert got.nunique() > 1  # day and night rates both kept
    finally:
        slr._restore(undo)


# ── undo, order and records ────────────────────────────────────────────────────────────────────────────


def _meta_records(n) -> dict:
    keys = (
        C.META_FEE,
        C.META_FIXED_FEE,
        C.META_AGREEMENT,
        L.META_LINKS,
        L.META_DEMAND,
        L.META_TIERS,
    )
    return {k: copy.deepcopy(n.meta.get(k)) for k in keys if k in n.meta}


def test_a_round_leaves_no_price_frame_or_record_and_restores_the_marginal_cost():
    n = _campus()
    cfg = SolverConfig(commercial=_block(n, tariff=True))
    before = n.links_t.marginal_cost.copy()
    res = slr.solve_once(n, cfg, _inputs(), copy.deepcopy(NO_CUTS), reduce=False)
    assert res["status"] == "ok", res
    solved = res["network"]
    # Restored after the round: the copy's marginal cost is its own again, and nothing was committed.
    pd.testing.assert_frame_equal(solved.links_t.marginal_cost, before)
    assert _meta_records(solved) == {}
    assert (
        solved.links_t.get(L.ENERGY_PRICE_ATTR) is None
        or solved.links_t[L.ENERGY_PRICE_ATTR].empty
    )
    pd.testing.assert_frame_equal(n.links_t.marginal_cost, before)


def test_a_project_solves_committed_records_are_left_as_they_are():
    n = _campus()
    cfg = SolverConfig(commercial=_block(n, tariff=True))
    assert _project_solve(n, copy.deepcopy(cfg)) == ("ok", "optimal")
    records = _meta_records(n)
    frame = n.links_t[L.ENERGY_PRICE_ATTR].copy()
    assert records  # the project solve committed its rows
    out = slr.run_sizing(n, cfg, _inputs())
    assert out["rounds"] and out["rounds"][0]["status"] == "ok", out[
        "verdict"
    ]  # it solved; the verdict is moot
    assert _meta_records(n) == records
    pd.testing.assert_frame_equal(n.links_t[L.ENERGY_PRICE_ATTR], frame)


def test_the_commercial_undo_runs_after_the_energization_and_assumptions_undo(
    monkeypatch,
):
    order = []
    real_apply = C.apply_commercial_for_solve

    def apply(n, commercial, **kw):
        applied = real_apply(n, commercial, **kw)
        applied._undo.append(lambda: order.append("commercial"))
        return applied

    import services.adequacy.energization as E
    from services import solver_service as ss

    real_energize, real_assume = E.apply_energization, ss._apply_modelling_assumptions

    def energize(n, sizes=None):
        u = real_energize(n, sizes)
        return lambda: (order.append("energization"), u())

    def assume(n, cfg, phase, **kw):
        restore, captured = real_assume(n, cfg, phase, **kw)
        return (lambda: (order.append("assumptions"), restore())), captured

    monkeypatch.setattr(C, "apply_commercial_for_solve", apply)
    monkeypatch.setattr(E, "apply_energization", energize)
    monkeypatch.setattr(ss, "_apply_modelling_assumptions", assume)
    n = _campus()
    res = slr.solve_once(
        n,
        SolverConfig(commercial=_block(n, tariff=True)),
        _inputs(),
        copy.deepcopy(NO_CUTS),
        reduce=False,
    )
    assert res["status"] == "ok", res
    assert order == ["assumptions", "energization", "commercial"]


def test_a_tariff_that_cannot_bind_is_the_rounds_error_in_its_own_words():
    n = _campus()
    block = {**_block(n, tariff=True), "poc_link": "no_such_link"}
    before = n.links_t.marginal_cost.copy()
    res = slr.solve_once(
        n,
        SolverConfig(commercial=block),
        _inputs(),
        copy.deepcopy(NO_CUTS),
        reduce=False,
    )
    assert res["status"] == "error" and res["kind"] == "commercial_binding_failed"
    assert "no_such_link" in res["condition"]
    pd.testing.assert_frame_equal(n.links_t.marginal_cost, before)


@pytest.mark.parametrize(
    "error", [ValueError("not a binding"), RuntimeError("not a binding")]
)
def test_only_a_binding_error_carries_the_commercial_kind(monkeypatch, error):
    """Fail-closed at the catching site: the base class (ValueError) and any other error keep their type name."""

    def apply(n, commercial, **kw):
        raise error

    monkeypatch.setattr(C, "apply_commercial_for_solve", apply)
    n = _campus()
    res = slr.solve_once(
        n,
        SolverConfig(commercial=_block(n, tariff=True)),
        _inputs(),
        copy.deepcopy(NO_CUTS),
        reduce=False,
    )
    assert res["status"] == "error" and "kind" not in res
    assert res["condition"] == f"{type(error).__name__}: not a binding"


def test_the_loop_passes_the_projects_multi_period_flag(monkeypatch):
    seen = {}
    real_apply = C.apply_commercial_for_solve

    def apply(n, commercial, **kw):
        seen.update(kw)
        return real_apply(n, commercial, **kw)

    monkeypatch.setattr(C, "apply_commercial_for_solve", apply)
    n = _campus()
    cfg = SolverConfig(commercial=_block(n, tariff=True), solve_strategy="rolling")
    cfg.multi_investment_periods = True
    slr.solve_once(n, cfg, _inputs(), copy.deepcopy(NO_CUTS), reduce=False)
    assert seen["multi_period"] is True and seen["solve_strategy"] == "full"


# ── the strategy: the loop builds one full-horizon LP (GK A plan (a)) ──────────────────────────────────


def test_a_rolling_project_with_an_energy_tariff_sizes_as_the_same_project_solved_full():
    n = _campus()
    block = _block(n, tariff=True)
    full = slr.solve_once(
        n,
        SolverConfig(commercial=block),
        _inputs(),
        copy.deepcopy(NO_CUTS),
        reduce=False,
    )
    rolling = slr.solve_once(
        n,
        SolverConfig(commercial=block, solve_strategy="rolling"),
        _inputs(),
        copy.deepcopy(NO_CUTS),
        reduce=False,
    )
    assert full["status"] == rolling["status"] == "ok"
    assert rolling["cost_eur"] == pytest.approx(full["cost_eur"], rel=1e-9)
    assert rolling["sizes"] == pytest.approx(full["sizes"])


def test_a_rolling_project_with_a_demand_tariff_is_still_refused_by_name():
    n = _campus()
    block = _block(n, tariff=True)
    block["import_tariff"]["items"].append(
        {
            "id": "peak_demand",
            "kind": "demand",
            "unit": "per_kw_month",
            "periods": [{"name": "all", "rate": 5.0}],
        }
    )
    lines = slr.refusals(SolverConfig(commercial=block, solve_strategy="rolling"))
    assert len(lines) == 1 and "demand charges (peak_demand)" in lines[0]


# ── the intent comparison runs the same loop ───────────────────────────────────────────────────────────


def _compare(block):
    from models.design_intent import DesignIntentSpec
    from services.compare.intent_table import compare_intents

    n = _campus()
    cfg = SolverConfig(commercial=block(n))
    return compare_intents(
        lambda spec: (n, copy.deepcopy(cfg), _inputs()),
        [DesignIntentSpec(intent="B"), DesignIntentSpec(intent="C")],
        critical_mw=20.0,
        profile=None,
        runner=slr.run_sizing,
    )["rows"]


def test_the_intent_comparison_sizes_a_tariff_only_project_and_prices_the_tariff():
    with_tariff = _compare(lambda n: _block(n, tariff=True))
    without = _compare(lambda n: _block(n, tariff=False))
    for row, bare in zip(with_tariff, without):
        assert row["status"] != "failed" and row["cost_eur"] is not None, row["verdict"]
        assert row["cost_eur"] > bare["cost_eur"]  # the tariff is in each row's LP


def test_the_intent_comparison_refuses_a_demand_tariff_in_each_row_by_name():
    def block(n):
        b = _block(n, tariff=True)
        b["import_tariff"]["items"].append(
            {
                "id": "peak_demand",
                "kind": "demand",
                "unit": "per_kw_month",
                "periods": [{"name": "all", "rate": 5.0}],
            }
        )
        return b

    for row in _compare(block):
        assert (
            row["status"] == "failed"
            and "demand charges (peak_demand)" in row["verdict"]
        )


# ── the entries only the finance case reads (integrated design, issue 40) ──────────────────────────────


@pytest.fixture(scope="module")
def hydrogen():
    """The hydrogen hub on its first two days, its commercial block and the project's own solve."""
    n = T.BUILDERS["eh_h2_hub"]()
    n.set_snapshots(n.snapshots[:48])
    config = {
        k: v
        for k, v in T.solver_config("eh_h2_hub").items()
        if k in SolverConfig.__dataclass_fields__
    }
    solved = n.copy()
    assert _project_solve(solved, SolverConfig(**copy.deepcopy(config))) == (
        "ok",
        "optimal",
    )
    return n, config, solved


def _sizes(n) -> pd.Series:
    return pd.concat(
        [
            n.generators.p_nom_opt,
            n.links.p_nom_opt,
            n.storage_units.p_nom_opt,
            n.stores.e_nom_opt,
        ]
    )


@pytest.mark.parametrize("key", ["co2_price", "reference_purchases"])
def test_an_entry_only_the_finance_case_reads_changes_no_solve(hydrogen, key):
    """The loop accepts these entries because the solve does not read them. Once it does, this fails."""
    n, config, solved = hydrogen
    assert config["commercial"][key]
    without = copy.deepcopy(config)
    without["commercial"].pop(key)
    other = n.copy()
    assert _project_solve(other, SolverConfig(**without)) == ("ok", "optimal")
    assert solved.objective != 0
    assert other.objective == pytest.approx(solved.objective, rel=1e-9)
    pd.testing.assert_series_equal(_sizes(other), _sizes(solved), rtol=1e-6, atol=1e-6)


def test_on_the_hydrogen_hub_the_loops_solve_is_the_project_solve(hydrogen):
    n, config, _solved = hydrogen
    n, cfg = n.copy(), SolverConfig(**copy.deepcopy(config))
    link = config["commercial"]["poc_link"]
    tag_pq_link(
        n,
        link,
        x_pu=0.1,
        pf=0.98,
        s_n_mva=1000.0,
        p_cap_mw=980.0,
        pf_req=0.95,
        statcom_capital_cost=8_000.0,
    )
    project = n.copy()
    assert _project_solve(project, copy.deepcopy(cfg)) == ("ok", "optimal")
    undo: list = []
    try:
        res = slr.solve_once(
            n, cfg, _inputs(link=link), copy.deepcopy(NO_CUTS), reduce=False, undo=undo
        )
        assert res["status"] == "ok", res
        assert res["cost_eur"] == pytest.approx(float(project.objective), rel=1e-6)
        sizes = _sizes(res["network"])
        # The loop's private copy still holds the helper units for unserved demand.
        sizes = sizes[~sizes.index.str.startswith("__voll_")]
        pd.testing.assert_series_equal(sizes, _sizes(project), rtol=1e-6, atol=1e-6)
    finally:
        slr._restore(undo)


@pytest.mark.parametrize(
    "tid, refused",
    [(t, t == "eh_ipp_hybrid") for t in T.BUILDERS],
)
def test_which_templates_the_loop_takes(tid, refused):
    """The hybrid plant's contracts and price series are not applied to the loop yet."""
    config = T.solver_config(tid)
    fields = SolverConfig.__dataclass_fields__
    lines = slr.refusals(
        SolverConfig(**{k: v for k, v in config.items() if k in fields})
    )
    assert bool(lines) is refused, lines
