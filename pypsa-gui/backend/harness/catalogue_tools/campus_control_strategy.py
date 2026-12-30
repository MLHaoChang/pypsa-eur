"""
The grid-connected control strategy (DC 12 slice 12b): read the proposed
GFM/GFL control per converter of a hub project, and apply it to the island
data. Dispatchers: `services/chat_dispatchers/campus_control_strategy.py`;
the routes are `routers/campus_electrical.py`'s `…/island/control-strategy`.
"""

from __future__ import annotations

from harness.catalogue_base import _SERVICE_CALL, _t

ORDER = 2026120901

TOOLS = [
    _t(
        "campus_control_strategy",
        "The proposed grid-connected control of each converter of a hub "
        "project, from the last campus run's grid strength (DC 11): {state, "
        "reason, cause, label, rows, poc, escr_eff, reachable, ledger, missing, "
        "k_gfm_assumed, cut_off, loss, applied, basis}. cut_off names each bus ({bus, outages}) that an "
        "outage cuts off from the grid. loss (null without one): {verdict: passes, fails or "
        "not_judged, cause, reason, outages, current}, what the island screening of the last campus "
        "study says about that outage: name the outages, say reason as given, and never call a pass "
        "validated or N-1 secure. current is the verdict for the settings in use now; when cause is "
        "settings, say it too. applied (else null): the study after the last apply fails this loss; "
        "{at, before (the verdict from before that apply), rows (old: the value before, new: in use)}: "
        "say that it fails with the applied settings and give the values before. state: not_run (no campus run yet), "
        "unknown (the run has no manifest, so whether it is current cannot "
        "be told: run the campus study again), stale (the "
        "campus file, network, library or grid-code profile changed since "
        "the run: run the campus study again), not_evaluated (the run has no "
        "grid-strength result, cause: open_connection, "
        "no_converter, failed or no_results; say reason as given), incomplete (missing "
        "names the buses with no worst-case fault level) or ready. Each row: unit, bus, "
        "escr_worst, band (very_weak, weak, moderate, strong), near_edge, mode "
        "(gfm_vsm, gfm_droop, gfl_fw, gfl_qu, or load for a converter load), "
        "q_mode (q_of_v, inherent_qv for a GFM unit, or null: the unit keeps "
        "its own Q control), q_droop_pct, gfm_droop_pct_range, h_s_range, "
        "i_max_pu, rules, sources, note. poc: the PoC's effective ESCR before "
        "and after. It is a static screen: say 'screening; confirm in "
        "EMT/RMS', name every ledger line that says assumed (k_gfm_min, the "
        "remote GFM credit). basis.rerun: iec60909 (GFM units credited at "
        "their own buses by a short-circuit rerun) or same_bus_only (the "
        "campus could not carry the rerun: say remote GFM units are not "
        "credited, and why, from the ledger). "
        "409 for a project of another kind. Safety: read.",
        {"project_id": {"type": "string"}},
        ["project_id"],
    ),
    _t(
        "campus_apply_control_strategy",
        "Apply a hub project's proposed control strategy "
        "(campus_control_strategy): each converter's proposed mode is written "
        "into the island sidecar and the campus file, every preset-filled "
        "value tagged assumed; island formers and units whose Q control the "
        "proposal leaves are not touched. The island study made with the old "
        "controls goes, and the hub must be re-solved when island constraints "
        "are on: returns {changes (unit, pypsa_name, field, from, to, source), "
        "hub_resolve_needed, ledger}. Nothing undoes it in one step. Show the user the proposal and "
        "its loss first. 409 "
        "while the project has a job, or when the proposal is not run or "
        "stale; 422 when it is incomplete, changes nothing, or a value is "
        "refused. Safety: write.",
        {"project_id": {"type": "string"}},
        ["project_id"],
    ),
    _t(
        "campus_control_strategy_card",
        "Preview applying a hub project's proposed control strategy "
        "(campus_control_strategy) without writing: the same card "
        "campus_apply_control_strategy shows, old to new per unit and field, "
        "with the ledger and the consequences as notes. Safety: read.",
        {"project_id": {"type": "string"}},
        ["project_id"],
    ),
]

ROUTES = {
    "campus_control_strategy": _SERVICE_CALL,
    "campus_apply_control_strategy": _SERVICE_CALL,
    "campus_control_strategy_card": [
        ("GET", "/api/campus-electrical/{name}/island/control-strategy/card")
    ],
}

# The island sidecar beside network.nc and the campus file; never the live network.
NON_NETWORK_WRITES = frozenset({"campus_apply_control_strategy"})

EFFECTS = {
    "campus_apply_control_strategy": "unverified",
}
