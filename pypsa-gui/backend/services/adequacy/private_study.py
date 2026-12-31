"""A study's private solving context (template-e2e 59).

A study copies the project's network in ONE hold of the project's mutation
lock, takes a snapshot of the solve sidecars in the same hold (so an island
save cannot tear them from the network they describe), reads the revision,
and from then on solves the copy under a lock of its own. Edits, autosaves and
deletes of the project no longer wait for the study; the study's freshness
basis (`study_basis`) and revision tell the readers when they went stale.

The EH study was the first user (#2653); the margin, coupling, frontier and
FMEA sweep runners use the same entry.
"""

from __future__ import annotations

import contextlib
import dataclasses
import shutil
from collections.abc import Callable
from typing import Any


@dataclasses.dataclass(frozen=True)
class PrivateStudy:
    """What `enter_private_study` hands back.

    ``ctx`` is the bound private context: its ``network`` is the copy, its
    ``mutation_lock`` the study's own lock, its ``storage_dir`` the sidecar
    snapshot (None for an unsaved project). ``live`` is the project's network
    object (never solved by the study). ``digests`` are the snapshot's byte
    digests (the front's shape), ``basis`` the `study_basis` of the snapshot,
    read on access so a caller that never asks never reads the files
    (None when there is no snapshot). ``project_dir`` is the project's
    directory as read in the hold that took the snapshot (None: unsaved).
    ``common_cause_note`` is ``ram_inputs.not_modelled_note`` of that
    directory, read in the same hold: the study's engines never model the
    stored common-cause groups, so its record names them (DC chain 72 1b).
    It is not a digest: a group edit never makes the study stale.
    ``maintenance_note`` is ``ram_inputs.maintenance_note``, read the same
    way, for the stored maintenance windows (DC chain 72 2b).
    """

    ctx: Any
    live: Any
    revision: int
    digests: dict | None
    project_dir: str | None = None
    common_cause_note: str | None = None
    maintenance_note: str | None = None

    @property
    def network(self):
        return self.ctx.network

    @property
    def lock(self):
        return self.ctx.mutation_lock

    @property
    def storage_dir(self):
        return self.ctx.storage_dir

    @property
    def basis(self) -> dict | None:
        from services.adequacy import front_runner

        snap = self.ctx.storage_dir
        return front_runner.study_basis(snap) if snap else None


def enter_private_study(
    network,
    *,
    lock,
    source_ctx,
    cleanup: contextlib.ExitStack,
    on_copy_locked: Callable[[Any], None] | None = None,
) -> PrivateStudy:
    """Copy ``network`` under ``lock`` and bind a private solving context.

    ``cleanup`` owns everything this sets up: the snapshot is removed and the
    binding undone when it closes, however the study ends (GK A G4). The
    rmtree callback is registered inside the hold, right after the snapshot,
    so a raise anywhere after it still cleans up.

    ``on_copy_locked(live)`` runs at the end of the hold (still under
    ``lock``), for a caller that must read the live network atomically with
    the copy.
    """
    from services import dirty_state
    from services.adequacy import front_runner
    from services.adequacy.redundancy import _detach_solver_model
    from services.project_context import ProjectContext
    from services.adequacy.ram_inputs import maintenance_note, not_modelled_note
    from services.pypsa_service import PyPSAService

    with lock:
        _detach_solver_model(network)
        live, copy = network, network.copy()
        project_dir = getattr(source_ctx, "storage_dir", None)
        snap, digests = front_runner._snapshot_sidecars(project_dir)
        cc_note = not_modelled_note(project_dir)
        mw_note = maintenance_note(project_dir)
        if snap:
            cleanup.callback(shutil.rmtree, snap, ignore_errors=True)
        revision = dirty_state.revision(source_ctx) if source_ctx is not None else 0
        if on_copy_locked is not None:
            on_copy_locked(live)
    # Its solves find their project through this context: the sidecar snapshot
    # for `solve_target_context()`'s readers, the revision read in the hold,
    # and a transient registry of its own. The binding is undone before the
    # snapshot is removed (the stack unwinds in reverse).
    ctx = ProjectContext(network=copy, storage_dir=snap, network_revision=revision)
    cleanup.enter_context(PyPSAService.solving_context(ctx))
    return PrivateStudy(
        ctx=ctx,
        live=live,
        revision=revision,
        digests=digests,
        project_dir=project_dir,
        common_cause_note=cc_note,
        maintenance_note=mw_note,
    )


# ── the study runners' shared words and checks (template-e2e 59 (2)) ────────

# `base_restore_status` of a study that ran on a private copy and so had no
# closing re-solve to make: the live network was never touched.
RESTORE_NOT_NEEDED = "not_needed (private copy)"
# `base_restore_status` of a `restore="final"` loop whose final apply was
# withheld: the project was edited (or the study replaced) during the run, so
# no setting was written and nothing was re-solved.
FINAL_WITHHELD = "withheld (network edited during the run)"

# The record key that says the record carries a `study_basis` freshness basis
# (`project_dir`, `sidecar_digests`), read by `study_state.edited_since`.
# Not "basis": the loops' records already use that key for the time basis.
FRESHNESS_KEY = "freshness_basis"
FRESHNESS_STUDY_BASIS = "study_basis"


