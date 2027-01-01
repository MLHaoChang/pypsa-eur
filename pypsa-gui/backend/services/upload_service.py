"""
Chatbot upload storage (Phase A).

Per-project file storage at ``projects/<name>/uploads/<file_id>/`` where
``file_id = sha256(bytes)[:16]``. Two-file layout per upload:

    uploads/<file_id>/
        meta.json   — UploadMeta (schema versioned, blob_ready flag)
        blob        — raw bytes

The blob_ready=true flip is the last write under the per-project lock, so a
crashed upload mid-write is invisible to `list_uploads`. `prune_orphans`
reaps incomplete entries after a 60-second mtime grace period (run by the
router on startup + periodically).

Concurrency contract:
  * Per-project RLock (`_project_upload_lock(name)`) guards the entire
    add / list / delete critical section. Re-entrant so a tool dispatch
    that already holds the lock for a multi-step write doesn't deadlock.
  * The lock is released BEFORE control returns to PyPSA mutation code
    (Phase B integration). The 3-level hierarchy described in the plan
    (chat_state.lock ⊃ upload_lock ⊃ pypsa.lock) is enforced by the
    Phase B caller; this module only owns the middle tier.
  * No cross-project deduplication — each project's uploads/ is
    self-contained. Saves bundle/copy semantics from cross-project
    hardlink complexity.

Idempotency:
  * `add_upload(same_bytes)` returns the existing meta with the original
    `uploaded_at` preserved (first-writer wins) — except an `agent_export`
    re-exported as one: that is a fresh delivery, so its `uploaded_at` moves
    to now (LC48A-TTL-1) and it lists as the newest upload.
  * `delete_upload(missing)` returns success-style no-op via the caller's
    DeleteUploadResponse contract — `add_upload` semantics are dedup,
    `delete_upload` semantics are tombstone.

Quota:
  * Per-project soft cap of 100 MB by default. Walks uploads/ on every add
    to compute current usage — cheap for the expected dozens-of-files
    scale; revisit if a project ends up with thousands.
"""
from __future__ import annotations

import contextvars
import hashlib
import logging
import math
import os
import pathlib
import re
import shutil
import threading
import time
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import HTTPException

from models.upload_schemas import PROMOTABLE_KINDS, DeleteUploadResponse, UploadMeta, UploadKind
from services.filename_service import safe_upload_filename

logger = logging.getLogger(__name__)


# ── Limits ──────────────────────────────────────────────────────────────────
# Per-file 25 MB (locked decision row 1).
MAX_FILE_BYTES = 25 * 1024 * 1024
# Per-project soft cap. 100 MB = ~4 max-size uploads + headroom for exports.
# A future tool will surface usage in `meta` so the UI can show a bar.
DEFAULT_QUOTA_BYTES = 100 * 1024 * 1024
# PDF page cap (Phase C, locked decision row 3) — multimodal blocks are
# built from the first N pages only; the original blob is preserved on disk.
PDF_PAGE_CAP = 100
# Per-image multimodal cap (Phase C) — Anthropic charges per image-token,
# which scales with size. 10 MB matches the plan; 5 MB triggers a frontend
# toast (advisory, not enforced server-side).
MAX_MULTIMODAL_IMAGE_BYTES = 10 * 1024 * 1024
# Per-message multimodal block cap (Phase C) — Anthropic accepts up to
# 100 content blocks, but 20 is generous for typical chat usage and keeps
# token consumption predictable.
MAX_MULTIMODAL_BLOCKS = 20

GEOJSON_MIME = "application/geo+json"
KML_MIME = "application/vnd.google-earth.kml+xml"

# Allowlisted MIME types — sniff result must match one of these. PDFs +
# common images route to Anthropic multimodal (Phase C); Excel + Word
# parse server-side (Phase B). CSV is text/plain but worth allowing as a
# poor-man's tabular input.
ALLOWED_MIME_TYPES = frozenset({
    # Native network files are tool-accessible attachments, never model bytes.
    "application/x-netcdf", "application/x-hdf", "application/x-hdf5", "application/zip",
    # Images (Phase C multimodal)
    "image/png", "image/jpeg", "image/webp", "image/gif",
    # PDFs (Phase C multimodal)
    "application/pdf",
    # Excel (Phase B server-parse)
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",  # .xlsx
    "application/vnd.ms-excel",  # .xls
    # Word (Phase B server-parse)
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",  # .docx
    # CSV / plain text — server-parse to a DataFrame in Phase B.
    "text/csv",
    "text/plain",
    # Map geometry for `import_map_geometry`. Only ever assigned by
    # `resolve_geo_mime`, after the bytes parse as GeoJSON / KML.
    GEOJSON_MIME,
    KML_MIME,
})

