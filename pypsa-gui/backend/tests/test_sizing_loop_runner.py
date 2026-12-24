"""
AS-06 (`.scratch/asset-sizing-loop/issues/06-sizing-loop-runner.md`): the sizing loop runner. It solves on a copy
through the AS LP chain, runs the forward checks on the fixed capacities and drives the controller.

The campus is the AS prototype's (`.scratch/datacenter-grid-readiness/research/prototype-as-loop/`): a generic
100 MW campus, round illustrative numbers, every limit "assumed" (SAGC-1).
"""
from __future__ import annotations

import dataclasses
import math
import threading
import time

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import sizing_loop_runner as slr
from services.adequacy.sizing_loop_runner import SizingInputs, SizingLoopRefusal, run_sizing
from services.solver.envelope_floors import set_run_hours_cap, tag_store
from services.solver.objective import _rescale_results_for_objective
from services.solver.pcs_statcom import tag_pcs, tag_pq_link
from services.solver.sizing_cuts import tag_gfm
from services.solver.split_storage import add_split_storage
from services.solver_service import SolverConfig

H = 168
P_CRIT, BRIDGE_H = 80.0, 0.25
TAN_LOAD = math.tan(math.acos(0.95))
ENVELOPE = {"phases": [{"swing_mw": 30.0, "oscillation": {"amplitude_mw": 10.0, "period_s": 2.0},
                        "checkpoint": {"depth_mw": 20.0, "duration_s": 30.0}}],
            "max": {"swing_mw": 30.0, "oscillation_amplitude_mw": 10.0, "oscillation_period_s": 2.0,
                    "tan_phi_swing": 0.1}}


def _load(weeks=1):
    rng = np.random.default_rng(7)
    hours = np.arange(H)
    train = (rng.random(H) > 0.2).astype(float)
    week = 70 + 30.0 * train + 5 * np.sin(2 * np.pi * (hours - 14) / 24)
    return np.concatenate([week * (1 + 0.02 * k) for k in range(weeks)])


def _weak_flat_d(weeks=1, *, storage=True, gfm=True):
    """Intent D on the weak grid with a flat tariff: energy and high-C BESS (GFM), STATCOM, a genset with a
    100 h/yr run-hour cap; the bridge reserve P_crit x 0.25 h sits on the energy BESS."""
    load = _load(weeks)
    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(len(load), name="snapshot"))
    n.snapshot_weightings.loc[:, "objective"] = 8760 / len(load)
    n.add("Bus", "poc")
    n.add("Bus", "mv")
    n.add("Generator", "import", bus="poc", p_nom=1e4, marginal_cost=75.0)
    n.add("Generator", "export", bus="poc", p_nom=1e4, p_min_pu=-1, p_max_pu=0, marginal_cost=54.0)
    n.add("Link", "trafo", bus0="poc", bus1="mv", p_nom_extendable=True, p_nom_max=125.0, p_max_pu=0.98,
          p_min_pu=-0.98, capital_cost=10_000.0)
    tag_pq_link(n, "trafo", x_pu=0.12, pf=0.98, s_n_mva=125.0, p_cap_mw=122.5, pf_req=0.98,
                statcom_capital_cost=8_000.0)
    n.add("Load", "gpu", bus="mv", p_set=pd.Series(load, n.snapshots), q_set=pd.Series(load * TAN_LOAD, n.snapshots))
    if storage:
        for name, tech, c_p, c_e in (("energy", "energy_bess", 30_000.0, 15_000.0),
                                     ("highC", "high_c_bess", 30_000.0, 35_000.0)):
            add_split_storage(n, name, "mv", tech, power_capital_cost=c_p, energy_capital_cost=c_e,
                              efficiency_charge=0.95, efficiency_discharge=0.95)
            tag_pcs(n, name, r=0.2, capital_cost=6_000.0)
            tag_store(n, name, smoothing_tier=True, backup_reserve=name == "energy")
            if gfm:
                tag_gfm(n, name)
    n.add("Generator", "genset", bus="mv", p_nom_extendable=True, p_nom_min=P_CRIT, capital_cost=35_000.0,
          marginal_cost=250.0)
    set_run_hours_cap(n, "genset", 100.0)
    return n


def _config(**kw):
    floors = {"backup_mwh": P_CRIT * BRIDGE_H}
    return SolverConfig(envelope_floors=floors, **kw)


def _inputs(**kw):
    base = dict(link="trafo", envelope=ENVELOPE, ramp_mw_per_min=10.0, sk_mva=250.0, pst_limit=0.35,
                transformer_library_mva=(63.0, 80.0, 100.0, 125.0), xr=4.0, reduce=False)
    return SizingInputs(**{**base, **kw})


def _fingerprints(n, cfg):
    from types import SimpleNamespace

    from services import workflow_tools as wt

    ctx = SimpleNamespace(network=n, solver_state={"solver_config": cfg}, user_ts={})
    return wt._network_input_fingerprint(ctx), wt._network_input_fingerprint(ctx, exact=True)


# ── acceptance: the prototype's failing case passes in 2 rounds (note cuts needed 9) ──


@pytest.mark.slow
def test_weak_flat_intent_d_passes_in_two_rounds():
    out = run_sizing(_weak_flat_d(), _config(), _inputs())
    assert out["status"] == "converged", (out["verdict"], [r["failing"] for r in out["rounds"]])
    assert out["verdict"] == "converged (campus checks not run: campus_flow, campus_reactive, grid_readiness, " \
                             "gfm_tuning)"
    assert len(out["rounds"]) == 2
    assert "pst" in out["rounds"][0]["failing"]
    costs = [r["cost_eur"] for r in out["rounds"]]
    assert costs == sorted(costs)
    # The dynamic STATCOM slice the Pst cut buys: the prototype's revised run ends at 3.4 Mvar.
    assert out["final"]["sizes"]["q_dyn"] == pytest.approx(3.4, abs=0.2)
    assert out["sheet"] is not None


