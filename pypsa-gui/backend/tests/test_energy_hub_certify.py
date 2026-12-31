"""
WP1 — ``mc_certify`` wired into the EH study (plan on ENS, certify on MC LOLE).

Plan: docs/superpowers/plans/2026-09-26-eh-wire-skipped-stages.md WP1
Spec: docs/superpowers/specs/2026-09-14-eh-reference-design.md decisions 1–2

The MC runs on the FIXED plan the report describes (snapshot frozen at the
end of ``ens_solve``), fills ``mc_lole_h`` and a ``certification`` section
whose verdict fails on LOLE even when ENS is met. It solves nothing, so it
charges nothing to the LP budget.
"""
from __future__ import annotations

import math
import queue
import threading
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from models.energy_hub import (
    DEFAULT_EH_MC_DRAWS,
    MAX_EH_MC_DRAWS,
    REPORT_SECTIONS,
    AvailabilityTarget,
    default_off_grid_pack,
    default_strong_grid_pack,
    default_weak_flexible_pack,
)
from services.adequacy import eh_study as S
from services.solver_service import SolverConfig
from tests.eh_stage_fixtures import (
    VOLL,
    certifiable_weak_network,
    islanded_certify_network,
    no_occurrence_network,
)


def _run(n, pack, *, stages, cfg=None, budget=30, store=None):
    from services.pypsa_service import PyPSAService

    PyPSAService.set_network(n)
    return S.run_eh_study(
        n, pack, cfg or SolverConfig(voll=VOLL),
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        stages=stages,
        budget_solves=budget,
        store=store,
    )


def test_certification_is_a_report_section_after_target():
    assert "certification" in REPORT_SECTIONS
    assert REPORT_SECTIONS.index("certification") == REPORT_SECTIONS.index("target") + 1


def test_pack_mc_draw_budget_matches_engine_cap():
    from services.adequacy.mc import MAX_DRAWS

    assert MAX_EH_MC_DRAWS == MAX_DRAWS
    assert 1 <= DEFAULT_EH_MC_DRAWS <= MAX_DRAWS
    assert default_weak_flexible_pack().mc_draws == DEFAULT_EH_MC_DRAWS


def test_mc_certify_is_implemented_in_the_driver():
    # Merge 2026-09-28: the stage body is the P11 one in the driver's stage
    # table; eh_stages supplies the fixed-plan fleet it samples.
    from services.adequacy import eh_stages

    assert callable(S._STAGE_HANDLERS["mc_certify"])
    assert callable(eh_stages.freeze_fixed_plan)
    assert callable(S.study_verdict)


def _drawn(verdict, **goal):
    """What ``enough_draws.draw_plan`` gives for a plan over two years, goal 6 h."""
    goal = {"verdict": verdict, "confident": verdict == "pass", "range_h": [4.0, 9.0],
            "settle_draws": None, "limit_draws": 256_000, **goal}
    return {"lole_hours": 5.0, "n_samples": 256_000, "goal": goal}


# E4-32 (GK A2 (14)): drawing goes on until the plan is decided, so the study
# has no rule of its own on the interval any more, nor one on a resolution floor.
@pytest.mark.parametrize("verdict,expected", [
    ("pass", ("pass", None)),
    ("miss", ("fail", "LOLE fails the target although the ENS target is met (spec decision 2)")),
])
def test_the_studys_verdict_is_the_drawing_rules(verdict, expected):
    assert S.study_verdict(_drawn(verdict), 6.0, years=2.0, ens_met=True) == expected
    assert S.study_verdict(_drawn(verdict), 6.0, years=2.0, ens_met=False) == (expected[0], None)


HEAD = ("Reliability goal not decided: after 256,000 simulated draws, the most there are, it is not clear whether the goal is met. The estimate is 2.5 h/yr "
        "without supply, almost surely between 2 and 4.5 h/yr, and the goal is 3 h/yr. ")