# What libmagic (or a browser) reports for a real .geojson / .kml: JSON and
# XML are text, and some browsers send octet-stream for unknown extensions.
# Only these may be upgraded to a geo MIME; anything else (an EXE, a PDF, a
# zip renamed .geojson) keeps its real sniff and the allowlist refuses it.
_GEO_UPGRADABLE = frozenset({
    "application/json", "text/plain", "text/xml", "application/xml",
    "application/octet-stream",
    # The declared type, when libmagic is missing and `_sniff_mime` falls back.
    GEOJSON_MIME, KML_MIME,
})
_GEO_EXTENSIONS = {".geojson": GEOJSON_MIME, ".kml": KML_MIME}


def resolve_geo_mime(blob: bytes, filename: str, sniffed: str, declared: str | None) -> str:
    """
    The MIME to store: a geo MIME for an upload that IS GeoJSON or KML, else
    `sniffed` — except that an unverified geo `sniffed` (the declared-type
    fallback) becomes `application/octet-stream`, which the allowlist refuses.

    A candidate comes from the extension (.geojson / .kml) or the declared
    type, and only when the sniff is one of `_GEO_UPGRADABLE`. The candidate
    holds only if `map_geometry_import.parse_features` (the parser the import
    route runs: size cap, UTF-8, DOCTYPE/entity refusal) reads the bytes as
    that format, so an accepted upload is one the import can read.
    """
    unverified = "application/octet-stream" if sniffed in (GEOJSON_MIME, KML_MIME) else sniffed
    if sniffed not in _GEO_UPGRADABLE:
        return unverified
    ext = os.path.splitext(filename or "")[1].lower()
    candidate = _GEO_EXTENSIONS.get(ext) or (declared if declared in (GEOJSON_MIME, KML_MIME) else None)
    if candidate is None:
        return unverified
    from services import map_geometry_import as mgi
    if len(blob) > mgi.MAX_IMPORT_BYTES:
        raise HTTPException(
            status_code=413,
            detail={
                "error_kind": "file_too_large",
                "message": (
                    f"This map file is larger than {mgi.MAX_IMPORT_BYTES // (1024 * 1024)} MB, "
                    "the most the map import reads. Split it or simplify its geometry, then upload it again."
                ),
            },
        )
    # The parser tells the two formats apart by the first character; pin it
    # to the candidate so a .geojson holding KML (or the reverse) is refused.
    is_xml = blob.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<")
    if is_xml != (candidate == KML_MIME):
        return unverified
    try:
        mgi.parse_features(blob, ".kml" if candidate == KML_MIME else ".geojson")
    except mgi.GeometryImportInvalid:
        return unverified
    return candidate


# ── Per-project lock registry ───────────────────────────────────────────────
# Re-entrant per-project locks keyed by project name. `_locks_master` guards
# the registry itself; once a per-project lock is obtained, the caller holds
# IT (not the master) for the duration of the critical section.
_locks_master = threading.Lock()
_locks: dict[str, threading.RLock] = {}


def _project_upload_lock(name: str) -> threading.RLock:
    """
    Return a re-entrant lock unique to `name`. Cached for the process
    lifetime so two concurrent uploads to the same project serialise on
    the same lock object.
    """
    with _locks_master:
        lock = _locks.get(name)
        if lock is None:
            lock = threading.RLock()
            _locks[name] = lock
        return lock


# ── Path helpers ────────────────────────────────────────────────────────────
@dataclass
class _ProjectPaths:
    project_dir: pathlib.Path
    uploads_dir: pathlib.Path


