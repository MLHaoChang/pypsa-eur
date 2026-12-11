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


@router.get("/{name}/time-base-fidelity")
def read_time_base_fidelity(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    """The HTTP view: a project without linked days is an expected state, answered 200 `state: not_linked`.

    `get_time_base_fidelity` keeps raising the typed 409 for the chat tool, which maps `error_kind` to its own error."""
    try:
        return get_time_base_fidelity(proj)
    except HTTPException as exc:
        d = exc.detail
        if (
            exc.status_code == 409
            and isinstance(d, dict)
            and d.get("error_kind") == "time_base_not_linked"
        ):
            return {"state": "not_linked", **d}
        raise


def get_time_base_fidelity(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    from services.adequacy.stress import StressValidationError

    ctx = study_chain._resident(proj.name, proj.registry_key)
    if ctx is None:
        raise HTTPException(
            409, {"error_kind": "time_base_not_open", "message": NOT_OPEN}
        )
    config = (ctx.solver_state or {}).get("solver_config")
    if str(getattr(config, "lf_time_base", "clustered")) != "monthly_linked":
        raise HTTPException(
            409, {"error_kind": "time_base_not_linked", "message": NOT_LINKED}
        )
    try:
        return ctx_read(ctx, lambda n: time_base_fidelity.build(n, proj.directory))
    except (ValueError, StressValidationError, AssertionError) as exc:
        raise HTTPException(
            409,
            {
                "error_kind": "time_base_unreadable",
                "message": time_base_fidelity.plain_refusal(exc),
            },
        ) from exc
