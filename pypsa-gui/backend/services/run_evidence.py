"""Immutable run evidence (live-voice issue 06, first slice).

Each run is one directory under ``<project>/run_evidence/<run_id>/``:

* ``running.json`` — optional marker written by ``start_run``.
* ``sections/<name>.json`` — bounded result artifacts, published first.
* ``manifest.json`` — the terminal record, published LAST and atomically, then
  never rewritten. Its presence is what makes a run terminal; a crash before it
  leaves at most a ``running.json`` marker and orphan sections, never a manifest
  that references missing bytes.

A manifest records identifiers, mode, fingerprint, timestamps, software-computed
metrics (value + unit) and a SHA-256 per section artifact. Reads re-verify the
artifact hash, so an old run whose artifacts were pruned, lost or altered gets a
typed ``evidence_unavailable`` for THAT run id; no reader ever falls back to the
newest run. The model supplies run ids and section names only — never paths.

Authority is the active project resolved through the project ACL on every read
(``_authority``), the same pattern as ``assistant_tasks`` / ``durable_conversation``.
A background publish (study watcher, report job) writes only into the project
bound when its run STARTED (the start token); it never resolves one late.
``compare_project_runs`` computes deltas in software from recorded metrics only.
Two runs are comparable only when both completed, share a mode, and share an input
fingerprint (or the caller opts in with ``allow_input_changes``); otherwise the
answer is ``comparable: false`` with reasons and no deltas.

Completion wiring:

* Foreground ``run_simulation`` / ``run_ac_pf_stage`` — harness handoff +
  detached solver monitor (``start_foreground_run`` / ``publish_foreground_run``).
* Solve-queue / GridSpine — ``start_queue_run`` on claim, ``publish_queue_run``
  on terminal finish.
* Adequacy/study mesh — watcher started from ``_publish_study``.
* Report jobs — ``_set`` / mapping terminal updates call ``publish_report_run``.

Conversational refs / result UI: see ``discuss_project_run`` (chat_tools) and
``durable_conversation.set_discussed_run``.
"""
from __future__ import annotations

import contextvars
import copy
import hashlib
import hmac
import json
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from services.not_kept import NOT_KEPT, OVER_SECTION_CAP, SECTION_CAP_KB, why as _not_kept_why
from services.pypsa_service import PyPSAService

MANIFEST_VERSION = 1
MAX_SECTION_BYTES = 16 * 1024
# LC-03 slice 2: a section that could not be kept is stored as a typed stub,
# {'status': NOT_KEPT, 'reason': ..., 'bytes': ...}. It verifies like any
# section, and every read treats it as absent with its reason, never as data.
assert MAX_SECTION_BYTES == SECTION_CAP_KB * 1024
_STUB_KEYS = frozenset({'status', 'reason', 'bytes'})
_STUB_MAX_BYTES = 256
MAX_RUNS_WITH_ARTIFACTS = 20
MAX_MANIFESTS = 200
DEFAULT_LIMIT = 10
MAX_LIMIT = 50
TERMINAL_STATUSES = frozenset({'completed', 'failed', 'interrupted'})
# Live-voice 24: one investment-case sensitivity step the chat queued
# (`services.ic_sensitivity.queue_step`). Its NPV/IRR are the step's, never
# the base case's; the panel's ten-step chain records no run evidence.
IC_SENSITIVITY_STEP_KIND = 'ic_sensitivity_step'
STATUSES = TERMINAL_STATUSES | {'running'}

_LOCK = threading.RLock()
# Runs this process started and has not yet published; changed only under
# _LOCK. A running marker outside it was left by a process that exited
# (restart, crash): it reads as interrupted.
_LIVE: set[tuple[str, str]] = set()
_RUN_ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$')
_SECTION = re.compile(r'^[a-z][a-z0-9_]{0,31}$')
_METRIC = re.compile(r'^[A-Za-z][A-Za-z0-9_.-]{0,63}$')


def _refuse(kind: str, message: str, status: int = 409, **extra: Any) -> None:
    detail = {'error_kind': kind, 'message': message}
    detail.update(extra)
    raise HTTPException(status, detail)


# LC03-ACCESS-1: a run-evidence read with no project bound. Access loss clears
# the session's project pointer, so the server cannot tell lost access from a
# project never opened; the words cover both without claiming either.
NO_PROJECT_OPEN = ("No project is open for you now, so this run's kept results are not shown. "
                   "If the project was closed elsewhere or your access was removed, open it "
                   "again from Projects.")


def _authority() -> tuple[Path, str, str]:
    from services import chat_tools, project_registry

    ctx = PyPSAService.get_active_context()
    if not ctx.loaded_project or not ctx.project_uuid:
        _refuse('run_project_required', NO_PROJECT_OPEN)
    with chat_tools._acting() as (db, user):
        try:
            project = project_registry.resolve_project(db, user, ctx.project_uuid)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            # Rechecked on every read, navigation and download: access lost since
            # the run refuses here. Deleted and revoked read the same, as the 404 does.
            _refuse('project_unavailable',
                    'This project is not available to you: your access was removed or the '
                    'project was deleted. Its runs and their kept results are not shown.', 404)
        return project_registry.project_dir(project), str(project.id), str(user.id)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json_bytes(value: Any) -> bytes:
    try:
        return json.dumps(value, allow_nan=False, sort_keys=True).encode('utf-8')
    except (TypeError, ValueError):
        _refuse('invalid_run_evidence', 'Run evidence must be finite, JSON-serialisable values.', 422)
    raise AssertionError  # pragma: no cover


def not_kept_stub(reason: str, size: int | None = None) -> dict:
    """The stub stored for a section that was not kept: why, and its size when
    that was the reason (OVER_SECTION_CAP)."""
    return {'status': NOT_KEPT, 'reason': reason, 'bytes': size}


def _stub(blob: bytes | None) -> dict | None:
    """The not_kept stub a verified section holds, else None (it holds data)."""
    if blob is None or len(blob) > _STUB_MAX_BYTES:
        return None
    try:
        data = json.loads(blob)
    except ValueError:
        return None
    if (isinstance(data, dict) and set(data) == _STUB_KEYS and data['status'] == NOT_KEPT
            and isinstance(data['reason'], str)):
        return data
    return None


def _valid_run_id(run_id: Any) -> bool:
    return isinstance(run_id, str) and _RUN_ID.fullmatch(run_id) is not None


def _run_dir(root: Path, run_id: str) -> Path:
    if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
        _refuse('invalid_run_evidence', 'Invalid run id.', 422)
    return _evidence_path(root, run_id)


def _evidence_path(root: Path, *parts: str) -> Path:
    """Resolve every read/write below the owned project's evidence directory.

    Grammar checks alone do not stop an on-disk symlink (including a symlinked
    manifest or sections directory). Check the resolved path, not its spelling.
    """
    project = os.path.realpath(root)
    base = os.path.realpath(os.path.join(project, 'run_evidence'))
    path = os.path.realpath(os.path.join(base, *parts))
    # Include the separator: /project-other is not a child of /project.
    # Normalize first, then check the same value that reaches the file API.
    if not base.startswith(project + os.sep) or not path.startswith(base + os.sep):
        raise HTTPException(422, {'error_kind': 'invalid_run_evidence',
                                 'message': 'Evidence path leaves the owned project.'})
    return Path(path)