def _resolve_paths(
    name: str, project_dir: pathlib.Path | None = None
) -> _ProjectPaths:
    """
    Locate a project's ``uploads/`` directory.

    Resolution order, most-trusted first:

      1. **Explicit ``project_dir``** — the caller (an HTTP route) already
         resolved the project through `require_project_access`, so this is an
         *authorized* org-scoped path. Every route in `routers/uploads.py`
         passes it.
      2. **The active context's ``storage_dir``** when ``name`` is what the
         active context is bound to. This is the chat-tool path: the agent acts
         on the project the user activated, and activation is itself
         ACL-checked, so the directory inherits that authorization.
      3. ``PROJECTS_DIR / name`` via `_safe_project_dir`. A path-traversal
         guard, NOT an authorization check — the projects root is shared, so
         this resolves any org's project by name. It survives only for
         unbound/legacy callers and tests; nothing reachable from an HTTP route
         lands here any more. Step 1 retires it with the legacy-flat readers.
    """
    if project_dir is not None:
        return _ProjectPaths(project_dir=project_dir, uploads_dir=project_dir / "uploads")

    from services.pypsa_service import PyPSAService
    ctx = PyPSAService.get_active_context()
    if name and ctx.loaded_project == name and ctx.storage_dir:
        base = pathlib.Path(ctx.storage_dir)
        return _ProjectPaths(project_dir=base, uploads_dir=base / "uploads")

    # Lazy import — routers/projects imports this module's parent service
    # chain in turn, so a top-level import here would create a cycle.
    from routers.projects import _safe_project_dir
    resolved = _safe_project_dir(name)
    return _ProjectPaths(project_dir=resolved, uploads_dir=resolved / "uploads")


# `file_id` is minted by `_file_id_for` below as sha256(bytes)[:16] — exactly
# 16 lowercase hex characters, always. Every other function here USES a
# file_id supplied by a caller, and until this guard existed none of them
# checked it, so `uploads_dir / file_id` accepted `..` and addressed the
# project directory itself. `shutil.rmtree` on that destroyed the project.
#
# This is an ALLOWLIST of what a real file_id looks like, deliberately, not a
# blocklist of traversal tricks. A blocklist here would be fail-OPEN for every
# form nobody thought of; the allowlist is fail-CLOSED for everything that is
# not literally a hash we minted. `..`, `%2e%2e` (post-decode), slashes,
# absolute paths, uppercase and wrong lengths all fail it without being
# enumerated.
# `\A`/`\Z` and NOT `$`: `$` also matches immediately before a trailing
# newline, so `"<16 hex>\n"` would pass a `$`-anchored pattern. Anchored in
# the PATTERN rather than relying on `fullmatch` at the call site, so the
# guard survives a later refactor to `.match()`/`.search()` — an unanchored
# pattern under `.match()` is a PREFIX match, and `<16 hex>/../../etc`
# begins with 16 hex characters.
_FILE_ID_RE = re.compile(r"\A[0-9a-f]{16}\Z")


def _safe_file_dir(
    paths: _ProjectPaths, file_id: str, *, op: str
) -> pathlib.Path | None:
    """
    The single chokepoint every `file_id` consumer must pass through.

    Returns the upload's directory, or ``None`` if `file_id` is not one we
    could have minted. Callers decide how to refuse — the read paths raise
    404, `delete_upload` returns its `not_found` body — but NONE of them may
    build a path from an unvalidated `file_id`.

    Two independent checks, because they fail differently:
      1. The regex, which forbids traversal by construction.
      2. A containment check on the RESOLVED path, which the regex cannot do:
         a symlink at `uploads/<valid-hex>` pointing outside the uploads dir
         passes the regex and still escapes. `resolve()` follows it; a parent
         that is not the uploads dir is refused.

    Refusals are logged. A malformed file_id is never a normal client
    mistake — the id is machine-generated at both call sites — so an attempt
    is worth seeing in the log rather than silently absorbing.
    """
    if not isinstance(file_id, str) or not _FILE_ID_RE.fullmatch(file_id):
        logger.warning("upload: refused malformed file_id %r on %s", file_id, op)
        return None
    file_dir = paths.uploads_dir / file_id
    try:
        if file_dir.resolve().parent != paths.uploads_dir.resolve():
            logger.warning(
                "upload: refused file_id %r on %s — resolves outside the "
                "uploads dir (symlink?)", file_id, op,
            )
            return None
    except OSError as exc:
        logger.warning("upload: refused file_id %r on %s — %s", file_id, op, exc)
        return None
    return file_dir


def _upload_not_found(name: str, file_id: str) -> HTTPException:
    """
    Refusals are indistinguishable from a genuine miss ON THE WIRE, on
    purpose: a caller probing for traversal learns nothing about the
    filesystem it could not already guess. The distinction lives in the log,
    where a defender can see it, not in the response, where an attacker can.
    """
    return HTTPException(
        status_code=404,
        detail={
            "error_kind": "upload_not_found",
            "message": f"no upload {file_id!r} in project {name!r}",
        },
    )


# A copilot delivery (an `agent_export` file and its download link) lives 7 days
# from when it was made or last re-exported (owner decision LC48A-TTL-1). After
# that the delivery tools and the download refuse it 410 delivery_expired; the
# file stays on disk, and exporting the same content again makes a fresh one.
DELIVERY_TTL_SECONDS = 7 * 24 * 3600


