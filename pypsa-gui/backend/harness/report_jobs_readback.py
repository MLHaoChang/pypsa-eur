# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A3.6 (AA 41d): the report-job tools and the study report, read back from the
process-local job registry, the reports store and the study files, never from
the tool's return. Same pattern as ``reports_store_readback`` (41c), whose store
readers (``_light``, ``_entry``, ``_must_exist``, ``_version_extras``) this
module imports, and ``upload_export_readback`` (41a) for the study export.

The expected value comes from the arguments and the service's own pure helpers,
taken before the call. A job runs on a daemon thread and the read-back runs
right after the call returns, so what a job tool is held to depends on how far
the job got:

- ``generate_report`` / ``regenerate_report_section`` / ``propose_report_mapping``:
  a NEW job record in the registry (``routers.report_jobs.JOB_KEY`` of the
  solver state: not the record held before, started at or after the call, of
  the mode the tool starts). Bound to the request: a regenerate or mapping
  record names the REQUESTED report id (a regenerate also the requested
  section); a generate record names a report id that no report of the project
  had, and with an explicit ``sections`` list its progress total is that
  list's length.
  While the job runs, the record is bound to THIS project through the on-disk
  job marker (``reports/.job``: status running, same report id and
  ``started_at``); a record the marker does not name (another project's job, or
  a marker that could not be written) reads uncertain. A finished job
  (``done``) is read from the store: the stored latest version is the one the
  record names, and
  generate: mode ``generated``, the title the route gives, the requested
  template (and its detected mode and language in the meta), the language
  (stored document and generation receipt) and, with explicit ``sections``,
  the receipt's section list; regenerate: version ``base + 1``, every other
  section byte-equal to the base version, the receipt naming only the
  requested section and language; mapping: a stored ``mapping_plan``
  and the report's entry moved.
  Earlier version files must hash the same, and a store change beyond the
  target report is ``partial`` (extra edits). A ``failed`` job reads failed
  when the store did not change; an ``aborted`` one reads uncertain.
- ``abort_report_generation``: the job-cancel verdict of ``job_readback``. The
  stop event and the record live in process memory only: the record the call
  found must still be the registry's record (a replaced or vanished one reads
  uncertain); with no job before it reads failed (the route's 404); a job that
  had already ended reads failed; ``cancelled`` needs status ``aborted`` and
  the thread exited, ``cancel_requested`` (``stop_unconfirmed``) a running job
  with its stop set; a job of ANOTHER project (the marker does not name it)
  reads uncertain, since the route stops whatever job the session holds.
- ``generate_study_report``: software-derived. The study's ``report`` aux file
  is new (its bytes hash differs from before), names the requested study id and
  the study's ``report_ref`` is the aux reference of that study; the export is
  a NEW ``agent_export`` upload named ``decision_report_<id8>.<format>`` whose
  bytes read as that format (41a's freshness rule, a moved ``uploaded_at``
  counts as stored).

Every verdict of the four job tools carries ``check: process_local``.

Left unverified, and why:

- ``export_chat_summary``: its text is rendered inline from the live chat; there
  is no second renderer to compare with (not wired).

Limits: while a job runs only what its record and marker store is compared
with the request: report id, mode, section, the explicit section count, whether
a report variant was asked for (generate) and the report's version at the start
(mapping). Neither the record nor the marker stores the title, the template, the
language, the instruction or the summaries, so a running job started with other
values for these reads completed; they are compared once the job is ``done``
(title, template and language of a generate; language of a regenerate), and the
instruction, the summaries, the variant's ranking, the default section set and
the mapping job's language are never read. A mapping also needs the report's
store entry to have moved (``update_meta`` bumps ``updated_at``, even for an
identical re-proposal): a done record with nothing stored reads not completed.
The assistant's call is always strict, so the plain evidence-only path of
``generate_report`` is not read. The study export is judged by its format and
name, not by its content (the renderers read the live stale state).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import time
import zipfile

from harness import reports_store_readback as rs
from harness import upload_export_readback as base
from harness.reports_store_readback import _changed, _light, _must_exist
from harness.upload_export_readback import _Refused

logger = logging.getLogger(__name__)

GENERATE = "generate_report"
REGENERATE = "regenerate_report_section"
MAPPING = "propose_report_mapping"
ABORT = "abort_report_generation"
STUDY = "generate_study_report"
_MODE = {GENERATE: "generate", REGENERATE: "regenerate", MAPPING: "mapping"}
_FORMATS = ("docx", "xlsx", "html")
_AUX = "report"


class _Unreadable(Exception):
    pass


def _finite(value) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
    )


