"""
Live-voice 24 (owner decision LV10-COMM-1, option 2): run_investment_sensitivity_step,
schema and route.

One step of the investment case's sensitivities, queued from chat as one
run-queue job on a copy of the saved project: a driver key and a side, never
a value or a path. Every call shows a confirmation card (execution tier) bound
to the saved project, its investment case and the step. Dispatcher:
`services/chat_dispatchers/ic_sensitivity_step.py`; server side:
`services/ic_sensitivity.py` (`card`, `require_current`, `queue_step`).
"""

from __future__ import annotations

from harness.catalogue_base import _SERVICE_CALL, _t

ORDER = 2026122001

TOOLS = [
    _t(
        "run_investment_sensitivity_step",
        "Run ONE step of the investment case's sensitivities: re-solve a copy of "
        "the SAVED project with one driver moved by the server's fixed step and "
        "price the investment case on it. Give only driver (ppa_price, capex, "
        "opex, discount_rate or degradation) and side (low or high); the step "
        "size is fixed (PPA price ±10 %, capex and opex ±15 %, discount rate "
        "±1 pp, degradation ±0.25 pp/yr) and there is no value, step or path "
        "argument. The project must be saved with no unsaved edits, its "
        "investment case current, no job or sensitivity run in progress and no "
        "campus equipment in the case. The user confirms every step on a card; "
        "never confirm on their behalf. Returns {status: queued, job_id, run_id, "
        "driver, side, step, mode, unit, base}; follow it with wait_for_job. The "
        "step's NPV and IRR land in its run evidence (get_run_evidence run_id): "
        "they are this step's absolute values, never the base case's. The ten "
        "steps at once stay in the Results panel's Sensitivities section. "
        "Refusals: ic_sensitivity_unsaved, ic_sensitivity_network_busy, "
        "ic_sensitivity_case_running, "
        "ic_sensitivity_project_busy, ic_sensitivity_no_case, "
        "ic_sensitivity_case_stale, ic_sensitivity_campus_unsupported, "
        "sensitivity_step_unknown_driver, sensitivity_step_unknown_side, "
        "sensitivity_step_numeric_step, sensitivity_step_path_refused, "
        "sensitivity_step_card_stale. Safety: execution.",
        {
            "driver": {"type": "string", "maxLength": 32},
            "side": {"type": "string", "maxLength": 8},
        },
        ["driver", "side"],
    ),
]

ROUTES = {
    "run_investment_sensitivity_step": _SERVICE_CALL,
}

EFFECTS = {
    "run_investment_sensitivity_step": "unverified",
}