def delivery_expires_at(meta: UploadMeta) -> str | None:
    """The last instant an `agent_export` download is served (ISO, UTC), else None.

    Matches `refuse_expired_delivery`: served while age <= TTL. Other kinds
    never expire, so they carry no date.
    """
    if meta.kind != "agent_export" or not math.isfinite(meta.uploaded_at):
        return None
    instant = meta.uploaded_at + DELIVERY_TTL_SECONDS
    return datetime.fromtimestamp(instant, UTC).isoformat()


def refuse_expired_delivery(meta: UploadMeta, *, now: float | None = None) -> None:
    """Raise 410 `delivery_expired` for an `agent_export` older than the TTL.

    Other kinds (the person's own uploads, templates, round-trip copies) never
    expire. Nothing is written or deleted.
    """
    if meta.kind != "agent_export":
        return
    age = (time.time() if now is None else now) - meta.uploaded_at
    # A non-finite age (a NaN or infinite recorded time) is not a known-fresh
    # delivery, so it reads as expired: `NaN > TTL` alone would serve it forever.
    if not math.isfinite(age) or age > DELIVERY_TTL_SECONDS:
        raise HTTPException(
            status_code=410,
            detail={
                "error_kind": "delivery_expired",
                "message": (
                    f"'{meta.filename}' was delivered more than 7 days ago and "
                    "its download has expired."
                ),
                "hint": "export it again for a fresh delivery",
            },
        )


def _file_id_for(blob_bytes: bytes) -> tuple[str, str]:
    """Return (file_id_short, sha256_full) for `blob_bytes`."""
    h = hashlib.sha256(blob_bytes).hexdigest()
    return h[:16], h


def _probe_pdf_page_count(blob_bytes: bytes) -> tuple[int | None, bool]:
    """
    Return ``(page_count, truncated_flag)`` for a PDF blob.

    Used at upload time so the meta.json records the page count and
    whether multimodal pass-through would need to truncate to the first
    ``PDF_PAGE_CAP`` pages. The original blob is always preserved on disk
    unchanged; truncation only happens in-memory in Phase C's multimodal
    block builder.

    Returns ``(None, False)`` on any pypdf error so a malformed PDF still
    uploads cleanly — the multimodal builder will surface the failure
    later if the agent tries to attach it.
    """
    try:
        from pypdf import PdfReader
        reader = PdfReader(io_module_BytesIO_compat(blob_bytes), strict=False)
        n = len(reader.pages)
        return n, n > PDF_PAGE_CAP
    except Exception:  # noqa: BLE001 — pypdf raises a bag of exception types
        return None, False


def io_module_BytesIO_compat(blob: bytes):
    """
    Local import wrapper so `_probe_pdf_page_count` doesn't drag a top-
    level `io` import into the module just for the page-count probe.
    """
    import io as _io
    return _io.BytesIO(blob)


# ── Atomic helpers ──────────────────────────────────────────────────────────
def _atomic_write_bytes(dest: pathlib.Path, data: bytes) -> None:
    """Write `data` to `dest` atomically via tmp + os.replace."""
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, dest)


def _atomic_write_meta(dest: pathlib.Path, meta: UploadMeta) -> None:
    """Serialise `meta` as JSON and write atomically."""
    payload = meta.model_dump_json(indent=2).encode("utf-8")
    _atomic_write_bytes(dest, payload)


def _read_meta(meta_path: pathlib.Path) -> UploadMeta | None:
    """Read meta.json into UploadMeta. None on missing / malformed."""
    if not meta_path.exists():
        return None
    try:
        raw = meta_path.read_text(encoding="utf-8")
        return UploadMeta.model_validate_json(raw)
    except Exception:  # noqa: BLE001 — corrupt JSON is recoverable; log + drop
        logger.warning("upload: malformed meta.json at %s — treating as orphan", meta_path)
        return None


# ── Quota ───────────────────────────────────────────────────────────────────
def _current_usage_bytes(uploads_dir: pathlib.Path) -> int:
    """Walk uploads_dir and sum the size of every blob file."""
    if not uploads_dir.exists():
        return 0
    total = 0
    for sub in uploads_dir.iterdir():
        blob = sub / "blob"
        if blob.exists():
            try:
                total += blob.stat().st_size
            except OSError:
                continue
    return total


# ── Public API ──────────────────────────────────────────────────────────────
# Issue 04 S3 (GK B (26) X5): the file_id of each upload added in THIS call's
# context, a dedup hit included (an unchanged network exports the same bytes,
# which land on the same content-addressed file), so an export's read-back
# finds its own file and never another session's.
_UPLOAD_WATCH: contextvars.ContextVar[list | None] = contextvars.ContextVar(
    "upload_watch", default=None
)


