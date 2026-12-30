"""
The island report of a hub project (campus island plan, I9a).

``island_report(project)`` is the payload the panel shows and the bundle
carries: a list of tables, each ``{id, title, model, caveat, columns, rows,
assumed_rows}``. The plan's rules for it (I9):

* every table states that the study is a screening, not a certificate
  (``CAVEAT``);
* every table names the model behind it;
* every row that rests on an ``assumed`` value is marked (``assumed_rows``,
  indexes into ``rows``).

It reads what is on disk: the project's island sidecar, the last island
study (``campus_electrical_service.run_island_study``) and the campus run's
selected hours (I3b), and the island-hours results of the campus run
(I9b): the island steady state and short circuit (I4, I5, I5b,
``island_static_campus``) and the island frequency check (I6,
``island_frequency_campus``), each table read against its gridspine column
contract. Each table names its ``group`` (``GROUPS``, the plan's order).
What is missing is listed in ``missing``, never invented; a file whose
columns are not the contract's is listed there too, never shown.
"""
from __future__ import annotations

import json
import math

import pandas as pd

try:
    from gridspine.schema.sources import is_assumed
except ImportError:                              # a build without gridspine reads a stored study all the same
    def is_assumed(source):
        return source in ("assumed", "calculated")

CAVEAT = ("Screening, not a certificate: a steady-state hub LP, converter-aware fault "
          "current and aggregate-frequency screening of the site's island capability.")

_INPUTS_MODEL = "island sidecar (island_config.json): the study's inputs"
_RANKING_MODEL = "campus ranking on the hub dispatch at the campus run's hours"
#: The report's groups, in the plan's order (I9).
GROUPS = ("inputs", "study", "hours", "static", "frequency")
STATIC_MISSING = "island steady state and short circuit at the island hours"
FREQ_MISSING = "island frequency check"
_STATIC_TITLES = {
    "flow": "Island load flow at the island hours",
    "flow_units": "Units in the island load flow",
    "flow_bus": "Bus voltages in the island",
    "flow_branch": "Branch loading in the island",
    "sc": "Fault levels as the island forms and once steady",
    "relays": "Relay sensitivity in the island",
    "relays_imax": "Relay current at each grid-forming current limit",
    "unbalanced": "Unbalanced fault levels",
    "earth": "Earth reference, island against grid-connected",
    "earth_relays": "Earth-fault relay sensitivity",
}
_FREQ_TITLES = {
    "events": "Frequency events at every hour (E1–E6)",
    "losses": "Network losses against the lossless islanding step",
    "bridge": "Bridge energy of the UPS and grid-forming units",
    "planned": "Planned islanding",
    "ups": "UPS ride-through",
    "whole_genset": "Loss of a whole genset at once",
    "outage": "How long the site lasts an outage",
}


#: Every table id the report can hold, in report order; a hub shows the ones
#: its run produced. A plain literal: the assistant inventory reads it without
#: importing this module. The chat tool's `table` argument reads this list, and
#: a test pins it to the builders' title maps.
TABLE_IDS = (
    "requirements", "units", "differences", "costs", "binding", "facts", "island_hours",
    "static_summary", "static_flow", "static_flow_units", "static_flow_bus",
    "static_flow_branch", "static_sc", "static_relays", "static_relays_imax",
    "static_unbalanced", "static_earth", "static_earth_relays",
    "freq_summary", "freq_events", "freq_losses",
    "freq_bridge", "freq_planned", "freq_ups", "freq_whole_genset", "freq_outage",
)


def _table(tid, title, model, columns, rows, assumed_rows=(), group="inputs"):
    return {"id": tid, "group": group, "title": title, "model": model, "caveat": CAVEAT,
            "columns": list(columns), "rows": [list(r) for r in rows],
            "assumed_rows": sorted(assumed_rows)}


def _requirements(island) -> dict:
    req = island["requirements"]
    rows, assumed = [], []
    for field in sorted(req["values"]):
        source = req["sources"].get(field, "assumed")
        if is_assumed(source):
            assumed.append(len(rows))
        rows.append([field, req["values"][field], source])
    for name in sorted(req["frequency_limits"]):
        lim = req["frequency_limits"][name]
        for field in sorted(lim["values"]):
            source = lim["sources"][field]
            if is_assumed(source):
                assumed.append(len(rows))
            rows.append([f"{name}.{field}", lim["values"][field], source])
    for field in ("scenarios", "linearised_uc", "ride_through_storage", "fuel_pipeline_holds"):
        rows.append([field, req[field], "definition"])
    return _table("requirements", "Island requirements", _INPUTS_MODEL,
                  ("field", "value", "source"), rows, assumed)


