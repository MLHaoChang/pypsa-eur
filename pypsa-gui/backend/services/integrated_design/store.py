# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Where an integrated design is kept and how it is read back (P0).

It lives in ``metadata.json["study_chain"]["design"]``, so save, Save As, a copy, export and import carry it::

    {"schema_version": 1, "records": {step: record}, "attempts": {step: attempt},
     "result": Result, "made_from": {step: fingerprint of its record}, "stored_at": time}

The three steps (``record.DESIGN``: baseline, upgrade, compliance) are recorded as the stages of the study chain are,
by the same code. The result names the records it was made from, so after a later run that replaced one of them and then
failed, the old result reads out of date.

``read`` never waits, never writes and is not called by the study chain's polls. It says what it is given: ``Now`` holds
the project as it is, with None for what cannot be read.
"""

from __future__ import annotations

import datetime as _dt
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from services import project_meta, study_chain
from services.integrated_design import contracts as C
from services.study_chain import basis as B
from services.study_chain import record as R

NONE, CURRENT, OUT_OF_DATE = "none", "current", "out_of_date"
UNKNOWN, UNREADABLE = "unknown", "unreadable"
#: ``Design.state``. A run under way or failed stands beside it (``attempts``), as the last result stays.
STATES = (NONE, CURRENT, OUT_OF_DATE, UNKNOWN, UNREADABLE)
#: ``Design.problem`` of a result with another ``contracts.SCHEMA_VERSION``.
STORED_BY_ANOTHER_VERSION = "the design was stored by another version of the app"

#: The simulated sets of a longer result are cut, down to four. ``metadata.json`` is read by every list of projects and
#: by polls, and a search can simulate thousands of sets.
MOST_BYTES = 300_000


@dataclass(frozen=True)
class Now:
    """The project as it is now. None: cannot be read. ``files`` and ``pins`` hold one entry for each thing a step
    pins, with None for one that cannot be read; ``inputs`` are those the result keeps with their values."""

    network: study_chain.NetworkProbe = study_chain.NetworkProbe()
    files: Mapping[str, str | None] | None = None
    pins: Mapping[str, str | None] | None = None
    inputs: tuple[C.InputValue, ...] | None = None


@dataclass(frozen=True)
class Changed:
    """An input that is not what it was at the run, or that cannot be compared (``known`` False)."""

    id: str
    label: str
    unit: str
    before: str | float | None
    now: str | float | None
    known: bool


@dataclass(frozen=True)
class Design:
    """What is stored. ``because`` names what is no longer as the run read it, in the ids of ``record.evaluate``;
    ``problem`` is the fixed wording for why nothing can be read."""

    state: str
    result: C.Result | None = None
    stored_at: str | None = None
    because: tuple[str, ...] = ()
    changed: tuple[Changed, ...] = ()
    attempts: Mapping[str, Mapping] = field(default_factory=dict)
    problem: str | None = None


def record_step(project_dir, step: str, **kw) -> dict:
    """``study_chain.record_stage`` for a step of the design."""
    return study_chain.record_stage(project_dir, step, group=R.DESIGN, **kw)


def mark_attempt(
    project_dir, step: str, status: str, *, reason: str | None = None
) -> dict:
    """``study_chain.mark_attempt`` for a step of the design."""
    return study_chain.mark_attempt(
        project_dir, step, status, reason=reason, group=R.DESIGN
    )


def _shortened(result: C.Result) -> dict:
    """``result`` as stored, with as many simulated sets as ``MOST_BYTES`` has room for (``contracts.cut``)."""

    def size(raw: dict) -> int:
        # As it stands in the file, where each level is indented.
        nested = {study_chain.META_KEY: {study_chain.DESIGN_KEY: {"result": raw}}}
        return len(json.dumps(nested, indent=2))

    raw, most = result.to_dict(), len(result.upgrade.simulated)
    while size(raw) > MOST_BYTES and most > 4:
        most = max(4, most * 3 // 4)
        raw = C.cut(result, most).to_dict()
    return raw


def store_result(project_dir, result: C.Result, records: Mapping[str, Mapping]) -> None:
    """Keep ``result``, made from ``records``: those ``record_step`` returned in this run, one per step. Refused when
    one of them is no longer the stored one, so a result never stands beside the steps of another run, and when one does
    not say what it read."""
    if _says_too_little(records):
        raise study_chain.StudyChainStoreError(
            "a step of the design does not say what it read; the result is not stored"
        )
    made_from = {s: R.record_fingerprint(records[s], R.DESIGN) for s in R.DESIGN.stages}
    raw = _shortened(result)

    def write(stored: Any) -> dict:
        now, _, problem = study_chain._parse_part(stored, R.DESIGN)
        if problem:
            raise study_chain.StudyChainStoreError(f"{problem}; not overwritten")
        if made_from != _fingerprints(now):
            raise study_chain.StudyChainStoreError(
                "a step of the design was replaced during the run; the result is not stored"
            )
        part = {
            **study_chain._part(stored, R.DESIGN),
            "result": raw,
            "made_from": made_from,
            "stored_at": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
        }
        return {**stored, study_chain.DESIGN_KEY: part}

    project_meta.update_key(project_dir, study_chain.META_KEY, write)


def _says_too_little(records: Mapping[str, Mapping], now: Now | None = None) -> bool:
    """Whether a step leaves out the files, the other inputs or the goal it read, the baseline or the upgrade leaves out
    the network, or no step pins something that ``now`` holds (its files and pins can be read). Such a design cannot be
    compared. A step that was skipped with a reason read the network too."""
    pinned = {"files": set(), "pins": set()}
    for step in R.DESIGN.stages:
        own = records[step]["inputs"]
        if not set(B.DESIGN_CRITERIA.get(step, ())) <= set(own.get("basis", ())):
            return True
        if step != "compliance" and not own.get("network"):
            return True
        for what, names in pinned.items():
            if not own.get(what):
                return True
            names.update(own[what])
    return now is not None and not (
        set(now.files) <= pinned["files"] and set(now.pins) <= pinned["pins"]
    )


def _fingerprints(records: Mapping[str, Any]) -> dict[str, str]:
    valid = study_chain._valid_records(records, R.DESIGN)
    return {s: R.record_fingerprint(r, R.DESIGN) for s, r in valid.items()}


def _of_the_store(part: Mapping) -> tuple[C.Result, dict, str]:
    """The result, the records it was made from and its time; ValueError when one of them cannot be read."""
    result = C.Result.from_dict(part.get("result"))
    made_from, at = part.get("made_from"), part.get("stored_at")
    if not (
        isinstance(made_from, Mapping)
        and set(made_from) == set(R.DESIGN.stages)
        and all(isinstance(x, str) for x in made_from.values())
        and isinstance(at, str)
    ):
        raise ValueError("a result without its records or its time")
    _dt.datetime.fromisoformat(at)
    return result, dict(made_from), at


def _changed(result: C.Result, now: Now) -> tuple[Changed, ...]:
    """The inputs that differ from the run's, first in the result's order, then those that are new."""
    before = {x.id: x for x in result.inputs}
    if now.inputs is None:
        return tuple(
            Changed(x.id, x.label, x.unit, x.value, None, False) for x in result.inputs
        )
    after = {x.id: x for x in now.inputs}
    out = []
    for key in dict.fromkeys((*before, *after)):
        was, is_ = before.get(key), after.get(key)
        one = is_ or was
        if was is None or is_ is None or (was.value, was.unit) != (is_.value, is_.unit):
            out.append(
                Changed(
                    key,
                    one.label,
                    one.unit,
                    was.value if was else None,
                    is_.value if is_ else None,
                    True,
                )
            )
    return tuple(out)


def read(project_dir, now: Now | None = None) -> Design:
    """The stored design against the project as it is ``now``."""
    now = now or Now()
    stored, problem = project_meta.read_key_checked(project_dir, study_chain.META_KEY)
    records, raw_attempts, parse_problem = study_chain._parse_part(stored, R.DESIGN)
    if problem or parse_problem:
        return Design(UNREADABLE, problem=problem or parse_problem)
    try:
        attempts = {s: R.validate_attempt(a) for s, a in raw_attempts.items()}
    except R.StageRecordError:
        return Design(
            UNREADABLE, problem="the stored attempt does not fit the attempt schema"
        )
    part = study_chain._part(stored, R.DESIGN) or {}
    raw, current = part.get("result"), _fingerprints(records)
    if not {"result", "made_from"} & set(part) and len(current) == len(records):
        return Design(NONE, attempts=attempts)
    if isinstance(raw, Mapping) and raw.get("schema_version") != C.SCHEMA_VERSION:
        return Design(UNREADABLE, attempts=attempts, problem=STORED_BY_ANOTHER_VERSION)
    try:
        result, made_from, at = _of_the_store(part)
    except ValueError:
        problem = "the stored design does not fit its schema"
        return Design(UNREADABLE, attempts=attempts, problem=problem)

    because = [f"record:{s}" for s, fp in made_from.items() if current.get(s) != fp]
    rows = R.evaluate(
        records,
        study_chain._ledger(project_dir)[0],
        network_fingerprint=now.network.fingerprint,
        network_match=now.network.matching,
        basis=study_chain._basis_of(project_dir, stored)[0],
        group=R.DESIGN,
        files=now.files,
        pins=now.pins,
    )
    # A step after one that is out of date is so too, which says nothing more.
    because += [
        x for r in rows for x in r["stale_because"] if not x.endswith(R.OUT_OF_DATE)
    ]
    changed = _changed(result, now)
    kept = {x.id for x in result.inputs}
    because += [f"input:{x.id}" for x in changed if x.known and x.id in kept]
    if because:
        state = OUT_OF_DATE
    elif (
        # So past this, the files and the pins of ``now`` can be read.
        any(r["freshness"] != R.FRESH for r in rows)
        or now.inputs is None
        or _says_too_little(records, now)
    ):
        state = UNKNOWN
    else:
        state = CURRENT
    return Design(
        state, result, at, tuple(dict.fromkeys(because)), changed, attempts, None
    )
