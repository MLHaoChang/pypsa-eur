"""Energy Hub study HTTP runner — validation, record, worker, publish.

Thin handlers in ``routers/results.py`` keep mesh refusal and the FastAPI
decorator; this module owns the synchronous 422 set through ``publish_study``.
State is injected so this module never imports ``routers.*``.
"""
from __future__ import annotations

import contextvars as _contextvars
import logging
import math
import queue as _queue
import threading as _threading
import time

from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel as _BaseModel
from pydantic import ConfigDict, Field, ValidationError

from models.energy_hub import (
    DEFAULT_EH_BUDGET_SOLVES,
    MAX_EH_BUDGET_SOLVES,
    ArchetypePack,
    DtcConfig,
    default_off_grid_pack,
    default_strong_grid_pack,
    default_weak_flexible_pack,
)
from services.adequacy import study_rules
from services.adequacy.assumed_ranges import RECORD_KEY, ends_used
from services.adequacy.engine_revision import ENGINE_KEY, ENGINE_REVISION
from services.adequacy.private_study import FRESHNESS_KEY, FRESHNESS_STUDY_BASIS
from services.pypsa_service import PyPSAService

logger = logging.getLogger("pypsa_gui.results")

_PACK_FACTORY = {
    "strong_grid": default_strong_grid_pack,
    "weak_flexible": default_weak_flexible_pack,
    "off_grid": default_off_grid_pack,
}


class EhStudyRequest(_BaseModel):
    """Start an EH reference-design study for one archetype pack.

    The P13 knobs arrive as plain objects and are validated in
    ``start_eh_study`` (not by FastAPI), so the HTTP route and the chat tool
    — which builds this model directly — refuse with the same 422 and the
    same field path.
    """

    archetype: str | None = None
    stages: list[str] | None = None
    budget_solves: int | None = None
    pack_overrides: dict[str, Any] | None = None
    dtc_config: dict[str, Any] | None = None
    # P18: per_load without writing a dtc_config (the panel derives it).
    dtc_attribution: str | None = None
    dsr_buses: list[str] | None = None
    mc: dict[str, Any] | None = None


class LeverOverrides(_BaseModel):
    model_config = ConfigDict(extra="forbid")
    redundancy: bool | None = None
    import_cap: bool | None = None
    storage_duration: bool | None = None
    import_energy: bool | None = None


