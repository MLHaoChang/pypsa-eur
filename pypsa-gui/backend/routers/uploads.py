"""
Chatbot upload REST API (Phase A + Phase C).

Mounted at ``/api/projects/{name}/uploads``:

  POST   /                       multipart upload (25 MB cap, MIME sniff, sha256 dedup)
  GET    /                       list project's uploads, newest-first
  GET    /{file_id}/meta          meta.json (UploadMeta)
  GET    /{file_id}/blob          raw bytes (inline Content-Disposition)
  DELETE /{file_id}               remove upload dir; always HTTP 200
  GET    /{file_id}/signature     Phase C HMAC token (5-min TTL) for multi-user mode

The router is thin — every endpoint does (1) validate, (2) call
``services.upload_service`` under the per-project lock, (3) shape the
response. All business rules live in `upload_service`.

Phase C scope: signature endpoint + nothing else here (the multimodal
content-block builder lives in `upload_service`; the wire-in to Anthropic
lives in `chat_service.run_turn`).
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import mimetypes
import secrets
import time
import uuid
from types import SimpleNamespace

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session as DBSession
from starlette.responses import FileResponse, JSONResponse, Response

from db.models import User
from db.session import get_db
from deps import optional_user
from models.upload_schemas import ALL_UPLOAD_KINDS, UPLOADABLE_KINDS
from routers.deps import AuthorizedProject, ProjectAccessDep
from routers.projects import _check_project_lock
from services import upload_service
from services.upload_guard import read_capped
from services.http_filenames import content_disposition

logger = logging.getLogger(__name__)
router = APIRouter()


def _lock_target(project: AuthorizedProject) -> SimpleNamespace:
    """
    Adapt an `AuthorizedProject` (an id/name/directory view built for ACL, not
    an ORM row) into the shape `_check_project_lock` needs: `.id` as the
    `uuid.UUID` the lock table keys on (matches `Project.id`), and `.name` for
    the error message. Mirrors `routers/snapshots.py::_lock_target` — same
    adapter, same reasoning, kept local rather than cross-imported from a
    sibling router.
    """
    return SimpleNamespace(id=uuid.UUID(project.uuid), name=project.name)

# ── Phase C — signature endpoint ──────────────────────────────────────────
#
# Per-process random secret. Server restart invalidates every in-flight
# signature; the chat panel re-requests a fresh signature before sending
# attachments. The single-user posture currently in pypsa-gui means the
# signature is advisory — the multimodal wire-in in chat_service does
# NOT verify it. Phase C ships the endpoint so the contract is in place
# for the multi-user mode that will require signing.
_UPLOAD_SIG_SECRET = secrets.token_bytes(32)
_UPLOAD_SIG_TTL_SECONDS = 5 * 60


def _make_upload_signature(
    session_id: str, project: str, file_id: str, sha256: str,
    version: int, expires_at: int,
) -> str:
    payload = f"{session_id}|{project}|{file_id}|{sha256}|{version}|{expires_at}".encode()
    return hmac.new(_UPLOAD_SIG_SECRET, payload, hashlib.sha256).hexdigest()


# Office formats (xlsx/docx) are ZIP archives internally — python-magic
# reports `application/zip` for them because the magic bytes are `PK\x03\x04`
# (the standard zip header). Upgrading via filename extension lets the
# upload flow accept these without dropping the magic-byte safety net for
# truly mislabelled binaries: an `.xlsx` rename of a real EXE still sniffs
# as `application/x-dosexec` and gets rejected by the allowlist below.
_ZIP_EXTENSION_UPGRADES = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xlsm": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xltx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".dotx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _sniff_mime(blob: bytes, declared: str | None, filename: str = "") -> str:
    """
    Magic-byte MIME sniff via python-magic. Falls back to the declared
    MIME (from the multipart Content-Type) when python-magic isn't
    available — a soft-fail so the upload feature is usable in a
    pure-pip environment without libmagic.

    Special case: Office Open XML formats (xlsx, docx, xlsm, xltx, dotx)
    are zip archives. libmagic reports `application/zip` for them; we
    upgrade to the proper Office MIME based on the filename extension
    so the allowlist check accepts them. The upgrade only applies when
    libmagic already says `zip` — a renamed-binary attempt (e.g. `.xlsx`
    on top of a real EXE) sniffs as `application/x-dosexec` and never
    enters this upgrade path.
    """
    sniffed = ""
    try:
        import magic  # python-magic
        sniffed = magic.from_buffer(blob, mime=True) or ""
    except (ImportError, OSError):
        # libmagic missing on this platform — fall through to declared MIME
        pass
    if not sniffed:
        sniffed = declared or "application/octet-stream"
    # Apply the Office-zip upgrade.
    if sniffed == "application/zip" and filename:
        import os as _os
        ext = _os.path.splitext(filename)[1].lower()
        upgraded = _ZIP_EXTENSION_UPGRADES.get(ext)
        if upgraded:
            return upgraded
    return sniffed


def _validate_filename(filename: str | None) -> str:
    """
    Reject obviously-malicious filenames before any disk work. The
    canonical sanitiser in `filename_service.safe_upload_filename`
    handles the rendering form; here we just refuse the worst cases
    early so the error_kind is precise.
    """
    if not filename or not filename.strip():
        raise HTTPException(
            status_code=400,
            detail={
                "error_kind": "invalid_filename",
                "message": "filename is empty",
            },
        )
    # Path-traversal guard. The on-disk path is the sha256 file_id, but
    # rejecting `..` here surfaces a clearer error than letting the
    # sanitiser silently strip it later.
    if ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(
            status_code=400,
            detail={
                "error_kind": "invalid_filename",
                "message": "filename contains path-separator characters",
            },
        )
    return filename


def _upload_kind_or_400(kind: str | None, allowed: frozenset[str], *, default: str | None) -> str | None:
    """
    The `?kind=` query parameter, allowlisted. On upload only `user_upload`,
    `report_template` and `report_roundtrip` may be asked for (`agent_export`
    is assigned by the tools that produce one); on list any known kind
    filters. Anything else
    is 400 `unsupported_upload_kind` — a typo must not silently list nothing
    or file a template as a plain upload.
    """
    if kind is None:
        return default
    if kind not in allowed:
        raise HTTPException(
            status_code=400,
            detail={
                "error_kind": "unsupported_upload_kind",
                "message": (
                    f"upload kind {kind!r} is not supported here; "
                    f"use one of: {', '.join(sorted(allowed))}"
                ),
            },
        )
    return kind


@router.post("/{name}/uploads")
async def post_upload(
    file: UploadFile = File(...),
    kind: str | None = None,
    project: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> JSONResponse:
    """
    Upload a file to the project's ``uploads/`` directory. Idempotent on bytes
    (same SHA256 returns the existing entry's meta). Validates size,
    MIME (sniffed from bytes), and quota before writing.

    ``?kind=report_template`` files the upload as a report template (the
    report viewer's picker lists these; the study-report routes bind one to
    a report); ``?kind=report_roundtrip`` files an exported report the user
    edited in Word, to be merged back by ``POST …/reports/{id}/roundtrip``.
    Only ``user_upload`` (the default), ``report_template`` and
    ``report_roundtrip`` may be asked for — 400 ``unsupported_upload_kind``
    otherwise.

    The ``{name}`` path parameter is consumed by `ProjectAccessDep`, which
    resolves it inside the caller's org and ACL-gates it (404 otherwise). The
    handler never touches the raw parameter — it writes into
    ``project.directory``, so a name that belongs to another org cannot be
    addressed at all.

    A live foreign edit-lock refuses the write (409 `project_locked`) — this
    is a write edge into `project.directory` same as save/rename/delete, and
    was missed by the sweep that added lock enforcement elsewhere in
    this router family. Checked after access resolution, before any bytes
    are read or written to disk.
    """
    _check_project_lock(db, _lock_target(project), user)
    upload_kind = _upload_kind_or_400(kind, UPLOADABLE_KINDS, default="user_upload")
    filename = _validate_filename(file.filename)

    # Bound the read to 25 MB + 1 byte. read_capped from upload_guard
    # already raises HTTPException(413) on overflow with a sensible
    # message; we override the detail to carry error_kind.
    try:
        blob_bytes = await read_capped(file, upload_service.MAX_FILE_BYTES)
    except HTTPException:
        raise HTTPException(
            status_code=413,
            detail={
                "error_kind": "file_too_large",
                "message": (
                    f"file exceeds the {upload_service.MAX_FILE_BYTES // (1024*1024)} MB per-file cap"
                ),
            },
        )

    if len(blob_bytes) == 0:
        raise HTTPException(
            status_code=400,
            detail={"error_kind": "empty_file", "message": "uploaded file is empty"},
        )

    # MIME sniff. Always derive the sniffed value; the declared MIME from
    # the multipart Content-Type is treated as an UNVERIFIED hint.
    declared_mime = file.content_type or mimetypes.guess_type(filename)[0]
    sniffed_mime = _sniff_mime(blob_bytes, declared_mime, filename)
    # GeoJSON / KML sniff as plain JSON / XML / text: upgraded only when the
    # bytes parse as the map import reads them (`resolve_geo_mime`).
    sniffed_mime = upload_service.resolve_geo_mime(blob_bytes, filename, sniffed_mime, declared_mime)

    # The SNIFFED MIME is authoritative — that's what determines how the
    # downstream tools (and Anthropic) treat the bytes. We allowlist-check
    # the sniffed value; a mismatch between declared and sniffed is a
    # diagnostic signal but not, by itself, a security failure (e.g. CSV
    # files declare text/csv but python-magic typically sniffs them as
    # text/plain). The allowlist already rejects mislabelled binaries —
    # an EXE renamed `.pdf` sniffs as application/x-dosexec and is refused.
    if sniffed_mime not in upload_service.ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=400,
            detail={
                "error_kind": "unsupported_mime",
                "message": (
                    f"sniffed MIME {sniffed_mime!r} not in allowlist; supported: "
                    f"{', '.join(sorted(upload_service.ALLOWED_MIME_TYPES))}"
                ),
            },
        )

    meta = upload_service.add_upload(
        name=project.name,
        project_dir=project.directory,
        file_bytes=blob_bytes,
        filename=filename,
        sniffed_mime=sniffed_mime,
        kind=upload_kind,
    )
    return JSONResponse(content=meta.model_dump(), status_code=200)


@router.get("/{name}/uploads")
def get_uploads(kind: str | None = None,
                project: AuthorizedProject = ProjectAccessDep) -> list[dict]:
    """List uploads for the project, newest first; ``?kind=`` filters by kind."""
    list_kind = _upload_kind_or_400(kind, ALL_UPLOAD_KINDS, default=None)
    return [
        m.model_dump()
        for m in upload_service.list_uploads(
            project.name, project_dir=project.directory, kind=list_kind,
        )
    ]


@router.get("/{name}/uploads/{file_id}/meta")
def get_upload_meta_route(
    file_id: str, project: AuthorizedProject = ProjectAccessDep
) -> dict:
    return upload_service.get_upload_meta(
        project.name, file_id, project_dir=project.directory
    ).model_dump()


@router.get("/{name}/uploads/{file_id}/blob")
def get_upload_blob(
    file_id: str,
    project: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
) -> Response:
    """
    Stream the blob. Content-Disposition: inline so a browser previews
    images/PDFs in a new tab instead of forcing a download dialog. The
    UI's download button on agent_export chips sets ?download=1 to
    flip it to attachment.
    """
    # The client may read slowly; the answer holds no connection meanwhile.
    db.close()
    path = upload_service.get_upload_path(
        project.name, file_id, project_dir=project.directory
    )
    meta = upload_service.get_upload_meta(
        project.name, file_id, project_dir=project.directory
    )
    upload_service.refuse_expired_delivery(meta)
    if meta.kind == "agent_export" or meta.assurance_sha256 is not None:
        import hashlib
        from services.assurance_artifacts import verify_chart
        if path.stat().st_size > upload_service.MAX_FILE_BYTES:
            raise HTTPException(413, {"error_kind": "file_too_large"})
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != meta.sha256:
            if meta.assurance_sha256 is not None:
                from services.assurance_artifacts import quarantine
                quarantine(project.directory, file_id, "bytes")
            raise HTTPException(409, {"error_kind": "artifact_evidence_unavailable"})
        checked = verify_chart(project.directory, meta, data, project.uuid)
        headers = {"Content-Disposition": content_disposition(meta.filename, disposition="inline")}
        if isinstance(checked, dict) and checked.get("evidence_status"):
            # A checked chart says whether its evidence was re-verified now (S10).
            headers["X-Checked-Chart"] = checked.get("evidence_note") or "evidence re-verified now"
        if isinstance(checked, dict) and checked.get("scope_status"):
            headers["X-Chart-Scope"] = checked["scope_status"]
        if isinstance(checked, dict) and checked.get("source_status"):
            # A report export whose stored source is gone is served with its note (S4b X3).
            headers["X-Report-Source"] = checked["source_status"]
        # Send the exact checked bytes, avoiding a second file open after validation.
        return Response(content=data, media_type=meta.mime, headers=headers)
    return FileResponse(
        path=str(path),
        media_type=meta.mime,
        filename=meta.filename,
        headers={
            # `meta.filename` is written through `safe_upload_filename`, but rows
            # predating that are still on disk, and defence in depth here costs
            # nothing: the output is byte-identical for an already-safe name.
            "Content-Disposition": content_disposition(
                meta.filename, disposition="inline"
            )
        },
    )


@router.delete("/{name}/uploads/{file_id}")
def delete_upload_route(
    file_id: str,
    project: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> JSONResponse:
    """
    Idempotent delete. Always returns HTTP 200 — the JSON body's
    `deleted` field distinguishes success vs not_found / in_use.

    A live foreign edit-lock refuses the delete (409 `project_locked`) before
    anything on disk is touched — this is the sharp end of the gap this
    router had: a non-holder deleting a file another session is actively
    referencing (e.g. mid multimodal turn).
    """
    _check_project_lock(db, _lock_target(project), user)
    resp = upload_service.delete_upload(
        project.name, file_id, project_dir=project.directory
    )
    return JSONResponse(content=resp.model_dump(exclude_none=True), status_code=200)


@router.get("/{name}/uploads/{file_id}/signature")
def get_upload_signature(
    file_id: str,
    session_id: str,
    project: AuthorizedProject = ProjectAccessDep,
) -> dict:
    """
    Phase C — return an HMAC token binding ``(session_id, project, file_id,
    sha256, version)`` to a 5-minute expiry. The chat panel attaches the
    token to its multimodal turn so a future multi-user backend can
    refuse stale / cross-session references.

    The single-user backend currently treats the token as advisory: it is
    issued but not verified. ``GET /{file_id}/signature?session_id=...`` returns:

        {
          "file_id": str,
          "signature": hex,
          "expires_at": epoch_seconds,
          "sha256": full_hex,
          "version": int
        }

    Refresh by re-requesting before the expiry — the secret rotates on
    server restart, so a long-lived token from a previous boot is rejected.
    """
    meta = upload_service.get_upload_meta(
        project.name, file_id, project_dir=project.directory
    )
    expires_at = int(time.time()) + _UPLOAD_SIG_TTL_SECONDS
    sig = _make_upload_signature(
        session_id=session_id,
        project=project.name,
        file_id=file_id,
        sha256=meta.sha256,
        version=meta.version,
        expires_at=expires_at,
    )
    return {
        "file_id": file_id,
        "signature": sig,
        "expires_at": expires_at,
        "sha256": meta.sha256,
        "version": meta.version,
    }
