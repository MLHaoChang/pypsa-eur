"""Read-only per-asset results. Two endpoints; all logic lives in the service."""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query

from services.asset_results import service as svc
from services.asset_results.registry import ALL_CLASSES, CATEGORY_IDS
from services.pypsa_service import PyPSAService
from services.http_filenames import content_disposition

logger = logging.getLogger("pypsa_gui.asset_results")

router = APIRouter()


def _served_run():
    """``(network, build_response kwargs)``: the live network, or while its kept run is stale the copy its
    solve kept with that solve's own config and price limit, so an asset reads that run's own figures
    labelled out of date (provenance-graph 14) and never pairs them with settings edited since."""
    from harness.solve_validity import solved_price_limit
    from routers.results import _stale_run_snapshot

    n = PyPSAService.get_network()
    run = _stale_run_snapshot(n)
    if run is None:
        return n, {}
    return run.network, {
        "solver_config": run.cfg,
        "price_limit": solved_price_limit(run.state, run.network),
    }


@router.get("/assets", operation_id="list_asset_results_assets")
def list_assets():
    """Every selectable asset, transient rows filtered out."""
    return {"assets": svc.list_assets(PyPSAService.get_network())}


@router.get("/{component_class}/{name}/export.xlsx",
            operation_id="export_asset_results_xlsx")
def export_asset_results_xlsx(
    component_class: str,
    name: str,
    scope: str = Query("view"),
    category: str = Query("summary"),
    metrics: str = Query(""),
    source: str = Query("lopf"),
    from_: str | None = Query(None, alias="from"),
    to: str | None = Query(None),
    period: str | None = Query(None),
    mode: str = Query("chronological"),
):
    from fastapi.responses import Response

    from services.asset_results import export as xls

    if component_class not in ALL_CLASSES:
        raise HTTPException(404, f"Unknown component class '{component_class}'")
    if scope not in xls.SCOPES:
        raise HTTPException(422, f"Unknown scope '{scope}'")
    if category not in CATEGORY_IDS:
        raise HTTPException(422, f"Unknown category '{category}'")
    # Same validation the sibling read endpoint applies — a bad `mode` would
    # otherwise fall through to the chronological branch and silently export a
    # different shape than the caller asked for.
    if mode not in svc.VIEW_MODES:
        raise HTTPException(422, f"Unknown view mode '{mode}'")
    if source not in ("lopf", "ac_pf"):
        source = "lopf"  # fail soft, matching every other results endpoint

    from services.network_read import ctx_read

    metric_ids = [m for m in (metrics.split(",") if metrics else []) if m]

    def build(n) -> bytes:
        df = getattr(n, svc.C.attr_for(component_class))
        if name not in df.index:
            raise HTTPException(404, f"No {component_class} named '{name}'")
        return xls.build_workbook(
            n, component_class, name, scope=scope, category=category,
            metric_ids=metric_ids, source=source, from_iso=from_, to_iso=to,
            period=period, mode=mode, project=PyPSAService.get_loaded_project(),
        )

    # AA 39: a durable file, so read through the context's write epoch.
    blob = ctx_read(PyPSAService.get_active_context(), build)
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name)
    fname = f"{safe}_{category}.xlsx"
    return Response(
        content=blob,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": content_disposition(fname)},
    )


@router.get("/{component_class}/{name}", operation_id="get_asset_results")
def get_asset_results(
    component_class: str,
    name: str,
    category: str = Query("summary"),
    metrics: str = Query(""),
    source: str = Query("lopf"),
    from_: str | None = Query(None, alias="from"),
    to: str | None = Query(None),
    period: str | None = Query(None),
    mode: str = Query("chronological"),
):
    if component_class not in ALL_CLASSES:
        raise HTTPException(404, f"Unknown component class '{component_class}'")
    if category not in CATEGORY_IDS:
        raise HTTPException(422, f"Unknown category '{category}'")
    if mode not in svc.VIEW_MODES:
        raise HTTPException(422, f"Unknown view mode '{mode}'")
    if source not in ("lopf", "ac_pf"):
        source = "lopf"  # fail soft, matching every other results endpoint

    n, run_kwargs = _served_run()
    df = getattr(n, svc.C.attr_for(component_class))
    if name not in df.index:
        raise HTTPException(404, f"No {component_class} named '{name}'")

    metric_ids = [m for m in (metrics.split(",") if metrics else []) if m]
    try:
        return svc.build_response(
            n, component_class, name, category=category, metric_ids=metric_ids,
            source=source, from_iso=from_, to_iso=to, period=period, mode=mode,
            **run_kwargs,
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("asset results failed for %s/%s", component_class, name)
        raise HTTPException(500, "Failed to compute asset results")
