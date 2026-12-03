"""
The data-centre study chain (DC chain 01, `.scratch/dc-template-study-chain/spec.md`).

One store, one reader. Stages write their record with ``record_stage``; the
Expert route (``routers/study_chain.py``) and the Guided project flow
(``services/flow_service.py`` readiness rows) both read ``chain_state``, so the
two modes see the same records and the same freshness.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from services import project_meta
from services.study_chain import record as R

META_KEY = "study_chain"


def _ledger(project_dir) -> list:
    from services import template_marker

    marker = template_marker.read_marker(project_dir) or {}
    ledger = marker.get("ledger")
    return ledger if isinstance(ledger, list) else []


def _records(stored: Any) -> dict[str, dict]:
    """The stored records by stage; a malformed store reads as empty, and a
    malformed record as not run (the reader never 500s on a bad file)."""
    if not isinstance(stored, Mapping):
        return {}
    raw = stored.get("records")
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, dict] = {}
    for stage, rec in raw.items():
        try:
            valid = R.validate(rec)
        except R.StageRecordError:
            continue
        if valid["stage"] == stage:
            out[stage] = valid
    return out


def stored_records(project_dir) -> dict[str, dict]:
    return _records(project_meta.read_key(project_dir, META_KEY))


def chain_state(project_dir) -> dict:
    """Every stage with its effective status, its stored record and why it is
    out of date; ``started`` is whether any stage has a record."""
    records = stored_records(project_dir)
    return {
        "schema_version": R.SCHEMA_VERSION,
        "started": bool(records),
        "stages": R.evaluate(records, _ledger(project_dir)),
    }


def record_stage(
    project_dir,
    stage: str,
    *,
    status: str,
    ledger_items: Iterable[str] = (),
    artefacts: Iterable[Mapping] | None = None,
    assumptions: Iterable[Mapping] = (),
    constraints_out: Iterable[Mapping] = (),
    reason: str | None = None,
) -> dict:
    """Write ``stage``'s record, pinned to the ledger rows and upstream records
    as they are now, and return it. Other stages' records are left as they
    are; ``evaluate`` marks the downstream ones out of date when they read it."""
    ledger = _ledger(project_dir)

    def write(stored: Any) -> dict:
        # Entries that do not validate are kept as stored, never dropped by a
        # write to another stage; readers skip them.
        old = stored.get("records") if isinstance(stored, Mapping) else None
        raw = dict(old) if isinstance(old, Mapping) else {}
        raw[stage] = R.build_record(
            stage, status=status, ledger=ledger, records=_records(stored),
            ledger_items=ledger_items, artefacts=artefacts, assumptions=assumptions,
            constraints_out=constraints_out, reason=reason,
        )
        return {"schema_version": R.SCHEMA_VERSION, "records": raw}

    return project_meta.update_key(project_dir, META_KEY, write)["records"][stage]
