"""
The study-chain stage record (DC chain 01, `.scratch/dc-template-study-chain/spec.md` §2.2).

A data-centre study runs as eight stages. Each stage leaves one **stage record**
on the project meta (``metadata.json``, key ``study_chain``; see
``services.project_meta``), the one governed object handed between stages:

- ``stage``, ``status`` (done, or skipped with a reason) and ``ran_at``;
- ``inputs``: the fingerprints of the ledger rows the stage read
  (``inputs.ledger``, by ``ledger_key``), of the network when the stage reads
  it (``inputs.network``), of the upstream stage records (``inputs.upstream``)
  and of the study-basis criteria it judged (``inputs.basis``, by criterion
  id, ``basis.criterion_fingerprint``; DC chain 40). ``inputs.basis`` is
  stored only when the stage judged a criterion, so a record without one
  keeps the fingerprint it had before the basis existed;
- ``artefacts``: typed references (``kind`` + ``id``), never copies;
- ``assumptions``: ledger rows the stage introduced or relied on, each with a
  provenance and a "moves the result" flag;
- ``constraints_out``: what the stage hands to planning or dispatch, a sizing
  loop cut key (``CUT_DIRECTIONS``), a derate or the RAM stage's firm-capacity
  floor (``FIRM_FLOOR``, DC chain 17), with source and direction. A row may
  cite the run that produced it (``run``).

A record is written only when its stage succeeds (STAMP-AT-SUCCESS-1). A stage
that is running or failed leaves an **attempt** beside it, and its last
successful record, artefacts included, stays.

"Out of date" is never stored. ``evaluate`` derives each stage's status and
freshness from exact fingerprint compares: an edit to a ledger row or to the
network marks the stage that read it, and every stage downstream, out of date.
A compare that cannot be made (the network not open, busy or unreadable) reads
``unknown``, never fresh and never stale. Nothing here deletes an artefact.

Fingerprints are ``harness.guards.fingerprint`` (sha256 of canonical JSON).
"""

from __future__ import annotations

import datetime as _dt
import math
from typing import Any, NamedTuple
from collections.abc import Callable, Iterable, Mapping

from harness.guards import fingerprint
from services.adequacy.lole_verdict import finite
from services.study_chain import basis as B

SCHEMA_VERSION = 1

#: The eight stages in run order, each with the stages whose records it reads.
#: The feedback loops (RAM and dynamics back into planning, spec §2.4) run as
#: rounds of this order (issue 32); the graph itself stays acyclic.
STAGES: tuple[str, ...] = (
    "inputs",
    "load",
    "time_base",
    "ram",
    "planning",
    "dispatch",
    "dynamics",
    "report",
)
UPSTREAM: dict[str, tuple[str, ...]] = {
    "inputs": (),
    "load": ("inputs",),
    "time_base": ("load",),
    "ram": ("inputs",),
    "planning": ("load", "time_base", "ram"),
    "dispatch": ("time_base", "planning"),
    "dynamics": ("load", "dispatch"),
    "report": (
        "inputs",
        "load",
        "time_base",
        "ram",
        "planning",
        "dispatch",
        "dynamics",
    ),
}
#: The stages whose result depends on the network model itself: a done record
#: must pin the network's input fingerprint. The inputs stage reads the
#: template ledger only; the report reads its upstream records only.
READS_NETWORK: frozenset[str] = frozenset(
    {"load", "time_base", "ram", "planning", "dispatch", "dynamics"}
)
#: The stages whose result is an optimisation: their record keeps the solve rules the app ran by.
SOLVES: frozenset[str] = frozenset({"planning"})
STAGE_LABELS: dict[str, str] = {
    "inputs": "Inputs and assumptions",
    "load": "Load and load-side BESS",
    "time_base": "Time base",
    "ram": "Reliability (RAM)",
    "planning": "Capacity planning",
    "dispatch": "Resilient dispatch",
    "dynamics": "Dynamics",
    "report": "Report",
}


class StageGroup(NamedTuple):
    """Stages that run as one, in run order, each with the stages whose records it reads. ``pins_inputs``: whether a
    record may pin files (``inputs.files``, name to sha256) and other inputs (``inputs.pins``, name to fingerprint)."""

    stages: tuple[str, ...]
    upstream: Mapping[str, tuple[str, ...]]
    reads_network: frozenset[str]
    labels: Mapping[str, str]
    pins_inputs: bool = False


#: In a record's ``inputs``: the stage read every ledger row there was.
ALL_ROWS = "all_ledger_rows"
#: Before the name of a ledger row that was added since, in a stage's ``stale_because``.
NEW_ROW = "ledger_new:"
#: The eight, and what every function below is about unless it is told otherwise.
STUDY = StageGroup(STAGES, UPSTREAM, READS_NETWORK, STAGE_LABELS)
#: The integrated design (P0). No stage name is in both groups.
DESIGN = StageGroup(
    ("baseline", "upgrade", "compliance"),
    {"baseline": (), "upgrade": ("baseline",), "compliance": ("upgrade",)},
    frozenset({"baseline", "upgrade", "compliance"}),
    {
        "baseline": "Baseline",
        "upgrade": "Least-cost upgrade",
        "compliance": "Grid compliance",
    },
    pins_inputs=True,
)