def _note_upload(meta: UploadMeta) -> None:
    watch = _UPLOAD_WATCH.get()
    if watch is not None:
        watch.append(meta.file_id)


def watch_uploads() -> tuple[list, contextvars.Token]:
    """Start recording the file_ids this context adds; returns (list, token)."""
    watched: list = []
    return watched, _UPLOAD_WATCH.set(watched)


def unwatch_uploads(token: contextvars.Token) -> None:
    """Stop recording; a token from another context is ignored."""
    try:
        _UPLOAD_WATCH.reset(token)
    except ValueError:
        _UPLOAD_WATCH.set(None)


UPLOAD_LOCK_FILE = ".uploads.lock"
UPLOAD_LOCK_TIMEOUT_S = 10


def add_upload(
    name: str,
    file_bytes: bytes,
    filename: str,
    sniffed_mime: str,
    kind: UploadKind = "user_upload",
    quota_bytes: int = DEFAULT_QUOTA_BYTES,
    project_dir: pathlib.Path | None = None,
    assurance_sha256: str | None = None,
) -> UploadMeta:
    """
    Add `file_bytes` to `name`'s uploads dir. Idempotent on bytes — same
    sha256 returns the existing meta unchanged. Caller is responsible
    for size + MIME validation BEFORE this call; this function only
    enforces the quota.

    Raises:
        HTTPException(507, error_kind="upload_quota_exceeded") on quota.
        HTTPException(409, error_kind="upload_busy") when another process
            holds the project's upload lock past the timeout.
        HTTPException(500, error_kind="file_integrity_error") on a
            hash-collision-style dedup mismatch (effectively impossible
            in practice but caught to fail loudly).
    """
    paths = _resolve_paths(name, project_dir)
    paths.uploads_dir.mkdir(parents=True, exist_ok=True)
    file_id, sha256_full = _file_id_for(file_bytes)
    safe_name = safe_upload_filename(filename, ext=pathlib.Path(filename).suffix.lstrip("."))

    # The RLock serialises threads of this process; the file lock serialises
    # API processes, so two of them storing the same bytes cannot both miss the
    # sha256 dedup (GK B ruling #1070). The lock file sits beside `uploads/`,
    # not in it, so the upload listing and quota walk never see it.
    from harness.durable import file_lock

    with _project_upload_lock(name):
        try:
            with file_lock(
                paths.project_dir / UPLOAD_LOCK_FILE,
                timeout=UPLOAD_LOCK_TIMEOUT_S,
                busy="upload lock busy",
            ):
                return _add_upload_locked(
                    name, file_bytes, safe_name, sniffed_mime, kind, quota_bytes,
                    paths, file_id, sha256_full, assurance_sha256,
                )
        except TimeoutError:
            raise HTTPException(
                status_code=409,
                detail={
                    "error_kind": "upload_busy",
                    "message": (
                        f"another process is storing an upload for project '{name}'; "
                        "nothing was stored"
                    ),
                    "hint": "retry in a few seconds",
                },
            ) from None


