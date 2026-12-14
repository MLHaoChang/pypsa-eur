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


def write_confirmed(project, body, expected_revision) -> dict:
    """`PUT .../site-anchor` for the route and the chat tool: the anchor, then
    (for a confirmed anchor) the buses and the ambient. The route's own lock and
    ACL checks have already run; the harness hold is checked here, before
    anything is written, because this write also edits the network.

    Returns the anchor document plus ``site_location``, each part's outcome:
    ``anchor`` ``saved``; ``buses`` ``placed`` | ``unchanged`` | ``not_loaded`` |
    ``failed``; ``ambient`` ``updated`` | ``unchanged`` | ``not_applicable`` |
    ``skipped`` | ``failed``. A part never claims more than it did."""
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
    outcome = {"anchor": "saved", "buses": "not_confirmed", "ambient": "not_confirmed"}
    if stored and stored.get("confirmed"):
        try:
            names = apply_confirmed_anchor(project.name, stored["lat"], stored["lng"])
            outcome["buses"] = (
                "not_loaded" if names is None else "placed" if names else "unchanged"
            )
        except Exception:  # noqa: BLE001 - the anchor is saved; say the buses are not
            logger.exception("placing the buses at the site location failed")
            outcome["buses"] = "failed"
        try:
            outcome["ambient"] = rederive_ambient(
                project.name, project.directory, stored["lat"]
            )
        except Exception:  # noqa: BLE001
            logger.exception("re-deriving the ambient from the site location failed")
            outcome["ambient"] = "failed"
    return {**doc, "site_location": outcome}


def apply_confirmed_anchor(
    project_name: str, lat: float, lng: float
) -> list[str] | None:
    """Fill the unset buses of the open project's network; return their names
    (empty: nothing was unset), or None when the project is not the open one.

    The residency is read inside the lock that does the write. One undo step,
    taken only when a bus changes."""
    from services import dirty_state
    from services.network_undo import push_undo_snapshot
    from services.pypsa_service import PyPSAService
    from services.undo_service import pop as pop_undo

    if not (math.isfinite(lat) and math.isfinite(lng)):
        return []
    with PyPSAService.get_lock():
        ctx = PyPSAService.get_active_context()
        if ctx.loaded_project != project_name or ctx.network is None:
            return None
        names = unset_buses(ctx.network)
        if not names:
            return []
        push_undo_snapshot()
        try:
            ctx.network.buses.loc[names, "x"] = lng
            ctx.network.buses.loc[names, "y"] = lat
        except Exception:
            pop_undo()
            raise
        dirty_state.bump_inputs(ctx)
        dirty_state.bump_revision(ctx)
        dirty_state.mark_dirty(ctx)
    return names


def rederive_ambient(project_name: str, project_dir, lat: float) -> str:
    """Re-draw a data-centre project's ambient from the anchor's latitude (the
    `PUT .../dc-load {site_latitude}` rule: fields the user entered stay). Returns
    ``updated``, ``unchanged``, ``not_applicable`` (not a data-centre project) or
    ``skipped`` (a study is running, or the IT/cooling series were edited by
    hand)."""
    from fastapi import HTTPException

    from services import dirty_state
    from services.adequacy.dc_backup import DcBackupError, project_spec
    from services.dc_load_update import DcLoadUpdateError, update_dc_load
    from services.dispatch_status import clear_dispatch
    from services.network_undo import push_undo_snapshot
    from services.pypsa_service import PyPSAService
    from services.undo_service import pop as pop_undo

    from routers.projects import _eh_templates_module

    tpl = _eh_templates_module()
    if tpl is None:
        return "not_applicable"
    try:
        project_spec(project_dir, tpl)
    except DcBackupError:
        return "not_applicable"
    try:
        PyPSAService.refuse_if_study_running("move the site")
        ctx = PyPSAService.get_active_context()
        resident = ctx.loaded_project == project_name and ctx.network is not None
        with PyPSAService.get_lock():
            if resident:
                push_undo_snapshot()
            try:
                out = update_dc_load(
                    project_dir,
                    tpl,
                    {"site_latitude": lat},
                    ctx.network if resident else None,
                )
            except Exception:
                if resident:
                    pop_undo()
                raise
            if out["series_changed"]:
                clear_dispatch(ctx.network)
                dirty_state.bump_inputs(ctx)
                dirty_state.bump_revision(ctx)
                dirty_state.mark_dirty(ctx)
                return "updated"
            if resident:
                pop_undo()
            return "unchanged"
    except (DcLoadUpdateError, HTTPException):
        return "skipped"