NOT_RUN = "not_run"
RUNNING = "running"
DONE = "done"
OUT_OF_DATE = "out_of_date"
FAILED = "failed"
SKIPPED = "skipped"
UNREADABLE = "unreadable"
#: The site has nothing for the stage to study. Worked out on every read, never stored as a record.
NOT_APPLICABLE = "not_applicable"
#: Every status a reader sees.
STATUSES = (
    NOT_RUN,
    RUNNING,
    DONE,
    OUT_OF_DATE,
    FAILED,
    SKIPPED,
    UNREADABLE,
    NOT_APPLICABLE,
)
#: A record's own status: written only on success.
RECORD_STATUSES = (DONE, SKIPPED)
#: On a failed attempt whose run went well but could not settle its stage: what the user runs next, in order.
NEXT_RUNS = "next_runs"
#: An attempt's status: a stage under way or one whose last run failed.
ATTEMPT_STATUSES = (RUNNING, FAILED)

FRESH = "fresh"
STALE = "stale"
UNKNOWN = "unknown"

ARTEFACT_KINDS = ("series", "table", "run", "pack")
PROVENANCES = ("library", "user", "imported", "measured", "assumed")
DERATE = "derate"
#: The RAM stage's firm-capacity floor (DC chain 17, ``adequacy/ram_exchange``),
#: stored as its N-k cover: the MW of firm capacity required ON TOP OF each
#: period's peak, so a period's floor is its own peak plus this value. An
#: exchange key of its own, not a sizing-loop cut, so ``CUT_DIRECTIONS`` stays
#: the sizing loop's. It only rises.
FIRM_FLOOR = "firm_cover_mw"
FIRM_FLOOR_DIRECTION = "floor"

#: The further ``inputs`` a group with ``pins_inputs`` may pin, stored only when there are any.
_MORE_INPUTS = ("files", "pins")

#: The parts of a ledger row a stage's result depends on. The wording
#: (``item``, ``label``, ``note``) is left out, so a reworded row stays fresh.
_LEDGER_VALUE_FIELDS = ("value", "unit", "source", "component", "entity", "field")


class StageRecordError(ValueError):
    """A stage record (or attempt) that does not satisfy the schema."""


def ledger_key(row: Mapping) -> str | None:
    """A ledger row's stable key: its own ``key``; else the model field it
    sets (``field:<component>/<entity>/<field>``); else its ``item`` text
    (``item:<item>``), the one key a rewording changes. None for a row with
    none of them."""
    if row.get("key"):
        return f"key:{row['key']}"
    if row.get("field"):
        return "field:" + "/".join(
            str(row.get(k) or "") for k in ("component", "entity", "field")
        )
    if row.get("item"):
        return f"item:{row['item']}"
    return None


#: ``inputs`` key of what the project's own reliability study read beside its network (``study_pins``).
STUDY_PINS = "study"
#: ``stale_because`` codes of it: the sizes it studied, its settings files, and an app update to its calculation.
#: ``study_settings:<which>`` names the setting (``study_record.setting_of``), bare when it has no name.
SIZES_CODE, SETTINGS_CODE, STUDY_CODE = "sizes", "study_settings", "study_rules"
#: ``verdict``: the study's own answer on the goal, which stands beside the record's figures and wins; its ``note`` says
#: how the network the study worked with differs from the project's.
VERDICTS = ("reached", "missed", "not_decided")
#: Two sizes are the same within this share of the larger one, and never less than this many MW.
SAME_SIZE_SHARE = SAME_SIZE_MW = 1e-6


#: ``inputs`` key of the load profile's run (``load_record``), in place of the network, and its ``stale_because`` codes:
#: something the run read has changed, or the project does not hold the run.
LOAD_PINS, LOAD_CODE, LOAD_GONE_CODE = "load_run", "load_run", "load_run_gone"


def waits_on(code: str) -> str | None:
    """The stage before it that a ``stale_because`` code names as open: not one that ran again or does not apply."""
    kind, _, rest = code.partition(":")
    stage, _, status = rest.partition(":")
    return (
        stage
        if kind == "upstream" and status not in ("changed", NOT_APPLICABLE)
        else None
    )


def pins_network(record: Any) -> bool:
    """Whether a stored record is compared with the network's own fingerprint."""
    inputs = record.get("inputs") if isinstance(record, Mapping) else None
    return not (isinstance(inputs, Mapping) and inputs.get(LOAD_PINS) is not None)


def from_own_study(record: Mapping) -> bool:
    """Whether the project's own reliability study wrote this record, and not a "Three futures" copy's run."""
    return STUDY_PINS in record["inputs"]


def same_sizes(a: Mapping[str, float], b: Mapping[str, float]) -> bool:
    """Whether two designs hold the same assets at the same sizes."""
    return a.keys() == b.keys() and all(
        math.isclose(a[k], b[k], rel_tol=SAME_SIZE_SHARE, abs_tol=SAME_SIZE_MW)
        for k in a
    )


