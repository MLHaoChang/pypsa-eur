"""Sequential-MC study HTTP runner — validation, snapshot, worker, publish.

Lifted from ``routers/results.py`` (MC study router lift). The route handler
keeps mesh refusal and the FastAPI decorator; this module owns the
synchronous 422/404 set through ``publish_study``. State is injected so this
module never imports ``routers.*``.
"""
from __future__ import annotations

import contextvars as _contextvars
import logging
import threading as _threading

from fastapi import HTTPException
from pydantic import BaseModel as _BaseModel

from models.schemas import Finite as _Finite
from services.pypsa_service import PyPSAService
from services.adequacy import critical_load_gate
from services.adequacy import study_rules
from services.adequacy.demand import with_loads_off
from services.adequacy.private_study import (
    FRESHNESS_KEY,
    FRESHNESS_STUDY_BASIS,
    write_if_current,
)

logger = logging.getLogger("pypsa_gui.results")

# The study slot this runner publishes its record under (K3).
KEY = "mc"


class McElccAsset(_BaseModel):
    # ``kind`` is a plain str rather than a Literal: the authoritative kind
    # list lives in services/adequacy/elcc.py, and duplicating it in a pydantic
    # Literal here would fork it — the day a fourth kind lands, the route would
    # reject it with a schema error that names no asset. An unknown kind still
    # ends up a 422, raised by the resolver that owns the list.
    kind: str
    name: str


class McRequest(_BaseModel):
    # All optional: the bare POST is the useful default (a headline LOLE/EUE
    # with no ELCC study), and every field below has an engine-side default
    # that this route must not fork.
    draws: int | None = None
    seed: int | None = None
    cov_target: _Finite | None = None
    elcc_assets: list[McElccAsset] | None = None
    # Phase 12c: price the whole profile-bearing fleet as one portfolio, per
    # period, beside the reserve margin's own credit for the same group. A
    # boolean, not a pseudo-asset: the row must never land in `elcc` (a
    # consumer summing that list would double-count), and the population is
    # the engines' to derive, not the caller's to name.
    elcc_portfolio: bool | None = None