@pytest.mark.parametrize("goal,note", [
    ({"settle_draws": 400_000},
     HEAD + "More draws than the app can make would be needed. Plan a little more supply, or allow more shortfall."),
    ({}, HEAD + "The estimate lies on the goal itself, so more draws would not decide it. Plan a little more "
     "supply, or allow more shortfall."),
    ({"held_by": ["a", "b"]}, HEAD + "Outages of “a” and “b” are too rare to draw often enough. Check their "
     "outage data, or plan supply for such an outage."),
    ({"held_by": [], "held_by_also": ["start"]}, HEAD + "How full the storage is at the start of the modelled "
     "time can still change the result: model a longer time, or plan a little more supply."),
    ({"held_by": [], "held_by_also": ["joint"]}, HEAD + "Units that rarely fail at the same time may cost more "
     "than the draws show. Check their outage data, or plan supply for such an outage."),
    ({"settle_draws": 400_000, "stopped": True},
     HEAD.replace("after 256,000 simulated draws, the most there are, it is not clear whether the goal is met", "stopped after 256,000 simulated "
     "draws") + "Run the study again to the end."),
])
def test_an_undecided_study_says_why_and_what_to_do(goal, note):
    assert S.study_verdict(_drawn("not_confident", **goal), 6.0, years=2.0) == ("inconclusive", note)


def test_a_goal_held_by_an_outage_without_a_line_gives_its_reason():
    """The period judged may have none of the lines that the goal names: the goal's own words stand then."""
    st = SimpleNamespace(ens_met=True)
    frozen = SimpleNamespace(critical_pockets=[], scope={})
    res = _drawn("not_confident", held_by=["a"]) | {"lole_ci": [4.0, 9.0]}
    for lines in ({}, {"rare_outages": []}):
        out = S._judged_block(st, res | lines, 6.0, 2.0, np.ones(4), frozen, [])  # fmt: skip
        assert (out["verdict"], out["rare_held"]) == ("inconclusive", None)
        assert "Outages of “a” are too rare to draw often enough." in out["note"]


@pytest.mark.parametrize("said,tail", [
    ({"precise": True}, ""),
    ({"precise": False}, "; the figure is less precise than asked, since 1,000 simulated draws are the most there are"),
    ({"precise": False, "stopped": True}, "; stopped after 1,000 simulated draws"),
])
def test_without_a_goal_there_is_no_verdict(said, tail):
    assert S.study_verdict({"n_samples": 1000, **said}, None, years=1.0) == (
        None, "No reliability goal is set: the expected hours without supply are reported, and there is nothing to check them against" + tail)


@pytest.mark.live_solve
def test_off_grid_pack_certification_fails_on_lole_even_when_ens_met():
    """Spec decision 2: LOLE failure fails certification even if ENS is met."""
    n = islanded_certify_network()
    # Loose ENS cap (met by the LP) + a 3 h/yr LOLE target the MC cannot meet:
    # losing either unit sheds, so LOLE is hundreds of hours.
    pack = default_off_grid_pack().model_copy(update={
        "availability": AvailabilityTarget(
            ens_cap_permyriad=2000.0, target_lole_h=3.0,
            certification_metric="mc_lole"),
        "levers": default_off_grid_pack().levers.model_copy(
            update={"storage_duration": False}),
        "mc_draws": 100,
    })
    report = _run(n, pack, stages=("apply_pack", "ens_solve", "mc_certify", "assemble"))
    assert report.completeness["target"] == "ok"
    assert report.completeness["certification"] == "ok"
    assert report.mc_lole_h is not None and math.isfinite(report.mc_lole_h)
    assert report.mc_lole_h > 3.0
    sec = report.sections["certification"]
    assert sec.payload["verdict"] == "fail"          # P11 vocabulary
    assert "decision 2" in (sec.note or "")
    assert report.certified is False
    assert sec.payload["metric"] == "mc_lole"
    assert sec.payload["target_lole_h"] == 3.0
    assert sec.payload["mc_lole_h"] == report.mc_lole_h
    assert sec.payload["ens_met"] is True
    assert sec.payload["n_samples"] >= 1
    assert sec.payload["warning"]  # MC_WARNING_V1 travels with the number
    rec = next(s for s in report.pipeline.stages if s.stage == "mc_certify")
    assert rec.status == "run"
    assert rec.solves_charged == 0  # the MC solves nothing
    assert report.pipeline.solves_consumed == 1  # ens_solve only


