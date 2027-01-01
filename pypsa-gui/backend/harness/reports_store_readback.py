# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A3.6 (AA 41c): the chat tools that write the project's report store are read
back from ``reports/<report_id>/`` (``meta.json``, ``v<N>.json``), never from
the tool's return. Same pattern as ``upload_export_readback`` (41a), whose
snapshot, classify and upload helpers the two export tools reuse by import.

Decisions, per tool (the expected value comes from the arguments and the
service's own pure helpers, taken before the call):

- ``create_evidence_report``: a NEW report id (absent from the pre-call store)
  whose meta and ``v1.json`` carry the title the route would give
  (``title.strip()`` or the default title with the project name), mode
  ``evidence_only``, one version, no template. A second matching new report is
  an extra edit.
- ``delete_report``: the id was a report before (``meta.json`` present, the
  store's own test) and is gone after (``meta.json`` absent). Any other change
  to the store is an extra edit; deleting another id leaves the target present.
- ``set_report_template``: the latest version's ``template_file_id`` is the
  requested upload (or None for an unbind) and the meta carries the mode and
  language of that upload's own outline (``routers.reports._resolve_template``).
  A changed binding is a NEW version ``max(latest, files) + 1``, the earlier
  versions' files hash the same, and the stored mapping plan is cleared.
- ``set_report_mapping``: ``meta.mapping_plan`` equals the plan the route's own
  pure planner (``_validated_plan``) makes of the arguments; no version file
  appears or changes.
- ``import_edited_report``: ``v<base+1>.json`` exists whose content digest (the
  document minus ``version`` and ``created_at``) equals the merge the service's
  own pure helpers (``read_edited_copy`` and the merge) make of the latest
  version and the uploaded copy; the meta is at that version and names the
  file when it is bound; the earlier version files hash the same.
- ``export_report_docx`` / ``export_report_pdf``: the export is a stored
  ``agent_export`` upload and, under the assistant's strict path, a sealed
  sidecar ``assistant_artifacts/<file_id>.json``. The matching file is new
  against the pre-call uploads (a new id or a moved ``uploaded_at``, as 41a),
  whatever its name (the upload store dedups on bytes, so an identical earlier
  export keeps its own name), and its sidecar is sealed to the upload
  (``assurance_sha256``), names the REQUESTED report id and version with that
  version file's hash taken before the call, the requested format and the
  bytes' own hash, and whose bytes read as a Word document carrying every
  disclosure of that version (docx) or start with the PDF magic (pdf). A file
  of another report, or an unsealed one, never completes.
- ``set_report_template`` / ``set_report_mapping`` that already hold the
  requested state read completed: the claim is true; the store, not the
  handler's run, is read.

Absent is no report directory; a directory whose ``meta.json`` is missing, is
not a file or does
not load is unreadable and reads uncertain, never absent. Each report is read
under ``store.report_lock``; a busy lock reads uncertain. A refused or raised
call with an unchanged store reads failed; a changed store that is not the
request reads uncertain; unrelated changes are partial.

Limits: ``create_evidence_report`` does not re-derive the evidence hash (it
needs the live study); the template mode and language of an import are not
checked (only the file id); a docx or pdf is judged by its seal and its bytes,
not by a second render. Two reports of identical content and title export to
identical bytes, so the second export reads uncertain (first seal wins). PDF
read-back is covered by tests with a faked converter: LibreOffice was not
available where this was written.
"""

from __future__ import annotations

import json
import logging
import re

from harness import upload_export_readback as base
from harness.upload_export_readback import _MAX_PATHS, _Refused, _sha

logger = logging.getLogger(__name__)

CREATE = "create_evidence_report"
DELETE = "delete_report"
TEMPLATE = "set_report_template"
MAPPING = "set_report_mapping"
IMPORT = "import_edited_report"
EXPORTS = {"export_report_docx": "docx", "export_report_pdf": "pdf"}
_STATUS = (400, 404, 422)  # the route's own refusals of a request
_ABSENT = {"state": "absent"}


def _refused(exc) -> bool:
    return exc.status_code in _STATUS


# ── the store, read through its own readers ─────────────────────────────────


def _entry(root, rid: str) -> dict:
    """One report's light state. Absent is no report directory; a directory
    whose meta.json is missing, not a file or does not load is unreadable."""
    from services.reports import store

    rdir = store.report_dir(root, rid)
    if not rdir.exists():
        return dict(_ABSENT)
    # Compare the stored version marker independently of the version files.
    meta = store._read_meta(rdir / "meta.json")
    if meta is None:
        return {"state": "unreadable"}
    return {
        "state": "ok",
        "latest": meta.latest_version,
        "updated_at": meta.updated_at,
        "versions": store._version_numbers(rdir),
    }


def _light(root) -> dict:
    from services.reports import store

    base_dir = store.reports_dir(root)
    if not base_dir.is_dir():
        return {}
    return {
        p.name: _entry(root, p.name)
        for p in base_dir.iterdir()
        if p.is_dir() and re.fullmatch(store.REPORT_ID_RE, p.name)
    }


def _changed(before: dict, after: dict) -> set:
    return {
        rid
        for rid in set(before) | set(after)
        if before.get(rid, _ABSENT) != after.get(rid, _ABSENT)
    }


def _facts(doc) -> dict:
    return {
        "report_id": doc.report_id,
        "title": doc.title,
        "template_file_id": doc.template_file_id,
        "digest": _digest(doc.model_dump(mode="json")),
    }


def _digest(dump: dict) -> str:
    from services.assurance_artifacts import canonical_sha256

    return canonical_sha256(
        {k: v for k, v in dump.items() if k not in ("version", "created_at")}
    )


def _deep(root, rid: str) -> dict:
    """Meta, version files (with their hashes) and the latest version's facts,
    read under the report's lock."""
    from services.reports import store

    with store.report_lock(root, rid):
        rdir = store.report_dir(root, rid)
        meta = store._read_meta(rdir / "meta.json")
        if meta is None:
            raise store.ReportNotFound(f"report {rid} has an unreadable meta.json")
        versions = store._version_numbers(rdir)
        shas = {n: store.version_sha256(root, rid, n) for n in versions}
        latest = meta.latest_version
        doc = store.load_report(root, rid, latest) if latest in versions else None
        return {
            "meta": meta.model_dump(mode="json"),
            "latest": meta.latest_version,
            "versions": versions,
            "shas": shas,
            "doc": None if doc is None else _facts(doc),
        }


def _must_exist(root, rid: str) -> str:
    """The id's report exists; absent is a refusal. An unreadable one is not
    absent (MARKER-UNREADABLE-1): the reads that follow raise, so the note is
    an error and reads uncertain; a delete removes it as it is."""
    from services.reports import store

    try:
        state = _entry(root, rid)["state"]
    except store.InvalidReportId as exc:
        raise _Refused from exc
    if state == "absent":
        raise _Refused
    return rid


# ── the expected value ───────────────────────────────────────────────────────


def _want(tool: str, args: dict, project, root) -> dict:
    from fastapi import HTTPException

    from routers import reports as routes
    from services import upload_service
    from services.reports import roundtrip_service, store, templates
    from models.report import ReportDocument

    if tool == CREATE:
        from services.reports.assemble import DEFAULT_TITLE

        title = (args.get("title") or "").strip()
        return {"title": title or f"{DEFAULT_TITLE} — {project.name}"}
    if tool in EXPORTS:
        return _want_export(tool, args, project, root)
    if tool == DELETE:
        return {"report_id": _must_exist(root, args.get("report_id"))}
    want = {"report_id": _must_exist(root, args.get("report_id"))}
    rid = want["report_id"]
    want["before"] = _deep(root, rid)
    try:
        doc = store.load_report(root, rid)
        if tool == TEMPLATE:
            file_id = args.get("file_id") or None
            mode = language = None
            if file_id is not None:
                _data, outline = routes._resolve_template(project, file_id)
                mode, language = outline.mode, outline.language
            want.update(file_id=file_id, mode=mode, language=language)
            rebind = doc.template_file_id != file_id
            want["new_version"] = doc.version + 1 if rebind else None
        elif tool == MAPPING:
            plan = args.get("plan")
            if not isinstance(plan, dict):
                raise _Refused
            body = dict(plan)
            if args.get("strict"):
                body["strict"] = True
            want["plan"] = routes._validated_plan(project, doc, body)[0]
        else:  # IMPORT
            bind = bool(args.get("bind_as_template", True))
            file_id = args.get("file_id")
            data = upload_service.get_upload_bytes(
                project.name, file_id, project_dir=root
            )
            result = roundtrip_service.read_edited_copy(doc, data)
            merged = roundtrip_service._merge_round_trip()(doc, result)
            merged = ReportDocument.model_validate(merged)
            update = {"report_id": doc.report_id}
            if bind:
                update["template_file_id"] = file_id
            merged = merged.model_copy(update=update)
            want.update(
                digest=_digest(merged.model_dump(mode="json")),
                bind=bind,
                file_id=file_id,
                load=doc.version + 1,
            )
    except HTTPException as exc:
        if not _refused(exc):
            raise
        raise _Refused from exc
    except (roundtrip_service.RoundTripNotAReport, templates.TemplateReadError) as exc:
        raise _Refused from exc
    return want


def _want_export(tool: str, args: dict, project, root) -> dict:
    from fastapi import HTTPException

    from services import chat_tools
    from services.reports import store
    from services.reports.report_job import disclosure_texts

    try:
        rid = args.get("report_id")
        if rid is None:
            rid = chat_tools._newest_report_id(project)
        _must_exist(root, rid)
        deep = _deep(root, rid)
        version = args.get("version")
        if version is None:
            version = deep["latest"]
        if version not in deep["versions"]:
            # a version entry that exists but is no file is unreadable, not absent
            if f"v{version}.json" in {
                p.name for p in store.report_dir(root, rid).iterdir()
            }:
                raise base._Unreadable(version)
            raise _Refused
        doc = store.load_report(root, rid, version)
    except HTTPException as exc:
        if not _refused(exc):
            raise
        raise _Refused from exc
    return {
        "report_id": rid,
        "version": version,
        "version_sha256": deep["shas"][version],
        "fmt": EXPORTS[tool],
        "disclosures": disclosure_texts(doc),
    }


# ── the exports' stored file ─────────────────────────────────────────────────


def _dig(value, *keys):
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _sidecar(root, file_id: str):
    """The sealed record of one upload, or None when it has none or it does
    not parse."""
    from services.assurance_artifacts import canonical_sha256

    path = root / "assistant_artifacts" / f"{file_id}.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        return record, canonical_sha256(record)
    except FileNotFoundError:
        return None
    except ValueError as exc:  # bad JSON, bad bytes or a NaN: not a seal
        logger.warning(
            "report export read-back: sidecar unreadable: %s",
            type(exc).__name__,
            exc_info=True,
        )
        return None


def _sealed(record, seal: str, meta_seal, want: dict, data_sha: str) -> bool:
    """Whether the record is the seal of this upload and names the requested
    report version, format and bytes."""
    dataset = _dig(record, "manifest", "dataset")
    return (
        seal == meta_seal
        and _dig(dataset, "report_id") == want["report_id"]
        and _dig(dataset, "version") == want["version"]
        and _dig(dataset, "version_sha256") == want["version_sha256"]
        and _dig(record, "manifest", "render_spec", "format") == want["fmt"]
        and _dig(record, "manifest", "artifact_sha256") == data_sha
    )


def _bytes_ok(want: dict, data: bytes) -> bool:
    if want["fmt"] == "pdf":
        return data.startswith(b"%PDF-")
    from services.reports.docx_reader import TemplateReadError, body_text
    from services.reports.report_job import missing_disclosures

    try:
        text = body_text(data)
    except TemplateReadError as exc:
        logger.warning(
            "report export read-back: not a Word document: %s",
            type(exc).__name__,
            exc_info=True,
        )
        return False
    return not missing_disclosures(want["disclosures"], text)


def _candidates(want: dict, project, root) -> dict:
    out = {}
    for file_id, meta in base._exports(project, root).items():
        sealed = _sidecar(root, file_id)
        if sealed is None:
            out[file_id] = False
            continue
        data = base._blob(project, root, file_id)
        out[file_id] = _sealed(
            sealed[0], sealed[1], meta.assurance_sha256, want, _sha(data)
        ) and _bytes_ok(want, data)
    return out


# ── note / read / classify ───────────────────────────────────────────────────


def _context():
    from services import chat_tools

    project = chat_tools._report_project()
    return project, project.directory


def note(tool: str, args: dict) -> dict:
    """The request, what it must have stored, and the store before."""
    try:
        args = dict(args or {})
        project, root = _context()
        before = base._snapshot(project, root) if tool in EXPORTS else _light(root)
        try:
            want = _want(tool, args, project, root)
        except _Refused:
            return _note(tool, project, root, before, refused=True)
        return _note(tool, project, root, before, want=want)
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("reports read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def _note(tool, project, root, before, **extra) -> dict:
    return {"tool": tool, "project": project, "root": root, "before": before, **extra}


def read(note_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    try:
        tool, project, root = note_["tool"], note_["project"], note_["root"]
        if tool in EXPORTS:
            out = {"after": base._snapshot(project, root)}
            if not note_.get("refused"):
                out["found"] = _candidates(note_["want"], project, root)
            return out
        after = _light(root)
        out = {"after": after}
        if note_.get("refused") or tool == DELETE:
            return out
        want = note_["want"]
        if tool == CREATE:
            ids = [r for r in after if r not in note_["before"]]
        else:
            ids = [want["report_id"]]
        out["deep"] = {
            rid: _deep(root, rid)
            for rid in ids
            if after.get(rid, _ABSENT)["state"] == "ok"
        }
        return out
    except Exception:  # noqa: BLE001 - an unreadable store is not evidence
        logger.warning("reports read-back failed", exc_info=True)
        return {"error": "readback_failed"}


def _version_extras(rid: str, before: dict, after: dict, new) -> list:
    """Version files that appeared, changed or vanished beyond the expected one."""
    added = set(after["versions"]) - set(before["versions"]) - {new}
    touched = {
        n for n in before["versions"] if after["shas"].get(n) != before["shas"][n]
    }
    return [f"{rid}/v{n}" for n in sorted(added | touched)]


def _check_create(note_, read_):
    want = note_["want"]
    good = sorted(
        rid
        for rid, d in read_["deep"].items()
        if d["versions"] == [1]
        and d["meta"]["title"] == want["title"]
        and d["meta"]["mode"] == "evidence_only"
        and d["latest"] == 1
        and d["doc"] is not None
        and d["doc"]["report_id"] == rid
        and d["doc"]["title"] == want["title"]
        and d["doc"]["template_file_id"] is None
    )
    return bool(good), set(good[:1]), []


def _check_delete(note_, read_):
    rid = note_["want"]["report_id"]
    gone = read_["after"].get(rid, _ABSENT)["state"] == "absent"
    return gone, {rid}, []


def _check_template(note_, read_):
    want = note_["want"]
    rid = want["report_id"]
    d = read_["deep"].get(rid)
    if d is None:
        return False, {rid}, []
    extra = _version_extras(rid, want["before"], d, want["new_version"])
    meta = d["meta"]
    ok = (
        d["doc"] is not None
        and d["doc"]["template_file_id"] == want["file_id"]
        and meta["template_mode"] == want["mode"]
        and meta["template_language"] == want["language"]
        and (
            want["new_version"] is None
            or (d["latest"] == want["new_version"] and meta["mapping_plan"] is None)
        )
    )
    return ok, {rid}, extra


def _check_mapping(note_, read_):
    want = note_["want"]
    rid = want["report_id"]
    d = read_["deep"].get(rid)
    if d is None:
        return False, {rid}, []
    extra = _version_extras(rid, want["before"], d, None)
    return d["meta"]["mapping_plan"] == want["plan"], {rid}, extra


def _check_import(note_, read_):
    want = note_["want"]
    rid = want["report_id"]
    d = read_["deep"].get(rid)
    if d is None:
        return False, {rid}, []
    extra = _version_extras(rid, want["before"], d, want["load"])
    ok = (
        d["doc"] is not None
        and d["doc"]["digest"] == want["digest"]
        and d["latest"] == want["load"]
        and (not want["bind"] or d["meta"]["roundtrip_file_id"] == want["file_id"])
    )
    return ok, {rid}, extra


_CHECKS = {
    CREATE: _check_create,
    DELETE: _check_delete,
    TEMPLATE: _check_template,
    MAPPING: _check_mapping,
    IMPORT: _check_import,
}


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: the outcome of one call from its note and an independent read.
    Never raises."""
    try:
        if not note_ or note_.get("error"):
            return {"outcome": "uncertain", "reason": "no_submission"}
        if not isinstance(read_, dict) or "error" in read_:
            return {"outcome": "uncertain", "reason": "readback_failed"}
        if note_["tool"] in EXPORTS:
            verdict = base.classify(note_, read_)
            # a dedup hit that is not the request still moved a stored file's
            # clock: something was stored, so not "nothing stored"
            if verdict["outcome"] == "failed" and (
                read_["after"]["stamps"] != note_["before"]["stamps"]
            ):
                return {"outcome": "uncertain", "reason": "not_as_requested"}
            return verdict
        changed = _changed(note_["before"], read_["after"])
        if note_.get("refused"):
            return {
                "outcome": "uncertain" if changed else "failed",
                "reason": "not_as_requested",
            }
        ok, allowed, extra = _CHECKS[note_["tool"]](note_, read_)
        if not ok:
            return {
                "outcome": "uncertain" if changed or extra else "failed",
                "reason": "not_as_requested",
            }
        extras = sorted(changed - allowed) + extra
        if extras:
            return {
                "outcome": "partial",
                "reason": "extra_edits",
                "paths_extra": extras[:_MAX_PATHS],
            }
        return {"outcome": "completed", "reason": None}
    except Exception:  # noqa: BLE001 - an outcome is always returned
        logger.warning("reports read-back: classify failed", exc_info=True)
        return {"outcome": "uncertain", "reason": "readback_failed"}


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when the store is unchanged."""
    read_ = read(note_)
    verdict = classify(note_, read_)
    if "after" in read_ and read_["after"] == note_.get("before"):
        return {"outcome": "failed", "reason": None}
    if verdict["reason"] in ("no_submission", "readback_failed"):
        return verdict
    return {"outcome": "uncertain", "reason": "changed_before_error"}