def closing_solve_ran(word) -> bool:
    """Whether a record's ``base_restore_status`` names a closing solve that
    ran: False when there was none (no word, a private copy, a withheld
    final apply)."""
    return word is not None and word not in (RESTORE_NOT_NEEDED, FINAL_WITHHELD)


def closing_solve(cfg, live_n, lock, state_update) -> str:
    """Solve the project's own network once with ``cfg`` and publish it as a
    normal run does: the previous run's results and cost go first, and the
    cost shown afterwards is this solve's, or none when it gave no plan. The
    caller holds ``lock``. Returns the solver's word."""
    import queue
    import threading
    import time

    from routers.simulation import _compute_run_objective
    from services import dirty_state
    from services.project_context import cleared_result_state
    from services.solver_service import run_simulation

    publish = state_update or (lambda **kw: None)
    publish(
        condition=None,
        objective=None,
        solve_time=None,
        last_failure=None,
        **cleared_result_state(),
    )
    started = time.time()
    status, word, cost = "failed", None, None
    try:
        status, condition = run_simulation(
            cfg,
            live_n,
            lock,
            threading.Event(),
            queue.SimpleQueue(),
            state_update=state_update,
        )
        word = str(condition or status)
        if status in ("ok", "optimal"):
            cost = _compute_run_objective(live_n, cfg)
            dirty_state.mark_dirty()
    finally:
        publish(
            status="completed" if status in ("ok", "optimal") else "failed",
            condition=word,
            objective=cost,
            solve_time=round(time.time() - started, 2),
        )
    return word


def pin_project(ctx) -> None:
    """Bind ``ctx`` as the active project for the rest of this worker.

    The worker runs in a copy of the request's contextvars, and a chat turn's
    binding cell is shared by reference with that copy, so a project switch
    in the turn would move ``get_solver_state()`` / ``get_solver_state_lock()``
    (and the final apply's ``state_update``) to another project mid-study.
    Clearing the cell and binding the captured project keeps every write on
    the project the study started on (`run_gates._on`'s pattern). Call it
    only in the worker's own context copy."""
    from services.pypsa_service import PyPSAService

    PyPSAService._turn_cell.set(None)
    PyPSAService.bind_request_context(ctx)


def write_if_current(ctx, key: str, record: dict, update=None, **fields) -> bool:
    """A study worker's one way to write its record (K3): under the record's
    lock (``ctx.solver_state_lock``), and only while ``record`` is still the
    study slot ``key`` of ``ctx``. ``update(record)`` runs first, for a write
    computed from the record; then ``fields`` are set. A replaced record is
    never written. Returns whether the write landed."""
    with ctx.solver_state_lock:
        if ctx.solver_state.get(key) is not record:
            return False
        if update is not None:
            update(record)
        record.update(fields)
        return True


def mark_basis(record: dict, ctx, private: PrivateStudy, key: str, *, ram_basis: dict | None = None) -> None:  # fmt: skip
    """Put the study's freshness basis on ``record`` (while it is still the
    slot ``key``'s): the project dir, the snapshot's `study_basis` (read once)
    and the marker `edited_since` reads; ``common_cause_note`` when the
    project stores common-cause groups, ``maintenance_note`` when it stores
    maintenance windows. A study that counts both (E4-22) gives the
    ``ram_basis`` it read instead: an edit of them makes it out of date."""
    from services.adequacy import study_rules
    from services.adequacy.ram_inputs import mw_note_field, note_field

    basis = private.basis
    write_if_current(
        ctx,
        key,
        record,
        project_dir=private.project_dir,
        sidecar_digests=basis,
        **{FRESHNESS_KEY: FRESHNESS_STUDY_BASIS},
        **study_rules.mark(),
        # Stored common-cause groups this study's engines do not model (DC
        # chain 72 1b); no key at all without groups, so records stay as were.
        # Nor do they model the stored maintenance windows (DC chain 72 2b).
        **(
            {
                **note_field(private.common_cause_note),
                **mw_note_field(private.maintenance_note),
            }
            if ram_basis is None
            else {"ram_inputs_basis": ram_basis}
        ),
    )


def is_current(ctx, key: str, record: dict) -> bool:
    """Whether ``record`` is still the study slot ``key`` of ``ctx``."""
    with ctx.solver_state_lock:
        return ctx.solver_state.get(key) is record


def final_apply_allowed(ctx, key: str, record: dict, revision: int) -> bool:
    """A `restore="final"` loop's gate, read under the project's shared
    mutation lock (the caller holds it). All of these must hold:

    - the project's revision is still the one its preflight read (any edit,
      a solver-config write included, withholds it; GK A (53) 2);
    - the solve sidecars the study read are unchanged: the record's
      `study_basis` is checked as `study_state.edited_since` checks it, and a
      stale (True) or unknown (None) basis withholds it (GK A (53) 1);
    - so are the common-cause groups and maintenance windows it drew (E4-22);
    - the record is still the slot's own (K3).
    """
    from services import dirty_state
    from services.adequacy.front_runner import study_basis_changed
    from services.adequacy.ram_inputs import inputs_changed, record_basis

    if dirty_state.revision(ctx) != revision:
        return False
    if inputs_changed(record.get("project_dir"), record_basis(record)):
        return False
    if (
        study_basis_changed(record.get("project_dir"), record.get("sidecar_digests"))
        is not False
    ):
        return False
    return is_current(ctx, key, record)