class PackOverrides(_BaseModel):
    """What a caller may change on the factory pack (plan P13). Anything
    else is refused rather than silently ignored. ``null`` means "keep the
    pack's value" — overrides set, they never clear."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    ens_cap_permyriad: float | None = Field(default=None, gt=0)
    target_lole_h: float | None = Field(default=None, ge=0)
    certification_metric: Literal["mc_lole", "none"] | None = None
    # > 0: a 0 MW cap on a fixed import Link is refused by preflight
    # (link_p_nom_invalid) AFTER the worker starts; an islanded hub is the
    # off_grid archetype, not a weak_flexible cap of zero.
    import_p_nom_mw: float | None = Field(default=None, gt=0)
    # P17: annual energy import budget at the hub (weak_flexible only).
    import_energy_mwh_per_year: float | None = Field(default=None, ge=0)
    mc_certify_required: bool | None = None
    frontier_default: bool | None = None
    dtc_stress_default: bool | None = None
    dtc_planning_default: bool | None = None
    levers: LeverOverrides | None = None


class McOptions(_BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    draws: int | None = Field(default=None, ge=1)
    seed: int | None = Field(default=None, ge=0)
    cov_target: float | None = Field(default=None, gt=0, le=1)


class DtcConfigRequest(_BaseModel):
    """Request-side DtC config: a mistyped key is refused, not ignored."""

    model_config = ConfigDict(extra="forbid")
    critical_bus_ids: list[str] = Field(default_factory=list)
    critical_load_ids: list[str] = Field(default_factory=list)
    islanding_contingencies: list[str] = Field(default_factory=list)
    # P16: opt-in per-Load attribution (spec §10 amendment); no "auto".
    attribution: Literal["bus_aggregate_not_per_load", "per_load"] = (
        "bus_aggregate_not_per_load")


DTC_ATTRIBUTIONS = ("bus_aggregate_not_per_load", "per_load")


def resolve_dtc_attribution(dtc_config: dict | None, attribution: str | None
                            ) -> tuple[dict | None, str | None]:
    """Merge ``dtc_attribution`` onto an explicit dtc_config (P18).

    Refuses an unknown value, and a dtc_config whose OWN attribution says
    otherwise — the report would claim one mode and run the other.
    """
    if attribution is None:
        # The record reports what runs, including an explicit dtc_config's own.
        own = (dtc_config or {}).get("attribution") if dtc_config else None
        return dtc_config, own
    if attribution not in DTC_ATTRIBUTIONS:
        raise HTTPException(
            422, f"dtc_attribution must be one of {list(DTC_ATTRIBUTIONS)}; "
            f"got {attribution!r} (there is no 'auto')")
    if dtc_config is None:
        return None, attribution
    own = dtc_config.get("attribution")
    if own is not None and own != attribution:
        raise HTTPException(
            422, f"dtc_attribution {attribution!r} conflicts with "
            f"dtc_config.attribution {own!r}")
    return {**dtc_config, "attribution": attribution}, attribution


def _validation_422(prefix: str, exc: ValidationError) -> HTTPException:
    parts = []
    for err in exc.errors():
        loc = ".".join(str(x) for x in (prefix, *err.get("loc", ())) if x != "")
        parts.append(f"{loc}: {err.get('msg')}")
    return HTTPException(422, "; ".join(parts))


def apply_pack_overrides(pack: ArchetypePack, overrides: dict | None, *,
                         raise_http: bool = False) -> ArchetypePack:
    """Merge caller overrides onto a factory pack and RE-VALIDATE the result
    (so pack-level rules — e.g. an AvailabilityTarget needs a target — hold
    for the merged pack, not just for each field). ``pack_hash`` follows."""
    if not overrides:
        return pack
    try:
        ov = PackOverrides.model_validate(overrides)
        merged = pack.model_dump(mode="python")
        avail = merged["availability"]
        for key in ("ens_cap_permyriad", "target_lole_h", "certification_metric"):
            val = getattr(ov, key)
            if val is not None:
                avail[key] = val
        if ov.import_p_nom_mw is not None:
            merged["import_overlay"]["import_p_nom_mw"] = ov.import_p_nom_mw
        if ov.import_energy_mwh_per_year is not None:
            merged["import_overlay"]["import_energy_mwh_per_year"] = (
                ov.import_energy_mwh_per_year)
        for key in ("mc_certify_required", "frontier_default",
                    "dtc_stress_default", "dtc_planning_default"):
            val = getattr(ov, key)
            if val is not None:
                merged[key] = val
        if ov.levers is not None:
            for key, val in ov.levers.model_dump(exclude_none=True).items():
                merged["levers"][key] = val
        out = ArchetypePack.model_validate(merged)
    except ValidationError as exc:
        if raise_http:
            raise _validation_422("pack_overrides", exc) from exc
        raise
    # Accepted-then-ignored is refused: the report would claim a parameter
    # the driver never applied (decision 6 / P3c-B1 honesty; P13 gate).
    problems: list[str] = []
    if ov.import_p_nom_mw is not None and out.archetype != "weak_flexible":
        problems.append(
            f"pack_overrides.import_p_nom_mw: only weak_flexible applies an "
            f"import cap; {out.archetype} does not")
    if (ov.import_energy_mwh_per_year is not None
            or (ov.levers is not None and ov.levers.import_energy)) \
            and out.archetype != "weak_flexible":
        problems.append(
            f"pack_overrides.import_energy_mwh_per_year / levers.import_energy: "
            f"only weak_flexible applies an energy import cap; "
            f"{out.archetype} does not")
    if out.archetype == "off_grid" and out.levers.import_cap:
        problems.append(
            "pack_overrides.levers.import_cap: off_grid islands the import "
            "Links, so an import-cap lever is a no-op there")
    a = out.availability
    if a.certification_metric == "none" and (
            a.target_lole_h is not None or out.mc_certify_required):
        problems.append(
            "pack_overrides.certification_metric: 'none' conflicts with the "
            "pack's LOLE target / mc_certify_required, which still check the goal — "
            "overrides cannot clear a target")
    if problems:
        if raise_http:
            raise HTTPException(422, "; ".join(problems))
        raise ValueError("; ".join(problems))
    return out


def normalised_overrides(overrides: dict | None) -> dict | None:
    """The validated overrides as the study used them (None-free)."""
    if not overrides:
        return None
    return PackOverrides.model_validate(overrides).model_dump(
        exclude_none=True) or None


class _StaleImportCap(Exception):
    """``take_revision`` found the connection limit changed since the start
    check (template-e2e 12): the study fails with ``sentence``."""

    def __init__(self, sentence: str):
        super().__init__(sentence)
        self.sentence = sentence


def _stale_import_cap(cap_mw: float, archetype: str, n) -> str | None:
    """The sentence when the network's connection limit is no longer
    ``cap_mw``, the cap the study was started with; None when it still is.
    The caller holds the network lock (template-e2e 02c, GK A 32 D1)."""
    from services import flow_service

    cap = flow_service.import_capacity(n, {"archetype": archetype})
    if cap.study_refusal is not None:
        return (f"The study was asked for on a {cap_mw:.12g} MW connection "
                f"limit, but the network changed before it started: "
                f"{cap.study_refusal} Start the study again.")
    # The rating, as the study's cap is (template-e2e 51, GK A 46 (a)).
    if not _same_mw(cap.rating_mw, cap_mw):
        return (f"The study was asked for on a {cap_mw:.12g} MW connection "
                f"limit, but the network's limit changed to {cap.rating_mw:.12g} MW "
                "before it started. Start the study again.")
    return None


def _validate_dtc_config(raw: dict, n) -> DtcConfig:
    try:
        dtc = DtcConfig.model_validate(
            DtcConfigRequest.model_validate(raw).model_dump())
    except ValidationError as exc:
        raise _validation_422("dtc_config", exc) from exc
    missing = (
        [f"bus {b!r}" for b in dtc.critical_bus_ids if b not in n.buses.index]
        + [f"load {x!r}" for x in dtc.critical_load_ids if x not in n.loads.index]
        + [f"link {x!r}" for x in dtc.islanding_contingencies
           if x not in n.links.index])
    if missing:
        raise HTTPException(
            422, "dtc_config names components not on the network: "
            + ", ".join(missing))
    return dtc


def _same_mw(a: float, b: float) -> bool:
    """Equal connection limits up to float summing: 10.7 + 12.6 MW of links
    is 23.299999999999997 and still 23.3 (GK B 68). 1e-9 relative keeps
    45.000001 against 45 a different value."""
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=0.0)


def _with_network_import_cap(body: EhStudyRequest, archetype: str, n
                             ) -> tuple[EhStudyRequest, ArchetypePack]:
    """``body`` and its pack with ``pack_overrides.import_p_nom_mw`` taken
    from the network ``n`` (`flow_service.import_capacity`, as `run_eh.freeze`
    takes it; template-e2e 02c). 422 with the plain sentence where the
    network fixes no limit, and with both values where an explicit cap is not
    exactly the network's. The caller holds the network lock."""
    overrides = network_import_overrides(body.pack_overrides, archetype, n)
    body = body.model_copy(update={"pack_overrides": overrides})
    return body, apply_pack_overrides(
        _PACK_FACTORY[archetype](), body.pack_overrides, raise_http=True)


