"""
The study-chain stage record (DC chain 01, `.scratch/dc-template-study-chain/spec.md` §2.2).

A data-centre study runs as eight stages. Each stage leaves one **stage record**
on the project meta (``metadata.json``, key ``study_chain``; see
``services.project_meta``), the one governed object handed between stages:

- ``stage``, ``status`` and ``ran_at``;
- ``inputs``: the fingerprints of the ledger rows the stage read
  (``inputs.ledger``, by ledger ``item``) and of the upstream stage records
  (``inputs.upstream``, by stage);
- ``artefacts``: typed references (``kind`` + ``id``), never copies;
- ``assumptions``: ledger rows the stage introduced or relied on, each with a
  provenance and a "moves the result" flag;
- ``constraints_out``: what the stage hands to planning or dispatch, a sizing
  loop cut key (``CUT_DIRECTIONS``) or a derate, with source and direction.

"Out of date" is never stored: ``evaluate`` derives it from the fingerprints,
so an edit to a ledger row marks the stage that read it, and every stage
downstream of that one, out of date. Nothing here deletes an artefact: an
out-of-date record keeps its references until the stage runs again.

Fingerprints are ``harness.guards.fingerprint`` (sha256 of canonical JSON), the
same helper the chat harness pins its idempotency keys with.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Iterable, Mapping

from harness.guards import fingerprint

SCHEMA_VERSION = 1

#: The eight stages in run order, each with the stages whose records it reads.
#: The feedback loops (RAM and dynamics back into planning, spec §2.4) run as
#: rounds of this order (issue 32); the graph itself stays acyclic.
STAGES: tuple[str, ...] = (
    "inputs", "load", "time_base", "ram", "planning", "dispatch", "dynamics", "report",
)
UPSTREAM: dict[str, tuple[str, ...]] = {
    "inputs": (),
    "load": ("inputs",),
    "time_base": ("load",),
    "ram": ("inputs",),
    "planning": ("load", "time_base", "ram"),
    "dispatch": ("time_base", "planning"),
    "dynamics": ("load", "dispatch"),
    "report": ("inputs", "load", "time_base", "ram", "planning", "dispatch", "dynamics"),
}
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

NOT_RUN = "not_run"
RUNNING = "running"
DONE = "done"
OUT_OF_DATE = "out_of_date"
FAILED = "failed"
SKIPPED = "skipped"
#: Every status a reader sees.
STATUSES = (NOT_RUN, RUNNING, DONE, OUT_OF_DATE, FAILED, SKIPPED)
#: The statuses a stage writes; out of date and not run are derived.
WRITABLE_STATUSES = (RUNNING, DONE, FAILED, SKIPPED)
#: An upstream stage in one of these satisfies its downstream stages.
_SETTLED = (DONE, SKIPPED)

ARTEFACT_KINDS = ("series", "table", "run", "pack")
PROVENANCES = ("library", "user", "imported", "measured", "assumed")
DERATE = "derate"

#: Template-ledger ``source`` words → the record's provenance. A word not
#: listed is "assumed": a row whose origin is unknown is never shown as sourced.
_LEDGER_PROVENANCE = {
    "user": "user", "entered": "user",
    "observed": "measured", "measured": "measured",
    "imported": "imported",
    "library": "library", "sourced": "library", "pack": "library", "template": "library",
}


class StageRecordError(ValueError):
    """A stage record that does not satisfy the schema."""


def provenance_of(source: Any) -> str:
    """The record provenance of a template-ledger ``source`` word."""
    return _LEDGER_PROVENANCE.get(str(source or "").strip().lower(), "assumed")


def _cut_directions() -> dict[str, str]:
    from services.adequacy.sizing_loop import CUT_DIRECTIONS

    return CUT_DIRECTIONS


def _need(cond: bool, message: str) -> None:
    if not cond:
        raise StageRecordError(message)


def _text(value: Any, what: str) -> str:
    _need(isinstance(value, str) and value.strip() != "", f"{what} must be a non-empty string")
    return value


def _artefact(raw: Any) -> dict:
    _need(isinstance(raw, Mapping), "an artefact must be an object")
    kind = raw.get("kind")
    _need(kind in ARTEFACT_KINDS, f"artefact kind must be one of {ARTEFACT_KINDS}, not {kind!r}")
    out = {"kind": kind, "id": _text(raw.get("id"), "artefact id")}
    if raw.get("label") is not None:
        out["label"] = _text(raw.get("label"), "artefact label")
    return out


def _assumption(raw: Any) -> dict:
    _need(isinstance(raw, Mapping), "an assumption must be an object")
    prov = raw.get("provenance")
    _need(prov in PROVENANCES, f"provenance must be one of {PROVENANCES}, not {prov!r}")
    moves = raw.get("moves_result")
    _need(isinstance(moves, bool), "moves_result must be true or false")
    out = {"item": _text(raw.get("item"), "assumption item"), "provenance": prov,
           "moves_result": moves}
    for key in ("value", "unit", "source"):
        if key in raw:
            out[key] = raw[key]
    return out


def _constraint(raw: Any) -> dict:
    _need(isinstance(raw, Mapping), "a constraint must be an object")
    key = _text(raw.get("key"), "constraint key")
    direction = raw.get("direction")
    cuts = _cut_directions()
    if key == DERATE:
        _need(direction == "derate", "a derate's direction is 'derate'")
        _text(raw.get("target"), "a derate's target")
    else:
        _need(key in cuts, f"constraint key {key!r} is neither a sizing-loop cut key nor {DERATE!r}")
        _need(direction == cuts[key], f"cut {key!r} moves {cuts[key]!r}, not {direction!r}")
    value = raw.get("value")
    _need(isinstance(value, (int, float)) and not isinstance(value, bool),
          "a constraint value must be a number")
    out = {"key": key, "direction": direction, "value": value,
           "source": _text(raw.get("source"), "constraint source")}
    if key == DERATE:
        out["target"] = raw["target"]
    return out


def _fp_map(raw: Any, what: str, allowed: Iterable[str] | None = None) -> dict:
    _need(isinstance(raw, Mapping), f"{what} must be an object")
    allowed = set(allowed) if allowed is not None else None
    for k, v in raw.items():
        _text(k, f"{what} key")
        _need(allowed is None or k in allowed, f"{what} names {k!r}, which is not upstream")
        _text(v, f"{what} fingerprint")
    return dict(sorted(raw.items()))


def validate(raw: Any) -> dict:
    """The record in canonical form; StageRecordError when it breaks the schema."""
    _need(isinstance(raw, Mapping), "a stage record must be an object")
    stage = raw.get("stage")
    _need(stage in STAGES, f"stage must be one of {STAGES}, not {stage!r}")
    status = raw.get("status")
    _need(status in WRITABLE_STATUSES,
          f"a stored status must be one of {WRITABLE_STATUSES}, not {status!r}")
    reason = raw.get("reason")
    if status in (SKIPPED, FAILED):
        _text(reason, f"a {status} stage's reason")
    ran_at = raw.get("ran_at")
    if ran_at is not None:
        _text(ran_at, "ran_at")
    inputs = raw.get("inputs") or {}
    _need(isinstance(inputs, Mapping), "inputs must be an object")
    return {
        "stage": stage,
        "status": status,
        "reason": reason if status in (SKIPPED, FAILED) else None,
        "ran_at": ran_at,
        "inputs": {
            "ledger": _fp_map(inputs.get("ledger") or {}, "inputs.ledger"),
            "upstream": _fp_map(inputs.get("upstream") or {}, "inputs.upstream", UPSTREAM[stage]),
        },
        "artefacts": [_artefact(a) for a in raw.get("artefacts") or []],
        "assumptions": [_assumption(a) for a in raw.get("assumptions") or []],
        "constraints_out": [_constraint(c) for c in raw.get("constraints_out") or []],
    }


def record_fingerprint(record: Mapping) -> str:
    """What a downstream stage pins its upstream with: the whole stored record."""
    return fingerprint(validate(record))


def ledger_index(ledger: Iterable[Any] | None) -> dict[str, dict]:
    """The template ledger by ``item`` (a later duplicate wins, as the flow reads it)."""
    return {str(r["item"]): r for r in ledger or []
            if isinstance(r, Mapping) and r.get("item")}


def ledger_fingerprint(row: Mapping | None) -> str:
    """One ledger row's fingerprint; an absent row has its own."""
    return fingerprint(dict(row) if row is not None else None)


