"""
DC study chain 38 (PR A): the dispatchers of the study chain's read tools.

Each calls the route function itself (``routers.study_chain`` and
``routers.results``) through ``chat_tools._route`` on the active project,
resolved by ``require_project_access`` as the routes' ``ProjectAccessDep``
does, so the tool reads what the route serves and never copies its steps.
Reads: no lock is taken here; the routes read under their own write epoch.
Schema: `harness/catalogue_tools/study_chain_reads.py`.
"""

from __future__ import annotations

from fastapi import HTTPException

WORKBOOK_URL = "/api/results/fmeca.xlsx"
# The offered schema's bounds (`harness/catalogue_tools/study_chain_reads.py`,
# FMECA_TOP_*, FMECA_SPOF_CAP); `tests/test_dc_study_chain_read_tools.py` pins
# the two equal (services do not import harness).
FMECA_TOP_DEFAULT, FMECA_TOP_MIN, FMECA_TOP_MAX = 10, 1, 50
FMECA_SPOF_CAP = 50


def get_study_chain(stage: str | None = None) -> dict:
    from routers.study_chain import get_study_chain as _h
    from services.study_chain.chat_scope import dc_project
    from services.chat_tools import _route
    from services.study_chain import record as R

    if stage is not None and stage not in R.STAGES:
        raise HTTPException(
            422,
            detail={
                "error_kind": "unknown_study_chain_stage",
                "message": f"stage must be one of {', '.join(R.STAGES)}, not {stage}.",
            },
        )
    out = _route(_h, proj=dc_project())
    if stage is None:
        return out
    return {**out, "stages": [s for s in out["stages"] if s["stage"] == stage]}


def get_study_chain_assumptions() -> dict:
    from routers.study_chain import get_assumptions as _h
    from services.study_chain.chat_scope import dc_project
    from services.chat_tools import _route

    return _route(_h, proj=dc_project())


def get_fmeca(top: int | None = None) -> dict:
    from routers.results import get_fmeca as _h
    from services.chat_tools import _route
    from services.study_chain.chat_scope import active_project

    top = FMECA_TOP_DEFAULT if top is None else top
    if (
        isinstance(top, bool)
        or not isinstance(top, int)
        or not FMECA_TOP_MIN <= top <= FMECA_TOP_MAX
    ):
        raise HTTPException(
            422,
            detail={
                "error_kind": "invalid_tool_args",
                "message": f"top must be a whole number from {FMECA_TOP_MIN} to "
                f"{FMECA_TOP_MAX}, not {top}.",
            },
        )
    active_project()  # the active project's access check, as every project read runs it
    try:
        out = _route(_h)
    except HTTPException as exc:
        d = exc.detail if isinstance(exc.detail, dict) else {"message": exc.detail}
        if exc.status_code == 422 and d.get("error_kind", "") in (
            "",
            "fmeca_period_no_diagram",
        ):
            raise HTTPException(
                422,
                detail={
                    **{k: v for k, v in d.items() if k == "periods"},
                    "error_kind": "fmeca_unavailable",
                    "message": f"The FMECA worksheet cannot be built: {d['message']}. "
                    "The diagram is built from the one bus marked critical (its "
                    "eh_critical field) and the rated branches feeding it from one "
                    "source bus; fix that with update_component on the bus or the "
                    "branch, then ask again.",
                },
            ) from exc
        raise
    rows, spofs = out["rows"], out["spofs"]
    shown = rows[:top]
    truncation = None
    if len(shown) < len(rows) or len(spofs) > FMECA_SPOF_CAP:
        truncation = (
            f"Showing {len(shown)} of {len(rows)} worksheet rows and "
            f"{min(len(spofs), FMECA_SPOF_CAP)} of {len(spofs)} single points of "
            "failure; the FMEA tab and the workbook hold every row."
        )
    return {
        # The RBD table is the Expert view's (DC chain 18); chat reads the worksheet.
        **{k: v for k, v in out.items() if k != "rbd_rows"},
        "rows": shown,
        "rows_total": len(rows),
        "rows_shown": len(shown),
        "spofs": spofs[:FMECA_SPOF_CAP],
        "spof_total": len(spofs),
        "truncation": truncation,
        "workbook_url": WORKBOOK_URL,
        # A staged project's periods, each list under the same cap and counted.
        **(
            {
                "periods": [
                    r
                    if r["spofs"] is None
                    else {
                        **r,
                        "spofs": r["spofs"][:FMECA_SPOF_CAP],
                        "spof_total": len(r["spofs"]),
                    }
                    for r in out["periods"]
                ]
            }
            if "periods" in out
            else {}
        ),
    }


DISPATCHERS = {
    "get_study_chain": get_study_chain,
    "get_study_chain_assumptions": get_study_chain_assumptions,
    "get_fmeca": get_fmeca,
}
