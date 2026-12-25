"""The deliverable tracker: status with its guards, the data list, and the
data freeze (GC-09).

* ``state(project)``: every deliverable with its status, prerequisites, what
  blocks it, its data list, its freeze and the freeze's state, the packages
  that feed it and whether their output is in, and the next step.
* ``set_status``: the status is **user-declared** (``status_basis``): the
  tracker records what the engineer says, it never infers "results in" or
  "judged" from a package's output, and a pending package never reads as
  judged. Under the tracker's lock, a move refuses
  ``gc_prerequisite_not_judged`` when the deliverable would reach
  ``submitted`` (or later) while a prerequisite is short of ``judged``;
  ``gc_freeze_not_fresh`` when it would reach ``submitted`` without a fresh
  freeze; and ``gc_dependent_submitted`` when a prerequisite would drop below
  ``judged`` while a deliverable that needs it is submitted.
* ``freeze``: freezes the campus input as a GC-01 model set (GC-04e), stores
  it in the project's model-set store (``model_sets``) and stamps its id on
  the deliverable, with the tracker digest of the project's inputs (campus
  input, asset library and the network's LP inputs) that freshness is judged by.
  A deliverable at ``submitted`` or later is not re-frozen
  (``gc_freeze_after_submission``).

Reaching ``submitted`` appends the fresh freeze to the deliverable's
``submissions``, the record of what went to the TSO. It is never rewritten:
later moves (TSO comments, accepted) are judged against it, not against the
current inputs, so an edit after submission neither blocks them nor lets a new
model set stand in for the submitted one.

A freeze reads one of ``FREEZE_STATES``: ``fresh`` when the inputs still hash
to it; ``stale`` after an edit; ``refreeze_needed`` when it was made by
another freeze method than the current one (interim vs GC-01's model set);
``unreadable`` when the current inputs cannot be hashed. Only ``fresh``
counts as frozen.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, UTC
from pathlib import Path

import yaml

from services import campus_electrical_service as ce

from . import catalogue as cat
from . import sources
from .store import (
    DataItem,
    DeliverableState,
    Freeze,
    GridComplianceError,
    editing,
    load,
    tracker_path,
)
from . import model_sets

log = logging.getLogger(__name__)

#: The campus files the tracker digest covers, in hash order. Since GC-04e the
#: freeze also stores the campus input as a GC-01 model set; this digest is what
#: its freshness is judged by.
FROZEN_FILES = (ce.CAMPUS_FILE, ce.LIBRARY_FILE)
#: The freeze method in force. A freeze made by another reads ``refreeze_needed``.
FREEZE_SOURCE = "gc-01"
FREEZE_STATES = (
    "none",
    "fresh",
    "stale",
    "refreeze_needed",
    "unreadable",
    "submitted",
)
#: How each freeze state reads in user-facing text ("out of date", never "stale").
FREEZE_WORDS = {
    "none": "not frozen",
    "fresh": "up to date",
    "stale": "out of date",
    "refreeze_needed": "made by an older freeze method",
    "unreadable": "not checkable: the inputs cannot be read",
    "submitted": "kept as submitted",
}

NEXT_STEP = {
    "not_started": "Collect the data list",
    "data": "Freeze the data and export the study pack",
    "exported": "Run the study and load the results",
    "results_in": "Judge the results against the grid code",
    "judged": "Submit to the TSO",
    "submitted": "Wait for TSO comments",
    "tso_comments": "Answer the TSO comments",
    "accepted": "Done",
}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def require_deliverable(code: str) -> cat.Deliverable:
    d = cat.BY_CODE.get(code)
    if d is None:
        raise GridComplianceError(
            "gc_unknown_deliverable", 404, f"There is no TRGC deliverable {code}."
        )
    return d


def _context(project):
    from services import project_registry, workflow_tools
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_context(project_registry.registry_key(project))
    if ctx is None:
        try:
            ctx = workflow_tools._load_context(project)
        except Exception:  # noqa: BLE001 — an unreadable network is no evidence
            return None
    return ctx


def _pf_on_loads(project) -> dict | None:
    """What a study takes from the loads of the network that
    `network_fingerprint` covers (`load_pf.pf_on_loads`); None when it cannot
    be read."""
    try:
        from gridspine.ingest.load_pf import pf_on_loads
    except ImportError:  # pragma: no cover - a build without gridspine freezes nothing, but still shows the state
        return {}
    from services.provenance_graph import pins, runs

    if (ctx := _context(project)) is None:
        return None
    read = runs.locked_read(ctx, lambda: pf_on_loads(ctx.network))
    return None if read is pins.UNREADABLE else read


def network_fingerprint(project) -> str | None:
    """The network's LP-input fingerprint (solver outputs excluded), from the
    resident context when the project is open (it holds unsaved edits), else
    from the network on disk. None when it cannot be read."""
    from services.provenance_graph import pins, runs

    ctx = _context(project)
    if ctx is None:
        return None
    # Bracketed like the other fingerprint readers (rule #1384 N1): an edit
    # that lands during the read is read again once, a second one is unreadable.
    value = runs.locked_read(ctx, lambda: runs.input_fingerprint(ctx))
    return None if value is pins.UNREADABLE else value


def _inputs(project) -> tuple[dict, str, dict] | None:
    """The frozen campus files (``{name: bytes}``, those present), the
    network fingerprint and `_pf_on_loads`, read once. None when the campus input is not written
    yet or the network cannot be read."""
    folder = ce.campus_dir(project)
    if not (folder / ce.CAMPUS_FILE).is_file():
        return None
    network = network_fingerprint(project)
    if network is None or (on_loads := _pf_on_loads(project)) is None:
        return None
    files = {
        name: (folder / name).read_bytes()
        for name in FROZEN_FILES
        if (folder / name).is_file()
    }
    return files, network, on_loads


def _digest(files: dict, network: str, on_loads: dict) -> str:
    h = hashlib.sha256()
    for name in FROZEN_FILES:
        if name in files:
            h.update(name.encode() + b"\0" + files[name])
    h.update(b"network\0" + network.encode())
    # The fingerprint covers what the solve reads, which a typed power factor
    # is not. Only when there is one: every earlier freeze keeps its digest.
    if typed := {k: v for k, v in on_loads.items() if v is not None}:
        h.update(b"load_pf\0" + json.dumps(typed, sort_keys=True).encode())
    return h.hexdigest()


def data_hash(project) -> str | None:
    """sha256 over the frozen campus files (name, NUL, bytes each) and the
    network fingerprint. None when the campus input is not written yet or the
    network cannot be read: an absent digest never matches a freeze."""
    inputs = _inputs(project)
    return None if inputs is None else _digest(*inputs)


def freeze_state(freeze: Freeze | None, current: str | None) -> str:
    if freeze is None:
        return "none"
    if freeze.source != FREEZE_SOURCE:
        return "refreeze_needed"
    if current is None:
        return "unreadable"
    return "fresh" if freeze.data_hash == current else "stale"


#: How the current inputs compare with the submitted record, by the state of
#: the submitted freeze against them: ``(inputs, reason)``. A record made by
#: another freeze method, or inputs that cannot be read, are not compared.
SINCE_SUBMISSION = {
    "fresh": ("unchanged", None),
    "stale": ("changed", None),
    "refreeze_needed": (
        "not_compared",
        "The submitted record was made by an older freeze method.",
    ),
    "unreadable": ("not_compared", "The current inputs cannot be read."),
}


def record_state(
    entry: DeliverableState, current: str | None
) -> tuple[str, dict | None]:
    """The freeze state the view and the pack show, and, for a deliverable
    submitted on a kept record, how the current inputs compare with that
    record: ``{"inputs": "unchanged" | "changed" | "not_compared", "reason"}``
    (None otherwise). Such a deliverable reads ``submitted``: it is judged
    against that record, so "out of date" (which asks for a re-freeze the
    server refuses) never applies to it."""
    if on_record(entry):
        inputs, reason = SINCE_SUBMISSION[freeze_state(entry.submissions[-1], current)]
        return "submitted", {"inputs": inputs, "reason": reason}
    return freeze_state(entry.freeze, current), None


def default_items(d: cat.Deliverable) -> list[DataItem]:
    return [
        DataItem(item_id=f"item-{i + 1}", label=label)
        for i, label in enumerate(d.data_items)
    ]


def _rank(statuses: dict[str, str], code: str) -> int:
    return cat.RANK[statuses.get(code, "not_started")]


def _blockers(code: str, statuses: dict[str, str]) -> list[str]:
    floor = cat.RANK[cat.PREREQUISITE_MIN]
    return [
        p for p in require_deliverable(code).depends_on if _rank(statuses, p) < floor
    ]


def _statuses(tracker) -> dict[str, str]:
    return {code: s.status for code, s in tracker.deliverables.items()}


def _view(project, tracker, codes) -> list[dict]:
    statuses = _statuses(tracker)
    current = data_hash(project)
    wanted = [cat.BY_CODE[c] for c in codes]
    loaded = {p: sources.load(project, p) for d in wanted for p in d.packages}
    rows = []
    for d in wanted:
        s = tracker.deliverables.get(d.code) or DeliverableState()
        fstate, since = record_state(s, current)
        rows.append(
            {
                "code": d.code,
                "title": d.title,
                "phase": d.phase,
                "tool": d.tool,
                "depends_on": list(d.depends_on),
                "blocked_by": _blockers(d.code, statuses),
                "status": s.status,
                "status_basis": "declared",
                "status_at": s.status_at,
                "next_step": NEXT_STEP[s.status],
                "data": [
                    i.model_dump()
                    for i in (s.data if s.data is not None else default_items(d))
                ],
                "freeze": s.freeze.model_dump() if s.freeze else None,
                "freeze_state": fstate,
                "stale": fstate == "stale",
                "submissions": [f.model_dump() for f in s.submissions],
                "since_submission": since,
                "feeds": [
                    {
                        "package": p,
                        "label": cat.PACKAGE_LABELS[p],
                        "available": loaded[p].state == "present",
                        "state": loaded[p].state,
                        "withheld": loaded[p].withheld,
                    }
                    for p in d.packages
                ],
                "comments": [c.model_dump() for c in s.comments],
                "packs": [p.model_dump() for p in s.packs],
            }
        )
    return rows


def state(project) -> dict:
    from .in_force import in_force

    tracker = load(project)
    return {
        # GRID-04: whether the chain applies, the grid code it follows, and the records kept.
        **in_force(project, tracker),
        "statuses": list(cat.STATUSES),
        "phases": {str(k): v for k, v in cat.PHASES.items()},
        "has_campus_input": (ce.campus_dir(project) / ce.CAMPUS_FILE).is_file(),
        "deliverables": _view(project, tracker, list(cat.BY_CODE)),
    }


def on_record(entry: DeliverableState) -> bool:
    """True when the deliverable is submitted (or later) on a kept record."""
    return cat.RANK[entry.status] >= cat.RANK[cat.SUBMITTED] and bool(entry.submissions)


def check_move(
    code: str,
    status: str,
    statuses: dict[str, str],
    fstate: str,
    *,
    submitted_on_record: bool = False,
) -> None:
    """Refuse a move the guards forbid. ``statuses`` and ``fstate`` are read
    under the tracker's lock, in the same critical section as the write. A
    deliverable already submitted on a kept record (``submitted_on_record``)
    is judged against that record, so the current freeze does not apply."""
    rank = cat.RANK[status]
    if rank >= cat.RANK[cat.SUBMITTED]:
        blockers = _blockers(code, statuses)
        if blockers:
            raise GridComplianceError(
                "gc_prerequisite_not_judged",
                409,
                f"TRGC {code} cannot be {cat.STATUS_WORDS[status]} while "
                + ", ".join(f"TRGC {b}" for b in blockers)
                + " is not judged yet.",
                blockers=blockers,
            )
        if not submitted_on_record and fstate != "fresh":
            raise GridComplianceError(
                "gc_freeze_not_fresh",
                409,
                f"TRGC {code} cannot be {cat.STATUS_WORDS[status]} on data that is not frozen "
                f"(freeze: {FREEZE_WORDS[fstate]}). Freeze the data first.",
            )
    if rank < cat.RANK[cat.PREREQUISITE_MIN]:
        submitted = [
            d
            for d in cat.dependents(code)
            if _rank(statuses, d) >= cat.RANK[cat.SUBMITTED]
        ]
        if submitted:
            raise GridComplianceError(
                "gc_dependent_submitted",
                409,
                f"TRGC {code} cannot go back to {cat.STATUS_WORDS[status]}: "
                + ", ".join(f"TRGC {d}" for d in submitted)
                + " was submitted on its judged result.",
                blockers=submitted,
            )


def set_status(project, code: str, status: str) -> dict:
    require_deliverable(code)
    if status not in cat.RANK:
        raise GridComplianceError(
            "gc_unknown_status", 422, f"“{status}” is not a deliverable status."
        )
    # Hashing the network is slow, so it is done before the lock; the freeze
    # it is compared with, and every status, are read under the lock.
    current = (
        data_hash(project) if cat.RANK[status] >= cat.RANK[cat.SUBMITTED] else None
    )
    with editing(project) as tracker:
        entry = tracker.deliverables.setdefault(code, DeliverableState())
        kept = on_record(entry)
        check_move(
            code,
            status,
            _statuses(tracker),
            freeze_state(entry.freeze, current),
            submitted_on_record=kept,
        )
        if cat.RANK[status] >= cat.RANK[cat.SUBMITTED] and not kept:
            entry.submissions.append(entry.freeze.model_copy())
        entry.status = status
        entry.status_at = now()
    return _view(project, tracker, [code])[0]


def set_data(project, code: str, items: list[dict]) -> dict:
    require_deliverable(code)
    parsed = [DataItem.model_validate(i) for i in items]
    ids = [i.item_id for i in parsed]
    if len(set(ids)) != len(ids):
        raise GridComplianceError(
            "gc_duplicate_item", 422, "Two data-list items share an id."
        )
    with editing(project) as tracker:
        tracker.deliverables.setdefault(code, DeliverableState()).data = parsed
    return _view(project, tracker, [code])[0]


def freeze(project, code: str) -> dict:
    """Freeze the project's inputs for deliverable ``code`` (GC-04e): the
    campus input as a GC-01 model set (``gridspine.ingest.aggregate.freeze``,
    detailed variant, the network fingerprint as its parameters), stored in
    the project's model-set store, and the tracker digest of the same bytes,
    read once. Only the status check, the store write and the stamp hold the
    tracker's lock. A campus input that does not load is refused
    (``gc_freeze_refused``)."""
    require_deliverable(code)
    # GRID-04: say first that the chain is not in force, before the inputs are read or the model set is
    # built; ``editing`` checks again under the lock, and that check decides (GK A G4-7).
    from .in_force import require

    require(project, load(project))
    if not (ce.campus_dir(project) / ce.CAMPUS_FILE).is_file():
        raise GridComplianceError(
            "gc_no_campus_input",
            409,
            "There is no campus input to freeze yet. Save the campus file first.",
        )
    # A submitted deliverable is refused (409) before the inputs are read or built.
    _refuse_after_submission(load(project).deliverables.get(code), code)
    # Read once: the digest and the model set are of the same bytes (GK A2 G7).
    inputs = _inputs(project)
    if inputs is None:
        raise GridComplianceError(
            "gc_inputs_unreadable",
            409,
            "The project's network cannot be read, so its inputs cannot be frozen.",
        )
    files, network, on_loads = inputs
    # Built before the lock: it reads the network and loads the campus, and the
    # tracker lock's waiters give up after store.LOCK_TIMEOUT_S. A campus save
    # does not take this lock, so holding it would not guard the inputs anyway.
    ms = _model_set(files[ce.CAMPUS_FILE], network, on_loads)
    digest = _digest(files, network, on_loads)
    with editing(project) as tracker:
        entry = tracker.deliverables.setdefault(code, DeliverableState())
        _refuse_after_submission(entry, code)  # again under the lock: it may have moved
        model_sets.save(model_sets_dir(project), ms)
        entry.freeze = Freeze(
            model_set_id=ms.model_set_id,
            data_hash=digest,
            model_set_data_hash=ms.data_hash,
            frozen_at=now(),
            source=FREEZE_SOURCE,
        )
    return _view(project, tracker, [code])[0]


def _refuse_after_submission(entry, code: str) -> None:
    if entry is not None and cat.RANK[entry.status] >= cat.RANK[cat.SUBMITTED]:
        raise GridComplianceError(
            "gc_freeze_after_submission",
            409,
            f"TRGC {code} is {cat.STATUS_WORDS[entry.status]} on the frozen data, "
            "and that record is kept. Move it back to judged before freezing again.",
        )


def _model_set(campus_bytes: bytes, network: str, on_loads: dict | None = None):
    """The GC-01 model set of the campus input ``campus_bytes``, with the power
    factors a study takes from the project's loads (``on_loads``: `_pf_on_loads`); refused with
    ``gc_freeze_refused`` when it does not parse or load; 503 in a build
    without gridspine."""
    ce.require_engine()
    try:  # guarded like model_sets (packaging test): the frozen build may lack gridspine
        from gridspine.ingest.aggregate import freeze as gc01_freeze
        from gridspine.ingest.load_pf import with_project_pf
    except ImportError:  # pragma: no cover - build shape; require_engine answers first
        ce.require_engine()
        raise

    # The UI shows this message under the Freeze button, so it is a plain
    # sentence with a next step; the parser or engine message goes to the log.
    try:
        spec = ce.load_yaml(campus_bytes.decode("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise _refused(UNREADABLE, exc) from exc
    try:
        if ce.has_switches(spec):
            raise _refused(SWITCHES, ValueError("switches"))
        return gc01_freeze(
            with_project_pf(spec, on_loads or {}),
            {"network": network},
            aggregated=False,
        )
    except (model_sets.ContractError, ValueError, TypeError, KeyError) as exc:
        raise _refused(OFF_LAYOUT, exc) from exc


#: The ``gc_freeze_refused`` messages (UX 39 on #2313: no engine key or quote).
UNREADABLE = (
    "The campus input cannot be frozen: the campus file cannot be read. "
    "Fix it in the Campus electrical panel, then freeze again."
)
SWITCHES = "The campus input cannot be frozen: this step does not support switches yet."
OFF_LAYOUT = (
    "The campus input cannot be frozen: part of it does not fit the campus layout. "
    "Check the plant, units and PCC in the Campus electrical panel, then freeze again."
)


def _refused(message: str, exc: Exception) -> GridComplianceError:
    log.info("gc_freeze_refused: %s: %s", type(exc).__name__, exc)
    return GridComplianceError("gc_freeze_refused", 422, message)


def model_sets_dir(project) -> Path:
    """The project's model-set store (GC-04e), beside the tracker file."""
    return tracker_path(project).parent / model_sets.MODEL_SETS_DIR


def citable_model_sets(project) -> frozenset:
    """The ids of the model sets a study may cite (GC-04e, GK A2 G6): those
    of a deliverable's freeze that is ``fresh`` against the current inputs, so
    a store entry the network or the campus has moved past is never cited."""
    current = data_hash(project)
    return frozenset(
        e.freeze.model_set_id
        for e in load(project).deliverables.values()
        if freeze_state(e.freeze, current) == "fresh"
    )