def start_mc(
    body: McRequest | None,
    *,
    solver_state: dict,
    publish_study,
):
    """
    Start a sequential-MC adequacy study — optionally with an ELCC table —
    in a worker thread (spec §4).

    ASYNCHRONOUS BY CONSTRUCTION, not as an optimisation: a ten-asset ELCC
    run is a baseline plus ~10 bisected MC evaluations per asset, i.e. minutes
    of arithmetic. Running it inline would hold a request open long past every
    proxy and browser timeout, and would block the event loop for the whole
    process while doing it.

    Unlike the frontier and the class-B/C sweep this engine SOLVES NOTHING and
    never mutates the network, so it does NOT require a VoLL (spec §4): its
    metrics are hours and MWh, not euros. It is still in the mutual-exclusion
    mesh — the snapshot it takes must not be a half-mutated network, and the
    sweep/frontier re-solve the one it is reading.

    Validation is deliberately SYNCHRONOUS wherever it is cheap: an empty
    fleet, an inconsistent (q, MTTR) pair and an unknown ELCC asset are all
    knowable from the snapshot alone, and a user who typed a wrong asset name
    must learn that now rather than after seven minutes of spinner. The
    in-thread KeyError/ValueError mapping stays as belt-and-braces for the
    cases only the run can discover.
    """
    import time

    from services.adequacy.elcc import (
        MAX_ELCC_ASSETS,
        elcc_for_asset,
    )
    # Private on purpose: it is the ONE place asset-kind resolution lives, and
    # re-implementing the name lookup here to keep the import public would fork
    # the very mapping (kind → removal semantics) the 404/422 split depends on.
    from services.adequacy.elcc import _resolve as _resolve_elcc_asset
    from services.adequacy.enough_draws import MAX_LOOP_DRAWS
    from services.adequacy.mc import (
        MAX_DRAWS,
        mc_warning,
        BatchStopped,
        transition_probs,
    )

    # W3b-R: omitted draws are the project's one stored goal.
    from services.reliability_goal import active_goal, goal_sources as _sources
    goal = active_goal(solver_state)
    draws = getattr(body, "draws", None)
    goal_sources = {"mc_draws": _sources(goal, {"mc_draws"} if draws is not None else set())["mc_draws"],
                    "target_lole_h": goal["target_lole_h"]["source"]}
    draws = goal["mc_draws"]["value"] if draws is None else int(draws)
    if draws < 1:
        raise HTTPException(422, "draws must be a positive number of samples")
    if draws > MAX_DRAWS:
        # A product cap, not a numerical one: the benchmark harness runs far
        # deeper budgets by calling the engine directly (spec §7).
        raise HTTPException(
            422,
            f"draws={draws} exceeds {MAX_DRAWS}, the most for the first look: "
            f"the study draws on by itself, up to {MAX_LOOP_DRAWS:,}, until the "
            "goal is decided")
    seed = getattr(body, "seed", None)
    seed = 0 if seed is None else int(seed)
    cov_target = getattr(body, "cov_target", None)
    cov_target = 0.05 if cov_target is None else float(cov_target)

    assets = [(a.kind, a.name) for a in (getattr(body, "elcc_assets", None) or [])]
    want_portfolio = bool(getattr(body, "elcc_portfolio", None) or False)
    if len(assets) > MAX_ELCC_ASSETS:
        raise HTTPException(
            422,
            f"{len(assets)} ELCC assets requested; the cap is "
            f"{MAX_ELCC_ASSETS} (each asset costs a baseline plus ~10 full "
            "MC evaluations)")

    # The ONE snapshot, taken under the mutation lock (spec §1). Everything
    # after this line — validation and the worker alike — reads plain arrays,
    # so the network is free the moment the lock is released.
    from services.adequacy.activity import activity_summary as _activity_summary

    from services import dirty_state, study_solve
    from services.adequacy import range_certificate, site_shortfall
    from services.adequacy.eh_stages import read_plan
    from services.adequacy.joint_ends import frozen_with, sides
    from services.adequacy.link_supply import loop_scope

    def snapshot(pair):
        # dc-expert 02 (GK A M1, M2): everything the run takes from the network
        # or its solve, from the one solve the COPT stands on. `read_pair` may
        # call this twice, so it only reads and returns.
        n = pair.network
        population = None
        snapshot_fp = None
        margin_payload = margin_missing = None
        vre_names = [nm for kind, nm in assets if kind == "vre"]
        # Walkthrough asset-investment 01: the goal's LOLE on this horizon,
        # by the loops' one conversion, for the verdict the result carries.
        # A goal nobody set is the site type's ASSUMED one: the MC judges
        # against it and says so (`target_source`), GK A 30 A2.
        from services.adequacy.metrics import horizon_years
        from services.reliability_goal import assumed_lole, loop_goal
        mc_goal = goal
        if assumed_lole(goal) is not None:
            mc_goal = {**goal, "target_lole_h": {
                "value": assumed_lole(goal), "source": goal["target_lole_h"]["source"]}}
        target_horizon = loop_goal(body, mc_goal, float(horizon_years(n)))[0]
        # Walkthrough 07: an ELCC vre row's `nameplate_mw` is its PEAK
        # must-take output (the bracket the bisection prices); the installed
        # capacity rides beside the rows so the table can state both.
        installed = {nm: _installed(n, nm) for nm in vre_names}
        # Adequacy loops 03: the study samples the loops' fleet
        # (`link_supply`): split at a trusted import Link, the hub side is
        # the fleet and the demand, the Link a sampled unit; the grid side is
        # not netted as must-take on a copper plate. E4-13: it is an area of its
        # own with its outages, and the feeders of loads that must stay on are
        # counted, as the energy hub study reads them.
        from services.adequacy.island_config import project_island
        from services.adequacy.link_supply import (
            fleet_side,
            grid_side_assets,
            grid_side_refusal,
        )
        try:
            scope = loop_scope(n)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        side = fleet_side(n, scope)
        grid_side = grid_side_assets(n, scope)
        for kind, nm in assets:
            _why = grid_side_refusal(n, scope, kind, nm)
            if _why is not None:
                raise HTTPException(422, _why)
        if want_portfolio:
            # The portfolio's must-take half needs its profiles PRESERVED in
            # the snapshot (`snapshot_inputs` keeps only the names it is
            # asked for): every must-take whose column is informative.
            from services.adequacy.copt import (
                must_take_generators,
                series_is_informative,
            )
            pmp = getattr(getattr(side, "generators_t", None), "p_max_pu", None)
            for nm in must_take_generators(side):
                if (nm not in vre_names and pmp is not None
                        and nm in getattr(pmp, "columns", [])
                        and series_is_informative(pmp[nm])):
                    vre_names.append(nm)
        try:
            island = project_island(project_dir)
            site, hub = read_plan(
                n, scope, side=side, vre_assets=vre_names,
                cfg=pair.cfg, island=island)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        inputs = site.mc_inputs
        # DC chain 72: the project's common-cause groups, applied to the
        # fleet before anything else reads it; the bytes read are the run's
        # RAM-input basis, so an edit after this reads the run stale.
        inputs, common_cause_block, ram_inputs_basis = _common_cause(
            n, inputs, project_dir)
        # DC chain 72 PR 2a: and its maintenance windows, from the same hold
        # (the frozen basis): each on a fleet unit is that unit's planned
        # outage; their bytes join the basis only when the file is there.
        inputs, maintenance_block, ram_inputs_basis = _maintenance(
            n, inputs, project_dir, ram_inputs_basis,
            capacity_credit=bool(assets) or want_portfolio)
        site = site_shortfall.with_fleet(site, inputs)
        # What is on an assumed range is read again at its other ends, from a
        # copy of this network, with the files of this hold.
        from services.adequacy.range_text import not_counted, without_data

        ranged, alike = range_certificate.site_ranges(n, site)
        no_data = without_data(side, storage=inputs.storage)
        load_note = critical_load_gate.short_note(project_dir)  # E6-04
        uncounted = not_counted(
            n, buses=set(side.buses.index), storage=inputs.storage, cfg=pair.cfg,
            grids=sides(site)[1:],
            gas_counted=_on_a_gas_group(project_dir, common_cause_block))
        several = any(u.joint for x in sides(site) for u in x.units)
        copied = n.copy() if ranged or several else None
        fleet_with = _ram_steps(n, project_dir) if ranged or several else None
        # Phase 12d: computed HERE, from the network, under the lock — the
        # worker never touches `n` (plan A9), and the must-take half of the
        # disclosure is not in the fleet (shipped-code review, finding 1).
        # Read off the fleet's own network (the hub side when split).
        activity_block = _activity_summary(side, inputs.periods)
        # Grid-to-process ticket 08b: the sequential MC samples the trusted
        # import Links and the credited firm backup (adequacy loops 03); it
        # samples no process Link and no withheld converter, so it cannot say
        # what a process outage costs in tonnes.
        from services.solver.process_uc import process_mask
        has_process = bool(len(n.links)) and bool(process_mask(n.links).any())
        if want_portfolio:
            # Everything the worker needs from the NETWORK and from request-
            # scoped state is captured here (plan 12c v3.1 A9): the
            # population with the engines' capacity rule, the fingerprint the
            # margin payload is checked against, and that payload itself —
            # the worker never touches `solver_state` or `n`.
            import copy as _copy

            from services.adequacy.portfolio import (
                network_fingerprint,
                portfolio_population,
            )
            population = portfolio_population(side, inputs)
            snapshot_fp = network_fingerprint(n)
            margin_payload = _copy.deepcopy(pair.state.get("last_reserve_margin"))
            if margin_payload is None and study_ctx.solver_state.get("last_reserve_margin"):
                margin_missing = (
                    "The project's last reserve margin was calculated for another solve than the "
                    "one this run measures. There is nothing to compare the portfolio credit with, "
                    "so the ELCC rows stand alone.")
        return (study_solve.solve_name(pair.state), pair.left_out, mc_goal, target_horizon, installed,
                grid_side, inputs, common_cause_block, ram_inputs_basis, maintenance_block,
                activity_block, has_process, population, snapshot_fp, margin_payload,
                margin_missing, site, hub, scope, copied, pair.cfg, island,
                ranged, alike, no_data, uncounted, several, fleet_with, load_note)

    with PyPSAService.get_lock():
        # STUDY-GATE-1 (issue 48): the gate reads the project's network inside
        # the hold the snapshot is taken in; the worker only reads the arrays.
        from services import site_location
        from services.network_lengths import active_project_dir

        study_ctx = PyPSAService.get_active_context()
        project_dir = getattr(study_ctx, "storage_dir", None)
        n = PyPSAService.get_network()
        _no_location = site_location.refusal(n, active_project_dir())
        if _no_location:
            raise HTTPException(422, _no_location)
        # LC-37: the edit counter of the network this snapshot reads, as the
        # EH study keeps it; `edited_since_study` compares it.
        network_revision = dirty_state.revision()
        # template-e2e 59 (2): and the solve sidecars this network goes with,
        # snapshotted in the same hold, as the freshness basis the record
        # carries (`study_state.edited_since`); the snapshot itself is not
        # needed past the hold.
        sidecar_basis = _sidecar_basis(project_dir)
        (solve_source, left_out, mc_goal, target_horizon, installed, grid_side, inputs,
         common_cause_block, ram_inputs_basis, maintenance_block, activity_block,
         has_process, population, snapshot_fp, margin_payload,
         margin_missing, site, hub, scope, copied, solver_config, island,
         ranged, alike, no_data, uncounted, several, fleet_with,
         load_note) = study_solve.read_pair(study_ctx, snapshot, network=n)

    # Adequacy loops 01 (AL-7): the one refusal every loop site shares.
    _refusal = site_shortfall.nothing_fails(site)
    if _refusal is not None:
        raise HTTPException(422, _refusal)

    # §2.2's inconsistent-pair rejection, pulled forward: it is a property of
    # the (q, MTTR) pair alone, so there is no reason to discover it a batch
    # into a background run and report it as a failed study.
    for name, q, mttr in site_shortfall.sampled_rates(site):
        try:
            transition_probs(q, mttr, name=name)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    for kind, name in assets:
        try:
            _resolve_elcc_asset(inputs, kind, name)
        except KeyError as exc:
            msg = str(exc.args[0]) if exc.args else str(exc)
            raise HTTPException(
                404, f"unknown ELCC asset {name!r} (kind {kind!r}): {msg}"
            ) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    # The record is closed over by the worker rather than reached through
    # `solver_state` inside it: `solver_state` resolves the *request-scoped*
    # project context, and a worker thread has no request context — it would
    # resolve a different dict and write its result where no reader looks.
    stop_event = _threading.Event()
    record: dict = {"status": "running", "result": None, "error": None, "drawing": None,
                    "goal_sources": goal_sources,
                    "network_revision": network_revision,
                    "solve_source": solve_source,
                    "project_dir": project_dir,
                    "sidecar_digests": sidecar_basis,
                    "ram_inputs_basis": ram_inputs_basis,
                    "common_cause_not_in_fleet": common_cause_block["not_in_fleet"],
                    FRESHNESS_KEY: FRESHNESS_STUDY_BASIS,
                    **study_rules.mark(),
                    "started_at": time.time(), "thread": None,
                    "stop_event": stop_event}
    if left_out is not None:  # what this fleet leaves out of the last study's (dc-expert 02)
        record["left_out"] = left_out

    def on_drawing(at: dict) -> None:
        """Where the drawing is, how far it may go and how long that takes."""
        write_if_current(study_ctx, KEY, record, drawing=at)

    def worker():
        # Phase 12h: the rule that decides which profiled units had no
        # outages sampled. Imported from the COPT so `/mc`'s lists and
        # `split_fleet`'s buckets cannot disagree about the same fleet.
        from services.adequacy.copt import is_flag_deterministic as _is_flag_deterministic, rate_is_zero as _rate_is_zero
        from services.adequacy.battery_relief import BatteryOrderUnknown
        from services.adequacy.occurrence import RAM_NOTE, provenance_entry
        try:
            # E4-32: drawn until the goal is decided, by the rule of the energy
            # hub study and the sizing loops; a stop keeps the last look.
            from services.adequacy.enough_draws import study_seed

            verdicts: list = []  # of the cases of the assumed failure data so far

            def decided(case, side=True):
                most = (range_certificate.case_limits(draws, verdicts, side)
                        if ranged or several else {})
                res = site_shortfall.draw(
                    case, target_horizon, first=draws, seed=seed, seeded=study_seed, stop_event=stop_event,
                    keep_stopped=True, cov_target=cov_target, progress=on_drawing,
                    # E4-11 and B5: every stage, and both results where the app
                    # cannot tell which connection limits.
                    every_stage=True, either=True, worst_starts=True, **most)
                res = site_shortfall.withheld(case, res, target_horizon)
                if side:
                    verdicts.append((res.get("goal") or {}).get("verdict"))
                return res

            whole = site_shortfall.ready(site, hub, scope, stop_event=stop_event)
            # With units that fail together this is the average, not a case of its own.
            metrics = decided(whole, side=not several)
            # Phase 12c: ELCC compares runs of the same draws, so its rows keep
            # a baseline of their own, at most MAX_DRAWS draws; injected with a
            # content key the callee recomputes (the N+1 baseline, closed with
            # CRN kept). The flag may stop this one: it is no replay.
            from services.adequacy.elcc import baseline_key as _baseline_key
            from services.adequacy.elcc import site_run
            from services.adequacy.mc import MAX_DRAWS as _MAX_DRAWS

            # E4-13: on the site the run above simulates.
            on, sides, cut_off = site_shortfall.for_credits(whole)
            baseline = None
            if (assets or want_portfolio) and not stop_event.is_set():
                try:
                    baseline = site_run(on, sides, draws=draws, seed=seed,
                                        cov_target=cov_target, stop_event=stop_event)
                except BatchStopped:
                    pass  # stopped in its first batch: the headline stays
            key = _baseline_key(on, areas=sides, draws=draws, seed=seed,
                                cov_target=cov_target, max_draws=_MAX_DRAWS,
                                batch=250)
            rows = []
            for kind, name in assets:
                # Between assets: a stopped study keeps the rows it priced and
                # never starts another. The bisection inside each asset is
                # checked too, so the worst case is one probe, not one asset.
                if baseline is None or stop_event.is_set():
                    break
                try:
                    rows.append(elcc_for_asset(
                        on, kind, name, seed=seed, draws=draws,
                        cov_target=cov_target, baseline=baseline,
                        baseline_key=key, stop_event=stop_event,
                        areas=sides, cut_off=cut_off))
                except KeyError as exc:
                    # Belt-and-braces for the 404 the POST already raised
                    # synchronously: the only way to reach this is a name that
                    # resolved at POST and stopped resolving mid-run. Caught
                    # HERE rather than around the whole worker so an internal
                    # KeyError from the sampler cannot be mislabelled as a
                    # missing asset — and so the message names WHICH asset.
                    msg = str(exc.args[0]) if exc.args else str(exc)
                    write_if_current(
                        study_ctx, KEY, record,
                        status="failed", result=None, finished_at=time.time(),
                        error=f"unknown ELCC asset {name!r} "
                              f"(kind {kind!r}): {msg}")
                    return
            portfolio = None
            if want_portfolio and baseline is not None:
                from services.adequacy.portfolio import portfolio_block
                portfolio = portfolio_block(
                    on, population, margin_payload=margin_payload,
                    snapshot_fingerprint=snapshot_fp, seed=seed, draws=draws,
                    cov_target=cov_target, baseline=baseline, baseline_key=key,
                    stop_event=stop_event, grid_side=grid_side,
                    margin_missing=margin_missing, areas=sides, cut_off=cut_off)
            def goal_of(m):
                return _goal_block(m, mc_goal["target_lole_h"], target_horizon, inputs)

            goal, assumed = goal_of(metrics), None
            if ranged or several:
                cases, same = range_certificate.with_plants(ranged, alike, whole)

                def at(ends):
                    net = range_certificate.network_at(copied, ends)
                    there = loop_scope(net)
                    case, hub_there = read_plan(net, there, cfg=solver_config, island=island)
                    # The groups first: units that fail together are no sure supply for a part of the hub.
                    case = site_shortfall.with_fleet(case, fleet_with(case.mc_inputs))
                    case = site_shortfall.ready(case, hub_there, there, stop_event=stop_event)
                    return decided(frozen_with(case, ends))

                # The run above has the average joint failures of a plant's
                # units, which the capacity credits start from; its hours are
                # shown, the bad end decides.
                shown = metrics if several else None
                try:
                    if several:
                        metrics = at({k: r.bad or r.good for k, (r, _key) in cases.items()})
                    metrics, goal, assumed = range_certificate.check(
                        metrics, at, cases, alike=same, goal_of=goal_of,
                        frozen=whole, stop_event=stop_event, shown=shown)
                except BatchStopped:
                    metrics, goal = range_certificate.stopped_short(metrics, shown, goal_of)
            goal, assumed, missing = range_certificate.hold_check(goal, assumed, no_data)
            goal, assumed = critical_load_gate.withheld_goal(goal, assumed, load_note)
            if goal is not None:
                goal = site_shortfall.noted(whole, goal)
            write_if_current(
                study_ctx, KEY, record,
                status="aborted" if stop_event.is_set() else "done",
                error=None, finished_at=time.time(), drawing=None,
                result={
                    # A SIBLING payload, deliberately not folded into
                    # AdequacyReport: the MC is an engine-local study (like the
                    # COPT), and merging it would grow the one report shape
                    # every other consumer parses (spec §4, recorded decision).
                    "engine": "mc",
                    "fidelity": "sequential_mc",
                    **({"process_loss": {"status": "not_established",
                                         "reason": "no_process_link_outages_in_sequential_mc"}}
                       if has_process else {}),
                    "metrics": metrics,
                    # Walkthrough 01/08: the goal this run is judged against
                    # (the ONE LOLE-vs-goal rule) and the draws it may take.
                    "goal": _with_maintenance(_with_common_cause(
                        goal, common_cause_block), maintenance_block),
                    **({"assumed_ranges": assumed} if assumed else {}),
                    **({"no_failure_data": missing} if missing else {}),
                    **({"not_counted": uncounted} if uncounted else {}),
                    "draws": {"first_batch": draws, "max": (max(range_certificate.CASE_DRAWS, draws)
                                      if ranged or several else MAX_LOOP_DRAWS),
                              "cov_target": cov_target},
                    # The runs behind the ELCC figures, a simulation of their own.
                    **({"elcc_draws": baseline["n_samples"]} if baseline else {}),
                    "elcc": rows,
                    "elcc_installed": installed,
                    # Phase 12c: a SIBLING of `elcc`, never a row in it.
                    "elcc_portfolio": portfolio,
                    "warning": with_loads_off(
                        mc_warning(inputs) + site_shortfall.counted_text(
                            whole, credits=baseline is not None), inputs.loads_off),
                    # Phase 12c-pre: the units whose outages were sampled ON
                    # their availability series rather than at nameplate.
                    #
                    # Phase 12h: a rate-zero unit carries a profile but has
                    # NO outages sampled on it, so leaving it here would
                    # make this list's documented meaning false. The MC
                    # never calls `split_fleet`, so the two lists are built
                    # here and are DISJOINT by construction.
                    "profile_units": [
                        str(u.name) for u in inputs.units
                        if getattr(u, "profile", None) is not None
                        and not _rate_is_zero(u)],
                    # M5: EVERY unit the flag zeroed — profiled or folded —
                    # so the disclosure is symmetric across the two shapes.
                    "deterministic_units": [
                        str(u.name) for u in inputs.units
                        if _is_flag_deterministic(u)],
                    # F8: the typed-zero half of the same disclosure — see
                    # `/copt`. Without it a unit whose rate the user typed
                    # as 0 is in NO list here, and this payload has no row
                    # note to fall back on.
                    "rate_zero_units": [
                        str(u.name) for u in inputs.units
                        if _rate_is_zero(u)
                        and not _is_flag_deterministic(u)],
                    "folded_units": [
                        {"name": str(u.name),
                         "folded_constant": float(u.folded_constant),
                         "source": "static"}
                        for u in inputs.units
                        if getattr(u, "folded_constant", None) is not None],
                    # Phase 12d: the activity disclosure (see /copt),
                    # captured in the request.
                    "activity": activity_block,
                    # P7: library vs typed override (not folded_units source).
                    "units_provenance": [
                        provenance_entry(
                            name=u.name,
                            rate_source=u.source or "missing",
                            citation=getattr(u, "library_citation", None) or None,
                            mttr_source=getattr(u, "mttr_source", None),
                        )
                        for u in inputs.units
                    ],
                    "storage_provenance": [
                        provenance_entry(
                            name=s.name,
                            rate_source=getattr(s, "source", None) or "missing",
                            citation=getattr(s, "library_citation", None) or None,
                        )
                        for s in inputs.storage
                        if (getattr(s, "source", None) or "missing") != "missing"
                    ],
                    "ram_note": RAM_NOTE,
                    "common_cause": common_cause_block,
                    **({"maintenance": maintenance_block}
                       if maintenance_block["summary"] else {}),
                })
        except BatchStopped as exc:
            write_if_current(study_ctx, KEY, record, status="aborted",
                             result=None, error=str(exc),
                             finished_at=time.time())
        except BatteryOrderUnknown as exc:
            write_if_current(study_ctx, KEY, record, status="done",
                             result=None, not_decided=str(exc),
                             finished_at=time.time())
        except Exception as exc:                              # noqa: BLE001
            write_if_current(study_ctx, KEY, record, status="failed",
                             result=None, error=str(exc),
                             finished_at=time.time())

    # The loops' pattern: the record is already closed over; Phase 12e adds
    # the request's context (a bare Thread does not inherit the ContextVar the
    # active project lives in) and publish-and-start under one lock hold.
    _ctx = _contextvars.copy_context()
    t = _threading.Thread(target=lambda: _ctx.run(worker), daemon=True,
                          name="adequacy-mc")
    record["thread"] = t
    publish_study("mc", record, t)
    return {"status": "running", "draws": draws, "seed": seed, "goal_sources": goal_sources,
            "cov_target": cov_target, "elcc_assets": len(assets),
            "elcc_portfolio": want_portfolio}