def network_import_overrides(pack_overrides: dict | None, archetype: str, n
                             ) -> dict:
    """``pack_overrides`` with ``import_p_nom_mw`` taken from the network
    ``n`` (`flow_service.import_capacity`): the one fill the study
    (`_with_network_import_cap`) and its readiness preview
    (``GET /results/eh_readiness``, template-e2e 02d) both run. 422 with the
    plain sentence where the network fixes no limit, and with both values
    where an explicit cap is not exactly the network's."""
    from services import flow_service

    cap = flow_service.import_capacity(n, {"archetype": archetype})
    if cap.study_refusal is not None:
        raise HTTPException(422, cap.study_refusal)
    overrides = dict(pack_overrides or {})
    asked = overrides.get("import_p_nom_mw")
    # The import Links' rating: the pack writes it back as their p_nom and
    # keeps their p_max_pu, so the limit is derated once (template-e2e 51,
    # GK A 46 (a)). `apply_pack_overrides` validated it: finite > 0, or None.
    if asked is not None and not _same_mw(float(asked), cap.rating_mw):
        raise HTTPException(
            422,
            f"pack_overrides.import_p_nom_mw is {float(asked):.12g} MW but the "
            f"network's connection limit is {cap.rating_mw:.12g} MW: change it on the "
            "network, or leave the import cap out.")
    overrides["import_p_nom_mw"] = cap.rating_mw
    return overrides


