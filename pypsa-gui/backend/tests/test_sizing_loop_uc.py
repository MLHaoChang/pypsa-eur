"""
DC study chain 25: the sizing loop's inner solves commit units as the project solve does, with a relaxed-UC speed
path (`.scratch/dc-template-study-chain/issues/25-sizing-loop-honours-uc-and-scuc-settings.md`, GK A U1-U6).
"""

from __future__ import annotations

import contextlib
import math
from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest
from pypsa.optimization.optimize import OptimizationAccessor

from services.adequacy import sizing_loop_runner as slr
from services.adequacy.sizing_loop_runner import SizingLoopRefusal, run_sizing
from tests.test_sizing_loop_runner import _config, _inputs, _tiny


def _uc_net():
    """The two-hour weak-flat campus plus a committable diesel unit, cheaper than import above its minimum load."""
    n = _tiny()
    n.add(
        "Generator",
        "diesel",
        bus="mv",
        p_nom=60.0,
        committable=True,
        p_min_pu=0.5,
        marginal_cost=60.0,
        up_time_before=0,
    )
    return n


@pytest.fixture
def calls(monkeypatch):
    """Every `n.optimize` call's keywords, the committable flags it solved with and its binary-variable count."""
    seen = []
    real = OptimizationAccessor.__call__

    def spy(self, *a, **kw):
        n = self._n
        row = {
            "kw": kw,
            "gen_cmt": n.generators.get("committable", pd.Series(dtype=bool)).to_dict(),
            "link_cmt": n.links.get("committable", pd.Series(dtype=bool)).to_dict(),
        }
        seen.append(row)
        out = real(self, *a, **kw)
        row["binaries"] = (
            len(n.model.binaries) if getattr(n, "model", None) is not None else 0
        )
        return out

    monkeypatch.setattr(OptimizationAccessor, "__call__", spy)
    return seen


# ── (a) UC on: committed-unit results ──────────────────────────────────────


def test_uc_on_reports_committed_units_from_a_binary_solve(calls):
    out = run_sizing(_uc_net(), _config(), _inputs())
    assert out["committed_basis"] == slr.UC_BINARY
    assert all(r["info"]["uc"] == slr.UC_BINARY for r in out["rounds"])
    diesel = next(u for u in out["committed"] if u["name"] == "diesel")
    assert diesel["component"] == "Generator"
    # Binary, on the full year (generator weighting 1): whole hours, and start-ups a count (not the objective's 4,380).
    assert diesel["committed_h"] in (0.0, 1.0, 2.0)
    assert diesel["starts"] in (0.0, 1.0, 2.0)
    assert all(c["binaries"] > 0 for c in calls)
    assert not any(c["kw"].get("linearized_unit_commitment") for c in calls)


def test_no_committable_unit_reports_none(calls):
    out = run_sizing(_tiny(), _config(), _inputs())
    assert out["committed_basis"] == slr.UC_NONE and out["committed"] is None
    assert out["uc_inner"] == "project"


# ── (c) the project's MIP gap and time limit reach the solver ─────────────


def test_the_project_mip_gap_and_time_limit_reach_the_solver(calls):
    run_sizing(_uc_net(), _config(mip_gap=0.02, mip_time_limit_s=30), _inputs())
    opts = calls[0]["kw"]["solver_options"]
    assert opts["mip_rel_gap"] == pytest.approx(0.02)
    assert opts["time_limit"] == pytest.approx(30.0)


def test_the_loops_own_solver_options_keep_winning(calls):
    run_sizing(
        _uc_net(),
        _config(mip_gap=0.02),
        _inputs(),
        solver_options={"solver_options": {"mip_rel_gap": 0.05, "threads": 1}},
    )
    opts = calls[0]["kw"]["solver_options"]
    assert opts["mip_rel_gap"] == pytest.approx(0.05) and opts["threads"] == 1


# ── (b) the relaxed speed path, labelled ───────────────────────────────────