def _with_common_cause(goal: dict | None, block: dict) -> dict | None:
    """The goal block with "k of g groups modelled" when groups are stored
    (GK A (54) Q2): a verdict never reads as covering a group it left out."""
    if goal is None or not block["summary"]:
        return goal
    return {**goal, "common_cause_modelled": block["summary"]}


def _with_maintenance(goal: dict | None, block: dict) -> dict | None:
    """The goal block with "k of w maintenance windows modelled" when
    windows are stored: a verdict never reads as covering a window it left
    out. No windows: the goal as it was."""
    if goal is None or not block["summary"]:
        return goal
    return {**goal, "maintenance_modelled": block["summary"]}


def _ram_steps(n, project_dir):
    """``fleet -> fleet`` with the project's common-cause groups and maintenance windows, both read now; the worker
    applies it to a fleet read at the ends of the assumed ranges. Setting a plant's end before or after it gives the
    same fleet."""
    from services.adequacy import ram_inputs as R

    if not project_dir:
        return lambda fleet: fleet
    groups, windows = R.load_groups(project_dir).groups, R.load_windows(project_dir).windows
    snapshots, names = n.snapshots.copy(), _diagram_names(n)
    # Task 83: a planned stop of a process unit is no outage of the supply.
    windows = R.without_process_units(windows, R.process_units(n))

    def steps(fleet):
        fleet, _block = R.apply_to_fleet(fleet, groups, names)
        return R.apply_windows_to_fleet(fleet, windows, snapshots, names)[0]

    return steps


