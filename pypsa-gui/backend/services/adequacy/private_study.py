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
    (None when there is no snapshot).
    """

    ctx: Any
    live: Any
    revision: int
    digests: dict | None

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
    from services.pypsa_service import PyPSAService

    with lock:
        _detach_solver_model(network)
        live, copy = network, network.copy()
        snap, digests = front_runner._snapshot_sidecars(
            getattr(source_ctx, "storage_dir", None)
        )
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
    return PrivateStudy(ctx=ctx, live=live, revision=revision, digests=digests)