def _add_upload_locked(
    name, file_bytes, safe_name, sniffed_mime, kind, quota_bytes,
    paths, file_id, sha256_full, assurance_sha256,
) -> UploadMeta:
    """The body of `add_upload`, run with both locks held."""
    file_dir = paths.uploads_dir / file_id
    meta_path = file_dir / "meta.json"
    blob_path = file_dir / "blob"
    # Dedup hit: existing meta + ready blob → return as-is — except that a
    # user upload re-sent AS A TEMPLATE (or as a round-trip copy) is
    # promoted to that kind, so the report viewer's picker (which lists
    # one kind only) shows it. Never the other direction: a template
    # stays a template, a round-trip copy stays one.
    existing = _read_meta(meta_path)
    if existing is not None and existing.blob_ready:
        if existing.sha256 != sha256_full:
            raise HTTPException(
                status_code=500,
                detail={
                    "error_kind": "file_integrity_error",
                    "message": (
                        f"existing meta.json for {file_id} has sha256 "
                        f"{existing.sha256[:16]}... but new bytes hash to "
                        f"{sha256_full[:16]}... — possible disk corruption"
                    ),
                },
            )
        if kind in PROMOTABLE_KINDS and existing.kind == "user_upload":
            existing = existing.model_copy(update={"kind": kind})
            _atomic_write_meta(meta_path, existing)
        if assurance_sha256 is not None and existing.assurance_sha256 != assurance_sha256:
            existing = existing.model_copy(update={"assurance_sha256": assurance_sha256})
            _atomic_write_meta(meta_path, existing)
        if kind == "agent_export" and existing.kind == "agent_export":
            # Exporting the same content again is a fresh delivery: its
            # 7-day clock restarts (LC48A-TTL-1).
            existing = existing.model_copy(update={"uploaded_at": time.time()})
            _atomic_write_meta(meta_path, existing)
        _note_upload(existing)
        return existing

    # Quota check — only on a fresh upload (dedup hit doesn't grow disk).
    usage = _current_usage_bytes(paths.uploads_dir)
    if usage + len(file_bytes) > quota_bytes:
        raise HTTPException(
            status_code=507,
            detail={
                "error_kind": "upload_quota_exceeded",
                "message": (
                    f"project '{name}' would exceed the {quota_bytes // (1024*1024)} MB "
                    f"upload quota ({usage // (1024*1024)} MB used + "
                    f"{len(file_bytes) // (1024*1024)} MB new)"
                ),
                "hint": "delete unused uploads via the chat panel chip strip",
            },
        )

    # Fresh upload path.
    file_dir.mkdir(parents=True, exist_ok=True)

    uploaded_at = time.time()
    # Phase C — PDF page-count metadata. Recorded on upload so the
    # multimodal block builder can refuse / truncate without re-parsing.
    # Schema bumps to v2 only when these optional fields are set; v1
    # readers ignore them via `extra="ignore"`.
    page_count = None
    truncated_flag: bool | None = None
    schema_v = 1
    if sniffed_mime == "application/pdf":
        page_count, was_truncated = _probe_pdf_page_count(file_bytes)
        if page_count is not None:
            schema_v = 2
            truncated_flag = was_truncated
    meta = UploadMeta(
        schema_version=schema_v,
        file_id=file_id,
        filename=safe_name,
        mime=sniffed_mime,
        size=len(file_bytes),
        sha256=sha256_full,
        kind=kind,
        uploaded_at=uploaded_at,
        blob_ready=False,
        version=1,
        page_count=page_count,
        truncated_to_100_pages=truncated_flag,
        assurance_sha256=assurance_sha256,
    )
    # Write meta (blob_ready=false) → write blob → flip meta.blob_ready=true.
    # An orphan blob without a meta is invisible to list_uploads.
    _atomic_write_meta(meta_path, meta)
    _atomic_write_bytes(blob_path, file_bytes)
    meta = meta.model_copy(update={"blob_ready": True})
    _atomic_write_meta(meta_path, meta)
    _note_upload(meta)
    return meta


def list_uploads(name: str, *, project_dir: pathlib.Path | None = None,
                 kind: UploadKind | None = None) -> list[UploadMeta]:
    """
    Return all blob_ready=true uploads for `name`, newest first by
    uploaded_at — only those of `kind` when one is given (the report
    viewer's template picker asks for `report_template`). Missing uploads/
    dir → []. Holds the per-project lock for the read so a concurrent
    delete can't surface a half-removed entry.
    """
    paths = _resolve_paths(name, project_dir)
    if not paths.uploads_dir.exists():
        return []

    with _project_upload_lock(name):
        out: list[UploadMeta] = []
        for sub in paths.uploads_dir.iterdir():
            if not sub.is_dir():
                continue
            meta = _read_meta(sub / "meta.json")
            if meta is None:
                continue
            if not meta.blob_ready:
                continue
            if not (sub / "blob").exists():
                # Meta is committed but blob vanished — skip gracefully,
                # leave the dir for prune_orphans to clean up.
                continue
            if kind is not None and meta.kind != kind:
                continue
            out.append(meta)
        out.sort(key=lambda m: m.uploaded_at, reverse=True)
        return out


def get_upload_meta(name: str, file_id: str, *, project_dir: pathlib.Path | None = None) -> UploadMeta:
    """
    Return the UploadMeta for `file_id`. Raises 404 with
    error_kind=upload_not_found on missing.
    """
    paths = _resolve_paths(name, project_dir)
    file_dir = _safe_file_dir(paths, file_id, op="get_upload_meta")
    if file_dir is None:
        raise _upload_not_found(name, file_id)
    with _project_upload_lock(name):
        meta = _read_meta(file_dir / "meta.json")
        if meta is None or not meta.blob_ready:
            raise _upload_not_found(name, file_id)
        return meta