def test_the_certification_names_steps_that_are_not_one_hour():
    """E4-03: an hourly study says nothing, a 3 h one says how it counts."""
    pack = default_off_grid_pack().model_copy(update={
        "availability": AvailabilityTarget(
            ens_cap_permyriad=2000.0, target_lole_h=3.0,
            certification_metric="mc_lole"),
        "levers": default_off_grid_pack().levers.model_copy(
            update={"storage_duration": False}),
        "mc_draws": 20,
    })
    for hours in (1, 3):
        n = islanded_certify_network()
        t = n.snapshots
        # The weights keep the year the few steps stand for; "stores" is the step.
        n.snapshots = pd.date_range(t[0], periods=len(t), freq=f"{hours}h")
        n.snapshot_weightings["stores"] = float(hours)
        report = _run(n, pack, stages=("apply_pack", "ens_solve", "mc_certify", "assemble"))
        clock = report.sections["certification"].payload.get("clock")
        assert (clock or {}).get("step_hours") == (None if hours == 1 else [3.0])


def test_the_certification_records_a_supply_that_reaches_no_load():
    """E4-38: the study's assumptions on the screen take these lines from here."""
    pack = default_off_grid_pack().model_copy(update={
        "availability": AvailabilityTarget(
            ens_cap_permyriad=2000.0, target_lole_h=3.0,
            certification_metric="mc_lole"),
        "levers": default_off_grid_pack().levers.model_copy(
            update={"storage_duration": False}),
        "mc_draws": 20,
    })
    for alone in (False, True):
        n = islanded_certify_network()
        if alone:
            n.add("Bus", "far", carrier="AC")
            n.add("Link", "shut", bus0="far", bus1=n.loads.bus.iloc[0], p_nom=5.0, p_max_pu=0.0, carrier="AC")
            n.add("Generator", "far wind", bus="far", carrier="wind", p_nom=5.0, outage_rate_value=0.01,
                  outage_rate_basis="FOR", mttr_hours=24.0)
        report = _run(n, pack, stages=("apply_pack", "ens_solve", "mc_certify", "assemble"))
        lines = report.sections["certification"].payload.get("supply_reach")
        assert (lines is not None) == alone
    ((kind, said),) = lines
    assert kind == "left_out" and "“far wind”" in said


@pytest.mark.live_solve
def test_weak_flexible_default_pipeline_certifies_with_loose_target():
    n = certifiable_weak_network()
    pack = default_weak_flexible_pack().model_copy(update={
        "availability": AvailabilityTarget(
            ens_cap_permyriad=10.0, target_lole_h=8760.0,
            certification_metric="mc_lole"),
        "mc_draws": 50,
    })
    store: dict = {}
    report = _run(n, pack, stages=None, store=store)
    assert report.completeness["certification"] == "ok"
    assert report.sections["certification"].payload["verdict"] == "pass"
    assert report.certified is True
    assert report.mc_lole_h is not None and report.mc_lole_h <= 8760.0
    assert store["eh_reference_design_report"]["mc_lole_h"] == report.mc_lole_h
    mc = next(s for s in report.pipeline.stages if s.stage == "mc_certify")
    assert mc.status == "run"


@pytest.mark.live_solve
def test_certification_not_established_when_fleet_has_no_occurrence_data():
    n = no_occurrence_network()
    pack = default_strong_grid_pack().model_copy(update={
        "availability": AvailabilityTarget(
            ens_cap_permyriad=1000.0, target_lole_h=3.0,
            certification_metric="mc_lole"),
        "mc_certify_required": True,
    })
    report = _run(n, pack, stages=("apply_pack", "ens_solve", "mc_certify", "assemble"),
                  cfg=SolverConfig(voll=150.0, ens_cap_permyriad=1000.0))
    assert report.completeness["target"] == "ok"
    assert report.completeness["certification"] == "not_established"
    assert report.mc_lole_h is None
    note = report.sections["certification"].note or ""
    assert "occurrence" in note
    rec = next(s for s in report.pipeline.stages if s.stage == "mc_certify")
    assert rec.status == "skipped"
    assert rec.note and "occurrence" in rec.note