class EhStudyLockBusy(Exception):
    """`check_eh_study_start(lock_blocking=False)` found the network lock held
    (a solve or an edit has it): the verdict is deferred, not a refusal."""


def _assumptions_recorder(record: dict, cfg, body, goal_sources: dict):
    """``on_private_copy`` for `run_eh_study`: puts on ``record`` every input
    the run falls back on (template-e2e 08), read from the private copy the
    study solves, with the project's template. A failure leaves the key
    absent ("not recorded"), never an empty list ("none assumed")."""
    from services import network_lengths
    from services.adequacy.island_config import project_island
    from services.adequacy.run_assumptions import (
        fuel_supply_rows, run_assumptions, study_assumptions)
    from services.flow_service import read_template

    project_dir = network_lengths.active_project_dir()
    template = read_template(project_dir) if project_dir is not None else None
    requested = {"site_archetype": body.archetype,
                 "mc_draws": (body.mc or {}).get("draws") if isinstance(body.mc, dict) else None}

    def record_from(network) -> None:
        try:
            rows = fuel_supply_rows(network) + study_assumptions(
                run_assumptions(network, cfg, template, project_island(project_dir)), goal_sources, requested)
        except Exception:
            logger.exception("eh_study: the run's assumed inputs could not be read")
            return
        # Every write to the record holds this lock (see the worker's updates).
        with PyPSAService.get_solver_state_lock():
            record["assumptions"] = rows

    return record_from


# The Solver settings panel's own label for the field (SolverSettings.tsx;
# test_run_assumptions pins the two together), so the refusal names what the
# user sees there.
VOLL_FIELD_LABEL = "Value of Lost Load (VOLL)"


def _with_supply_reach(rows: list, payload) -> list:
    """The recorded assumptions plus what the certification's fleet leaves out
    (E4-38): only the finished study knows the sizes it ran on."""
    from services.adequacy.run_assumptions import supply_reach_rows

    sections = (payload.get("sections") if isinstance(payload, dict) else None) or {}
    cert = (sections.get("certification") or {}).get("payload") or {}
    return [*rows, *supply_reach_rows(cert.get("supply_reach") or ())]


def _solves_publisher(record: dict, study_ctx, key: str = "solves_consumed"):
    """``on_solves`` for one study (template-e2e 69), and ``on_drawing`` with
    ``key="drawing"``: write the live step count onto THIS study's record, and only while it is still the study's
    project's current record (a late call from a replaced study changes
    nothing; #1038). The slot and its lock are the ones captured when the
    study started, never re-resolved from the active project, which a
    project switch mid-study would change. The study calls this holding none
    of its own locks, so the state lock is never taken in reverse order."""
    slot, state_lock = study_ctx.solver_state, study_ctx.solver_state_lock

    def publish(value) -> None:
        with state_lock:
            if slot.get("eh_study") is record:
                record[key] = value

    return publish


def voll_refusal(study: str) -> str:
    """The refusal every study that needs VOLL > 0 gives at VOLL 0, in one form:
    the panel's label, what it would run, where to set it (RAW-NAMES-1)."""
    return (f"{VOLL_FIELD_LABEL}: must be above 0 to run {study}. "
            "Set it in Solver settings.")


VOLL_REFUSAL = voll_refusal("the reliability study")


