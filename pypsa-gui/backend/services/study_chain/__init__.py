"""
The data-centre study chain (DC chain 01, `.scratch/dc-template-study-chain/spec.md`).

One store, one reader. A stage writes its record with ``record_stage`` when it
succeeds and its running or failed state with ``mark_attempt``. The Expert
route (``routers/study_chain.py``) and the Guided project flow
(``services/flow_service.py`` readiness rows) both read ``chain_state`` with
the same ``network_probe``, so the two modes see the same records, statuses
and freshness.

The store is ``metadata.json["study_chain"]``::

    {"schema_version": 1, "records": {stage: record}, "attempts": {stage: attempt}}
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from collections.abc import Iterable, Mapping

from services import project_meta
from services.study_chain import record as R

META_KEY = "study_chain"

#: Why the network could not be compared (``NetworkProbe.note``).
NOT_OPEN = "project not open"
BUSY = "network busy"
NO_FINGERPRINT = "network fingerprint not computable"


class StudyChainStoreError(RuntimeError):
    """The stored chain cannot be read, so a write would lose it."""


@dataclass(frozen=True)
class NetworkProbe:
    """The network's current input fingerprint, or None with the reason."""

    fingerprint: str | None = None
    note: str | None = NOT_OPEN


def network_probe(name: str, registry_key: str) -> NetworkProbe:
    """The current network fingerprint of project ``name``, compared only on
    its own resident context (``ctx.loaded_project == name``). It takes no
    lock (the Guided flow polls it): it reads the provenance graph's cached
    fingerprint the way ``runs.read`` does, and a network that moves during
    the read twice reads ``network busy``. The fingerprint is the plain form
    of the provenance graph's input fingerprint, the one a stage pins when it
    runs."""
    from services.provenance_graph import runs
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_context(registry_key)
    if ctx is None or ctx.loaded_project != name:
        return NetworkProbe(None, NOT_OPEN)
    # One hash per network state (the flow's own cache): a poll of an
    # unchanged network costs a lookup, not a hash.
    settled, fp = runs.settled_input_fingerprint(ctx, exact=False)
    if not settled:
        return NetworkProbe(None, BUSY)
    return NetworkProbe(fp, None) if fp else NetworkProbe(None, NO_FINGERPRINT)


def current_network_fingerprint(name: str, registry_key: str) -> str | None:
    """The fingerprint a stage that reads the network pins in its record
    (``record_stage(network_fingerprint=...)``): the same read the probe
    compares against, so a fresh record reads fresh. None when it cannot be
    read; a stage that reads the network then has nothing to pin and does
    not record."""
    return network_probe(name, registry_key).fingerprint


def _ledger(project_dir) -> tuple[list | None, str | None]:
    """(ledger, problem): the template ledger, ``[]`` for a project with no
    marker; None with the problem named when the marker cannot be read."""
    from services import template_marker

    if template_marker.resolve(project_dir).state == template_marker.NONE:
        return [], None
    marker = template_marker.read_marker(project_dir)
    if marker is None:
        return None, "the template marker cannot be read"
    ledger = marker.get("ledger", [])
    if not isinstance(ledger, list):
        return None, "the template marker's ledger is not a list"
    return ledger, None


def _parse(stored: Any) -> tuple[dict, dict, str | None]:
    """(records, attempts, problem) of a stored value, entries as stored. A
    store that is not the documented shape is a problem, read as empty."""
    if stored is None:
        return {}, {}, None
    if not isinstance(stored, Mapping):
        return {}, {}, "the stored study chain is not an object"
    if stored.get("schema_version") != R.SCHEMA_VERSION:
        return (
            {},
            {},
            f"the stored study chain has schema version {stored.get('schema_version')}",
        )
    records, attempts = stored.get("records", {}), stored.get("attempts", {})
    if not isinstance(records, Mapping) or not isinstance(attempts, Mapping):
        return {}, {}, "the stored study chain's records or attempts are not objects"
    return dict(records), dict(attempts), None


def _valid_records(records: Mapping) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for stage, rec in records.items():
        try:
            valid = R.validate(rec)
        except R.StageRecordError:
            continue
        if valid["stage"] == stage:
            out[stage] = valid
    return out


def stored_records(project_dir) -> dict[str, dict]:
    """The valid stored records by stage."""
    records, _, _ = _parse(project_meta.read_key(project_dir, META_KEY))
    return _valid_records(records)