def build_record(
    stage: str,
    *,
    status: str,
    ledger: Iterable[Any] | None,
    records: Mapping[str, Mapping],
    ledger_items: Iterable[str] = (),
    artefacts: Iterable[Mapping] | None = None,
    assumptions: Iterable[Mapping] = (),
    constraints_out: Iterable[Mapping] = (),
    reason: str | None = None,
    now: _dt.datetime | None = None,
) -> dict:
    """A new record for ``stage``, pinned to the current ledger rows it read and
    the current upstream records. ``artefacts=None`` keeps the previous
    record's references (a re-run that has not produced its own yet)."""
    _need(stage in STAGES, f"stage must be one of {STAGES}, not {stage!r}")
    rows = ledger_index(ledger)
    previous = records.get(stage)
    if artefacts is None:
        artefacts = (previous or {}).get("artefacts") or []
    when = (now or _dt.datetime.now(_dt.timezone.utc)).isoformat(timespec="seconds")
    return validate({
        "stage": stage,
        "status": status,
        "reason": reason,
        "ran_at": when,
        "inputs": {
            "ledger": {item: ledger_fingerprint(rows.get(item)) for item in ledger_items},
            "upstream": {up: record_fingerprint(records[up])
                         for up in UPSTREAM[stage] if up in records},
        },
        "artefacts": list(artefacts),
        "assumptions": list(assumptions),
        "constraints_out": list(constraints_out),
    })