def _live_key(root: Path, run_id: str) -> tuple[str, str]:
    return (str(Path(root).resolve()), run_id)


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with temp.open('wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _check_metrics(metrics: dict | None) -> dict:
    out: dict[str, dict] = {}
    for name, entry in (metrics or {}).items():
        if (not isinstance(name, str) or not _METRIC.fullmatch(name)
                or not isinstance(entry, dict) or set(entry) != {'value', 'unit'}
                or isinstance(entry['value'], bool)
                or not isinstance(entry['value'], (int, float))
                or not isinstance(entry['unit'], str)):
            _refuse('invalid_run_evidence',
                    'Each metric must be {"value": number, "unit": string}.', 422)
        out[name] = {'value': entry['value'], 'unit': entry['unit']}
    _json_bytes(out)
    return out


def _header(*, project_id: str, run_id: str, kind: str, started_at: str | None,
            mode: str | None, fingerprint: str | None, job_id: str | None,
            unsaved_inputs: bool, warnings: list[str] | None, actor_id: str | None) -> dict:
    if not _valid_run_id(run_id):
        _refuse('invalid_run_evidence', 'run_id must be 1-64 letters, digits, "_" or "-".', 422)
    if not isinstance(kind, str) or not kind:
        _refuse('invalid_run_evidence', 'kind is required.', 422)
    return {
        'version': MANIFEST_VERSION,
        'run_id': run_id,
        'project_id': project_id,
        'actor_id': actor_id,
        'kind': kind,
        'job_id': job_id,
        'mode': mode,
        'fingerprint': fingerprint,
        'unsaved_inputs': bool(unsaved_inputs),
        'warnings': [str(w) for w in (warnings or [])][:20],
        'started_at': started_at or _now(),
    }


def start_run(root: Path, project_id: str, *, run_id: str, kind: str,
              started_at: str | None = None, mode: str | None = None,
              fingerprint: str | None = None, job_id: str | None = None,
              unsaved_inputs: bool = False, warnings: list[str] | None = None,
              actor_id: str | None = None) -> dict:
    """Record that a run is in flight. A terminal manifest always wins over this marker."""
    marker = _header(project_id=project_id, run_id=run_id, kind=kind, started_at=started_at,
                     mode=mode, fingerprint=fingerprint, job_id=job_id,
                     unsaved_inputs=unsaved_inputs, warnings=warnings, actor_id=actor_id)
    marker['status'] = 'running'
    with _LOCK:
        _run_dir(root, run_id)
        if _evidence_path(root, run_id, 'manifest.json').exists():
            _refuse('run_already_finalized', 'This run already has a terminal manifest.',
                    run_id=run_id)
        # Live before the marker exists, so no read sees this run as orphaned.
        _LIVE.add(_live_key(root, run_id))
        try:
            _atomic_write(_evidence_path(root, run_id, 'running.json'), _json_bytes(marker))
        except BaseException:
            _LIVE.discard(_live_key(root, run_id))
            raise
    return copy.deepcopy(marker)


def publish_run(root: Path, project_id: str, *, run_id: str, kind: str, status: str,
                finished_at: str | None = None, started_at: str | None = None,
                mode: str | None = None, fingerprint: str | None = None,
                job_id: str | None = None, unsaved_inputs: bool = False,
                warnings: list[str] | None = None, actor_id: str | None = None,
                metrics: dict | None = None, sections: dict[str, Any] | None = None,
                error: dict | None = None) -> dict:
    """Publish the immutable terminal manifest (sections first, manifest last).

    A repeat with identical content returns the stored manifest; a repeat that
    differs is refused with ``run_already_finalized`` and nothing is changed.
    """
    if status not in TERMINAL_STATUSES:
        _refuse('invalid_run_evidence', f'status must be one of {sorted(TERMINAL_STATUSES)}.', 422)
    manifest = _header(project_id=project_id, run_id=run_id, kind=kind, started_at=started_at,
                       mode=mode, fingerprint=fingerprint, job_id=job_id,
                       unsaved_inputs=unsaved_inputs, warnings=warnings, actor_id=actor_id)
    manifest['status'] = status
    manifest['finished_at'] = finished_at or _now()
    manifest['metrics'] = _check_metrics(metrics)
    manifest['error'] = copy.deepcopy(error) if error else None
    _json_bytes(manifest['error'])

    blobs: dict[str, bytes] = {}
    refs: dict[str, dict] = {}
    for name, payload in (sections or {}).items():
        if not isinstance(name, str) or not _SECTION.fullmatch(name):
            _refuse('invalid_run_evidence', 'Section names are lowercase snake_case.', 422)
        blob = _json_bytes(payload)
        if len(blob) > MAX_SECTION_BYTES:
            _refuse('evidence_too_large',
                    f'Section {name!r} exceeds {MAX_SECTION_BYTES} bytes.', 413,
                    section=name)
        blobs[name] = blob
        refs[name] = {'sha256': hashlib.sha256(blob).hexdigest(), 'bytes': len(blob)}
    manifest['sections'] = refs

    with _LOCK:
        _run_dir(root, run_id)
        manifest_path = _evidence_path(root, run_id, 'manifest.json')
        marker_path = _evidence_path(root, run_id, 'running.json')
        section_paths = {name: _evidence_path(root, run_id, 'sections', name + '.json')
                         for name in blobs}
        existing = _read_manifest_file(manifest_path)
        if existing is not None:
            if _same_completion(existing, manifest, started_at, finished_at):
                return existing
            _refuse('run_already_finalized',
                    'This run already has a different terminal manifest; manifests are immutable.',
                    run_id=run_id)
        marker = _read_json(marker_path)
        if marker and not started_at:
            manifest['started_at'] = marker.get('started_at', manifest['started_at'])
        for name, blob in blobs.items():
            _atomic_write(section_paths[name], blob)
        _atomic_write(manifest_path, _json_bytes(_sealed(manifest)))
        marker_path.unlink(missing_ok=True)
        _LIVE.discard(_live_key(root, run_id))
        _enforce_retention(root)
    return copy.deepcopy(manifest)


RUN_MAC_DOMAIN = b'pypsa-gui run-manifest/1'


def _manifest_mac(manifest: dict) -> str:
    """HMAC under the server key (SECRET_KEY and the install key, the run
    domain), bound to the run's project and id, so a manifest written without
    the key, or copied to another run or project, never verifies."""
    from services import assurance_records as records

    body = {k: v for k, v in manifest.items() if k != 'mac'}
    message = records._canonical({'domain': RUN_MAC_DOMAIN.decode(),
                                  'project_id': body.get('project_id'),
                                  'run_id': body.get('run_id'), 'manifest': body})
    return hmac.new(records.server_key(RUN_MAC_DOMAIN), message, hashlib.sha256).hexdigest()


def _sealed(manifest: dict) -> dict:
    """The manifest as written: with its MAC, or without one (never checkable,
    still history) when the server key cannot be read."""
    try:
        return {**manifest, 'mac': _manifest_mac(manifest)}
    except (OSError, ValueError):
        import logging
        logging.getLogger(__name__).exception('run manifest %s published unsealed',
                                              manifest.get('run_id'))
        return manifest


def _seal_verifies(manifest: dict, mac: Any) -> bool:
    try:
        return isinstance(mac, str) and hmac.compare_digest(_manifest_mac(manifest), mac)
    except (OSError, ValueError, TypeError):
        return False


def _same_completion(existing: dict, new: dict, started_at: str | None,
                     finished_at: str | None) -> bool:
    keys = ['project_id', 'kind', 'status', 'mode', 'fingerprint', 'job_id',
            'unsaved_inputs', 'metrics', 'error', 'sections']
    if started_at:
        keys.append('started_at')
    if finished_at:
        keys.append('finished_at')
    return all(existing.get(k) == new.get(k) for k in keys)


def _read_json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _read_manifest_file(path: Path, sealed: bool = False) -> dict | None:
    """A manifest as every reader has always seen it; its MAC only when
    ``sealed`` (checked_run_manifest alone verifies it)."""
    record = _read_json(path)
    if record is not None and not sealed:
        record.pop('mac', None)
    return record


def _load_run(root: Path, project_id: str, run_id: str, sealed: bool = False) -> dict | None:
    """Manifest (terminal) or running marker for THIS project; None otherwise."""
    if not _valid_run_id(run_id):
        return None
    try:
        manifest = _evidence_path(root, run_id, 'manifest.json')
        marker = _evidence_path(root, run_id, 'running.json')
    except (HTTPException, OSError, RuntimeError):
        return None
    record = _read_manifest_file(manifest, sealed) or _read_json(marker)
    if record is None or record.get('project_id') != project_id or record.get('run_id') != run_id:
        return None
    if record.get('status') == 'running' and _live_key(root, run_id) not in _LIVE:
        return _orphaned(record)
    return record


def _orphaned(marker: dict) -> dict:
    """A marker no live process will publish: interrupted, with no evidence. Read-only."""
    record = copy.deepcopy(marker)
    record['status'] = 'interrupted'
    record['finished_at'] = None
    record['warnings'] = [*(record.get('warnings') or []), 'process_exited']
    return record


def _section_state(root: Path, record: dict, name: str) -> tuple[bytes | None, str | None]:
    """(bytes, None) when the artifact verifies, else (None, reason)."""
    # A manifest can have been altered since publication. Do not trust its
    # section keys or run id as filesystem components, even for a summary read.
    if (not isinstance(name, str) or not _SECTION.fullmatch(name)
            or not _valid_run_id(record.get('run_id'))):
        return None, 'artifact_corrupt'
    ref = (record.get('sections') or {}).get(name)
    if ref is None:
        return None, 'section_not_recorded'
    if not isinstance(ref, dict):
        return None, 'artifact_corrupt'
    try:
        path = _evidence_path(root, record['run_id'], 'sections', name + '.json')
        blob = path.read_bytes()
    except (HTTPException, OSError, RuntimeError):
        return None, 'artifact_missing'
    if hashlib.sha256(blob).hexdigest() != ref.get('sha256') or len(blob) != ref.get('bytes'):
        return None, 'artifact_corrupt'
    return blob, None


def _section_entry(root: Path, record: dict, name: str) -> dict:
    """One section as a run's listing names it; a stub is unavailable with its reason."""
    blob, reason = _section_state(root, record, name)
    stub = _stub(blob)
    if stub is not None:
        return {'name': name, 'available': False, 'status': NOT_KEPT, 'reason': stub['reason']}
    return {'name': name, 'available': reason is None}


def _evidence_available(root: Path, record: dict) -> bool:
    # Integrity: every recorded section verifies. A stub verifies (it is absent
    # by design, not missing or corrupt), so it does not make a run unavailable.
    names = list((record.get('sections') or {}))
    return bool(names) and all(_section_state(root, record, n)[1] is None for n in names)


def _all_records(root: Path, project_id: str) -> list[dict]:
    base = root / 'run_evidence'
    records = []
    if not base.is_dir():
        return records
    for child in base.iterdir():
        if child.is_dir():
            record = _load_run(root, project_id, child.name)
            if record is not None:
                records.append(record)
    records.sort(key=lambda r: (r.get('started_at') or '', r['run_id']), reverse=True)
    return records


def _enforce_retention(root: Path) -> None:
    base = root / 'run_evidence'
    entries = []
    for child in base.iterdir():
        if not child.is_dir():
            continue
        path = child / 'manifest.json'
        record = _read_manifest_file(path)
        if record is None and _live_key(root, child.name) not in _LIVE:
            path = child / 'running.json'  # orphaned marker
            record = _read_json(path)
        if record is not None:
            entries.append((_started_key(record, path), child.name, child))
    entries.sort(reverse=True)
    for _, _, child in entries[MAX_MANIFESTS:]:
        shutil.rmtree(child, ignore_errors=True)
    for _, _, child in entries[MAX_RUNS_WITH_ARTIFACTS:MAX_MANIFESTS]:
        shutil.rmtree(child / 'sections', ignore_errors=True)


def _started_key(record: dict, path: Path) -> datetime:
    """started_at for retention order; the file's mtime when it is missing or unparsable."""
    try:
        started = datetime.fromisoformat(record['started_at'])
        return started if started.tzinfo else started.replace(tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError):
        try:
            return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        except OSError:
            return datetime.min.replace(tzinfo=timezone.utc)


def _summary(root: Path, record: dict) -> dict:
    return {
        'run_id': record['run_id'],
        'kind': record.get('kind'),
        'status': record['status'],
        'started_at': record.get('started_at'),
        'finished_at': record.get('finished_at'),
        'mode': record.get('mode'),
        'fingerprint': record.get('fingerprint'),
        'job_id': record.get('job_id'),
        'unsaved_inputs': bool(record.get('unsaved_inputs')),
        'evidence_available': _evidence_available(root, record),
    }


def list_project_runs(limit: int = DEFAULT_LIMIT, offset: int = 0, status: str | None = None) -> dict:
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        _refuse('invalid_run_limit', f'Choose a run limit of 1-{MAX_LIMIT}.', 422)
    if type(offset) is not int or offset < 0:
        _refuse('invalid_run_offset', 'offset must be a non-negative integer.', 422)
    if status is not None and status not in STATUSES:
        _refuse('invalid_run_status', f'status must be one of {sorted(STATUSES)}.', 422)
    root, project_id, _owner = _authority()
    with _LOCK:
        records = _all_records(root, project_id)
        if status is not None:
            records = [r for r in records if r['status'] == status]
        page = records[offset:offset + limit]
        return {
            'items': [_summary(root, r) for r in page],
            'total_count': len(records),
            'limit': limit,
            'offset': offset,
            'has_more': offset + len(page) < len(records),
            'note': 'Most recent first, scoped to the active project. Use get_run_evidence with a run_id for detail.',
        }


def get_run_evidence(run_id: str, section: str | None = None) -> dict:
    if section is not None and (not isinstance(section, str) or not _SECTION.fullmatch(section)):
        _refuse('invalid_run_section', 'section must be a lowercase snake_case name.', 422)
    root, project_id, _owner = _authority()
    with _LOCK:
        record = _load_run(root, project_id, run_id)
        if record is None:
            _refuse('run_not_found', 'Run not found in this project.', 404)
        out = _summary(root, record)
        out['warnings'] = list(record.get('warnings') or [])
        out['metrics'] = copy.deepcopy(record.get('metrics') or {})
        out['error'] = copy.deepcopy(record.get('error'))
        declared = list((record.get('sections') or {}))
        if section is None:
            out['sections'] = [_section_entry(root, record, n) for n in declared]
            return out
        if record['status'] == 'running':
            _refuse('evidence_unavailable', 'This run has not finished.', run_id=run_id,
                    section=section, reason='run_not_finished', run_status='running')
        blob, reason = _section_state(root, record, section)
        stub = _stub(blob)
        if reason is not None or stub is not None:
            extra = ({} if stub is None else
                     {'section_status': NOT_KEPT, 'section_bytes': stub['bytes']})
            message = ('The requested evidence is not available for this run.' if stub is None
                       else f'This run kept no {section}: {_not_kept_why(stub["reason"])}.')
            _refuse('evidence_unavailable', message,
                    run_id=run_id, section=section,
                    reason=reason if stub is None else stub['reason'],
                    run_status=record['status'], **extra,
                    available_sections=[n for n in declared
                                        if _section_entry(root, record, n)['available']])
        out['section'] = section
        out['data'] = json.loads(blob)
        return out


EXPORT_MEDIA_TYPE = 'application/json'


def export_bytes(run_id: str, section: str | None = None) -> tuple[bytes, str]:
    """One run's kept evidence as the exported file: (bytes, file name).

    The one serialiser behind both downloads of a past run, the assistant's
    `export_run_evidence` and the Exports chooser's
    `GET /api/results/run-evidence.json`, so the two files are byte-equal
    (LC-03 past-run parity). Reads, and refuses, exactly as `get_run_evidence`.
    """
    evidence = get_run_evidence(run_id, section=section)
    filename = f'run_{run_id}_{section}.json' if section else f'run_{run_id}.json'
    return json.dumps(evidence, allow_nan=False, sort_keys=True, indent=2).encode('utf-8'), filename


def checked_run_manifest(run_id: Any) -> tuple[str, dict | None, str]:
    """(project id, manifest, status) for a checked answer about one run.

    The manifest is returned only for a well-formed completed run of the
    active project whose recorded sections all verify and whose manifest
    carries this server's MAC; otherwise None with the run's status
    ('not_found' when there is no such run, 'corrupt' when its manifest is
    malformed, 'unverified' when a section or the MAC fails to verify).
    The manifest comes back without its MAC, as every other read shows it.
    Raises like every run read when there is no active project.
    """
    root, project_id, _owner = _authority()
    with _LOCK:
        return (project_id, *_checked_manifest(root, project_id, run_id))


_PF_COUNTS = ('ac_pf_converged_count', 'ac_pf_total_snapshots')
# The outcome a run recording fewer converged snapshots than it ran is named
# by; a run's key results warn with it as their reason code (AA-25).
PARTLY_CONVERGED = 'partly_converged'


def _pf_counts(record: dict) -> list[Any]:
    """[converged, total] as recorded in snapshots; None where not."""
    entries = [record['metrics'].get(key) for key in _PF_COUNTS]
    return [
        e.get('value') if isinstance(e, dict) and e.get('unit') == 'snapshots' else None
        for e in entries
    ]


def _convergence(record: dict) -> str | None:
    """Why a completed run's numbers cannot be checked for convergence, else None.

    An AC power flow is sealed "completed" even when only some snapshots
    converged: a run recording fewer converged snapshots than it ran is
    'partly_converged (k of n snapshots converged)'. An AC power-flow run must
    record both counts as integers in snapshots with 0 < converged == total;
    otherwise it is 'not_known_to_have_converged', as is any run recording one
    count or a malformed pair. Missing validity is never read as converged.
    """
    entries = [record['metrics'].get(key) for key in _PF_COUNTS]
    values = _pf_counts(record)
    known = all(type(v) is int for v in values)
    if known and 0 <= values[0] < values[1]:
        return f'{PARTLY_CONVERGED} ({values[0]} of {values[1]} snapshots converged)'
    if known and 0 < values[0] == values[1]:
        return None
    if record.get('kind') == 'ac_pf' or any(e is not None for e in entries):
        return 'not_known_to_have_converged'
    return None


def _checked_manifest(root: Path, project_id: str, run_id: Any) -> tuple[dict | None, str]:
    """(manifest, status) as checked_run_manifest gives them; call under _LOCK."""
    record, status = _verified_manifest(root, project_id, run_id)
    if record is None:
        return None, status
    # After the MAC, so the reason a user reads comes only from a sealed run.
    convergence = _convergence(record)
    if convergence is not None:
        return None, convergence
    return record, 'completed'


def _verified_manifest(root: Path, project_id: str, run_id: Any) -> tuple[dict | None, str]:
    """(manifest, 'completed') for a well-formed completed run whose sections
    and MAC verify, whatever its convergence; else (None, status)."""
    record = _load_run(root, project_id, run_id, sealed=True)
    if record is None:
        return None, 'not_found'
    mac = record.pop('mac', None)
    status = record.get('status')
    if status != 'completed':
        known = isinstance(status, str) and status in STATUSES
        return None, status if known else 'corrupt'
    if (not isinstance(record.get('metrics'), dict)
            or not isinstance(record.get('sections') or {}, dict)
            or not isinstance(record.get('finished_at'), str)):
        return None, 'corrupt'
    if any(_section_state(root, record, name)[1] is not None
           for name in list(record.get('sections') or {})):
        return None, 'unverified'
    # Last, so a malformed or unfinished run keeps naming its status.
    if not _seal_verifies(record, mac):
        return None, 'unverified'
    return copy.deepcopy(record), 'completed'


# AA-25: the snapshots a partly converged AC power flow left out, sealed as a
# section beside the counts, so a checked answer can name them (AA-13's
# required warning slot).
AC_PF_CONVERGENCE_SECTION = 'ac_pf_convergence'
# The widest label written: a timestep's ISO form with its UTC offset
# (`ac_pf_service._iso`); a wider one is not sealed.
LABEL_WIDTH = len('2030-01-01T00:00:00+00:00')
# The labels one section holds within MAX_SECTION_BYTES (the binding budget:
# the evidence and answer records hold them once each, well inside save()'s
# 128 KiB), at LABEL_WIDTH plus quotes and the ", " separator. A run leaving
# out more is not sealed with them, and its checked read is refused as
# TOO_MANY_EXCLUDED, never truncated.
_SECTION_OVERHEAD = len(_json_bytes({'converged': 10 ** 12, 'excluded': [], 'total': 10 ** 12}))
EXCLUDED_LABELS_PER_SECTION = (MAX_SECTION_BYTES - _SECTION_OVERHEAD) // (LABEL_WIDTH + 4)
TOO_MANY_EXCLUDED = 'too_many_excluded_snapshots'


def _valid_excluded(converged: Any, total: Any, excluded: Any) -> list[str] | None:
    """The excluded labels when they name exactly total - converged distinct
    snapshots of a partly converged run, else None."""
    if (type(converged) is not int or type(total) is not int
            or not 0 <= converged < total or not isinstance(excluded, list)
            or len(excluded) != total - converged
            or len(excluded) > EXCLUDED_LABELS_PER_SECTION
            or not all(isinstance(s, str) and 0 < len(s) <= LABEL_WIDTH for s in excluded)
            or len(set(excluded)) != len(excluded)):
        return None
    return list(excluded)


def ac_pf_convergence_section(state: dict, snapshots: Any) -> dict | None:
    """The `ac_pf_convergence` section for a partly converged AC power flow:
    its counts and the labels (timestep ISO, as AC branch loading names them)
    of the snapshots that did not converge, in run order. `state` is one read
    of the solver state, so the counts and rows come from the same flow;
    `snapshots` are the run's snapshot labels. None when every snapshot
    converged, a count is missing, the rows do not give exactly the snapshots
    the counts leave out (n rows, k converged), or a label is not one of the
    run's snapshots."""
    converged = state.get('ac_pf_converged_count')
    total = state.get('ac_pf_total_snapshots')
    rows = state.get('ac_pf_convergence_list')
    # Only converged (True) or not (False): a run with an unknown row is not
    # known to have converged, and its warning would misname it (AA-12).
    if (not isinstance(rows, list) or len(rows) != total
            or not all(isinstance(r, dict) and type(r.get('ok')) is bool for r in rows)
            or sum(1 for r in rows if r['ok']) != converged):
        return None
    excluded = _valid_excluded(converged, total,
                               [r.get('snapshot') for r in rows if not r['ok']])
    if excluded is None or not set(excluded) <= set(snapshots):
        return None
    return {'converged': converged, 'total': total, 'excluded': excluded}


def _snapshot_labels(ctx: Any) -> list[str]:
    """The run's snapshot labels as `ac_pf_service._iso` writes them (the
    timestep of a multi-period snapshot); [] when they cannot be read."""
    try:
        index = ctx.network.snapshots
        steps = index.get_level_values(-1) if getattr(index, 'nlevels', 1) > 1 else index
        return [v.isoformat() if hasattr(v, 'isoformat') else str(v) for v in steps]
    except (AttributeError, TypeError, ValueError):
        return []


def _excluded_snapshots(root: Path, record: dict) -> list[str] | None:
    """The sealed excluded labels of a partly converged run whose section
    matches its recorded counts; None otherwise. Call under _LOCK."""
    values = _pf_counts(record)
    blob, reason = _section_state(root, record, AC_PF_CONVERGENCE_SECTION)
    if reason is not None:
        return None
    try:
        data = json.loads(blob)
    except ValueError:
        return None
    if (not isinstance(data, dict) or set(data) != {'converged', 'total', 'excluded'}
            or [data['converged'], data['total']] != values
            or any(type(v) is not int for v in (data['converged'], data['total']))):
        return None
    return _valid_excluded(*values, data['excluded'])


def checked_run_metrics(run_id: Any) -> tuple[str, dict | None, list[str] | None, str]:
    """(project id, manifest, excluded labels, status) for a checked answer
    about one run's key results (AA-25). As checked_run_manifest, except that a
    partly converged run whose sealed `ac_pf_convergence` section matches its
    counts is returned too, with the labels of the snapshots it left out; a
    fully converged run gives None labels. Every other read stays strict."""
    root, project_id, _owner = _authority()
    with _LOCK:
        manifest, status = _verified_manifest(root, project_id, run_id)
        convergence = manifest and _convergence(manifest)
        if not convergence:
            return project_id, manifest, None, status
        converged, total = _pf_counts(manifest)
        if convergence.startswith(PARTLY_CONVERGED):
            if total - converged > EXCLUDED_LABELS_PER_SECTION:
                return project_id, None, None, TOO_MANY_EXCLUDED
            excluded = _excluded_snapshots(root, manifest)
            if excluded is not None:
                return project_id, manifest, excluded, 'completed'
    return project_id, None, None, convergence


def checked_run_section(run_id: Any, section: Any) -> tuple[str, dict | None, Any, str]:
    """(project id, manifest, section data, status) for a checked answer about
    one recorded section of one run: the manifest and data only when the run
    checks as in checked_run_manifest and records that section ('not_recorded'
    when it does not, NOT_KEPT when it records a not_kept stub)."""
    root, project_id, _owner = _authority()
    with _LOCK:
        manifest, status = _checked_manifest(root, project_id, run_id)
        if manifest is None:
            return project_id, None, None, status
        if not isinstance(section, str) or section not in manifest['sections']:
            return project_id, None, None, 'not_recorded'
        blob, reason = _section_state(root, manifest, section)
        if reason is not None:
            return project_id, None, None, 'unverified'
        if _stub(blob) is not None:
            return project_id, None, None, NOT_KEPT
        return project_id, manifest, json.loads(blob), 'completed'


def checked_run_comparison(run_id: Any, baseline_run_id: Any,
                           metrics: list[str] | None = None) -> tuple[str, dict | None, str]:
    """(project id, sources, status) for a checked answer about the deltas
    compare_project_runs gives without allow_input_changes. ``sources`` holds
    both checked manifests and the comparison computed from them, only when
    both runs check and are comparable; otherwise the status names the run
    that does not check ('run <status>' or 'baseline <status>') or the
    reasons the two are not comparable."""
    root, project_id, _owner = _authority()
    with _LOCK:
        run, run_status = _checked_manifest(root, project_id, run_id)
        base, base_status = _checked_manifest(root, project_id, baseline_run_id)
        if run is None or base is None:
            role, status = ('run', run_status) if run is None else ('baseline', base_status)
            return project_id, None, f'{role} {status}'
        out = _comparison(root, run, base, metrics, False)
        if not out['comparable']:
            reasons = ', '.join(r['reason'] for r in out['incomparable_reasons'])
            return project_id, None, f'not comparable ({reasons})'
        return project_id, {'run': run, 'baseline': base, 'comparison': out}, 'completed'


MAX_COMPARE_METRICS = 20


def _require_run(root: Path, project_id: str, run_id: Any, role: str) -> dict:
    record = _load_run(root, project_id, run_id)
    if record is None:
        _refuse('run_not_found', f'{role} {run_id!r} was not found in this project.', 404,
                run_id=run_id)
    return record


def _require_verified_evidence(root: Path, record: dict) -> None:
    for name in list((record.get('sections') or {})):
        reason = _section_state(root, record, name)[1]
        if reason is not None:
            _refuse('evidence_unavailable',
                    'The recorded evidence for this run is not available, so it cannot be compared.',
                    run_id=record['run_id'], section=name, reason=reason,
                    run_status=record['status'])


def compare_project_runs(run_id: str, baseline_run_id: str, metrics: list[str] | None = None,
                         allow_input_changes: bool = False) -> dict:
    """Software-computed metric deltas ``run - baseline`` between two runs of the active project.

    Only recorded metrics are used; a metric missing on either side or recorded with
    different units is reported, never estimated. Incomparable runs return
    ``comparable: false`` and an empty ``deltas`` mapping.
    """
    if run_id == baseline_run_id:
        _refuse('invalid_run_comparison', 'Choose two different runs to compare.', 422)
    if metrics is not None:
        if (not isinstance(metrics, list) or not 1 <= len(metrics) <= MAX_COMPARE_METRICS
                or any(not isinstance(m, str) or not _METRIC.fullmatch(m) for m in metrics)):
            _refuse('invalid_run_metrics',
                    f'metrics must be 1-{MAX_COMPARE_METRICS} recorded metric names.', 422)
    if not isinstance(allow_input_changes, bool):
        _refuse('invalid_run_comparison', 'allow_input_changes must be true or false.', 422)
    for role, value in (('run_id', run_id), ('baseline_run_id', baseline_run_id)):
        if not _valid_run_id(value):
            _refuse('invalid_run_comparison', f'{role} must be a run_id from list_project_runs.', 422)
    root, project_id, _owner = _authority()
    with _LOCK:
        run = _require_run(root, project_id, run_id, 'run_id')
        base = _require_run(root, project_id, baseline_run_id, 'baseline_run_id')
        return _comparison(root, run, base, metrics, allow_input_changes)


def _comparison(root: Path, run: dict, base: dict, metrics: list[str] | None,
                allow_input_changes: bool) -> dict:
    """compare_project_runs' result for two loaded runs; call under _LOCK."""
    reasons: list[dict] = []
    for role, record in (('run', run), ('baseline', base)):
        if record['status'] != 'completed':
            reasons.append({'reason': 'run_not_completed', 'role': role,
                            'run_id': record['run_id'], 'status': record['status']})
    if not reasons:
        _require_verified_evidence(root, run)
        _require_verified_evidence(root, base)
    mode_run, mode_base = run.get('mode'), base.get('mode')
    if not mode_run or not mode_base:
        reasons.append({'reason': 'mode_unknown', 'run': mode_run, 'baseline': mode_base})
    elif mode_run != mode_base:
        reasons.append({'reason': 'mode_mismatch', 'run': mode_run, 'baseline': mode_base})
    fp_run, fp_base = run.get('fingerprint'), base.get('fingerprint')
    fingerprints_match = fp_run is not None and fp_run == fp_base
    if not fingerprints_match and not allow_input_changes:
        reasons.append({'reason': 'fingerprint_mismatch' if fp_run and fp_base
                        else 'fingerprint_unknown',
                        'run': fp_run, 'baseline': fp_base})
    out: dict[str, Any] = {
        'run': _summary(root, run),
        'baseline': _summary(root, base),
        'comparable': not reasons,
        'incomparable_reasons': reasons,
        'mode': mode_run if mode_run == mode_base else None,
        'fingerprints_match': fingerprints_match,
        'inputs_differ': bool(fp_run and fp_base and fp_run != fp_base),
        'warnings': {'run': list(run.get('warnings') or []),
                     'baseline': list(base.get('warnings') or [])},
        'deltas': {},
        'unmatched_metrics': [],
    }
    if reasons:
        out['note'] = ('No deltas are computed for incomparable runs. Inspect each run with '
                       'get_run_evidence instead.')
        return out
    run_metrics = run.get('metrics') or {}
    base_metrics = base.get('metrics') or {}
    names = list(metrics) if metrics is not None else sorted(set(run_metrics) | set(base_metrics))
    for name in names:
        a, b = run_metrics.get(name), base_metrics.get(name)
        if a is None or b is None:
            out['unmatched_metrics'].append({
                'metric': name,
                'reason': 'not_recorded_in_both',
                'recorded_in': [r for r, m in (('run', a), ('baseline', b)) if m is not None]})
            continue
        if a['unit'] != b['unit']:
            out['unmatched_metrics'].append({
                'metric': name, 'reason': 'units_differ',
                'run_unit': a['unit'], 'baseline_unit': b['unit']})
            continue
        delta = a['value'] - b['value']
        out['deltas'][name] = {
            'run': {'value': a['value'], 'unit': a['unit']},
            'baseline': {'value': b['value'], 'unit': b['unit']},
            'delta': {'value': delta, 'unit': a['unit']},
            'delta_pct': (delta / abs(b['value']) * 100.0) if b['value'] else None,
        }
    out['note'] = ('delta = run - baseline, computed from recorded metrics only; '
                   'delta_pct is of the baseline\'s absolute value, null when it is zero.')
    return out


_FOREGROUND_KINDS = {'lopf': 'simulation', 'ac_pf': 'ac_pf'}
OBJECTIVE_UNIT = 'EUR'


def foreground_run_id(job_id: str) -> str:
    """``fg:<hex>`` job handle -> a run id that satisfies the run-id grammar."""
    return 'fg-' + str(job_id).split(':', 1)[-1]


def _solver_mode(ctx: Any, kind: str | None) -> str | None:
    if kind == 'ac_pf':
        return 'ac_pf'
    config = ctx.solver_state.get('solver_config')
    mode = getattr(config, 'mode', None)
    return mode if isinstance(mode, str) and mode else kind


def start_foreground_run(ctx: Any, *, job_id: str, tool_name: str,
                         kind: str | None) -> dict | None:
    """Mark a foreground solve as running and return the token for publication.

    Best-effort: returns None when no project/identity authority is available
    (e.g. an unsaved scratch network), so a solve never fails because it cannot
    be recorded.
    """
    from services import chat_tools, dirty_state

    try:
        root, project_id, owner = _authority()
        token = {
            'root': root, 'project_id': project_id, 'actor_id': owner,
            'run_id': foreground_run_id(job_id), 'job_id': job_id,
            'kind': _FOREGROUND_KINDS.get(kind or '', 'simulation'),
            'solver_kind': kind, 'tool_name': tool_name,
            'started_at': _now(), 'unsaved_inputs': dirty_state.is_dirty(ctx),
            'mode': _solver_mode(ctx, kind),
        }
        start_run(root, project_id, run_id=token['run_id'], kind=token['kind'],
                  started_at=token['started_at'], mode=token['mode'],
                  job_id=job_id, unsaved_inputs=token['unsaved_inputs'], actor_id=owner)
        return token
    except HTTPException:
        return None
    except Exception:  # noqa: BLE001 — recording must never break a solve
        import logging
        logging.getLogger(__name__).exception('run evidence start failed')
        return None


def _input_fingerprint(ctx: Any, recorded: str | None = None) -> str | None:
    """None when unreadable: unknown beats a wrong fingerprint (`provenance_graph.runs`). Matched against
    `recorded` under every recipe (FP-OLD-1)."""
    from services.provenance_graph.runs import input_fingerprint
    return input_fingerprint(ctx, recorded=recorded)


def _capture_retained(ctx: Any, token: dict) -> tuple[dict[str, dict], str | None, list[str]]:
    """A completed solve's retained sections, its solved-inputs fingerprint and warnings.

    Shared by every runner that solves a project's network (a chat-started
    solve, a solve-queue job). The fingerprint is the solved inputs': the one
    the solve recorded under its lock. An edit queued on that lock applies as
    the solve releases it, before this publish; then the live inputs are not
    the solved ones, and the sections would describe other inputs.
    """
    from services import retained_results

    solved = (getattr(ctx.network, 'meta', None) or {}).get('assistant_solve_input_fingerprint')
    live = _input_fingerprint(ctx, solved)
    fingerprint = solved or live
    warnings: list[str] = []
    kept: dict[str, dict] = {}
    # LC-03: each family's retained section (retained_results), read while
    # this run's results are the current ones. An edit landing before or
    # during the capture drops them all.
    missed = [a.section for a in retained_results.ADAPTERS]
    if solved is not None and live != solved:
        warnings.append('inputs_changed_before_publish')
    else:
        captured, not_kept = retained_results.capture(ctx, token)
        # A current None never matches a recorded None (PG-04a V2): unreadable inputs keep nothing.
        current = _input_fingerprint(ctx, fingerprint)
        if current is not None and current == fingerprint:
            kept = captured
            missed = not_kept
    warnings.extend(f'{name}_not_captured' for name in missed)
    return kept, fingerprint, warnings


def publish_foreground_run(token: dict | None, ctx: Any) -> dict | None:
    """Publish the terminal manifest once the solver state is terminal; else do nothing."""
    if not token:
        return None
    with ctx.solver_state_lock:
        state = dict(ctx.solver_state)
    status = state.get('status')
    if status not in ('completed', 'failed', 'aborted', 'idle'):
        return None
    kind = state.get('kind')
    metrics: dict[str, dict] = {}
    summary: dict[str, Any] = {'solver_kind': kind, 'condition': state.get('condition')}
    from services.run_grid_pf import failure_reason, flow_failed

    run_status = 'failed' if status == 'failed' or flow_failed(state) else (
        'completed' if status == 'completed' else 'interrupted')
    error = None
    if run_status == 'completed':
        objective = state.get('objective')
        if isinstance(objective, (int, float)) and not isinstance(objective, bool):
            metrics['objective'] = {'value': objective, 'unit': OBJECTIVE_UNIT}
        solve_time = state.get('solve_time')
        if isinstance(solve_time, (int, float)) and not isinstance(solve_time, bool):
            metrics['solve_seconds'] = {'value': solve_time, 'unit': 's'}
        for key in ('ac_pf_converged_count', 'ac_pf_total_snapshots'):
            value = state.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                metrics[key] = {'value': value, 'unit': 'snapshots'}
        summary['metrics'] = copy.deepcopy(metrics)
    elif run_status == 'failed':
        error = {'error_kind': 'solver_failed',
                 'message': str((failure_reason(state) if flow_failed(state) else state.get('condition'))
                                or 'The solve failed.')[:500]}
    sections = None
    fingerprint = None
    warnings: list[str] = []
    if run_status == 'completed':
        sections = {'summary': summary}
        convergence = ac_pf_convergence_section(state, _snapshot_labels(ctx))
        if convergence is not None:
            sections[AC_PF_CONVERGENCE_SECTION] = convergence
        kept, fingerprint, warnings = _capture_retained(ctx, token)
        sections.update(kept)
    try:
        return publish_run(
            token['root'], token['project_id'], run_id=token['run_id'], kind=token['kind'],
            status=run_status, started_at=token['started_at'],
            mode=_solver_mode(ctx, token['solver_kind']),
            fingerprint=fingerprint, warnings=warnings or None,
            job_id=token['job_id'], unsaved_inputs=token['unsaved_inputs'],
            actor_id=token['actor_id'], metrics=metrics, error=error,
            sections=sections)
    except HTTPException:
        return None


def foreground_run_pending(token: dict | None) -> bool:
    """Whether this process still owes the run its terminal manifest."""
    return bool(token) and _live_key(token['root'], token['run_id']) in _LIVE


def publish_foreground_superseded(token: dict | None) -> dict | None:
    """The solve's own outcome is gone (another solve replaced it): record interrupted."""
    if not token:
        return None
    try:
        return publish_run(
            token['root'], token['project_id'], run_id=token['run_id'], kind=token['kind'],
            status='interrupted', started_at=token['started_at'], mode=token.get('mode'),
            warnings=['outcome_superseded'], job_id=token['job_id'],
            unsaved_inputs=token['unsaved_inputs'], actor_id=token['actor_id'])
    except HTTPException:
        return None


# ── Solve-queue / study / report publication (issue 06 continuation) ─────────

_STUDY_KIND = {
    'fmea_sweep': 'fmea_sweep',
    'frontier': 'frontier',
    'mc': 'monte_carlo',
    'coupling_loop': 'coupling_loop',
    'margin_loop': 'margin_loop',
    'eh_study': 'eh_study',
    'investment_case': 'investment_case',
    'front': 'front',
}

_WORKER_COMPLETED = frozenset({'completed', 'done', 'met'})
_WORKER_FAILED = frozenset({
    'failed', 'budget_exhausted', 'refused', 'unreachable',
    # Adequacy loops 04 (D3): a loop that ended not confident never met.
    'not_confident',
})
_WORKER_INTERRUPTED = frozenset({'aborted', 'interrupted', 'idle'})


def map_worker_status(status: str | None) -> str | None:
    """Map family-specific terminal labels onto run-evidence statuses."""
    if status in _WORKER_COMPLETED:
        return 'completed'
    if status in _WORKER_FAILED:
        return 'failed'
    if status in _WORKER_INTERRUPTED:
        return 'interrupted'
    return None


def queue_run_id(job_id: Any) -> str:
    raw = str(job_id).replace('-', '')
    return 'q-' + raw[:60]


def study_run_id(study_key: str, nonce: str | None = None) -> str:
    suffix = (nonce or uuid.uuid4().hex)[:12]
    key = re.sub(r'[^a-z0-9_]', '', study_key.lower())[:24] or 'study'
    return f'ad-{key}-{suffix}'[:64]


def report_run_id(report_id: str | None, nonce: str | None = None) -> str:
    base = re.sub(r'[^A-Za-z0-9_-]', '', str(report_id or ''))[:40]
    if not base:
        base = (nonce or uuid.uuid4().hex)[:12]
    return ('rpt-' + base)[:64]


def _root_for_project(
    project_id: str | None, storage_dir: str | None = None,
) -> Path | None:
    if storage_dir:
        return Path(storage_dir)
    if not project_id:
        return None
    try:
        ctx = PyPSAService.get_active_context()
        if (
            ctx.project_uuid
            and str(ctx.project_uuid) == str(project_id)
            and ctx.storage_dir
        ):
            return Path(ctx.storage_dir)
    except Exception:  # noqa: BLE001
        return None
    return None


def _queue_project_id(job: Any) -> str:
    """SolveJob.project_id is the display name; the UUID lives in project_key."""
    key = getattr(job, 'project_key', None)
    if isinstance(key, str) and ':' in key:
        return key.split(':', 1)[1]
    return str(getattr(job, 'project_id', '') or '')


def start_queue_run(job: Any) -> dict | None:
    """Best-effort running marker when a solve-queue job is claimed."""
    try:
        project_id = _queue_project_id(job)
        root = _root_for_project(project_id, getattr(job, 'storage_dir', None))
        if root is None or not project_id:
            return None
        job_id = str(getattr(job, 'id', '') or '')
        run_id = queue_run_id(job_id)
        kind = 'gridspine' if getattr(job, 'kind', None) == 'gridspine' else 'solve_queue'
        actor = getattr(job, 'enqueued_by_user_id', None)
        started = _now()
        start_run(
            root, project_id, run_id=run_id, kind=kind, started_at=started,
            mode=kind, job_id=job_id,
            actor_id=str(actor) if actor is not None else None,
        )
        token = {
            'root': root, 'project_id': project_id, 'run_id': run_id,
            'job_id': job_id, 'kind': kind, 'started_at': started,
            'actor_id': str(actor) if actor is not None else None,
        }
        try:
            job.run_evidence_token = token  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass
        return token
    except HTTPException:
        return None
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception('queue run evidence start failed')
        return None


def publish_queue_run(job: Any, status: str | None = None, ctx: Any = None) -> dict | None:
    """Publish a terminal solve-queue / GridSpine run from the job record.

    ``status`` is the terminal status the job is about to take. The queue
    publishes before it flips ``job.status``, so a caller that sees the
    terminal status can always read the evidence; without it ``job.status``
    is used. ``ctx`` is the context the job solved in: a completed job keeps
    its retained sections from it (LC-03), as a chat-started solve does.
    """
    try:
        token = getattr(job, 'run_evidence_token', None)
        project_id = (token or {}).get('project_id') or _queue_project_id(job)
        root = (
            Path(token['root']) if token and token.get('root')
            else _root_for_project(project_id, getattr(job, 'storage_dir', None))
        )
        if root is None or not project_id:
            return None
        status = map_worker_status(status if status is not None else getattr(job, 'status', None))
        if status is None:
            return None
        job_id = str(getattr(job, 'id', '') or '')
        run_id = (token or {}).get('run_id') or queue_run_id(job_id)
        kind = (token or {}).get('kind') or (
            'gridspine' if getattr(job, 'kind', None) == 'gridspine' else 'solve_queue'
        )
        metrics: dict[str, dict] = {}
        summary: dict[str, Any] = {
            'queue_kind': getattr(job, 'kind', None),
            'condition': getattr(job, 'condition', None),
        }
        capture = getattr(job, 'capture', None)
        if capture is not None:  # HH-10 (study harness 05): what was solved, and whether it was applied
            from services import solve_capture
            summary['capture'] = solve_capture.public(capture)
        error = None
        if status == 'completed':
            objective = getattr(job, 'objective', None)
            if isinstance(objective, (int, float)) and not isinstance(objective, bool):
                metrics['objective'] = {'value': objective, 'unit': OBJECTIVE_UNIT}
            solve_time = getattr(job, 'solve_time', None)
            if isinstance(solve_time, (int, float)) and not isinstance(solve_time, bool):
                metrics['solve_seconds'] = {'value': solve_time, 'unit': 's'}
            summary['metrics'] = copy.deepcopy(metrics)
        elif status == 'failed':
            err = getattr(job, 'error', None)
            error = {
                'error_kind': 'solver_failed',
                'message': str(err or 'The queued job failed.')[:500],
            }
        actor_id = (token or {}).get('actor_id') or (
            str(job.enqueued_by_user_id) if getattr(job, 'enqueued_by_user_id', None) is not None else None)
        sections = {'summary': summary} if status == 'completed' else None
        fingerprint = None
        warnings: list[str] = []
        if status == 'completed' and ctx is not None:
            kept, fingerprint, warnings = _capture_retained(
                ctx, {**(token or {}), 'run_id': run_id, 'actor_id': actor_id})
            sections.update(kept)
        return publish_run(
            root, project_id, run_id=run_id, kind=kind, status=status,
            started_at=(token or {}).get('started_at'),
            mode=kind, job_id=job_id, actor_id=actor_id,
            fingerprint=fingerprint, warnings=warnings or None,
            metrics=metrics, error=error, sections=sections,
        )
    except HTTPException:
        return None
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception('queue run evidence publish failed')
        return None


# Keys on a study or report worker record that are process state, not the
# record: the worker thread, its stop event, and this module's run token
# (which holds the server's evidence root path).
_PROCESS_KEYS = frozenset({'thread', 'stop_event', '_run_evidence'})


def wire_record(record: dict | None) -> dict | None:
    """A study or report record as a route may serve it: without process keys.

    The record itself is not changed; the publisher reads `_run_evidence` there.
    """
    if not record:
        return None
    return {k: v for k, v in record.items() if k not in _PROCESS_KEYS}


# LC-03 slice 2: a study or report run keeps its own section. A study keeps
# what its status route served when it finished, verbatim (no derived field);
# a report run keeps ids and counts only.
STUDY_SECTION = 'study_result'
REPORT_SECTION = 'report_output'
_STUDY_ROUTE = {
    'fmea_sweep': 'get_fmea_sweep', 'frontier': 'get_frontier', 'mc': 'get_mc',
    'coupling_loop': 'get_coupling_loop', 'margin_loop': 'get_margin_loop',
    'eh_study': 'get_eh_study', 'investment_case': 'get_investment_case',
    'front': 'get_front',
}


def _bounded(section: str, payload: dict | None, run_id: str) -> tuple[dict, list[str]]:
    """({section: payload}, []) when it fits the store's cap. Over the cap, a
    not_kept stub (OVER_SECTION_CAP, its size) and a warning; with no payload
    (none read, or a newer study replaced the record), nothing and a warning."""
    warning = [f'{section}_not_captured']
    if payload is None:
        return {}, warning
    size = len(_json_bytes(payload))
    if size <= MAX_SECTION_BYTES:
        return {section: payload}, []
    import logging
    logging.getLogger(__name__).warning('%s for %s exceeds the section cap; not kept',
                                        section, run_id)
    return {section: not_kept_stub(OVER_SECTION_CAP, size)}, warning


def _study_result(study_key: str, record: dict) -> dict | None:
    """The study's status route payload, as the route serializes it.

    Only while `record` is still the study's live record: a study of the same
    key started after this one finished replaces it, and its payload is not
    this run's. Held under the solver-state lock (reentrant; the route takes
    it too), where a new study installs its record, so it cannot swap mid-read.
    """
    from fastapi import Response
    from fastapi.encoders import jsonable_encoder

    import routers.results as results_routes
    from routers.simulation import _state

    name = _STUDY_ROUTE.get(study_key)
    if name is None:
        return None
    try:
        with PyPSAService.get_solver_state_lock():
            if _state.get(study_key) is not record:
                return None
            out = getattr(results_routes, name)()
    except Exception:  # noqa: BLE001 — a capture failure never breaks the publish
        import logging
        logging.getLogger(__name__).exception('study_result capture failed for %s', study_key)
        return None
    if isinstance(out, Response) or not isinstance(out, dict):
        return None
    from services.study_solve import LIVE
    if out.get('solve_source') == LIVE:  # said only of a study's solve, so other evidence keeps its bytes
        del out['solve_source']
    return jsonable_encoder(out)


def _report_output(record: dict) -> dict:
    progress = record.get('progress') if isinstance(record.get('progress'), dict) else {}
    failures = record.get('prose_failures')
    return {
        'report_id': record.get('report_id'),
        'version': record.get('version'),
        'mode': record.get('mode'),
        'section': record.get('section'),
        'sections_total': progress.get('total'),
        'sections_done': progress.get('done'),
        'repairs': record.get('repairs'),
        'prose_failures': len(failures) if isinstance(failures, list) else None,
    }


def own_section(run_id: str) -> tuple[str, str] | None:
    """(run kind, its own section) for a study or report run; None for any other.

    Those runs solve no network, so no results family applies to them.
    """
    try:
        record = get_run_evidence(run_id)
    except HTTPException:
        return None
    kind = record.get('kind')
    if kind == 'report':
        return kind, REPORT_SECTION
    if kind in _STUDY_KIND.values():
        return kind, STUDY_SECTION
    return None


def start_study_run(study_key: str, record: dict) -> dict | None:
    """Mark an adequacy/study mesh worker as a running evidence run."""
    try:
        root, project_id, owner = _authority()
        run_id = study_run_id(study_key)
        kind = _STUDY_KIND.get(study_key, study_key)
        started = _now()
        start_run(
            root, project_id, run_id=run_id, kind=kind, started_at=started,
            mode=study_key, job_id=run_id, actor_id=owner,
        )
        token = {
            'root': root, 'project_id': project_id, 'actor_id': owner,
            'run_id': run_id, 'kind': kind, 'study_key': study_key,
            'started_at': started,
        }
        record['_run_evidence'] = token
        return token
    except HTTPException:
        return None
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception('study run evidence start failed')
        return None


def publish_study_run(study_key: str, record: dict) -> dict | None:
    """Publish when a study record leaves the running state."""
    try:
        status = map_worker_status(record.get('status'))
        if status is None:
            return None
        token = record.get('_run_evidence')
        if not token:
            # No start marker: no project was bound when the study began. Never
            # resolve one now; that names whichever project is active at finish.
            return None
        summary = {
            'study_key': study_key,
            'status': record.get('status'),
            'stage': record.get('stage'),
        }
        error = None
        if status == 'failed':
            raw = record.get('status')
            if raw == 'unreachable':
                message = (
                    'The study finished, and none of the plans it tried meets the target.'
                )
            elif record.get('not_decided'):
                message = str(record['not_decided'])
            elif raw == 'not_confident' and record.get('draws_limit'):
                from services.adequacy.lole_verdict import study_draws_more

                message = (
                    f"The study finished without a decision: after {int(record['draws_limit']):,} draws, the "
                    "most for one plan, it can't be said whether the nearest plan meets the goal."
                )
                more = study_draws_more(record, record['draws_limit']).strip()
                message += f' {more}' if more else ''
            elif raw == 'not_confident':
                message = (
                    'The study finished without a confident plan: the nearest '
                    'estimate is at or below the target, but one more sampled '
                    'draw as heavy as the heaviest seen would put it above.'
                )
            else:
                message = str(record.get('error') or 'The study failed.')[:500]
            error = {
                'error_kind': 'study_failed',
                'message': message,
            }
        sections = None
        warnings: list[str] = []
        if status == 'completed':
            kept, warnings = _bounded(STUDY_SECTION, _study_result(study_key, record), token['run_id'])
            sections = {'summary': summary, **kept}
        return publish_run(
            token['root'], token['project_id'], run_id=token['run_id'],
            kind=token['kind'], status=status, started_at=token.get('started_at'),
            mode=study_key, job_id=token['run_id'], actor_id=token.get('actor_id'),
            error=error, sections=sections, warnings=warnings or None,
        )
    except HTTPException:
        return None
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception('study run evidence publish failed')
        return None


def watch_study_run(study_key: str, record: dict) -> None:
    """
    Daemon: wait until ``record['status']`` is terminal, then publish.

    The run's project is bound HERE, from the request that started the study
    (``start_study_run``'s token), and the publish writes only there. With no
    project at start there is nothing to publish into, so no watcher starts.
    """
    if start_study_run(study_key, record) is None:
        return

    def _watch() -> None:
        deadline = time.monotonic() + 6 * 60 * 60
        while time.monotonic() < deadline:
            if map_worker_status(record.get('status')) is not None:
                publish_study_run(study_key, record)
                return
            time.sleep(0.25)
        # Timed out still running — leave the running marker; do not invent a terminal.

    # Run in the caller's context, as the study worker does. The publish uses
    # the start token, not `_authority()`, but a bare thread has no scoped
    # context, and anything that reaches `PyPSAService` from it falls through
    # to the process-foreground self-heal, which could overwrite a network
    # another thread had just installed with an empty one.
    ctx = contextvars.copy_context()
    threading.Thread(
        target=lambda: ctx.run(_watch), daemon=True, name=f'run-evidence-{study_key}',
    ).start()


def start_report_run(record: dict) -> dict | None:
    try:
        root, project_id, owner = _authority()
        report_id = record.get('report_id')
        run_id = report_run_id(report_id if isinstance(report_id, str) else None)
        started = _now()
        start_run(
            root, project_id, run_id=run_id, kind='report', started_at=started,
            mode=record.get('mode') if isinstance(record.get('mode'), str) else 'report',
            job_id=run_id, actor_id=owner,
        )
        token = {
            'root': root, 'project_id': project_id, 'actor_id': owner,
            'run_id': run_id, 'kind': 'report', 'started_at': started,
            'report_id': report_id,
        }
        record['_run_evidence'] = token
        return token
    except HTTPException:
        return None
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception('report run evidence start failed')
        return None


def publish_report_run(record: dict) -> dict | None:
    try:
        status = map_worker_status(record.get('status'))
        if status is None:
            return None
        token = record.get('_run_evidence')
        if not token:
            # As for a study: the project is bound at start, never resolved late.
            return None
        summary = {
            'report_id': record.get('report_id'),
            'mode': record.get('mode'),
            'version': record.get('version'),
            'status': record.get('status'),
        }
        error = None
        if status == 'failed':
            error = {
                'error_kind': 'report_failed',
                'message': str(record.get('error') or 'The report job failed.')[:500],
            }
        sections = None
        warnings: list[str] = []
        if status == 'completed':
            kept, warnings = _bounded(REPORT_SECTION, _report_output(record), token['run_id'])
            sections = {'summary': summary, **kept}
        return publish_run(
            token['root'], token['project_id'], run_id=token['run_id'],
            kind='report', status=status, started_at=token.get('started_at'),
            mode=summary.get('mode') or 'report', job_id=token['run_id'],
            actor_id=token.get('actor_id'), error=error,
            sections=sections, warnings=warnings or None,
        )
    except HTTPException:
        return None
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception('report run evidence publish failed')
        return None
