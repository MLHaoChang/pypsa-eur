"""
DC study chain 35: the dispatcher of `study_chain_gate`.

One stage's gate (`run_profiles.DC_CHAIN_GATES`) evaluated on the active
project's stage records. A read: it takes no lock, and every call reads the
records afresh (the gate's cache lives for this one evaluation).
Schema: `harness/catalogue_tools/study_chain_gate.py`.
"""

from __future__ import annotations

from types import SimpleNamespace

from fastapi import HTTPException


def dc_project():
    """The active project as the report routes take it, refused unless it is
    a data-centre template: the study chain serves those only. Shared by the
    study-chain tools (DC chain 35, 38)."""
    from services import run_profiles, template_marker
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


def study_chain_gate(stage: str = "") -> dict:
    from services import run_gates, run_profiles
    from services.study_chain import record as R

    if stage not in R.STAGES:
        raise HTTPException(
            422,
            detail={
                "error_kind": "unknown_study_chain_stage",
                "message": f"stage must be one of {', '.join(R.STAGES)}, not {stage}.",
            },
        )
    proj = dc_project()
    env = run_gates.Env(
        task={},
        ctx=None,
        project_dir=proj.directory,
        project=SimpleNamespace(name=proj.name, org_id=proj.org_id, id=proj.uuid),
    )
    rules = run_profiles.DC_CHAIN_GATES[stage]
    results = run_gates.evaluate(rules, env)
    # Absent only when the records could not be read at all; the rules then
    # say not_evaluated with the reader's failure.
    row = env.cache.get("study_chain", {}).get(stage) or {
        "status": None,
        "freshness": None,
        "stale_because": [],
        "record": None,
        "problem": None,
    }
    if row["status"] == R.UNREADABLE:
        raise HTTPException(
            409,
            detail={
                "error_kind": "study_chain_unreadable",
                "message": f"The {stage} stage's record cannot be read: {row['problem']}. "
                "It is not 'not run'; the stored record needs repair.",
            },
        )
    record = row.get("record") or {}
    basis = {x["id"]: x["basis"] for x in rules}
    return {
        "stage": stage,
        "passed": run_gates.passed(results),
        "rules": [
            {
                "rule": r["rule"],
                "verdict": r["verdict"],
                "value": r["facts"][0]["value"],
                **({"reason": r["reason"]} if r.get("reason") else {}),
                "basis": basis[r["rule"]],
            }
            for r in results
        ],
        "status": row["status"],
        "freshness": row["freshness"],
        "stale_because": row["stale_because"],
        "skip_reason": record.get("reason")
        if record.get("status") == R.SKIPPED
        else None,
    }


DISPATCHERS = {"study_chain_gate": study_chain_gate}
