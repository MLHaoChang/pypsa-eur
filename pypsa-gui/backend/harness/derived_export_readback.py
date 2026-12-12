# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A3.6 (AA 41b): the chat exports that save a derived file as an
``agent_export`` upload are read back from the uploads store, never from the
tool's return. Same pattern as ``upload_export_readback`` (41a), whose helpers
and ``classify`` this module reuses: a call is completed only when the stored
file is NEW against the pre-call store (a new id, or the same id with a moved
``uploaded_at``) and is the file the arguments ask for.

What each tool is held to (the expected value is computed in ``note`` before
the call, from the arguments and the service's own pure helpers):

- ``export_run_evidence``: the bytes ``run_evidence.export_bytes`` gives for
  the resolved run (the named one, else the discussed run) and section; the
  expected sha256 is snapshotted at note time, since retention can prune the
  run afterwards. The stored blob is re-hashed here.
- ``export_experiment_comparison`` / ``export_sensitivity_comparison``: the
  report is recomputed with the same arguments (a read: both compare tools
  are read-tier and load saved cases into private contexts, never the active
  one). The export refuses unless the argument equals the report's own digest,
  so a differing argument reads refused. ``_digest`` is taken over the report
  WITHOUT its ``comparison_sha256`` key, which is added afterwards; the stored
  payload is ``json.dumps(report, sort_keys=True, allow_nan=False, indent=2)``
  of the whole report, so it is compared as bytes and its name must carry the
  argument's first 16 characters.
- ``export_asset_results``: the xlsx bytes are not reproducible, so only a
  content key is compared: the sheet names plus the row counts of "Key results"
  and "Summary", taken from ``build_workbook`` in ``note`` (before the call)
  and from the stored file parsed read-only with openpyxl.
- ``export_results_workbook`` (WEAK): the workbook is not reproducible (run
  info, generation time) and recomputing it has side effects, so it is never
  rebuilt. Only presence of a new stored xlsx of the expected file name that
  parses, has an "About" sheet, and, when ``run_id`` is an argument, whose
  About "Run" equals it. With no ``run_id`` argument a good file reads
  ``uncertain`` (``not_evidenced``), never completed.

Limits: the workbook adapter never claims content equality, and it does not
pre-compute the route's refusals (409 stale / no results / past run, 404
``run_not_found``, 422 ``unknown_result_view``): a refused call stores nothing
and reads ``failed`` from the unchanged store. Only the shared preflight
(no project, foreign lock, 25 MB) is checked at note time.