def test_the_relaxed_path_linearises_the_inner_rounds_and_says_so(calls, monkeypatch):
    import sys

    monkeypatch.setitem(
        sys.modules, "tsam", None
    )  # the reduced rounds fall back to the full year
    monkeypatch.setitem(sys.modules, "tsam.timeseriesaggregation", None)
    out = run_sizing(_uc_net(), _config(), _inputs(reduce=True, uc_inner="relaxed"))
    inner = [r for r in out["rounds"] if r["basis"] == "rounds"]
    assert inner and all(r["info"]["uc"] == slr.UC_RELAXED for r in inner)
    assert (
        calls[0]["kw"]["linearized_unit_commitment"] is True
        and calls[0]["binaries"] == 0
    )
    assert (
        "The inner rounds use relaxed unit commitment for speed. The full-year solve commits"
        in out["basis_note"]
    )
    assert out["uc_inner"] == "relaxed"
    if out["final"] is not None:  # the full-year solve commits binary
        assert (
            out["final"]["info"]["uc"] == slr.UC_BINARY
            and out["committed_basis"] == slr.UC_BINARY
        )
        assert "linearised, not binary" not in out["verdict"]
        assert (
            not calls[-1]["kw"].get("linearized_unit_commitment")
            and calls[-1]["binaries"] > 0
        )
    else:
        assert "committed-unit results are linearised, not binary" in out["verdict"]


@pytest.mark.parametrize(
    "kw, words",
    [
        (dict(uc_inner="fast"), "uc_inner must be one of project, relaxed"),
        (dict(uc_inner="relaxed", reduce=False), "uc_inner relaxed needs reduce on"),
    ],
)
def test_a_bad_uc_inner_is_refused(kw, words):
    with pytest.raises(SizingLoopRefusal, match=words):
        _inputs(**kw)


def test_a_relaxed_verdict_names_the_linearised_results():
    rows = [
        {
            "round": 1,
            "basis": "rounds",
            "info": {"uc": slr.UC_RELAXED, "committed": [{"name": "d"}]},
        }
    ]
    out = {
        "verdict": "not converged: pst",
        "rounds": rows,
        "final": rows[0],
    }  # the verdict row
    slr._label_uc(out, _inputs(reduce=True, uc_inner="relaxed"))
    assert out["verdict"] == (
        "not converged: pst. Unit commitment was relaxed for speed, so committed-unit "
        "results are linearised, not binary."
    )
    assert out["committed_basis"] == slr.UC_RELAXED and out["committed"] == [
        {"name": "d"}
    ]
    final = {
        "round": 1,
        "basis": "full_year",
        "info": {"uc": slr.UC_BINARY, "committed": []},
    }
    out = {"verdict": "converged", "rounds": rows, "final": final}
    slr._label_uc(out, _inputs(reduce=True, uc_inner="relaxed"))
    assert out["verdict"] == "converged" and out["committed_basis"] == slr.UC_BINARY


def test_a_relaxed_converged_result_is_never_handed_off(monkeypatch):
    """The control-settings sheet (the hand-off `chosen_sheet.choose` keeps) is built only from a solve that
    committed as the project does: a converged run whose verdict row is relaxed has none."""
    from services import control_settings

    monkeypatch.setattr(
        control_settings, "sheet_from_solved", lambda *a, **k: {"ok": True}
    )
    monkeypatch.setattr(
        slr,
        "forward_checks",
        lambda r, s, inp: [{"name": "pst", "ok": True, "lever": "cut"}],
    )

    def solve(
        base, config, inp, state, *, reduce, **kw
    ):  # a bug that leaves the full year relaxed
        return {
            "status": "ok",
            "condition": "optimal",
            "cost_eur": 1.0,
            "sizes": {"trafo": 1.0},
            "info": {"uc": slr.UC_RELAXED},
            "network": object(),
        }

    out = run_sizing(
        _uc_net(), _config(), _inputs(reduce=True, uc_inner="relaxed"), solve=solve
    )
    assert out["status"] == "converged" and out["committed_basis"] == slr.UC_RELAXED
    assert out["sheet"] is None
    out = run_sizing(
        _uc_net(),
        _config(),
        _inputs(),
        solve=lambda *a, **k: {**solve(*a, **k), "info": {"uc": slr.UC_BINARY}},
    )
    assert out["sheet"] == {"ok": True}


