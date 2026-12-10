"""
The data-centre study chain (DC chain 01, `.scratch/dc-template-study-chain/spec.md`).

One store, one reader. A stage writes its record with ``record_stage`` when it
succeeds and its running or failed state with ``mark_attempt``. The Expert
route (``routers/study_chain.py``) and the Guided project flow
(``services/flow_service.py`` readiness rows) both read ``chain_state`` with
the same ``network_probe``, so the two modes see the same records, statuses
and freshness.

The store is ``metadata.json["study_chain"]``::

    {"schema_version": 1, "records": {stage: record}, "attempts": {stage: attempt},
     "basis": study basis}

The study basis (DC chain 40, ``basis.py``) lives in the same key, so it
travels with the records. Only ``store_basis`` and ``override_criterion``
write it, both through ``basis.validate``. An absent basis reads as the
template's default; a stored one that does not validate is a problem, never
the default.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from collections.abc import Iterable, Mapping

from services import project_meta
from services.study_chain import basis as B
from services.study_chain import record as R

META_KEY = "study_chain"
BASIS_KEY = "basis"
SOLVER_FILE = "solver_config.json"

#: Why the network could not be compared (``NetworkProbe.note``).
NOT_OPEN = "project not open"
BUSY = "network busy"
NO_FINGERPRINT = "network fingerprint not computable"


class StudyChainStoreError(RuntimeError):
    """The stored chain cannot be read, so a write would lose it."""


@dataclass(frozen=True)
class NetworkProbe:
    """The network's current input fingerprint, or None with the reason. `digests`: the current inputs' digest
    under every vouching recipe, from the same walk; `matching(pinned)` is the fingerprint a stage's pinned one
    is compared with, `pinned` itself when it is one of them (FP-OLD-1), so no check walks again."""

    fingerprint: str | None = None
    note: str | None = NOT_OPEN
    digests: frozenset = field(default=frozenset(), compare=False)

    def matching(self, pinned: str) -> str | None:
        return (
            pinned
            if self.fingerprint is not None and pinned in self.digests
            else self.fingerprint
        )


def _quiet(ctx) -> int | None:
    """The context's write epoch while no write is in flight on it, else None.

    A write is in flight while the write epoch is odd (a gated chat write) or
    while anyone holds the mutation lock (a REST edit, a save, a gated write;
    this thread included). The lock is only tried, never waited on, and let go
    at once. The epoch changes when a gated write begins, so a token that
    differs before and after a hash means a gated write ran in between. A
    REST edit moves no epoch: its revision bump lands after the response, so
    only the stamp check catches it, once that bump has landed. Residual: a
    REST edit that takes and lets go of the lock wholly inside one hash, read
    before its bump lands, can be cached for that stamp until the bump. Only
    the poll's display can show it; a stage's pin hashes afresh under the
    lock (``current_network_fingerprint``). Closing it needs the edit
    middleware to bump before the route runs (follow-up issue 01b)."""
    epoch = getattr(ctx.write_epoch, "value", 0)
    if epoch % 2:
        return None
    lock = ctx.mutation_lock
    owned = getattr(lock, "_is_owned", None)
    if owned is not None and owned():
        return None
    if not lock.acquire(blocking=False):
        return None
    lock.release()
    return epoch if ctx.write_epoch.value == epoch else None


def network_probe(name: str, registry_key: str) -> NetworkProbe:
    """The current network fingerprint of project ``name``, compared only on
    its own resident context (``ctx.loaded_project == name``). It never waits
    (the Guided flow polls it) and never reads a write in flight: while one
    is (``_quiet``), it reads the fingerprint already cached for the last
    committed state, else ``network busy``. Otherwise it hashes without a
    lock and keeps the hash only if no write began meanwhile
    (``runs.settled_input_fingerprint``). The fingerprint is the plain form of
    the provenance graph's input fingerprint, the one a stage pins."""
    from services.provenance_graph import runs

    ctx = _resident(name, registry_key)
    if ctx is None:
        return NetworkProbe(None, NOT_OPEN)
    settled, (fp, digests) = runs.settled_digest_set(ctx, lambda: _quiet(ctx))
    if not settled:
        return NetworkProbe(None, BUSY)
    return NetworkProbe(fp, None, digests) if fp else NetworkProbe(None, NO_FINGERPRINT)


def _resident(name: str, registry_key: str):
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_context(registry_key)
    return ctx if ctx is not None and ctx.loaded_project == name else None


