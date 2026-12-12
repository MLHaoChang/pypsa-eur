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
