"""
Grid compliance GC-10: the dispatchers of the compliance workflow tools.

Each calls the same `services.grid_compliance` function as its route, for the
active project, through the route module's own steps: the project's access rule
(`chat_tools._report_project`), the edit lock (`_check_lock`, writes only) and the
typed refusals (`_call`). The tracker's guards live in the service. The steps
repeat in each dispatcher: a fragment holds no helper of its own.
Schemas and routes: `harness/catalogue_tools/grid_compliance.py`.

The chat_tools helpers are imported inside each function: chat_tools imports
this module at its end, so a top-level import would be circular.
"""

from __future__ import annotations

import json

from fastapi import HTTPException


def _in_force(state: dict) -> dict:
    """GRID-04: whether the chain applies, why (``note``), and the grid code it follows."""
    return {
        "applies": state["applies"],
        "basis": state["basis"],
        "grid_code": state["grid_code"]["title"],
        "note": state["note"],
    }


def grid_compliance_get(code: str | None = None) -> dict:
    from routers import grid_compliance as route
    from services.chat_tools import _acting, _report_project
    from services.grid_compliance import tracker

    with _acting() as (db, user):
        proj = _report_project()
        with route._refusals():
            state = tracker.state(route._project(proj, db))
    if code is not None:
        row = next((d for d in state["deliverables"] if d["code"] == code), None)
        if row is None:
            raise HTTPException(
                404,
                {
                    "error_kind": "gc_unknown_deliverable",
                    "message": f"TRGC {code} is not a deliverable; grid_compliance_get lists them.",
                },
            )
        # The data list goes last and is cut to fit: a result past 4,000
        # characters is truncated at its tail, and the comment ids that
        # grid_compliance_answer_comment needs must stay in view.
        data = row["data"]
        full = {k: v for k, v in row.items() if k != "data"}
        room = 3500 - len(json.dumps(full, default=str))
        kept = []
        for item in data:
            room -= len(json.dumps(item, default=str)) + 2
            if room < 0:
                break
            kept.append(item)
        full["data"] = kept
        if len(kept) < len(data):
            full["data_omitted"] = len(data) - len(kept)
        return {**_in_force(state), **full}
    return {
        **_in_force(state),
        "statuses": state["statuses"],
        "has_campus_input": state["has_campus_input"],
        # A field left out is empty: no blockers, no freeze, no open comment.
        "deliverables": [
            {
                "code": d["code"],
                "title": d["title"],
                "status": d["status"],
                **({"blocked_by": d["blocked_by"]} if d["blocked_by"] else {}),
                **(
                    {"freeze_state": d["freeze_state"]}
                    if d["freeze_state"] != "none"
                    else {}
                ),
                **(
                    {"open_comments": n}
                    if (n := sum(c["status"] != "closed" for c in d["comments"]))
                    else {}
                ),
            }
            for d in state["deliverables"]
        ],
    }


def grid_compliance_set_status(code: str, status: str) -> dict:
    from routers import grid_compliance as route
    from services.chat_tools import _acting, _report_project
    from services.grid_compliance import tracker

    with route._refusals():
        body = route.StatusBody(status=status)
    with _acting() as (db, user):
        proj = _report_project()
        route._check_lock(proj, db, user)
        with route._refusals():
            return tracker.set_status(route._project(proj, db), code, body.status)


def grid_compliance_set_data(code: str, items: list) -> dict:
    from routers import grid_compliance as route
    from services.chat_tools import _acting, _report_project
    from services.grid_compliance import tracker

    with route._refusals():
        body = route.DataBody(items=items)
    with _acting() as (db, user):
        proj = _report_project()
        route._check_lock(proj, db, user)
        with route._refusals():
            return tracker.set_data(route._project(proj, db), code, body.items)


def grid_compliance_freeze(code: str) -> dict:
    from routers import grid_compliance as route
    from services.chat_tools import _acting, _report_project
    from services.grid_compliance import tracker

    with _acting() as (db, user):
        proj = _report_project()
        route._check_lock(proj, db, user)
        with route._refusals():
            return tracker.freeze(route._project(proj, db), code)


def grid_compliance_log_comment(code: str, **fields) -> dict:
    from routers import grid_compliance as route
    from services.chat_tools import _acting, _report_project
    from services.grid_compliance import revision_log

    with route._refusals():
        body = route.CommentBody(**fields)
    with _acting() as (db, user):
        proj = _report_project()
        route._check_lock(proj, db, user)
        with route._refusals():
            return revision_log.add(route._project(proj, db), code, body.model_dump())


def grid_compliance_answer_comment(code: str, comment_id: str, **fields) -> dict:
    from routers import grid_compliance as route
    from services.chat_tools import _acting, _report_project
    from services.grid_compliance import revision_log

    with route._refusals():
        body = route.CommentPatch(**fields)
    with _acting() as (db, user):
        proj = _report_project()
        route._check_lock(proj, db, user)
        with route._refusals():
            return revision_log.update(
                route._project(proj, db),
                code,
                comment_id,
                body.model_dump(exclude_none=True),
            )


def grid_compliance_build_pack(code: str) -> dict:
    from routers import grid_compliance as route
    from services.chat_tools import _acting, _report_project, _save_agent_export
    from services.grid_compliance import pack

    with _acting() as (db, user):
        proj = _report_project()
        route._check_lock(proj, db, user)
        with route._refusals():
            data, manifest = pack.build(route._project(proj, db), code)
    version = manifest["pack_version"]
    return {
        "file": _save_agent_export(
            data, f"TRGC-{code}-pack-v{version}.zip", "application/zip"
        ),
        "code": code,
        "pack_version": version,
    }


DISPATCHERS = {
    "grid_compliance_get": grid_compliance_get,
    "grid_compliance_set_status": grid_compliance_set_status,
    "grid_compliance_set_data": grid_compliance_set_data,
    "grid_compliance_freeze": grid_compliance_freeze,
    "grid_compliance_log_comment": grid_compliance_log_comment,
    "grid_compliance_answer_comment": grid_compliance_answer_comment,
    "grid_compliance_build_pack": grid_compliance_build_pack,
}

# The tracker and its packs are files of the project folder: the seam checks the
# project's edit lock before a write, as the route does (the route checks it again).
LOCK_GATED = frozenset(
    {
        "grid_compliance_set_status",
        "grid_compliance_set_data",
        "grid_compliance_freeze",
        "grid_compliance_log_comment",
        "grid_compliance_answer_comment",
        "grid_compliance_build_pack",
    }
)