def _units(island) -> dict:
    rows, assumed = [], []
    for name in sorted(island["units"]):
        unit = island["units"][name]
        mode = unit.get("control") or unit.get("governor") or ""
        guessed = sorted(f for f, s in unit.get("sources", {}).items() if is_assumed(s))
        if guessed:
            assumed.append(len(rows))
        rows.append([name, unit["kind"], mode, ", ".join(guessed)])
    return _table("units", "Island units and control modes", _INPUTS_MODEL,
                  ("unit", "kind", "control or governor", "assumed fields"), rows, assumed)


#: The report's word for a variant that checked nothing (``services.solver.island.not_checked_reason``).
NOT_CHECKED_WORDS = "Not checked"


def _outcome(v, limits: bool = True) -> tuple[str | None, str | None]:
    """(status, reason) of a variant in the report's words: the reason as full sentences, None when the
    status says it all. ``limits``: False for the baseline, which has none. ``services.solver.island`` owns the rules and the words."""
    from services.solver.island import (
        INFEASIBLE, NOT_CHECKED, PIPELINE_WORDS, capital, fuel_if_assumed, fuel_shortfall, refusal_words)

    status, reason = v.get("status"), v.get("reason")
    if status == NOT_CHECKED:
        status = NOT_CHECKED_WORDS
    elif status == "refused":
        status, reason = "Refused", refusal_words(reason) if reason else None
    elif status in INFEASIBLE or v.get("condition") in INFEASIBLE:
        status, reason = "Infeasible", reason or (
            "no plan within the allowed sizes meets the island limits" if limits else
            "no plan within the allowed sizes serves the site, even without the island limits")
    if short := fuel_shortfall(v.get("facts")):
        # Only an unchecked variant has a reason beside its shortfall.
        reason = f"{short}. The rest was not checked: {reason}" if reason else short
        status = "Fuel too small" if status == "ok" else status
    elif status == "ok" and ((v.get("facts") or {}).get("fuel") or {}).get("status") == "pipeline":
        reason = reason or PIPELINE_WORDS
    elif status == "ok" and not reason:
        why = ((v.get("facts") or {}).get("fuel") or {}).get("why")
        reason = fuel_if_assumed(v.get("facts"))
        if reason and not v["facts"]["fuel"]["tank"]["holds"]:
            status = "Fuel not decided"
        reason = reason or (f"The fuel is not checked: {why}" if why else None)
    if reason:
        reason = capital(reason)
        reason += "" if reason.endswith(".") else "."
    return status, reason


def _costs(study) -> dict:
    variants = study["variants"]
    capability = study.get("cost_of_island_capability") or {}
    baseline = variants.get("baseline") or {}
    status, reason = _outcome(baseline, limits=False)
    rows = [["baseline (no island rows)", status, baseline.get("objective"),
             0.0 if status == "ok" else None, reason]]
    for sc in study.get("scenarios") or [k for k in variants if k != "baseline"]:
        v = variants.get(sc) or {}
        status, reason = _outcome(v)
        rows.append([sc, status, v.get("objective"), capability.get(sc), reason])
    return _table("costs", "Cost of island capability", study.get("model", "hub LP"),
                  ("scenario", "status", "objective", "cost of island capability", "reason"), rows, group="study")


def _binding(study) -> dict:
    rows = []
    from services.solver.island import NOT_CHECKED

    for sc, v in study["variants"].items():
        if v.get("status") == NOT_CHECKED:         # never "none reached": no limit was applied or proven
            if sc != "baseline":
                rows.append([sc, NOT_CHECKED_WORDS, None, None])
            continue
        if v.get("binding_note"):                  # a mixed-integer solve: no duals, so never "none reached"
            rows.append([sc, v["binding_note"], None, None])
            continue
        for b in (v.get("binding") or []):
            hours = b["hours"]
            rows.append([sc, b["row"], len(hours) if hours is not None else "static",
                         float(sum(b["duals"]))])
    return _table("binding", "Island limits that were reached, and what each costs", study.get("model", "hub LP"),
                  ("scenario", "row", "hours binding", "sum of duals"), rows, group="study")