def get_upload_path(name: str, file_id: str, *, project_dir: pathlib.Path | None = None) -> pathlib.Path:
    """
    Return the absolute path to the blob for `file_id`. Validates the
    meta is present and blob_ready. Used by the streaming download
    endpoint to keep the path-construction logic centralised.
    """
    paths = _resolve_paths(name, project_dir)
    file_dir = _safe_file_dir(paths, file_id, op="get_upload_path")
    if file_dir is None:
        raise _upload_not_found(name, file_id)
    blob = file_dir / "blob"
    # Validate via meta read (raises 404 on missing). Forward `project_dir` or
    # the check would resolve a DIFFERENT directory than the blob path above.
    get_upload_meta(name, file_id, project_dir=project_dir)
    if not blob.exists():
        raise HTTPException(
            status_code=404,
            detail={
                "error_kind": "upload_not_found",
                "message": f"meta present for {file_id!r} but blob missing — corrupt state",
            },
        )
    return blob


def get_upload_bytes(name: str, file_id: str, *, project_dir: pathlib.Path | None = None) -> bytes:
    """Convenience wrapper for tools that need the raw bytes (Phase C)."""
    return get_upload_path(name, file_id, project_dir=project_dir).read_bytes()


# ALT-05: how much of a plain-text attachment a chat turn quotes to the model.
MAX_INLINE_TEXT_CHARS = 6000


def read_text_excerpt(
    name: str, file_id: str, *, limit: int = MAX_INLINE_TEXT_CHARS,
    project_dir: pathlib.Path | None = None,
) -> tuple[str, bool] | None:
    """The first `limit` characters of an upload read as UTF-8 text, and
    whether the file holds more. None when the bytes do not read as text (a
    NUL byte, or not UTF-8). Reads at most 4 bytes a character plus one, never
    the whole blob; control characters other than newline and tab become
    spaces, so the excerpt cannot carry terminal or bidi tricks into a prompt."""
    path = get_upload_path(name, file_id, project_dir=project_dir)
    budget = 4 * limit + 1
    with path.open("rb") as fh:
        raw = fh.read(budget)
    more = len(raw) == budget
    if b"\x00" in raw:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        # A cut inside the last character is not a broken file.
        if not more or exc.start < len(raw) - 3:
            return None
        text = raw[: exc.start].decode("utf-8")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(ch if ch in "\n\t" or (ch.isprintable() and unicodedata.category(ch) != "Cf") else " "
                   for ch in text)
    return text[:limit], more or len(text) > limit


def delete_upload(name: str, file_id: str, *, project_dir: pathlib.Path | None = None) -> DeleteUploadResponse:
    """
    Remove the upload dir. Idempotent — missing file → not_found
    response with HTTP 200 (caller switches on `deleted` field).
    """
    paths = _resolve_paths(name, project_dir)
    file_dir = _safe_file_dir(paths, file_id, op="delete_upload")
    if file_dir is None:
        # `not_found` rather than a raise: it is TRUE (no such upload exists),
        # it keeps this endpoint's documented always-200 contract, and it
        # keeps the chat tool's return shape. What matters is that the
        # refusal happens BEFORE rmtree, not what we call it afterwards.
        return DeleteUploadResponse(deleted=False, file_id=file_id, reason="not_found")
    with _project_upload_lock(name):
        if not file_dir.exists():
            return DeleteUploadResponse(deleted=False, file_id=file_id, reason="not_found")
        try:
            shutil.rmtree(file_dir)
        except OSError as exc:
            logger.warning("upload: delete %s failed: %s", file_dir, exc)
            return DeleteUploadResponse(deleted=False, file_id=file_id, reason="in_use")
        return DeleteUploadResponse(deleted=True, file_id=file_id)


def get_upload_bytes_truncated_pdf(
    name: str, file_id: str, page_cap: int = PDF_PAGE_CAP,
) -> tuple[bytes, bool]:
    """
    For PDFs with more than ``page_cap`` pages, return ``(truncated_bytes,
    True)`` — a fresh in-memory PDF containing only the first ``page_cap``
    pages. Otherwise return ``(original_bytes, False)``. The on-disk blob
    is NEVER modified.

    Used by the Phase C multimodal block builder so a 200-page PDF
    doesn't blow Anthropic's per-message token cap on the cached system
    prompt + tools + new content.
    """
    raw = get_upload_bytes(name, file_id)
    meta = get_upload_meta(name, file_id)
    if meta.mime != "application/pdf":
        return raw, False
    pages = meta.page_count or 0
    if pages <= page_cap:
        return raw, False
    try:
        from pypdf import PdfReader, PdfWriter
        reader = PdfReader(io_module_BytesIO_compat(raw), strict=False)
        writer = PdfWriter()
        for i in range(min(page_cap, len(reader.pages))):
            writer.add_page(reader.pages[i])
        out = io_module_BytesIO_compat(b"")
        writer.write(out)
        return out.getvalue(), True
    except Exception:  # noqa: BLE001 — fall back to original on any pypdf error
        return raw, False