# ── wiring, fast ────────────────────────────────────────────────────────────


def _tiny(**kw):
    """Two hours of the weak-flat campus: the same rows, a sub-second LP."""
    n = _weak_flat_d(**kw)
    n.set_snapshots(n.snapshots[:2])
    n.snapshot_weightings.loc[:, "objective"] = 4380.0
    return n


def test_the_runner_wires_the_checks_and_reports_each_round():
    out = run_sizing(_tiny(), _config(), _inputs())
    assert out["status"] in ("converged", "not_converged"), out["verdict"]
    names = [c["name"] for c in out["rounds"][0]["checks"]]
    # DC chain 73: the smoothing_tier stores read as load side, so round 1's BESS table is short of the smoothing
    # floor the LP has not bought yet, and the bess_requirement check follows the campus checks.
    assert names == ["transformer", "pq", "escr", "smoothing", "pst", *slr.CAMPUS_CHECKS, slr.BESS_CHECK]
    assert all(r["info"]["basis"] == "full_year" for r in out["rounds"])
    assert out["library"]["trafo"] in (63.0, 80.0, 100.0, 125.0)


@pytest.mark.parametrize("held", [False, True], ids=["sized", "held at a size"])
def test_a_line_of_a_ring_has_the_impedance_of_its_size(held):
    """The load moves behind a ring. Its direct line of 50 MW is to be sized; three times that is a third of the ohms."""
    n = _tiny()
    n.add("Bus", ["hall", "mid"], v_nom=n.buses.at["mv", "v_nom"])
    n.add("Load", "racks", bus="hall", p_set=60.0)
    n.add("Line", ["m", "h"], bus0=["mv", "mid"], bus1=["mid", "hall"], x=0.1, s_nom=20.0)
    low, high = (150.0, 150.0) if held else (0.0, 300.0)
    n.add("Line", "direct", bus0="mv", bus1="hall", x=0.2, s_nom=50.0, s_nom_extendable=True, s_nom_min=low,
          s_nom_max=high, capital_cost=10.0)
    x = n.lines.x.copy()
    got = slr.solve_once(n, _config(), _inputs(), {"cuts": {}, "frozen": {}}, reduce=False)
    assert got["status"] == "ok", got["condition"]
    p, size = got["network"].lines_t.p0, got["network"].lines.at["direct", "s_nom_opt"]
    assert size > 1.0
    assert (p["direct"] * 0.2 * 50.0 / size).tolist() == pytest.approx((p["m"] * 0.2).tolist(), rel=1e-4)
    assert n.lines.x.equals(x) and got["network"].lines.x.equals(x)


def test_all_rounds_share_one_time_limit(monkeypatch):
    from services.solver import run_deadline

    real, left = slr.built_rings.size, []

    def size(*args, **kw):
        left.append(run_deadline.left())
        return real(*args, **kw)

    monkeypatch.setattr(slr.built_rings, "size", size)
    monkeypatch.setattr(run_deadline, "_now", lambda: 10.0 * len(left))
    run_sizing(_tiny(), _config(), _inputs(reduce=False))
    assert len(left) > 1 and left == [run_deadline.LONGEST_S - 10.0 * k for k in range(len(left))]


def test_the_runner_leaves_the_network_and_config_untouched():
    n, cfg = _tiny(), _config()
    before = _fingerprints(n, cfg)
    links, stores, cfg_before = n.links.copy(), n.stores.copy(), dataclasses.asdict(cfg)
    run_sizing(n, cfg, _inputs())
    assert _fingerprints(n, cfg) == before
    pd.testing.assert_frame_equal(n.links, links)
    pd.testing.assert_frame_equal(n.stores, stores)
    assert dataclasses.asdict(cfg) == cfg_before
    assert not hasattr(n, "model") or n.model is None or "Statcom-q_ss" not in n.model.variables


def test_loop_settings_never_enter_the_fingerprints():
    n, cfg = _tiny(), _config()
    before = _fingerprints(n, cfg)
    run_sizing(n, cfg, _inputs(), max_rounds=2, freeze_after=1)
    run_sizing(n, cfg, _inputs(), max_rounds=5, freeze_after=2)
    assert _fingerprints(n, cfg) == before


def test_a_check_with_no_lever_is_unresolved():
    # No GFM store and a weak grid: the ESCR is set by the grid alone.
    out = run_sizing(_tiny(gfm=False), _config(), _inputs(sk_mva=150.0))
    assert out["status"] == "unresolved"
    assert out["verdict"].startswith("unresolved, needs grid reinforcement or EMT study: ")
    assert "escr" in out["unresolved"]


def test_harmonics_report_a_filter_cost():
    out = run_sizing(_tiny(), _config(), _inputs(harmonics=lambda n, sizes: 25_000.0))
    row = out["rounds"][0]
    assert row["filter_cost_eur"] == 25_000.0 and row["total_cost_eur"] == row["cost_eur"] + 25_000.0
    assert "harmonics" not in row["failing"]


def test_a_campus_adapter_runs_and_drops_from_the_not_run_list():
    out = run_sizing(_tiny(), _config(), _inputs(campus={"gfm_tuning": lambda n, r: {"ok": True, "lever": "cut",
                                                                                      "cut": {}}}))
    assert "gfm_tuning" not in out["rounds"][0]["not_run"]
    assert "campus_flow" in out["rounds"][0]["not_run"]


def _always_failing_pst(result, state, inp):
    """The real forward pass with a Pst check that fails every round and tightens its cut."""
    checks = [c for c in _real_forward(result, state, inp) if c["name"] != "pst"]
    return checks + [slr._check("pst", False, cut={"pst_rhs_mva": 10.0 - state["round"]})]


_real_forward = slr.forward_checks


def test_abort_after_round_one(monkeypatch):
    monkeypatch.setattr(slr, "forward_checks", _always_failing_pst)
    stop, solves = threading.Event(), []

    def solve(*a, **kw):
        solves.append(1)
        return slr.solve_once(*a, **kw)

    out = run_sizing(_tiny(), _config(), _inputs(), stop_event=stop, on_iteration=lambda row: stop.set(),
                     solve=solve)
    assert out["status"] == "aborted" and len(out["rounds"]) == 1 and len(solves) == 1