def _facts(study) -> dict:
    rows = []
    for sc, v in study["variants"].items():
        facts = v.get("facts") or {}
        if not facts or facts.get("skipped"):      # no rows were built, so there is nothing to state
            continue
        uc = facts.get("uc") or {}
        rows.append([sc, facts.get("n_plus_k"), (facts.get("fuel") or {}).get("status"),
                     uc.get("status"), ", ".join(uc.get("committed") or []),
                     (facts.get("surplus") or {}).get("status") if facts.get("surplus") else None])
    return _table("facts", "Ride-through, fuel and unit commitment", study.get("model", "hub LP"),
                  ("scenario", "N+k", "fuel", "unit commitment", "committed gensets", "surplus"),
                  rows, group="study")


def _island_hours(selected_csv) -> dict | None:
    if not selected_csv.is_file():
        return None
    try:
        from gridspine.ranking.campus import ISLAND_CRITERIA
    except ImportError:                          # a build without gridspine has no ranking
        return None

    island = {r for r, _ in ISLAND_CRITERIA}
    sel = pd.read_csv(selected_csv)
    rows = []
    for period, hour, reasons in zip(sel["period"], sel["hour"], sel["reasons"]):
        mine = [r for r in str(reasons).split(";") if r in island]
        if mine:
            rows.append([int(period), int(hour), "; ".join(mine)])
    return _table("island_hours", "Island critical hours", _RANKING_MODEL,
                  ("period", "hour", "island reasons"), rows, group="hours")


#: How many hours one line of a summary names.
ENTRIES_SHOWN = 20


def _hours_text(entries) -> str:
    """``[[period, hour, *rest]]`` as ``p<period> h<hour> rest…``, ``; ``-joined."""
    return _entries([" ".join([f"p{e[0]}", f"h{e[1]}", *(str(x) for x in e[2:])]) for e in entries])


def _entries(said) -> str:
    """``; ``-joined, at most ``ENTRIES_SHOWN`` of them, or "none"."""
    more = len(said) - ENTRIES_SHOWN
    return "; ".join([*said[:ENTRIES_SHOWN], *([f"and {more} more"] if more > 0 else [])]) or "none"


def _old_rule(rule) -> bool:
    from services.campus_electrical_service import RUNNING_RULE

    return rule != RUNNING_RULE


UNREADABLE_TEXT = "This value cannot be read. Run the campus study again."
OLD_RULE_TEXT = (
    "An app update changed how the island is checked after this run. Run the campus study again.")


def _rule_text(rule) -> str:
    return OLD_RULE_TEXT if _old_rule(rule) else (
        "With the tie open, the load step, unit trip and PV loss count only the genset units that run in that hour. "
        "With the tie closed, they count every built unit. The moment the grid opens counts only the running units.")


def _hours_rule_text(rule) -> str:
    from services.campus_electrical_service import HOURS_RULE

    return OLD_RULE_TEXT if rule != HOURS_RULE else "The check goes through every hour of the plan."


def _event_rule_text(rule) -> str:
    from services.campus_electrical_service import EVENT_RULE

    return ("The rate of change is the steepest one over the window anywhere in the event. Each event runs until it has "
            "settled, and fails when a UPS on its battery is rated below its load or runs out of energy. A battery gives and "
            "takes only what it has stored at the start or the end of the hour, whichever is less. "
            "The start from a dead bus picks up the critical load of its own hour, in the order of the pickup blocks and with "
            "the last one cut to what is left, so the first blocks are the larger steps. All genset units left are synchronised "
            "first, one after the other. A load that rises during a long outage is judged at its own hour." if rule == EVENT_RULE else
            "This run used an earlier rule for how an event is judged. Run the campus study again.")


def _static_rule_text(rule) -> str:
    return OLD_RULE_TEXT if _old_rule(rule) else (
        "The moment the grid opens counts only the genset units that run in that hour. The steady state counts every built "
        "unit.")


def _not_viable_text(entries) -> str:
    from services.campus_island_verdict import flow_words

    said = []
    for period, hour, note in entries:
        how, why = flow_words(note)
        said.append(f"hour {hour} of {period}: the island load flow {how} ({why})")
    return _entries(said)


NO_RESULT = " has no result"