def evaluate(records: Mapping[str, Mapping], ledger: Iterable[Any] | None) -> list[dict]:
    """Every stage, in order, with its effective status and why.

    A stage with no record is ``not_run``. A ``done`` (or ``skipped``) record is
    ``out_of_date`` when a ledger row it read now fingerprints differently, an
    upstream record differs from the one it pinned, or an upstream stage is not
    settled (not run, running, failed or itself out of date). The walk runs in
    stage order, so the mark reaches every stage downstream. Artefacts and the
    stored record are returned unchanged."""
    rows = ledger_index(ledger)
    effective: dict[str, str] = {}
    out: list[dict] = []
    for stage in STAGES:
        raw = records.get(stage)
        if raw is None:
            effective[stage] = NOT_RUN
            out.append({"stage": stage, "label": STAGE_LABELS[stage], "status": NOT_RUN,
                        "stale_because": [], "record": None})
            continue
        rec = validate(raw)
        because: list[str] = []
        if rec["status"] in _SETTLED:
            for item, fp in rec["inputs"]["ledger"].items():
                if ledger_fingerprint(rows.get(item)) != fp:
                    because.append(f"ledger:{item}")
            for up in UPSTREAM[stage]:
                if effective[up] not in _SETTLED:
                    because.append(f"upstream:{up}:{effective[up]}")
                elif rec["inputs"]["upstream"].get(up) != record_fingerprint(records[up]):
                    because.append(f"upstream:{up}:changed")
        status = OUT_OF_DATE if because else rec["status"]
        effective[stage] = status
        out.append({"stage": stage, "label": STAGE_LABELS[stage], "status": status,
                    "stale_because": because, "record": rec})
    return out
