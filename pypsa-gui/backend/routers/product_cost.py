"""GET /api/results/lcoa: the cost per tonne of ammonia (guided-results 10).

`services.results.lcoa.compute_lcoa` is the figure the Energy Hub report quotes
(`eh_report._fill_lcoa`); this serves it for the Results › Products view, read
from the same run every other results reader serves (a stale run's solve-time
copy, labelled `X-Results-State: out_of_date`, provenance-graph 14). A router of
its own, mounted at /api/results like the reserves and front readers.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter()


@router.get("/lcoa")
def get_lcoa():
    """The fleet levelised cost of ammonia (EUR per t NH3) over the ammonia-synthesis Links:
    ``{"rows", "total", "currency"}``, each row and the total naming the product bus it is made
    on (``bus``, ``total.buses``). ``unavailable_reason`` for an integer (MIP) solve and
    ``not_established`` naming the part it cannot value, as `compute_lcoa` answers; never 0.
    204 when nothing is solved. Read with the run's own config, frames and price limit, as
    `GET /results/lcoh` is."""
    from harness.solve_validity import solved_price_limit
    from routers.results import _not_solved, _results_run
    from services.results.lcoa import compute_lcoa
    from services.solver_service import SolverConfig

    run = _results_run()
    if run is None:
        return _not_solved()
    n = run.network
    return compute_lcoa(
        n,
        run.cfg or SolverConfig(),
        result_df=run.result_df,
        price_limit=solved_price_limit(run.state, n),
    )