def _not_judged_text(entries) -> str:
    """``[period, hour, why]``, a flow's note in the words of ``flow_words``.
    Hours with one reason share a line: a hub can have hundreds of them, and
    the hours that fail stand below."""
    from services.adequacy.grid_readiness import SCENARIO_WORDS
    from services.campus_island_verdict import EVENT_WORDS, F, flow_words

    hours = {}
    for period, hour, why in entries:
        note = why.removeprefix(f"{F.NOT_VIABLE_CLOSED}: ")
        if note != why:
            how, reason = flow_words(note)
            why = f"the island load flow {how} ({reason})"
        elif why.endswith(NO_RESULT):
            what = why.removesuffix(NO_RESULT)
            scenario = what.removeprefix("the scenario ")
            what = EVENT_WORDS.get(what, what) if scenario == what else (
                f"the {SCENARIO_WORDS.get(scenario, scenario)} scenario")
            why = what + NO_RESULT
        hours.setdefault((period, why), []).append(str(hour))
    said = []
    for (period, why), found in hours.items():
        more = len(found) - ENTRIES_SHOWN
        named = ", ".join(found[:ENTRIES_SHOWN]) + (f" and {more} more" if more > 0 else "")
        said.append(f"hour{'' if len(found) == 1 else 's'} {named} of {period}: {why}")
    return _entries(said)


def _plan_reserve_text(held) -> str:
    """What the plan held (E3-10), or that it held nothing."""
    if held is None:
        return ("The plan reserves nothing for the island's losses and no energy in its batteries for an outage. "
                "Solve again with the island limits on to reserve them.")
    if held.get("needed") is False:
        return ("No reserve is needed: the backup requirements of this site do not ask it to carry its load through an "
                "outage of the grid without a break.")
    losses = ", ".join(f"{mw:.3g} MW" + ("" if period == "None" else f" in {period}")
                       for period, mw in held["loss_mw"].items())
    assumed = " (assumed: 1 % of the largest load)" if held["loss_assumed"] else ""
    reserves = f"The plan reserves {losses}{assumed} for the island's losses."
    if held["seconds"] is None:
        return f"{reserves} It has no grid-forming battery to hold energy in."
    said = (f"Each grid-forming battery can last {held['seconds']:g} s after an outage. It needs {held['needed_s']:g} s, "
            f"until {held['for']}. {reserves}")
    if held["seconds"] < held["needed_s"]:
        said += " The time set is shorter than the time needed."
    return said


def _reserve_short_text(short) -> str:
    return _entries([str(s["text"]) for s in short])


def _keep_text(entries) -> str:
    """``[period, hour, genset, units, MW, note]``: what would help at each failing hour with the tie open."""
    from services.campus_island_verdict import F

    said = []
    for period, hour, genset, units, mw, note in entries:
        if genset is None:
            what = KEEP_NONE_TEXT if note == F.KEEP_NONE else note
        else:
            size = "running" if units is None else f"{units} unit{'' if units == 1 else 's'} running"
            total = " in total" if units is not None and units > 1 else ""
            what = f"this check passes if “{genset}” keeps {size} at {mw:g} MW{total}{note.removeprefix(F.KEEP_HELPS)}"
        said.append(f"hour {hour} of {period}: {what}")
    return _entries(said)


KEEP_NONE_TEXT = "keeping a single genset running is not enough, whatever the number of its units"
#: Muted, below the summary that names a genset to keep running.
KEEP_NOTE = "Only this check was run again with these units."


#: The values of a summary that need a sentence, by its group; every other list of hours reads as text.
def _outage_text(said) -> str:
    """The summary's note of the time asked: the time, the scenarios it was checked for and, where the period
    ends before it, in how many hours only the time left was tried. The hours that fail have their own line."""
    if said["sustained_h"] is None:
        return "no time was asked"
    text = f"{said['sustained_h']:g} h asked, checked for {', '.join(said['scenarios']) or 'no scenario'}"
    if n := said["shorter_hours"]:
        text += (f"; in {n} hour{'' if n == 1 else 's'} the period ends before the time asked is over, "
                 "so only the time left was tried")
    return text


def _fuel_text(said) -> str:
    words = {"pass": "enough", "fail": "not enough", "not judged": "not judged", "not asked": "not asked",
             "does not apply": "does not apply"}
    head = words[said["verdict"]]
    if said.get("hours"):
        head = f"{head} for {said['hours']:g} h"
    return f"{head}: {said['why']}" if said.get("why") else head


_SUMMARY_TEXT = {
    "frequency": {"running_rule": _rule_text, "event_rule": _event_rule_text, "hours_rule": _hours_rule_text,
                  "not_judged_hours": _not_judged_text, "not_viable_hours": _not_viable_text, "keep_running": _keep_text,
                  "plan_reserve": _plan_reserve_text, "reserve_short": _reserve_short_text, "after_the_battery": _entries,
                  "outage": _outage_text, "fuel": _fuel_text},
    "static": {"running_rule": _static_rule_text},
}