def current_network_fingerprint(name: str, registry_key: str) -> str | None:
    """The fingerprint a stage that reads the network pins in its record
    (``record_stage(network_fingerprint=...)``): the network hashed afresh
    under the context's mutation lock, never the probe's cache (a REST edit
    moves the cache stamp only after its response, so a cached value can be
    an older state). The lock is waited on for at most
    ``LOCK_TIMEOUT_SECONDS``. None (the stage then does not record) when the
    project is not open, the fingerprint cannot be computed, the lock stays
    held, or this thread is inside a gated write that may yet be rolled
    back."""
    from harness.runner import LOCK_TIMEOUT_SECONDS
    from services.provenance_graph import runs

    ctx = _resident(name, registry_key)
    if ctx is None or ctx.write_epoch.held_here():
        return None
    lock = ctx.mutation_lock
    if not lock.acquire(timeout=LOCK_TIMEOUT_SECONDS):
        return None
    try:
        return runs.input_fingerprint(ctx, exact=False)
    finally:
        lock.release()


def _marker(project_dir) -> tuple[dict | None, str | None]:
    """(marker, problem): the template marker, ``{}`` for a project with no
    marker; None with the problem named when the marker cannot be read. Only
    a marker that is not there (FileNotFoundError) is absent: one that is
    there but is not a readable file, or a folder that cannot be looked
    into, cannot be read."""
    from services import template_marker

    unreadable = None, "the template marker cannot be read"
    try:
        # A marker path that is there but is not a file, at the project or
        # at a base it reads through, resolves UNREADABLE (read below).
        if template_marker.resolve(project_dir).state == template_marker.NONE:
            return {}, None
    except OSError:
        return unreadable
    marker = template_marker.read_marker(project_dir)
    if marker is None:
        return unreadable
    return marker, None


def _ledger(project_dir) -> tuple[list | None, str | None]:
    """(ledger, problem): the template ledger, ``[]`` for a project with no
    marker; None with the problem named when the marker cannot be read. A
    scenario-bundle fork's ledger carries its overrides
    (``bundle.ledger_for``), and overrides that cannot be read make the
    ledger unreadable too."""
    marker, problem = _marker(project_dir)
    if marker is None:
        return None, problem
    ledger = marker.get("ledger", [])
    if not isinstance(ledger, list):
        return None, "the template marker's ledger is not a list"
    # A scenario-bundle fork reads its overrides as ledger rows (DC chain 31).
    from services.study_chain import bundle

    return bundle.ledger_for(project_dir, ledger)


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


def _solver_config(project_dir) -> tuple[dict | None, str | None]:
    """(settings, problem): the project's solver settings, ``{}`` without a
    file; None with the problem named when the file cannot be read."""
    import json
    import pathlib

    path = pathlib.Path(project_dir) / SOLVER_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}, None
    except (OSError, ValueError):
        return None, "the solver settings cannot be read"
    if not isinstance(raw, dict):
        return None, "the solver settings are not an object"
    return raw, None


def _live_settings(project_dir) -> tuple[dict | None, str | None]:
    """(criteria, problem): the ``B.SETTINGS_CRITERIA`` from the project's
    template marker and solver settings, or None with the problem named."""
    marker, problem = _marker(project_dir)
    if marker is None:
        return None, f"{problem}, so the study basis cannot read its settings"
    config, problem = _solver_config(project_dir)
    if config is None:
        return None, f"{problem}, so the study basis cannot read its settings"
    try:
        return B.validate_settings(B.settings_criteria(marker, config)), None
    except B.BasisError as exc:
        return None, f"{exc}, so the study basis cannot read its settings"


def _basis_of(project_dir, stored: Any) -> tuple[dict | None, str | None, bool]:
    """(basis, problem, is_default) of a stored study-chain value: the stored
    basis validated, or the template's default when none is stored. A stored
    basis that does not validate is None with the problem naming the criterion
    and field; it never reads as the default."""
    if isinstance(stored, Mapping) and BASIS_KEY in stored:
        try:
            basis = B.validate(stored[BASIS_KEY])
        except B.BasisError as exc:
            return None, f"the stored study basis is invalid: {exc}", False
        # DC 40b (owner option (a)): the settings' criteria are read live, never the stored copy.
        live, problem = _live_settings(project_dir)
        if live is None:
            return None, problem, False
        return B.with_settings(basis, live), None, False
    marker, problem = _marker(project_dir)
    if marker is None:
        return None, f"{problem}, so the default study basis cannot be built", True
    config, problem = _solver_config(project_dir)
    if config is None:
        return None, f"{problem}, so the default study basis cannot be built", True
    # GRID-04 (GK A G4-4): the frequency band follows the project's grid code only when the user has set
    # one. Unlike the other readers it does not fall back to the campus study's last run: with none set it
    # stays FREQUENCY_PROFILE, so a project without the setting keeps its basis byte for byte.
    from services import grid_code_setting

    frequency = {}
    try:
        set_code = grid_code_setting.stored_dir(project_dir)
    except grid_code_setting.SettingUnreadable as exc:
        return None, f"{exc} The default study basis cannot be built until then.", True
    if set_code is not None:
        from services import campus_electrical_service as ce

        if not ce.CAMPUS_AVAILABLE:  # resolve_dir would raise require_engine's 503
            return (
                None,
                "the grid-code profiles need gridspine, which this build does not have",
                True,
            )
        code = grid_code_setting.resolve_dir(project_dir)
        if code["missing"]:
            return (
                None,
                (
                    f"the project's grid code {code['id']} is not found, so the default study "
                    "basis cannot be built"
                ),
                True,
            )
        frequency = {
            "frequency_profile": code["id"],
            "profile_dirs": grid_code_setting.profile_dirs(project_dir),
        }
    try:
        return B.default_basis(marker, config, **frequency), None, True
    except B.BasisError as exc:
        return None, f"{exc}, so the default study basis cannot be built", True


