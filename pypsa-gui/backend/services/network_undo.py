"""
Undo capture / restore path for the network router.

`services/undo_service.py` owns the per-project stack and coalesce window.
This module owns the netcdf + user-ts round-trip that feeds it:

  * ``push_undo_snapshot`` — middleware capture (main.py)
  * ``get_undo_info`` — GET /api/network/undo/info
  * ``apply_undo`` — POST /api/network/undo

Lifted out of ``routers/network.py`` after the profiles sibling (#33). The
router keeps thin FastAPI handlers and re-exports ``_push_undo_snapshot`` as
the identical ``push_undo_snapshot`` object so ``main.py`` and chat_tools stay
unchanged. Never imports ``routers.*``.
"""
from __future__ import annotations

import dataclasses

from fastapi import HTTPException

from services import change_log_service, growth_placeholders
from services.adequacy import unit_size_entry
from services.pypsa_service import PyPSAService
from services.user_timeseries import (
    _backup_network_ts_to_user_ts,
    _reapply_user_ts_to_network,
    _restore_user_ts,
    _serialize_user_ts,
    _user_ts,
    _user_ts_lock,
    _user_ts_meta,
)


def push_undo_snapshot(taken: dict | None = None):
    """
    Capture current network + user-ts state and push onto the undo stack.
    ``taken``: see ``undo_service.push``.
    Returns the entry's ``undo_service.discard`` token, or None when skipped.

    Called by the HTTP middleware in main.py before every mutating request so
    that the state *before* each change is always restorable. The middleware
    runs us in a worker thread to keep the event loop responsive, so we must
    hold the PyPSA lock for the duration of the export — otherwise a
    concurrent mutation could rewrite the network mid-snapshot.

    PyPSA ≥ 1.0's export_to_netcdf requires a real file path (its context
    manager's __exit__ calls Path(self.path) which rejects BytesIO with a
    TypeError). We write to a temp file and read the bytes back.
    """
    import logging as _logging
    import pathlib
    import tempfile

    from services import undo_service
    try:
        with PyPSAService.get_lock():
            n = PyPSAService.get_network()
            # Into the undo snapshot's own copy: a series the store takes in here
            # would be written back over the coming edit by the next save.
            with _user_ts_lock:
                store, meta = _user_ts.copy(), _user_ts_meta.copy()
            _backup_network_ts_to_user_ts(n, store, meta)
            with tempfile.NamedTemporaryFile(suffix=".nc", delete=False) as f:
                tmp = pathlib.Path(f.name)
            try:
                with PyPSAService.get_netcdf_io_lock():
                    PyPSAService.export_network_to_netcdf(n, tmp)
                netcdf_bytes = tmp.read_bytes()
            finally:
                tmp.unlink(missing_ok=True)
            user_ts_payload = _serialize_user_ts(store, meta)
            template_meta = growth_placeholders.snapshot_meta()
            profile_cutouts = _snapshot_cutouts()
            from services import dc_candidates

            candidate_config = dc_candidates.snapshot_config(
                PyPSAService.get_active_context())
            with PyPSAService.get_solver_state_lock():
                unit_sizes = unit_size_entry.stored(
                    PyPSAService.get_solver_state().get("solver_config"))
        return undo_service.push(netcdf_bytes, user_ts_payload, template_meta,
                                 profile_cutouts, candidate_config, unit_sizes, taken)
    except Exception as exc:
        # Log instead of swallowing silently so future regressions are visible.
        _logging.getLogger(__name__).warning("undo snapshot skipped: %s", exc)
        return None


def get_undo_info():
    """
    Return undo-stack telemetry: depth + memory usage.

    `memory_bytes` / `max_bytes` let the frontend surface a "Undo memory:
    X / Y MB" hint when the stack is approaching the byte budget — useful
    on multi-period sector-coupled networks where each snapshot is large
    enough that the byte-eviction path can trim deep undo history
    invisibly otherwise.
    """
    from services import dirty_state, undo_service
    in_file = dirty_state.in_file()
    unsaved = dirty_state.unsaved()
    return {
        "depth": undo_service.depth(),
        # NOT `depth > 0`. Undo depth answers "how many undoable edits since the
        # last save"; this answers "does memory differ from disk". A solved
        # project has depth 0 and unsaved True, which is the whole reason this
        # field exists — see the 2026-08-27 unsaved-results spec.
        "unsaved": unsaved,
        # Right after an autosave this is True while `unsaved` stays True: the
        # work is in the file, and the undo steps are kept.
        "in_file": not unsaved if in_file is None else in_file,
        "memory_bytes": undo_service.memory_bytes(),
        "max_bytes": undo_service.MAX_BYTES,
        "max_steps": undo_service.MAX_STEPS,
        # P33b: the per-project edit counter. Polled here (every 3 s by three
        # always-mounted readers) so the Guided hub surfaces learn of an edit
        # without a poll of their own.
        "network_revision": dirty_state.revision(),
    }