def _plain_number(value: Any) -> bool:
    """A number that is neither NaN nor too long for a float."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and abs(value) < 1e300
    )


def _calculation(raw: Any) -> dict:
    """What says which calculation a study was made with (``study_record._engine``)."""
    from services.adequacy import assumed_ranges, engine_revision, study_rules

    message = "the study's calculation cannot be read"
    _need(isinstance(raw, Mapping), message)
    readable = {
        engine_revision.ENGINE_KEY: lambda v: _plain_number(v) and isinstance(v, int),
        study_rules.KEY: lambda v: (
            isinstance(v, list) and all(isinstance(rule, str) for rule in v)
        ),
        assumed_ranges.RECORD_KEY: lambda v: (
            isinstance(v, Mapping)
            and all(
                isinstance(name, str)
                and isinstance(ends, list)
                and all(end is None or _plain_number(end) for end in ends)
                for name, ends in v.items()
            )
        ),
    }
    _need(all(k in readable and readable[k](v) for k, v in raw.items()), message)
    return dict(raw)


def _study_pins(raw: Any) -> dict:
    _need(isinstance(raw, Mapping), f"inputs.{STUDY_PINS} must be an object")
    sizes, files, engine = (raw.get(k) for k in ("sizes", "files", "engine"))
    _need(
        isinstance(sizes, Mapping)
        and all(isinstance(k, str) and _plain_number(v) for k, v in sizes.items()),
        "the study's sizes must map an asset to its size",
    )
    _need(
        isinstance(files, Mapping)
        and all(isinstance(v, str) for kv in files.items() for v in kv),
        "the study's settings files must map a name to a digest",
    )
    return {
        "sizes": dict(sorted(sizes.items())),
        "files": dict(sorted(files.items())),
        "engine": _calculation(engine),
    }


def _verdict(raw: Any) -> dict:
    _need(
        isinstance(raw, Mapping) and raw.get("state") in VERDICTS,
        f"a verdict must be one of {', '.join(VERDICTS)}",
    )
    return {
        "state": raw["state"],
        "line": _text(raw.get("line"), "a verdict's sentence"),
        **(
            {"note": _text(raw.get("note"), "a verdict's note")}
            if raw.get("note") is not None
            else {}
        ),
    }


def same_content(a: Mapping | None, b: Mapping | None) -> bool:
    """Whether two valid records say the same, apart from when they ran."""
    return (
        a is not None
        and b is not None
        and {**a, "ran_at": None} == {**b, "ran_at": None}
    )


def ledger_index(ledger: Iterable[Any] | None) -> dict[str, Mapping]:
    """The template ledger by ``ledger_key`` (a later duplicate wins)."""
    out: dict[str, Mapping] = {}
    for row in ledger or []:
        if isinstance(row, Mapping):
            key = ledger_key(row)
            if key is not None:
                out[key] = row
    return out


#: ``stale_because`` code of a staged network's RAM record written before
#: availability was worked out per investment period.
ALL_PERIODS_CODE = "all_periods"
#: ``stale_because`` code of the RAM record of a network with one period and a
#: connection schedule, written before availability counted the schedule.
SCHEDULE_CODE = "connection_schedule"
#: The mark, on a RAM record or file and on a mix's availability figure, that
#: the schedule was counted.
SCHEDULE_KEY = "connection_schedule"
#: ``stale_because`` code of the RAM record of a network with a connection or feeder
#: limited below its rating, written before availability counted that limit (E4-07).
LIMITS_CODE = "branch_limits"
#: The mark, where ``SCHEDULE_KEY`` stands, that the limits were counted.
LIMITS_KEY = "branch_limits"
#: The one RAM skip that reads no diagram, so it needs no periods.
RAM_NO_TARGET = (
    "No firm floor is held: the study basis and the scenario give no "
    "availability target."
)


def lists_periods(raw: Any) -> bool:
    """Whether ``raw`` (a record's or RAM file's ``by_period``, or a mix
    figure) lists investment periods. On a staged network a stored
    availability that does not was worked out for all of them at once."""
    periods = raw.get("periods") if isinstance(raw, Mapping) else None
    return isinstance(periods, list) and bool(periods)


def ledger_fingerprint(row: Mapping | None) -> str:
    """One ledger row's fingerprint over its value fields; an absent row has its own."""
    if row is None:
        return fingerprint(None)
    return fingerprint({k: row.get(k) for k in _LEDGER_VALUE_FIELDS})


def _cut_directions() -> dict[str, str]:
    from services.adequacy.sizing_loop import CUT_DIRECTIONS

    return CUT_DIRECTIONS


def _need(cond: bool, message: str) -> None:
    if not cond:
        raise StageRecordError(message)


#: Far above any text a study writes; a record of an imported project can hold anything.
MAX_TEXT = 20_000


def _shown(value: Any) -> Any:
    """``value``, refused when a text or a key in it is too long, or holds half of a surrogate pair, which no answer
    can carry."""
    held = [value]
    while held:
        x = held.pop()
        if isinstance(x, str):
            _need(len(x) <= MAX_TEXT, f"a text is longer than {MAX_TEXT:,} characters")
            try:
                x.encode()
            except UnicodeEncodeError:
                raise StageRecordError("a text holds an invalid character") from None
        elif isinstance(x, Mapping):
            held += [*x.keys(), *x.values()]
        elif isinstance(x, (list, tuple)):
            held += x
    return value


#: What stands for the reason of a stage that failed without one.
NO_REASON = "The stage failed and gave no reason."


def carried(text: str) -> str:
    """``text`` as an answer can carry it: what ``_shown`` refuses is cut off, or stands as a question mark."""
    if len(text) > MAX_TEXT:
        text = text[: MAX_TEXT - 1] + "…"
    return text.encode(errors="replace").decode()


def _text(value: Any, what: str) -> str:
    _need(
        isinstance(value, str) and value.strip() != "",
        f"{what} must be a non-empty string",
    )
    return value


def _when(value: Any, what: str) -> str:
    _text(value, what)
    try:
        _dt.datetime.fromisoformat(value)
    except ValueError:
        raise StageRecordError(
            f"{what} must be an ISO 8601 time, not {value}"
        ) from None
    return value


