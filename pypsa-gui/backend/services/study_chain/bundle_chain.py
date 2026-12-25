"""
The chain on one scenario-bundle fork (DC chain 31).

``run_fork`` loads the fork's saved project (``ic_sensitivity._load_saved``:
the saved files' stamps match before and after the load) and pins that
network's input fingerprint before any override is applied (GK A C3). It
walks the stages up to the last one with a runner (``STAGE_RUNNERS``). The
registry is the only place a stage runs (GK A C7). A stage upstream of a
runner stage that has no runner of its own is recorded ``skipped``, with the
reason ``NO_RUNNER``, so it settles the stages after it (``record.evaluate``)
and still pins its upstream: a base ledger edit marks it, and everything
downstream of it, out of date. Stages after the last runner stay not run.

- ``inputs`` records the fork's effective ledger (the base's rows plus the
  fork's overrides, ``bundle.ledger_for``), with the overrides as its
  assumptions.
- ``ram`` (DC chain 17) builds the reliability-block diagram of the fork's
  network with its overrides applied (``rbd.template_rbd``) and records the
  RAM exchange (``adequacy.ram_exchange``) as its ``constraints_out``: the
  firm floor and the block derates, each citing ``RAM_FILE#<run id>``, the
  table artefact holding them with the availability check. The target is
  the fork's ``availability_target``, else the study basis's availability
  criterion (h/yr, converted by the agreed metric).
- ``planning`` applies the overrides to a private copy of the saved network
  (``bundle.apply_overrides``) and solves it through the plain solve path
  (``solver_service.run_simulation``, GK A (43) ruling 2), with the RAM
  record's firm floor held as a reserve margin (``coupling.with_ram_floor``;
  the RAM record is upstream of planning, so a RAM rerun marks it out of
  date). It writes the
  lifecycle cost (``lifecycle_cost.from_network``) to the fork's
  ``RESULT_FILE`` and records it as the planning record's table artefact,
  ``RESULT_FILE#<run id>``. The comparison reads that table only through the
  fork's own record (``option_ranking.bundle_figures``), with the record
  judged against the fork's saved network when the fork is not open
  (``comparison_state``).

The durable run that calls ``run_fork`` once per fork comes with
``bundle_run`` (DC chain 31, PR A2).
"""

from __future__ import annotations

import copy
import dataclasses
import json
import logging
import pathlib
import queue
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from services.solver.process_uc import STARTS_WEIGHTED, counts_starts
from services.study_chain import bundle as B
from services.study_chain import record as R

logger = logging.getLogger(__name__)

RESULT_FILE = "scenario_bundle_result.json"
RAM_FILE = "scenario_bundle_ram.json"
#: The RAM stage's skip reasons, each one sentence. Planning repeats the
#: skipped stage's reason as its note, so each starts with NO_FLOOR_HELD
#: (UX (48) on #2690).
NO_FLOOR_HELD = "No firm floor is held"
RAM_NO_TARGET = R.RAM_NO_TARGET
RAM_NO_DIAGRAM = f"{NO_FLOOR_HELD}: there is no reliability diagram for this network."
RAM_NO_FLOOR = (
    f"{NO_FLOOR_HELD}: every unit in the diagram would have to be assumed out "
    "to meet the target."
)
RAM_NO_RECORD = f"{NO_FLOOR_HELD}: the RAM stage has no record."
RAM_FLOOR_NONE = f"{NO_FLOOR_HELD}: the RAM record holds none."
NO_RUNNER = "no runner yet"