def _summary_table(tid, title, summary, keys, group) -> dict:
    """A driver summary as ``(item, value)`` rows: its hour lists as text, its
    other values as they are, then one row per governor note and per ledger line. A run
    that judged chosen hours only says so in the table's ``hours_note``."""
    rows = []
    for key in keys:
        # a run from before the rule was recorded names none, which says that it used an earlier one
        if key in ("label", "ledger", "models", "governor_notes", "hours_note", "fault_rule") or (
                key not in summary and key not in ("running_rule", "event_rule", "hours_rule")):
            continue
        if key == "outage_rule":
            continue
        value = summary.get(key)
        try:
            if key in _SUMMARY_TEXT.get(group, ()):
                value = _SUMMARY_TEXT[group][key](value)
            elif isinstance(value, list) and all(isinstance(e, list) for e in value):
                value = _hours_text(value)
            elif isinstance(value, list):
                value = ", ".join(str(v) for v in value)
        except (AttributeError, LookupError, OverflowError, TypeError, ValueError):    # an imported project can hold any value
            value = UNREADABLE_TEXT
        rows.append([key, value])
    for key in ("governor_notes", "ledger"):
        lines = summary.get(key, [])
        rows += [[key, line] for line in (lines if isinstance(lines, list) else [UNREADABLE_TEXT])]
    table = _table(tid, title, summary.get("label", ""), ("item", "value"), rows, group=group)
    if note := summary.get("hours_note"):
        table["hours_note"] = note
    return table


#: Columns a later contract added, and what a run written before them lacks.
#: Such a run reads them as empty, not as off the contract.
_LATER_COLUMNS = {
    "trip_s": "trip times",
    "trips": "how much of a genset the unit trip takes out",
    "note": "what the simulated time does not show",
    "rating_mw": "the ratings of the UPSs",
    "it_mw": "the loads of the UPSs",
    "must_last_s": "how long a battery must last",
    "lasts_min": "how long the batteries last",
    "pickup_complete": "whether the start from a dead bus settled after its last block",
    "blocks": "how many blocks the hour's load takes",
    "needed_for": "what sets the time the UPSs have to last",
    "ikss_min_end_ka": "the minimum fault currents with the cables as hot as the fault leaves them",
}


def _read(path, columns, missing, notes=None, note_column=None):
    """The CSV's rows, or None (listed in ``missing``) when its header is not
    ``columns``, or ``columns`` without the later ones (``_LATER_COLUMNS``).
    Those read as empty, and ``missing`` says the run predates them, so an
    empty ``trip_s`` is not read as "no trip". Empty cells read as None.

    A last column ``note_column`` (the cable R basis a load flow names when a
    cable has ``r_basis``, LG-05 GK A R3) is no contract column: it leaves the
    rows, and its distinct texts go in ``notes[note_column]`` in first-seen
    order. An empty or whitespace-only cell holds no text; any other value is
    one, read as a string."""
    df = pd.read_csv(path)
    if note_column is not None and list(df.columns)[-1:] == [note_column]:
        text = list(dict.fromkeys(str(v) for v in df.pop(note_column) if pd.notna(v) and str(v).strip()))
        if text and notes is not None:
            notes[note_column] = text
    have, want = list(df.columns), list(columns)
    if have != want:
        if have != [c for c in want if c in have or c not in _LATER_COLUMNS]:
            missing.append(f"{path.name} (columns differ from the contract)")
            return None
        # empty is not "no trip": the run predates the column
        lacks = ", ".join(_LATER_COLUMNS[c] for c in want if c in _LATER_COLUMNS and c not in have)
        missing.append(f"{path.name} was written by an earlier version: re-run for {lacks}")
    df = df.reindex(columns=want)
    return df.astype(object).where(pd.notna(df), None)


#: LG-05 (GK A W1, UX 2): the line for a recorded cable R basis this version cannot read. It names no
#: file: the app offers no download of the island CSVs.
BASIS_UNREAD = "Cable resistance basis: this run recorded it in a form this version cannot show."


def _basis_line(texts, display_note):
    """The card line for a table's recorded cable R basis ``texts`` (the
    distinct cells of its ``cable_r_basis`` column), or None when it has none.

    Each text ``display_note`` reads gives its sentence (a run mixing 50 and
    60 Hz gives both). A text it does not read, say one stored before a wording
    change, is never dropped and never shown raw: it adds ``BASIS_UNREAD``."""
    if not texts:
        return None
    sentences = [display_note(t) for t in texts]
    lines = list(dict.fromkeys(s for s in sentences if s))
    if None in sentences:
        lines.append(BASIS_UNREAD)
    return " ".join(lines)