def _artefact(raw: Any) -> dict:
    _need(isinstance(raw, Mapping), "an artefact must be an object")
    kind = raw.get("kind")
    _need(
        kind in ARTEFACT_KINDS,
        f"artefact kind must be one of {', '.join(ARTEFACT_KINDS)}, not {kind}",
    )
    out = {"kind": kind, "id": _text(raw.get("id"), "artefact id")}
    if raw.get("label") is not None:
        out["label"] = _text(raw.get("label"), "artefact label")
    if raw.get("sha256") is not None:
        out["sha256"] = _text(raw.get("sha256"), "artefact digest")
    return out


def _assumption(raw: Any) -> dict:
    _need(isinstance(raw, Mapping), "an assumption must be an object")
    prov = raw.get("provenance")
    _need(
        prov in PROVENANCES,
        f"provenance must be one of {', '.join(PROVENANCES)}, not {prov}",
    )
    moves = raw.get("moves_result")
    _need(isinstance(moves, bool), "moves_result must be true or false")
    out = {
        "item": _text(raw.get("item"), "assumption item"),
        "provenance": prov,
        "moves_result": moves,
    }
    for key in ("value", "unit", "source"):
        if key in raw:
            out[key] = raw[key]
    return out


def _floor_periods(raw: Any) -> list[dict]:
    what = f"{FIRM_FLOOR}.by_period"
    _need(isinstance(raw, (list, tuple)) and raw, f"{what} must be a list")
    out = []
    for row in raw:
        _need(isinstance(row, Mapping), f"{what} holds objects, not {row}")
        period, value, k = (row.get(x) for x in ("period", "value", "k"))
        _need(
            isinstance(period, (int, str)) and not isinstance(period, bool),
            f"{what} needs each row's period, got {period}",
        )
        _need(
            finite(value) is not None and value >= 0,
            f"{what} needs a cover in MW >= 0 for {period}, got {str(value)[:40]}",
        )
        _need(
            k is None or (isinstance(k, int) and not isinstance(k, bool) and k >= 0),
            f"{what} needs a whole number of units >= 0 for {period}, got {k}",
        )
        out.append({"period": period, "value": value, "k": k})
    names = [str(r["period"]) for r in out]
    _need(len(set(names)) == len(names), f"{what} holds a period twice")
    return out


def _constraint(raw: Any) -> dict:
    _need(isinstance(raw, Mapping), "a constraint must be an object")
    key = _text(raw.get("key"), "constraint key")
    direction = raw.get("direction")
    cuts = _cut_directions()
    if key == DERATE:
        _need(direction == "derate", "a derate's direction is 'derate'")
        _text(raw.get("target"), "a derate's target")
    elif key == FIRM_FLOOR:
        _need(
            direction == FIRM_FLOOR_DIRECTION,
            f"a firm floor's direction is '{FIRM_FLOOR_DIRECTION}', not {direction}",
        )
    else:
        _need(
            key in cuts,
            f"constraint key {key} is neither a sizing-loop cut key nor {DERATE}",
        )
        _need(
            direction == cuts[key],
            f"cut {key} moves {cuts[key]}, not {direction}",
        )
    value = raw.get("value")
    _need(
        isinstance(value, (int, float)) and not isinstance(value, bool),
        "a constraint value must be a number",
    )
    out = {
        "key": key,
        "direction": direction,
        "value": value,
        "source": _text(raw.get("source"), "constraint source"),
    }
    if key == DERATE:
        out["target"] = raw["target"]
    # The N-k count behind a firm floor's cover (DC 20 follow-up c): the
    # sizing loop reads it as its firm-power k. Stored only when given, so
    # older rows keep their bytes.
    if key == FIRM_FLOOR and "k" in raw:
        k = raw["k"]
        _need(
            isinstance(k, int) and not isinstance(k, bool) and k >= 0,
            f"{FIRM_FLOOR}.k must be a whole number of units >= 0, got {k}",
        )
        out["k"] = k
    # Each period's own cover and k, on a plan built in stages (E4-57).
    if key == FIRM_FLOOR and raw.get("by_period") is not None:
        out["by_period"] = _floor_periods(raw["by_period"])
    # The run a row came from (DC chain 17: every exchanged number cites its
    # RAM run). Stored only when given, so older rows keep their bytes.
    if raw.get("run") is not None:
        out["run"] = _text(raw.get("run"), "a constraint's run")
    return out


def _fp_map(
    raw: Any,
    what: str,
    allowed: Iterable[str] | None = None,
    why: str = "which is not upstream",
) -> dict:
    _need(isinstance(raw, Mapping), f"{what} must be an object")
    for k, v in raw.items():
        _text(k, f"{what} key")
        _need(
            allowed is None or k in allowed,
            f"{what} names {k}, {why}",
        )
        _text(v, f"{what} fingerprint")
    return dict(sorted(raw.items()))


def _in_group(stage: Any, group: StageGroup) -> None:
    _need(
        stage in group.stages,
        f"stage must be one of {', '.join(group.stages)}, not {stage}",
    )


def _or_empty(value: Any) -> Any:
    return {} if value is None else value


def _list(value: Any, what: str) -> list:
    if value is None:
        return []
    _need(isinstance(value, (list, tuple)), f"{what} must be a list")
    return list(value)