class StepRefused(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class StepAborted(Exception):
    pass


@dataclass
class StageRun:
    """What a stage runner reads and writes for one fork."""

    fork_dir: str
    fork_name: str
    run_id: str
    ctx: Any
    network_fingerprint: str
    ledger_keys: list[str]
    overrides: dict
    stop_event: threading.Event
    solve: Callable | None = None
    notes: list[str] = field(default_factory=list)


def _run_inputs(r: StageRun) -> None:
    from services import study_chain

    study_chain.record_stage(
        r.fork_dir,
        "inputs",
        ledger_keys=r.ledger_keys,
        assumptions=B.assumptions(r.overrides),
    )


def _member(r: StageRun) -> tuple[dict | None, list[dict]]:
    """The fork's stress member and the scenarios. On a multi-period network
    the member is ``{B.BY_PERIOD: {period: member}}``, one per investment
    period; a bundle the network cannot host is a StepRefused naming the
    cause and the next action, never an internal error (GK A C1-2)."""
    from services.adequacy.stress import StressValidationError, load_scenarios
    from services.adequacy.stress_bundle import bundles_by_period

    try:
        scenarios = load_scenarios(pathlib.Path(r.fork_dir))
        if B.STRESS_MEMBER not in r.overrides:
            return None, scenarios
        bundles = bundles_by_period(r.ctx.network, pathlib.Path(r.fork_dir))
    except (StressValidationError, ValueError) as exc:
        raise StepRefused(B.bundle_refusal(exc)) from exc
    want = r.overrides[B.STRESS_MEMBER]
    picked = {
        p: next((m for m in b["members"] if m["id"] == want), None)
        for p, b in bundles.items()
    }
    if list(picked) == [None]:
        return picked[None], scenarios
    if any(m is None for m in picked.values()):
        return None, scenarios
    return {B.BY_PERIOD: picked}, scenarios


def _fork_network(r: StageRun, *, notes: bool = True):
    """A private copy of the fork's network with its overrides applied, and
    the stress member it used. ``notes``: keep the overrides' notes on the
    run (planning does; the RAM stage, which applies the same overrides
    first, does not, so each note is stated once)."""
    n = r.ctx.network.copy()
    member, scenarios = _member(r)
    try:
        said = B.apply_overrides(n, r.overrides, member=member, scenarios=scenarios)
        if notes:
            r.notes += said + _named_not_built(r, n)
    except B.BundleError as exc:
        raise StepRefused(exc.message) from exc
    return n, member


def _named_not_built(r: StageRun, n) -> list[str]:
    """DC 21 (GK A R2): the settings and sidecars that name an asset the mix
    removed from ``n``, each as a run note."""
    from services.study_chain import mix as M

    if not M.removed_names(n):
        return []
    cfg = r.ctx.solver_state.get("solver_config")
    dump = cfg.model_dump() if hasattr(cfg, "model_dump") else cfg
    sources: dict[str, Any] = {"solver settings": dump or {}}
    for name in M.NAMING_SIDECARS:
        try:
            sources[name] = json.loads(
                (pathlib.Path(r.fork_dir) / name).read_text("utf-8")
            )
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            sources[name] = None  # unreadable: its own reader says so
    return M.named_not_built(n, sources)


def _limits(r: StageRun, stage: str) -> dict[str, dict]:
    """The limits ``stage`` judges, read from the fork's study basis
    (``study_chain.stage_limits``, DC 40c); a basis that cannot be read
    refuses the stage by name."""
    from services import study_chain

    try:
        return study_chain.stage_limits(r.fork_dir, stage)
    except study_chain.StudyChainStoreError as exc:
        raise StepRefused(str(exc)) from exc


def _record(project_dir, stage: str, *, table: tuple | None = None, **kw) -> None:
    """``study_chain.record_stage`` for a runner that pins what it read: a
    refusal (the basis changed during the run, or cannot be read) refuses
    the stage by name and records nothing. ``table`` is ``(path, text)``,
    the artefact the record cites: written before the record, and put back
    as it was on a refusal, so the record kept still finds its own table."""
    from services import study_chain
    from services.atomic_io import atomic_write_bytes, atomic_write_text

    if table is not None:
        path, text = table
        before = path.read_bytes() if path.exists() else None
        atomic_write_text(path, text)
    try:
        study_chain.record_stage(project_dir, stage, **kw)
    except study_chain.StudyChainStoreError as exc:
        if table is not None:
            if before is None:
                path.unlink(missing_ok=True)
            else:
                atomic_write_bytes(path, before)
        raise StepRefused(str(exc)) from exc


def _ram_target(r: StageRun) -> tuple[float | None, dict[str, dict]]:
    """(target, judged): the fork's availability target, its override, else
    the study basis's availability criterion (LOLE h/yr, the unit the basis
    holds it in) through the agreed metric, None when neither gives one;
    and the basis criteria read for it (none for an override)."""
    from services.study_chain import availability as AV

    if B.AVAILABILITY_TARGET in r.overrides:
        return float(r.overrides[B.AVAILABILITY_TARGET]), {}
    judged = _limits(r, "ram")
    lole = judged["availability"]["value"]
    if lole is None:
        return None, judged
    return AV.availability_from_lole(float(lole)), judged


def _no_floor_in(refused: Mapping) -> str:
    """The skip reason naming every period that refuses the firm floor, and
    the units whose missing outage data caused it."""
    from services.adequacy import ram_exchange as X
    from services.reports.evidence import _and

    said = []
    for p, why in refused.items():
        rest = str(why)[len(X.FLEET_ALL_OUT) :].strip()
        said.append(f"{p} {rest}" if rest else str(p))
    return (
        f"{NO_FLOOR_HELD}: in {_and(said)}, every unit in the diagram "
        "would have to be assumed out to meet the target."
    )


def _run_ram(r: StageRun) -> None:
    """The fork's RAM exchange (module docstring)."""
    from services.adequacy import ram_exchange as X
    from services.adequacy.ram_inputs import (
        maintenance_note,
        mw_note_field,
        not_modelled_note,
        note_field,
    )
    from services.adequacy import unit_sizes
    from services.adequacy.activity import period_blocks
    from services.adequacy.energization import has_flat_schedule
    from services.adequacy.rbd import PeriodDiagramError, one_unit_rbds, period_rbds
    from services.reports.evidence import _and
    from services.study_chain import availability as AV

    target, judged = _ram_target(r)

    counted = False

    def skip(reason: str, by_period: dict | None = None) -> None:
        # Recorded skipped with its reason, never failed: planning still runs,
        # with no floor, and the record says why (record.evaluate settles it).
        _record(
            r.fork_dir,
            "ram",
            status=R.SKIPPED,
            reason=reason,
            network_fingerprint=r.network_fingerprint,
            judged=judged,
            by_period=by_period,
            schedule_counted=counted,
        )

    if target is None:
        return skip(RAM_NO_TARGET)
    n, _member_unused = _fork_network(r, notes=False)
    counted = has_flat_schedule(n)
    labels = [b[0] for b in period_blocks(n.snapshots)]
    try:
        units = unit_sizes.sources(r.ctx.solver_state.get("solver_config"), r.fork_dir)
        models = period_rbds(n, units=units)
        as_one = one_unit_rbds(n, models)
    except PeriodDiagramError as exc:
        logger.info("RAM stage skipped, no reliability diagram: %s", exc)
        years = _and([str(p) for p in exc.causes])
        return skip(
            f"{NO_FLOOR_HELD}: there is no reliability diagram for {years}.",
            AV.undrawn_periods(labels, exc.models, exc.causes, target=target),
        )
    except ValueError as exc:
        # The cause is for the log, never the note (UX (48) on #2690, 1).
        logger.info("RAM stage skipped, no reliability diagram: %s", exc)
        listed = None
        if labels != ["ALL"]:  # a staged network with no critical load at all
            listed = AV.undrawn_periods(labels, {}, ())
        return skip(RAM_NO_DIAGRAM, listed)
    artefact_id = f"{RAM_FILE}#{r.run_id}"
    try:
        ex = X.constraints_out_by_period(
            n, models, target, artefact_id, pairs=X.transformers(n), as_one=as_one
        )
    except (ValueError, X.RamExchangeError) as exc:
        raise StepRefused(f"the RAM exchange cannot be built: {exc}") from exc
    by_period = X.by_period(ex)
    if by_period is not None and ex["floor"]["refused"]:
        logger.info("RAM stage skipped, no firm floor: %s", ex["floor"]["refused"])
        return skip(_no_floor_in(ex["floor"]["refused_periods"]), by_period)
    if ex["floor"]["refused"]:
        # No floor can be handed on: skipped with the cause, never done
        # without its floor (GK A (53) on #2690, 2).
        refused = str(ex["floor"]["refused"])
        logger.info("RAM stage skipped, no firm floor: %s", refused)
        # The units with no outage data are a cause the user can act on.
        head = " (no outage data for "
        rest = refused[len(X.FLEET_ALL_OUT) :]
        if rest.startswith(head) and rest.endswith(")"):
            return skip(
                f"{RAM_NO_FLOOR} There is no outage data for {rest[len(head) : -1]}."
            )
        return skip(RAM_NO_FLOOR)
    if r.stop_event.is_set():
        raise StepAborted()
    # The exchange's diagram treats every member as independent: stored
    # common-cause groups are named, never silently ignored (DC chain 72 1b).
    cc_note = not_modelled_note(r.fork_dir)
    # Nor does it read the stored maintenance windows (DC chain 72 2b).
    mw_note = maintenance_note(r.fork_dir)
    not_modelled = [
        {"item": note, "provenance": "assumed", "moves_result": True}
        for note in (cc_note, mw_note)
        if note
    ]
    table = (
        pathlib.Path(r.fork_dir) / RAM_FILE,
        json.dumps(
            {
                "artefact_id": artefact_id,
                "run_id": r.run_id,
                "target_availability": target,
                "floor": ex["floor"],
                "need": ex["need"],
                "need_text": ex["need_text"],
                "check": ex["check"],
                "rows": ex["rows"],
                **({"by_period": by_period} if by_period is not None else {}),
                **({R.SCHEDULE_KEY: True} if counted else {}),
                "basis_note": X.BASIS_NOTE,
                **note_field(cc_note),
                **mw_note_field(mw_note),
            },
            indent=2,
        ),
    )
    _record(
        r.fork_dir,
        "ram",
        table=table,
        ledger_keys=r.ledger_keys,
        network_fingerprint=r.network_fingerprint,
        artefacts=[{"kind": "table", "id": artefact_id, "label": "RAM exchange"}],
        assumptions=B.assumptions(r.overrides) + not_modelled,
        constraints_out=ex["rows"],
        judged=judged,
        by_period=by_period,
        schedule_counted=counted,
        unit_sizes=unit_sizes.pin(n, units),
    )


def _ram_rows(r: StageRun) -> tuple[list[dict], str | None]:
    """The fork's RAM rows as planning reads them, from the stored record
    ``_run_ram`` wrote earlier in this same walk, and why there are none."""
    from services import study_chain

    rec = study_chain.stored_records(r.fork_dir).get("ram")
    if rec is None:
        return [], RAM_NO_RECORD
    if rec.get("status") != R.DONE:
        reason = str(rec.get("reason") or "")
        if reason.startswith(NO_FLOOR_HELD):
            return [], reason
        return [], f"{NO_FLOOR_HELD}: the RAM stage was skipped."
    return list(rec.get("constraints_out") or []), None


def _no_floor_note(r: StageRun) -> str:
    """Why a done RAM stage hands on no floor: its own sentence, from the table beside its record."""
    try:
        said = json.loads((pathlib.Path(r.fork_dir) / RAM_FILE).read_text())[
            "need_text"
        ]
    except (OSError, ValueError, KeyError):
        return RAM_FLOOR_NONE
    return f"{NO_FLOOR_HELD}. {said}"


def _solves_the_basis(r: StageRun, cfg: Any, judged: Mapping[str, Mapping]) -> None:
    """Refuse when the settings the solve runs on (the fork's loaded solver
    settings) give a judged settings criterion (``basis.SETTINGS_CRITERIA``)
    other than the study basis read for the stage: the settings were saved
    after the fork was loaded. The basis reads them live (owner decision
    DC40B-BASIS-1), so on one load the two agree."""
    from services import study_chain
    from services.study_chain import basis as SB

    marker, problem = study_chain._marker(r.fork_dir)
    if marker is None:
        raise StepRefused(f"{problem}, so the planning stage cannot check its limits")
    try:
        raw = dataclasses.asdict(cfg) if dataclasses.is_dataclass(cfg) else cfg
        live = SB.validate_settings(SB.settings_criteria(marker, raw))
    except SB.BasisError as exc:
        raise StepRefused(
            f"{exc}, so the planning stage cannot check its limits"
        ) from exc
    moved = sorted(
        cid
        for cid in judged
        if cid in SB.SETTINGS_CRITERIA
        and SB.criterion_fingerprint(live[cid]) != SB.criterion_fingerprint(judged[cid])
    )
    if moved:
        raise StepRefused(
            "the settings changed after the fork was loaded "
            f"({', '.join(moved)}): run it again"
        )


def _run_planning(r: StageRun) -> None:
    """Solve the fork's network with its overrides applied, through the plain
    solve path, and record its lifecycle cost as the planning record's table."""
    from services.pypsa_service import PyPSAService
    from services.study_chain import lifecycle_cost as LC
    from services.study_chain import mix as M

    solve = r.solve
    if solve is None:
        from services.solver_service import run_simulation as solve
    from services.adequacy.frontier import prm_peaks
    from services.solver.adequacy import ReserveMarginError
    from services.adequacy.coupling import with_ram_floor
    from services.solver import solve_rules

    judged = _limits(r, "planning")
    if B.AVAILABILITY_TARGET in r.overrides:
        # The fork's own target sets the RAM floor, not the basis's.
        judged.pop("availability")
    n, member = _fork_network(r)
    cfg = copy.deepcopy(r.ctx.solver_state.get("solver_config"))
    _solves_the_basis(r, cfg, judged)
    ram_rows, ram_reason = _ram_rows(r)
    if not ram_rows:
        r.notes.append(ram_reason)
    else:
        try:
            cfg, applied = with_ram_floor(cfg, ram_rows, prm_peaks(n, cfg))
        except ReserveMarginError as exc:
            # The margin could not read the network's activity: its own words, not the RAM floor's.
            raise StepRefused(str(exc)) from exc
        except ValueError as exc:
            raise StepRefused(f"the RAM firm floor cannot be held: {exc}") from exc
        if applied is None:
            r.notes.append(_no_floor_note(r))
        else:
            r.notes.append(
                f"firm floor from {applied['source']}: reserve margin "
                f"{applied['reserve_margin']:.4g}"
            )
    if r.stop_event.is_set():
        raise StepAborted()
    side = PyPSAService.build_context()
    side.network, side.storage_dir = n, str(r.fork_dir)
    with PyPSAService.solving_context(side):
        status, condition = solve(
            cfg,
            n,
            threading.Lock(),
            r.stop_event,
            queue.SimpleQueue(),
            state_update=lambda **kw: None,
            uc_check=False,
        )
    if r.stop_event.is_set():
        raise StepAborted()
    if status not in ("ok", "optimal"):
        raise StepRefused(f"the optimisation found no answer ({condition or status})")
    lc = LC.from_network(n, cfg)
    if lc is None:
        raise StepRefused("the solved network has no lifecycle cost")
    # The planned design's availability, CO2 and CFE (DC chain 21): additive
    # fields the mix comparison ranks on; the bundle's ranking ignores them.
    figures = M.planned_figures(n, cfg, _ram_target(r)[0], r.fork_dir)
    artefact_id = f"{RESULT_FILE}#{r.run_id}"
    table = (
        pathlib.Path(r.fork_dir) / RESULT_FILE,
        json.dumps(
            {
                "artefact_id": artefact_id,
                "run_id": r.run_id,
                "lifecycle_cost": lc.to_dict(),
                "figures": figures,
                "notes": r.notes,
                **({"start_costs": STARTS_WEIGHTED} if counts_starts(n) else {}),
            },
            indent=2,
        ),
    )
    _record(
        r.fork_dir,
        "planning",
        table=table,
        ledger_keys=r.ledger_keys,
        network_fingerprint=r.network_fingerprint,
        artefacts=[{"kind": "table", "id": artefact_id, "label": "Lifecycle cost"}],
        assumptions=B.assumptions(r.overrides)
        + (
            [B.basis_assumption(member[B.BY_PERIOD])]
            if member and B.BY_PERIOD in member
            else []
        ),
        judged=judged,
        # The rules `comparison_state` will ask about: those of the project, with and without the floor's
        # margin. The solved copy alone will not do: a mix can leave out the asset a rule is about.
        solve_rules={
            **solve_rules.touching_in(r.ctx),
            **solve_rules.touching_with_a_margin(r.ctx),
        },
    )


#: The chain's stage runners. A stage runs here and nowhere else (GK A C7);
#: later issues add theirs.
STAGE_RUNNERS: dict[str, Callable[[StageRun], None]] = {
    "inputs": _run_inputs,
    "ram": _run_ram,
    "planning": _run_planning,
}


def run_fork(
    fork_dir,
    fork_name: str,
    run_id: str,
    stop_event: threading.Event,
    *,
    solve=None,
    read_keys: tuple[str, ...],
) -> list[str]:
    """Run the chain on one fork (module docstring); the run notes."""
    from services import ic_sensitivity as ics
    from services import study_chain
    from services.provenance_graph import runs

    overrides, problem = B.read_overrides(fork_dir, read_keys)
    if overrides is None:
        raise StepRefused(problem or "the scenario overrides cannot be read")
    try:
        ctx = ics._load_saved(str(fork_dir), fork_name)
    except ics.StepStale as exc:
        raise StepRefused(exc.reason) from exc
    fp = runs.input_fingerprint(ctx, exact=False)
    if not fp:
        raise StepRefused("the fork's network cannot be fingerprinted")
    ledger, problem = study_chain._ledger(fork_dir)
    if ledger is None:
        raise StepRefused(problem or "the ledger cannot be read")
    keys = [
        k
        for k in (R.ledger_key(row) for row in ledger if isinstance(row, Mapping))
        if k
    ]
    r = StageRun(
        str(fork_dir), fork_name, run_id, ctx, fp, keys, overrides, stop_event, solve
    )
    last = max(R.STAGES.index(s) for s in STAGE_RUNNERS)
    for stage in R.STAGES[: last + 1]:
        if stop_event.is_set():
            raise StepAborted()
        runner = STAGE_RUNNERS.get(stage)
        if runner is None:
            study_chain.record_stage(
                fork_dir,
                stage,
                status=R.SKIPPED,
                reason=NO_RUNNER,
                network_fingerprint=fp if stage in R.READS_NETWORK else None,
            )
            continue
        study_chain.mark_attempt(fork_dir, stage, R.RUNNING)
        try:
            runner(r)
        except StepAborted:
            study_chain.mark_attempt(fork_dir, stage, R.FAILED, reason="stopped")
            raise
        except StepRefused as exc:
            study_chain.mark_attempt(fork_dir, stage, R.FAILED, reason=exc.reason)
            raise
        except Exception:
            study_chain.mark_attempt(fork_dir, stage, R.FAILED, reason="internal error")
            raise
    return r.notes


#: Why a fork's saved network could not be compared (``comparison_state``).
SAVED_UNREADABLE = "the fork's saved network cannot be read"
SAVED_NO_FINGERPRINT = "the fork's saved network cannot be fingerprinted"


def comparison_state(fork_dir, fork_name: str, probe=None) -> dict:
    """The fork's ``study_chain.chain_state`` as the comparison reads it (GK A C6).

    A fork that is open is compared on its live network (``probe``, from
    ``study_chain.network_probe``). A fork that is not open (no probe, or a
    probe whose note is ``NOT_OPEN``) is judged against its saved network's
    input fingerprint, loaded as ``run_fork`` loads it (``_load_saved``,
    ``runs.input_fingerprint``), so an edit saved after the run marks its
    planning record out of date (``stale_because`` names the network). A
    saved network that cannot be loaded or fingerprinted is not compared,
    the network note says why, and ``option_ranking.bundle_figures`` gives
    the fork no cost."""
    from services import ic_sensitivity as ics
    from services import study_chain
    from services.adequacy.energization import has_flat_schedule
    from services.period_utils import is_multi_period
    from services.provenance_graph import runs
    from services.solver import solve_rules

    if probe is not None and (
        probe.fingerprint is not None or probe.note != study_chain.NOT_OPEN
    ):
        return study_chain.chain_state(fork_dir, probe)
    try:
        ctx = ics._load_saved(str(fork_dir), fork_name)
    except ics.StepStale as exc:
        return study_chain.chain_state(
            fork_dir, study_chain.NetworkProbe(None, exc.reason)
        )
    except Exception:  # a missing or corrupt save: never ranked, named
        return study_chain.chain_state(
            fork_dir, study_chain.NetworkProbe(None, SAVED_UNREADABLE)
        )
    # One walk: a stage pinned under an older recipe matches from its digest set (FP-OLD-1).
    fp, digests = runs.input_digest_set(ctx, exact=False)
    return study_chain.chain_state(
        fork_dir,
        study_chain.NetworkProbe(
            fp,
            None if fp else SAVED_NO_FINGERPRINT,
            digests,
            is_multi_period(ctx.network),
            has_flat_schedule(ctx.network),
            start_costs=counts_starts(ctx.network),
            solve_rules=solve_rules.touching_in(ctx),
            floor_rules=solve_rules.touching_with_a_margin(ctx),
            unit_sizes=study_chain.unit_sizes_now(ctx, fork_dir),
        ),
    )


def read_result(fork_dir) -> dict | None:
    """The fork's planning table as written, None when it cannot be read.
    Only a planning record that names it makes it a figure
    (``option_ranking.bundle_figures``)."""
    try:
        data = json.loads((pathlib.Path(fork_dir) / RESULT_FILE).read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