def project_outages(n, inputs, project_dir) -> tuple:
    """``(steps, basis, text)`` for a sizing loop on ``inputs`` (E4-22): ``_ram_steps`` for the fleet of every plan it
    tries, the RAM-input basis of its record, and what its warning says of it, with a leading space. The refusals are
    the run's own. Call under the PyPSAService lock."""
    from services.adequacy.scope_statements import quoted

    grouped, groups, basis = _common_cause(n, inputs, project_dir)
    _, windows, basis = _maintenance(n, grouped, project_dir, basis)
    said = ". ".join(b["summary"] for b in (groups, windows) if b["summary"])
    text = f" From the project's own inputs: {said}." if said else ""
    # The windows' summary comes last, and "these" is about it.
    if windows["not_in_fleet"]:
        text += f" These are the windows of {quoted(windows['not_in_fleet'])}. So the real shortfall can be higher."
    if groups["not_in_fleet"]:
        names = groups["not_in_fleet"]
        text += (f" Left out: {quoted(names)}, because not every member of {'the group' if len(names) == 1 else 'these groups'} "
                 "is a unit whose failures are simulated. So the real shortfall can be higher.")
    # Read after ``basis``, so an edit in between makes the record out of date.
    return _ram_steps(n, project_dir), basis, text


def _maintenance(n, inputs, project_dir, basis, *, capacity_credit=False) -> tuple:
    """``(inputs, block, basis)``: the fleet with the project's maintenance
    windows as planned outages (``ram_inputs.apply_windows_to_fleet``), the
    result's block, and ``basis`` with the windows file's digest when there
    is one (else ``basis`` as given, byte-identical; GK A (55) M4). A file
    that cannot be read, or a window the network refuses, is its kind's
    409/422: never a run without the windows. So is ``capacity_credit``
    on hours that stand for the whole year (E4-10)."""
    from services.adequacy.maintenance import MaintenanceError
    from services.adequacy.ram_inputs import (
        MW_FILE, RamInputError, apply_windows_to_fleet, load_windows)

    if not project_dir:
        return inputs, {"applied": [], "not_in_fleet": [], "summary": ""}, basis
    try:
        stored = load_windows(project_dir)
        from services.adequacy.ram_inputs import (
            process_units, process_windows_note, without_process_units)

        # Task 83: a planned stop of a process unit is no outage of the
        # supply; it is named, and neither sampled nor counted as a window.
        units = process_units(n)
        inputs, block = apply_windows_to_fleet(
            inputs, without_process_units(stored.windows, units), n.snapshots,
            _diagram_names(n))
        if said := process_windows_note(stored.windows, units):
            block["process_units"] = said
        if capacity_credit and inputs.planned_states:
            raise MaintenanceError(
                "mw_capacity_credit_needs_full_year",
                "Capacity credit (ELCC) with maintenance windows needs a full "
                "modelled year. The modelled hours stand for the whole year, so a "
                "window has no dates in them. Model a full year, or run the study "
                "without capacity credit.")
    except RamInputError as exc:
        raise HTTPException(exc.status, exc.detail()) from exc
    except MaintenanceError as exc:
        raise HTTPException(
            422, {"error_kind": exc.kind, "message": str(exc)}) from exc
    if stored.digest:
        basis = {**basis, MW_FILE: stored.digest}
    return inputs, block, basis


