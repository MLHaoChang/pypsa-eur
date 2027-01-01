"""
Integrated design, issue 01: the dispatcher of the assistant's read.

It calls the route function itself on the active project, resolved and
authorized as the route's ``ProjectAccessDep`` does, so chat says what the page
says. A read: no lock is taken and nothing is written.
Schema: `harness/catalogue_tools/integrated_design.py`.
"""

from __future__ import annotations

from fastapi import HTTPException

# The long lists of the answer (`services/integrated_design/words.py` ``view``), by the part that returns them.
# Everything else is the summary, so a new field is never left out in silence.
PARTS = {
    "summary": (),
    "figures": ("added", "tables"),
    "inputs": ("assumed",),
    "curve": ("curve",),
}
#: Not of the stored answer: what a run still needs.
START_CHECK = "start_check"


def get_integrated_design(part: str | None = None) -> dict:
    from routers.integrated_design import check_integrated_design_run as _check
    from routers.integrated_design import get_integrated_design as _h
    from services.chat_tools import _route
    from services.study_chain.chat_scope import active_project

    part = "summary" if part is None else part
    if part == START_CHECK:
        return {"part": part, **_route(_check, proj=active_project())}
    if not isinstance(part, str) or part not in PARTS:
        raise HTTPException(
            422,
            detail={
                "error_kind": "invalid_tool_args",
                "message": f"part must be one of {', '.join((*PARTS, START_CHECK))}.",
            },
        )
    out = _route(_h, proj=active_project())
    answer = out["answer"]
    if answer is not None:
        apart = {k for keys in PARTS.values() for k in keys}
        answer = {
            k: v
            for k, v in answer.items()
            if (k in PARTS[part] if PARTS[part] else k not in apart)
        }
    return {**out, "part": part, "answer": answer}


DISPATCHERS = {"get_integrated_design": get_integrated_design}