def test_each_rounds_restores_run_before_the_next_round_solves(monkeypatch):
    monkeypatch.setattr(slr, "forward_checks", _always_failing_pst)
    pending = []

    def solve(*a, undo, **kw):
        pending.append(len(undo))                             # round k's restores, still queued when k+1 starts
        res = slr.solve_once(*a, undo=undo, **kw)
        assert undo                                           # this round queued its own restores
        return res

    out = run_sizing(_tiny(), _config(voll=10_000.0), _inputs(), max_rounds=3, solve=solve)
    assert len(out["rounds"]) == 3 and pending == [0, 0, 0]


def test_a_stop_during_a_solve_interrupts_it_and_ends_aborted(monkeypatch):
    stop, entered = threading.Event(), threading.Event()

    def blocking_prepare(n, cfg, undo, frozen=None):
        entered.set()
        while True:                    # a long LP: only the abort watcher's interrupt ends it
            time.sleep(0.05)

    monkeypatch.setattr(slr, "_prepare", blocking_prepare)
    box = {}
    worker = threading.Thread(target=lambda: box.update(out=run_sizing(_tiny(), _config(), _inputs(),
                                                                        stop_event=stop)), daemon=True)
    worker.start()
    assert entered.wait(10)
    t0 = time.perf_counter()
    stop.set()
    worker.join(10)
    assert not worker.is_alive() and time.perf_counter() - t0 < 5
    out = box["out"]
    assert out["status"] == "aborted" and out["verdict"] == "aborted during round 1"
    assert out["rounds"][0]["condition"] == "stopped during the solve"