def build_multimodal_content_blocks(
    name: str, file_ids: list[str],
) -> list[dict]:
    """
    Materialise Anthropic multimodal content blocks for `file_ids` (in the
    order given). Caller MUST append the user text block AFTER this list.

    Block ordering matches `file_ids` exactly — no server-side reordering.

    Raises:
        HTTPException(400, too_many_multimodal_blocks) if > MAX_MULTIMODAL_BLOCKS.
        HTTPException(404, upload_not_found) per file_id with no meta.
        HTTPException(413, image_too_large) if any image exceeds the cap.
        HTTPException(415, mime_not_allowlisted_for_multimodal) for xlsx/docx/csv.

    Empty `file_ids` returns an empty list. PDFs longer than PDF_PAGE_CAP
    are truncated in-memory (original blob preserved). Image MIMEs map to
    Anthropic's `image` block; PDFs to `document`.
    """
    import base64 as _b64

    if not file_ids:
        return []
    if len(file_ids) > MAX_MULTIMODAL_BLOCKS:
        raise HTTPException(
            status_code=400,
            detail={
                "error_kind": "too_many_multimodal_blocks",
                "message": (
                    f"requested {len(file_ids)} multimodal blocks; cap is "
                    f"{MAX_MULTIMODAL_BLOCKS} per turn"
                ),
            },
        )

    image_mimes = {"image/png", "image/jpeg", "image/webp", "image/gif"}
    blocks: list[dict] = []
    for file_id in file_ids:
        meta = get_upload_meta(name, file_id)  # raises 404 on missing
        if meta.mime in image_mimes:
            if meta.size > MAX_MULTIMODAL_IMAGE_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail={
                        "error_kind": "image_too_large",
                        "message": (
                            f"image {meta.filename!r} is "
                            f"{meta.size // (1024 * 1024)} MB; cap is "
                            f"{MAX_MULTIMODAL_IMAGE_BYTES // (1024 * 1024)} MB"
                        ),
                    },
                )
            raw = get_upload_bytes(name, file_id)
            blocks.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": meta.mime,
                    "data": _b64.b64encode(raw).decode("ascii"),
                },
            })
            continue
        if meta.mime == "application/pdf":
            payload, _truncated = get_upload_bytes_truncated_pdf(name, file_id)
            blocks.append({
                "type": "document",
                "source": {
                    "type": "base64",
                    "media_type": "application/pdf",
                    "data": _b64.b64encode(payload).decode("ascii"),
                },
            })
            continue
        # Excel / Word / CSV — agent should use the read_excel_sheet tool
        # instead of the multimodal channel.
        raise HTTPException(
            status_code=415,
            detail={
                "error_kind": "mime_not_allowlisted_for_multimodal",
                "message": (
                    f"MIME {meta.mime!r} is not supported as a multimodal "
                    f"attachment. Use read_excel_sheet / read_upload_meta "
                    f"for Excel/CSV/Word files instead."
                ),
            },
        )
    return blocks


def prune_orphans(
    name: str,
    grace_seconds: float = 60.0,
    *,
    project_dir: pathlib.Path | None = None,
) -> int:
    """
    Reap upload subdirs whose meta.json is missing OR whose blob_ready
    is False AND whose dir mtime is older than `grace_seconds`. The
    grace period stops a concurrent in-progress upload from being
    pruned mid-write.

    Returns the number of subdirs removed.
    """
    paths = _resolve_paths(name, project_dir)
    if not paths.uploads_dir.exists():
        return 0
    cutoff = time.time() - grace_seconds
    reaped = 0
    with _project_upload_lock(name):
        for sub in paths.uploads_dir.iterdir():
            if not sub.is_dir():
                continue
            try:
                mtime = sub.stat().st_mtime
            except OSError:
                continue
            if mtime > cutoff:
                continue
            meta_path = sub / "meta.json"
            meta = _read_meta(meta_path)
            if meta is not None and meta.blob_ready:
                continue
            # Orphan — partial write or stale failed upload. Drop it.
            try:
                shutil.rmtree(sub)
                reaped += 1
            except OSError as exc:
                logger.warning("upload: prune %s failed: %s", sub, exc)
    return reaped
