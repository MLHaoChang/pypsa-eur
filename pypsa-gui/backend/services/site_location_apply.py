"""One site location feeds the buses (DC COH 06).

Confirming the project's site anchor (§1 "Confirm coordinates", or the create
form) is the one place the location is set. This puts it on the open network:
every bus that was never placed (`_bus_coord` is None: PyPSA's 0/0 default or a
non-finite pair) takes the anchor's longitude and latitude, so the readiness
blocker, the Topology check and the map agree. A bus the user placed keeps its
coordinates. A project that is not the open one has its anchor written only; its
buses are filled when it is next confirmed on the open project.
"""

from __future__ import annotations

import math


def unset_buses(n) -> list[str]:
    from services.network_geometry import _bus_coord

    return [b for b in n.buses.index if _bus_coord(n, b) is None]


def apply_confirmed_anchor(project_name: str, lat: float, lng: float) -> list[str]:
    """Fill the unset buses of the open project's network; return their names.

    One undo step, taken only when a bus changes. Refused (nothing written) with
    a study running, like any network edit."""
    from services import dirty_state
    from services.network_undo import push_undo_snapshot
    from services.pypsa_service import PyPSAService
    from services.undo_service import pop as pop_undo

    if not (math.isfinite(lat) and math.isfinite(lng)):
        return []
    ctx = PyPSAService.get_active_context()
    if ctx.loaded_project != project_name or ctx.network is None:
        return []
    with PyPSAService.get_lock():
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
    ``updated``, ``unchanged`` or ``skipped`` (not a data-centre project, or the
    ambient could not follow: a study is running, or the IT/cooling series were
    edited by hand). Never raises: the anchor write has already succeeded."""
    from services import dirty_state
    from services.adequacy.dc_backup import DcBackupError, project_spec
    from services.dc_load_update import update_dc_load
    from services.dispatch_status import clear_dispatch
    from services.network_undo import push_undo_snapshot
    from services.pypsa_service import PyPSAService
    from services.undo_service import pop as pop_undo

    from routers.projects import _eh_templates_module

    tpl = _eh_templates_module()
    if tpl is None:
        return "skipped"
    try:
        project_spec(project_dir, tpl)
    except DcBackupError:
        return "skipped"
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
    except Exception:  # noqa: BLE001 - see the docstring
        return "skipped"
