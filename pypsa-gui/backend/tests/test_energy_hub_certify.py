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
    assert callable(S.certification_verdict)


# Merge 2026-09-28: the verdict is the P11 rule on the LOLE 95% CI (spec §4
# amendment, Q1) — pass / fail / inconclusive, none without a target — not a
# point comparison. Same decision-2 cases, on the CI.
@pytest.mark.parametrize(
    "ci,target,floor,expected",
    [
        ((0.5, 1.5), 3.0, None, "pass"),
        ((2.0, 3.0), 3.0, None, "pass"),            # upper bound AT target
        ((3.2, 3.9), 3.0, None, "fail"),
        ((2.5, 3.5), 3.0, None, "inconclusive"),    # CI straddles
        ((0.0, 0.1), 3.0, 5.0, "inconclusive"),     # below the resolution floor
        ((0.5, 1.5), None, None, None),             # no target
    ],
)
def test_certification_verdict_rule(ci, target, floor, expected):
    verdict, _note = S.certification_verdict(
        lole_ci=ci, target_h=target, resolution_floor_h=floor)
    assert verdict == expected


def test_no_mc_lole_gives_no_verdict():
    """Master's (None, 3.0) → not_established case, restored (merge review
    N3): without an MC LOLE there is no verdict; the section itself is
    not_established (see the no-occurrence test below)."""
    for ci in (None, (None, None), (float("nan"), 1.0)):
        verdict, note = S.certification_verdict(lole_ci=ci, target_h=3.0)
        assert verdict is None
        assert "not established" in note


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
    assert "required" in (report.sections["certification"].note or "")


def test_no_stage_is_recorded_as_unimplemented_anymore():
    """The P1.5 'not implemented in sync driver' note must be gone for good."""
    import inspect

    src = inspect.getsource(S)
    assert "not implemented in P1.5" not in src
    assert "not implemented in sync driver" not in src


# template-e2e 21: a goal below the resolution floor names the floor and the
# fewest draws that resolve it. The first MC batch is min(draws, MAX_DRAWS),
# so draws >= ceil(w_min / target_h) puts the floor (w_min / n) at or under
# the target.
@pytest.mark.parametrize(
    "floor,n,target,expected",
    [
        (52.1, 1, 3.0, 18),          # 52.1 / 3 = 17.37 → 18
        (52.1, 2, 3.0, 35),          # w_min = floor·n = 104.2 h → 34.7 → 35
        (6.0, 1, 3.0, 2),            # exact boundary: 6 / 3 = 2 draws
        (1.0, 500, 3.0, 167),        # w_min 500 h → 166.7 → 167
        (52.1, 1, 0.0, None),        # no draw count resolves a zero goal
        (None, 1, 3.0, None),        # no floor → nothing to state
        (52.1, None, 3.0, None),
    ],
)
def test_min_draws_to_resolve(floor, n, target, expected):
    assert S.min_draws_to_resolve(floor, n, target) == expected


def test_min_draws_resolves_the_target_exactly_at_the_boundary():
    """At `min_draws` the floor is at or under the target, one fewer is not."""
    for w_min, target in ((52.1, 3.0), (6.0, 3.0), (0.25, 0.1), (168.0, 8.4)):
        m = S.min_draws_to_resolve(w_min, 1, target)
        assert w_min / m <= target
        assert m == 1 or w_min / (m - 1) > target


def test_below_floor_note_names_the_floor_and_the_runs_needed():
    verdict, note = S.certification_verdict(
        lole_ci=(0.0, 0.0), target_h=6.0, resolution_floor_h=104.2,
        n_samples=1, horizon_years=2.0)
    assert verdict == "inconclusive"
    # Per year: goal 3 h/yr, floor 52.1 h/yr at 1 draw; 104.2 / 6 → 18 draws.
    assert note == ("target 3 h/yr is below the MC resolution floor 52.1 h/yr "
                    "at 1 draw: at least 18 draws resolve it")


def test_below_floor_note_past_the_draws_cap_names_no_count():
    # template-e2e 42 (GK A nit on #1927): 168 / 0.01 → 16800 draws, past
    # the MC's 2000-draw cap, so the note names the cap, not the count.
    verdict, note = S.certification_verdict(
        lole_ci=(0.0, 0.0), target_h=0.01, resolution_floor_h=168.0,
        n_samples=1)
    assert verdict == "inconclusive"
    assert note == ("target 0.01 h/yr is below the MC resolution floor "
                    "168 h/yr at 1 draw: even 2000 draws (the most allowed) "
                    "could not resolve it")
    assert "16800" not in note
    from services.adequacy.mc import MAX_DRAWS  # the figure is the MC's cap

    assert f"even {MAX_DRAWS} draws (the most allowed)" in note