def _by_period(raw: Any) -> dict:
    """A staged network's availability per investment period, as the RAM stage
    worked it out (``ram_exchange.by_period``)."""
    _need(isinstance(raw, Mapping), "by_period must be an object")
    periods = _list(raw.get("periods"), "by_period.periods")
    _need(bool(periods), "by_period must list the periods")
    for row in periods:
        _need(
            isinstance(row, Mapping)
            and isinstance(row.get("period"), int)
            and "availability" in row,
            "each period needs its year and its availability",
        )
    return {**raw, "periods": [dict(row) for row in periods]}


def validate(raw: Any, group: StageGroup = STUDY) -> dict:
    """The record in canonical form; StageRecordError when it breaks the schema."""
    _need(isinstance(raw, Mapping), "a stage record must be an object")
    stage = raw.get("stage")
    _in_group(stage, group)
    status = raw.get("status")
    _need(
        status in RECORD_STATUSES,
        f"a record's status must be one of {', '.join(RECORD_STATUSES)}, not {status}",
    )
    reason = raw.get("reason")
    if status == SKIPPED:
        _text(reason, "a skipped stage's reason")
    _when(raw.get("ran_at"), "ran_at")
    inputs = raw.get("inputs")
    _need(isinstance(inputs, Mapping), "inputs must be an object")
    network = inputs.get("network")
    if stage in group.reads_network and status == DONE and pins_network(raw):
        _text(network, f"the {stage} stage's network fingerprint")
    elif network is not None:
        _text(network, "the network fingerprint")
    judged = _fp_map(
        _or_empty(inputs.get("basis")),
        "inputs.basis",
        B.CRITERIA,
        "which is not a study-basis criterion",
    )
    rules = _or_empty(inputs.get("solve_rules"))
    _need(
        isinstance(rules, Mapping)
        and all(isinstance(k, str) and isinstance(v, int) for k, v in rules.items()),
        "inputs.solve_rules must map a rule to its version",
    )
    rules = dict(rules)
    more = {}
    if group.pins_inputs:
        for name in _MORE_INPUTS:
            pinned = _fp_map(_or_empty(inputs.get(name)), f"inputs.{name}")
            if pinned:
                more[name] = pinned
    if inputs.get(STUDY_PINS) is not None:
        _need(stage == "ram", f"the {stage} stage pins no reliability study")
        more[STUDY_PINS] = _study_pins(inputs[STUDY_PINS])
    if (run := inputs.get(LOAD_PINS)) is not None:
        _need(stage == "load", f"the {stage} stage pins no load profile")
        _need(isinstance(run, Mapping), f"inputs.{LOAD_PINS} must be an object")
        more[LOAD_PINS] = {"digest": _text(run.get("digest"), "the run's digest")}
    if inputs.get(ALL_ROWS) is not None:
        _need(inputs[ALL_ROWS] is True, f"inputs.{ALL_ROWS} must be true or left out")
        more[ALL_ROWS] = True
    out = {
        "stage": stage,
        "status": status,
        "reason": reason if status == SKIPPED else None,
        "ran_at": raw["ran_at"],
        "inputs": {
            "ledger": _fp_map(_or_empty(inputs.get("ledger")), "inputs.ledger"),
            "network": network,
            "upstream": _fp_map(
                _or_empty(inputs.get("upstream")),
                "inputs.upstream",
                _upstream(stage, group, MAY_NOT_APPLY),
            ),
            **({"basis": judged} if judged else {}),
            **({"solve_rules": rules} if rules else {}),
            **more,
        },
        "artefacts": [_artefact(a) for a in _list(raw.get("artefacts"), "artefacts")],
        "assumptions": [
            _assumption(a) for a in _list(raw.get("assumptions"), "assumptions")
        ],
        "constraints_out": [
            _constraint(c) for c in _list(raw.get("constraints_out"), "constraints_out")
        ],
        # Stored only when given, so older records keep their fingerprint.
        **(
            {"by_period": _by_period(raw["by_period"])}
            if raw.get("by_period") is not None
            else {}
        ),
        **{k: True for k in (SCHEDULE_KEY, LIMITS_KEY) if raw.get(k) is True},
        **(
            {"verdict": _verdict(raw["verdict"])}
            if raw.get("verdict") is not None
            else {}
        ),
    }
    if group.pins_inputs:
        # NaN and infinity are read from a file as numbers and have no fingerprint.
        try:
            fingerprint(out)
        except ValueError:
            raise StageRecordError("the record holds a number that is not finite")
    return _shown(out)


def validate_attempt(raw: Any) -> dict:
    """A running or failed attempt; a failed one names its reason. Whether an answer can carry the reason is not checked
    here: who sends it out must see to that (``evaluate`` checks it, ``job._clean`` of the design cleans it)."""
    _need(isinstance(raw, Mapping), "an attempt must be an object")
    status = raw.get("status")
    _need(
        status in ATTEMPT_STATUSES,
        f"an attempt's status must be one of {', '.join(ATTEMPT_STATUSES)}, not {status}",
    )
    reason, runs = raw.get("reason"), raw.get(NEXT_RUNS)
    if status == FAILED:
        _text(reason, "a failed stage's reason")
    if runs is not None:
        _need(
            status == FAILED and isinstance(runs, list) and bool(runs),
            "an attempt's next runs must be a list of names on a failed one",
        )
        for run in runs:
            _text(run, "a next run")
    return {
        "status": status,
        "reason": reason if status == FAILED else None,
        "at": _when(raw.get("at"), "an attempt's time"),
        **({NEXT_RUNS: list(runs)} if runs is not None else {}),
    }