Not covered: ``export_eh_report_docx`` stays ``unverified``. Its default name
carries ``int(time.time())``, the render has a random report id and it reads
live EH study state, so no independent second computation exists.
"""

from __future__ import annotations

import io
import json
import logging
import zipfile

from harness import upload_export_readback as base
from harness.upload_export_readback import (
    _blob,
    _exports,
    _Refused,
    _safe,
    _sha,
    _snapshot,
    _where,
)

logger = logging.getLogger(__name__)

_SHEET_KEYS = ("Key results", "Summary")


def _preflight(data: bytes) -> None:
    """The write-edge checks every export passes: no project (400), a foreign
    lock (409), over 25 MB (413). Any refusal means nothing is stored."""
    from fastapi import HTTPException

    from services import chat_tools

    try:
        chat_tools._export_preflight(data)
    except HTTPException as exc:
        raise _Refused from exc


def _bytes_want(payload: bytes, filename: str) -> dict:
    _preflight(payload)
    return {"kind": "bytes", "sha256": _sha(payload), "filename": _safe(filename)}


def _want_run_evidence(args: dict) -> dict:
    from fastapi import HTTPException

    from services import chat_tools
    from services import run_evidence as re_

    resolved = args.get("run_id")
    if resolved is None:
        session = chat_tools.chat_session()
        refs = getattr(session, "discussed_refs", None) if session is not None else None
        if not isinstance(refs, dict) or not refs.get("run_id"):
            raise _Refused  # 409 discussed_run_required
        resolved = str(refs["run_id"])
    try:
        payload, filename = re_.export_bytes(resolved, args.get("section"))
    except HTTPException as exc:  # 404 / 409 / 422: the service refuses it
        raise _Refused from exc
    return _bytes_want(payload, filename)


def _comparison_want(report: dict, argument, prefix: str) -> dict:
    if argument != report["comparison_sha256"]:
        raise _Refused  # 409: the export refuses a stale or wrong digest
    payload = json.dumps(report, sort_keys=True, allow_nan=False, indent=2).encode(
        "utf-8"
    )
    return _bytes_want(payload, f"{prefix}_{argument[:16]}.json")


def _want_experiment(args: dict) -> dict:
    from fastapi import HTTPException

    from harness.experiment_comparison import compare_experiments

    try:
        report = compare_experiments(
            args["experiment_id"],
            args["baseline_experiment_id"],
            args.get("case_id"),
            args.get("baseline_case_id"),
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        if detail.get("error_kind") == "assurance_context_changed":
            raise  # a busy network lock is not a refusal of the export
        raise _Refused from exc
    return _comparison_want(report, args["comparison_sha256"], "experiment_comparison")


def _want_sensitivity(args: dict) -> dict:
    from fastapi import HTTPException

    from harness.sensitivity_comparison import compare_sensitivities

    try:
        report = compare_sensitivities(
            args["baseline_project_id"],
            args.get("case_project_ids"),
            args.get("metrics"),
            args.get("rank_by"),
            args.get("rank_order", "lowest_first"),
            args.get("compare_case"),
        )
    except HTTPException as exc:
        raise _Refused from exc
    return _comparison_want(report, args["comparison_sha256"], "sensitivity_comparison")


def _xlsx_parse(data: bytes):
    """(sheet names, rows by sheet name, About fields) read-only; the first
    row of each About field wins. Raises the
    parser's own errors for bytes that are not a workbook."""
    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        names = list(book.sheetnames)
        rows = {
            name: sum(1 for _ in book[name].iter_rows(values_only=True))
            for name in names
            if name in _SHEET_KEYS
        }
        about = {}
        if "About" in names:
            for row in book["About"].iter_rows(values_only=True):
                if row and len(row) > 1:
                    about.setdefault(row[0], row[1])
        return names, rows, about
    finally:
        book.close()


def _want_asset_results(args: dict) -> dict:
    from fastapi import HTTPException

    from services.asset_results import export as xls
    from services.asset_results import service as svc
    from services.network_read import ctx_read
    from services.pypsa_service import PyPSAService

    cls, name = args["component_class"], args["name"]
    category = args.get("category", "summary")

    def build(n) -> bytes:
        df = getattr(n, svc.C.attr_for(cls))
        if name not in df.index:
            raise ValueError(f"No {cls} named '{name}'")
        return xls.build_workbook(
            n,
            cls,
            name,
            scope=args.get("scope", "view"),
            category=category,
            metric_ids=[str(m) for m in (args.get("metrics") or [])],
            source=args.get("source", "lopf"),
            from_iso=None,
            to_iso=None,
            period=None,
            mode=args.get("mode", "chronological"),
            project=PyPSAService.get_loaded_project(),
        )

    try:
        blob = ctx_read(PyPSAService.get_active_context(), build)
    except (ValueError, KeyError, HTTPException) as exc:
        raise _Refused from exc  # unknown asset or class, nothing to export
    _preflight(blob)
    names, rows, _about = _xlsx_parse(blob)
    safe_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(name))
    return {
        "kind": "xlsx_key",
        # the asset and class are the request's, so a workbook of another
        # asset under the requested file name is not it
        "key": {
            "sheets": names,
            "rows": rows,
            "asset": str(name),
            "class": str(cls),
        },
        "filename": _safe(args.get("filename") or f"{safe_name}_{category}.xlsx"),
    }