@pytest.mark.parametrize("floor,need,expected_tail", [
    (2000.0, 2000, "at least 2000 draws resolve it"),
    (2001.0, 2001, "even 2000 draws (the most allowed) could not resolve it"),
])
def test_below_floor_note_at_the_draws_cap_boundary(floor, need, expected_tail):
    # 2000 draws resolve a 1 h/yr goal on a 2000 h floor; 2001 needs one more.
    # The figure is the MC's own cap, so a cap change moves the note.
    from services.adequacy.mc import MAX_DRAWS

    assert MAX_DRAWS == 2000
    assert S.min_draws_to_resolve(floor, 1, 1.0) == need
    _v, note = S.certification_verdict(
        lole_ci=(0.0, 0.0), target_h=1.0, resolution_floor_h=floor,
        n_samples=1)
    assert note.endswith(f"at 1 draw: {expected_tail}")


def test_below_floor_note_for_a_zero_goal_says_no_draw_count_resolves_it():
    _v, note = S.certification_verdict(
        lole_ci=(0.0, 0.0), target_h=0.0, resolution_floor_h=52.1, n_samples=1)
    assert note == ("target 0 h/yr is below the MC resolution floor 52.1 h/yr "
                    "at 1 draw: no draw count resolves a zero target")


@pytest.mark.parametrize("floor,n,target", [
    (52.1, 1, None), (float("inf"), 1, 3.0), (52.1, 1, float("nan")),
    (52.1, 1, -1.0)])
def test_min_draws_has_no_answer_without_a_finite_positive_target(floor, n, target):
    assert S.min_draws_to_resolve(floor, n, target) is None


def test_min_draws_compares_as_the_floor_does_not_by_rounded_ratio():
    # 2.1 / 0.15 is 14.000000000000002 in floats, but 2.1 / 14 == 0.15: the
    # MC's floor at 14 draws is exactly the target, so 14 resolve it.
    assert 2.1 / 0.15 > 14 and 2.1 / 14 == 0.15
    assert S.min_draws_to_resolve(2.1, 1, 0.15) == 14


def test_one_draw_suffices_when_the_weight_is_under_the_target():
    assert S.min_draws_to_resolve(0.5, 1, 3.0) == 1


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


# Owner decision on #1927: the start refuses only a goal that no draw count up
# to the 2000-draw cap resolves; fewer requested draws still run (the verdict
# names the floor and the fewest draws afterwards).
CAP_REFUSAL = ("Simulation runs per check: the 0.01 h/yr goal cannot be decided. "
               "A check that finds no shortfall cannot show it is met. With "
               "2000 runs (the most allowed), one full time step without "
               "supply still counts as 0.0261 h/yr. Allow more shortfall in the goal.")


def test_runs_check_refuses_only_past_the_draw_cap():
    # 168 h of weight 1: one draw resolves 1 h on a 168/8760 yr horizon, so
    # 2000 draws resolve 0.0261 h/yr. 3 h/yr needs 18 draws: never refused.
    n = _weighted_network()
    for draws in (1, 17, 2000, None):
        assert S.draws_short_of_target(n, _goal_pack(3.0), draws) is None
        assert S.draws_short_of_target(n, _goal_pack(0.01), draws) == CAP_REFUSAL
    assert S.draws_short_of_target(n, _goal_pack(0.01, draws=1), None) == CAP_REFUSAL


def test_runs_check_at_the_exact_cap_boundary_passes():
    # Weight 2 h over 168 snapshots: horizon 336/8760 yr; a goal making
    # target_h exactly 2/2000 = 0.001 h resolves at the cap, so it runs.
    n = _weighted_network(weight=2.0)
    goal = 0.001 / (336 / 8760)
    assert S.draws_short_of_target(n, _goal_pack(goal), 1) is None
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
    assert "Allow more shortfall" in S.draws_short_of_target(n, _goal_pack(0.01), 1)
    assert S.draws_short_of_target(n, _goal_pack(3.0), 1) is None


def test_below_floor_note_counts_one_draw_and_many_draws():
    """UX 3 on #1927: '1 draw', '18 draws' (the Expert panel shows this note)."""
    _v, one = S.certification_verdict(lole_ci=(0.0, 0.0), target_h=3.0,
                                      resolution_floor_h=52.1, n_samples=1)
    _v, many = S.certification_verdict(lole_ci=(0.0, 0.0), target_h=3.0,
                                       resolution_floor_h=52.1 / 18 * 1.5,
                                       n_samples=18)
    assert "at 1 draw:" in one and "at 1 draws" not in one
    assert "at 18 draws:" in many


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