def _common_cause(n, inputs, project_dir) -> tuple:
    """``(inputs, block, basis)``: the fleet with the project's common-cause
    groups (``ram_inputs.apply_to_fleet``), the result's block and the run's
    RAM-input basis. A file that cannot be read, or a group the fleet
    refuses, is its kind's 409/422: never a run without the groups."""
    from services.adequacy.common_cause import CommonCauseError
    from services.adequacy.ram_inputs import (
        RamInputError, StoredGroups, apply_to_fleet, inputs_basis, load_groups)

    try:
        stored = load_groups(project_dir) if project_dir else StoredGroups(0, ())
        inputs, block = apply_to_fleet(inputs, stored.groups, _diagram_names(n))
    except RamInputError as exc:
        raise HTTPException(exc.status, exc.detail()) from exc
    except CommonCauseError as exc:
        raise HTTPException(
            422, {"error_kind": exc.kind, "message": str(exc)}) from exc
    return inputs, block, inputs_basis(stored) if project_dir else None


def _on_a_gas_group(project_dir, block) -> list[str]:
    """The units whose shared gas supply an applied common-cause group lets
    fail; read in the same hold as the groups (``_common_cause``)."""
    from services.adequacy.ram_inputs import load_groups

    applied = (block or {}).get("applied") or ()
    if not applied:
        return []
    return [m for g in load_groups(project_dir).groups
            if g.kind == "gas_supply" and g.name in applied for m in g.members]


