# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC chain 46c: the power-quality check record.

A recorded ``pq_check.check`` is a **check record**, not a stage record (GK A
(56), 46c Q1). It sits beside the stage records in the study chain's meta
value, under ``checks.pq_check``, so a save carries it with them
(``routers.projects._carried_study_chain``). It is never in ``record.STAGES``
or ``UPSTREAM``, and no stage pins it, so recording or re-recording the check
moves no stage's freshness.

The record holds the verdict, the check's ``fingerprint`` (``inputs.check``),
the criterion fingerprints it judged, and its data gaps as assumptions with
provenance ``assumed`` (``data_gaps`` lists them under the load stage).

``state`` compares it with the live check, with four values:

- ``none``: no record, or a meta store that cannot be read;
- ``stale``: a record of the wrong shape, or one whose pinned fingerprint
  differs from the live one;
- ``unknown``: a record with no live fingerprint to compare it with (never
  read as current);
- ``current``: the pinned and live fingerprints are equal.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from services.study_chain import record as R

CHECKS_KEY = "checks"
CHECK = "pq_check"
NONE, CURRENT, STALE, UNKNOWN = "none", "current", "stale", "unknown"
#: The problem ``read`` returns for a stored record of the wrong shape.
SHAPE_PROBLEM = "the stored power-quality check record does not fit its schema"
VERDICTS = frozenset({"pass", "fail", "incomplete"})


class CheckRecordError(ValueError):
    """A check record does not fit its schema."""


class InputsMoved(RuntimeError):
    """The check's inputs moved between the check and its record write."""


def _need(cond: bool, message: str) -> None:
    if not cond:
        raise CheckRecordError(message)


def _text(v: Any, what: str) -> str:
    _need(isinstance(v, str) and v.strip() != "", f"{what} must be a non-empty string")
    return v


def build_record(out: Mapping, *, now=None) -> dict:
    """The record of one ``pq_check.check`` answer ``out`` (with
    ``criteria_judged``), each data gap an assumption that moves the result."""
    return validate(
        {
            "verdict": out["verdict"],
            "recorded_at": R._now(now),
            "inputs": {"check": out["fingerprint"]},
            "criteria_judged": dict(out["criteria_judged"]),
            "assumptions": [
                {
                    "key": g["key"],
                    "item": g["label"],
                    "provenance": "assumed",
                    "moves_result": True,
                    "source": g["why"],
                    **({"fix": _fix(g["fix"])} if g.get("fix") else {}),
                }
                for g in out["data_gaps"]
            ],
        }
    )


def _fix(target: Mapping) -> dict:
    """A gap's field target in the data-gap rows' ``fix`` shape (``card``,
    ``section``, ``component``, ``entity``, ``field``)."""
    return {
        "card": CHECK,
        **{k: target[k] for k in ("section", "component", "entity", "field")},
    }


def validate(raw: Any) -> dict:
    """``raw`` as a check record, or ``CheckRecordError``."""
    _need(isinstance(raw, Mapping), "a check record must be an object")
    _need(raw.get("verdict") in VERDICTS, "verdict must be pass, fail or incomplete")
    inputs = raw.get("inputs")
    _need(isinstance(inputs, Mapping), "inputs must be an object")
    fp = _text(inputs.get("check"), "inputs.check")
    criteria = raw.get("criteria_judged")
    _need(isinstance(criteria, Mapping), "criteria_judged must be an object")
    for cid, cfp in criteria.items():
        _text(cid, "a criterion id")
        _text(cfp, f"the fingerprint of {cid}")
    rows = raw.get("assumptions")
    _need(isinstance(rows, list), "assumptions must be a list")
    assumptions = []
    for a in rows:
        _need(isinstance(a, Mapping), "an assumption must be an object")
        _need(a.get("provenance") in R.PROVENANCES, "an assumption needs a provenance")
        _need(
            isinstance(a.get("moves_result"), bool),
            "moves_result must be true or false",
        )
        row = {
            "key": _text(a.get("key"), "assumption key"),
            "item": _text(a.get("item"), "assumption item"),
            "provenance": a["provenance"],
            "moves_result": a["moves_result"],
            "source": a.get("source"),
        }
        if a.get("fix") is not None:
            fix = a["fix"]
            _need(
                isinstance(fix, Mapping)
                and all(isinstance(v, str) for v in fix.values()),
                "an assumption's fix must be an object of strings",
            )
            row["fix"] = dict(fix)
        assumptions.append(row)
    return {
        "verdict": raw["verdict"],
        "recorded_at": _text(raw.get("recorded_at"), "recorded_at"),
        "inputs": {"check": fp},
        "criteria_judged": dict(criteria),
        "assumptions": assumptions,
    }


def read(project_dir) -> tuple[dict | None, str | None]:
    """(record, problem): the stored record, ``(None, None)`` without one, and
    ``(None, problem)`` when the store or the record cannot be read.
    ``SHAPE_PROBLEM`` marks a record that is there but of the wrong shape."""
    from services import project_meta, study_chain

    stored, problem = project_meta.read_key_checked(project_dir, study_chain.META_KEY)
    if problem:
        return None, problem
    _, _, problem = study_chain._parse(stored)
    if problem:
        return None, problem
    checks = (stored or {}).get(CHECKS_KEY)
    if checks is None:
        return None, None
    if not isinstance(checks, Mapping):
        return None, SHAPE_PROBLEM
    raw = checks.get(CHECK)
    if raw is None:
        return None, None
    try:
        return validate(raw), None
    except CheckRecordError:
        return None, SHAPE_PROBLEM


def state(got: tuple[dict | None, str | None], live: str | None) -> str:
    """The record's state against the live fingerprint ``live`` (None when it
    cannot be computed). ``got`` is ``read``'s answer."""
    record, problem = got
    if problem == SHAPE_PROBLEM:
        return STALE
    if record is None:
        return NONE
    if live is None:
        return UNKNOWN
    return CURRENT if record["inputs"]["check"] == live else STALE


def write(
    project_dir, record: Mapping, *, guard: Callable[[Any], None] | None = None
) -> dict:
    """Store ``record`` (validated) as the check record, under the metadata
    lock; everything else in the study chain's value is kept as stored.
    ``guard(stored)`` runs under the lock first and refuses by raising (the
    caller's check that its inputs held still). A store that cannot be read is
    never overwritten (``StudyChainStoreError``)."""
    from services import project_meta, study_chain

    record = validate(record)

    def change(stored: Any) -> dict:
        _, _, problem = study_chain._parse(stored)
        if problem:
            raise study_chain.StudyChainStoreError(f"{problem}; not overwritten")
        base = (
            dict(stored)
            if stored is not None
            else {
                "schema_version": R.SCHEMA_VERSION,
                "records": {},
            }
        )
        checks = base.get(CHECKS_KEY, {})
        if not isinstance(checks, Mapping):
            raise study_chain.StudyChainStoreError(
                "the stored study chain's checks are not an object; not overwritten"
            )
        if guard is not None:
            guard(stored)
        base[CHECKS_KEY] = {**checks, CHECK: record}
        return base

    project_meta.update_key(project_dir, study_chain.META_KEY, change)
    return record
