"""Checked grid-readiness scorecard rows (checked-results S9).

The scorecard of the project's saved network, sidecars and grid-code profile
(`grid_readiness_for(source="saved")`; the route and the copilot tool read the
loaded network, unsaved edits included, DC walkthrough 04). A row is checked
when it declares the code's own rule for its id and its stored project value,
judged against its stored limit by that rule, gives the engine's verdict. A
disagreement (a rounding boundary) is withheld, never re-verdicted; rows whose
verdict rests on inputs the scorecard does not store, categorical rows and rows
without a value are named, not checked. Only counts are facts; the harness
writes one line per row.
"""

import hashlib

from harness import answer_numbers
from harness import profile_common as common

PROFILE = "grid-readiness/1"
REFUSALS = frozenset({"network_scope_required", "no_saved_project", "unknown_grid_code_profile",
                      "unsupported_snapshot_scope", "limits_changed_during_read"})
# The warn band is the in-hour uplift; the CI rule; the band of concern (none stored); the per-order limits;
# Pst and Plt, both judged.
# The planning row counts violations over cases the scorecard does not store (GC-03).
NOT_SCALAR = ("energization_peak:", "lole", "oscillation", "harmonic_distortion", "flicker", "current_distortion",
              "planning_criteria")
CATEGORICAL = ("frequency_support", "dynamic:", "grid_former", "ride_through:", "fuel_on_site")
# Caveats the scorecard states, carried with a checked line so a pass never reads as final.
CAVEATS = {"ramp_rate": "This is before mitigation.",
           "rapid_voltage_change": "This is before mitigation. It is a screening upper bound.",
           "rapid_voltage_change_infrequent": "It is a screening upper bound.",
           "motor_start:": "It is a screening estimate.",
           "ssti_uif": "It is a screening result. The binding answer is the electromagnetic-transient (EMT) study.",
           "subsync_series_resonance": "It is a screening result. The binding answer is the electromagnetic-transient (EMT) study.",
           **dict.fromkeys(("campus_scr", "campus_escr", "campus_wscr"),
                           "It is a static screen. The binding answer is the root-mean-square (RMS) or electromagnetic-transient (EMT) study.")}
METRICS = {
    "checked_pass": {"formula_id": "grid-readiness-checked-pass/1", "unit": "rows",
                     "label": "Scorecard rows checked as pass"},
    "checked_warn": {"formula_id": "grid-readiness-checked-warn/1", "unit": "rows",
                     "label": "Scorecard rows checked as warn"},
    "checked_fail": {"formula_id": "grid-readiness-checked-fail/1", "unit": "rows",
                     "label": "Scorecard rows checked as fail"},
    "not_checked": {"formula_id": "grid-readiness-not-checked/1", "unit": "rows",
                    "label": "Scorecard rows not checked"},
}
DISCLOSURE = (
    "This is the grid-readiness scorecard as the app shows it, from the project's saved network and sidecars. "
    "A row is checked when its stored value, judged against its stored limit by the row's declared rule, gives the scorecard's verdict. "
    "The scorecard is advisory screening, not a grid-code study."
)
DISPOSITION_WORDS = {
    "unknown": "an input is missing",
    "not_scalar": "its verdict rests on inputs the scorecard does not store",
    "categorical": "it is a yes-or-no requirement, not a number against a limit",
    "boundary_disagreement": "its stored, rounded value sits on the limit, so its verdict cannot be recomputed",
    "rule_mismatch": "it does not declare the rule the scorecard uses for it",
}
# The words the Grid readiness panel shows for each verdict (GridReadinessScorecard.tsx).
VERDICT_WORDS = {"pass": "Pass", "warn": "Warn", "fail": "Fail", "unknown": "Unknown"}
COMPARATOR_WORDS = {"<=": "at most", "<": "below", ">=": "at least"}


def _registered():
    from services.adequacy import grid_readiness as G

    return {"scr": G.RULE_SCR, "ramp_rate": G.RULE_RAMP, "rapid_voltage_change": G.RULE_RVC,
            "rapid_voltage_change_infrequent": G.RULE_RVC, "reactive_range": G.RULE_REACTIVE,
            "voltage_unbalance": G.RULE_UNBALANCE, "motor_start:": G.RULE_MOTOR_START,
            G.SSTI_UIF: G.RULE_UIF, G.SUBSYNC_SR: G.RULE_SUBSYNC, **dict.fromkeys(G._STRENGTH, G.RULE_STRENGTH)}


def _named(row_id, prefixes):
    return any(row_id == p or (p.endswith(":") and row_id.startswith(p)) for p in prefixes)


def _by_id(mapping, row_id):
    """A row's entry in ``mapping``: its own id's, else (a per-unit row, ``motor_start:<unit>``) its prefix's."""
    if row_id in mapping:
        return mapping[row_id]
    return mapping.get(row_id.partition(":")[0] + ":") if ":" in row_id else None


