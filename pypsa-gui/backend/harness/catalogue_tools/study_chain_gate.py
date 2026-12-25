"""
DC study chain 35: study_chain_gate, the check behind each `dc-study-chain` step.

Reads one stage's gate (`services.run_profiles.DC_CHAIN_GATES`) on the active
data-centre project's stage records. Routeless: it reads the records the
study-chain route serves, through the same `services.study_chain` service.
Dispatchers: `services/chat_dispatchers/study_chain_gate.py`.
"""

from __future__ import annotations

from harness.catalogue_base import _DERIVED, _t

ORDER = 2026120301

# A copy of `services.study_chain.record.STAGES` (schema fragments import only
# catalogue_base); `tests/test_dc_study_chain_gate_tool.py` pins the two equal.
STAGE_ENUM = [
    "inputs",
    "load",
    "time_base",
    "ram",
    "planning",
    "dispatch",
    "dynamics",
    "report",
]

TOOLS = [
    _t(
        "study_chain_gate",
        "Check one stage of the site study chain on the active project: "
        "{stage, passed, rules: [{rule, verdict ('pass', 'fail' or 'not_evaluated'), "
        "value, reason, basis}], marking, state, covers, status, freshness, stale_because, skip_reason}. "
        "marking.note says when the app itself can't mark the stage as done here: "
        "tell the user that, not that their inputs are wrong. "
        "state, when given, is what to tell the user in place of status: not tracked yet means "
        "that the study may have run on its own page. "
        "covers says what a done stage does and does not say: pass it on. "
        "A stage is done only when passed is true: its record is current (no input "
        "it read changed since) and every stage it reads is settled; dynamics may "
        "instead be skipped with a reason, shown as not run yet. Call it before "
        "saying a dc-study-chain step is done. Refused when the stage's record cannot "
        "be read (study_chain_unreadable). Safety: read.",
        {
            "stage": {
                "type": "string",
                "enum": STAGE_ENUM,
                "description": "The study-chain stage to check.",
            },
        },
        ["stage"],
    ),
]

ROUTES = {"study_chain_gate": _DERIVED}