def record_fingerprint(record: Mapping, group: StageGroup = STUDY) -> str:
    """What a downstream stage pins its upstream with: the whole stored record."""
    return fingerprint(validate(record, group))


def _now(now: _dt.datetime | None) -> str:
    return (now or _dt.datetime.now(_dt.UTC)).isoformat(timespec="seconds")


def build_record(
    stage: str,
    *,
    status: str,
    ledger: Iterable[Any] | None,
    records: Mapping[str, Mapping],
    ledger_keys: Iterable[str] = (),
    network_fingerprint: str | None = None,
    artefacts: Iterable[Mapping] = (),
    assumptions: Iterable[Mapping] = (),
    constraints_out: Iterable[Mapping] = (),
    reason: str | None = None,
    now: _dt.datetime | None = None,
    basis: Mapping | None = None,
    criteria: Iterable[str] = (),
    by_period: Mapping | None = None,
    schedule_counted: bool = False,
    limits_counted: bool = False,
    solve_rules: Mapping[str, int] | None = None,
    group: StageGroup = STUDY,
    files: Mapping[str, str] | None = None,
    pins: Mapping[str, str] | None = None,
    all_rows: bool = False,
    study: Mapping | None = None,
    verdict: Mapping | None = None,
    load: Mapping | None = None,
    absent: Iterable[str] = (),
) -> dict:
    """A record for ``stage`` that has just succeeded, pinned to the ledger rows
    it read (by ``ledger_key``), the network it ran on, the current upstream
    records (each valid one in ``records``) and the study-basis ``criteria``
    it judged, as they are in ``basis``. ``solve_rules`` are the rules that
    reached a stage that solves; a record that none reached has no such key. A
    step of the integrated design also pins the ``files`` it read and its other
    inputs (``pins``). ``all_rows``: the stage read the whole ``ledger``, so every
    row is pinned and a row added later marks it out of date too. ``study``
    (``STUDY_PINS``) and ``verdict`` come from the project's own reliability study,
    ``load`` (``LOAD_PINS``) from its load profile. An upstream stage in ``absent`` does not apply to the site and is pinned as that, whatever is stored of it."""
    _in_group(stage, group)
    absent = set(absent)
    _need(
        group.pins_inputs or not (files or pins),
        "only a step of the integrated design pins files and other inputs",
    )
    criteria, judged = list(criteria), {}
    if criteria:
        _need(basis is not None, "a stage that judged criteria needs the study basis")
        _need(all(c in B.CRITERIA for c in criteria), "an unknown criterion id")
        judged = B.validate(basis)["criteria"]
    rows = ledger_index(ledger)
    if all_rows:
        ledger_keys = list(rows)
    return validate(
        {
            "stage": stage,
            "status": status,
            "reason": reason,
            "ran_at": _now(now),
            "inputs": {
                "ledger": {
                    key: ledger_fingerprint(rows.get(key)) for key in ledger_keys
                },
                "network": network_fingerprint,
                "upstream": {
                    up: NOT_APPLICABLE
                    if up in absent
                    else record_fingerprint(records[up], group)
                    for up in _upstream(stage, group, absent)
                    if up in absent or up in records
                },
                "basis": {c: B.criterion_fingerprint(judged[c]) for c in criteria},
                "solve_rules": solve_rules,
                "files": files,
                "pins": pins,
                **({ALL_ROWS: True} if all_rows else {}),
                STUDY_PINS: study,
                LOAD_PINS: load,
            },
            "artefacts": list(artefacts),
            "assumptions": list(assumptions),
            "constraints_out": list(constraints_out),
            "by_period": by_period,
            SCHEDULE_KEY: schedule_counted,
            LIMITS_KEY: limits_counted,
            "verdict": verdict,
        },
        group,
    )


def build_attempt(
    status: str,
    *,
    reason: str | None = None,
    next_runs: list[str] | None = None,
    now: _dt.datetime | None = None,
) -> dict:
    """``next_runs``: the stage's run itself went well, and these are what it still needs. A failed stage reads failed
    whatever its reason holds (``carried``)."""
    if status == FAILED:
        said = isinstance(reason, str) and reason.strip()
        reason = carried(reason) if said else NO_REASON
    return _shown(
        validate_attempt(
            {"status": status, "reason": reason, "at": _now(now), NEXT_RUNS: next_runs}
        )
    )


#: The stages that a site can lack, and what ``evaluate`` is told of one (``applies``) where it is not known to apply:
#: the site lacks it, the app can't tell, or the network cannot be read now.
MAY_NOT_APPLY = ("load",)
ABSENT, UNDECIDED, UNREAD = "absent", "undecided", "unread"


def settled(status: str) -> bool:
    """Whether a stage with this ``status`` holds up no stage after it."""
    return status in RECORD_STATUSES or status == NOT_APPLICABLE


def _row(
    stage,
    status,
    freshness,
    because,
    record,
    attempt,
    problem=None,
    labels=STAGE_LABELS,
) -> dict:
    judged = (record or {}).get("inputs", {}).get("basis") or {}
    return {
        "stage": stage,
        "label": labels[stage],
        "status": status,
        "freshness": freshness,
        "stale_because": because,
        "record": record,
        "attempt": attempt,
        "problem": problem,
        "criteria_judged": sorted(judged),
    }


def unread(row: Mapping[str, Any]) -> bool:
    """Whether a stage is open only because the app can't check now that the site needs it."""
    return row["status"] == NOT_RUN and row.get("applies") == UNREAD