def _static_tables(run_dir, missing) -> list:
    try:
        from gridspine.drivers.campus_study import ISLAND_STATIC_CSV, ISLAND_STATIC_SUMMARY_JSON
        from gridspine.static.cable_r import BASIS_COLUMN, display_note
        from gridspine.static.island_hours import MODELS, SUMMARY_KEYS, TABLES, TWO_VALUES_KEYS
    except ImportError:                          # a build without gridspine has no island hours
        missing.append(STATIC_MISSING)
        return []
    summary_path = run_dir / ISLAND_STATIC_SUMMARY_JSON
    if not summary_path.is_file():
        missing.append(STATIC_MISSING)
        return []
    summary = json.loads(summary_path.read_text())
    models = summary.get("models") or {}
    tables = [_summary_table("static_summary", "Island steady state and short circuit: what fails",
                             summary, (*SUMMARY_KEYS, *TWO_VALUES_KEYS), "static")]
    from services.campus_electrical_service import FLOW_LEFT_OUT, hours_left_out

    if note := hours_left_out(run_dir, FLOW_LEFT_OUT):
        tables[0]["note"] = note
    for name, columns in TABLES:
        fname = ISLAND_STATIC_CSV[name]
        if not (run_dir / fname).is_file():
            missing.append(fname)
            continue
        notes = {}
        df = _read(run_dir / fname, columns, missing, notes, BASIS_COLUMN if name.startswith("flow") else None)
        if df is None:
            continue
        # an empty cell (no assumed input) reads as None
        assumed = [i for i, v in enumerate(df["assumed"]) if v] if "assumed" in columns else []
        table = _table(f"static_{name}", _STATIC_TITLES[name], models.get(fname, MODELS[name]),
                       columns, df.values.tolist(), assumed, group="static")
        # only then, so a run without a library cable keeps its payload
        if line := _basis_line(notes.get(BASIS_COLUMN), display_note):
            table[BASIS_COLUMN] = line
        tables.append(table)
    return tables


#: An older run has no such table: never read as "the site holds it".
WHOLE_GENSET_MISSING = "loss of a whole genset at once (not calculated in this run: run the campus study again)"
WHOLE_GENSET_NOTE = "Shown for comparison with the unit trip. It does not change the verdict."

#: A frequency table shows at most this many rows (grid-to-process 10).
FREQ_ROWS_SHOWN = 200


def _freq_tables(run_dir, missing) -> list:
    try:
        from gridspine.drivers import campus_study as cs
        from gridspine.static import frequency as F
        from gridspine.static.cable_r import BASIS_COLUMN, display_note
    except ImportError:
        missing.append(FREQ_MISSING)
        return []
    summary_path = run_dir / cs.FREQ_SUMMARY_JSON
    if not summary_path.is_file():
        missing.append(FREQ_MISSING)
        return []
    try:
        summary = json.loads(summary_path.read_text())
    except ValueError:
        summary = None
    if not isinstance(summary, dict):
        missing.append(f"{cs.FREQ_SUMMARY_JSON} (cannot be read)")
        summary = {}
    model = summary.get("label") or F.LABEL
    tables = [_summary_table("freq_summary", "Island frequency: what fails", summary,
                             (*cs.FREQ_SUMMARY_KEYS, *cs.FREQ_TWO_VALUES_KEYS), "frequency")]
    keep = summary.get("keep_running")
    if any(isinstance(e, list) and len(e) > 2 and e[2] is not None for e in (keep if isinstance(keep, list) else ())):
        tables[0]["note"] = KEEP_NOTE
    for fname, columns in ((cs.FREQ_EVENTS_CSV, F.EVENT_COLUMNS),
                           (cs.FREQ_LOSSES_CSV, F.LOSSES_COLUMNS), (cs.FREQ_BRIDGE_CSV, F.BRIDGE_COLUMNS),
                           (cs.FREQ_PLANNED_CSV, F.PLANNED_COLUMNS), (cs.FREQ_UPS_CSV, F.UPS_COLUMNS),
                           (cs.FREQ_WHOLE_GENSET_CSV, F.EVENT_COLUMNS)):
        if not (run_dir / fname).is_file():
            missing.append(WHOLE_GENSET_MISSING if fname == cs.FREQ_WHOLE_GENSET_CSV else fname)
            continue
        notes = {}   # LG-05 (GK A R3): the losses come from a load flow, which names its cable R basis
        df = _read(run_dir / fname, columns, missing, notes,
                   BASIS_COLUMN if fname == cs.FREQ_LOSSES_CSV else None)
        if df is None:
            continue
        key = fname.removeprefix("campus_freq_").removesuffix(".csv")
        title = _FREQ_TITLES[key]
        df, shown = _worst_first(df, fname, F)
        title += shown
        if "ok" in df.columns and "binding" in df.columns:
            df = df.astype({"ok": object})
            na = _not_run_rows(df, F)
            df.loc[na, "ok"] = df.loc[na, "binding"]        # ok None shown as what it means
            df.loc[_two_value_rows(df, F), "ok"] = F.NOT_JUDGED
        table = _table(f"freq_{key}", title, model, columns, df.values.tolist(), group="frequency")
        if fname == cs.FREQ_WHOLE_GENSET_CSV:
            table["note"] = WHOLE_GENSET_NOTE
        # only then, so a run without a library cable keeps its payload (as the flow tables)
        if line := _basis_line(notes.get(BASIS_COLUMN), display_note):
            table[BASIS_COLUMN] = line
        tables.append(table)
    tables += _outage_table(run_dir, summary, model, missing, cs)
    return tables


