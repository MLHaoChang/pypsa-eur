"""`GET /api/results/scuc/links`: the Links the setting's picker offers. `GET /api/results/scuc`: the generator-contingency SCUC result of the run the results pages serve (DC study
chain 22, PR B), from `services/solver/scuc_view.py`.

Read only: it takes no mutation lock, writes nothing and solves nothing. Like the other results readers, it
serves the run `results._results_run` picks: live, its solve's kept copy when the inputs changed since, or the
finished study's. The pick, the read and the verdict run inside one `ctx_read` (a 409 ``network_busy`` while a
gated write runs), and it answers 409 ``solver_in_flight`` while a solve runs.

The body says ``out_of_date: true`` on every answer of an earlier run, and only there. `X-Results-State` stays
what the other readers send for that run: the middleware's ``out_of_date`` on a kept copy, ``unknown`` here on a
run whose inputs no solve recorded, and nothing on a live run whose solver settings changed since, because one
such header turns on the results band for the whole project (GridSpine coherence 31).

A record with no readable run behind it never gives its figures: after an edit (no kept copy, or its dispatch
was cleared) it answers ``{title, on, out_of_date}``; when nothing tells whether it was edited, ``on`` is False.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response

router = APIRouter()

NO_RUN = (
    "The last run left no results to read. Run again to see which losses it covers."
)


@router.get("/scuc/links")
def get_scuc_links() -> dict:
    """The Links whose loss Losses to cover can name: grid imports, and units or batteries built as a Link; and the
    storage that is no battery."""
    from services.network_read import ctx_read
    from services.pypsa_service import PyPSAService
    from services.solver.scuc import other_storage, pickable_links

    return ctx_read(
        PyPSAService.get_active_context(),
        lambda n: {"links": pickable_links(n), "storage": other_storage(n)},
    )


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
        if not out["on"]:
            return out, None
        if run is None:
            # The other readers' own answer says whether an edit is why no run stands behind the record.
            edited = R._not_solved().headers.get("X-Results-State") == "out_of_date"
            if edited or run_state(ctx) == "out_of_date":
                return {"title": out["title"], "on": True, "out_of_date": True}, None
            return {"title": out["title"], "on": False, "message": NO_RUN}, None
        # A finished study's run is current. A kept copy is served only for a run whose inputs changed.
        state = {"live": run_state(ctx), "snapshot": "out_of_date"}.get(run.source)
        if state == "out_of_date":
            out["out_of_date"] = True
        return out, "unknown" if state == "not_compared" else None

    out, state = ctx_read(ctx, read)
    if state is not None:
        response.headers["X-Results-State"] = state
    return out