# ── the registry (process-local) and the job marker ──────────────────────────


def _registry():
    from routers import report_jobs as jobs

    return jobs._state().get(jobs.JOB_KEY)


def _view(rec) -> dict | None:
    """The record's plain facts. None when the registry holds no job."""
    from services.reports.report_job import record_is_running

    if not rec:
        return None
    if not isinstance(rec, dict) or not _finite(rec.get("started_at")):
        raise _Unreadable("job record")
    progress = rec.get("progress")
    event = rec.get("stop_event")
    return {
        "status": rec.get("status"),
        "report_id": rec.get("report_id"),
        "mode": rec.get("mode"),
        "section": rec.get("section"),
        "started_at": rec["started_at"],
        "version": rec.get("version"),
        "variant": rec.get("variant"),
        "total": progress.get("total") if isinstance(progress, dict) else None,
        "stop": event is not None and event.is_set(),
        "running": record_is_running(rec),
    }


def _bound(view: dict | None, root) -> bool:
    """Whether the on-disk marker of the project names this running job."""
    from services.reports.report_job import _read_job_marker

    if view is None:
        return False
    marker = _read_job_marker(root)
    return (
        marker is not None
        and marker.get("status") == "running"
        and marker.get("report_id") == view["report_id"]
        and marker.get("started_at") == view["started_at"]
    )


# ── the store, one report under its lock ─────────────────────────────────────


def _digest(obj) -> str:
    from services.assurance_artifacts import canonical_sha256

    return canonical_sha256(obj)


def _stored(root, rid: str) -> dict:
    from services.reports import store

    with store.report_lock(root, rid):
        rdir = store.report_dir(root, rid)
        meta = store._read_meta(rdir / "meta.json")
        if meta is None:
            raise store.ReportNotFound(f"report {rid} has an unreadable meta.json")
        versions = store._version_numbers(rdir)
        latest = meta.latest_version
        shas = {n: store.version_sha256(root, rid, n) for n in versions}
        doc = store.load_report(root, rid, latest) if latest in versions else None
        return {
            "latest": latest,
            "versions": versions,
            "shas": shas,
            "plan": meta.mapping_plan,
            "template_mode": meta.template_mode,
            "template_language": meta.template_language,
            "generation": meta.generation,
            "doc": None
            if doc is None
            else {
                "mode": doc.mode,
                "title": doc.title,
                "language": doc.language,
                "template_file_id": doc.template_file_id,
                "sections": {
                    s.section_id: _digest(s.model_dump(mode="json"))
                    for s in doc.sections
                },
            },
        }


# ── the expected value ───────────────────────────────────────────────────────


def _want(tool: str, args: dict, project, root) -> dict:
    from fastapi import HTTPException

    from routers import reports as routes
    from services.reports import store
    from services.reports.assemble import DEFAULT_TITLE

    want = {"mode": _MODE[tool]}
    if tool == GENERATE:
        template = args.get("template_file_id") or None
        mode = tlang = None
        if template is not None:
            try:
                _data, outline = routes._resolve_template(project, template)
            except HTTPException as exc:
                if not rs._refused(exc):
                    raise
                raise _Refused from exc
            mode, tlang = outline.mode, outline.language
        sections = args.get("sections")
        want.update(
            title=(args.get("title") or "").strip()
            or f"{DEFAULT_TITLE} — {project.name}",
            template=template,
            template_mode=mode,
            template_language=tlang,
            language=args.get("language") or tlang or "en",
            sections=[str(s) for s in sections] if sections else None,
            variant=bool(args.get("variant")),
        )
        return want
    want["report_id"] = _must_exist(root, args.get("report_id"))
    want["before"] = _stored(root, want["report_id"])
    if tool == REGENERATE:
        base_doc = store.load_report(root, want["report_id"])
        section = args.get("section_id")
        sections = want["before"]["doc"]["sections"]
        if section not in sections:
            raise _Refused
        want.update(
            section=section,
            base_version=base_doc.version,
            others={k: v for k, v in sections.items() if k != section},
            language=args.get("language") or base_doc.language or "en",
        )
    return want


