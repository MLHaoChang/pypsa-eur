"""One site location feeds the buses (DC COH 06).

Confirming the project's site anchor (§1 "Confirm coordinates", or the create
form) is the one place the location is set. This puts it on the open network:
every bus that was never placed (`_bus_coord` is None: PyPSA's 0/0 default or a
non-finite pair) takes the anchor's longitude and latitude, so the readiness
blocker, the Topology check and the map agree. A bus the user placed keeps its
coordinates. A project that is not the open one has its anchor written only: the
response says its buses are ``not_loaded`` (they are filled when the anchor is
next confirmed on the open project).
"""

from __future__ import annotations

import logging
import math

logger = logging.getLogger(__name__)


def unset_buses(n) -> list[str]:
    from services.network_geometry import _bus_coord

    return [b for b in n.buses.index if _bus_coord(n, b) is None]


class UndoStep:
    """One undo step for a whole confirm: the bus fill and the ambient re-derive
    share it, so one undo restores both. Taken at the first change, never twice,
    and dropped when nothing changed."""

    def __init__(self) -> None:
        self.pushed = False

    def take(self) -> None:
        from services.network_undo import push_undo_snapshot

        if not self.pushed:
            push_undo_snapshot()
            self.pushed = True

    def drop(self) -> None:
        from services.undo_service import pop as pop_undo

        if self.pushed:
            pop_undo()
            self.pushed = False


def write_confirmed(project, body, expected_revision) -> dict:
    """`PUT .../site-anchor` for the route and the chat tool: the anchor, then
    (for a confirmed anchor) the buses and the ambient. The route's own lock and
    ACL checks have already run; the harness hold is checked here, before
    anything is written, because this write also edits the network.

    Returns the anchor document plus ``site_location``, each part's outcome:
    ``anchor`` ``saved``; ``buses`` ``placed`` | ``unchanged`` | ``not_loaded`` |
    ``failed``; ``ambient`` ``updated`` | ``unchanged`` | ``not_applicable`` |
    ``skipped`` | ``failed``; ``timezone`` ``set`` | ``unchanged`` | ``kept`` (the
    user's own zone) | ``stale`` | ``failed``. A part never claims more than it did."""
    import uuid

    from fastapi import HTTPException

    from services import harness_locks
    from services.site_scene import anchor

    try:
        pid = uuid.UUID(project.uuid)
    except (TypeError, ValueError):
        pid = None
    if pid is not None and harness_locks.refuses(pid):
        raise HTTPException(status_code=409, detail=harness_locks.detail())
    doc = anchor.write_anchor(project.directory, body, expected_revision)
    stored = doc.get("anchor")
    outcome = {
        "anchor": "saved",
        "buses": "not_confirmed",
        "ambient": "not_confirmed",
        "timezone": "not_confirmed",
    }
    if stored and stored.get("confirmed"):
        step = UndoStep()
        try:
            names = apply_confirmed_anchor(
                project.name, stored["lat"], stored["lng"], step
            )
            outcome["buses"] = (
                "not_loaded" if names is None else "placed" if names else "unchanged"
            )
        except Exception:  # noqa: BLE001 - the anchor is saved; say the buses are not
            logger.exception("placing the buses at the site location failed")
            outcome["buses"] = "failed"
        if stored.get("source") != anchor.EXAMPLE:
            try:
                from services import example_site

                moved = example_site.move(
                    project.name, project.directory, stored["lat"], stored["lng"], step
                )
                if moved:
                    outcome["example"] = moved
                    doc = anchor.read_anchor(project.directory)
            except Exception:  # noqa: BLE001 - the record is kept: confirming again retries
                logger.exception("moving the example site failed")
                outcome["example"] = {"state": "failed"}
        try:
            outcome["ambient"], reason, moved = rederive_ambient(
                project.name,
                project.directory,
                stored["lat"],
                step,
                registry_key=project.registry_key,
            )
            if reason:
                outcome["ambient_reason"] = reason
            if moved:
                outcome["critical_bus"] = moved
        except Exception:  # noqa: BLE001
            logger.exception("re-deriving the ambient from the site location failed")
            outcome["ambient"] = "failed"
        try:
            from services import site_timezone

            outcome["timezone"] = site_timezone.derive_and_store(
                project.name, project.directory, stored["lat"], stored["lng"]
            )
            if outcome["timezone"] == "set":
                doc = anchor.read_anchor(project.directory)
        except Exception:  # noqa: BLE001
            logger.exception("deriving the site time zone failed")
            outcome["timezone"] = "failed"
    return {**doc, "site_location": outcome}