# ── U5: the MIP's stop, named where it binds ───────────────────────────────


def test_a_time_limit_without_an_incumbent_fails_the_round():
    n, info = SimpleNamespace(objective=math.nan), {"uc": slr.UC_BINARY}
    assert slr._classify_mip(
        n, SimpleNamespace(mip_time_limit_s=30), "time_limit", info
    ) == ("warning", "no feasible solution before the 30 s MIP time limit")


def test_a_time_limit_with_an_incumbent_passes_and_is_named(monkeypatch):
    monkeypatch.setattr(slr, "_achieved_gap", lambda n: 0.031)
    info = {"uc": slr.UC_BINARY}
    out = slr._classify_mip(
        SimpleNamespace(objective=5.0),
        SimpleNamespace(mip_time_limit_s=30),
        "time_limit",
        info,
    )
    assert out == ("ok", "optimal")
    assert info["mip"] == "the MIP stopped at its 30 s time limit, at gap 0.031"


def test_a_gap_is_named_only_where_it_binds(monkeypatch):
    cfg = SimpleNamespace(mip_gap=0.01)
    monkeypatch.setattr(slr, "_achieved_gap", lambda n: 0.004)
    info = {"uc": slr.UC_BINARY}
    assert slr._classify_mip(SimpleNamespace(objective=1.0), cfg, "optimal", info) == (
        "ok",
        "optimal",
    )
    assert info["mip"] == "the MIP stopped at gap 0.004, within its 0.01 limit"
    monkeypatch.setattr(slr, "_achieved_gap", lambda n: 0.0)
    info = {"uc": slr.UC_BINARY}
    slr._classify_mip(SimpleNamespace(objective=1.0), cfg, "optimal", info)
    assert "mip" not in info
    info = {"uc": slr.UC_LINEARISED}  # no MIP: nothing to name, nothing to fail
    assert slr._classify_mip(
        SimpleNamespace(objective=math.nan), cfg, "time_limit", info
    ) == ("ok", "time_limit")


def test_the_verdict_names_each_mip_stop():
    rows = [
        {
            "round": 1,
            "basis": "rounds",
            "info": {"uc": slr.UC_BINARY, "mip": "the MIP stopped at gap 0.02"},
        },
        {"round": 2, "basis": "rounds", "info": {"uc": slr.UC_BINARY}},
    ]
    final = {
        "round": 2,
        "basis": "full_year",
        "info": {"uc": slr.UC_BINARY, "mip": "the MIP stopped at its time limit"},
    }
    out = {"verdict": "converged", "rounds": rows, "final": final}
    slr._label_uc(out, _inputs())
    assert out["verdict"] == (
        "converged. The MIP stopped before proving optimality in 2 solves. The basis note "
        "names each."
    )
    assert out["uc_lines"] == [
        "Round 1: the MIP stopped at gap 0.02.",
        "Full year: the MIP stopped at its time limit.",
    ]
    out = {
        "verdict": "not converged",
        "rounds": rows[:1],
        "final": rows[0],
    }  # the verdict row is a round
    slr._label_uc(out, _inputs())
    assert out["verdict"] == (
        "not converged. The MIP stopped before proving optimality in 1 solve. The basis "
        "note names each."
    )


# ── U6: weighted committed hours and start-ups ─────────────────────────────


