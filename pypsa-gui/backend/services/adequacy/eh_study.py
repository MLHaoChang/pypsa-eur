"""
Energy Hub study orchestrator (Phase 1.5; stage table since P11).

Runs archetype pack → ENS solve → the requested stages in spec decision-18
order → assemble. Optional stages may be skipped; required-but-missing stages
surface as ``not_established`` / pipeline notes.

Report emission: ``assemble_reference_design_report`` only (spec decision 16).

Merge of master (2026-09-28; decisions in
docs/superpowers/qa/2026-09-28-merge-master-decisions.md): the stage bodies
stay here (P11/P12 contract); master's PR #53/#55 capabilities come in
through ``eh_stages`` — the sampled import Link (hourly cap), the zonal grid
areas with grid storage and common-mode events for ``mc_certify``, the
class-A COPT screening block of ``fmea_top``, and the pack's
``frontier_ladder`` / ``fmea_top_n`` / ``mc_*`` fields; LCOH comes from
``compute_tea(network=…)``.
"""
from __future__ import annotations

import contextlib
import copy
import dataclasses
import functools
import hashlib
import json
import logging
import math
import queue
import threading
from typing import Any, Iterable

import numpy as np

from models.energy_hub import (
    DEFAULT_EH_BUDGET_SOLVES,
    DEFAULT_EH_FMEA_TOP_N,
    DEFAULT_EH_FRONTIER_LADDER,
    DEFAULT_EH_MC_DRAWS,
    EH_OPT_IN_STAGES,
    EH_PIPELINE_STAGES,
    MAX_EH_BUDGET_SOLVES,
    ArchetypePack,
    PipelineStageRecord,
    ReferenceDesignReport,
    stage_has_row,
)
from services.adequacy import archetypes as arch
from services.adequacy import eh_report as report_mod
from services.adequacy import eh_stages as stages_mod
# Spec decision 14 / P2 — the note is owned by ``eh_stages`` and re-exported
# here for the tests and callers that import it from the driver.
from services.adequacy.eh_stages import FMEA_TOP_LINK_PRIMARY_NOTE
from services.solver import process_uc
from services.solver.real_starts import MORE_TIME

logger = logging.getLogger("pypsa_gui.eh_study")

DEFAULT_STAGES = EH_PIPELINE_STAGES

# Re-export for tests / callers.
__all__ = [
    "DEFAULT_STAGES",
    "DEFAULT_EH_BUDGET_SOLVES",
    "MAX_EH_BUDGET_SOLVES",
    "FMEA_TOP_LINK_PRIMARY_NOTE",
    "REQUIRED_STAGES",
    "SIBLING_STORE_KEYS",
    "ZERO_SOLVE_STAGES",
    "study_verdict",
    "certification_wanted",
    "default_stages_for",
    "frontier_targets",
    "run_eh_study",
    "StageSelectionError",
    "readiness_refusal_classes",
    "validate_stages",
]

# Spec decision 18: stages *after* ens_solve may be skipped — these two may not.
# A report labelled with an archetype whose pack was never applied, or with no
# ENS solve behind it, is not that archetype's reference design.
REQUIRED_STAGES: tuple[str, ...] = ("apply_pack", "ens_solve")

# Per-stage sibling tables served by GET /results/eh_* next to the report.
# Cleared when a new study starts so a table from a previous archetype/run is
# never shown beside a newer report.
SIBLING_STORE_KEYS: tuple[str, ...] = (
    "eh_redundancy_comparison",
    "eh_lever_comparison",
    "eh_dtc_stress",
    "eh_dtc_planning",
    "eh_front",
)

# Pipeline stage → report section it fills (for unreached-stage notes).
_STAGE_SECTION = {
    "redundancy": "redundancy",
    "levers": "levers",
    "dtc_stress": "dtc",
    "dtc_planning": "dtc",
    "mc_certify": "certification",
    "frontier": "frontier",
    "fmea_top": "fmea_top",
}

# fmea_top: how many ranked modes the report carries by default (the pack's
# ``fmea_top_n`` decides per study).
FMEA_TOP_N = DEFAULT_EH_FMEA_TOP_N
# frontier: share of the study budget it may take by default (plan B8).
FRONTIER_BUDGET_SHARE = 0.4

# Stages that charge no LP solve. Never skipped for an exhausted budget (plan
# B5): a spent LP budget must not silently drop a required certification.
ZERO_SOLVE_STAGES: frozenset[str] = frozenset(
    {"apply_pack", "mc_certify", "assemble"})

# MC certification defaults (the /mc study's defaults; P13 exposes them as
# the request's ``mc`` options, which override the pack's ``mc_*`` fields).
DEFAULT_MC_DRAWS = DEFAULT_EH_MC_DRAWS
DEFAULT_MC_SEED = 0
DEFAULT_MC_COV_TARGET = 0.05


class StageSelectionError(ValueError):
    """``validate_stages``' refusal of a caller's stage list (a ``ValueError``
    so existing ``except ValueError`` callers keep working)."""


def validate_stages(stages: Iterable[str] | None) -> tuple[str, ...] | None:
    """Refuse unknown stage names and lists that drop a required stage.

    ``None`` means the pack's default pipeline. Raises ``ValueError`` with a
    message naming the offending stage(s) — HTTP maps it to 422.
    """
    if stages is None:
        return None
    requested = tuple(str(s) for s in stages)
    if not requested:
        raise StageSelectionError("stages, when set, must be a non-empty list")
    unknown = [s for s in requested if s not in EH_PIPELINE_STAGES]
    if unknown:
        raise StageSelectionError(
            f"unknown EH pipeline stage(s) {unknown}; expected a subset of "
            f"{list(EH_PIPELINE_STAGES)}")
    missing = [s for s in REQUIRED_STAGES if s not in requested]
    if missing:
        raise StageSelectionError(
            f"stages must include {list(REQUIRED_STAGES)} (only stages after "
            f"ens_solve may be skipped); missing {missing}")
    return requested