def _overridden(project_dir, basis: dict | None, is_default: bool) -> dict:
    """The criteria of a stored ``basis`` that differ from the template
    default (value, rule, unit, source, cite or note), each with the default's
    criterion, so a view can show the source per criterion and what a change
    departs from. The settings' criteria are never listed (they are read
    live); none when the default cannot be built."""
    if basis is None or is_default:
        return {}
    default, _, _ = _basis_of(project_dir, None)
    if default is None:
        return {}
    return {
        cid: default["criteria"][cid]
        for cid, c in sorted(basis["criteria"].items())
        if cid not in B.SETTINGS_CRITERIA and c != default["criteria"].get(cid)
    }


def _basis_view(project_dir, basis, problem, is_default) -> dict:
    """The basis as GET reads it; ``overridden`` lists the changed criteria
    and ``defaults`` holds the template default of each."""
    defaults = _overridden(project_dir, basis, is_default)
    return {
        "basis": basis,
        "default": is_default,
        "problem": problem,
        "overridden": list(defaults),
        "defaults": defaults,
    }


def study_basis(project_dir) -> dict:
    """``{"basis", "default", "problem", "overridden"}``: the project's study
    basis (the template default when none is stored), or None with the problem
    named; ``overridden`` lists the criteria that differ from the default."""
    stored, problem = project_meta.read_key_checked(project_dir, META_KEY)
    if problem is None:
        problem = _parse(stored)[2]
    if problem is not None:
        return _basis_view(project_dir, None, problem, False)
    basis, problem, default = _basis_of(project_dir, stored)
    return _basis_view(project_dir, basis, problem, default)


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


def stored_state(project_dir) -> str:
    """``"none"`` when nothing is stored, ``"unreadable"`` when the store
    cannot be read, else ``"readable"``: one metadata read, no network
    probe (``chain_state``'s ``started`` and ``readable``)."""
    stored, problem = project_meta.read_key_checked(project_dir, META_KEY)
    if stored is None and problem is None:
        return "none"
    if problem is not None or _parse(stored)[2] is not None:
        return "unreadable"
    return "readable"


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
    if problem:
        basis, basis_problem, basis_default = None, None, False
    else:
        basis, basis_problem, basis_default = _basis_of(project_dir, stored)
    stages = R.evaluate(
        records,
        ledger,
        network_fingerprint=probe.fingerprint,
        network_match=probe.matching,
        attempts=attempts,
        store_problem=problem,
        basis=basis,
    )
    if problem:
        problems = [problem]
    else:
        problems = [ledger_problem] if ledger_problem else []
        # A default basis that cannot be built for want of the marker is the
        # marker's problem, already named.
        if basis_problem and not (basis_default and ledger_problem):
            problems.append(basis_problem)
        problems += [f"{s['stage']}: {s['problem']}" for s in stages if s["problem"]]
    return {
        "schema_version": R.SCHEMA_VERSION,
        "started": stored is not None or problem is not None,
        "readable": problem is None,
        "problems": problems,
        "network": {"compared": probe.fingerprint is not None, "note": probe.note},
        "ledger": {"compared": ledger is not None, "note": ledger_problem},
        "basis": _basis_view(project_dir, basis, basis_problem, basis_default),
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
        change(records, attempts, stored)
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
    criteria: Iterable[str] = (),
) -> dict:
    """Write ``stage``'s record on its success (done, or skipped with a
    reason), pinned to the ledger rows, the network and the upstream records
    as they are now, and clear its attempt. Other stages' entries are kept as
    stored; ``evaluate`` marks the downstream ones out of date. A stage that
    reads the network pins ``current_network_fingerprint``. An upstream stage
    with no valid record is left out of the pins, so a stage recorded before
    its upstream reads out of date until the upstream runs and it runs again.
    A stage that pins ledger rows while the template marker cannot be read
    is refused (StudyChainStoreError): it has nothing true to pin.
    ``criteria`` are the study-basis criteria the stage judged: they are
    pinned from the basis as stored at write time, under the metadata lock
    (the template default when none is stored); a basis that cannot be read
    refuses the write."""
    ledger_keys = list(ledger_keys)
    ledger, ledger_problem = _ledger(project_dir)
    if ledger is None and ledger_keys:
        raise StudyChainStoreError(f"{ledger_problem}; nothing recorded")
    artefacts, assumptions, constraints_out, criteria = (
        list(artefacts),
        list(assumptions),
        list(constraints_out),
        list(criteria),
    )

    def change(records: dict, attempts: dict, stored: Any) -> None:
        basis = None
        if criteria:
            basis, problem, _ = _basis_of(project_dir, stored)
            if basis is None:
                raise StudyChainStoreError(f"{problem}; nothing recorded")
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
            basis=basis,
            criteria=criteria,
        )
        attempts.pop(stage, None)

    return _write(project_dir, stage, change)["records"][stage]


