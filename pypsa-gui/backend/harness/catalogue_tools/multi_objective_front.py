"""
The cost, reliability and CO2 front (DC review 01a): read it, start and stop
the study, and use one of its designs.

The chat side of the front panel (Results › Adequacy, and the Guided Results
tile): the reader returns the points in the panel's words
(`pages/results/front/frontModel.ts`), the apply goes through the same
revision-checked route the panel's "Use this design" calls.
Dispatchers: `services/chat_dispatchers/multi_objective_front.py`.
"""

from __future__ import annotations

from harness.catalogue_base import _t

ORDER = 2026120801

# A copy of `services.adequacy.front.MAX_FRONT_SOLVES` (schema fragments
# import only catalogue_base); `tests/test_front_chat_tools.py` pins the two.
_MAX_FRONT_SOLVES = 16

TOOLS = [
    _t(
        "get_multi_objective_front",
        "Read the cost, reliability and CO2 front: which designs trade cost "
        "against reliability and emissions, in the words the front panel uses. "
        "Returns {status, source ('front': the study run_multi_objective_front "
        "starts, whose designs can be applied; 'eh_study': the Energy Hub "
        "study's front stage, read-only), source_words, applicable, "
        "out_of_date (text when the network changed after the run: the figures "
        "are the old network's), headers {level, reliability, lole, cost}, "
        "rows [{index, label '#1', ok, failure, level, co2_cap, cost, capex, "
        "opex, reliability, reliability_ci, lole, lole_ci, co2, verdict ('on "
        "the front', 'dominated by #2', 'not judged'), chosen, built [{name, "
        "size}]}], notices, applied, network_revision}. Omit `source` for the "
        "panel's own pick (the front study, else the Energy Hub one). Use "
        "`label` when naming a point to the user and `index` with "
        "apply_front_point. A point is worth using only when it is on the "
        "front. Safety: read.",
        {
            "source": {
                "type": "string",
                "enum": ["front", "eh_study"],
                "description": "Which front to read; omit for the panel's pick.",
            },
        },
    ),
    _t(
        "run_multi_objective_front",
        "Start the cost / reliability / CO2 front: one capacity re-optimisation "
        "per (level, CO2 cap) point, on a private copy of the network, at most "
        f"{_MAX_FRONT_SOLVES} solves. `levels` are the reliability lever's "
        "targets: reserve margin as a fraction (0.15 = 15 %) by default, or ENS "
        "caps per 10,000 of demand with lever 'ens_cap'. `co2_caps_t` are CO2 "
        "caps in t/yr, null for the uncapped column; omitted, uncapped only. "
        "`mc_draws` sets the sampled-outage draws per point. A grid over the "
        "budget, a bad level or no site location is refused before any solve; "
        "409 while another study, a sweep or a solve runs. Returns "
        "{status:'running', plan}: poll get_multi_objective_front for the "
        "points. Safety: execution.",
        {
            "levels": {
                "type": "array",
                "items": {"type": "number"},
                "minItems": 1,
                "description": "The lever's levels, one column of points each.",
            },
            "co2_caps_t": {
                "type": "array",
                "items": {"type": ["number", "null"]},
                "description": "CO2 caps in t/yr; null is the uncapped column.",
            },
            "lever": {
                "type": "string",
                "enum": ["reserve_margin", "ens_cap"],
                "description": "The reliability lever; omit for reserve margin.",
            },
            "mc_draws": {
                "type": "integer",
                "minimum": 1,
                "description": "Sampled-outage draws per point; omit for the default.",
            },
        },
        ["levels"],
    ),
    _t(
        "abort_multi_objective_front",
        "Stop a running front study at its next point boundary; the points "
        "already solved stay readable. Idempotent, and 200 when it has already "
        "finished; 404 only when no front study has run in this session. The "
        "study runs on a private copy, so the network is untouched. Safety: "
        "destructive.",
        {},
    ),
    _t(
        "apply_front_point",
        "Use one design from the front study: fix every extendable asset at "
        "that point's size (nominal = size, extendable off) as ONE undo step, "
        "the panel's 'Use this design'. Read get_multi_objective_front first: "
        "pass its row `index` and its `network_revision` as "
        "`expected_revision`. Only a source 'front' point that solved can be "
        "applied; the Energy Hub study's points cannot. Refused, with nothing "
        "written, when the network changed since the study or since the read, "
        "while another study or solve runs, or when the design does not match "
        "the network. The last solve's dispatch is cleared: solve again for "
        "the figures. Safety: destructive.",
        {
            "index": {
                "type": "integer",
                "minimum": 0,
                "description": "The row's index (label '#1' is index 0).",
            },
            "expected_revision": {
                "type": "integer",
                "description": "network_revision from get_multi_objective_front.",
            },
        },
        ["index", "expected_revision"],
    ),
]

ROUTES = {
    "get_multi_objective_front": [
        ("GET", "/api/results/front"),
        ("GET", "/api/results/eh_front"),
    ],
    "run_multi_objective_front": [("POST", "/api/results/front")],
    "abort_multi_objective_front": [("POST", "/api/results/front/abort")],
    "apply_front_point": [("POST", "/api/results/front/apply")],
}

# AA issue 11 (harness/effect_map.py): every effect-tier tool declares its
# postcondition; none has a read-back adapter yet.
EFFECTS = {
    "run_multi_objective_front": "unverified",
    "abort_multi_objective_front": "unverified",
    "apply_front_point": "unverified",
}