@pytest.mark.live_solve
def test_certification_skipped_when_not_requested_and_not_required():
    n = no_occurrence_network()
    pack = default_strong_grid_pack().model_copy(update={
        "availability": AvailabilityTarget(ens_cap_permyriad=1000.0),
    })
    report = _run(n, pack, stages=("apply_pack", "ens_solve", "assemble"),
                  cfg=SolverConfig(voll=150.0, ens_cap_permyriad=1000.0))
    assert report.completeness["certification"] == "skipped"
    assert report.mc_lole_h is None


@pytest.mark.live_solve
def test_certification_not_established_when_required_but_not_requested():
    n = no_occurrence_network()
    pack = default_strong_grid_pack().model_copy(update={
        "availability": AvailabilityTarget(
            ens_cap_permyriad=1000.0, target_lole_h=3.0,
            certification_metric="mc_lole"),
        "mc_certify_required": True,
    })
    report = _run(n, pack, stages=("apply_pack", "ens_solve", "assemble"),
                  cfg=SolverConfig(voll=150.0, ens_cap_permyriad=1000.0))
    assert report.completeness["certification"] == "not_established"
    assert "requires" in (report.sections["certification"].note or "")


def test_no_stage_is_recorded_as_unimplemented_anymore():
    """The P1.5 'not implemented in sync driver' note must be gone for good."""
    import inspect

    src = inspect.getsource(S)
    assert "not implemented in P1.5" not in src
    assert "not implemented in sync driver" not in src


# ── the study start's runs check, on a network without a solve ─────────────


def _weighted_network(hours: int = 168, weight: float = 1.0):
    import pypsa
    n = pypsa.Network()
    n.set_snapshots(range(hours))
    n.snapshot_weightings.loc[:, :] = weight
    n.add("Bus", "hub")
    n.add("Generator", "g", bus="hub", p_nom=10.0)
    return n


def _goal_pack(target, draws=500):
    from models.energy_hub import AvailabilityTarget, default_off_grid_pack
    return default_off_grid_pack().model_copy(update={
        "mc_draws": draws,
        "availability": AvailabilityTarget(
            ens_cap_permyriad=5000.0, target_lole_h=target,
            certification_metric="mc_lole" if target is not None else "none")})


# Owner decision on #1927: the start refuses only a goal that no number of draws
# up to the limit resolves: 256,000 since the study draws on by itself (E4-32).
CAP_REFUSAL = ("Reliability goal: the 0.0001 h/yr goal cannot be decided. "
               "A check that finds no shortfall cannot show it is met. With "
               "256,000 draws, the most there are, one full time step without "
               "supply still counts as 0.000204 h/yr. Allow more shortfall in the goal.")


def test_runs_check_refuses_only_past_the_limit():
    # 168 h of weight 1 on a 168/8760 yr horizon: 1 h in 256,000 draws is
    # 8760/168/256000 = 0.000204 h/yr. The requested first look never matters.
    n = _weighted_network()
    for draws in (1, 17, 2000, None):
        assert S.draws_short_of_target(n, _goal_pack(0.01), draws) is None
        assert S.draws_short_of_target(n, _goal_pack(0.0001), draws) == CAP_REFUSAL
    assert S.draws_short_of_target(n, _goal_pack(0.0001, draws=1), None) == CAP_REFUSAL


def test_runs_check_at_the_exact_limit_passes():
    # Weight 2 h over 168 snapshots: horizon 336/8760 yr; a goal making
    # target_h exactly 2/256,000 h resolves at the limit, so it runs.
    n = _weighted_network(weight=2.0)
    goal = 2 / 256_000 / (336 / 8760)
    assert S.draws_short_of_target(n, _goal_pack(goal * 1.0000001), 1) is None
    assert S.draws_short_of_target(n, _goal_pack(goal * 0.999), 1) is not None


@pytest.mark.parametrize("target", [None, 0.0])
def test_runs_check_has_nothing_to_refuse_without_a_positive_goal(target):
    assert S.draws_short_of_target(_weighted_network(), _goal_pack(target), 1) is None


def test_runs_check_has_nothing_to_refuse_without_weights():
    n = _weighted_network(weight=0.0)
    assert S.draws_short_of_target(n, _goal_pack(3.0), 1) is None


def test_runs_check_ignores_zero_weight_snapshots():
    # A snapshot of weight 0 is never sampled into the floor (mc: w > 0).
    n = _weighted_network()
    n.snapshot_weightings.loc[n.snapshots[0], :] = 0.0
    # A zero w_min would never refuse; the 1 h weight still does.
    assert "Allow more shortfall" in S.draws_short_of_target(n, _goal_pack(0.0001), 1)
    assert S.draws_short_of_target(n, _goal_pack(3.0), 1) is None