def _assumptions_hash(cfg) -> str:
    raw = {
        "voll": getattr(cfg, "voll", None),
        "ens_cap_permyriad": getattr(cfg, "ens_cap_permyriad", None),
        "dsr_buses": list(getattr(cfg, "dsr_buses", None) or []),
        "dsr_price_eur_per_mwh": getattr(cfg, "dsr_price_eur_per_mwh", None),
        "dsr_share_of_load": getattr(cfg, "dsr_share_of_load", None),
        "import_energy_cap_mwh_per_year": getattr(
            cfg, "import_energy_cap_mwh_per_year", None),
        "import_energy_links": sorted(
            getattr(cfg, "import_energy_links", None) or []),
    }
    blob = json.dumps(raw, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def certification_wanted(pack: ArchetypePack) -> bool:
    """Whether the pack's default pipeline certifies on MC LOLE (plan B3)."""
    a = pack.availability
    return bool(pack.mc_certify_required
                or a.certification_metric == "mc_lole"
                or a.target_lole_h is not None)


def default_stages_for(pack: ArchetypePack) -> tuple[str, ...]:
    """The pack's default pipeline (``stages=None``)."""
    def _keep(s: str) -> bool:
        if s in EH_OPT_IN_STAGES:
            return False
        if s == "redundancy":
            return bool(pack.levers.redundancy)
        if s == "levers":
            return bool(pack.levers.import_cap or pack.levers.storage_duration)
        if s == "mc_certify":
            return certification_wanted(pack)
        if s == "frontier":
            return bool(getattr(pack, "frontier_default", False))
        if s == "dtc_stress":
            return bool(pack.dtc_stress_default)
        if s == "dtc_planning":
            return bool(getattr(pack, "dtc_planning_default", False))
        return True
    return tuple(s for s in DEFAULT_STAGES if _keep(s))


class _Study:
    """Mutable state of one run, shared by the stage handlers."""

    #: The most draws of a case (``range_certificate``); None: ``enough_draws.MAX_LOOP_DRAWS``.
    mc_most_draws: int | None = None
    #: The same once a period misses the goal (``enough_draws.StageDraws``).
    mc_miss_limit: int | None = None

    def __init__(self, **kw: Any) -> None:
        self.__dict__.update(kw)
        self._publish_solves()

    def __setattr__(self, name: str, value: Any) -> None:
        object.__setattr__(self, name, value)
        if name == "solves":
            self._publish_solves()

    def _publish_solves(self) -> None:
        """Hand the live step count to ``on_solves`` (template-e2e 69): at
        start, then on every charge, so no stage has to publish it. The count
        is display-only and the report stays the authority, so a failing
        callback never reaches the study; it is logged once per study."""
        on_solves = self.__dict__.get("on_solves")
        if on_solves is None:
            return
        try:
            on_solves(self.solves)
        except Exception:  # noqa: BLE001 — display only
            if not self.__dict__.get("_on_solves_failed"):
                self.__dict__["_on_solves_failed"] = True
                logger.warning("live step count not published", exc_info=True)

    def mark(self, stage: str, status: str, *, note: str | None = None,
             solves_charged: int = 0) -> None:
        for rec in self.records:
            if rec.stage == stage:
                rec.status = status  # type: ignore[assignment]
                rec.note = note
                rec.solves_charged = solves_charged
                break

    def remaining(self) -> int:
        return max(0, self.budget_solves - self.solves)

    def blocked(self, stage: str) -> bool:
        """Skip a requested stage when ens_solve failed or (for stages that
        solve LPs) the budget is spent."""
        if self.failed_reason is not None:
            reason = f"not run: {self.failed_reason}"
        elif stage not in ZERO_SOLVE_STAGES and self.remaining() <= 0:
            reason = (f"not run: budget_solves exhausted "
                      f"({self.solves}/{self.budget_solves}) before this stage")
        else:
            return False
        self.mark(stage, "skipped", note=reason)
        section = _STAGE_SECTION.get(stage)
        if section is not None:
            self.sections.setdefault(section, ("not_established", None, reason))
        return True


# ── stage handlers (each runs only when requested, not blocked, not aborted) ─


def _stage_apply_pack(st: _Study) -> None:
    result = arch.apply_archetype_pack_detailed(st.network, st.pack)
    st.undo = result.undo
    st.pack_h = result.pack_hash
    st.mark("apply_pack", "run",
            note="; ".join(list(result.warnings) + st.pack_notes) or None)
    # The report's own ``notes`` is what the user reads: carry the apply
    # warnings there too (LC-26).
    st.pack_notes.extend(result.warnings)


def _stage_ens_solve(st: _Study) -> None:
    from services.solver_service import run_simulation

    sink: dict = {}
    status, condition = run_simulation(
        st.cfg, st.network, st.lock, st.stop_event, st.log_queue,
        state_update=lambda **kw: sink.update(kw),
    )
    st.solves += 1
    if status not in ("ok", "optimal") and st.stop_event.is_set():
        st.mark("ens_solve", "aborted",
                note=f"{status}:{condition}", solves_charged=1)
        st.aborted = True
        return
    if status not in ("ok", "optimal"):
        reason = f"ens_solve {status}:{condition}"
        if "infeasible" in str(condition):
            reason += (" — the pack's ENS target cannot be met by this "
                       "network under the pack overlay")
            # The island rows' own hint: which event the site cannot hold, and by how much.
            from services.solver.island import island_shortfalls, shortfall_line
            for sh in island_shortfalls(getattr(st.network, "_island_facts", None), idle=True):
                reason += f" — {shortfall_line(sh)}"
        st.failed_reason = reason
        st.mark("ens_solve", "failed", note=reason, solves_charged=1)
        for sec in ("target", "cost", "sizing", "tea", "multi_energy"):
            st.sections[sec] = ("not_established", None, reason)
        return

    st.mark("ens_solve", "run", solves_charged=1)
    from services import study_solve
    from services.adequacy import process_plan
    from services.solver import real_starts
    study_solve.keep(st.store, st.network, st.cfg, sink)  # the workbook and run state read this solve (template-e2e 30)
    st.process_plan = process_plan.summary(st.network, sink.get("last_process_uc_check"))
    # Every later solve of the study is compared with this one, so it is made by the same method (E1-30).
    st.cfg = real_starts.with_the_plans_method(st.network, st.cfg, ranked=True)
    adequacy_report = sink.get("adequacy_report")
    st.adequacy_report = adequacy_report
    if not isinstance(adequacy_report, dict):
        return
    from services.adequacy.solve_basis import reason_text, unmet_products

    network, cfg = st.network, st.cfg
    tgt = adequacy_report.get("target") or {}
    system = tgt.get("system") or {}
    metrics = adequacy_report.get("metrics") or {}
    cost = adequacy_report.get("cost") or {}
    st.achieved_shed_hours = system.get("achieved_shed_hours")
    ens_mwh = system.get("achieved_ens_mwh")
    # Invert ‱ if demand known from cap_mwh, at the cap actually solved at.
    cap_mwh = system.get("cap_mwh")
    st.ens_cap = getattr(cfg, "ens_cap_permyriad", st.ens_cap)
    ens_cap = st.ens_cap
    if (ens_cap is not None and cap_mwh
            and float(cap_mwh) > 0 and ens_mwh is not None):
        # achieved ‱ ≈ ens_mwh / demand * 1e4; demand = cap_mwh / (ens_cap/1e4)
        demand = float(cap_mwh) / (float(ens_cap) / 1e4)
        st.achieved_ens_permyriad = (
            float(ens_mwh) / demand * 1e4 if demand else None)
        # Planning metric met? Carried on the certification payload; never
        # part of the verdict (decision 2). Master PR #53.
        st.ens_met = float(ens_mwh) <= float(cap_mwh) * (1.0 + 1e-4)
    st.sections["target"] = (
        "ok", {"binding": tgt.get("binding"), "system": system,
               "metrics": metrics}, None)
    st.cost_at_target = cost.get("total_system_cost_eur")
    from services.solver.held_reserves import state
    st.base_reserves = state(network)
    st.battery_wear = cost.get("battery_wear_eur")
    st.period_basis = cost.get("period_basis")
    st.valued_to_year = cost.get("valued_to_year")
    cost_payload = {"total_system_cost_eur": st.cost_at_target,
                    "period_basis": st.period_basis,
                    "excludes_shed_cost": True,
                    "reason": cost.get("total_system_cost_reason")}
    if st.battery_wear:
        cost_payload["battery_wear_eur"] = st.battery_wear
    if st.cost_at_target is None:
        # AA 21: no established cost is never an "ok" section at 0.
        cost_why = reason_text(cost.get("total_system_cost_reason"))
        st.sections["cost"] = (
            "not_established", cost_payload,
            f"Study cost not established: {cost_why or 'no reason recorded'}")
    else:
        st.sections["cost"] = ("ok", cost_payload, None)
    # P5: sizing from the solved network (installed p_nom). The study's own
    # request picks the import Links, as its pack did (template-e2e 61).
    st.sections["sizing"] = (
        "ok", report_mod.sizing_summary_from_network(network, st.request), None)
    capture = sink.get("last_lost_load")
    if not isinstance(capture, dict):
        capture = {}
    # P5: the cost per MWh from cost ÷ (demand − ENS).
    served, no_energy = report_mod.served_electricity_mwh(network, cfg, captured=capture)
    # LCOH (master PR #53): priced on the solved private copy, flagged —
    # never zeroed — when there is no electrolyser or it never ran.
    tea_block = report_mod.compute_tea(
        cost_eur=st.cost_at_target, served_energy_mwh=served, no_energy=no_energy,
        wear_eur=st.battery_wear,
        network=network, cfg=cfg)
    if any(v is not None for v in (tea_block.lcoe_eur_per_mwh, tea_block.lcoh_eur_per_kg,
                                   tea_block.lcoa_eur_per_t)):
        st.sections["tea"] = ("ok", tea_block.model_dump(mode="json"), None)
    else:
        st.sections["tea"] = ("not_established",
                              tea_block.model_dump(mode="json"),
                              tea_block.notes)
    # P6(a): dedicated-bus multi-energy ENS disclosure.
    from services.adequacy import multi_energy as ME
    status, payload, note = ME.multi_energy_section_from_capture(network, capture)
    if payload is not None:
        payload["unmet_products"] = unmet_products(network, capture)
    st.sections["multi_energy"] = (status, payload, note)


def _fixed_plan(st: _Study):
    """The hub boundary + the fleet of the ENS plan, computed once.

    Returns ``(boundary_info, FixedPlanSnapshot)``; raises
    ``HubBoundaryError`` when the P11 boundary cannot be established. The
    boundary (``archetypes.hub_boundary_copy``) decides the sides and which
    import Links count (decision 6); ``eh_stages.freeze_fixed_plan`` then
    builds the MC inputs with master's PR #55 import model — each counted
    Link a two-state unit at its HOURLY planning cap, the grid behind it a
    zonal area when its fleet carries occurrence data (grid storage and
    common-mode events included) — and the class-A COPT screening of that
    same fleet. ``st.network`` is the study's private copy and every stage
    before this one left its plan untouched (frontier runs on its own copy).
    """
    from services.adequacy.island_config import project_island

    cached = getattr(st, "fixed_plan", None)
    if cached is not None:
        return cached
    _mc_net, boundary = arch.hub_boundary_copy(st.network, st.pack)
    frozen = stages_mod.freeze_fixed_plan(
        st.network, st.cfg, st.lock, overlay=st.pack.import_overlay,
        boundary=boundary,
        island=project_island(getattr(st, "storage_dir", None)))
    st.fixed_plan = (boundary, frozen)
    return st.fixed_plan


def _max_mttr(frozen) -> float:
    """Largest repair time the MC samples: hub units, grid-area units and
    common-mode events (a zonal area repairs on its own clock too)."""
    mttrs: list[float] = []
    units = list(getattr(frozen.mc_inputs, "units", None) or [])
    zonal = frozen.zonal_inputs
    for area in (getattr(zonal, "areas", None) or ()):
        if area.grid is not None:
            units += list(area.grid.units)
        mttrs += [float(c.mttr_hours) for c in area.common_mode]
    mttrs += [float(u.mttr_hours) for u in units]
    # DC COH 28: a sampled pocket's feeders repair on their own clock too.
    mttrs += [float(f[2]) for p in (getattr(frozen, "mc_pockets", ()) or ())
              for f in p.feeders]
    mttrs = [m for m in mttrs if math.isfinite(m)]
    return max(mttrs) if mttrs else 0.0


def repair_note(inputs, max_mttr: float) -> str | None:
    """What a repair longer than the hours one period models does to the figures, or None. The refusal above it compares
    with the weighted horizon, so a week that stands for a year passes it (issue 32: a note, not a refusal).
    Batteries and tanks carry on from repeat to repeat (E4-35); where a year or more is modelled they start full."""
    n = np.asarray(inputs.residual).size
    step = np.ones(n) if inputs.step_h is None else np.asarray(inputs.step_h, dtype=float)
    blocks = inputs.periods or (("ALL", 0, n),)
    modelled = min(float(step[a:b].sum()) for _label, a, b in blocks)
    if max_mttr <= modelled:
        return None
    note = (f"The longest repair ({max_mttr:,.0f} h) is longer than the {modelled:,.0f} h modelled at a time. "
            "It is cut off at the end")
    return note + (". The yearly hours stay right on average." if modelled < 8760 else ".")


def resolution_weight(n) -> tuple[float, float] | None:
    """``(w_min, years)`` of network ``n`` as the MC samples it: the smallest
    positive weight of ``copt.fleet_weights`` (the MC's own) and the years it
    is part of, for the stage whose hours are hardest to resolve per year
    (E4-11; the goal holds in every stage). None without a positive weight.
    Read under the network lock."""
    from services.adequacy.activity import period_blocks
    from services.adequacy.copt import fleet_weights
    from services.adequacy.metrics import HOURS_PER_YEAR

    w = fleet_weights(n)
    stages = [x[x > 0] for x in (w[a:b] for _lab, a, b in period_blocks(n.snapshots))]
    found = [(float(x.min()), float(x.sum()) / HOURS_PER_YEAR) for x in stages if x.size]
    return max(found, key=lambda s: s[0] / s[1], default=None)


def draws_short_of_target(n, pack, draws: int | None) -> str | None:
    """The study start's runs check (template-e2e 21) on network ``n``: see
    ``draws_short_for``."""
    return draws_short_for(resolution_weight(n), pack, draws)


def draws_short_for(weight: tuple[float, float] | None, pack,
                    draws: int | None = None) -> str | None:
    """The refusal text when no draw count up to the study's limit
    (``enough_draws.MAX_LOOP_DRAWS``) can resolve the pack's LOLE target on a network of ``weight``
    (``resolution_weight``), else None (owner decision on #1927: refuse at the
    start only then). The target goes on the horizon as ``_stage_mc_certify``
    puts it. ``draws`` is the requested first look; it does not decide
    the refusal, since the study draws on by itself. No target, a zero target (no draw count resolves it; the verdict
    says so) or a network without a positive weight or horizon is not
    refused."""
    from services.adequacy.enough_draws import MAX_LOOP_DRAWS

    target = pack.availability.target_lole_h
    if weight is None or target is None or not float(target) > 0:
        return None
    w_min, years = weight
    target_h = float(target) * years
    if w_min / MAX_LOOP_DRAWS <= target_h:
        return None
    return (f"Reliability goal: the {float(target):g} h/yr goal "
            "cannot be decided. A check that finds no shortfall cannot show "
            f"it is met. With {MAX_LOOP_DRAWS:,} draws, the most there are, one full "
            "time step without supply still counts as "
            f"{w_min / MAX_LOOP_DRAWS / years:.3g} h/yr. Allow more shortfall in "
            "the goal.")


#: A plan's verdict (``enough_draws``) in the words of the study's record.
STUDY_VERDICT = {"pass": "pass", "miss": "fail", "not_confident": "inconclusive"}


def study_verdict(res: dict, target_h: float | None, *, years: float,
                  ens_met: bool | None = None) -> tuple[str | None, str | None]:
    """``(verdict, note)`` of a result of ``enough_draws.draw_plan`` (E4-32; GK
    A2 (14)): the plan is drawn until the whole range lies on one side of the
    goal, so there is no second rule here. ``target_h`` over the horizon of
    ``years``; no goal, no verdict."""
    from services.adequacy.lole_verdict import undecided_text

    ran = f"{int(res['n_samples']):,} simulated draws"
    if target_h is None:
        note = "No reliability goal is set: the expected hours without supply are reported, and there is nothing to check them against"
        if res.get("stopped"):
            note += f"; stopped after {ran}"
        elif not res.get("precise"):
            note += f"; the figure is less precise than asked, since {ran} are the most there are"
        return None, note
    verdict = STUDY_VERDICT[res["goal"]["verdict"]]
    if verdict == "inconclusive":
        return verdict, undecided_text(res, target_h, years)
    return verdict, ("LOLE fails the target although the ENS target is "
                     "met (spec decision 2)" if verdict == "fail" and ens_met else None)


def _batteries_per_year(res: dict, years: float) -> dict | None:
    """The run's ``batteries`` with the LOLE beside in h/yr too, the page's own
    unit; None without a battery."""
    batteries = res.get("batteries")
    if not (batteries or {}).get("beside"):
        return batteries
    beside = batteries["beside"]
    return {**batteries, "beside": {
        **beside, "lole_h_per_year": float(beside["lole_hours"]) / years}}


def _judged(st: _Study, res: dict, target, inputs, frozen, feeders) -> tuple[dict, list | None, dict | None]:
    """``(judged, stages, worst)``: ``{verdict, note, feeder_bound, rare_held}`` of the plan, and with more than one
    stage each one's row and the one that the verdict is about (E4-11). ``target`` in h/yr."""
    from services.adequacy import critical_feeders as cf
    from services.adequacy.lole_verdict import in_period, stage_verdicts, worst_stage

    goal, by_period = res.get("goal") or {}, res.get("by_period") or {}
    pockets = list(frozen.critical_pockets or [])
    years = float(inputs.nyears)
    blocks = cf.paired_blocks(by_period, inputs.periods) if len(by_period) > 1 else None
    if blocks is None or (target is not None and not goal.get("stages")):
        # One stage is the horizon. With a period without hours ``draw_plan`` left no pass standing.
        return _judged_block(st, res, None if target is None else float(target) * years, years, inputs.weights,
                             frozen, feeders), None, None

    def more(lab, weights, of: float) -> dict:
        # What a reader with a goal of its own needs (the readiness row), as
        # the plan's fields of these names give it.
        bound, floor = cf.bound_hours(pockets, weights), by_period[lab].get("resolution_floor_h")
        return {"critical_pocket_bound_h_per_year": None if bound is None else bound / of,
                "resolution_floor_h_per_year": None if floor is None else floor / of}

    # Horizon-long, zero outside the stage: the pockets' load is horizon-long.
    weights = {}
    for lab, sl in blocks:
        weights[str(lab)] = np.zeros_like(inputs.weights)
        weights[str(lab)][sl] = inputs.weights[sl]
    row_of = {str(lab): lab for lab, _sl in blocks}
    if target is None:
        label = {id(row): str(lab) for lab, row in by_period.items()}
        found = stage_verdicts(by_period, None, lambda row, _t: {
            "verdict": None, **more(row_of[label[id(row)]], weights[label[id(row)]], float(row["years"]))})
        whole = _judged_block(st, res, None, years, inputs.weights, frozen, feeders)
        return (whole, None, None) if found is None else (whole, found["stages"], found["worst"])
    judged, stages = {}, []
    for s in goal["stages"]:
        lab, of = s["period"], float(s["years"])
        block = {**by_period[row_of[lab]], "n_samples": res["n_samples"], "lole_ci": [
            None if x is None else x * of for x in s["lole_ci_h_per_year"]]}
        # Only the stage the verdict is about says why it is undecided.
        why = {k: v for k, v in goal.items() if k not in ("stages", "worst_stage")}
        block["goal"] = {**(why if s["period"] == goal["worst_stage"]["period"] else {}),
                         "verdict": s["verdict"], "range_h": block["lole_ci"], "limit_draws": goal["limit_draws"]}
        judged[lab] = _judged_block(st, block, float(target) * of, of, weights[lab], frozen, feeders)
        stages.append({**s, "verdict": judged[lab]["verdict"], **more(row_of[lab], weights[lab], of)})
    worst = worst_stage(stages)
    out = judged[worst["period"]]
    if out["verdict"] != "pass":
        why = out["note"] or f"{worst['lole_h_per_year']:.3g} h/yr against a goal of {float(target):g} h/yr"
        out["note"] = in_period(why, worst["period"])
    return out, stages, worst


def _judged_block(st: _Study, res: dict, target_h, years: float, weights, frozen, feeders) -> dict:
    """The verdict of ``enough_draws`` on one block of modelled hours, the whole horizon or one stage, and what else
    can hold a pass back. All hours are over the block, whose snapshots carry ``weights`` (horizon-long, zero outside
    the block)."""
    from services.adequacy import critical_feeders as cf
    from services.adequacy.lole_verdict import deciding_outages
    from services.adequacy.rare_outages import rare_text

    goal, hi = res.get("goal") or {}, res["lole_ci"][1]
    # Open at the top: a missed goal, or one that only one of two results misses.
    hi = math.inf if hi is None else hi
    verdict, note = study_verdict(res, target_h, ens_met=st.ens_met, years=years)
    pockets = list(frozen.critical_pockets or [])

    # GK A F6': pockets with units of their own (or chained) can still break
    # a pass this run cannot see; their upper bound decides.
    def bounded(verdict, note, hi):
        return cf.bounded_verdict(
            verdict, note, hi=hi, pockets=pockets, rows=feeders, weights=weights, target_h=target_h, years=years,
            short=cf.parts_in((frozen.scope or {}).get("critical_parts"), pockets, weights, years))

    lines = res.get("rare_outages") or []
    held = []
    if goal.get("held_by") or {"joint", "apart"} & set(goal.get("held_by_also", ())):
        held = deciding_outages(lines, hi - target_h)
    if not held:
        verdict, note, feeder_bound = bounded(verdict, note, hi)
        return {"verdict": verdict, "note": note, "feeder_bound": feeder_bound, "rare_held": None}
    note = rare_text(held, int(res["n_samples"]), int(goal["limit_draws"]))
    if goal.get("stopped"):
        note = f"Stopped after {int(res['n_samples']):,} simulated draws. {note}"
    # What would withhold the pass without those lines is said first: more
    # draws would not bring it back.
    _, also, bound = bounded("pass", None, hi - sum(float(x["upper_h"]) for x in lines))
    if bound:
        note = f"{also} {note}"
    return {"verdict": verdict, "note": note, "feeder_bound": None,
            "rare_held": {"text": note, "names": [x["name"] for x in held],
                          "draws_needed": (None if any(x["draws_needed"] is None for x in held)
                                           else max(x["draws_needed"] for x in held)),
                          **({"apart": True} if any(x["draws_needed"] is None for x in held) else {})}}


def _stage_mc_certify(st: _Study) -> None:
    """MC LOLE certification of the ENS plan (spec decisions 1–2, §4 P11).

    Samples the SOLVED plan (extendables at ``p_nom_opt``) on the hub side
    of the import boundary — the MC is copper-plate, so the far side of the
    import Links must not count as local capacity. Charges no LP solve.
    Verdict (E4-32): ``enough_draws`` draws until the range lies on one side of
    the target, at most ``MAX_LOOP_DRAWS`` draws; undecided then, or stopped
    before, → inconclusive. Target basis (Q2): h/yr × horizon_years, refused when the horizon is
    shorter than the largest MTTR.

    Import (merge of master PR #55, within decision 6): a counted import
    Link is a two-state unit at its hourly cap; when the grid behind it
    carries occurrence data the two-area engine (``mc_zonal``) bounds the
    import by the grid's own surplus each hour, with grid storage and
    opt-in common-mode events. ``import_model`` / ``import_firmness`` /
    ``fleet_scope`` disclose which applied.
    """
    from services.adequacy import mc as mc_mod
    from services.adequacy.battery_relief import BatteryOrderUnknown
    from services.adequacy.lole_verdict import ONE_OF_TWO

    pack = st.pack
    target = pack.availability.target_lole_h

    def _not_established(reason: str, payload: dict | None = None) -> None:
        st.mark("mc_certify", "skipped", note=reason)
        st.sections["certification"] = ("not_established", payload, reason)

    try:
        boundary, frozen = _fixed_plan(st)
    except arch.HubBoundaryError as exc:
        return _not_established(str(exc))
    except Exception as exc:  # noqa: BLE001 — degrade like every other stage
        logger.exception("MC hub boundary failed")
        return _not_established(f"MC reliability check failed: {exc}")
    if boundary.get("loads_left_out"):
        st.pack_notes.extend(boundary["loads_left_out"])
    from services.adequacy.ram_inputs import mw_note_field, note_field

    scope = frozen.scope or {}
    disclosure = {
        "fleet_boundary": boundary,
        "fleet_scope": frozen.scope,
        "import_model": scope.get("import_model"),
        "import_firmness": scope.get("import_firmness"),
        # Stored common-cause groups the hub MC does not model (DC 72 1b).
        # getattr: a _Study built outside _run_eh_study (tests) has no note.
        **note_field(getattr(st, "common_cause_note", None)),
        # Nor the stored maintenance windows (DC 72 2b).
        **mw_note_field(getattr(st, "maintenance_note", None)),
    }
    if frozen.mc_inputs is None:
        return _not_established(
            frozen.mc_error or "MC inputs unavailable", dict(disclosure))
    # DC COH 28: the pockets' feeder outages are drawn in this run; every
    # other MC reader keeps the copper plate.
    try:
        inputs = mc_mod.with_pockets(
            frozen.mc_inputs, tuple(getattr(frozen, "mc_pockets", ()) or ()))
    except ValueError as exc:
        return _not_established(f"MC certification failed: {exc}", dict(disclosure))
    if getattr(inputs, "reach", ()):
        # E4-38: the supplies it leaves out and the loads that lie apart.
        disclosure["supply_reach"] = [list(line) for line in inputs.reach]
    zonal = frozen.zonal_inputs
    sampled = list(inputs.units)
    for area in (getattr(zonal, "areas", None) or ()):
        if area.grid is not None:
            sampled += list(area.grid.units)
    pocket_feeders = [(str(f[0]), float(f[1]), float(f[2]))
               for p in (getattr(frozen, "mc_pockets", ()) or ())
               for f in p.feeders]
    for name, q, mttr in [(u.name, u.q, u.mttr_hours) for u in sampled] + pocket_feeders:
        try:
            mc_mod.transition_probs(q, mttr, name=name)
        except ValueError as exc:
            return _not_established(str(exc), dict(disclosure))
    horizon_years = float(inputs.nyears)
    if not horizon_years > 0:
        return _not_established(
            "horizon_years ≤ 0 — the modelled horizon has no length, so no "
            "annual LOLE can be stated", dict(disclosure))
    modelled_h = horizon_years * 8760.0
    max_mttr = _max_mttr(frozen)
    if modelled_h < max_mttr:
        return _not_established(
            f"modelled horizon {modelled_h:g} h is shorter than the largest "
            f"unit MTTR ({max_mttr:g} h): one repair outlasts the study, so "
            "its LOLE cannot stand for annual adequacy (decision Q2)",
            {**disclosure, "horizon_years": horizon_years,
             "max_mttr_hours": max_mttr})

    # GK A M1: copies, so ``bound_undrawn`` never writes into the cached
    # frozen plan a later stage (fmea_top) records.
    from services.adequacy import critical_feeders as cf
    from services.adequacy import site_shortfall
    from services.adequacy.enough_draws import study_seed

    feeders = [dict(r) for r in scope.get("critical_feeders") or []]
    pockets = list(frozen.critical_pockets or [])
    goal_h = None if target is None else float(target) * horizon_years

    def _stopped():
        st.aborted = True
        st.mark("mc_certify", "aborted", note="MC stopped by abort — no verdict")
        st.sections["certification"] = (
            "not_established", None, "MC aborted — no verdict")

    try:
        res = site_shortfall.draw(
            frozen, goal_h, rows=feeders, first=st.mc_draws, seed=st.mc_seed,
            seeded=study_seed, stop_event=st.stop_event, keep_stopped=True,
            cov_target=st.mc_cov_target, progress=getattr(st, "on_drawing", None),
            limit=st.mc_most_draws, every_stage=True,
            miss_limit=st.mc_miss_limit, either=True)
    except mc_mod.BatchStopped:
        return _stopped()
    except BatteryOrderUnknown as exc:
        return _not_established(str(exc), dict(disclosure))
    except cf.PeriodMismatch as exc:
        return _not_established(str(exc), dict(disclosure))
    except Exception as exc:  # noqa: BLE001 — degrade like every other stage
        logger.exception("MC reliability check failed")
        return _not_established(f"MC reliability check failed: {exc}",
                                dict(disclosure))

    lole = float(res["lole_hours"])
    # A miss has no upper end: it is settled before every rare outage was drawn.
    lo, hi = res["lole_ci"]
    goal = res.get("goal") or {}
    met = confident = target_h = None
    if goal_h is not None:
        target_h = goal_h
        met = lole <= target_h
    batteries = _batteries_per_year(res, horizon_years)
    # E4-11: a staged plan reaches the goal in every stage, or it does not.
    judged, stages, worst = _judged(st, res, target, inputs, frozen, feeders)
    verdict, note, feeder_bound = judged["verdict"], judged["note"], judged["feeder_bound"]
    rare_held = judged["rare_held"]
    by_battery = goal.get("settle_reason") == ONE_OF_TWO
    by_start = (goal["settle_reason"]
                if verdict == "inconclusive" and goal.get("undecided_by_start") else None)
    if goal_h is not None:
        confident = verdict == "pass"
        if stages:
            met = all(s["lole_h_per_year"] <= float(target) for s in stages)
        if by_battery or by_start:
            met = None
    pocket_bound_h = cf.bound_hours(pockets, inputs.weights)
    dsr_on = bool(getattr(st.cfg, "dsr_buses", None)) and float(
        getattr(st.cfg, "dsr_price_eur_per_mwh", 0.0) or 0.0) > 0
    from services.adequacy.connected import store_order
    from services.adequacy.joint_ends import sides
    from services.adequacy.one_unit import one_unit
    from services.adequacy.range_text import not_counted, without_data
    no_data = without_data(st.network, buses=set(boundary["hub_buses"]),
                           storage=inputs.storage)
    left_out = not_counted(st.network, storage=inputs.storage, cfg=st.cfg,
                           buses=boundary["hub_buses"], grids=sides(frozen)[1:])
    order = store_order(inputs) if verdict == "fail" else None
    if order:
        note = f"{note + '; ' if note else ''}missed {order}"
    payload = {
        "metric": "mc_lole",
        "certification_metric": pack.availability.certification_metric,
        "target_lole_h": target,
        "target_basis": "h_per_year",
        # The goal's unit, so "why this number" compares it (guided-results 02a).
        "target_unit": "h",
        "target_lole_h_per_horizon": target_h,
        "horizon_years": horizon_years,
        "lole_h_per_horizon": lole,
        "lole_h_per_year": lole / horizon_years,
        # Report headline (h/yr) — the same number as ``report.mc_lole_h``.
        "mc_lole_h": lole / horizon_years,
        "lole_ci": [lo, hi],
        "eue_mwh": res.get("eue_mwh"),
        "eue_ci": list(res.get("eue_ci") or []),
        "by_period": res.get("by_period"),
        # E4-11: every stage against the goal, and the one the verdict comes
        # from (without a goal, the one with the most hours per year); None
        # for a plan with one stage. A reader that sets hours against a goal
        # reads these, never the average above.
        "stages": stages,
        "worst_stage": worst,
        "n_samples": res.get("n_samples"),
        "converged": res.get("converged"),
        "draws": st.mc_draws,
        "draws_requested": st.mc_draws,
        "seed": st.mc_seed,
        "cov_target": st.mc_cov_target,
        "resolution_floor_h": res.get("resolution_floor_h"),
        # E4-32: how the plan was decided (``enough_draws.PlanDraws.goal``):
        # the range that decided it, and what would settle an undecided one.
        **({"goal": goal} if goal else {"precise": res["precise"]}),
        "limit_draws": goal.get("limit_draws", res.get("limit_draws")),
        "stopped": bool(goal.get("stopped") or res.get("stopped")),
        # Why it stayed undecided, in the user's words (the review, the panel).
        **({"undecided": note} if verdict == "inconclusive" and not rare_held
           and not feeder_bound and not by_battery else {}),
        "time_basis": res.get("time_basis"),
        "warning": res.get("warning") or mc_mod.MC_WARNING_V1,
        # E4-03: the steps' length, only when a reader needs it.
        **({"clock": res["clock"]} if "clock" in res else {}),
        **({"run_up": res["run_up"]} if "run_up" in res else {}),  # E4-35
        **({"batteries": batteries} if batteries is not None else {}),
        # B5: only one of the two results meets the goal; no draw count and no
        # tighter plan settles it, the connection's data does.
        **({"undecided_by_battery": True} if by_battery else {}),
        # The same for how full the stores start (``run_up.over_both_starts``).
        **({"undecided_by_start": by_start} if by_start else {}),
        "engine": "mc_zonal" if zonal is not None else "mc",
        "fidelity": ("sequential_mc_two_area" if zonal is not None
                     else "sequential_mc"),
        **disclosure,
        # Only when there is one: a study without it keeps the keys it had.
        **({"repair_note": repairs} if (repairs := repair_note(inputs, max_mttr)) else {}),
        "verdict": verdict,
        "met_on_mean": met,
        "confident": confident,
        "ens_met": st.ens_met,
        # The outages drawn too rarely, on the upper end; and, when they alone
        # hold back a pass, why (read by the review and the headlines).
        **({"rare_outages": res["rare_outages"]} if "rare_outages" in res else {}),
        **({"rare_outages_held": rare_held} if rare_held else {}),
        **({"store_order": order} if order else {}),
        **({"no_failure_data": no_data} if no_data else {}),
        **({"not_counted": left_out} if left_out else {}),
        **one_unit((*inputs.units, *(
            u for area in (getattr(zonal, "areas", None) or ())
            if area.grid is not None for u in area.grid.units))),
        "critical_feeders": feeders,
        # E4-29: only when a part of the hub can be short or was not checked.
        **({"critical_parts": dict(scope["critical_parts"])}
           if scope.get("critical_parts") else {}),
        "critical_feeder_note": cf.certification_note(
            feeders, scope.get("critical_parts"), res.get("rare_outages") or ()),
        # Why a pass was withheld (F6'), or None: read by the review and the
        # Guided headline so they name the feeder, not "more draws".
        "feeder_bound": feeder_bound,
        "critical_pocket_lole_h_per_year": (
            res["critical_pocket_lole_hours"] / horizon_years
            if "critical_pocket_lole_hours" in res else None),
        "critical_pocket_eue_overlap_bound_mwh": res.get(
            "critical_pocket_eue_overlap_bound_mwh"),
        # GK R1: the bounded pockets' upper bound (h/yr), which every other
        # reader of ``lole_ci`` adds before it reads "within the goal"
        # (the readiness row); None with no bounded pocket.
        "critical_pocket_bound_h_per_year": (
            None if pocket_bound_h is None else pocket_bound_h / horizon_years),
        "dsr_note": (
            "the LP plan uses demand response but the MC does not model it — "
            "this LOLE is pessimistic relative to the plan" if dsr_on else None),
        "solves_charged": 0,
    }
    st.mc_lole_h = lole / horizon_years
    st.certified = (verdict == "pass") if verdict is not None else None
    st.sections["certification"] = ("ok", payload, note)
    if st.stop_event.is_set():
        # What was drawn before the stop stays; the stages after it do not run.
        st.aborted = True
        st.mark("mc_certify", "aborted", note=note or f"verdict {verdict}")
        return
    st.mark("mc_certify", "run", solves_charged=0,
            note=f"verdict {verdict}" if verdict else note)


def _stage_mc_certify_ranges(st: _Study) -> None:
    """The certificate, at both ends of every assumed range the plan's units take (``range_certificate``)."""
    from services.adequacy import critical_load_gate
    from services.adequacy.range_certificate import certify

    certify(st, _stage_mc_certify, _fixed_plan)
    # E6-04: a critical load below the IT load can miss the goal, never meet it. Last, over every case and stage.
    status, payload, note = st.sections.get("certification") or (None, None, None)
    held = critical_load_gate.withheld(payload, getattr(st, "critical_load_note", None))
    if status != "ok" or held is payload:
        return
    if held["verdict"] != payload["verdict"]:
        note, st.certified = held[critical_load_gate.FIELD], False
        st.mark("mc_certify", "run", solves_charged=0, note=f"verdict {held['verdict']}")
    st.sections["certification"] = (status, held, note)


def _private_copy(network):
    """A disposable copy of the (possibly solved) study network."""
    from services.adequacy.redundancy import _detach_solver_model
    _detach_solver_model(network)
    return network.copy()


def _vintage_bounds_active(network) -> bool:
    """Multi-period vintage bounds re-expand extendables after a capacity
    freeze (plan P10 known limitation) — disclosed where a freeze is used."""
    import pandas as pd
    meta = getattr(network, "meta", None)
    bucket = meta.get("vintage_bounds") if isinstance(meta, dict) else None
    return bool(bucket) and isinstance(network.snapshots, pd.MultiIndex)


def frontier_targets(pack_cap: float, n_points: int, *,
                     ladder: Iterable[float] = DEFAULT_EH_FRONTIER_LADDER,
                     ) -> list[float]:
    """The pack cap, then the ladder points nearest to it (log distance,
    ties towards the looser side), ``n_points`` in total —
    ``run_frontier_sweep`` orders them loosest first.

    ``ladder`` is the pack's ``frontier_ladder`` (master PR #53): factors on
    the pack cap, so the curve is always AROUND the report's own target. The
    pack cap itself is always a point (×1), whether or not the ladder lists
    it. The budget rule stays the P12 one (``frontier_point_count``).
    """
    cap = float(pack_cap)
    points = {cap * float(f) for f in ladder}
    others = sorted((t for t in points if not math.isclose(t, cap)),
                    key=lambda t: (abs(math.log(t / cap)), -t))
    return [cap] + others[:max(0, n_points - 1)]


def _stage_frontier(st: _Study) -> None:
    """Cost vs availability ε-sweep around the pack target (spec §3 / P12a).

    Runs on its OWN copy: each point re-optimises capacity, and later stages
    (mc_certify, fmea_top) must read the ens_solve plan. The closing restore
    is skipped on that disposable copy (decision Q4).
    """
    from services.adequacy import frontier as fr

    def _not_established(reason: str, status: str = "skipped") -> None:
        st.mark("frontier", status, note=reason)
        st.sections["frontier"] = ("not_established", None, reason)

    if st.ens_cap is None:
        return _not_established("frontier needs the pack's ENS target")
    n_points = frontier_point_count(st.remaining(), st.budget_solves)
    if n_points < 2:
        return _not_established(
            f"not run: budget_solves leaves {st.remaining()} solve(s) — a "
            "frontier needs at least two points")
    targets = frontier_targets(st.ens_cap, n_points,
                               ladder=tuple(st.pack.frontier_ladder))
    try:
        result = fr.run_frontier_sweep(
            _private_copy(st.network), st.lock, st.cfg, targets,
            log_queue=st.log_queue, stop_event=st.stop_event,
            restore_base=False)
    except (fr.FrontierConfigError, fr.FrontierBudgetError) as exc:
        return _not_established(str(exc))
    except Exception as exc:  # noqa: BLE001 — degrade like every other stage
        logger.exception("frontier failed")
        partial = getattr(exc, "frontier_result", None) or {}
        charged = len(partial.get("points") or [])
        st.solves += charged
        st.mark("frontier", "failed", note=f"frontier failed: {exc}",
                solves_charged=charged)
        st.sections["frontier"] = ("not_established", None,
                                   f"frontier failed: {exc}")
        return
    # Decision 3: every cost field states that it excludes shed (master PR #53).
    points = [{**pt, "excludes_shed_cost": True} for pt in result["points"]]
    st.solves += len(points)
    ok_points = [pt for pt in points if pt.get("status") == "ok"]
    # Owner's Q3 rule: the knee needs three solved points (merge review B2).
    voll = float(st.cfg.voll or 0.0)
    n_ok = len([pt for pt in ok_points if pt.get("point")])
    knee_open = False
    if n_ok >= stages_mod.MIN_EH_FRONTIER_KNEE_POINTS:
        knee = fr.knee_index(points, voll)
        open_step = fr.open_knee_step(points, voll)
        knee_status, knee_note = (("ok", None) if knee is not None else (
            "not_established",
            "no VOLL crossing inside the swept range — the knee lies outside it"))
        if open_step is not None:
            knee_open, knee_note = True, open_step
        if open_ := fr.left_open_targets(points):
            knee_open = True
            knee_note = (f"No knee is read: no plan was found in time for "
                         f"{', '.join(f'{t:g} ‱' for t in open_)}. {MORE_TIME}.")
    else:
        knee, knee_status = None, "not_established"
        knee_note = (f"a knee needs at least "
                     f"{stages_mod.MIN_EH_FRONTIER_KNEE_POINTS} solved points; "
                     f"{n_ok} solved")
    payload = {
        "targets_permyriad": sorted(targets, reverse=True),
        "pack_target_permyriad": float(st.ens_cap),
        "points": points,
        # Index into the OK points (loosest first), not into `points`.
        "knee_index": knee,
        "knee_status": knee_status,
        "knee_note": knee_note,
        **({"knee_open": True} if knee_open else {}),  # the note says why: plans too close, or none in time
        "knee_index_basis": "ok_points",
        "warning": result.get("warning"),
        "reserves_note": result.get("reserves_note"),
        "aborted": bool(result.get("aborted")),
        "restore_skipped_on_private_copy": True,
        "voll_eur_per_mwh": float(st.cfg.voll or 0.0),
        "ladder": [float(f) for f in st.pack.frontier_ladder],
        "n_ok": len(ok_points),
        "engine": "lp_proxy",
        "excludes_shed_cost": True,
        "period_basis": next((pt.get("period_basis") for pt in ok_points), None),
        "solves_charged": len(points),
    }
    if result.get("aborted"):
        status, note = "not_established", "frontier aborted mid-sweep"
    elif len(ok_points) < 2:
        status, note = "not_established", "fewer than two frontier points solved"
    else:
        status, note = "ok", None
    if result.get("aborted"):
        st.aborted = True
        st.mark("frontier", "aborted", solves_charged=len(points), note=note)
    else:
        st.mark("frontier", "run", solves_charged=len(points),
                note=note or f"{len(ok_points)} points")
    st.sections["frontier"] = (status, payload, note)


def _front_margin_base(st: _Study) -> dict:
    """The margin the front's margin ladder is built around, and its basis:
    the session's reserve margin when one is set (it wins), else the engine's
    assumed ``FRONT_MARGIN_BASE``, named as such (GK A, Q1)."""
    from services.adequacy.front import FRONT_MARGIN_BASE
    m = getattr(st.cfg, "reserve_margin", None)
    # 0 switches the margin off (SolverConfig.reserve_margin), so it sets no base
    if m is not None and m != 0:
        return {"value": float(m), "assumed": False,
                "basis": "the session's reserve margin"}
    return {"value": FRONT_MARGIN_BASE, "assumed": True,
            "basis": "assumed: front default, not a project setting"}


def _stage_front(st: _Study) -> None:
    """The multi-objective front (DC 01) on the pack-applied study copy:
    opt-in, never in a pack default. ``run_front_study`` copies the network
    once under the lock and never writes it, so later stages read the
    ens_solve plan. The result goes to the ``eh_front`` sibling table; the
    report's sections are unchanged."""
    from services.adequacy import front as fr

    def _skip(reason: str) -> None:
        # no report section to fill: the record carries the reason
        st.mark("front", "skipped", note=reason)

    n_points = frontier_point_count(st.remaining(), st.budget_solves)
    if n_points < 2:
        return _skip(
            f"not run: budget_solves leaves {st.remaining()} solve(s); a "
            "front needs at least two points")
    try:
        with st.lock:
            lever, lever_why = fr.choose_lever(st.network, None)
        margin = _front_margin_base(st)
        levels = fr.front_levels(
            lever, n_points=n_points, ladder=st.pack.frontier_ladder,
            ens_cap=st.ens_cap, margin_base=margin["value"])
        result = fr.run_front_study(
            st.network, st.lock, st.cfg, levels=levels, co2_caps_t=[None],
            lever=lever, budget_solves=min(n_points, fr.MAX_FRONT_SOLVES),
            mc_draws=st.mc_draws, seed=st.mc_seed, pack=st.pack,
            log_queue=st.log_queue, stop_event=st.stop_event,
            storage_dir=getattr(st, "storage_dir", None))
    except (fr.FrontConfigError, fr.FrontBudgetError) as exc:
        return _skip(f"front not established: {exc}")
    except Exception as exc:  # noqa: BLE001 — degrade like every other stage
        logger.exception("front failed")
        partial = getattr(exc, "front_result", None) or {}
        charged = int(partial.get("solves") or 0)
        st.solves += charged
        st.mark("front", "failed", note=f"front failed: {exc}",
                solves_charged=charged)
        return
    charged = int(result["solves"])
    st.solves += charged
    result["levels_basis"] = (
        "the pack's ENS target" if lever == "ens_cap" else margin["basis"])
    result["margin_base"] = margin if lever == "reserve_margin" else None
    result["ladder"] = [float(f) for f in st.pack.frontier_ladder]
    result["solves_charged"] = charged
    result["pack_hash"] = st.pack_h
    # The sidecars the front read: the study's snapshot (GK A G6).
    result["sidecar_digests"] = getattr(st, "sidecar_digests", None)
    if st.store is not None:
        st.store["eh_front"] = result
    n_ok = len([p for p in result["points"] if p["status"] == "ok"])
    if result.get("aborted"):
        st.aborted = True
        st.mark("front", "aborted", solves_charged=charged,
                note="front aborted mid-sweep")
    else:
        st.mark("front", "run", solves_charged=charged,
                note=f"{n_ok} of {len(result['points'])} points solved "
                     f"({lever}: {lever_why})")


def _closed_import_links(network, pack) -> list[str]:
    """Import Links the pack closed (p_*_pu → 0, e.g. off_grid)."""
    out = []
    for link in arch.select_import_links(network, pack.import_overlay):
        row = network.links.loc[link]
        pmax = [float(row.get("p_max_pu", 1.0))]
        pmin = [float(row.get("p_min_pu", 0.0))]
        for attr, acc in (("p_max_pu", pmax), ("p_min_pu", pmin)):
            ts = getattr(network.links_t, attr, None)
            if ts is not None and link in getattr(ts, "columns", []):
                acc.extend(float(v) for v in ts[link])
        if max(pmax) <= 0 and min(pmin) >= 0:
            out.append(str(link))
    return out


def _class_a_block(st: _Study, class_b_rows: list[dict], top_n: int) -> dict:
    """Class-A (unit forced-outage) screening of the same fixed plan.

    Master PR #53/#55, added to ``fmea_top`` ALONGSIDE the P12 Class-B
    ranking (merge 2026-09-28): the COPT screening of the hub-side fleet
    ``mc_certify`` samples (zero LP solves). A sampled import Link is ranked
    ONCE — dropped here when the Class-B sweep ranked it, otherwise relabelled
    as the Link (``eh_stages.IMPORT_LINK_RANKING_NOTE``). Never part of the
    section's status: the Link-primary Class-B ranking (decision 14) is.
    """
    def _no(reason: str) -> dict:
        return {"status": "not_established", "reason": reason, "rows": [],
                "top_n": int(top_n), "n_modes": 0, "engine": "copt",
                "solves_charged": 0}

    try:
        _boundary, frozen = _fixed_plan(st)
    except arch.HubBoundaryError as exc:
        return _no(str(exc))
    except Exception as exc:  # noqa: BLE001 — a disclosure, never fatal
        logger.exception("fmea_top class-A screening failed")
        return _no(f"class-A screening failed: {exc}")
    modes = [dict(r) for r in frozen.copt_rows if r.get("failure_mode")]
    b_modes = [{"failure_mode": {**r, "failure_class": "B"}}
               for r in class_b_rows]
    ranked, link_ranking = stages_mod._rank_import_links_once(
        modes + b_modes, frozen.scope)
    modes = [r for r in ranked
             if (r.get("failure_mode") or {}).get("failure_class") != "B"]
    modes.sort(key=lambda r: (
        -float((r.get("failure_mode") or {}).get(
            "criticality_eur_per_year", 0.0) or 0.0),
        str((r.get("failure_mode") or {}).get("mode_id", ""))))
    block = {
        "status": "ok" if modes else "not_established",
        "reason": None if modes else (
            frozen.copt_error or "no class-A mode could be ranked"),
        "rows": [stages_mod._flatten_mode(r, rank=i + 1)
                 for i, r in enumerate(modes[:int(top_n)])],
        "top_n": int(top_n),
        "n_modes": len(modes),
        "engine": "copt",
        "copt_metrics": frozen.copt_metrics,
        "copt_error": frozen.copt_error,
        "copt_fidelity_note": frozen.copt_fidelity_note,
        "scope": frozen.copt_scope,
        "fleet_scope": frozen.scope,
        "import_link_ranking": link_ranking,
        "import_link_ranking_note": (stages_mod.IMPORT_LINK_RANKING_NOTE
                                     if link_ranking else None),
        "solves_charged": 0,
    }
    return block


def _stage_fmea_top(st: _Study) -> None:
    """Top-N Class-B Link failure modes on the pack-applied ENS plan (P12b).

    Frozen at the ens_solve plan on a disposable copy (closing restore
    skipped, Q4). No partial sweep: a partial ranking is misleading, so a
    sweep that does not fit the remaining budget is skipped, not truncated.
    Every frontier point getting its own ranking is deferred (spec §9).

    ``top_n`` is the pack's ``fmea_top_n``. The payload also carries the
    class-A COPT screening of the same plan (``class_a``, zero solves; see
    ``_class_a_block``) — it never decides the section's status.
    """
    from services.adequacy import sweep as sw

    top_n = int(getattr(st.pack, "fmea_top_n", FMEA_TOP_N) or FMEA_TOP_N)

    def _not_established(reason: str, status: str = "skipped",
                         named: dict | None = None) -> None:
        note = f"{FMEA_TOP_LINK_PRIMARY_NOTE}; {reason}"
        st.mark("fmea_top", status, note=note)
        st.sections["fmea_top"] = (
            "not_established",
            {"rows": [], "top_n": top_n, **(named or {}),
             "class_a": _class_a_block(st, [], top_n)}, note)

    fcopy = _private_copy(st.network)
    closed = _closed_import_links(fcopy, st.pack)
    if closed:
        fcopy.remove("Link", closed)
    left_out = sw.class_b_left_out(fcopy)
    named = {"left_out": left_out} if left_out else {}
    try:
        contingencies, refused = sw.class_b_scan(fcopy)
    except sw.SweepBudgetError as exc:
        return _not_established(str(exc), named=named)
    k = len(contingencies)
    # LG-13c (GK A (63) C1): a Link with a refused outage basis is named, never
    # read as "no outage data"; the key and the note only when there is one.
    if refused:
        named["basis_refused"] = refused
    not_swept = sw.not_swept_text(refused, left_out)
    not_swept_note = f". {not_swept}" if not_swept else ""
    if k == 0:
        if not_swept:
            return _not_established(
                f"{sw.NO_LINK_RANKED} {not_swept}", named=named)
        return _not_established(
            "no Class-B-eligible Links (no Link carries occurrence data)")
    examined, not_examined = fmea_links(contingencies, st.remaining())
    needed = st.solves + fmea_solve_cost(k)
    cost = fmea_solve_cost(len(examined))  # frozen base + K; restore skipped
    if cost > st.remaining():
        return _not_established(
            f"not run: the sweep needs {cost} solves and budget_solves leaves "
            f"{st.remaining()} — a partial ranking would mislead", named=named)
    cfg = st.cfg
    commercial = getattr(cfg, "commercial", None)
    if closed and isinstance(commercial, dict) and commercial.get("poc_link") in closed:
        # The copy no longer has the closed PoC Link the commercial config
        # binds to (an island whose normally open tie is its PoC, #313): the
        # sweep ranks reliability on the islanded copy, where the PoC carries
        # nothing, so it solves without the commercial binding.
        cfg = dataclasses.replace(cfg, commercial=None)
    try:
        rows, restore = sw.run_class_b_sweep(
            fcopy, st.lock, cfg, log_queue=st.log_queue,
            stop_event=st.stop_event, only=set(examined), restore_base=False)
    except Exception as exc:  # noqa: BLE001 — degrade like every other stage
        logger.exception("fmea_top sweep failed")
        # A failed frozen base solve is a real LP solve; charge it.
        charged = 1 if "base operational solve failed" in str(exc) else 0
        st.solves += charged
        note = f"{FMEA_TOP_LINK_PRIMARY_NOTE}; sweep failed: {exc}{not_swept_note}"
        st.mark("fmea_top", "failed", note=note, solves_charged=charged)
        # The zero-solve class-A screening does not depend on the sweep
        # (merge review N2): keep it.
        st.sections["fmea_top"] = (
            "not_established",
            {"rows": [], "top_n": top_n, **named,
             "class_a": _class_a_block(st, [], top_n)}, note)
        return
    charged = 1 + len(rows)
    st.solves += charged
    if restore.get("aborted"):
        st.aborted = True
        st.mark("fmea_top", "aborted", solves_charged=charged,
                note="aborted mid-sweep — partial ranking withheld")
        st.sections["fmea_top"] = (
            "not_established",
            {"rows": [], "top_n": top_n, **named,
             "class_a": _class_a_block(st, [], top_n)},
            f"{FMEA_TOP_LINK_PRIMARY_NOTE}; aborted mid-sweep — partial "
            "ranking withheld")
        return
    ranked = sorted(
        (r for r in rows if r.get("failure_mode")),
        key=lambda r: (-float(r["failure_mode"]["criticality_eur_per_year"]),
                       str(r["failure_mode"]["mode_id"])))
    unsolved = [{"id": r["id"], "status": r["status"]}
                for r in rows if not r.get("failure_mode")]
    notes = [FMEA_TOP_LINK_PRIMARY_NOTE]
    if unsolved:
        notes.append("not ranked, because their solve found no result: "
                     + ", ".join(str(u["id"]) for u in unsolved))
    if not_examined:
        notes.append(not_examined_text(not_examined, needed))
    if closed:
        notes.append(f"import Link(s) closed by the pack excluded: {closed}")
    if _vintage_bounds_active(st.network):
        notes.append(
            "multi-period vintage bounds re-expand extendables after the "
            "capacity freeze — this ranking may understate severity")
    class_b_rows = [r["failure_mode"] | {"delta_eue_mwh": r["delta_eue_mwh"]}
                    for r in ranked]
    payload = {
        "rows": class_b_rows[:top_n],
        "top_n": top_n,
        "k_links": k,
        **({"not_examined": not_examined} if not_examined else {}),
        "ranked": len(ranked),
        "unsolved": unsolved,
        "in_metric_scope_counts": {
            "in": sum(1 for r in ranked if r["failure_mode"]["in_metric_scope"]),
            "out": sum(1 for r in ranked
                       if not r["failure_mode"]["in_metric_scope"]),
        },
        "excluded_closed_import_links": closed,
        "basis": "pack_applied_ens_plan",
        "solves_charged": charged,
        "class_a": _class_a_block(st, class_b_rows, top_n),
        **named,
    }
    status = "ok" if ranked else "not_established"
    if not ranked:
        notes.append("no contingency re-solve came back optimal")
    note = "; ".join(notes) + not_swept_note
    st.mark("fmea_top", "run", solves_charged=charged,
            note=f"{len(ranked)} ranked of {k}")
    st.sections["fmea_top"] = (status, payload, note)


def critical_buses(network) -> list[str]:
    """Buses tagged ``eh_critical``."""
    from services.adequacy import critical_load

    marked = critical_load.critical_buses(network)
    return [str(b) for b in network.buses.index if str(b) in marked]


def derive_dtc_config(network, pack: ArchetypePack, *,
                      attribution: str = "bus_aggregate_not_per_load"):
    """Minimal DtcConfig from import Links + ``eh_critical`` bus tags, or
    None when either is missing (shared by the driver and readiness).
    ``attribution`` (P18) lets a caller choose ``per_load`` without writing
    a whole dtc_config; a marked load off the critical buses needs it."""
    from models.energy_hub import DtcConfig
    from services.adequacy import critical_load

    links = arch.select_import_links(network, pack.import_overlay)
    crit = critical_buses(network)
    marked = sorted(critical_load.loads_beside(network))
    if not links or not (crit or marked):
        return None
    return DtcConfig(critical_bus_ids=crit, critical_load_ids=marked,
                     islanding_contingencies=list(links),
                     attribution="per_load" if marked else attribution)


def frontier_point_count(remaining: int, budget_solves: int) -> int:
    """Frontier points the stage may take (plan B8 / R4), before the cap on
    available targets."""
    from services.adequacy.frontier import MAX_FRONTIER_POINTS
    return min(remaining, max(2, math.floor(FRONTIER_BUDGET_SHARE * budget_solves)),
               MAX_FRONTIER_POINTS)


def fmea_links(contingencies: list[dict], remaining: int) -> tuple[list, list]:
    """``(names to examine, names left out)`` of ``sweep.class_b_scan``'s Links.
    All of them where the solves left allow it. Else those that supply
    electricity, as one whole group: a machine of the process leaves the hours
    without electricity as they are. Never a part of either group, since a
    partial ranking would mislead."""
    every = [c["meta"]["name"] for c in contingencies]
    supply = [c["meta"]["name"] for c in contingencies
              if c["meta"]["in_metric_scope"]]
    if fmea_solve_cost(len(every)) <= remaining or not supply \
            or fmea_solve_cost(len(supply)) > remaining:
        return every, []
    return supply, [x for x in every if x not in supply]


def not_examined_text(names: list[str], needed: int) -> str:
    """Which Links ``fmea_links`` left out of the ranking, and what would examine them."""
    from services.adequacy.rare_outages import quoted

    return (f"not examined, because the study has too few calculation steps for them: {quoted(names)}; "
            f"it would need at least {needed}")


def fmea_solve_cost(k_links: int) -> int:
    """Frozen base + K contingencies; the closing restore is skipped on the
    private copy (Q4). Nothing runs when K = 0."""
    return k_links + 1 if k_links else 0


def _derive_dtc_config(st: _Study, error_cls, stage: str):
    """The caller's DtcConfig, else one derived from the network tags."""
    if st.dtc_config is not None:
        return st.dtc_config
    derived = derive_dtc_config(
        st.network, st.pack,
        attribution=st.dtc_attribution or "bus_aggregate_not_per_load")
    if derived is None:
        raise error_cls(
            f"{stage} requested but no import Links / critical buses "
            "resolved; pass dtc_config")
    return derived


def _refusal_classes() -> tuple[type[Exception], ...]:
    """The engines' OWN config refusals (P19–P22 gate): anything else —
    including a numpy/pandas ValueError — is a real error, not a skip."""
    from services.adequacy import archetypes as a
    from services.adequacy import dtc, levers, redundancy
    return (levers.LeverScenarioError, redundancy.RedundancyScenarioError,
            dtc.DtcStressError, dtc.DtcPlanningError, dtc.DtcConfigError,
            a.ArchetypePackError, a.HubBoundaryError)


def readiness_refusal_classes() -> tuple[type[Exception], ...]:
    """The typed refusals whose message ``/results/eh_readiness`` may show:
    the engines' config refusals plus a bad stage list. Any other
    ``ValueError`` is an internal failure and is not echoed."""
    return (*_refusal_classes(), StageSelectionError)


def _stage_exception(st: _Study, stage: str, section: str,
                     exc: Exception) -> None:
    """E2E review m1: ``aborted`` means the user's stop event only.

    An engine's own config refusal (``_refusal_classes``) is ``skipped``
    with its reason; anything else ran and produced no evidence — ``failed``.
    """
    refusal = isinstance(exc, _refusal_classes())
    note = str(exc) if refusal else f"{stage} failed: {exc}"
    st.mark(stage, "skipped" if refusal else "failed", note=note)
    if stage == "dtc_planning" and section in st.sections:
        return          # keep the stress evidence already in the dtc section
    st.sections[section] = ("not_established", None, note)


def _stage_redundancy(st: _Study) -> None:
    from services.adequacy import redundancy as red
    try:
        table = red.compare_redundancy_scenarios(
            st.network, st.cfg, lock=st.lock, stop_event=st.stop_event,
            log_queue=st.log_queue, scenarios=None,
            availability=st.pack.availability, store=st.store,
            pack_hash=st.pack_h, assumptions_hash=_assumptions_hash(st.cfg),
            max_solves=st.remaining(),
        )
        n_attempted = int(table.get("solves_attempted") or 0)
        sec_status, sec_note = red.redundancy_section_status(table)
        st.mark("redundancy", "run", solves_charged=n_attempted,
                note=sec_note or f"{n_attempted} solves")
        st.sections["redundancy"] = (sec_status, table, sec_note)
        if table.get("reserves_note"):
            st.pack_notes.append(f"Redundancy: {table['reserves_note']}")
        st.solves += n_attempted
    except Exception as exc:
        logger.exception("redundancy compare failed")
        _stage_exception(st, "redundancy", "redundancy", exc)


def _stage_levers(st: _Study) -> None:
    from services.adequacy import levers as lev
    pack = st.pack
    try:
        kinds = []
        if pack.levers.storage_duration:
            kinds.append("storage_duration")
        if pack.levers.import_cap:
            kinds.append("import_cap")
        if getattr(pack.levers, "import_energy", False):
            kinds.append("import_energy")
        if not kinds:
            kinds = ["storage_duration"]
        # Primary kind first; merge options if both enabled.
        merged = None
        attempted = 0
        skipped_kinds: list[str] = []
        applicable_kinds: list[str] = []
        budget_exhausted = False
        for kind in kinds:
            if st.budget_solves - st.solves - attempted <= 0:
                budget_exhausted = True
                break
            try:
                table = lev.compare_lever_scenarios(
                    st.network, st.cfg, lock=st.lock, stop_event=st.stop_event,
                    log_queue=st.log_queue, kind=kind, values=None,
                    availability=pack.availability, store=None,
                    pack_hash=st.pack_h,
                    assumptions_hash=_assumptions_hash(st.cfg),
                    max_solves=st.budget_solves - st.solves - attempted,
                )
            except lev.LeverNotApplicable as exc:
                # Soft-skip only asset absence; every other LeverScenarioError
                # (config, unknown kind) fails closed with its message.
                skipped_kinds.append(f"{kind}:{exc}")
                logger.info("lever kind %s not applicable: %s", kind, exc)
                continue
            applicable_kinds.append(kind)
            attempted += int(table.get("solves_attempted") or 0)
            budget_exhausted = (budget_exhausted
                                or bool(table.get("budget_exhausted")))
            if merged is None:
                merged = table
            else:
                merged = {
                    **table,
                    "kind": "+".join(applicable_kinds),
                    "options": list(merged.get("options") or [])
                    + list(table.get("options") or []),
                    "solves_attempted": attempted,
                    "comparable_solved": int(merged.get("comparable_solved") or 0)
                    + int(table.get("comparable_solved") or 0),
                }
        # Always surface soft-skips on the payload (even if store is None or
        # every kind was inapplicable).
        if merged is None:
            merged = {"kind": "+".join(kinds), "options": [],
                      "solves_attempted": 0, "comparable_solved": 0,
                      "aborted": False}
        # template-e2e 22 S3: the base design's cost at the same target, on
        # the same basis as each option's cost_at_target_eur (objective less
        # shed cost), so the reader can reconcile the rows with the base.
        merged = {**merged, "budget_exhausted": budget_exhausted,
                  "base_cost_eur": st.cost_at_target,
                  "reserves_note": lev.reserves_note(
                      merged["options"], [("Base design", st.base_reserves)])}
        if skipped_kinds:
            merged = {**merged, "skipped_kinds": list(skipped_kinds)}
        if st.store is not None:
            st.store["eh_lever_comparison"] = merged
        sec_status, sec_note = lev.levers_section_status(merged)
        if skipped_kinds and not applicable_kinds:
            skip_note = "all lever kinds inapplicable: " + "; ".join(skipped_kinds)
            sec_status, sec_note = "not_established", skip_note
            st.mark("levers", "skipped", note=skip_note)
        else:
            note = sec_note or f"{attempted} solves"
            if skipped_kinds:
                note = f"{note}; soft-skipped " + ", ".join(skipped_kinds)
            st.mark("levers", "run", solves_charged=attempted, note=note)
        st.sections["levers"] = (sec_status, merged, sec_note)
        if merged["reserves_note"]:
            st.pack_notes.append(f"Levers: {merged['reserves_note']}")
        st.solves += attempted
    except Exception as exc:
        logger.exception("lever compare failed")
        _stage_exception(st, "levers", "levers", exc)


def _stage_dtc_stress(st: _Study) -> None:
    from services.adequacy import dtc as dtc_mod
    try:
        cfg_dtc = _derive_dtc_config(st, dtc_mod.DtcStressError, "dtc_stress")
        table = dtc_mod.run_dtc_stress(
            st.network, st.cfg, lock=st.lock, stop_event=st.stop_event,
            log_queue=st.log_queue, dtc=cfg_dtc, store=st.store,
            pack_hash=st.pack_h, assumptions_hash=_assumptions_hash(st.cfg),
            max_solves=st.remaining(),
        )
        n_attempted = int(table.get("solves_attempted") or 0)
        sec_status, sec_note = dtc_mod.dtc_section_status(table)
        st.mark("dtc_stress", "run", solves_charged=n_attempted,
                note=sec_note or f"{n_attempted} solves")
        st.sections["dtc"] = (sec_status, table, sec_note)
        st.solves += n_attempted
    except Exception as exc:
        logger.exception("DtC stress failed")
        _stage_exception(st, "dtc_stress", "dtc", exc)


def _stage_dtc_planning(st: _Study) -> None:
    from services.adequacy import dtc as dtc_mod
    try:
        cfg_dtc = _derive_dtc_config(st, dtc_mod.DtcPlanningError,
                                     "dtc_planning")
        table = dtc_mod.run_dtc_planning(
            st.network, st.cfg, lock=st.lock, stop_event=st.stop_event,
            log_queue=st.log_queue, dtc=cfg_dtc, store=st.store,
            pack_hash=st.pack_h, assumptions_hash=_assumptions_hash(st.cfg),
            max_solves=st.remaining(),
        )
        n_attempted = int(table.get("solves_attempted") or 0)
        sec_status, sec_note = dtc_mod.dtc_planning_section_status(table)
        st.mark("dtc_planning", "run", solves_charged=n_attempted,
                note=sec_note or f"{n_attempted} solves")
        # Merge with an existing dtc stress payload when present.
        prev = st.sections.get("dtc")
        if prev and isinstance(prev[1], dict) \
                and prev[1].get("mode") in ("stress", "stress_fixed_plan"):
            merged = {"mode": "stress+planning", "stress": prev[1],
                      "planning": table,
                      "attribution": table.get("attribution",
                                               "bus_aggregate_not_per_load")}
            st.sections["dtc"] = (sec_status, merged, sec_note)
        else:
            st.sections["dtc"] = (sec_status, table, sec_note)
        st.solves += n_attempted
    except Exception as exc:
        logger.exception("DtC planning failed")
        _stage_exception(st, "dtc_planning", "dtc", exc)


# Executable stages, looked up at call time.
_STAGE_HANDLERS = {
    "apply_pack": _stage_apply_pack,
    "ens_solve": _stage_ens_solve,
    "frontier": _stage_frontier,
    "front": _stage_front,
    "mc_certify": _stage_mc_certify_ranges,
    "fmea_top": _stage_fmea_top,
    "redundancy": _stage_redundancy,
    "levers": _stage_levers,
    "dtc_stress": _stage_dtc_stress,
    "dtc_planning": _stage_dtc_planning,
}


def _run_eh_study(
    network,
    pack: ArchetypePack,
    cfg,
    *,
    lock,
    stop_event: threading.Event,
    log_queue: queue.Queue | None = None,
    stages: Iterable[str] | None = None,
    budget_solves: int = DEFAULT_EH_BUDGET_SOLVES,
    state_update=None,
    store: dict | None = None,
    dtc_config=None,
    dtc_attribution: str | None = None,
    dsr_buses: list[str] | None = None,
    mc_draws: int | None = None,
    mc_seed: int | None = None,
    mc_cov_target: float | None = None,
    on_private_copy=None,
    on_solves=None,
    on_drawing=None,
    on_copy_locked=None,
    source_ctx=None,
    on_sidecars=None,
    request: dict | None = None,
    _cleanup: contextlib.ExitStack,
) -> ReferenceDesignReport:
    """Synchronous EH study driver (HTTP worker: ``eh_study_runner``).

    ``on_copy_locked(live_network)``, when given, runs inside the same hold
    of ``lock`` that makes the private copy, right after the copy and before
    any stage runs (template-e2e 12): the runner captures the
    project's edit counter there, so an edit is in both the copy and the
    revision or in neither. An exception it raises ends the study; the
    store is already cleared by then, as for any study that started (P31 S-1).

    ``on_private_copy(network)``, when given, reads the study's private copy
    right after it is made, outside the shared network lock (the runner
    records the run's assumed inputs from it, template-e2e 08); it must not
    change it.

    ``on_drawing(dict)``, when given, hears where the certification's drawing
    is, its likely end and its limit (``enough_draws.PlanDraws.drew``).
    ``on_solves(n)``, when given, receives the solves charged so far: 0 when
    the study starts, then the new total each time a stage charges solves
    (template-e2e 69: the runner's live "N of M calculation steps"). It runs
    on the study's thread, holding none of the study's locks; it must be
    quick and must not touch the network. An exception from it is logged and
    never changes the study.

    ``request``, when given, is the study request ``pack`` was built from
    (its ``archetype`` and ``pack_overrides``): the sizing section reads the
    grid connection with it, so the import Links are the ones the pack
    picked. Without it the report falls back to the network's own marks
    (template-e2e 61).

    Stages execute in spec decision-18 order (``EH_PIPELINE_STAGES``) from
    the stage table ``_STAGE_HANDLERS``.

    If ``store`` is provided, the finished report is persisted under
    ``eh_reference_design_report`` for ``GET /results/eh_reference_design``,
    and a redundancy stage also writes ``eh_redundancy_comparison`` for
    ``GET /results/eh_redundancy``. Sibling tables from a previous study are
    cleared at start.

    Isolation: the study runs on a private copy of ``network`` and of ``cfg``.
    The pack's ENS target is authoritative for every stage (the report header
    states it), the caller's ``cfg`` is never mutated, and solve side-results
    are never published through ``state_update`` — the foreground results keep
    describing the user's own solve (same rule as frontier ``_restore_base``).
    ``state_update`` is accepted for runner symmetry only.

    ``dsr_buses`` opts buses into the DSR tier for packs with
    ``dsr_opt_in`` (decision 15) through the double-count preflight; the
    preflight's warnings land on the ``apply_pack`` note and ``notes``.

    ``budget_solves`` is a ceiling on LP solves: multi-solve stages receive
    the remaining budget and a stage that would start with none left is
    skipped. Zero-solve stages (``mc_certify``) are never budget-skipped.

    ``mc_draws`` / ``mc_seed`` / ``mc_cov_target`` configure the
    ``mc_certify`` stage (the MC's own draw cap applies).

    Stage list vs ``pack.levers.redundancy`` (P3a binding condition):
    - Explicit ``stages=...`` wins: including ``\"redundancy\"`` runs the
      compare even when ``levers.redundancy`` is False.
    - Default pipeline (``stages is None``): ``redundancy`` is dropped unless
      ``pack.levers.redundancy`` is True. MVP-A packs ship False and therefore
      skip redundancy unless the caller opts in via levers or stages.
    """
    from services.solver_service import SolverConfig

    requested_explicit = validate_stages(stages)
    requested = (requested_explicit if requested_explicit is not None
                 else default_stages_for(pack))
    budget_solves = max(1, min(int(budget_solves), MAX_EH_BUDGET_SOLVES))
    log_queue = log_queue or queue.SimpleQueue()

    if store is not None:
        for key in SIBLING_STORE_KEYS + (report_mod.EH_REPORT_STORE_KEY,):
            store.pop(key, None)
        store["eh_study_solve"] = None

    # Private network: pack overlay + ENS solve never touch the shared one.
    # Copied under the network's lock so an edit in flight cannot tear it;
    # every later read (including the DSR preflight) is of the copy.
    # The copy is this study's alone, so it is read outside the shared lock,
    # and every stage locks it with a lock of its own (template-e2e 12 (b)): a
    # solve holds the lock it is given for its whole build, solve and restore,
    # and handing it the project's mutation lock kept every edit, autosave and
    # delete of the project waiting for the study (30 min on the concentrator).
    # Its solves find their project through a private solving context
    # (template-e2e 59; `private_study`): the sidecar snapshot for
    # `solve_target_context()`'s readers, the study's own cfg (set after the
    # pack patch below), the revision read in the hold, and a transient
    # registry of its own.
    from services.adequacy.private_study import enter_private_study

    stamp: dict = {}

    def _copy_locked(live) -> None:
        # The report's input stamp (template-e2e 52, GK A B1): the live network
        # as the study reads it, in the same hold as the copy and before the pack
        # overlay or any stage changes the copy. Only `source_ctx`'s own network
        # is stamped; anything else would hash a network the study did not read.
        # After the runner's own check, so a study it refuses hashes nothing.
        if on_copy_locked is not None:
            on_copy_locked(live)
        if getattr(source_ctx, "network", None) is live:
            stamp["input"] = report_mod.input_stamp(source_ctx)

    private = enter_private_study(network, lock=lock, source_ctx=source_ctx,
                                  cleanup=_cleanup, on_copy_locked=_copy_locked)
    network, lock, study_ctx = private.network, private.lock, private.ctx
    snap, digests = private.storage_dir, private.digests
    if on_sidecars is not None:
        # The freshness basis: the snapshot's inputs, the campus file by its
        # effective frequency (GK A A1); the front keeps the byte digests.
        on_sidecars(private.basis)
    if on_private_copy is not None:
        on_private_copy(network)
    # Private cfg: the pack target wins for every stage, the session config
    # is left exactly as the user set it.
    cfg = copy.copy(cfg) if cfg is not None else SolverConfig()
    patch, pack_notes = arch.solver_config_patch_with_preflight(
        pack, network=network, dsr_buses=dsr_buses)
    if private.common_cause_note:
        # The report's notes are what the user reads (DC chain 72 1b).
        pack_notes = [*pack_notes, private.common_cause_note]
    if private.maintenance_note:
        # The same for the stored maintenance windows (DC chain 72 2b).
        pack_notes = [*pack_notes, private.maintenance_note]
    for k, v in patch.items():
        try:
            setattr(cfg, k, v)
        except Exception:
            pass
    study_ctx.solver_state["solver_config"] = cfg   # the cfg every stage solves with (G2)
    _cleanup.enter_context(process_uc.one_study(budget_solves))   # RUNTIME-24H-1

    records: list[PipelineStageRecord] = []
    for name in DEFAULT_STAGES:
        if not stage_has_row(name, requested):
            continue  # no row: a study without it reads as before (F4)
        if name not in requested:
            note = None
            if name == "mc_certify" and certification_wanted(pack):
                note = "required by pack but not requested — not_established"
            records.append(PipelineStageRecord(
                stage=name, status="skipped", note=note))  # type: ignore[arg-type]
        else:
            records.append(PipelineStageRecord(stage=name, status="pending"))  # type: ignore[arg-type]

    st = _Study(
        network=network, pack=pack, cfg=cfg, lock=lock, stop_event=stop_event,
        log_queue=log_queue, store=store, dtc_config=dtc_config,
        dtc_attribution=dtc_attribution, storage_dir=snap, sidecar_digests=digests,
        requested=requested, records=records, budget_solves=budget_solves,
        pack_notes=pack_notes,
        common_cause_note=private.common_cause_note,
        maintenance_note=private.maintenance_note,
        critical_load_note=private.critical_load_note,
        # The request the pack came from: the sizing section reads the grid
        # connection with it (issue template-e2e 61).
        request=request,
        # The request's ``mc`` options win; else the pack's ``mc_*`` fields
        # (master PR #53), whose defaults are the P13 study defaults.
        mc_draws=int(mc_draws if mc_draws is not None
                     else getattr(pack, "mc_draws", DEFAULT_MC_DRAWS)),
        mc_seed=int(mc_seed if mc_seed is not None
                    else getattr(pack, "mc_seed", DEFAULT_MC_SEED)),
        mc_cov_target=float(mc_cov_target if mc_cov_target is not None
                            else getattr(pack, "mc_cov_target",
                                         DEFAULT_MC_COV_TARGET)),
        sections={}, solves=0, aborted=False, failed_reason=None,
        undo=lambda: None, pack_h=arch.pack_hash(pack),
        ens_cap=pack.availability.ens_cap_permyriad,
        achieved_ens_permyriad=None, achieved_shed_hours=None,
        cost_at_target=None, base_reserves=None, battery_wear=None, process_plan=None, period_basis=None, valued_to_year=None, adequacy_report=None,
        mc_lole_h=None, certified=None, executed=[], ens_met=None,
        fixed_plan=None, on_solves=on_solves, on_drawing=on_drawing,
    )
    sections = st.sections
    gates_obj = None

    try:
        for stage in EH_PIPELINE_STAGES:
            if stage == "assemble" or st.aborted:
                break
            if stage not in requested:
                continue
            handler = _STAGE_HANDLERS.get(stage)
            if handler is None:
                continue                      # recorded skipped above
            if stage not in REQUIRED_STAGES and st.blocked(stage):
                continue
            if stop_event.is_set():
                st.aborted = True
                st.mark(stage, "aborted", note="study aborted before this stage")
                section = _STAGE_SECTION.get(stage)
                if section is not None:
                    sections.setdefault(section, (
                        "not_established", None,
                        "not reached: study aborted"))
                break
            st.executed.append(stage)
            handler(st)

        if "ens_solve" not in requested:  # unreachable via validate_stages
            for sec in ("target", "cost", "multi_energy"):
                sections.setdefault(sec, ("not_established", None,
                                          "ens_solve not run"))

        if "frontier" not in requested:
            sections.setdefault("frontier", (
                "skipped", None,
                "frontier not requested (default only for strong_grid)"))
        if "fmea_top" not in requested:
            sections.setdefault("fmea_top", (
                "skipped", None,
                FMEA_TOP_LINK_PRIMARY_NOTE + "; stage not requested"))

        if "redundancy" not in requested:
            sections.setdefault(
                "redundancy", ("skipped", None, "redundancy not requested"))
        if "levers" not in requested:
            sections.setdefault("levers", ("skipped", None, "levers not requested"))
        if "dtc_stress" not in requested and "dtc_planning" not in requested:
            sections.setdefault(
                "dtc", ("skipped", None, "dtc_stress/dtc_planning not requested"))
        if "mc_certify" not in requested:
            if certification_wanted(pack):
                sections.setdefault("certification", (
                    "not_established", None,
                    "the pack requires the MC reliability check, but it was not requested"))
            else:
                sections.setdefault("certification", (
                    "skipped", None, "no LOLE target — reliability check not requested"))

        if pack.archetype == "weak_flexible":
            # P9 thin SCR warn-only gate (feasibility flag, not co-opt).
            # Orthogonal to mc_certify: certification has its own section.
            from services.adequacy import scr_gate as scr_gate_mod
            gate_block, gate_status, gate_payload, gate_note = (
                scr_gate_mod.evaluate_network_scr_gate(network))
            sections["gates"] = (gate_status, gate_payload, gate_note)
            if gate_block is not None:
                gates_obj = gate_block
        else:
            sections.setdefault("gates", (
                "skipped", None,
                "SCR gate not required for this archetype (P9 thin slice "
                "is weak_flexible only)"))

        sections.setdefault(
            "tea", ("skipped", None, "TEA not produced (ens_solve did not run)"))
        sections.setdefault("multi_energy", (
            "skipped", None, "multi_energy not produced (ens_solve did not run)"))

        for rec in records:
            if rec.status == "pending" and rec.stage != "assemble":
                reason = (
                    "not reached: study aborted" if st.aborted
                    else f"not run: {st.failed_reason}" if st.failed_reason
                    else "not reached")
                rec.status = "skipped"  # type: ignore[assignment]
                rec.note = reason
                section = _STAGE_SECTION.get(rec.stage)
                if section is not None:
                    sections.setdefault(section, ("not_established", None, reason))

        if "assemble" in requested and not (
                st.aborted and st.adequacy_report is None):
            st.mark("assemble", "run")
        elif "assemble" in requested:
            st.mark("assemble", "aborted", note="no fragments to assemble")

    finally:
        try:
            st.undo()
        except Exception:
            logger.exception("EH pack undo failed")

    tea_obj = None
    tea_sec = sections.get("tea")
    # A block without a figure still says why it has none.
    if tea_sec and tea_sec[0] in ("ok", "not_established") and isinstance(tea_sec[1], dict):
        from models.energy_hub import TeaBlock
        tea_obj = TeaBlock.model_validate(tea_sec[1])

    pipeline = report_mod.pipeline_from_records(
        records, budget_solves=budget_solves, solves_consumed=st.solves,
        aborted=st.aborted)

    from services.adequacy import process_plan as process_plan_mod

    report = report_mod.assemble_reference_design_report(
        archetype=pack.archetype,
        pack_hash=st.pack_h,
        assumptions_hash=_assumptions_hash(cfg),
        section_payloads=sections,
        pipeline=pipeline,
        ens_cap_permyriad=st.ens_cap,
        achieved_ens_permyriad=st.achieved_ens_permyriad,
        achieved_shed_hours=st.achieved_shed_hours,
        mc_lole_h=st.mc_lole_h,
        certified=st.certified,
        cost_at_target_eur=st.cost_at_target,
        battery_wear_eur=st.battery_wear,
        process_plan=st.process_plan,
        period_basis=st.period_basis,
        valued_to_year=st.valued_to_year,
        tea=tea_obj,
        gates=gates_obj,
        notes=[*process_plan_mod.report_notes(st.process_plan, compared=st.solves > 1), *pack_notes],
        input_stamp=stamp.get("input"),
    )
    if store is not None:
        report_mod.store_eh_report(store, report)
    return report


@functools.wraps(_run_eh_study)
def run_eh_study(*args, **kwargs) -> ReferenceDesignReport:
    # The sidecar snapshot and the solving-context binding are undone when the
    # study returns or raises, from anywhere after the copy's hold (te 59 G4).
    with contextlib.ExitStack() as cleanup:
        return _run_eh_study(*args, _cleanup=cleanup, **kwargs)
