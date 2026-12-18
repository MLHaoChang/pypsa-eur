"""
Four-stage BESS requirement (DC chain 19, PR 2): the chat view of `GET /api/projects/{name}/bess-requirement`.

`get_bess_requirement` (`services/chat_dispatchers/bess_requirement.py`) hands the route's payload to `chat_view`:
per intent a `summary` (lines naming the binding stage per quantity, per group, led by what makes the run not
current) and the table capped (GK B (98)). Pure: no route, no storage.
"""

from __future__ import annotations

NONE_HELD = (
    "no intent comparison in this server session (the comparison is kept in memory, so a restart "
    "clears it): no BESS requirement to read. Do NOT report a size of 0; run the design-intent "
    "comparison to size it."
)
_RUNNING = "running: the comparison is still running; only the intents it has finished are listed"
_ABORTED = (
    "aborted: the comparison was stopped; only the intents it finished are listed"
)
_FAILED = (
    "failed: the comparison stopped ({error}); only the intents it finished are listed"
)
_CAVEAT = (
    "the backup strings' own subsystem availability (a necessary floor), not the site's critical-load "
    "availability"
)

#: Caps on what reaches the model: unit names per group, notes per table, summary lines per intent.
UNITS_CAP, NOTES_CAP, LINES_CAP = 20, 10, 24


def _stage_names() -> dict[int, str]:
    from services.adequacy import bess_four_stage as bfs

    return {number: name for number, name, _ in bfs.STAGES}


def _line(q: dict, names: dict[int, str]) -> str:
    """One quantity: its value and the stage that sets it, or 'not sized' with the reason (never 0)."""
    if q.get("status") != "sized":
        return f"{q['label']}: not sized ({q.get('reason') or 'no driver'})"
    stage = q["binding_stage"]
    return f"{q['label']}: {q['value']:g} {q['unit']}, set by stage {stage} ({names.get(stage, '?')})"


def _availability_line(a: dict) -> str:
    line = (
        f"{a['label']}: {a['value_pct']:.4f} % with {a['strings']} strings against a target of "
        f"{a['target_pct']:.4f} % ({_CAVEAT})"
    )
    return (
        f"{line}; indicative only: the per-string reliability is a placeholder"
        if a.get("indicative")
        else line
    )


def _capped(lines: list[str]) -> list[str]:
    if len(lines) <= LINES_CAP:
        return lines
    return lines[: LINES_CAP - 1] + [
        f"… {len(lines) - LINES_CAP + 1} more lines in bess_requirement"
    ]


def summary(
    table: dict | None, lead: list[str] = (), state: str | None = None
) -> list[str]:
    """The lines of one intent's table: `lead` first (could not check, out of date, running, aborted, failed),
    then per group and quantity the value and the stage that sets it, and the string availability with its
    subsystem caveat. `state` (queued, running) marks an intent the running comparison has not finished."""
    lines = list(lead)
    if state is not None:
        return lines + [
            f"not built yet: this intent is {state} in the running comparison"
        ]
    if table is None:
        return lines + [
            "not built: this intent's sizing loop solved no round, or was aborted or failed"
        ]
    if "refused" in table:
        return lines + [f"not built: {table['refused']}"]
    from services.adequacy.bess_four_stage import GROUP_LABELS as labels

    names = _stage_names()
    for group, g in table["groups"].items():
        lines += [
            f"{labels.get(group, group)}: {_line(q, names)}"
            for q in g["quantities"].values()
        ]
        if g.get("availability"):
            lines.append(
                f"{labels.get(group, group)}: {_availability_line(g['availability'])}"
            )
    return _capped(lines)


def capped_table(table: dict | None) -> dict | None:
    """The table with each group's unit names and the notes capped; `units_more`/`notes_more` count the rest."""
    if not table or "refused" in table:
        return table
    out = {**table, "groups": {}}
    for group, g in table["groups"].items():
        units = list(g.get("units") or [])
        out["groups"][group] = {**g, "units": units[:UNITS_CAP]}
        if len(units) > UNITS_CAP:
            out["groups"][group]["units_more"] = len(units) - UNITS_CAP
    notes = list(table.get("notes") or [])
    out["notes"] = notes[:NOTES_CAP]
    if len(notes) > NOTES_CAP:
        out["notes_more"] = len(notes) - NOTES_CAP
    return out


def lead_lines(out: dict) -> list[str]:
    lead = list(out.get("could_not_check") or [])
    if out.get("out_of_date"):
        lead.append(f"out of date: {'; '.join(out['out_of_date'])}")
    if out.get("status") == "running":
        lead.append(_RUNNING)
    elif out.get("status") == "aborted":
        lead.append(_ABORTED)
    elif out.get("status") == "failed":
        lead.append(_FAILED.format(error=out.get("error") or "no reason recorded"))
    return lead


def chat_view(out: dict) -> dict:
    """The route's payload with the run-level `summary` lines and, per intent, the capped table and its summary.
    The run-level lines also stand alone, so a run with no finished intent still says them."""
    lead = lead_lines(out)
    return {
        **out,
        "summary": lead,
        "intents": [
            {
                **r,
                "bess_requirement": capped_table(r["bess_requirement"]),
                "summary": summary(r["bess_requirement"], lead, r.get("state")),
            }
            for r in out["intents"]
        ],
    }