def apply_undo():
    """Restore the network to the state before the most recent mutating operation."""
    import pathlib
    import tempfile

    from services import undo_service

    # ★ Precheck BEFORE the destructive pop (Phase 11 review, BLOCKER 1).
    # `undo_service.pop_entry()` removes the entry from the stack and returns it; a
    # 409 raised after it discards that entry, so two refused Ctrl-Z presses
    # during a study emptied a two-deep undo stack while changing nothing.
    # /api/network/undo is in `_UNDO_EXCLUDE`, so the middleware's
    # push-then-rollback does not cover it either.
    PyPSAService.refuse_if_study_running("undo")
    result = undo_service.pop_entry()
    if result is None:
        raise HTTPException(409, "Nothing to undo")

    netcdf_bytes, user_ts_data = result["netcdf"], result["user_ts"]
    # The gas and fuel-cell candidates' stored rows go back first, in one marker
    # write that can refuse: a step that cannot put them back stays on the stack
    # and changes nothing (GK B (100) 1, DC COH 12b).
    from services import dc_candidates

    def keep_the_step():
        undo_service.push(netcdf_bytes, user_ts_data, result["template_meta"],
                          result["profile_cutouts"], result["candidate_config"],
                          result["unit_sizes"], result["taken"])

    try:
        candidate_plan = dc_candidates.undo_plan(result)
    except dc_candidates.UndoRefused as exc:
        keep_the_step()
        raise HTTPException(500, str(exc)) from exc
    taken = None
    if result["taken"] is not None:
        from services.integrated_design import take

        try:
            taken = take.Undoing(PyPSAService.get_active_context(), result["taken"])
        except take.Refused as exc:
            if candidate_plan is not None:
                candidate_plan.rollback()
            keep_the_step()
            raise HTTPException(409, str(exc)) from exc
        except Exception as exc:  # whatever it is, the step stays
            if candidate_plan is not None:
                candidate_plan.rollback()
            keep_the_step()
            raise HTTPException(500, "The settings for running without the grid could not be written, so nothing was "
                                     "undone. Try again.") from exc
    # PyPSA ≥ 1.0 import_from_netcdf also requires a path — round-trip via tempfile.
    with tempfile.NamedTemporaryFile(suffix=".nc", delete=False) as f:
        tmp = pathlib.Path(f.name)
        f.write(netcdf_bytes)
    undone = False
    try:
        with PyPSAService.get_lock():
            # First, so that what follows takes the project as it is after the read.
            n = PyPSAService.read_network_file(tmp)
            with PyPSAService.get_solver_state_lock():
                solve = PyPSAService.get_solver_state().get("thread")
            if solve is not None and solve.is_alive():  # started during the read: its results belong to the network as it is
                raise HTTPException(409, "A solve is running on this project, so nothing was undone. "
                                         "Undo again when it has finished.")
            # Undo is an in-place edit of the CURRENT project (not a project
            # switch), so identity must survive it. `reset_network()` clears
            # the binding to None; capture it first and restore it after the
            # re-import, all inside the lock, so a concurrent save never sees
            # the current project momentarily unbound (which would let its
            # `expect` guard fall through and its claim rebind wrongly).
            # Capture the WHOLE binding, not just the name: `reset_network()`
            # drops the tenant identity too, and restoring the name alone would
            # leave the ctx keyed by name in the resident registry — the
            # cross-org collision Step 0a removed.
            prev_binding = PyPSAService.get_binding()
            prev_loaded = prev_binding["name"]
            # ★ P33b 10a: undo is an in-place edit of the same project, so a
            # FINISHED study record survives it. `reset_network()` clears the
            # finished keys on the fresh copy (the right rule for a project
            # switch); capture them here and put them back on the re-keyed
            # ctx below. A running record is carried by reference already.
            from services.project_context import STUDY_KEYS, record_is_running
            prev_state = PyPSAService.get_solver_state()
            finished = {
                k: prev_state.get(k) for k in STUDY_KEYS
                if prev_state.get(k) is not None
                and not record_is_running(prev_state.get(k))
            }
            had = unit_size_entry.names(PyPSAService.get_network())
            PyPSAService.reset_network(carry="same", network=n)  # same project, in place
            undone = True
            PyPSAService.set_binding(prev_binding)
            # ★ P33b step 0 (D-5): under session routing `reset_network()`
            # published the re-imported ctx into the session's SCRATCH slot
            # (`_publish_active` routes an unbound ctx there) and
            # `set_binding` stamps identity without re-keying — so the
            # project's `org:uuid` slot kept the PRE-undo ctx and the next
            # request read the edit back. Move the ctx to the slot its
            # identity implies, inside the lock. An unbound draft has no key
            # and stays in scratch (`rekey_context` is a no-op).
            PyPSAService.rekey_context(PyPSAService.get_active_context())
            if finished:
                with PyPSAService.get_solver_state_lock():
                    PyPSAService.get_solver_state().update(finished)
            if prev_loaded:
                try:
                    n.name = prev_loaded
                except Exception:
                    pass
    except BaseException:
        if candidate_plan is not None:
            candidate_plan.rollback()
        if taken is not None:
            taken.rollback()
        if not undone:
            keep_the_step()
        raise
    finally:
        tmp.unlink(missing_ok=True)

    _restore_user_ts(user_ts_data)
    n = PyPSAService.get_network()
    _reapply_user_ts_to_network(n)
    # An undone series edit leaves its growth placeholder as it was (C3).
    with PyPSAService.get_lock():
        not_restored = growth_placeholders.restore_meta(result["template_meta"])
        # Under the lock a save's metadata.json rewrite holds (GK B3 #2).
        _restore_cutouts(result.get("profile_cutouts"))
        # The undo stack holds the network, not the solver config: the load
        # growth multipliers follow the restored periods (homer-parity 04a).
        from services.solver.load_growth import follow_network

        follow_network(PyPSAService.get_active_context())
        # So do the unit sizes the solver config holds by name (E4-56).
        state = PyPSAService.get_solver_state()
        with PyPSAService.get_solver_state_lock():
            cfg = state.get("solver_config")
            sizes = unit_size_entry.undone(n, had, cfg, result["unit_sizes"])
            if sizes is not None:
                state["solver_config"] = dataclasses.replace(
                    cfg, **{unit_size_entry.FIELD: sizes})
        # The candidates' finance entries go back with their marker rows (DC COH 12b).
        if candidate_plan is not None:
            candidate_plan.finish(PyPSAService.get_active_context())
        if taken is not None:
            taken.finish(PyPSAService.get_active_context())
    change_log_service.log("undo", "Network", "", "Undone last action")
    out = {"undone": True, "remaining": undo_service.depth()}
    if not_restored:
        # The network is back but the growth rows are not: never fully done
        # (GK B K4, UM10-UNDO-1).
        out["template_meta"] = {"restored": False, "reason": not_restored}
    if taken is not None and taken.notes:
        out["notes"] = taken.notes
    return out


def _snapshot_cutouts() -> dict | None:
    """The active project's cutout record for the undo entry (project-io 03)."""
    from services.network_lengths import active_project_dir
    from services.profile_gen import weather_prefs

    project_dir = active_project_dir()
    return None if project_dir is None else weather_prefs.snapshot_cutouts(project_dir)


def _restore_cutouts(snapshot: dict | None) -> None:
    """Put back the cutout record with the profile it describes (GK B3 A1).
    The network is already back, so a failure is logged, never raised."""
    import logging as _logging

    from services.network_lengths import active_project_dir
    from services.profile_gen import weather_prefs

    project_dir = active_project_dir()
    if project_dir is None:
        return
    try:
        weather_prefs.restore_cutouts(project_dir, snapshot)
    except OSError:
        _logging.getLogger(__name__).warning(
            "undo: cutout record of %s not restored", project_dir, exc_info=True)


# Alias for the middleware / facade identity pin.
_push_undo_snapshot = push_undo_snapshot