def _diagram_names(n) -> set:
    """The network's reliability-diagram element names (feeders, switchgear,
    supply paths), so a group member outside the fleet is told apart from one
    that no longer exists; empty when the network has no diagram."""
    from services.adequacy import rbd

    try:
        return {c.name for c in rbd.components(rbd.template_rbd(n).root)}
    except ValueError:
        return set()


def _sidecar_basis(project_dir) -> dict | None:
    """The `front_runner.study_basis` of a snapshot of ``project_dir``'s solve
    sidecars (None for an unsaved project); the snapshot is removed."""
    import shutil

    from services.adequacy import front_runner

    try:
        snap, _digests = front_runner._snapshot_sidecars(project_dir)
    except OSError:
        # No basis rather than a refused MC: a marked record without one
        # reads unknown, never fresh (GK A K5).
        logger.warning("mc: the sidecar snapshot failed", exc_info=True)
        return None
    if not snap:
        return None
    try:
        return front_runner.study_basis(snap)
    except OSError:
        logger.warning("mc: the sidecar basis could not be read", exc_info=True)
        return None
    finally:
        shutil.rmtree(snap, ignore_errors=True)


def _goal_block(metrics: dict, target: dict, target_horizon: float | None, inputs=None) -> dict | None:
    """How ``enough_draws`` decided this run against the project's goal, with
    the goal in h/yr and where it came from (``default`` = the site type's
    assumed goal); None when no goal applies. Stored with the result, so a
    later goal change never re-labels it."""
    if metrics.get("goal") is None:
        return None
    from services.adequacy.connected import store_order
    from services.adequacy.lole_verdict import ONE_OF_TWO, OTHER_MISSING, undecided_text

    goal, target_h = metrics["goal"], float(target["value"])
    return {"target_lole_h": target_h, "target_source": target["source"], **goal,
            **({"undecided": undecided_text(metrics, target_horizon, target_horizon / target_h)}
               if goal["verdict"] == "not_confident" else {}),
            # B5: the connection's data settles it, no draw count does.
            **({"undecided_by_battery": True}
               if goal.get("settle_reason") in (ONE_OF_TWO, OTHER_MISSING) else {}),
            **({"store_order": order}
               if goal["verdict"] == "miss" and (order := store_order(inputs)) else {})}