def _upstream(stage: str, group: StageGroup, absent: Iterable[str]) -> list[str]:
    """What ``stage`` follows: its upstream stages, and past one that the site does not need, those of that one."""
    ups = list(group.upstream[stage])
    for up in ups:
        if up in absent:
            ups += [u for u in group.upstream[up] if u not in ups]
    return ups


def evaluate(
    records: Mapping[str, Any],
    ledger: Iterable[Any] | None,
    *,
    network_fingerprint: str | None = None,
    network_match: Callable[[str], str | None] | None = None,
    attempts: Mapping[str, Any] | None = None,
    store_problem: str | None = None,
    basis: Mapping | None = None,
    staged: bool = False,
    scheduled: bool = False,
    limited: bool = False,
    solve_rules: Mapping[str, int] | None = None,
    floor_rules: Callable[[], Mapping[str, int]] = dict,
    group: StageGroup = STUDY,
    files: Mapping[str, str | None] | None = None,
    pins: Mapping[str, str | None] | None = None,
    study: Callable[[Mapping], tuple[list[str], bool]] | None = None,
    load: Callable[[Mapping], tuple[list[str], bool]] | None = None,
    lost: Mapping[str, str] | None = None,
    applies: Mapping[str, str] | None = None,
) -> list[dict]:
    """Every stage, in order, with its effective status and freshness.

    ``records`` and ``attempts`` are as stored (each entry is validated here);
    ``ledger`` is the template ledger, None when it cannot be read;
    ``network_fingerprint`` is the network's current input fingerprint, None
    when it cannot be compared. ``basis`` is the current study basis
    (validated), None when it cannot be read. ``store_problem`` names why the store itself
    cannot be read: every stage is then ``unreadable`` with that problem.
    ``files`` and ``pins`` are the current values of what a design step pins,
    None for one that cannot be read now; a changed one is ``file:<name>`` or
    ``pin:<name>``, and one that is None or not given reads ``unknown``.

    ``study(pinned)`` compares what the project's own reliability study read (``STUDY_PINS``): the codes of what
    changed, and whether something could not be compared. ``load(pinned)`` does the same for ``LOAD_PINS``. ``lost`` names, by stage, why the table that a record
    cites cannot stand behind it: the stage is then ``unreadable``.

    ``applies`` holds ``ABSENT``, ``UNDECIDED`` or ``UNREAD`` for a stage that is not known to apply; its row says so.
    An absent one is ``not_applicable`` whatever is stored of it. A stage recorded while it was absent pins that in
    place of a record, and follows what comes before it instead (``_upstream``); while that is unread, it reads
    ``unknown``. A record that does not pin it so was made before the app could tell, and reads as it did then.

    - No record and no attempt: ``not_run``. A record or attempt that does not
      validate: ``unreadable``, with the problem named.
    - An attempt (running or failed) is the status; the last record stays.
    - A record is ``out_of_date`` (freshness ``stale``) when a ledger row it
      read fingerprints differently or is gone, a row was added since it read
      them all (``ALL_ROWS``), a study-basis criterion it
      judged fingerprints differently (``basis:<id>``), the network it pinned differs
      from the current one, a stage that solves (``SOLVES``) ran before a rule
      that reaches the network today (``solve_rules``; ``floor_rules``, called for them, too when
      the RAM stage handed on a firm floor), an upstream record differs from the one it pinned,
      or an upstream stage is not settled (not run, running, failed, out of
      date or unreadable). A skipped upstream is settled.
    - ``staged`` (the network has investment periods): a RAM record without
      ``by_period``, done or skipped, is out of date too
      (``ALL_PERIODS_CODE``). It was written when one diagram counted every
      period's assets, and its network fingerprint still matches. Only
      ``RAM_NO_TARGET`` reads no diagram.
    - ``scheduled`` (one period and a connection schedule): the same for a RAM
      record without ``SCHEDULE_KEY`` (``SCHEDULE_CODE``), written when the
      diagram left the schedule out.
    - ``limited`` (a connection or feeder below its rating in some hour): the same
      for a RAM record without ``LIMITS_KEY`` (``LIMITS_CODE``).
    - Otherwise its own status, ``done`` or ``skipped``, with freshness
      ``fresh`` only when every compare was made: a pinned network with no
      current fingerprint, a pinned ledger row with no readable ledger, a
      pinned criterion with no readable basis, or an
      upstream whose freshness is unknown, reads ``unknown``.

    The walk runs in stage order, so a mark reaches every stage downstream.
    Records and artefacts are returned as stored, never dropped."""
    if store_problem is not None:
        return [
            _row(s, UNREADABLE, None, [], None, None, store_problem, group.labels)
            for s in group.stages
        ]
    rows = ledger_index(ledger) if ledger is not None else None
    criteria = B.validate(basis)["criteria"] if basis is not None else None
    attempts = attempts if isinstance(attempts, Mapping) else {}
    status_of: dict[str, str] = {}
    fresh_of: dict[str, str | None] = {}
    has_floor = False
    out: list[dict] = []
    applies = applies or {}
    for stage in group.stages:
        raw, raw_attempt = records.get(stage), attempts.get(stage)
        rec, attempt, problem = None, None, None
        # The problem is fixed wording, never the exception's text: the route
        # returns it, and a schema message echoes stored values.
        try:
            rec = validate(raw, group) if raw is not None else None
        except StageRecordError:
            problem = "the stored record does not fit the stage-record schema"
        if rec is not None and rec["stage"] != stage:
            rec, problem = None, "the stored record is filed under another stage"
        problem = problem or (lost or {}).get(stage)
        try:
            if raw_attempt is not None:
                attempt = _shown(validate_attempt(raw_attempt))
        except StageRecordError:
            problem = problem or "the stored attempt does not fit the attempt schema"
        if problem is not None:
            status_of[stage], fresh_of[stage] = UNREADABLE, None
            out.append(
                _row(stage, UNREADABLE, None, [], None, None, problem, group.labels)
            )
            continue
        if attempt is not None:
            status_of[stage], fresh_of[stage] = attempt["status"], None
            out.append(
                _row(
                    stage,
                    attempt["status"],
                    None,
                    [],
                    rec,
                    attempt,
                    labels=group.labels,
                )
            )
            continue
        if rec is None:
            status_of[stage], fresh_of[stage] = NOT_RUN, None
            out.append(_row(stage, NOT_RUN, None, [], None, None, labels=group.labels))
            continue
        if stage == "ram":
            has_floor = any(c["key"] == FIRM_FLOOR for c in rec["constraints_out"])
        because: list[str] = []
        unknown = False
        for key, fp in rec["inputs"]["ledger"].items():
            if rows is None:
                unknown = True
            elif ledger_fingerprint(rows.get(key)) != fp:
                because.append(f"ledger:{key}")
        if rec["inputs"].get(ALL_ROWS):
            if rows is None:
                unknown = True
            because += [
                f"{NEW_ROW}{row.get('item') or k}"
                for k, row in (rows or {}).items()
                if k not in rec["inputs"]["ledger"]
            ]
        for cid, fp in rec["inputs"].get("basis", {}).items():
            if criteria is None:
                unknown = True
            elif B.criterion_fingerprint(criteria.get(cid)) != fp:
                because.append(f"basis:{cid}")
        for what, current in (("files", files), ("pins", pins)):
            for name, fp in rec["inputs"].get(what, {}).items():
                now = (current or {}).get(name)
                if now is None:
                    unknown = True
                elif now != fp:
                    because.append(f"{what[:-1]}:{name}")
        pinned = rec["inputs"]["network"]
        if pinned is not None:
            if network_fingerprint is None:
                unknown = True
            elif (
                network_match(pinned) if network_match else network_fingerprint
            ) != pinned:
                because.append("network")
        if staged and stage == "ram" and rec["reason"] != RAM_NO_TARGET:
            if not lists_periods(rec.get("by_period")):
                because.append(ALL_PERIODS_CODE)
        if scheduled and stage == "ram" and rec["reason"] != RAM_NO_TARGET:
            if not rec.get(SCHEDULE_KEY):
                because.append(SCHEDULE_CODE)
        if limited and stage == "ram" and rec["reason"] != RAM_NO_TARGET:
            if not rec.get(LIMITS_KEY):
                because.append(LIMITS_CODE)
        studied = rec["inputs"].get(STUDY_PINS)
        for held, compare in ((studied, study), (rec["inputs"].get(LOAD_PINS), load)):
            if held is None:
                continue
            moved, unread = compare(held) if compare else ([], True)
            because += moved
            unknown = unknown or unread
        if (stage in SOLVES or studied is not None) and rec["status"] == DONE:
            held = rec["inputs"].get("solve_rules", {})
            reached = {
                **(solve_rules or {}),
                **(floor_rules() if has_floor and stage in SOLVES else {}),
            }
            if stage != "planning":  # the only stage that keeps a cost (`COST_RULES`)
                # Imported here: at import time it would load the solve stack.
                from services.solver.solve_rules import COST_RULES

                reached = {k: v for k, v in reached.items() if k not in COST_RULES}
            if any(held.get(k) != v for k, v in reached.items()):
                because.append("solve_rules")
        # A floor from one diagram for every period, made before each had its own (E4-57).
        if (
            staged
            and stage == "ram"
            and "solve_rules" not in because
            and any(
                c["key"] == FIRM_FLOOR and "by_period" not in c
                for c in rec["constraints_out"]
            )
        ):
            because.append("solve_rules")
        held = rec["inputs"]["upstream"]
        past = [
            up
            for up, pinned in held.items()
            if pinned == NOT_APPLICABLE and applies.get(up) in (ABSENT, UNREAD)
        ]
        unknown = unknown or any(applies[up] == UNREAD for up in past)
        for up in _upstream(stage, group, past):
            if up in past:
                continue
            if status_of[up] not in RECORD_STATUSES:
                because.append(f"upstream:{up}:{status_of[up]}")
            elif held.get(up) != record_fingerprint(records[up], group):
                because.append(f"upstream:{up}:changed")
            elif fresh_of[up] == UNKNOWN:
                unknown = True
        if because:
            status, freshness = OUT_OF_DATE, STALE
        else:
            status, freshness = rec["status"], UNKNOWN if unknown else FRESH
        status_of[stage], fresh_of[stage] = status, freshness
        out.append(
            _row(stage, status, freshness, because, rec, None, labels=group.labels)
        )
    for i, row in enumerate(out):
        if row["stage"] in applies:
            if applies[row["stage"]] == ABSENT:
                out[i] = row = _row(
                    row["stage"], NOT_APPLICABLE, None, [], None, None, labels=group.labels
                )  # fmt: skip
            row["applies"] = applies[row["stage"]]
    return out
