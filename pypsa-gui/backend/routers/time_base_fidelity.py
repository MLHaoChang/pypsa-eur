"""
The time-base fidelity read route (DC chain 12): ``GET /api/projects/{name}/time-base-fidelity``.

Read only: it takes no mutation lock (it reads through `ctx_read`, a 409 while a gated write runs), writes nothing and solves nothing. It judges the project's linked representative
days (``lf_time_base = monthly_linked``) against the full year, from the stress-bundle services
(``services.time_base_fidelity``). A project that is not open, has no linked-days setting or has a network the
bundle cannot read gets a 409 that names the cause in plain words.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from routers.deps import AuthorizedProject, ProjectAccessDep
from services import study_chain, time_base_fidelity
from services.network_read import ctx_read

router = APIRouter()


NOT_OPEN = "The project is not open, so its time base cannot be read."
NOT_LINKED = "This project does not use linked representative days, so there is no time base to judge."


def _refuse(kind: str, message: str) -> HTTPException:
    """A 409 chat can type (ERROR-KIND-KEY-1): the sentence stays the message the view shows."""
    return HTTPException(409, {"error_kind": kind, "message": message})


@router.get("/{name}/time-base-fidelity")
def get_time_base_fidelity(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    from services.adequacy.stress import StressValidationError

    ctx = study_chain._resident(proj.name, proj.registry_key)
    if ctx is None:
        raise _refuse("time_base_not_open", NOT_OPEN)
    config = (ctx.solver_state or {}).get("solver_config")
    if str(getattr(config, "lf_time_base", "clustered")) != "monthly_linked":
        raise _refuse("time_base_not_linked", NOT_LINKED)
    try:
        return ctx_read(ctx, lambda n: time_base_fidelity.build(n, proj.directory))
    except (ValueError, StressValidationError, AssertionError) as exc:
        raise _refuse(
            "time_base_unreadable", time_base_fidelity.plain_refusal(exc)
        ) from exc
