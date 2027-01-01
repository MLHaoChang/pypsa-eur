"""ε-constraint frontier study HTTP runner — validation, record, worker, publish.

Lifted from ``routers/results.py`` (frontier/sweep study router lift). The
route handler keeps mesh refusal and the FastAPI decorator; this module owns
the synchronous 422 set through ``publish_study``. State is injected so this
module never imports ``routers.*``.
"""
from __future__ import annotations

import contextvars as _contextvars
import logging
import math
import threading as _threading
import time

from fastapi import HTTPException
from pydantic import BaseModel as _BaseModel

from models.schemas import Finite as _Finite
from services.adequacy.campaign import unsupported_scope as _unsupported_scope
from services.adequacy.eh_study_runner import voll_refusal
from services.pypsa_service import PyPSAService

logger = logging.getLogger("pypsa_gui.results")

# The study slot this runner publishes its record under (K3).
KEY = "frontier"


class FrontierRequest(_BaseModel):
    # Reliability targets (‱) to sweep. Omitted → the default spread across
    # the decade where the cost gradient is steep enough to show a knee.
    targets_permyriad: list[_Finite] | None = None


def start_frontier(
    body: FrontierRequest | None,
    *,
    solver_state: dict,
    state_update,
    publish_study,
):
    """
    Start the ε-constraint frontier study in a worker thread: one full
    capacity-expansion solve per target, so it must never block a request.
    409 while a study, a sweep or a foreground solve is running.

    Unlike the class-B/C sweep this does NOT freeze capacities — the study
    asks what plan you would BUILD for each standard, so expansion has to
    re-optimise at every point.
    """
    # A missing site location blocks every solve-the-network run (STUDY-GATE-1,
    # issue 48): refuse before any worker, record or publish.
    from services import site_location

    _no_location = site_location.active_refusal()
    if _no_location:
        raise HTTPException(422, _no_location)

    from services.adequacy.frontier import (
        DEFAULT_TARGETS_PERMYRIAD,
        FrontierBudgetError,
        FrontierConfigError,
        knee_index,
        open_knee_step,
        ram_for_study,
        run_frontier_sweep,
    )

    # GK A (53) 2: the edit counter the preflight reads against, read before
    # any of them (`dirty_state.capture`, the one capture path). The study's
    # record and its final-apply gate use it, so an edit landing between the
    # preflight and the copy's hold reads the record stale and withholds a
    # final apply.
    from services import dirty_state as _dirty_state
    _preflight = {}
    preflight_revision = _dirty_state.capture(_preflight,
                                              PyPSAService.get_active_context())
    cfg = solver_state.get("solver_config")
    if cfg is None or float(getattr(cfg, "voll", 0.0) or 0.0) <= 0:
        raise _unsupported_scope(voll_refusal("the cost vs availability study"))

    targets = list(getattr(body, "targets_permyriad", None)
                   or DEFAULT_TARGETS_PERMYRIAD)
    # An ENS cap is a positive ceiling on unserved energy: a zero or negative
    # target is not a point on the frontier (0 is "no shedding at all", which
    # the LP cannot reach on any network that ever sheds, and a negative cap
    # is infeasible by construction). Refused here, before the record is
    # published, rather than discovered one infeasible solve later.
    bad = [t for t in targets if not (math.isfinite(float(t)) and float(t) > 0)]
    if bad:
        raise HTTPException(
            422, f"targets_permyriad must be positive finite numbers; got "
                 f"{bad[:5]}{' …' if len(bad) > 5 else ''}")
    n = PyPSAService.get_network()
    lock = PyPSAService.get_lock()

    from services.adequacy.demand import NoLoadInService, loads_off, refuse_no_load, with_loads_off

    with lock:
        off = loads_off(n)
        try:
            refuse_no_load(n)
        except NoLoadInService as exc:
            raise HTTPException(422, str(exc)) from exc

    stop_event = _threading.Event()
    # IEEE 39-bus review, F3: the standing reserve margin travels with the
    # record. The frontier deliberately does NOT strip it (unlike the
    # contingency sweep) — a margin is a standing standard, not a swept one —
    # and the phase-8 plan says that is right "but must be stated on the
    # panel, or the curve reads as cost-vs-eps when it is
    # cost-vs-eps-at-margin-m". Measured on the IEEE 39-bus network: with the
    # margin already covering every swept target, all three points came back
    # with identical cost and zero ENS and nothing on the panel said why.
    record: dict = {"status": "running", "points": [], "error": None,
                    "warning": None, "knee": None,
                    "reserve_margin": (
                        float(getattr(cfg, "reserve_margin", None))
                        if getattr(cfg, "reserve_margin", None) is not None
                        else None),
                    "targets_permyriad": targets, "base_restored": None,
                    **({"loads_off": off} if off else {}),
                    "base_restore_status": None,
                    "started_at": time.time(),
                    # LC-37: the edit counter when the study STARTED, as the
                    # EH study keeps it; `edited_since_study` compares it.
                    "network_revision": preflight_revision,
                    "thread": None,
                    "stop_event": stop_event}
    study_ctx = PyPSAService.get_active_context()

    def worker():
        import contextlib

        from services.adequacy.private_study import (
            RESTORE_NOT_NEEDED,
            enter_private_study,
            mark_basis,
            pin_project,
            write_if_current,
        )

        # The project the study started on, whatever the request's turn
        # switches to meanwhile (K3).
        pin_project(study_ctx)
        # template-e2e 59 (2): the sweep solves a PRIVATE copy under its own
        # lock, so the user's network is never touched and there is no
        # closing re-solve to make (`restore_base=False`): `base_restored` is
        # True and says why. The stack is closed (snapshot removed) before
        # the record says the study is over.
        stack = contextlib.ExitStack()
        try:
            with stack:
                # The copy and the sidecar snapshot in ONE hold of the
                # project's lock (the revision was read at preflight).
                private = enter_private_study(
                    n, lock=lock, source_ctx=study_ctx, cleanup=stack)
                mark_basis(record, study_ctx, private, KEY)
                # DC chain 17: the RAM stage's firm floor, from a fresh
                # record only; the record names what it found either way.
                ram = ram_for_study(study_ctx, private.project_dir)
                rows = ram.pop("rows")
                write_if_current(study_ctx, KEY, record, ram=dict(ram))
                res = run_frontier_sweep(private.network, private.lock, cfg,
                                         targets, stop_event=stop_event,
                                         restore_base=False, ram_rows=rows)
            voll = float(getattr(cfg, "voll", 0.0) or 0.0)
            write_if_current(
                study_ctx, KEY, record,
                status="aborted" if res.get("aborted") else "done",
                points=res["points"], warning=with_loads_off(res["warning"], off),
                ram={**ram, "applied": res.get("ram_floor")},
                knee=knee_index(res["points"], voll),
                **({"knee_note": note} if (note := open_knee_step(res["points"], voll)) else {}),
                voll_eur_per_mwh=voll,
                # Phase 12e: whether the user's plan is the network they
                # hold, and the word why — here, always: the study never
                # touched it.
                base_restored=True,
                base_restore_status=RESTORE_NOT_NEEDED,
                finished_at=time.time(), error=None)
        except (FrontierBudgetError, FrontierConfigError) as exc:
            write_if_current(
                study_ctx, KEY, record,
                status="failed", points=[], error=str(exc),
                finished_at=time.time())
        except Exception as exc:                              # noqa: BLE001
            # The engine attaches its partial record to the exception so the
            # completed points are not lost with it.
            partial = getattr(exc, "frontier_result", None) or {}
            write_if_current(
                study_ctx, KEY, record,
                status="failed",
                points=partial.get("points") or [],
                base_restored=True,
                base_restore_status=RESTORE_NOT_NEEDED,
                error=str(exc), finished_at=time.time())

    _ctx = _contextvars.copy_context()
    t = _threading.Thread(target=lambda: _ctx.run(worker), daemon=True,
                          name="adequacy-frontier")
    record["thread"] = t
    publish_study("frontier", record, t)
    return {"status": "running", "targets_permyriad": targets}
