"""`GET /api/results/scuc`: the generator-contingency SCUC result of the active project's last solve (DC study
chain 22, PR B), from `services/solver/scuc_view.py`.

Read only: it takes no mutation lock, writes nothing and solves nothing. It reads ``n.meta`` through `ctx_read`
(a 409 ``network_busy`` while a gated write runs) and answers 409 ``solver_in_flight`` while a solve runs, when
the record is still being written.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

router = APIRouter()


@router.get("/scuc")
def get_scuc() -> dict:
    """Which losses the last run covered, its response time, and the runtime of every build."""
    from routers.results import _solver_in_flight
    from services.network_read import ctx_read
    from services.pypsa_service import PyPSAService
    from services.solver import scuc_view

    if _solver_in_flight():
        raise HTTPException(
            409,
            {
                "code": "solver_in_flight",
                "error_kind": "solver_in_flight",
                "message": "A run is in progress. Read this after it ends.",
            },
        )
    return ctx_read(PyPSAService.get_active_context(), scuc_view.read)