def _save_study_solve(record: dict, study_ctx, solver_state: dict, lock) -> None:
    """Save the finished study's held solve beside the project (owner decision DC-STUDY-RUN-1, DC
    coherence 04): the grid checks read a saved network file. Only for a saved project and only
    while nothing was edited since the study started (`study_solve.write_file`). A failure is kept
    on the run record as `solve_file_error`, which the readers say; the study stays readable."""
    from services import study_solve
    from services.pypsa_service import PyPSAService

    held = solver_state.get(study_solve.KEY) if solver_state is not None else None
    project_dir = getattr(study_ctx, "storage_dir", None)
    if not isinstance(held, dict) or not project_dir:
        # An unsaved project, or no solve held: nothing to save; the readers say so.
        record["solve_file"] = "not_saved" if isinstance(held, dict) else "no_solve"
        return
    try:
        outcome = study_solve.write_file(project_dir, record, held, lock=lock,
                                         io_lock=PyPSAService.get_netcdf_io_lock())
    except Exception as exc:  # noqa: BLE001 — surfaced on the record, never silent (GK B R3)
        logger.exception("eh_study: the study solve could not be saved")
        outcome, error = "failed", str(exc) or type(exc).__name__
    else:
        error = None
    with PyPSAService.get_solver_state_lock():
        record["solve_file"] = outcome
        record["solve_file_error"] = error


def check_eh_study_start(body: EhStudyRequest | None, *, solver_state: dict,
                         lock_blocking: bool = True) -> dict:
    """Every refusal `POST /results/eh_study` makes before its worker exists
    (P13), as one function: an `HTTPException(422)` names the refusal, and a
    pass returns what the worker needs. `start_eh_study` calls it first; the
    project flow (`services/flow_service.py`) calls it to state the same verdict
    without starting anything. Takes the network lock briefly (component names
    and the energy-cap orientation are read from the live network); with
    ``lock_blocking=False`` (the polled flow) a held lock raises
    `EhStudyLockBusy` instead of waiting."""
    body = body or EhStudyRequest()
    # A missing site location blocks every run kind (TEMPLATE-GAPS-1 Q1 a); the
    # flow says it once, as its own `site_location_missing` item.
    from services import site_location
    _no_location = site_location.active_refusal()
    if _no_location:
        raise HTTPException(422, _no_location)
    # W3b-R: each goal field the request omits (site type, LOLE, ENS, draws)
    # is the project's one stored goal.
    from services.reliability_goal import active_goal, eh_request_with_goal
    body, goal_sources = eh_request_with_goal(body, active_goal(solver_state))
    archetype = body.archetype
    if archetype not in _PACK_FACTORY:
        raise HTTPException(
            422,
            f"unknown archetype {archetype!r}; expected one of "
            f"{', '.join(_PACK_FACTORY)}")

    budget = body.budget_solves
    if budget is None:
        budget = DEFAULT_EH_BUDGET_SOLVES
    try:
        budget = int(budget)
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "budget_solves must be an integer") from exc
    if not (1 <= budget <= MAX_EH_BUDGET_SOLVES):
        raise HTTPException(
            422,
            f"budget_solves must be between 1 and {MAX_EH_BUDGET_SOLVES}; "
            f"got {budget}")

    from services.adequacy import mc as _mc

    stages = body.stages
    if stages is not None:
        from services.adequacy.eh_study import validate_stages
        try:
            stages = list(validate_stages(stages))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    cfg = solver_state.get("solver_config")
    if cfg is None:
        raise HTTPException(422, "solver settings are not configured")

    n = PyPSAService.get_network()
    if n is None:
        raise HTTPException(422, "no network is loaded")
    lock = PyPSAService.get_lock()

    # P13: every refusal happens HERE, before the worker exists.
    pack = apply_pack_overrides(
        _PACK_FACTORY[archetype](), body.pack_overrides, raise_http=True)
    raw_dtc, dtc_attribution = resolve_dtc_attribution(
        body.dtc_config, body.dtc_attribution)
    # Component names are read from the live network.
    if not lock.acquire(blocking=lock_blocking):
        raise EhStudyLockBusy()
    try:
        if pack.import_overlay.import_p_nom_mw is not None:
            # template-e2e 02c (GK B (63), (64)): a weak-grid study's import
            # cap is the network's connection limit, filled here under the
            # lock before the pack the worker runs is built; never the pack's
            # constant. `import_capacity` takes no PyPSAService lock (pinned
            # in tests/test_eh_study_import_cap.py).
            body, pack = _with_network_import_cap(body, archetype, n)
        dtc_config = (_validate_dtc_config(raw_dtc, n)
                      if raw_dtc is not None else None)
        bus_names = set(map(str, n.buses.index))
        # P17: an energy cap that cannot be oriented / metered refuses here,
        # not inside the worker (the driver patches its cfg before stage 1).
        from services.adequacy import archetypes as _arch
        try:
            _arch.import_energy_patch(n, pack)
        except _arch.ArchetypePackError as exc:
            raise HTTPException(422, str(exc)) from exc
        # E4-52: the certification would drop such a load without a word.
        from services.adequacy.eh_study import default_stages_for
        asked = default_stages_for(pack) if stages is None else stages
        if {"mc_certify", "fmea_top", "front"} & set(asked) and (
                refusal := _arch.unconnected_refusal(n)):
            raise HTTPException(422, refusal)
        # template-e2e 21: the MC's weights, for the runs check below.
        from services.adequacy.eh_study import draws_short_for, resolution_weight
        weight = resolution_weight(n)
    finally:
        lock.release()
    dsr_buses = None
    if body.dsr_buses is not None:
        dsr_buses = list(dict.fromkeys(str(b) for b in body.dsr_buses))
        if not pack.dsr_opt_in:
            raise HTTPException(
                422, f"dsr_buses only apply to packs with dsr_opt_in "
                f"(weak_flexible); {archetype!r} does not opt into DSR")
        unknown = [b for b in dsr_buses if b not in bus_names]
        if unknown:
            raise HTTPException(
                422, f"dsr_buses names buses not on the network: {unknown}")
    try:
        mc_opts = McOptions.model_validate(body.mc or {})
    except ValidationError as exc:
        raise _validation_422("mc", exc) from exc
    if mc_opts.draws is not None and mc_opts.draws > _mc.MAX_DRAWS:
        raise HTTPException(
            422, f"mc.draws must be at most {_mc.MAX_DRAWS} (the MC draw cap); "
            f"got {mc_opts.draws}")
    # template-e2e 21: a goal no draw count up to the cap resolves refuses here,
    # before the run; readiness files it on the runs field and blocks Run.
    if stages is None or "mc_certify" in stages:
        short = draws_short_for(weight, pack, mc_opts.draws)
        if short is not None:
            from services.adequacy.campaign import unsupported_scope
            refusal = unsupported_scope(short)
            refusal.detail["field"] = "mc_draws"
            raise refusal
    mc_kwargs = {k: v for k, v in (("mc_draws", mc_opts.draws),
                                   ("mc_seed", mc_opts.seed),
                                   ("mc_cov_target", mc_opts.cov_target))
                 if v is not None}
    # Template-e2e 06: the frontier and stress stages price unserved energy,
    # so a missing VOLL is refused — the API and assistant path — as the Run
    # button refuses it, never run as 0.0. Last, after the request's own
    # checks, so a malformed request is told what is wrong with it first.
    from services.adequacy.run_assumptions import voll_is_set
    if not voll_is_set(cfg):
        from services.adequacy.campaign import unsupported_scope
        refusal = unsupported_scope(VOLL_REFUSAL)
        # Typed, so readiness points the refusal at its field without reading the text.
        refusal.detail["field"] = "voll"
        raise refusal
    return {"body": body, "archetype": archetype, "budget": budget, "stages": stages,
            "goal_sources": goal_sources,
            "cfg": cfg, "n": n, "lock": lock, "pack": pack, "raw_dtc": raw_dtc,
            "dtc_attribution": dtc_attribution, "dtc_config": dtc_config,
            "dsr_buses": dsr_buses, "mc_kwargs": mc_kwargs}


