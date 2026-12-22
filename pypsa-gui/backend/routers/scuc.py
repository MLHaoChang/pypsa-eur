"""`GET /api/results/scuc`: the generator-contingency SCUC result of the run the results pages serve (DC study
chain 22, PR B), from `services/solver/scuc_view.py`.

Read only: it takes no mutation lock, writes nothing and solves nothing. Like the other results readers, it
serves the run `results._results_run` picks: live, its solve's kept copy when the inputs changed since, or the
finished study's. The pick, the read and the verdict run inside one `ctx_read` (a 409 ``network_busy`` while a
gated write runs), and it answers 409 ``solver_in_flight`` while a solve runs.

`X-Results-State` is ``out_of_date`` on an earlier run's result and ``unknown`` on one whose inputs no solve
recorded. An out-of-date run no reader can serve (no kept copy, or its dispatch was cleared) answers
``{title, on, out_of_date}`` with no figures and no header: a 200 with the header tells the screens the last
run's figures are being served.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response

router = APIRouter()

_HEADER = {"out_of_date": "out_of_date", "not_compared": "unknown"}


@router.get("/scuc")
def get_scuc(response: Response) -> dict:
    """Which losses the last run covered, its response time, and the runtime of every build."""
    from routers import results as R
    from services.dc_energization_timeline import run_state
    from services.network_read import ctx_read
    from services.pypsa_service import PyPSAService
    from services.solver import scuc_view

    if R._solver_in_flight():
        raise HTTPException(
            409,
            {
                "code": "solver_in_flight",
                "error_kind": "solver_in_flight",
                "message": "A run is in progress. Read this after it ends.",
            },
        )
    ctx = PyPSAService.get_active_context()

    def read(n):
        run = R._results_run()
        out = scuc_view.read(n if run is None else run.network)
        # The kept copy's header is the middleware's (`results_source_middleware`), and a study's run is current.
        if not out["on"] or (run is not None and run.source != "live"):
            return out, None
        state = run_state(ctx)
        if run is None and state == "out_of_date":
            return {"title": out["title"], "on": True, "out_of_date": True}, None
        return out, _HEADER.get(state)

    out, state = ctx_read(ctx, read)
    if state is not None:
        response.headers["X-Results-State"] = state
    return out