def started(project_dir) -> bool:
    """Whether anything is stored, readable or not (``chain_state``'s
    ``started``): one metadata read, no network probe."""
    stored, problem = project_meta.read_key_checked(project_dir, META_KEY)
    return stored is not None or problem is not None


def chain_state(project_dir, probe: NetworkProbe | None = None) -> dict:
    """Every stage with its status, freshness, stored record and attempt.

    ``started`` is whether anything is stored. ``problems`` names what cannot
    be read: a malformed store reads as every stage ``unreadable`` plus one
    problem, a malformed entry as that stage ``unreadable``, an unreadable
    template marker as a problem with its ledger compares ``unknown``. Never
    writes."""
    probe = probe or NetworkProbe()
    stored, problem = project_meta.read_key_checked(project_dir, META_KEY)
    records, attempts, parse_problem = _parse(stored)
    problem = problem or parse_problem
    ledger, ledger_problem = _ledger(project_dir)
    stages = R.evaluate(
        records,
        ledger,
        network_fingerprint=probe.fingerprint,
        attempts=attempts,
        store_problem=problem,
    )
    if problem:
        problems = [problem]
    else:
        problems = [ledger_problem] if ledger_problem else []
        problems += [f"{s['stage']}: {s['problem']}" for s in stages if s["problem"]]
    return {
        "schema_version": R.SCHEMA_VERSION,
        "started": stored is not None or problem is not None,
        "readable": problem is None,
        "problems": problems,
        "network": {"compared": probe.fingerprint is not None, "note": probe.note},
        "ledger": {"compared": ledger is not None, "note": ledger_problem},
        "stages": stages,
    }


def _write(project_dir, stage: str, change) -> Any:
    if stage not in R.STAGES:
        raise R.StageRecordError(
            f"stage must be one of {', '.join(R.STAGES)}, not {stage}"
        )

    def write(stored: Any) -> dict:
        records, attempts, problem = _parse(stored)
        if problem:
            raise StudyChainStoreError(f"{problem}; not overwritten")
        change(records, attempts)
        # Keys a later schema adds are kept as stored.
        out = {**(stored or {}), "schema_version": R.SCHEMA_VERSION, "records": records}
        if attempts:
            out["attempts"] = attempts
        else:
            out.pop("attempts", None)
        return out

    return project_meta.update_key(project_dir, META_KEY, write)


def record_stage(
    project_dir,
    stage: str,
    *,
    status: str = R.DONE,
    ledger_keys: Iterable[str] = (),
    network_fingerprint: str | None = None,
    artefacts: Iterable[Mapping] = (),
    assumptions: Iterable[Mapping] = (),
    constraints_out: Iterable[Mapping] = (),
    reason: str | None = None,
) -> dict:
    """Write ``stage``'s record on its success (done, or skipped with a
    reason), pinned to the ledger rows, the network and the upstream records
    as they are now, and clear its attempt. Other stages' entries are kept as
    stored; ``evaluate`` marks the downstream ones out of date. A stage that
    reads the network pins ``current_network_fingerprint``. An upstream stage
    with no valid record is left out of the pins, so a stage recorded before
    its upstream reads out of date until the upstream runs and it runs again.
    A stage that pins ledger rows while the template marker cannot be read
    is refused (StudyChainStoreError): it has nothing true to pin."""
    ledger_keys = list(ledger_keys)
    ledger, ledger_problem = _ledger(project_dir)
    if ledger is None and ledger_keys:
        raise StudyChainStoreError(f"{ledger_problem}; nothing recorded")
    artefacts, assumptions, constraints_out = (
        list(artefacts),
        list(assumptions),
        list(constraints_out),
    )

    def change(records: dict, attempts: dict) -> None:
        records[stage] = R.build_record(
            stage,
            status=status,
            ledger=ledger,
            records=_valid_records(records),
            ledger_keys=ledger_keys,
            network_fingerprint=network_fingerprint,
            artefacts=artefacts,
            assumptions=assumptions,
            constraints_out=constraints_out,
            reason=reason,
        )
        attempts.pop(stage, None)

    return _write(project_dir, stage, change)["records"][stage]


def mark_attempt(
    project_dir, stage: str, status: str, *, reason: str | None = None
) -> dict:
    """Mark ``stage`` running, or failed with a reason. Its last successful
    record, artefacts included, is kept (STAMP-AT-SUCCESS-1)."""
    attempt = R.build_attempt(status, reason=reason)

    def change(records: dict, attempts: dict) -> None:
        attempts[stage] = attempt

    _write(project_dir, stage, change)
    return attempt