def start_eh_study(
    body: EhStudyRequest | None,
    *,
    solver_state: dict,
    state_update,
    publish_study,
):
    """
    Start the Energy Hub reference-design study in a worker thread.

    ASYNCHRONOUS BY CONSTRUCTION: pack apply + ENS solve (+ optional
    redundancy / levers / DtC stages) must never block a request. 409 while
    another study or a foreground solve is running (mesh refuse is the
    caller's job; this publishes under the claim).
    """
    from services import study_solve
    from services.adequacy.eh_study import run_eh_study

    # P13: every refusal happens here, before the worker exists.
    plan = check_eh_study_start(body, solver_state=solver_state)
    body, archetype, budget, stages = (plan["body"], plan["archetype"],
                                       plan["budget"], plan["stages"])
    cfg, n, lock, pack = plan["cfg"], plan["n"], plan["lock"], plan["pack"]
    raw_dtc, dtc_attribution = plan["raw_dtc"], plan["dtc_attribution"]
    dtc_config, dsr_buses = plan["dtc_config"], plan["dsr_buses"]
    mc_kwargs = plan["mc_kwargs"]

    stop_event = _threading.Event()
    log_queue: _queue.SimpleQueue = _queue.SimpleQueue()
    record: dict = {
        "status": "running",
        "study": "eh_study",
        # E4-02 / E4-03: which correction of the Monte Carlo made its figures.
        ENGINE_KEY: ENGINE_REVISION,
        # The ends of every machine class the study's network used; an update
        # that changes one puts the study out of date (``outdated``).
        RECORD_KEY: {},
        "archetype": archetype,
        "stages": list(stages) if stages is not None else None,
        "budget_solves": budget,
        # Template-e2e 69: solves charged so far, live while the study runs
        # (the report is None until it ends). Present from the start, so a
        # live update only overwrites this key and never adds one to the
        # record the GET copies without a lock.
        "solves_consumed": 0,
        # E4-32: how far the certification has drawn (``enough_draws``).
        "drawing": None,
        "pack_overrides": normalised_overrides(body.pack_overrides),
        "dtc_attribution": dtc_attribution,
        # Where each goal field came from: stored / template / default / override.
        "goal_sources": plan["goal_sources"],
        # The rest of the request (P19–P22 gate): a re-run built from this
        # record must not silently drop the user's MC / DSR / DtC choices.
        "mc": dict(body.mc) if body.mc else None,
        "dsr_buses": list(dsr_buses) if dsr_buses else None,
        "dtc_config": dict(raw_dtc) if raw_dtc else None,
        "report": None,
        "error": None,
        "started_at": time.time(),
        "finished_at": None,
        # P33b 10b: the project's edit counter when the study STARTED —
        # captured in the worker below, then again in the hold of the ctx
        # lock that copies the network (`take_revision`, template-e2e 12).
        # `edited_since_study` compares against it.
        "network_revision": None,
        # template-e2e 59 (GK A G1): the project dir and the digests of the
        # solve sidecars the study read (its private snapshot, taken in the
        # copy's hold); `edited_since` reads a later sidecar change as stale
        # and a missing basis as unknown.
        "project_dir": None,
        "sidecar_digests": None,
        # template-e2e 59 (2): the marker every study record carrying that
        # basis has (the EH study's own rule, a record with a "report", stays).
        FRESHNESS_KEY: FRESHNESS_STUDY_BASIS,
        **study_rules.mark(),
        "thread": None,
        "stop_event": stop_event,
    }
    from services import dirty_state
    study_ctx = PyPSAService.get_active_context()
    record["project_dir"] = getattr(study_ctx, "storage_dir", None)

    # The project's template is read here, on the request thread, for the
    # project this request started on.
    record_assumptions = _assumptions_recorder(record, cfg, body, plan["goal_sources"])
    publish_solves = _solves_publisher(record, study_ctx)
    from services.study_chain.study_record import StudyRecord
    chain_record = StudyRecord(study_ctx, record)
    publish_drawing = _solves_publisher(record, study_ctx, "drawing")

    cap_mw = pack.import_overlay.import_p_nom_mw

    def take_revision(live) -> None:
        """``on_copy_locked``: runs in the hold that copies the network
        (template-e2e 12), so an edit is in both the copy and the revision or
        in neither. The mutation lock is held here: no ``lock=``."""
        dirty_state.capture(record, study_ctx)
        from services.adequacy import planned_stops

        record["planned_stops_read"] = planned_stops.read_now(live, record["project_dir"])
        record[RECORD_KEY] = ends_used(live)
        chain_record.read_inputs()
        if cap_mw is not None:
            # template-e2e 02c (GK A 32 D1): the cap is read again in the
            # hold the revision is captured in; any later edit is counted.
            stale = _stale_import_cap(cap_mw, archetype, live)
            if stale is not None:
                raise _StaleImportCap(stale)

    def read_private_copy(network) -> None:
        record_assumptions(network)
        chain_record.keep_network(network)

    def keep_sidecars(digests) -> None:
        """``on_sidecars``: the digests of the sidecars the study snapshotted,
        the basis `edited_since` reads a later sidecar change against."""
        with PyPSAService.get_solver_state_lock():
            record["sidecar_digests"] = digests

    def fail(error: str) -> None:
        with PyPSAService.get_solver_state_lock():
            record.update(status="failed", report=None,
                          error=error, finished_at=time.time())

    def worker():
        try:
            # ★ Here, not on the request thread nor in `run_eh_study`: see `dirty_state.capture`.
            # `take_revision` takes it again in the copy's hold (template-e2e
            # 12); this first capture keeps a revision on a record whose
            # study stops before its copy.
            if cap_mw is None:
                dirty_state.capture(record, study_ctx, lock=lock)
            else:
                # template-e2e 02c (GK A 32 D1): an edit between the start
                # check and here would run a stale cap that `edited_since`
                # cannot see, so the limit is read again under the lock the
                # revision is captured under; any later edit is counted.
                with lock:
                    dirty_state.capture(record, study_ctx)
                    stale = _stale_import_cap(cap_mw, archetype, n)
                if stale is not None:
                    chain_record.write("failed")
                    fail(stale)
                    return
            report = run_eh_study(
                n,
                pack,
                cfg,
                lock=lock,
                stop_event=stop_event,
                log_queue=log_queue,
                stages=stages,
                budget_solves=budget,
                state_update=state_update,
                store=solver_state,
                dtc_config=dtc_config,
                dtc_attribution=dtc_attribution,
                dsr_buses=dsr_buses,
                on_private_copy=read_private_copy,
                on_solves=publish_solves,
                on_drawing=publish_drawing,
                on_copy_locked=take_revision,
                source_ctx=study_ctx,
                on_sidecars=keep_sidecars,
                # Only what the pack is built from (`flow_service._pack_for`):
                # the sizing section's connection reads it (template-e2e 61).
                request={"archetype": archetype,
                         "pack_overrides": body.pack_overrides},
                **mc_kwargs,
            )
            pipeline = getattr(report, "pipeline", None)
            aborted = bool(getattr(pipeline, "aborted", False))
            # A stage that ran and produced no evidence (infeasible ENS
            # solve) is a FAILED study with a partial report — not an abort
            # the user asked for.
            failed = [
                rec for rec in (getattr(pipeline, "stages", None) or [])
                if getattr(rec, "status", None) == "failed"
            ]
            payload = (report.model_dump(mode="json")
                       if hasattr(report, "model_dump") else report)
            if aborted or stop_event.is_set():
                status, error = "aborted", None
            elif failed:
                status = "failed"
                error = "; ".join(rec.note or rec.stage for rec in failed)
            else:
                status, error = "done", None
            consumed = getattr(pipeline, "solves_consumed", None)
            if status == "done":
                # Before the record reads done, so no reader sees a done study without its file.
                _save_study_solve(record, study_ctx, solver_state, lock)
            chain_record.write(status, payload, study_solve.network_of(solver_state, record))
            with PyPSAService.get_solver_state_lock():
                if isinstance(consumed, int):
                    # The report is the authority: the finished record agrees
                    # with it even if a live update was missed.
                    record["solves_consumed"] = consumed
                if "assumptions" in record:
                    record["assumptions"] = _with_supply_reach(record["assumptions"], payload)
                record.update(
                    status=status,
                    report=payload,
                    error=error,
                    finished_at=time.time(),
                    drawing=None,
                )
        except _StaleImportCap as exc:
            chain_record.write("failed")
            fail(exc.sentence)
        except Exception as exc:  # noqa: BLE001
            logger.exception("eh_study worker failed")
            chain_record.write("failed")
            with PyPSAService.get_solver_state_lock():
                record.update(
                    status="failed",
                    report=None,
                    error=str(exc),
                    finished_at=time.time(),
                )

    _ctx = _contextvars.copy_context()
    t = _threading.Thread(
        target=lambda: _ctx.run(worker), daemon=True, name="adequacy-eh-study")
    record["thread"] = t
    publish_study("eh_study", record, t)
    return {
        "status": "running",
        "study": "eh_study",
        "archetype": archetype,
        "budget_solves": budget,
        "goal_sources": plan["goal_sources"],
        # Study harness 07 B2 (F3): this call's own record, as published above.
        "started_at": record["started_at"],
    }