def _installed(n, name: str) -> dict | None:
    """A generator's installed capacity as the MC samples it: ``mw`` is
    ``copt.solved_capacity`` (the one capacity rule, never a second copy) and
    ``basis`` names the figure it is (GK A 30 A6, GK B3 1):

    - ``p_nom_opt``: the solved size (or PyPSA's copy of a fixed p_nom);
    - ``not_built``: an extendable unit the solve declined, or one no solve
      has sized (PyPSA's 0.0 default): 0 MW, never its p_nom;
    - ``p_nom``: the nameplate, when there is no solved size.

    ``mw`` is None when the unit has no finite size at all; the result is
    None when the network has no such generator."""
    from services.adequacy.copt import _finite_at, _is_extendable, solved_capacity

    gens = n.generators
    if name not in gens.index:
        return None
    row = gens.loc[name]
    mw = solved_capacity(row)
    if _is_extendable(row) and _finite_at(row, "p_nom_opt") is not None:
        return {"mw": mw, "basis": "p_nom_opt" if mw > 0 else "not_built"}
    for col in ("p_nom_opt", "p_nom"):
        v = _finite_at(row, col)
        if v is not None and v > 0:
            return {"mw": mw, "basis": col}
    return {"mw": mw if _finite_at(row, "p_nom") is not None else None, "basis": "p_nom"}
