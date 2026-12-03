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

from fastapi import APIRouter, HTTPException

from routers.deps import AuthorizedProject, ProjectAccessDep
from services import study_chain

router = APIRouter()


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
    from services.pypsa_service import PyPSAService
    from services.adequacy.run_assumptions import run_assumptions
    from services.study_chain import data_gaps

    probe = study_chain.network_probe(proj.name, proj.registry_key)
    ctx = study_chain._resident(proj.name, proj.registry_key)
    run_rows = None
    if ctx is not None and getattr(ctx, "network", None) is not None:
        from services.flow_service import read_template

        for _ in range(2):
            epoch = study_chain._quiet(ctx)
            if epoch is None:
                continue
            rows = run_assumptions(
                ctx.network,
                PyPSAService.get_solver_state().get("solver_config"),
                read_template(proj.directory),
            )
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
    return {
        "rows": data_gaps.project_rows(proj.directory, probe=probe, run_rows=run_rows)
    }
