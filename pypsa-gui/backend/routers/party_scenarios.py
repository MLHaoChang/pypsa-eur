"""GET /api/results/party-scenarios: one party's NPV across the project's scenarios
(site-commercial-ux 15, K5 slice 2).

Read from each scenario's own stored investment-case report, as the results
workbook's Scenarios sheet reads them: no recalculation. A router of its own,
mounted at /api/results like the reserves and front readers.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from db.models import User
from deps import require_user

router = APIRouter()


@router.get("/party-scenarios")
def get_party_scenarios(
    party: str = Query(..., min_length=1), user: User = Depends(require_user)
):
    """`{"scenarios": [{name, project_id, state, npv, reason, message}]}` for `party`, one row per
    scenario of the open project (empty when it has none or nothing is solved). `state` is one of
    `services.results_workbook.party_scenarios.STATES`; `npv` is set only for `figure`."""
    from routers.results import _dispatch_ready, _workbook_scenarios
    from routers.simulation import _solver_in_flight, _state
    from services import chat_tools
    from services.network_read import ctx_read
    from services.results_workbook.party_scenarios import party_scenario_rows
    from services.solver_service import PyPSAService
    from services.workflow_tools import solve_freshness

    if (
        _solver_in_flight()
    ):  # the network carries the LP's transient transforms, as the workbook route
        raise HTTPException(
            409,
            {
                "error_kind": "results_workbook_stale",
                "message": "A solve is running; read the scenario figures once it finishes.",
            },
        )

    def read(n):
        if not _dispatch_ready(n):
            return {"scenarios": []}
        cfg = _state.get("solver_config")
        previous = chat_tools.acting_user_id()
        chat_tools.set_acting_user(str(user.id))
        try:
            scen = _workbook_scenarios(cfg, n, solve_freshness())
        except HTTPException:
            raise
        finally:
            chat_tools.set_acting_user(previous)
        return {"scenarios": party_scenario_rows(scen, party)}

    return ctx_read(PyPSAService.get_active_context(), read)
