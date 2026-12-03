"""
The study chain's read route (DC chain 01): ``GET /api/projects/{name}/study-chain``.

Read only. It returns every stage of the data-centre study chain with its
stored record and its effective status, "out of date" worked out from the
fingerprints (``services.study_chain.chain_state``). The Guided project flow
reads the same state for its readiness rows. Stages write their records
through ``services.study_chain.record_stage``, not over HTTP.
"""

from __future__ import annotations

from fastapi import APIRouter

from routers.deps import AuthorizedProject, ProjectAccessDep
from services import study_chain

router = APIRouter()


@router.get("/{name}/study-chain")
def get_study_chain(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    return study_chain.chain_state(proj.directory)
