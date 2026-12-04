"""
The study chain's read route (DC chain 01): ``GET /api/projects/{name}/study-chain``.

Read only. It returns every stage of the data-centre study chain with its
stored record, its effective status and its freshness, "out of date" worked
out from exact fingerprint compares (``services.study_chain.chain_state``).
The network is compared only on this project's own resident context and takes
no lock; otherwise freshness reads "unknown". It never
writes, and a store it cannot read is reported, not repaired. The Guided
project flow reads the same state for its readiness rows. Stages write their
records through ``services.study_chain.record_stage``, not over HTTP.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from routers import scenario_bundle
from routers.deps import AuthorizedProject, ProjectAccessDep
from services import study_chain

logger = logging.getLogger(__name__)

router = APIRouter()
# The scenario bundle (DC chain 31) mounts here, under the same prefix and
# guard, so it needs no line of its own in `main.py`.
router.include_router(scenario_bundle.router)


@router.get("/{name}/study-chain")
def get_study_chain(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    probe = study_chain.network_probe(proj.name, proj.registry_key)
    return study_chain.chain_state(proj.directory, probe)


@router.get("/{name}/study-chain/assumptions")
def get_assumptions(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    """Every assumption the project's runs used (DC chain 05).

    The run's fallbacks are read from the open network under its write epoch
    (``study_chain._quiet``): never under the mutation lock a solve holds. A
    write in flight after one retry is a 409 ``network_busy``."""
    from services.adequacy.run_assumptions import run_assumptions
    from services import reliability_goal
    from services.study_chain import data_gaps

    probe = study_chain.network_probe(proj.name, proj.registry_key)
    ctx = study_chain._resident(proj.name, proj.registry_key)
    run_rows, run_problem = None, None
    from services import flow_service
    from services.flow_service import read_template

    cfg = reliability_goal.stored_config(
        proj.directory
    )  # {name}'s own: the live one if open, else its file
    links: frozenset[str] = frozenset()
    if ctx is not None and getattr(ctx, "network", None) is not None:
        for _ in range(2):
            epoch = study_chain._quiet(ctx)
            if epoch is None:
                continue
            try:
                template = read_template(proj.directory)
                rows = run_assumptions(ctx.network, cfg, template)
                links = frozenset(
                    flow_service._connection(ctx.network, cfg, template)[1]
                )
            except Exception:  # noqa: BLE001 - an unreadable source is a row, not a 500
                logger.warning(
                    "assumptions: the run's assumed inputs of %s could not be read",
                    proj.name,
                    exc_info=True,
                )
                run_problem = "the run's assumed inputs could not be read"
                break
            if study_chain._quiet(ctx) == epoch:
                run_rows = rows
                break
        else:
            raise HTTPException(
                409,
                {
                    "error_kind": "network_busy",
                    "message": "The network is being changed; try again.",
                },
            )
    else:
        # No network open: the goal rows still stand (run_assumptions(None, ...)).
        try:
            run_rows = run_assumptions(None, cfg, read_template(proj.directory))
        except Exception:  # noqa: BLE001
            logger.warning(
                "assumptions: the run's assumed inputs of %s could not be read",
                proj.name,
                exc_info=True,
            )
            run_problem = "the run's assumed inputs could not be read"
    return {
        "rows": data_gaps.project_rows(
            proj.directory,
            probe=probe,
            run_rows=run_rows,
            run_problem=run_problem,
            links=links,
        )
    }
