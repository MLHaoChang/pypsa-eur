"""
Four-stage BESS requirement (DC chain 19, PR 2): get_bess_requirement, schema and route.

The chat side of `GET /api/projects/{name}/bess-requirement`: per design intent of the latest intent comparison,
the BESS size each stage requires and which stage binds it. Dispatcher:
`services/chat_dispatchers/bess_requirement.py`.
"""

from __future__ import annotations

from harness.catalogue_base import _t

ORDER = 2026121701

TOOLS = [
    _t(
        "get_bess_requirement",
        "The battery (BESS) size the open project needs and why, per design intent of the latest intent "
        "comparison in this server session: four stages (1 power, 2 usable energy, 3 inverter rating, 4 backup "
        "strings for availability), sized separately for the load-side and generation-side batteries; each "
        "stage names its drivers. Returns {job_id, status, error, finished_at, sidecars_changed, out_of_date, "
        "could_not_check, summary, intents: [{intent, outcome, bess_requirement, summary}]}. The top `summary` "
        "lists, when they apply, 'could not check whether … changed' (say the result may not be current), "
        "'out of date: …' (the project changed since the run), 'running: …', 'aborted: …' or 'failed: …'; an "
        "intent asked for that the running comparison has not finished has a `state` and 'not built yet'; each "
        "intent's `summary` is a list of lines: those first, then per "
        "group and quantity the value and the stage that sets it, or 'not sized' with the reason: say it, and "
        "NEVER report a not-sized quantity as 0. `held` and `shortfall` compare the requirement with what the "
        "solved network holds. A table of {refused} states why it was not built; a null table means that "
        "intent's loop solved no round, or was aborted or failed. The string availability is the backup "
        "strings' own subsystem value (a necessary floor), NEVER the site's critical-load availability; when "
        "`indicative` is true the per-string reliability is a placeholder. Unit names and notes are capped "
        "(`units_more`, `notes_more` count the rest). Answers status no_data when this server session holds no "
        "comparison (it is kept in memory); refused with unknown_design_intent for an intent the run does not "
        "hold. Safety: read.",
        {
            "intent": {
                "type": "string",
                "description": "One design intent of the latest comparison (e.g. A); omit for every intent.",
            },
        },
    ),
]

ROUTES = {
    "get_bess_requirement": [("GET", "/api/projects/{name}/bess-requirement")],
}
