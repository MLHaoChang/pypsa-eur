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
    """`{"scenarios": [{name, project_id, state, npv, reason, message}], "omitted": [{name,
    project_id, why, message}]}` for `party`: a row per sensitivity run of the open project and per
    scenario branched from it that has a stored case report (SCU15D-SCOPE-1), empty when it has none or
    nothing is solved. `state` is one of `services.results_workbook.party_scenarios.STATES`; `npv` is
    set only for `figure`. `omitted` names a branched scenario with no stored case; `why` is the bare reason, `message` the sentence; at most `MAX_CASES` branches are read and `not_read` counts the rest and `read_cap` is the cap."""
    from routers.results import _dispatch_ready, _workbook_readers, _workbook_scenarios
    from routers.simulation import _solver_in_flight, _state
    from harness import sensitivity_comparison as sc
    from services import chat_tools
    from services.network_read import ctx_read
    from services.results_workbook.party_scenarios import (
        gather_branched,
        party_scenario_rows,
    )
    from services.results_workbook.scenarios import Scenarios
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
            return {
                "scenarios": [],
                "omitted": [],
                "not_read": 0,
                "read_cap": sc.MAX_CASES,
            }
        cfg = _state.get("solver_config")
        previous = chat_tools.acting_user_id()
        chat_tools.set_acting_user(str(user.id))
        try:
            scen = _workbook_scenarios(cfg, n, solve_freshness())
            pid = getattr(PyPSAService.get_active_context(), "project_uuid", None)
            try:  # only the base not being a saved project raises 404: a scratch network
                branched, omitted, not_read = (
                    gather_branched(str(pid), **_workbook_readers())
                    if pid
                    else ([], [], 0)
                )
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                branched, omitted, not_read = [], [], 0
        except HTTPException:
            raise
        finally:
            chat_tools.set_acting_user(previous)
        rows = party_scenario_rows(scen, party)
        rows += party_scenario_rows(Scenarios(runs=branched), party)
        return {
            "scenarios": sorted(rows, key=lambda r: r["name"].lower()),
            "omitted": omitted,
            "not_read": not_read,
            "read_cap": sc.MAX_CASES,
        }

    return ctx_read(PyPSAService.get_active_context(), read)
