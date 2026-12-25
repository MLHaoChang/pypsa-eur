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


def study_chain_gate(stage: str = "") -> dict:
    from services import run_gates, run_profiles
    from routers.study_chain import draws_diagram
    from services.study_chain import marking
    from services.study_chain import record as R

    if stage not in R.STAGES:
        raise HTTPException(
            422,
            detail={
                "error_kind": "unknown_study_chain_stage",
                "message": f"stage must be one of {', '.join(R.STAGES)}, not {stage}.",
            },
        )
    from services.study_chain.chat_scope import chain_project

    proj = chain_project()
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
    mark = (
        None
        if row["status"] == R.DONE
        else marking.of(
            proj.directory,
            stage,
            draws_diagram(proj) if stage == marking.DIAGRAM_STAGE else None,
        )
    )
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
        "marking": mark,
        "state": marking.state(row, mark),
        "covers": marking.covers(row),
        "again": marking.again({**row, "marking": mark}),
        "status": row["status"],
        "freshness": row["freshness"],
        "stale_because": row["stale_because"],
        "skip_reason": record.get("reason")
        if record.get("status") == R.SKIPPED
        else None,
    }


DISPATCHERS = {"study_chain_gate": study_chain_gate}
