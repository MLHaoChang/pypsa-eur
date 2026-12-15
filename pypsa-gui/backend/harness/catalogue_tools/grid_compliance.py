"""
Grid compliance GC-10: the chat tools of the compliance workflow.

One tool per `/api/grid-compliance` route (GC-09) on the active project: read
the TRGC tracker, set a deliverable's status, replace its data list, freeze its
input, log and answer a TSO comment, build its report pack. Each write calls the
route's own handler in-process, so the route's guards and edit lock apply.
Dispatchers: `services/chat_dispatchers/grid_compliance.py`.
"""

from __future__ import annotations

from harness.catalogue_base import _SERVICE_CALL, _t

ORDER = 2026120410

# A copy of `services.grid_compliance.catalogue.STATUSES` (schema fragments import
# only catalogue_base); `tests/test_grid_compliance_tools.py` pins the two equal.
STATUS_ENUM = [
    "not_started",
    "data",
    "exported",
    "results_in",
    "judged",
    "submitted",
    "tso_comments",
    "accepted",
]

_CODE = {
    "type": "string",
    "description": "The TRGC deliverable code, as grid_compliance_get lists it.",
}
_COMMENT_STATUS = {"type": "string", "enum": ["open", "responded", "closed"]}

TOOLS = [
    _t(
        "grid_compliance_get",
        "Read the grid-compliance tracker of the active project. The 25 TRGC deliverables apply only "
        "when the project's grid code is SAGC/TRGC (applies, basis grid_code), or, for a project that "
        "already held records before the grid code was a project setting, until one is set (basis "
        "legacy_tracker); otherwise applies is false, every write tool is refused with gc_not_in_force, "
        "and note says which grid code applies: say that, never offer the chain. Every answer carries "
        "{applies, basis, grid_code, note}. Without code: "
        "{statuses, has_campus_input, deliverables: [{code, title, status, "
        "blocked_by, freeze_state, open_comments}]} for all 25 TRGC deliverables; "
        "a field left out is empty (no blockers, no freeze, no open comment). With code: that one deliverable in full: "
        "its data freeze, TSO comments (with their ids), pack versions and, last, its data list (data_omitted counts items cut to fit). "
        "Call it before changing a deliverable. Safety: read.",
        {
            "code": {
                "type": "string",
                "description": "One TRGC deliverable code for its full row; omit for the list.",
            }
        },
    ),
    _t(
        "grid_compliance_set_status",
        "Move one TRGC deliverable along the status ladder (not_started, data, "
        "exported, results_in, judged, submitted, tso_comments, accepted). The "
        "route's guards apply: a move is refused while a prerequisite deliverable "
        "is not judged, on data that is not frozen, or when it would drop a "
        "prerequisite below judged under a submitted dependent; the refusal says "
        "which. The status is what the user declares; it never reads judged from "
        "a result by itself. Safety: write.",
        {
            "code": _CODE,
            "status": {"type": "string", "enum": STATUS_ENUM},
        },
        ["code", "status"],
    ),
    _t(
        "grid_compliance_set_data",
        "Replace one deliverable's data list (the inputs the plant owner, the TSO "
        "or a supplier still owe). Send the whole list: items not sent are "
        "dropped. Each item is {item_id (lowercase letters, digits, - or _), "
        "label, supplier (a role, not a company), due (YYYY-MM-DD), status "
        "(requested, received or checked)}; at most 200. Safety: write.",
        {
            "code": _CODE,
            "items": {
                "type": "array",
                "maxItems": 200,
                "items": {
                    "type": "object",
                    "properties": {
                        "item_id": {"type": "string"},
                        "label": {"type": "string"},
                        "supplier": {"type": "string"},
                        "due": {"type": "string"},
                        "status": {
                            "type": "string",
                            "enum": ["requested", "received", "checked"],
                        },
                    },
                    "required": ["item_id", "label"],
                },
            },
        },
        ["code", "items"],
    ),
    _t(
        "grid_compliance_freeze",
        "Freeze the campus input for one TRGC deliverable and stamp the model-set "
        "id on it. A later edit of the campus file, the asset library or the "
        "network marks the freeze stale; freeze again to refresh it. Refused when "
        "the campus input does not load; nothing is stored then. Safety: write.",
        {"code": _CODE},
        ["code"],
    ),
    _t(
        "grid_compliance_log_comment",
        "Log a TSO comment on one TRGC deliverable. Returns the comment with its "
        "id; use that id in grid_compliance_answer_comment. A comment can be "
        "closed only with a response. Safety: write.",
        {
            "code": _CODE,
            "date": {"type": "string", "description": "YYYY-MM-DD."},
            "comment": {"type": "string"},
            "clause": {"type": "string", "description": "The grid-code clause cited."},
            "response": {"type": "string"},
            "revision": {"type": "string"},
            "status": _COMMENT_STATUS,
        },
        ["code", "date", "comment"],
    ),
    _t(
        "grid_compliance_answer_comment",
        "Answer or edit a logged TSO comment: set any of response, revision, "
        "status (open, responded, closed), date, clause, comment or pack_version "
        "(the pack version the answer went out in). Only the fields sent change. "
        "Safety: write.",
        {
            "code": _CODE,
            "comment_id": {"type": "string"},
            "response": {"type": "string"},
            "revision": {"type": "string"},
            "status": _COMMENT_STATUS,
            "date": {"type": "string"},
            "clause": {"type": "string"},
            "comment": {"type": "string"},
            "pack_version": {"type": "integer", "minimum": 1},
        },
        ["code", "comment_id"],
    ),
    _t(
        "grid_compliance_build_pack",
        "Build one TRGC deliverable's report pack (a ZIP) and record it as the "
        "deliverable's next pack version. Returns the file chip and the pack "
        "version. Each call records a new version. Safety: write.",
        {"code": _CODE},
        ["code"],
    ),
]

# Service calls: the tools call the route's handler in-process; the routes each
# serves are in tests/route_chat_disposition.d/claude-gc10-compliance-tools.json.
ROUTES = {
    "grid_compliance_get": _SERVICE_CALL,
    "grid_compliance_set_status": _SERVICE_CALL,
    "grid_compliance_set_data": _SERVICE_CALL,
    "grid_compliance_freeze": _SERVICE_CALL,
    "grid_compliance_log_comment": _SERVICE_CALL,
    "grid_compliance_answer_comment": _SERVICE_CALL,
    "grid_compliance_build_pack": _SERVICE_CALL,
}

# The tracker is a file in the project folder, never the live network.
NON_NETWORK_WRITES = frozenset(
    {
        "grid_compliance_set_status",
        "grid_compliance_set_data",
        "grid_compliance_freeze",
        "grid_compliance_log_comment",
        "grid_compliance_answer_comment",
        "grid_compliance_build_pack",
    }
)

# AA 43g: read back from the tracker file (harness.grid_compliance_readback).
EFFECTS = {name: "read_back" for name in sorted(NON_NETWORK_WRITES)}