#: DC chain 72: each stored RAM input a view does not model, as
#: (file attr, body key, item, note key, note for one item).
_NOT_MODELLED = [
    pytest.param(
        "CC_FILE", "groups",
        {"name": "gas", "kind": "gas_supply", "members": ["a", "b"], "beta": 0.1},
        "common_cause_note", "1 common-cause group stored, not modelled here",
        id="groups",
    ),
    pytest.param(
        "MW_FILE", "windows", {"component": "a", "start_h": 0, "end_h": 24},
        "maintenance_note", "1 maintenance window stored, not modelled here",
        id="windows",
    ),
    # A saved `[]` adds nothing (GK A (56) G7, GK B (100) 2).
    pytest.param("MW_FILE", "windows", None, "maintenance_note", None, id="no-windows"),
]


@pytest.mark.parametrize(("file", "key", "item", "field", "note"), _NOT_MODELLED)
def test_stored_ram_inputs_are_named_by_the_certification(
    tmp_path, file, key, item, field, note
):
    """DC chain 72 PR 1b (groups) and 2b (windows): the hub MC models neither,
    so a project that stores either gets its note in the certification
    payload and in the report's notes; none stored, no note."""
    import json

    from services.adequacy import ram_inputs
    from services.pypsa_service import PyPSAService

    n = certifiable_weak_network()
    pack = default_weak_flexible_pack().model_copy(update={
        "availability": AvailabilityTarget(
            ens_cap_permyriad=10.0, target_lole_h=8760.0,
            certification_metric="mc_lole"),
        "mc_draws": 50,
    })
    def run():
        PyPSAService.set_network(n)
        ctx = PyPSAService.get_active_context()
        ctx.storage_dir = str(tmp_path)
        try:
            return S.run_eh_study(
                n, pack, SolverConfig(voll=VOLL), lock=PyPSAService.get_lock(),
                stop_event=threading.Event(), log_queue=queue.SimpleQueue(),
                stages=None, budget_solves=30, source_ctx=ctx,
            )
        finally:
            ctx.storage_dir = None

    report = run()
    plain = report.sections["certification"].payload
    assert field not in plain
    assert note not in report.notes
    (tmp_path / getattr(ram_inputs, file)).write_text(
        json.dumps(
            {"schema": ram_inputs.SCHEMA, "version": 1, key: [item] if item else []}
        )
    )
    report = run()
    assert report.completeness["certification"] == "ok"
    noted = report.sections["certification"].payload
    if note is None:
        assert noted == plain
        return
    assert noted[field] == note
    # The note is the only key the input adds (GK A (55) C2), and the
    # verdict it discloses is unchanged (GK A (56) G6).
    assert {k: v for k, v in noted.items() if k != field} == plain
    assert note in report.notes


def test_a_rare_outage_holds_a_plan_whose_other_result_misses():
    """One result is held back by an outage too rare to draw, the other misses: the range is open at the top."""
    from types import SimpleNamespace

    from services.adequacy.eh_study import _judged_block

    line = {
        "name": "grid",
        "upper_h": 2.0,
        "upper_h_per_year": 2.0,
        "draws_needed": 400000,
        "expected_draws": 9.0,
    }
    goal = {"verdict": "not_confident", "held_by": ["grid"], "limit_draws": 256000, "stopped": True,
            "range_h": [1.0, None], "settle_draws": None, "settle_reason": "x"}  # fmt: skip
    res = {
        "n_samples": 4000,
        "lole_hours": 1.5,
        "lole_ci": [1.0, None],
        "goal": goal,
        "rare_outages": [line],
    }
    out = _judged_block(
        SimpleNamespace(ens_met=None), res, 3.0, 1.0, [1.0], SimpleNamespace(critical_pockets=[], scope={}), [])  # fmt: skip
    assert out["verdict"] == "inconclusive" and out["rare_held"]["names"] == ["grid"]
    assert out["note"].startswith(
        "Stopped after 4,000 simulated draws. An outage of “grid” is so rare"
    )