def source(ctx, entity):
    from fastapi import HTTPException

    from services import campus_electrical_service as ce
    from services import chat_tools, dirty_state, project_registry
    from services.adequacy import grid_limits
    from services.adequacy.grid_readiness import grid_readiness_for

    if entity != "network":
        raise ValueError("network_scope_required")
    if not ctx.project_uuid:
        raise ValueError("no_saved_project")
    with chat_tools._acting() as (db, user):
        project = project_registry.resolve_project(db, user, ctx.project_uuid)
    root = project_registry.project_dir(project)
    if not (root / ce.NETWORK_FILE).is_file():
        raise ValueError("no_saved_project")
    limits = root / grid_limits.SIDECAR_NAME
    before = _file_sha256(limits)
    try:
        card = grid_readiness_for(project, source="saved")  # the route's own load path, locks and profile resolution
    except HTTPException as exc:
        if isinstance(exc.detail, dict) and exc.detail.get("error_kind") == "unknown_grid_code_profile":
            raise ValueError("unknown_grid_code_profile") from exc
        raise
    if _file_sha256(limits) != before:
        raise ValueError("limits_changed_during_read")
    keep = ("id", "requirement", "limit", "unit", "project_value", "verdict", "assumed", "rule")
    return {
        "version": 1,
        "profile": PROFILE,
        "entity_id": entity,
        "index": ["saved scorecard"],
        "grid_code": {"id": card["profile"]["id"], "title": card["profile"].get("title")},
        "rows": [{k: r.get(k) for k in keep if k in r} for r in card["rows"]],
        "excluded": [{k: e.get(k) for k in ("id", "requirement", "reason")} for e in card.get("excluded") or []],
        "unsaved_edits": bool(dirty_state.is_dirty(ctx)),
        # The user's limits sidecar, whole: any edit to it (a note included) makes
        # earlier evidence stale, even where every row reads the same.
        "limits_sha256": before,
    }


def _file_sha256(path):
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def disposition(row, registered=None):
    """(disposition, recomputed verdict or None) for one stored row."""
    from services.adequacy.grid_readiness import _judge

    registered = _registered() if registered is None else registered
    rid = row["id"]
    if _named(rid, CATEGORICAL):
        return "categorical", None
    if _named(rid, NOT_SCALAR):
        return "not_scalar", None
    value, limit = row.get("project_value"), row.get("limit")
    if (row.get("verdict") == "unknown" or isinstance(value, bool) or isinstance(limit, bool)
            or not isinstance(value, (int, float)) or not isinstance(limit, (int, float))
            or not common.finite([float(value), float(limit)])):
        return "unknown", None
    if "rule" not in row or _by_id(registered, rid) != row["rule"]:
        return "rule_mismatch", None
    verdict = _judge(float(value), float(limit), row["rule"])
    return ("checked" if verdict == row["verdict"] else "boundary_disagreement"), verdict


def calculate(raw, scope):
    if raw.get("version") != 1 or raw.get("profile") != PROFILE or raw["entity_id"] != scope["entity_id"]:
        raise ValueError("grid_readiness_source_identity")
    if "start" in scope:
        raise ValueError("unsupported_snapshot_scope")
    counts = dict.fromkeys(METRICS, 0)
    registered = _registered()
    for row in raw["rows"]:
        kind, _ = disposition(row, registered)
        if kind == "checked" and row["verdict"] in ("pass", "warn", "fail"):
            counts["checked_" + row["verdict"]] += 1
        else:
            counts["not_checked"] += 1
    return common.facts_and_slots(scope, METRICS, counts, {}, len(raw["rows"]))


def _number(v):
    return repr(round(float(v), 4)).removesuffix(".0")


def _with_unit(value, unit):
    return answer_numbers.figure(value, unit) if unit else answer_numbers.quantity(value)


def notes(raw, label):
    from services.adequacy.grid_readiness import RAMP_UNREADABLE

    unreadable = RAMP_UNREADABLE.split("{}")[0]  # a limit the scorecard could not read (DC 40c R3)
    title = raw["grid_code"].get("title") or raw["grid_code"].get("id") or "the grid code"
    lines = [f"Against {label(str(title))}, from the project's saved network."]
    if raw["unsaved_edits"]:
        lines.append("Unsaved edits are not included.")
    registered = _registered()
    for row in raw["rows"]:
        kind, _ = disposition(row, registered)
        name = label(str(row.get("requirement") or row["id"]))
        if kind == "checked":
            unit = label(str(row["unit"])) if row.get("unit") else ""
            words = COMPARATOR_WORDS[row["rule"]["comparator"]]
            lines.append(f"{name} is {_with_unit(row['project_value'], unit)}, against a limit of {words} "
                         f"{_with_unit(row['limit'], unit)}. The verdict is {VERDICT_WORDS.get(row['verdict'], row['verdict'])}.")
            if (caveat := _by_id(CAVEATS, row["id"])):
                lines.append(caveat)
            if row.get("assumed"):
                lines.append("The limit is assumed.")
        elif kind == "unknown" and str(row.get("source") or "").startswith(unreadable):
            # DC 40c R3: a limit that could not be read says why, not "an input is missing".
            lines.append(f"{name} is not checked. {label(str(row['source']))}")
        else:
            lines.append(f"{name} is not checked, because {DISPOSITION_WORDS[kind]}.")
    if raw.get("excluded"):
        lines.append("The following are left out as not applicable to this project. They have no verdict and are not counted.")
        lines.extend(f"{label(str(e.get('requirement') or e['id']))} is left out because {label(str(e['reason']))}."
                     for e in raw["excluded"])
    return lines
