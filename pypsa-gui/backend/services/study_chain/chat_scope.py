"""
The project a study-chain chat tool reads (DC chain 35, 38): the active
project, authorized as the routes' ``ProjectAccessDep`` authorizes it, and
refused unless its template is a data-centre template. Shared by
`services/chat_dispatchers/study_chain_gate.py` and `study_chain_reads.py`.
"""

from __future__ import annotations

from fastapi import HTTPException


def active_project():
    """The active project as the report routes take it, authorized as the
    routes' ``ProjectAccessDep`` authorizes it. A project that cannot be found
    or opened is ``project_not_found``; every other refusal passes through."""
    from services.chat_tools import _report_project

    try:
        proj = _report_project()
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        raise HTTPException(
            404,
            detail={
                "error_kind": "project_not_found",
                "message": "The active project cannot be found or opened by this user.",
            },
        ) from exc
    return proj


def dc_project():
    """The active project as the report routes take it, refused unless it is
    a data-centre template: the study chain serves those only."""
    from services import run_profiles, template_marker

    proj = active_project()
    marker = template_marker.read_marker(proj.directory)
    if marker is None and template_marker.present(proj.directory):
        raise HTTPException(
            409,
            detail={
                "error_kind": "study_chain_unreadable",
                "message": "The project's template marker cannot be read, so the study chain cannot be read or checked.",
            },
        )
    template = (marker or {}).get("id")
    if template not in run_profiles.DC_CHAIN_TEMPLATES:
        raise HTTPException(
            409,
            detail={
                "error_kind": "not_a_dc_project",
                "message": "The study chain serves the data-centre templates only; "
                f"this project's template is {template or 'none'}.",
            },
        )
    return proj


# The chat tool that changes each place a settings criterion is set
# (``basis.SETTINGS_CRITERIA``'s values); `tests/test_dc_study_basis_write_tools.py`
# pins the keys equal to those values.
SETTINGS_ACTIONS = {
    "the goal": "set it in the reliability goal with update_solver_config",
    "the finance settings": "set it in the finance settings with set_finance_inputs",
}


def writable_criteria() -> list[str]:
    """The criteria the study basis itself holds, in ``basis.CRITERIA`` order:
    every criterion but those the settings hold."""
    from services.study_chain import basis as B

    return [c for c in B.CRITERIA if c not in B.SETTINGS_CRITERIA]


def refuse_criterion(cid: str) -> None:
    """The typed refusal of a criterion id the study basis does not hold: an
    unknown id names the ones it holds, a settings criterion names where and
    with which tool it is set (DC chain 38, GK B (95) B6)."""
    from services.study_chain import basis as B

    if cid not in B.CRITERIA:
        raise HTTPException(
            422,
            detail={
                "error_kind": "unknown_study_criterion",
                "message": f"{cid or 'An empty id'} is not a study-basis criterion; "
                f"the study basis holds {', '.join(writable_criteria())}.",
            },
        )
    if cid in B.SETTINGS_CRITERIA:
        where = B.SETTINGS_CRITERIA[cid]
        raise HTTPException(
            422,
            detail={
                "error_kind": "criterion_set_in_settings",
                "message": f"{B.CRITERIA[cid]['label']} ({cid}) is set in {where}, "
                f"not in the study basis: {SETTINGS_ACTIONS[where]}.",
            },
        )


def basis_refusal(exc: Exception, held_by_code: bool = False) -> HTTPException:
    """A basis service error as the typed refusal chat reads: a value the basis
    refuses (422 ``invalid_study_basis``), a criterion the set grid code states
    (422 ``criterion_held_by_grid_code``; the caller read ``held_for``) or a
    stored basis that cannot be read (409 ``study_basis_unreadable``). The
    message is the service's own."""
    from services import study_chain

    if isinstance(exc, study_chain.StudyChainStoreError):
        return HTTPException(
            409,
            detail={
                "error_kind": "study_basis_unreadable",
                "message": f"The stored study basis cannot be read: {exc}. Nothing "
                "was changed; it needs repair before it can be edited.",
            },
        )
    # Literal dicts, so the error-kind manifest guard sees both kinds.
    if held_by_code:
        detail = {"error_kind": "criterion_held_by_grid_code", "message": str(exc)}
    else:
        detail = {"error_kind": "invalid_study_basis", "message": str(exc)}
    return HTTPException(422, detail=detail)


def planned_basis(project_dir, change: str, args: dict) -> tuple[dict, dict]:
    """``(current, after)``: the stored study basis and the basis one write
    would store, computed as the write computes it (``study_chain``'s
    ``override_criterion``, ``reset_criterion``, ``set_boundary``) without
    writing. ``change`` is ``override``, ``reset`` or ``boundary``. Refused as
    the route refuses: the typed kinds of ``refuse_criterion`` and
    ``basis_refusal``."""
    from services import project_meta, study_chain
    from services.study_chain import basis as B

    cid = args.get("cid")
    if change != "boundary":
        refuse_criterion(cid)
    held_by_code = False
    try:
        stored, problem = project_meta.read_key_checked(
            project_dir, study_chain.META_KEY
        )
        if problem is not None:
            raise study_chain.StudyChainStoreError(problem)
        current, problem, _ = study_chain._basis_of(
            project_dir, stored, grid_code=False
        )
        if current is None:
            raise study_chain.StudyChainStoreError(problem)
        if change == "boundary":
            boundary = {
                k: args.get(k) for k in ("poc", "assets_in", "assets_out", "grid_role")
            }
            return current, B.with_boundary(current, boundary, args.get("note") or "")
        held = study_chain.held_for(project_dir, cid)
        held_by_code = held.get(cid) is not None
        if change == "override":
            after = B.override(
                current, cid, args.get("value"), args.get("note") or "", held
            )
        else:
            default, problem, _ = study_chain._basis_of(
                project_dir, None, grid_code=False
            )
            if default is None:
                raise study_chain.StudyChainStoreError(problem)
            after = B.reset(current, default, cid, held)
    except (B.BasisError, study_chain.StudyChainStoreError) as exc:
        raise basis_refusal(exc, held_by_code) from exc
    return current, after


def basis_write(tool: str, args: dict, handler, *call_args, cid: str | None = None):
    """One study-basis write from chat (DC chain 38): the approved card still
    current, the DC project writable by this user, the criterion refusal
    (after the gates, as the route does), then the route function itself,
    its untyped 422 and 409 typed."""
    from harness import edit_card as _ec
    from services import chat_tools as _ct
    from services.project_write_gate import require_writable

    approved = _ec.approved_digest()
    if approved is not None:
        _ec.require_current(tool, args, {"digest": approved})
    proj = dc_project()
    with _ct._acting() as (db, user):
        require_writable(db, user, proj)
    if cid is not None:
        refuse_criterion(cid)
    try:
        return _ct._route(handler, *call_args, proj=proj)
    except HTTPException as exc:
        detail = exc.detail
        if isinstance(detail, dict) and detail.get("error_kind"):
            raise
        if exc.status_code not in (409, 422):
            raise
        # The route's 422 and 409 carry a message only: type them as the card
        # does, from the same service steps. Other statuses pass unchanged.
        change = {
            "set_study_criterion": "override",
            "reset_study_criterion": "reset",
        }.get(tool, "boundary")
        planned_basis(proj.directory, change, args)
        raise HTTPException(
            exc.status_code,
            detail={
                "error_kind": "invalid_study_basis"
                if exc.status_code == 422
                else "study_basis_unreadable",
                "message": (detail or {}).get("message", str(detail))
                if isinstance(detail, dict)
                else str(detail),
            },
        ) from exc