def test_committed_hours_and_starts_use_the_snapshot_weightings():
    """GK A U6: hours weigh by the `generators` weighting; start-ups are a count, each solved snapshot standing for
    its weighting over the base network's (2 h snapshots here), never the discounted objective weighting."""
    base = pypsa.Network()
    base.set_snapshots(pd.RangeIndex(6))
    base.snapshot_weightings["generators"] = 2.0  # 2 h snapshots on the full year
    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(3))  # a reduced year: snapshots 0, 1, 2 of the base
    n.snapshot_weightings["generators"] = [
        2.0,
        4.0,
        10.0,
    ]  # each stands for 1, 2 and 5 base snapshots
    n.snapshot_weightings["objective"] = [3.0, 6.0, 15.0]  # discounted: not a count
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", p_nom=1.0, committable=True)
    n.add("Generator", "plain", bus="b", p_nom=1.0)
    n.generators_t.status = pd.DataFrame({"g": [1.0, 0.0, 1.0]}, index=n.snapshots)
    n.generators_t.start_up = pd.DataFrame({"g": [1.0, 0.0, 1.0]}, index=n.snapshots)
    # Hand values: hours 1·2 + 0·4 + 1·10 = 12; starts 1·1 + 0·2 + 1·5 = 6 (the objective weighting would give 18,
    # the generators weighting 12).
    assert slr.committed_units(n, base) == [
        {"component": "Generator", "name": "g", "committed_h": 12.0, "starts": 6.0}
    ]
    # Without a base (the full year), each snapshot represents itself: starts 2.
    assert slr.committed_units(n)[0]["starts"] == 2.0


# ── U2: the plain relax is restored even when the solve raises ─────────────


def test_the_plain_relax_is_undone_when_the_solve_raises(monkeypatch):
    from services.solver import process_uc

    n = _uc_net()
    n.generators.loc["diesel", "committable"] = False
    n.add("Bus", "h2")
    n.add(
        "Link", "elec", bus0="mv", bus1="h2", p_nom=5.0, committable=True, p_min_pu=0.4
    )
    n.links["eh_process"] = n.links.index == "elec"
    monkeypatch.setattr(
        process_uc, "is_year_base", lambda _n: True
    )  # the plain mode: the unit is relaxed
    assert process_uc.planning_uc_mode(n, _config()) == "plain"
    seen = {}

    def boom(self, *a, **kw):
        seen["net"], seen["cmt"] = (
            self._n,
            bool(self._n.links.at["elec", "committable"]),
        )
        raise RuntimeError("solver crashed")

    monkeypatch.setattr(OptimizationAccessor, "__call__", boom)
    before = n.links[["committable", "p_min_pu"]].copy()
    res = slr.solve_once(
        n, _config(), _inputs(), {"cuts": {}, "frozen": {}}, reduce=False
    )
    assert res["status"] == "error" and "solver crashed" in res["condition"]
    assert seen["cmt"] is False  # relaxed while solving
    pd.testing.assert_frame_equal(
        seen["net"].links[["committable", "p_min_pu"]], before
    )
    pd.testing.assert_frame_equal(n.links[["committable", "p_min_pu"]], before)


# ── U1: one construction with run_simulation ───────────────────────────────


def _parity_corpus():
    from tests.test_process_uc_solve_path import _process_net

    def plain_net():
        n = _process_net()
        n.links["committable"] = False
        return n

    return {
        "no committables": (plain_net, {}),
        "binary": (_process_net, {"process_uc": "binary", "mip_gap": 0.03}),
        "linearised": (_process_net, {"process_uc": "linearised"}),
        "island uc": (_process_net, {"process_uc": "binary", "_island": True}),
        "plain": (_process_net, {"process_uc": "auto", "_year_base": True}),
    }