def _outage_table(run_dir, summary, model, missing, cs) -> list:
    """How long the site lasts, in each hour of the plan (``gridspine.static.outage_check``): the hours that
    fail first, then those not judged. A run from before the check has no table; its rule mark says so."""
    if not summary.get("outage_rule"):
        return []
    from gridspine.static.outage_check import COLUMNS, FAIL, NOT_JUDGED, PASS

    path = run_dir / cs.ISLAND_OUTAGE_CSV
    if not path.is_file():
        missing.append(cs.ISLAND_OUTAGE_CSV)
        return []
    df = _read(path, COLUMNS, missing)
    if df is None:
        return []
    order = df["verdict"].map({FAIL: 0, NOT_JUDGED: 1, PASS: 2}).fillna(3)
    df = df.loc[order.sort_values(kind="stable").index]
    failing, open_ = int((df["verdict"] == FAIL).sum()), int((df["verdict"] == NOT_JUDGED).sum())
    title = (f"{_FREQ_TITLES['outage']}: {failing} rows fail, {open_} not judged"
             + (f"; the first {FREQ_ROWS_SHOWN} shown, {cs.ISLAND_OUTAGE_CSV} holds all"
                if len(df) > FREQ_ROWS_SHOWN else ""))
    rows = df.head(FREQ_ROWS_SHOWN).astype(object).where(lambda d: d.notna(), None)
    return [_table("freq_outage", title, model, COLUMNS, rows.values.tolist(), group="frequency")]


#: The column that says whether a row fails, where it is not ``ok``.
_VERDICT_COLUMNS = {"losses": "i4_viable", "planned": "feasible", "ups": "autonomy_ok"}


def _worst_first(df, fname, F) -> tuple:
    """``(rows, words)`` of a frequency table, which has every hour of the
    plan: the failing rows first, the worst of them at the top, then the rest
    in the order run. At most ``FREQ_ROWS_SHOWN`` are shown; the words, for
    the title, count what fails and what was not run (the tie open), and name
    the file that holds every row."""
    key = fname.removeprefix("campus_freq_").removesuffix(".csv")
    verdict = df[_VERDICT_COLUMNS.get(key, "ok")]
    fails = verdict.map(F.failed)
    if "pickup_complete" in df:
        fails |= df["pickup_complete"].map(F.failed)
    not_run = _not_run_rows(df, F)
    unjudged = ~fails & ~verdict.map(F.passed) & ~not_run
    order = pd.DataFrame({"passes": 2 - 2 * fails - unjudged, "worst": 0.0}, index=df.index)
    if "worst" in df:
        order["worst"] = -pd.to_numeric(df["worst"], errors="coerce").fillna(0.0).where(fails, 0.0)
    left = len(df) - FREQ_ROWS_SHOWN
    said = [f"{int(fails.sum())} of {len(df)} rows fail"] if fails.any() or left > 0 else []
    two = unjudged & _two_value_rows(df, F)
    if two.any():
        said.append(f"{int(two.sum())} not judged, a limit has two values")
    if (rest := unjudged & ~two).any():
        said.append(f"{int(rest.sum())} not judged")
    if not_run.any():
        said += [f"{n} {why}, not judged" for why, n in df.loc[not_run, "binding"].value_counts().items()]
    if left > 0:
        said.append(f"{FREQ_ROWS_SHOWN} shown, failing rows first, and all of them are in the run's {fname}")
    rows = df.loc[order.sort_values(["passes", "worst"], kind="stable").index[:FREQ_ROWS_SHOWN]]
    return rows, f" ({'; '.join(said)})" if said else ""


