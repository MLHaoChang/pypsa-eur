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

from fastapi import APIRouter

from routers import scenario_bundle
from routers.deps import AuthorizedProject, ProjectAccessDep
from services import study_chain

router = APIRouter()
# The scenario bundle (DC chain 31) mounts here, under the same prefix and
# guard, so it needs no line of its own in `main.py`.
router.include_router(scenario_bundle.router)


@router.get("/{name}/study-chain")
def get_study_chain(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    probe = study_chain.network_probe(proj.name, proj.registry_key)
    return study_chain.chain_state(proj.directory, probe)