def test_a_raising_solve_is_a_failed_status_not_an_exception(monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("solver crashed")

    monkeypatch.setattr(slr, "_prepare", boom)
    out = run_sizing(_tiny(), _config(), _inputs())
    assert out["status"] == "failed" and "RuntimeError: solver crashed" in out["verdict"]


def test_every_result_names_its_basis():
    out = run_sizing(_tiny(), _config(), _inputs())
    assert out["basis_note"] == slr.BASIS_NOTE


def _budget_activity(budget):
    """The loop's result and the capex-budget row's activity in each solved round."""
    seen = []

    def spy(*a, **kw):
        res = slr.solve_once(*a, **kw)
        if res.get("network") is not None:
            seen.append(float(res["network"].model.constraints["capex_budget_0"].lhs.solution.sum()))
        return res

    return run_sizing(_tiny(), _config(capex_budget_per_period={"0": budget}), _inputs(), solve=spy), seen


def test_the_project_capex_budget_binds_inside_the_loop():
    # A slack budget: the row is in every round's LP and the loop converges. The budget row read below is the last
    # solve's, which holds the transformer at its library size, so it is what the whole plan costs up front.
    out, slack = _budget_activity(1e12)
    assert out["status"] == "converged" and slack
    assert out["final"]["frozen"] == {"trafo": 125.0} and out["final"]["sizes"]["trafo"] == pytest.approx(125.0)
    # That amount is enough for the plan.
    out, enough = _budget_activity(slack[-1] * (1 + 1e-6))
    assert out["status"] == "converged", out["verdict"]
    assert enough[-1] == pytest.approx(slack[-1], rel=1e-5)
    # Below it: the first round fits, a later one cannot, so the loop fails rather than reporting sizes that break
    # the project's budget.
    out, tight = _budget_activity(0.9 * slack[-1])
    assert tight and tight[0] <= 0.9 * slack[-1] + 1e-3
    assert out["status"] == "failed", out["verdict"]


# ── the frozen transformer stays in the cost and in the budget (E8-01, E8-02, E8-03) ──

TRAFO_EUR_PER_MVA = 100_000.0


def _campus_24h(**link):
    """The first day of the weak-flat campus, weighted to a year, with a dear transformer."""
    n = _weak_flat_d()
    n.set_snapshots(n.snapshots[:24])
    n.snapshot_weightings.loc[:, "objective"] = 365.0
    n.links.at["trafo", "capital_cost"] = TRAFO_EUR_PER_MVA
    for col, value in link.items():
        n.links.at["trafo", col] = value
    return n


def _pinned_cost(n, size, cuts) -> float:
    """The LP cost of `n` under `cuts` with its transformer sized by the user's own equal bounds, nothing frozen."""
    m = n.copy()
    m.links.loc["trafo", ["p_nom_extendable", "p_nom_min", "p_nom_max", "pq_s_n_mva", "pq_p_cap_mw"]] = \
        [True, size, size, size, 0.98 * size]
    res = slr.solve_once(m, _config(), _inputs(), {"cuts": cuts, "frozen": {}}, reduce=False)
    assert res["status"] == "ok", res["condition"]
    return res["cost_eur"]


@pytest.mark.parametrize("reduce", [False, True], ids=["frozen in round 1", "frozen for the full year"])
def test_the_final_cost_holds_the_frozen_transformer(reduce):
    """E8-01: the converged cost is that of the same plan with the transformer in the objective."""
    if reduce:
        pytest.importorskip("tsam")
    n = _campus_24h()
    out = run_sizing(n, _config(), _inputs(reduce=reduce), freeze_after=2 if reduce else 1)
    assert out["status"] == "converged", out["verdict"]
    assert out["final"]["frozen"] == {"trafo": 125.0} and out["final"]["sizes"]["trafo"] == pytest.approx(125.0)
    assert out["final"]["cost_eur"] == pytest.approx(_pinned_cost(n, 125.0, out["final"]["cuts"]), rel=1e-9)
    assert out["final"]["cost_eur"] == pytest.approx(80_590_177, abs=1.0)
    costs = [r["cost_eur"] for r in [*out["rounds"], out["final"]]]
    assert costs == sorted(costs)
    assert out["warnings"] == []


def test_a_dearer_transformer_never_looks_cheaper_once_frozen():
    """E8-01: 100 MVA is the cheaper plan here, and reads cheaper; without the transformer the ranking reversed."""
    n, cuts = _campus_24h(), run_sizing(_campus_24h(), _config(), _inputs(), freeze_after=1)["final"]["cuts"]
    cost = {s: slr.solve_once(n, _config(), _inputs(), {"cuts": cuts, "frozen": {"trafo": s}}, reduce=False)["cost_eur"]
            for s in (100.0, 125.0)}
    assert cost[100.0] < cost[125.0]


def test_a_plan_over_the_capex_budget_fails_after_the_transformer_is_frozen():
    """E8-02: the budget row counts the frozen transformer; before, this plan converged at 123 % of its budget."""
    n = _tiny()
    n.links.at["trafo", "capital_cost"] = TRAFO_EUR_PER_MVA
    cfg = _config(capex_budget_per_period={"0": 198_271_073.0})
    out = run_sizing(n, cfg, _inputs(), freeze_after=1)
    assert out["rounds"][0]["status"] == "ok"
    assert out["status"] == "failed", out["verdict"]


def test_converging_in_the_freeze_round_says_the_rounded_size_is_not_in_the_cost():
    """E8-03: round 2 solved 103.36 MVA and names 125 MVA."""
    out = run_sizing(_campus_24h(), _config(), _inputs(), freeze_after=2)
    assert out["status"] == "converged" and len(out["rounds"]) == 2
    assert out["final"]["sizes"]["trafo"] < 104.0 and out["library"] == {"trafo": 125.0}
    assert out["final"]["library_in_cost"] is False
    assert "“trafo” was set to 125 MVA" in out["final"]["cost_note"]


def test_a_transformer_with_a_module_size_can_be_frozen_at_a_library_size():
    # 40 MVA modules: 125 MVA is not a multiple, so a frozen link still held to them has no feasible size.
    out = run_sizing(_campus_24h(p_nom_mod=40.0, p_nom_max=160.0, pq_p_cap_mw=156.8), _config(), _inputs(),
                     freeze_after=1)
    assert out["status"] == "converged", out["verdict"]
    assert out["final"]["sizes"]["trafo"] == pytest.approx(125.0)


def test_a_connection_schedule_binds_on_the_frozen_transformer():
    from services.adequacy import energization as en

    n = _campus_24h()
    n.links_t[en.ATTR] = pd.DataFrame({"trafo": 90.0}, index=n.snapshots)
    res = slr.solve_once(n, _config(), _inputs(), {"cuts": {}, "frozen": {"trafo": 125.0}}, reduce=False)
    assert res["status"] == "ok", res["condition"]
    assert res["network"].links_t.p0["trafo"].max() <= 90.0 + 1e-6


@pytest.mark.parametrize("p_nom", [0.0, 40.0])
def test_a_connection_schedule_binds_on_a_set_capacity(p_nom):
    from services.adequacy import energization as en

    n = _campus_24h(p_nom=p_nom, p_nom_set=110.0)
    n.links_t[en.ATTR] = pd.DataFrame({"trafo": 90.0}, index=n.snapshots)
    res = slr.solve_once(n, _config(), _inputs(), {"cuts": {}, "frozen": {}}, reduce=False)
    assert res["status"] == "ok", res["condition"]
    assert res["sizes"]["trafo"] == pytest.approx(110.0)
    assert res["network"].links_t.p0["trafo"].max() == pytest.approx(90.0)


def test_a_frozen_transformer_keeps_its_size_as_the_library_size():
    # The flow later fits a smaller size; the plan still holds, and pays for, the frozen one.
    n = _campus_24h()
    flow = pd.Series(70.0, n.snapshots)
    check, s_n = slr._transformer(n, _inputs(), {"cuts": {}, "frozen": {"trafo": 125.0}}, flow)
    assert check["ok"] and s_n == 125.0 and check["library"] == {"trafo": 125.0}
    check, s_n = slr._transformer(n, _inputs(), {"cuts": {}, "frozen": {}}, flow)
    assert check["ok"] and s_n == 80.0 and check["library"] == {"trafo": 80.0}


# ── an existing transformer stays as it is (C1), and says when its rating is assumed (C2) ──


def _built(**link):
    """The 24 h campus with its transformer fixed at 110 MW (rating 110 MVA), a size no library holds."""
    return _campus_24h(**{"p_nom_extendable": False, "p_nom": 110.0, "pq_s_n_mva": 110.0, **link})


@pytest.mark.parametrize("reduce", [False, True], ids=["one round", "with a full year"])
def test_an_existing_transformer_is_never_resized(reduce):
    if reduce:
        pytest.importorskip("tsam")
    seen = []

    def spy(*a, **kw):
        res = slr.solve_once(*a, **kw)
        seen.append(res["network"].links.loc["trafo", ["p_nom", "p_nom_min", "p_nom_max", "p_nom_extendable"]].tolist())
        return res

    n = _built()
    out = run_sizing(n, _config(), _inputs(reduce=reduce), freeze_after=1, solve=spy)
    assert out["status"] == "converged", out["verdict"]
    assert seen and all(row == [110.0, 0.0, 125.0, False] for row in seen)
    assert out["library"] == {} and out["frozen"] == {} and out["final"]["sizes"]["trafo"] == 110.0
    assert out["fixed_transformer_mva"] == 110.0
    assert "The transformer “trafo” is an existing one (110 MVA), so it was not resized. The transformer sizes you " \
           "entered were not used." in out["notes"]
    assert out["warnings"] == []


def test_a_flow_above_an_existing_transformers_rating_cuts_the_import_at_that_rating():
    n = _built(pq_s_n_mva=100.0)
    flow = pd.Series(105.0, n.snapshots)                      # 107.1 MVA at pf 0.98; the library's 125 would hold it
    check, s_n = slr._transformer(n, _inputs(), {"cuts": {}, "frozen": {}}, flow)
    assert not check["ok"] and s_n == 100.0 and check["limit"] == 100.0
    assert check["cut"] == {"import_cap_mw": pytest.approx(98.0)} and "library" not in check
    out = run_sizing(n, _config(), _inputs())
    assert out["status"] == "converged", out["verdict"]
    assert next(c for c in out["final"]["checks"] if c["name"] == "transformer")["value"] <= 100.0 + 1e-6


def test_a_set_capacity_is_a_size_the_user_fixed():
    out = run_sizing(_campus_24h(p_nom_set=110.0), _config(), _inputs(), freeze_after=1)
    assert out["status"] == "converged", out["verdict"]
    assert out["library"] == {} and out["final"]["sizes"]["trafo"] == pytest.approx(110.0)
    assert out["fixed_transformer_mva"] == 125.0              # its entered rating
    assert out["notes"] == ["You set the size of the transformer “trafo” to 110 MW, so it was not resized. That size is in "
                            "the cost. Its rating is 125 MVA. The transformer sizes you entered were not used."]
    assert slr._built_rating(_campus_24h(p_nom_set=110.0), _inputs(rating_assumed=True)) == 110.0


@pytest.mark.parametrize("assumed, tail", [(False, ""), (True, " (assumed rating)")])
def test_an_existing_transformers_check_says_when_its_rating_is_assumed(assumed, tail):
    n, inp = _built(), _inputs(rating_assumed=assumed)
    state = {"cuts": {}, "frozen": {}}
    ok, _ = slr._transformer(n, inp, state, pd.Series(80.0, n.snapshots))
    cut, _ = slr._transformer(n, inp, state, pd.Series(110.0, n.snapshots))
    in_warning = tail.replace(" (", ", ").rstrip(")")
    assert ok["ok"] and ok["note"] == "existing transformer, not resized" + tail
    need = "The flow needs 112.2 MVA, more than the existing transformer's "
    assert not cut["ok"] and cut["note"] == need + (
        "assumed rating of 110 MVA. If its real rating is higher, enter it under “Transformer rating (MVA)”." if assumed
        else "rating of 110 MVA.")
    out = run_sizing(n, _config(), inp)
    pq = next(c for c in out["final"]["checks"] if c["name"] == "pq")
    assert pq["note"] == tail.strip()
    assert any(f"is an existing one (110 MVA{in_warning})" in w for w in out["notes"])


ABOVE = ("The cost counts only the capacity of “trafo” above the 40 MW already there. Replacing the old transformer "
         "completely costs more.")
SET = "You set the size of the transformer “trafo” to 110 MW, so it was not resized."


@pytest.mark.parametrize("link, size, notes", [
    ({"p_nom": 40.0}, 125.0, [ABOVE]),
    ({"p_nom": 40.0}, 40.0, []),                               # nothing bought
    ({}, 125.0, []),
    ({"p_nom": 40.0, "capital_cost": 0.0}, 125.0, []),         # no price, so nothing is left out
    ({"p_nom": 40.0, "capital_cost": 0.0, "fom_cost": 5.0}, 125.0, [ABOVE]),
    ({"p_nom": 40.0, "capital_cost": 0.0, "overnight_cost": 1e6}, 125.0, [ABOVE]),
    ({"p_nom_set": 110.0, "pq_s_n_mva": 110.0}, 110.0, [SET + " That size is in the cost."]),
    ({"p_nom_set": 110.0, "pq_s_n_mva": 110.0, "capital_cost": 0.0}, 110.0, [SET]),
    ({"p_nom_set": 110.0, "p_nom": 40.0}, 110.0, [SET + " Its rating is 125 MVA.", ABOVE]),
    ({"p_nom_extendable": False, "p_nom": 40.0}, 40.0,
     ["The transformer “trafo” is an existing one (125 MVA), so it was not resized."])])
def test_the_row_says_which_part_of_the_transformer_its_cost_holds(link, size, notes):
    n = _campus_24h(**link)
    assert slr._size_notes(n, _inputs(transformer_library_mva=()), {"sizes": {"trafo": size}}) == notes


def test_a_set_capacitys_check_does_not_call_it_an_existing_transformer():
    n, state = _campus_24h(p_nom_set=110.0), {"cuts": {}, "frozen": {}}
    ok, _ = slr._transformer(n, _inputs(), state, pd.Series(80.0, n.snapshots))
    cut, _ = slr._transformer(n, _inputs(), state, pd.Series(130.0, n.snapshots))
    assert ok["note"] == "size set by the user, not resized"
    assert cut["note"] == "The flow needs 132.7 MVA, more than the transformer's rating of 125 MVA."


def test_an_assumed_rating_is_not_named_on_a_transformer_the_loop_sizes():
    out = run_sizing(_campus_24h(), _config(), _inputs(rating_assumed=True), freeze_after=1)
    assert out["rounds"][0]["frozen"] == {}                   # a round before the size is fixed reads it too
    assert not [c for r in [*out["rounds"], out["final"]] for c in r["checks"] if "assumed rating" in c["note"]]
    assert out["notes"] == []


def test_a_request_cannot_say_whether_the_rating_is_assumed(tmp_path):
    with pytest.raises(SizingLoopRefusal, match="rating_assumed is not an input"):
        slr.project_inputs({"rating_assumed": False}, tmp_path)


# ── the sizes the loop may choose (C3) ──


def test_only_sizes_within_the_links_limits_are_chosen():
    def allowed(**link):
        return slr._allowed_sizes(_campus_24h(**link), _inputs())

    assert allowed() == [63.0, 80.0, 100.0, 125.0]
    assert allowed(p_nom_max=110.0) == [63.0, 80.0, 100.0]
    assert allowed(p_nom_min=80.0) == [80.0, 100.0, 125.0]
    assert allowed(p_nom=90.0) == [90.0, 100.0, 125.0]         # what is there is a size too, and nothing below it
    assert allowed(p_nom=90.0, p_nom_min=100.0) == [100.0, 125.0]


@pytest.mark.parametrize("sizes, tail", [((63.0, 125.0), " The transformer sizes you entered were not used."), ((), "")])
def test_the_note_on_an_existing_transformer_names_entered_sizes_only_when_there_are_some(sizes, tail):
    out = run_sizing(_built(), _config(), _inputs(transformer_library_mva=sizes))
    assert out["notes"][0] == "The transformer “trafo” is an existing one (110 MVA), so it was not resized." + tail


def test_a_schedule_holds_in_every_hour_of_a_run_on_a_set_capacity():
    from services.adequacy import energization as en

    n = _campus_24h(p_nom=40.0, p_nom_set=110.0)
    n.links_t[en.ATTR] = pd.DataFrame({"trafo": 90.0}, index=n.snapshots)
    flows = []

    def spy(*a, **kw):
        res = slr.solve_once(*a, **kw)
        flows.append(res["network"].links_t.p0["trafo"].copy())
        return res

    out = run_sizing(n, _config(), _inputs(), solve=spy)
    assert out["status"] == "converged", out["verdict"]
    assert flows and all((f <= 90.0 + 1e-6).all() for f in flows)
    # The result the pick is made from: the set capacity, checked at the scheduled flow.
    assert out["final"]["sizes"]["trafo"] == pytest.approx(110.0)
    check = next(c for c in out["final"]["checks"] if c["name"] == "transformer")
    assert check["ok"] and check["value"] <= 90.0 / 0.98 + 1e-6


def test_an_existing_transformer_needs_no_sizes_to_choose_from():
    slr._check_inputs(_built(), _inputs(transformer_library_mva=()))
    with pytest.raises(SizingLoopRefusal, match="library is empty"):
        slr._check_inputs(_campus_24h(), _inputs(transformer_library_mva=()))


def test_a_need_above_the_largest_allowed_size_cuts_the_import_there():
    n = _campus_24h(p_nom_max=110.0)
    check, s_n = slr._transformer(n, _inputs(), {"cuts": {}, "frozen": {}}, pd.Series(103.0, n.snapshots))
    assert not check["ok"] and s_n == 100.0 and check["cut"] == {"import_cap_mw": pytest.approx(98.0)}
    assert check["note"] == "The flow needs 105.1 MVA, more than the largest transformer size allowed, 100 MVA."
    held, _ = slr._transformer(n, _inputs(), {"cuts": {}, "frozen": {"trafo": 100.0}}, pd.Series(103.0, n.snapshots))
    assert held["cut"] == {"import_cap_mw": pytest.approx(98.0)}
    assert held["note"] == "The flow needs 105.1 MVA, more than the 100 MVA chosen for this transformer."
    out = run_sizing(n, _config(), _inputs())
    assert out["status"] == "converged", out["verdict"]
    assert out["library"] == {"trafo": 100.0}


def test_no_allowed_size_is_refused_by_name_before_the_first_solve():
    solves = []
    with pytest.raises(SizingLoopRefusal, match=r"63, 80, 100, 125 MVA\) fits the capacity limits of the link “trafo” \(0 to 50 MW\)\. Enter a size"):
        run_sizing(_campus_24h(p_nom_max=50.0), _config(), _inputs(), solve=lambda *a, **kw: solves.append(a))
    assert solves == []


def test_built_capacity_is_not_charged_again_when_the_size_is_frozen():
    out = run_sizing(_campus_24h(p_nom=40.0), _config(), _inputs(), freeze_after=1)
    assert out["status"] == "converged", out["verdict"]
    assert out["final"]["cost_eur"] == pytest.approx(80_590_177 - 40.0 * TRAFO_EUR_PER_MVA, abs=1.0)
    assert out["notes"] == [ABOVE]


# ── a capex budget is checked at the library size (C4) ──


def test_a_budget_only_the_unrounded_size_meets_is_not_converged():
    """103.36 MVA fits this budget and 125 MVA does not: the closing solve at 125 MVA says so."""
    seen = []

    def spy(*a, **kw):
        res = slr.solve_once(*a, **kw)
        net = res.get("network")
        seen.append(None if net is None else float(net.model.constraints["capex_budget_0"].lhs.solution.sum()))
        return res

    free = run_sizing(_campus_24h(), _config(capex_budget_per_period={"0": 1e12}), _inputs(), solve=spy)
    assert free["status"] == "converged", free["verdict"]
    assert free["final"]["basis"] == "library_sizes" and free["final"]["frozen"] == {"trafo": 125.0}
    assert free["final"]["cost_eur"] == pytest.approx(80_590_177, abs=1.0) and free["warnings"] == []
    unrounded, rounded = seen[-2], seen[-1]
    assert unrounded < rounded
    out = run_sizing(_campus_24h(), _config(capex_budget_per_period={"0": (unrounded + rounded) / 2}), _inputs())
    assert out["status"] == "failed", out["verdict"]
    assert out["verdict"].startswith("failed: the solve at the library sizes did not reach an optimum")
    assert all(r["status"] == "ok" for r in out["rounds"])


@pytest.mark.parametrize("budget, held", [(None, False), ({}, False), ({"0": 0.0}, False), ({"0": "x"}, False),
                                          ({"0": math.inf}, False), ({"0": None, "1": 5.0}, True)])
def test_a_budget_the_solve_chain_ignores_adds_no_closing_solve(budget, held):
    assert slr._has_capex_budget(_config(capex_budget_per_period=budget)) is held


@pytest.mark.parametrize("setting, value, named", [
    ("commercial", {"poc_link": "grid_import", "connection": {"id": "agreement"}}, "commercial bindings are set on this project and are not applied to the loop"),
    ("fixed_sizes", "nameplate", "Capacity > sizing is off"),
])
def test_a_pre_solve_setting_the_loop_cannot_reproduce_is_refused_by_name(setting, value, named):
    with pytest.raises(SizingLoopRefusal, match=named):
        run_sizing(_tiny(), _config(**{setting: value}), _inputs())


def test_island_constraints_are_not_refused_and_the_solves_read_the_given_storage_dir(tmp_path):
    """DC coherence C#18: the loop solves with island limits on, under a private context whose storage_dir is the
    caller's sidecar copy (the island rows read island_config.json there)."""
    from services.pypsa_service import PyPSAService

    assert slr.refusals(_config(island_constraints=True)) == []
    seen = []

    def solve(*a, **kw):
        seen.append(PyPSAService.solve_target_context().storage_dir)  # what the island wrap reads
        return slr.solve_once(*a, **kw)

    run_sizing(_tiny(), _config(), _inputs(), max_rounds=1, solve=solve, storage_dir=str(tmp_path))
    assert seen and set(seen) == {str(tmp_path)}


def test_without_tsam_the_inner_rounds_say_full_year(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "tsam", None)
    monkeypatch.setitem(sys.modules, "tsam.timeseriesaggregation", None)
    out = run_sizing(_tiny(), _config(), _inputs(reduce=True))
    inner = [r for r in out["rounds"] if r["basis"] == "rounds"]
    assert inner and all(r["info"]["basis"] == "full_year" for r in inner)
    assert "tsam not available: inner rounds solve the full year" in out["basis_note"]


def test_committable_units_and_project_solver_options_are_named():
    n = _tiny()
    n.generators.loc["import", "committable"] = True
    lines = slr.basis_lines(_config(), n)
    # DC chain 25: the loop now commits as the project solve does (was "solved as a MIP with n.optimize's defaults").
    assert any(line.startswith("The 1 committable unit is committed as the project solve commits it")
               and "representative-period joins" in line
               for line in lines)
    assert not any("committable" in line for line in slr.basis_lines(_config(), _tiny()))
    out = run_sizing(_tiny(), _config(presolve_enabled=False), _inputs())
    assert "the project's solver and presolve options are not merged" in out["basis_note"]


def test_voll_and_dsr_slacks_leave_the_project_registry_as_found(monkeypatch):
    from services.pypsa_service import PyPSAService
    from services.solver.vintage_store import _frozen_vintage_store

    marked = []
    real_mark = PyPSAService.mark_transient.__func__
    monkeypatch.setattr(PyPSAService, "mark_transient",
                        classmethod(lambda cls, c, name: (marked.append(name), real_mark(cls, c, name))))
    ctx = PyPSAService._transient_target(ensure=True)
    PyPSAService.mark_transient("Generator", "project-solve-slack")   # a mark a project solve holds
    _frozen_vintage_store()["sentinel"] = 1.0

    def registry():
        with ctx.transient_lock:
            return {k: set(v) for k, v in ctx.transient_rows.items()}, dict(_frozen_vintage_store())

    before = registry()
    during = []
    real_forward = slr.forward_checks

    def forward(result, state, inp):                         # the restores wait until the forward checks are done
        own = PyPSAService._transient_target(ensure=False)
        during.append(own is not ctx and bool(own.transient_rows) and registry()[0] == before[0])
        return real_forward(result, state, inp)

    monkeypatch.setattr(slr, "forward_checks", forward)
    cfg = _config(voll=10_000.0, dsr_price_eur_per_mwh=500.0, dsr_share_of_load=0.1, dsr_buses=["mv"])
    out = run_sizing(_tiny(), cfg, _inputs())
    assert out["status"] in ("converged", "not_converged"), out["verdict"]
    assert marked and during and all(during)                 # registered on the loop's own context, not the project's
    assert registry() == before and "project-solve-slack" in before[0]["Generator"]
    PyPSAService.unmark_transient("Generator", "project-solve-slack")


@pytest.mark.parametrize("mode", ["rolling", "myopic"])
def test_a_rolling_or_myopic_project_is_named_in_the_basis(mode):
    out = run_sizing(_tiny(), _config(solve_strategy=mode), _inputs())
    assert f"the project solves {mode}; the loop sizes one full-horizon LP" in out["basis_note"]


def test_a_network_without_pq_tags_is_refused():
    n = _tiny()
    for col in ("pq_x_pu", "pq_pf", "pq_s_n_mva", "pq_p_cap_mw", "pq_pf_req", "statcom_capital_cost"):
        n.links[col] = np.nan
    with pytest.raises(SizingLoopRefusal, match="PQ tags"):
        run_sizing(n, _config(), _inputs())


# ── the reduced year and the full-year final solve ──────────────────────────


def test_inner_rounds_solve_a_reduced_year_and_the_final_solve_the_full_year():
    pytest.importorskip("tsam")
    seen = []

    def solve(base, config, inp, state, *, reduce, **kw):
        seen.append(reduce)
        return slr.solve_once(base, config, inp, state, reduce=reduce, **kw)

    n = _weak_flat_d(weeks=4)
    cfg = _config(lf_k_periods=1, lf_period_length_h=168)
    out = run_sizing(n, cfg, _inputs(reduce=True), solve=solve)
    assert seen[-1] is False and all(seen[:-1])
    inner = out["rounds"][0]["info"]
    assert inner["basis"] == "reduced_year" and inner["snapshots"] == 168 and inner["of"] == 4 * 168
    # DC chain 25: every solved row names how it committed units ("none" here: no committable unit).
    assert out["final"]["info"] == {"basis": "full_year", "snapshots": 4 * 168, "of": 4 * 168, "uc": "none"}
    assert all(r["solve_s"] >= 0 for r in out["rounds"])


def test_the_reduced_year_keeps_the_full_years_weight():
    pytest.importorskip("tsam")
    n = _weak_flat_d(weeks=4)
    red, info = slr.reduce_year(n, _config(lf_k_periods=1, lf_period_length_h=168))
    assert info["snapshots"] == 168
    # Each column keeps its own year: objective 8760 h, stores and generators 4 x 168 h of 1 h steps.
    for col in n.snapshot_weightings.columns:
        assert red.snapshot_weightings[col].sum() == pytest.approx(n.snapshot_weightings[col].sum()), col
    assert red.snapshot_weightings["stores"].max() == pytest.approx(4.0)
    assert len(n.snapshots) == 4 * 168                     # the caller's network is not reduced


def test_the_clustering_cache_keeps_no_entry_for_the_runner():
    from services import time_aggregation_service as tas

    before = set(tas._cache)
    slr.reduce_year(_weak_flat_d(weeks=4), _config(lf_k_periods=1, lf_period_length_h=168))
    assert set(tas._cache) == before


def test_reduced_rounds_passing_and_a_failing_full_year_is_not_converged():
    pytest.importorskip("tsam")
    def solve(base, config, inp, state, *, reduce, **kw):
        return slr.solve_once(base, config, inp, state, reduce=reduce, **kw)

    real = slr.forward_checks

    def forward(result, state, inp):
        checks = real(result, state, inp)
        if result["info"]["basis"] == "full_year":
            checks.append(slr._check("full_year_probe", False, cut={"pst_rhs_mva": 0.0}))
        else:
            checks = [{**c, "ok": True} for c in checks]
        return checks

    import unittest.mock as mock

    with mock.patch.object(slr, "forward_checks", forward):
        out = run_sizing(_weak_flat_d(weeks=4), _config(lf_k_periods=1, lf_period_length_h=168),
                         _inputs(reduce=True), solve=solve)
    assert out["status"] == "not_converged"
    assert out["verdict"].startswith("not converged: reduced-year rounds passed, full year failed")


# ── the control-settings sheet ──────────────────────────────────────────────


def test_a_converged_run_writes_the_control_settings_sheet(tmp_path):
    dyr = tmp_path / "campus.dyr"
    out = run_sizing(_tiny(), _config(), _inputs(dyr_path=str(dyr)))
    assert out["status"] == "converged", out["verdict"]
    assert out["sheet"] is not None
    assert sorted(p.split("/")[-1] for p in out["sheet_paths"]) == ["campus.control_settings.csv",
                                                                   "campus.control_settings.json"]


# ── the objective scale (homer-parity 02f): every value read from a solved round is in EUR or €/MWh ──


def _same(a, b, path="") -> list[str]:
    """Where `a` and `b` differ: numbers to rel 1e-6 (the LP's argmin is scale-invariant up to the solver's
    tolerance), everything else with ==."""
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) != set(b):
            return [f"{path}: keys {sorted(set(a) ^ set(b))}"]
        return [d for k in a for d in _same(a[k], b[k], f"{path}.{k}")]
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            return [f"{path}: length {len(a)} != {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in _same(x, y, f"{path}[{i}]")]
    numbers = (int, float, np.integer, np.floating)
    if isinstance(a, numbers) and isinstance(b, numbers) and not isinstance(a, bool) and not isinstance(b, bool):
        if math.isnan(a) and math.isnan(b):
            return []
        return [] if a == pytest.approx(b, rel=1e-6, abs=1e-6) else [f"{path}: {a!r} != {b!r}"]
    return [] if a == b else [f"{path}: {a!r} != {b!r}"]


def _scaled_run(monkeypatch, **scale) -> tuple[dict, list, list]:
    """`run_sizing` on `_tiny()` with a harmonics hook and a campus adapter that record what they read from each
    solved round; returns the result, those reads, and the objective scale each round's solve applied."""
    from services.solver import objective

    applied, seen = [], []
    reverse = _rescale_results_for_objective   # the module's own, never an earlier run's spy

    def spy(n, log_queue=None):
        applied.append(getattr(n, "_pypsa_gui_objective_scale", 1.0))
        return reverse(n, log_queue)

    monkeypatch.setattr(objective, "_rescale_results_for_objective", spy)

    def harmonics(n, sizes):
        seen.append(("harmonics", float(n.objective), float(n.buses_t.marginal_price.abs().max().max())))
        return 25_000.0

    def campus(n, result):
        seen.append(("campus", float(n.objective), float(n.buses_t.marginal_price.abs().max().max()),
                     float(result["cost_eur"])))
        return {"ok": True, "lever": "cut", "cut": {}}

    out = run_sizing(_tiny(), _config(voll=10_000.0, **scale),
                     _inputs(harmonics=harmonics, campus={"gfm_tuning": campus}))
    return out, seen, applied


@pytest.mark.parametrize("scale", [{"user_objective_scale": 10.0}, {"auto_objective_scale": True}],
                         ids=["user", "auto"])
def test_every_read_of_a_solved_round_is_in_eur_whatever_the_objective_scale(monkeypatch, scale):
    """homer-parity 02f (GK A A2-1 on #1466): the LP cost, the cost total with the filter cost, the forward checks,
    the verdict and what a hook reads off the solved network (n.objective, the bus duals) equal the unscaled run's.
    The sizes and the sheet's values are left out: they are a primal optimum, which a ×0.001 objective may move
    along a tie (equal cost) without any unit being wrong; the sheet is compared by its shape only."""
    base, base_seen, base_applied = _scaled_run(monkeypatch)
    out, seen, applied = _scaled_run(monkeypatch, **scale)
    assert base["status"] == "converged" and base["sheet"] is not None, base["verdict"]
    assert max(r[2] for r in base_seen) > 0                                  # the duals are there to read
    rows = ("cost_eur", "filter_cost_eur", "total_cost_eur", "checks", "failing", "not_run")
    assert _same([{k: r.get(k) for k in rows} for r in out["rounds"]],
                 [{k: r.get(k) for k in rows} for r in base["rounds"]]) == []
    assert _same(seen, base_seen) == []
    keys = ("status", "verdict", "warnings", "library")
    assert _same({k: out[k] for k in keys}, {k: base[k] for k in keys}) == []
    assert out["sheet"] is not None and sorted(out["sheet"]) == sorted(base["sheet"])
    assert set(base_applied) == {1.0}
    assert applied and all(abs(s - 1.0) > 1e-9 for s in applied), applied   # the scale really applied