@pytest.mark.live_solve
@pytest.mark.parametrize("case", list(_parity_corpus()))
def test_run_simulation_and_the_loop_build_the_same_uc(
    case, calls, monkeypatch, reset_backend
):
    """The UC keywords (linearised flag, MIP knobs) and the committable flags at solve time are the same in
    `run_simulation`'s plan solve and the loop's inner solve, on each corpus network."""
    from services import solver_service as ss
    from services.solver import process_uc
    from tests.test_process_uc_solve_path import _run

    make, cfg_kw = _parity_corpus()[case]
    cfg_kw = dict(cfg_kw)
    if cfg_kw.pop("_island", False):

        @contextlib.contextmanager
        def island(_n, _cfg):
            yield {"linearized_unit_commitment": True}

        monkeypatch.setattr(ss, "_island_solve_uc", island)
    if cfg_kw.pop("_year_base", False):
        monkeypatch.setattr(process_uc, "is_year_base", lambda _n: True)
    mip_keys = ("mip_rel_gap", "time_limit")

    def picked(row):
        opts = row["kw"].get("solver_options") or {}
        return (
            bool(row["kw"].get("linearized_unit_commitment")),
            {k: opts.get(k) for k in mip_keys},
            row["gen_cmt"],
            row["link_cmt"],
        )

    _run(make(), **cfg_kw)
    sim = picked(calls[0])  # the plan solve (a binary check may follow)
    cfg = ss.SolverConfig(**cfg_kw)
    n, undo = make(), []
    try:
        with slr.inner_uc(
            n, cfg, None, undo, solver_name=cfg.solver_name, relaxed=False
        ) as (kw, _label):
            loop = picked(
                {
                    "kw": kw,
                    "gen_cmt": n.generators.get(
                        "committable", pd.Series(dtype=bool)
                    ).to_dict(),
                    "link_cmt": n.links.get(
                        "committable", pd.Series(dtype=bool)
                    ).to_dict(),
                }
            )
    finally:
        slr._restore(undo)
    assert loop == sim


# ── (e) SCUC: the project's contingency rows are in every inner solve ──────


def test_a_scuc_project_adds_its_rows_to_every_inner_solve(monkeypatch):
    from services.solver import scuc

    added = []
    real = scuc.add_rows

    def spy(*a, **k):
        out = real(*a, **k)
        added.append(out)
        return out

    monkeypatch.setattr(scuc, "add_rows", spy)
    out = run_sizing(_uc_net(), _config(scuc=True), _inputs(), max_rounds=2)
    solves = len(out["rounds"]) + bool(
        out["final"] and out["final"].get("basis") == "full_year"
    )
    assert len(added) == solves >= 1
    assert (
        "Every solve includes the generator-contingency rows (SCUC), as the project solve does."
        in out["basis_note"]
    )
    assert (
        "SCUC"
        not in run_sizing(_uc_net(), _config(), _inputs(), max_rounds=1)["basis_note"]
    )


def test_a_time_limit_without_an_incumbent_is_the_failed_verdicts_sentence():
    row = {
        "round": 1,
        "basis": "rounds",
        "kind": slr.KIND_MIP_NO_INCUMBENT,
        "info": {"uc": slr.UC_BINARY},
    }
    out = {
        "status": "failed",
        "verdict": "failed: round 1 solve did not reach an optimum (…)",
        "rounds": [row],
        "final": row,
    }
    slr._label_uc(out, _inputs(), _config(mip_time_limit_s=30))
    assert (
        out["verdict"]
        == "Failed: round 1 found no feasible solution before the 30 s MIP time limit."
    )


def test_a_uc_run_pins_its_verdict_and_basis_line():
    """UX (48) on #2691: one real loop's verdict and committed-unit basis line, word for word."""
    out = run_sizing(_uc_net(), _config(), _inputs())
    assert out["verdict"] == (
        "converged (campus checks not run: campus_flow, campus_reactive, grid_readiness, gfm_tuning)"
    )
    assert (
        "The 1 committable unit is committed as the project solve commits it, with its unit-commitment "
        "settings, MIP gap and time limit. On the reduced year, start-ups and minimum up and down times "
        "across representative-period joins are approximate."
    ) in out["basis_note"]