def _want_workbook(args: dict) -> dict:
    from services.pypsa_service import PyPSAService

    _preflight(b"")
    fname = str(
        args.get("filename")
        or f"results_{PyPSAService.get_loaded_project() or 'network'}.xlsx"
    )
    if not fname.lower().endswith(".xlsx"):
        fname += ".xlsx"
    run_id = args.get("run_id")
    return {
        "kind": "workbook",
        "run_id": None if run_id is None else str(run_id),
        "filename": _safe(fname),
    }


_WANT = {
    "export_run_evidence": _want_run_evidence,
    "export_experiment_comparison": _want_experiment,
    "export_sensitivity_comparison": _want_sensitivity,
    "export_asset_results": _want_asset_results,
    "export_results_workbook": _want_workbook,
}


def _matches(want: dict, project, root, meta) -> bool:
    """Whether the stored upload is the file the request asks for, read from
    its bytes."""
    from openpyxl.utils.exceptions import InvalidFileException

    data = _blob(project, root, meta.file_id)
    if want["kind"] == "bytes":
        return _sha(data) == want["sha256"]
    try:
        names, rows, about = _xlsx_parse(data)
    except (zipfile.BadZipFile, KeyError, ValueError, InvalidFileException) as exc:
        # bytes that are not a readable workbook are not it
        logger.warning(
            "derived export read-back: stored bytes do not parse: %s",
            type(exc).__name__,
            exc_info=True,
        )
        return False
    if want["kind"] == "xlsx_key":
        return {
            "sheets": names,
            "rows": rows,
            "asset": about.get("Asset"),
            "class": about.get("Component class"),
        } == want["key"]
    if "About" not in names:
        return False
    return want["run_id"] is None or about.get("Run") == want["run_id"]


def _candidates(want, project, root) -> dict:
    return {
        file_id: _matches(want, project, root, meta)
        for file_id, meta in _exports(project, root).items()
        if meta.filename == want["filename"]
    }


def note(tool: str, args: dict) -> dict:
    """The request, what it must have stored, and the uploads before."""
    try:
        args = dict(args or {})
        project, root = _where()
        before = _snapshot(project, root)
        try:
            want = _WANT[tool](args)
        except _Refused:
            return {"tool": tool, "refused": True, "before": before}
        return {
            "tool": tool,
            "project": project,
            "root": root,
            "want": want,
            "before": before,
        }
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("derived export read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def read(note_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    try:
        if note_.get("refused"):
            project, root = _where()
            return {"after": _snapshot(project, root)}
        project, root = note_["project"], note_["root"]
        return {
            "after": _snapshot(project, root),
            "found": _candidates(note_["want"], project, root),
        }
    except Exception:  # noqa: BLE001 - an unreadable store is not evidence
        logger.warning("derived export read-back failed", exc_info=True)
        return {"error": "readback_failed"}


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: the outcome of one call from its note and an independent read.
    Never raises. A weak workbook (no ``run_id`` argument) is never completed."""
    try:
        verdict = base.classify(note_, read_)
        if verdict["outcome"] == "completed":  # only a note with a want gets here
            want = note_["want"]
            if want["kind"] == "workbook" and want["run_id"] is None:
                return {"outcome": "uncertain", "reason": "not_evidenced"}
        return verdict
    except Exception:  # noqa: BLE001 - an outcome is always returned
        logger.warning("derived export read-back: classify failed", exc_info=True)
        return {"outcome": "uncertain", "reason": "readback_failed"}


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when the store is unchanged."""
    read_ = read(note_)
    verdict = classify(note_, read_)
    if (
        isinstance(read_, dict)
        and "after" in read_
        and note_
        and read_["after"] == note_.get("before")
    ):
        return {"outcome": "failed", "reason": None}
    if verdict["reason"] in ("no_submission", "readback_failed"):
        return verdict
    return {"outcome": "uncertain", "reason": "changed_before_error"}