def mark_attempt(
    project_dir, stage: str, status: str, *, reason: str | None = None
) -> dict:
    """Mark ``stage`` running, or failed with a reason. Its last successful
    record, artefacts included, is kept (STAMP-AT-SUCCESS-1)."""
    attempt = R.build_attempt(status, reason=reason)

    def change(records: dict, attempts: dict, stored: Any) -> None:
        attempts[stage] = attempt

    _write(project_dir, stage, change)
    return attempt


def _write_basis(project_dir, fn) -> dict:
    """Set the stored basis to ``fn(current basis)``, validated, under the
    metadata lock. Records and attempts are kept as stored."""

    def write(stored: Any) -> dict:
        _, _, problem = _parse(stored)
        if problem:
            raise StudyChainStoreError(f"{problem}; not overwritten")
        basis = B.validate(fn(stored))
        return {
            **(stored or {}),
            "schema_version": R.SCHEMA_VERSION,
            "records": (stored or {}).get("records", {}),
            BASIS_KEY: basis,
        }

    return project_meta.update_key(project_dir, META_KEY, write)[BASIS_KEY]


def store_basis(project_dir, basis: Mapping) -> dict:
    """Store ``basis`` whole (BasisError when it does not validate, nothing
    written). It replaces a stored basis that does not validate too."""
    B.validate(basis)
    return _write_basis(project_dir, lambda stored: basis)


def override_criterion(project_dir, cid: str, value: Any, note: str) -> dict:
    """Set criterion ``cid`` to ``value`` as a user choice (``basis.override``:
    unit and pass rule stay, the result validates) on the current basis, the
    template default when none is stored. A stored basis that cannot be read
    is refused (StudyChainStoreError), never replaced by the default."""

    def fn(stored: Any) -> dict:
        current, problem, _ = _basis_of(project_dir, stored)
        if current is None:
            raise StudyChainStoreError(f"{problem}; not overwritten")
        return B.override(current, cid, value, note)

    return _write_basis(project_dir, fn)


class _Unchanged(Exception):
    """Raised inside a basis write to leave metadata.json as it is."""

    def __init__(self, basis: dict):
        super().__init__("unchanged")
        self.basis = basis


def reset_criterion(project_dir, cid: str) -> dict:
    """Put criterion ``cid`` back to the template default (``basis.reset``),
    read and written under the metadata lock. A criterion already at its
    default (never overridden, or a cited code left as it is) is a no-op that
    writes no bytes. A stored basis, or a default, that cannot be read is
    refused (StudyChainStoreError) and nothing is stored."""

    def fn(stored: Any) -> dict:
        current, problem, _ = _basis_of(project_dir, stored)
        if current is None:
            raise StudyChainStoreError(f"{problem}; not overwritten")
        default, problem, _ = _basis_of(project_dir, None)
        if default is None:
            raise StudyChainStoreError(f"{problem}; not overwritten")
        out = B.reset(current, default, cid)
        if out == current:
            raise _Unchanged(current)
        return out

    try:
        return _write_basis(project_dir, fn)
    except _Unchanged as same:
        return same.basis


def set_boundary(project_dir, boundary: Mapping, note: str) -> dict:
    """Replace the system boundary on the current basis (the template default
    when none is stored, the settings' criteria read live), validated, in one
    write under the metadata lock. A stored basis that cannot be read is
    refused (StudyChainStoreError), never replaced by the default."""

    if not (isinstance(note, str) and note.strip()):
        # Refused before the store is read; with_boundary words it the same.
        raise B.BasisError("the boundary: a change says why (note)")

    def fn(stored: Any) -> dict:
        current, problem, _ = _basis_of(project_dir, stored)
        if current is None:
            raise StudyChainStoreError(f"{problem}; not overwritten")
        return B.with_boundary(current, boundary, note)

    return _write_basis(project_dir, fn)
