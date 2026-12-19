"""`GET /api/results/contingency_dispatch`: the normal and emergency co-optimisation result of the run the results
pages serve (DC study chain 26 PR3), from `services/solver/contingency_dispatch_view.py`. Per event, it gives the
weight, cost, expected shortfall and coverage, plus the normal and emergency cost split and the scope.

Read only: it takes no mutation lock, writes nothing and solves nothing. Like the other results readers, it
serves the run `results._results_run` picks: live, its solve's kept copy when the inputs changed since
(`X-Results-State: out_of_date`), or the finished study's. It answers `_not_solved` (204) when there is none.
The pick and the read run inside one `ctx_read`, so a gated write reads busy (409 ``network_busy``), never a
mix of two networks. A solve in flight is 409 ``solver_in_flight``, as GET /api/results/firm_power.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

router = APIRouter()


@router.get("/contingency_dispatch")
def get_contingency_dispatch():
    """Normal and emergency events of the last solve: per-event cost, shortfall and coverage, and the cost split."""
    from routers import results as R
    from services.network_read import ctx_read
    from services.pypsa_service import PyPSAService
    from services.solver import contingency_dispatch_view

    if R._solver_in_flight():
        raise HTTPException(
            409,
            {
                "code": "solver_in_flight",
                "error_kind": "solver_in_flight",
                "message": "A run is in progress. Read this after it ends.",
            },
        )

    def read(_n):
        run = R._results_run()
        if run is None:
            return R._not_solved()
        return contingency_dispatch_view.read(run.network)

    return ctx_read(PyPSAService.get_active_context(), read)