def _not_run_rows(df, F):
    """The rows not run because the event does not apply at the hour: its
    solved tie is open, say (``ok`` empty, ``binding`` one of
    ``frequency.NOT_APPLICABLE``)."""
    if "binding" not in df.columns:
        return pd.Series(False, index=df.index)
    return df["binding"].isin(F.NOT_APPLICABLE) & ~df["ok"].map(F.failed) & ~df["ok"].map(F.passed)


def _two_value_rows(df, F):
    """The rows not judged because the limit has two values (``binding`` says which)."""
    if "binding" not in df.columns:
        return pd.Series(False, index=df.index)
    return df["binding"].astype(str).str.startswith(F.NOT_JUDGED)


def _differences(run_dir) -> list:
    """What the island settings and the campus file held differently at the run, as one table; none when
    they agreed."""
    from services import campus_island_sync as sync

    try:
        rows = json.loads((run_dir / sync.DIFFERENCES_FILE).read_text())
    except (OSError, ValueError):
        return []
    cells = [["Island requirements" if x["unit"] == sync.REQUIREMENTS else x["unit"] or "", x["field"] or "all of it" if "field" in x else x["reason"],
              _cell(x.get("settings")), _cell(x.get("campus"))] for x in rows]
    return [_table("differences", "Where the island settings and the campus file differ", sync.WHO_USES_WHICH,
                   ("unit", "field", "island_settings", "campus_file"), cells)]


def _reserves_said(tables, run_dir) -> None:
    """Notes where the hours judged are run without the reserves, or nobody knows (``held_reserves``): in full on the
    critical hours, or the first summary where a run has no such table, and in short on the summaries below."""
    from services.solver.held_reserves import said_in_short, said_of_run

    told = said_of_run(run_dir)
    judged = [t for t in tables if t["id"] in ("static_summary", "freq_summary")]
    if told is None or not judged:
        return
    # The page hides a table without a row.
    first, *below = [t for t in tables if t["id"] == "island_hours" and t["rows"]] + judged
    for table, note in [(first, told), *((t, said_in_short(told, first["title"])) for t in below)]:
        table["note"] = " ".join(filter(None, [note, table.get("note")]))


def _cell(value):
    return " / ".join(str(v) for v in value) if isinstance(value, list) else value


def _finite(value):
    """The payload with each infinite float as ``"inf"``/``"-inf"`` text (an
    unbounded autonomy, say): the route's JSON allows no Infinity."""
    if isinstance(value, float) and math.isinf(value):
        return "inf" if value > 0 else "-inf"
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_finite(v) for v in value]
    return value


def island_report(project) -> dict:
    """``{caveat, tables, missing}`` for a hub project (see the module)."""
    from services import campus_electrical_service as ce
    from services.adequacy.island_config import validate

    state = ce.get_island(project)
    tables, missing = [], []
    try:
        island = validate(state["config"]) if state["config"] is not None else None
    except ce.ContractError:
        island = None
    if island is None:
        # The island-hours results below come from the campus's own island
        # data (I1), so they are shown without the sidecar too.
        damaged = state["config"] is not None or state["config_unreadable"]
        missing.append("island_config.json" + (" (cannot be read)" if damaged else ""))
    else:
        tables += [_requirements(island), _units(island)]
        study = state["study"]
        if study is None:
            missing.append("cost of islanding study")       # I2c, not the I4-I6 checks
        else:
            tables += [_costs(study), _binding(study), _facts(study)]
    run_dir = ce.campus_dir(project) / "run"
    closed = ce.closed_now(run_dir)     # a run with island tables is then from before the switches
    hours = None if closed else _island_hours(run_dir / "campus_selected.csv")
    if hours is None:
        missing.append("campus run with island tables")
    else:
        tables.append(hours)
    if not closed:
        tables += _differences(run_dir)
        tables += _static_tables(run_dir, missing) + _freq_tables(run_dir, missing)
        _reserves_said(tables, run_dir)
    return _finite(json.loads(json.dumps({"caveat": CAVEAT, "tables": tables, "missing": missing},
                                         default=ce._jsonable)))