def apply_confirmed_anchor(
    project_name: str, lat: float, lng: float, step: UndoStep | None = None
) -> list[str] | None:
    """Fill the unset buses of the open project's network; return their names
    (empty: nothing was unset), or None when the project is not the open one.

    The residency is read inside the lock that does the write. One undo step,
    taken only when a bus changes."""
    from services import dirty_state
    from services.pypsa_service import PyPSAService

    step = step or UndoStep()
    if not (math.isfinite(lat) and math.isfinite(lng)):
        return []
    with PyPSAService.get_lock():
        ctx = PyPSAService.get_active_context()
        if ctx.loaded_project != project_name or ctx.network is None:
            return None
        names = unset_buses(ctx.network)
        if not names:
            return []
        step.take()
        try:
            ctx.network.buses.loc[names, "x"] = lng
            ctx.network.buses.loc[names, "y"] = lat
        except Exception:
            step.drop()
            raise
        dirty_state.bump_inputs(ctx)
        dirty_state.bump_revision(ctx)
        dirty_state.mark_dirty(ctx)
    return names


# One clause each, lower case with a full stop: the §1 note composes
# "The ambient temperature was not re-derived: <reason>".
_SKIP_REASONS = {
    "study_running": "a study is running on this project.",
    "project_not_open": "the project is not open.",
    "dc_series_edited": "the IT load or cooling series was edited by hand.",
    "dc_range_shortened": "the project's time steps leave out part of the stored load.",
}
_SKIP_SHARE = "the typed critical share is below the IT load; raise or clear it in the Data centre card."
_SKIP_FALLBACK = "the data-centre settings did not accept the change."


def rederive_ambient(
    project_name: str,
    project_dir,
    lat: float,
    step: UndoStep | None = None,
    registry_key: str | None = None,
) -> tuple[str, str | None, dict | None]:
    """Re-draw a data-centre project's ambient from the anchor's latitude (the
    `PUT .../dc-load {site_latitude}` rule: fields the user entered stay). Returns
    ``updated``, ``unchanged``, ``not_applicable`` (not a data-centre project) or
    ``skipped`` (a study is running, or the IT/cooling series were edited by
    hand). Returns ``(outcome, reason, critical_bus)``; the reason is set only for
    ``skipped`` and says why, ``critical_bus`` only when the re-draw moved the
    critical bus to the IT load (``update_dc_load``). A study counts when it runs in the active context or in the
    project's own registry context, as `PUT .../dc-load` checks."""
    from fastapi import HTTPException

    from services import dirty_state
    from services.adequacy.dc_backup import DcBackupError, project_spec
    from services.dc_load_update import DcLoadUpdateError, update_dc_load
    from services.dispatch_status import clear_dispatch
    from services.pypsa_service import PyPSAService

    from routers.projects import _eh_templates_module

    step = step or UndoStep()
    tpl = _eh_templates_module()
    if tpl is None:
        return "not_applicable", None, None
    try:
        project_spec(project_dir, tpl)
    except DcBackupError:
        return "not_applicable", None, None
    try:
        own = PyPSAService.get_context(registry_key) if registry_key else None
        if own is not None:
            PyPSAService.refuse_if_study_running("move the site", ctx=own)
        PyPSAService.refuse_if_study_running("move the site")
        ctx = PyPSAService.get_active_context()
        resident = ctx.loaded_project == project_name and ctx.network is not None
        with PyPSAService.get_lock():
            # A step the bus fill already took covers this change too.
            fresh = resident and not step.pushed
            if resident:
                step.take()
            try:
                out = update_dc_load(
                    project_dir,
                    tpl,
                    {"site_latitude": lat},
                    ctx.network if resident else None,
                )
            except Exception:
                if fresh:
                    step.drop()
                raise
            if out["series_changed"]:
                clear_dispatch(ctx.network)
                dirty_state.bump_inputs(ctx)
                dirty_state.bump_revision(ctx)
                dirty_state.mark_dirty(ctx)
                return "updated", None, out.get("critical_bus")
            if fresh:
                step.drop()
            return "unchanged", None, None
    except DcLoadUpdateError as e:
        if e.field == "dc_load.critical_share":
            return "skipped", _SKIP_SHARE, None
        return "skipped", _SKIP_REASONS.get(e.kind, _SKIP_FALLBACK), None
    except HTTPException:
        return "skipped", _SKIP_REASONS["study_running"], None