# ── note / read ──────────────────────────────────────────────────────────────


def note(tool: str, args: dict) -> dict:
    """The request, what it must have started or stored, and the state before."""
    try:
        args = dict(args or {})
        if tool == STUDY:
            return _study_note(args)
        project, root = rs._context()
        record = _registry()
        view = _view(record)
        out = {
            "tool": tool,
            "project": project,
            "root": root,
            "record": record,
            "view": view,
            "bound": tool == ABORT and _bound(view, root),
            "at": time.time(),
            "before": _light(root),
        }
        if tool == ABORT:
            return out
        try:
            out["want"] = _want(tool, args, project, root)
        except _Refused:
            out["refused"] = True
        return out
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("report jobs read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def read(note_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    try:
        if note_["tool"] == STUDY:
            return _study_read(note_)
        root = note_["root"]
        record = _registry()
        view = _view(record)
        after = _light(root)
        bound = _bound(view, root)
        if view is not None and view["running"] and not bound:
            # The job may have ended since its status was read, and its marker
            # is gone then: read its end instead.
            record = _registry()
            view = _view(record)
            after = _light(root)
            bound = _bound(view, root)
        out = {"record": record, "view": view, "after": after}
        if note_["tool"] == ABORT or note_.get("refused") or view is None:
            return out
        out["bound"] = bound
        rid = view["report_id"]
        if view["status"] == "done" and after.get(rid, {}).get("state") == "ok":
            out["stored"] = {rid: _stored(root, rid)}
        return out
    except Exception:  # noqa: BLE001 - an unreadable registry is not evidence
        logger.warning("report jobs read-back failed", exc_info=True)
        return {"error": "readback_failed"}


# ── classify ─────────────────────────────────────────────────────────────────


def _generated(want, view, d) -> bool:
    gen, doc = d["generation"], d["doc"]
    return (
        doc is not None
        and d["latest"] == view["version"]
        and doc["mode"] == "generated"
        and doc["title"] == want["title"]
        and doc["template_file_id"] == want["template"]
        and doc["language"] == want["language"]
        and d["template_mode"] == want["template_mode"]
        and d["template_language"] == want["template_language"]
        and isinstance(gen, dict)
        and gen.get("language") == want["language"]
        and (want["sections"] is None or gen.get("sections") == want["sections"])
    )


def _regenerated(want, view, d) -> bool:
    gen, doc = d["generation"], d["doc"]
    if doc is None:
        return False
    sections = doc["sections"]
    return (
        d["latest"] == view["version"] == want["base_version"] + 1
        and want["section"] in sections
        and {k: v for k, v in sections.items() if k != want["section"]}
        == want["others"]
        and doc["language"] == want["language"]
        and isinstance(gen, dict)
        and gen.get("language") == want["language"]
        and gen.get("sections") == [want["section"]]
    )


def _mapped(want, view, d) -> bool:
    return isinstance(d["plan"], dict)


_DONE = {GENERATE: _generated, REGENERATE: _regenerated, MAPPING: _mapped}


def _job_verdict(note_, read_) -> dict:
    tool, want = note_["tool"], note_.get("want")
    view = read_["view"]
    changed = _changed(note_["before"], read_["after"])
    miss = {
        "outcome": "uncertain" if changed else "failed",
        "reason": "not_as_requested",
    }
    if note_.get("refused"):
        return miss
    if (
        view is None
        or read_["record"] is note_["record"]
        or view["started_at"] < note_["at"]
        or view["mode"] != want["mode"]
    ):
        return miss
    rid = view["report_id"]
    if tool == GENERATE:
        if (
            rid in note_["before"]
            or (want["sections"] is not None and view["total"] != len(want["sections"]))
            or (view["variant"] is not None) != want["variant"]
        ):
            return miss
    elif (
        rid != want["report_id"]
        or (tool == REGENERATE and view["section"] != want["section"])
        or (tool == MAPPING and view["version"] != want["before"]["latest"])
    ):
        return miss
    status = view["status"]
    if status == "failed":
        return miss
    if status == "running":
        if read_["bound"]:
            return {"outcome": "completed", "reason": None}
        return {"outcome": "uncertain", "reason": "not_as_requested"}
    d = read_.get("stored", {}).get(rid) if status == "done" else None
    # a mapping stores into the meta only: the report's entry must have moved
    # (update_meta bumps updated_at, even for an identical re-proposal)
    stored = d is not None and _DONE[tool](want, view, d)
    if not stored or (tool == MAPPING and rid not in changed):
        return {"outcome": "uncertain", "reason": "not_as_requested"}
    before = want.get("before")
    extra = (
        rs._version_extras(
            rid, before, d, want["base_version"] + 1 if tool == REGENERATE else None
        )
        if before
        else []
    )
    extras = sorted(changed - {rid}) + extra
    if extras:
        return {
            "outcome": "partial",
            "reason": "extra_edits",
            "paths_extra": extras[: base._MAX_PATHS],
        }
    return {"outcome": "completed", "reason": None}


def _abort_verdict(note_, read_) -> dict:
    was, view = note_["view"], read_["view"]
    if was is None and view is None:
        return {"outcome": "failed", "reason": "not_as_requested"}
    if read_["record"] is not note_["record"]:
        # the registry no longer holds the job (a restart): not evidenced
        return {"outcome": "uncertain", "reason": "readback_failed"}
    if not was["running"]:
        return {"outcome": "failed", "reason": "not_as_requested"}
    if not note_["bound"]:  # the route stops whatever job the session holds
        return {"outcome": "uncertain", "reason": "not_as_requested"}
    if view["status"] == "aborted" and not view["running"]:
        return {"outcome": "cancelled", "reason": None}
    if view["running"] and (view["stop"] or view["status"] == "aborted"):
        return {"outcome": "cancel_requested", "reason": "stop_unconfirmed"}
    if not view["running"]:  # it ended on its own before the stop took
        return {"outcome": "partial", "reason": "not_as_requested"}
    return {"outcome": "failed", "reason": "not_as_requested"}


_LOCAL = frozenset({GENERATE, REGENERATE, MAPPING, ABORT})


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: the outcome of one call from its note and an independent read.
    Never raises. The job tools' verdicts read process-local memory, so each
    carries ``check: process_local``."""
    try:
        verdict = _classify(note_, read_)
    except Exception:  # noqa: BLE001 - an outcome is always returned
        logger.warning("report jobs read-back: classify failed", exc_info=True)
        verdict = {"outcome": "uncertain", "reason": "readback_failed"}
    if isinstance(note_, dict) and note_.get("tool") in _LOCAL:
        verdict = {**verdict, "check": "process_local"}
    return verdict


def _classify(note_: dict | None, read_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"outcome": "uncertain", "reason": "no_submission"}
    if not isinstance(read_, dict) or "error" in read_:
        return {"outcome": "uncertain", "reason": "readback_failed"}
    tool = note_["tool"]
    if tool == STUDY:
        return _study_verdict(note_, read_)
    return (_abort_verdict if tool == ABORT else _job_verdict)(note_, read_)


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def _unchanged(note_, read_) -> bool:
    if note_["tool"] == STUDY:
        return read_["uploads"] == note_["uploads"] and read_["study"] == note_["study"]
    return (
        read_["after"] == note_["before"]
        and read_["record"] is note_["record"]
        and read_["view"] == note_["view"]
    )


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when nothing it could write
    changed."""
    read_ = read(note_)
    verdict = classify(note_, read_)
    if "error" not in read_ and _unchanged(note_, read_):
        out = {"outcome": "failed", "reason": None}
    elif verdict["reason"] in ("no_submission", "readback_failed"):
        out = verdict
    else:
        out = {"outcome": "uncertain", "reason": "changed_before_error"}
    if note_ and note_.get("tool") in _LOCAL:
        out = {**out, "check": "process_local"}
    return out


# ── generate_study_report ────────────────────────────────────────────────────


def _study_state(directory, study_id: str) -> dict:
    """The study's report reference and its ``report`` aux file, read as files:
    a directory or unreadable file where the aux is expected is not absent."""
    from services.study import store as studies

    record = studies._path(directory, study_id)
    if record.exists() and not record.is_file():
        raise _Unreadable(record.name)  # a directory is not an absent study
    study = studies.load_study(directory, study_id)
    path = studies._aux_path(directory, study_id, _AUX)
    sha = named = None
    if path.exists():
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        raw = json.loads(data.decode("utf-8"))
        report = raw.get("report") if isinstance(raw, dict) else None
        named = report.get("study_id") if isinstance(report, dict) else None
    return {"sha": sha, "study_id": named, "ref": study.report_ref}


def _study_note(args: dict) -> dict:
    from fastapi import HTTPException

    from services import chat_tools
    from services.study import store as studies

    project, root = base._where()
    out = {"tool": STUDY, "project": project, "root": root}
    out["uploads"] = base._snapshot(project, root)
    sid = args.get("study_id")
    fmt = args.get("format", "docx")
    try:
        if fmt not in _FORMATS:
            raise _Refused
        try:
            directory = chat_tools._authorized_project(args.get("project")).directory
            out["study"] = _study_state(directory, sid)
        except HTTPException as exc:
            if exc.status_code not in (400, 403, 404, 422):
                raise
            raise _Refused from exc
        except studies.StudyNotFound as exc:
            raise _Refused from exc
    except _Refused:
        return {**out, "study": None, "refused": True}
    return {
        **out,
        "directory": directory,
        "want": {
            "study_id": sid,
            "fmt": fmt,
            "ref": studies.aux_ref(sid, _AUX),
            "filename": base._safe(f"decision_report_{sid[:8]}.{fmt}"),
        },
    }


def _format_ok(fmt: str, data: bytes) -> bool:
    if fmt == "html":
        head = data.lstrip()[:15].lower()
        return head.startswith(b"<!doctype html") or head.startswith(b"<html")
    if fmt == "docx":
        from services.reports.docx_reader import TemplateReadError, body_text

        try:
            body_text(data)
        except TemplateReadError as exc:
            logger.warning(
                "study report read-back: not a Word document: %s",
                type(exc).__name__,
                exc_info=True,
            )
            return False
        return True
    import openpyxl

    try:
        openpyxl.load_workbook(io.BytesIO(data), read_only=True).close()
        return True
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        logger.warning(
            "study report read-back: not a workbook: %s",
            type(exc).__name__,
            exc_info=True,
        )
        return False


def _study_read(note_: dict) -> dict:
    project, root = note_["project"], note_["root"]
    out = {"uploads": base._snapshot(project, root), "study": None}
    if note_.get("refused"):
        return out
    want = note_["want"]
    out["study"] = _study_state(note_["directory"], want["study_id"])
    out["found"] = {
        file_id: _format_ok(want["fmt"], base._blob(project, root, file_id))
        for file_id, meta in base._exports(project, root).items()
        if meta.filename == want["filename"]
    }
    return out


def _study_verdict(note_, read_) -> dict:
    uploads = base.classify(
        {"before": note_["uploads"]},
        {"after": read_["uploads"], "found": read_.get("found", {})},
    )
    if uploads["outcome"] == "failed" and (
        read_["uploads"]["stamps"] != note_["uploads"]["stamps"]
    ):
        # a dedup hit that is not the request still moved a stored file's clock
        uploads = {"outcome": "uncertain", "reason": "not_as_requested"}
    if note_.get("refused"):
        return uploads
    want, was, now = note_["want"], note_["study"], read_["study"]
    fresh = (
        now["sha"] != was["sha"]
        and now["study_id"] == want["study_id"]
        and now["ref"] == want["ref"]
    )
    if not fresh:
        moved = now != was or uploads["outcome"] != "failed"
        return {
            "outcome": "uncertain" if moved else "failed",
            "reason": "not_as_requested",
        }
    if uploads["outcome"] == "failed":
        return {"outcome": "partial", "reason": "not_as_requested"}
    return uploads