def test_a_failed_full_year_after_relaxed_rounds_reports_no_round_units(monkeypatch):
    """GK A on #2691: the committed units are the verdict row's own; a full-year solve that fails after relaxed
    rounds carries none, and its verdict gets no relaxed sentence."""
    monkeypatch.setattr(
        slr,
        "forward_checks",
        lambda r, s, inp: [{"name": "pst", "ok": True, "lever": "cut"}],
    )

    def solve(base, config, inp, state, *, reduce, **kw):
        if reduce:
            return {
                "status": "ok",
                "condition": "optimal",
                "cost_eur": 1.0,
                "sizes": {"trafo": 1.0},
                "info": {"uc": slr.UC_RELAXED, "committed": [{"name": "diesel"}]},
                "network": object(),
            }
        return {
            "status": "warning",
            "condition": "no feasible solution before the 30 s MIP time limit",
            "info": {"uc": slr.UC_BINARY},
            "kind": slr.KIND_MIP_NO_INCUMBENT,
        }

    out = run_sizing(
        _uc_net(),
        _config(mip_time_limit_s=30),
        _inputs(reduce=True, uc_inner="relaxed"),
        solve=solve,
    )
    assert out["status"] == "failed"
    assert (
        out["verdict"]
        == "Failed: the full-year solve found no feasible solution before the 30 s MIP time limit."
    )
    assert out["committed"] is None and out["committed_basis"] is None


def test_a_real_mip_with_no_incumbent_fails_its_round_end_to_end():
    """GK A on #2691: solve_once → run_sizing with a time limit HiGHS cannot find an incumbent in."""
    out = run_sizing(_uc_net(), _config(mip_time_limit_s=1e-6), _inputs())
    assert out["status"] == "failed"
    assert out["final"]["kind"] == slr.KIND_MIP_NO_INCUMBENT
    assert (
        out["verdict"]
        == "Failed: round 1 found no feasible solution before the 1e-06 s MIP time limit."
    )
    assert out["sheet"] is None


@pytest.mark.parametrize("ring", [True, False])
def test_in_a_ring_a_round_asks_for_real_starts_and_falls_back_only_as_a_whole(
    monkeypatch, ring
):
    """As `run_simulation` (GK A on #3416, ask 1): the search compares its solves by cost, and the relaxed plan of a
    size that has none with real starts looks cheaper. So each solve asks for real starts only, and the search runs
    once more without them when it found none."""
    n = _uc_net()
    n.generators.loc["diesel", "committable"] = False
    n.add("Bus", "h2")
    n.add(
        "Link", "elec", bus0="mv", bus1="h2", p_nom=5.0, committable=True, p_min_pu=0.4
    )
    n.links["eh_process"] = n.links.index == "elec"
    asked, real = [], slr._solve_real_starts

    def no_real_starts(n, cfg, options, kw, solver, info, planned, relaxed_why=None):
        if relaxed_why is not None:
            return real(
                n, cfg, options, kw, solver, info, planned, relaxed_why=relaxed_why
            )
        asked.append(cfg.process_uc)
        info["plan"] = {"method": "real_starts", "why": "infeasible", "gap": None}
        return "warning", "infeasible"

    monkeypatch.setattr(slr, "_solve_real_starts", no_real_starts)
    from services import solver_service as ss
    from services.solver import process_uc

    rounds, plan_uc = [], ss.plan_uc
    monkeypatch.setattr(
        ss, "plan_uc", lambda *a, **k: rounds.append(1) or plan_uc(*a, **k)
    )
    first, found = iter([ring]), slr.built_rings.candidates
    # Only the loop's own question whether lines are sized in a ring: the search itself then solves once.
    monkeypatch.setattr(
        slr.built_rings,
        "candidates",
        lambda *a, **k: ["a line"] if next(first, False) else found(*a, **k),
    )
    with process_uc.one_study(5):
        res = slr.solve_once(
            n, _config(), _inputs(), {"cuts": {}, "frozen": {}}, reduce=False
        )
        # Ask 4: both searches together are one of the study's solves.
        assert len(rounds) == 1 and process_uc._STUDY.get().solves_left == 4
    if not ring:  # a single solve falls back by itself, inside `real_starts.solve_plan`
        assert asked == ["auto"] and res["status"] != "ok"
        return
    assert asked == ["real_only"]
    assert res["status"] == "ok", (res.get("condition"), sorted(res))
    assert res["info"]["plan"] == {
        "method": "relaxed",
        "why": "infeasible",
        "gap": None,
    }, res["info"]
