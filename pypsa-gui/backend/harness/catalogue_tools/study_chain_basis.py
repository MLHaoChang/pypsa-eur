"""
DC study chain 38 (PR B): the study basis's write tools.

- ``set_study_criterion``: override one criterion as a user choice, with why
  (``PUT /api/projects/{name}/study-chain/basis/criteria/{cid}``).
- ``reset_study_criterion``: put one criterion back to the template default
  (``DELETE .../study-chain/basis/criteria/{cid}``).
- ``set_study_boundary``: replace the system boundary, with why
  (``PUT .../study-chain/basis/boundary``).

Write tier, carded every time (`harness/confirm.ALWAYS_CARD_TOOLS`): the study
basis is the user's choice. Cards: `harness/study_basis_card.py`. Each
dispatcher calls the route function, so its gates run unchanged.
Dispatchers: `services/chat_dispatchers/study_chain_basis.py`.
"""

from __future__ import annotations

from harness.catalogue_base import _t

ORDER = 2026121204

# Copies (schema fragments import only catalogue_base) that
# `tests/test_dc_study_basis_write_tools.py` pins equal, in order, to their
# sources: `chat_scope.writable_criteria()` and `basis.GRID_ROLES`.
CRITERION_ENUM = [
    "poc_ramp",
    "thd",
    "pst",
    "unbalance",
    "frequency_band",
    "voltage_band",
]
GRID_ROLE_ENUM = ["island", "grid_connected", "both"]

# No enum: an id the basis does not hold must reach the dispatcher, whose
# refusal names the ids it holds or the tool that sets a settings criterion
# (GK B (95) B6); the schema guard would refuse it untyped.
_CID = {
    "type": "string",
    "minLength": 1,
    "description": "The criterion id, one of "
    + ", ".join(CRITERION_ENUM)
    + ". Availability, CO2, CFE and the cost basis are set in the reliability "
    "goal and the finance settings, not here.",
}
_NOTE = {
    "type": "string",
    "minLength": 1,
    "description": "Why, in the user's words; stored with the change.",
}
_NAMES = {"type": "array", "items": {"type": "string", "minLength": 1}}

TOOLS = [
    _t(
        "set_study_criterion",
        "Override one criterion of the active data-centre project's study basis "
        "as the user's choice, with why. Use only a value the user gave. The "
        "value is a number for poc_ramp (MW/min), thd (%, at most 100), pst "
        "(unitless), unbalance (%, at most 100), and a [low, high] pair for frequency_band "
        "(Hz) and voltage_band (pu); never negative. Unit and pass rule stay. "
        "Answers the basis as get_study_chain reads it. Refused: a criterion "
        "the settings hold (criterion_set_in_settings, naming the tool that "
        "sets it), an id the basis does not hold (unknown_study_criterion), one "
        "the set grid code states (criterion_held_by_grid_code: change the grid "
        "code), a value the basis refuses (invalid_study_basis), the same value "
        "and note again (empty_edit), a project that is not a data-centre "
        "template (not_a_dc_project). A confirmation card always follows. "
        "Safety: write.",
        {
            "cid": _CID,
            "value": {
                "type": ["number", "array"],
                "minimum": 0,
                "items": {"type": "number", "minimum": 0},
                "minItems": 2,
                "maxItems": 2,
                "description": "The new value: a number, or [low, high] for a band.",
            },
            "note": _NOTE,
        },
        ["cid", "value", "note"],
    ),
    _t(
        "reset_study_criterion",
        "Put one criterion of the active data-centre project's study basis back "
        "to the template default (undo the user's override). Answers the basis "
        "as get_study_chain reads it. Refused: a criterion the settings hold "
        "(criterion_set_in_settings), an id the basis does not hold "
        "(unknown_study_criterion), one the set grid code states "
        "(criterion_held_by_grid_code), a criterion already at its default "
        "(empty_edit), a project that is not a data-centre template "
        "(not_a_dc_project). A confirmation card always follows. Safety: write.",
        {"cid": _CID},
        ["cid"],
    ),
    _t(
        "set_study_boundary",
        "Replace the system boundary of the active data-centre project's study "
        "basis, with why: the point of connection, the assets inside and "
        "outside, and the grid role. Every field is replaced, so pass the "
        "current values (get_study_chain, basis.boundary) for the ones the user "
        "keeps. Answers the basis as get_study_chain reads it. Refused: a "
        "boundary the basis refuses (invalid_study_basis), the same boundary "
        "again (empty_edit), a project that is not a data-centre template "
        "(not_a_dc_project). A confirmation card always follows. Safety: write.",
        {
            "poc": {
                "type": ["object", "null"],
                "properties": {
                    "bus": {"type": ["string", "null"], "minLength": 1},
                    "link": {"type": ["string", "null"], "minLength": 1},
                },
                "additionalProperties": False,
                "description": "The point of connection: its bus and link names, or null.",
            },
            "assets_in": {**_NAMES, "description": "The assets inside the boundary."},
            "assets_out": {**_NAMES, "description": "What lies outside the boundary."},
            "grid_role": {"type": "string", "enum": GRID_ROLE_ENUM},
            "note": _NOTE,
        },
        ["assets_in", "assets_out", "grid_role", "note"],
    ),
]

ROUTES = {
    "set_study_criterion": [
        ("PUT", "/api/projects/{name}/study-chain/basis/criteria/{cid}")
    ],
    "reset_study_criterion": [
        ("DELETE", "/api/projects/{name}/study-chain/basis/criteria/{cid}")
    ],
    "set_study_boundary": [("PUT", "/api/projects/{name}/study-chain/basis/boundary")],
}

# The project's metadata (the study basis), never the live network.
NON_NETWORK_WRITES = frozenset(
    {"set_study_criterion", "reset_study_criterion", "set_study_boundary"}
)

# The card's receipt reads the stored basis back (`harness/study_basis_card.py`);
# no `harness.outcomes` adapter covers these tools, so the effect map's row is
# the plain one.
EFFECTS = {
    "set_study_criterion": "unverified",
    "reset_study_criterion": "unverified",
    "set_study_boundary": "unverified",
}
