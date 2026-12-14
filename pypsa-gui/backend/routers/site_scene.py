"""
The Site 3D native scene routes (SC-01a; D01/D02 in
`.scratch/site-scene-generation/sc-00-n/decisions.md`, contracts.md §5).

  * ``GET/PUT /{name}/site-anchor``: the confirmed site anchor (revisioned sidecar).
  * ``GET  /{name}/sites/{site_id}/scene``: the canonical scene, or ``unadopted``.
  * ``GET  /{name}/sites/{site_id}/scene/results``: SC-03 native results on buildings and groups (D07).
  * ``POST /{name}/sites/{site_id}/scene/adopt``: explicit, digest-checked adoption.
  * ``POST /{name}/sites/{site_id}/scene/proposals``: an in-request native preview.
  * ``POST /{name}/sites/{site_id}/scene/exports``: SC-04 GLB + manifest zip download (a read).
  * ``GET  …/proposals/{proposal_id}``, ``POST …/apply``, ``POST …/cancel``.

Every route authorizes ``{name}`` with ``ProjectAccessDep`` (404 for a project
the caller may not see). Every write checks the native edit lock first
(``_check_project_lock``: 409 ``project_locked``, never acquiring), then the
scene service takes its per-project mutex across check and write. Request
bodies are size-checked on their raw bytes before JSON parsing (413
``resource_limit``). None of these routes is a chat tool before SC-07
(``services/not_via_chat.py``). Errors are ``{detail: {error_kind, message, …}}``
with one status per kind (``services/site_scene/contract.py``).
"""
from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session as DBSession

from db.models import User
from db.session import get_db
from deps import optional_user
from routers.deps import AuthorizedProject, ProjectAccessDep
from services import site_service
from services.site_scene import anchor, native, proposals, store
from services.site_scene.contract import SceneError

router = APIRouter()

# Raw request-body caps, checked before JSON parsing. A proposal carries at
# most `native.MAX_BUILDINGS` footprints; its preview is capped at 4 MiB, and
# the request that produces it gets the same cap.
MAX_SMALL_BODY = 4 * 1024
MAX_PROPOSAL_BODY = 4 * 1024 * 1024


async def _call(fn, *args) -> Any:
    """Run a blocking service call (file I/O, the scene mutex) off the event loop.
    A `SceneError` reaches `main._scene_error_as_its_status`, which answers with
    its status and `{detail: {error_kind, message, …}}`."""
    return await run_in_threadpool(fn, *args)


def _too_large(cap: int, actual: int) -> SceneError:
    return SceneError("resource_limit", f"Too large: the request is over the {native.size_text(cap)} limit",
                      {"limit": "request_bytes", "max": cap, "actual": actual})


async def _json_body(request: Request, cap: int) -> Any:
    """The parsed body; refused on size before reading past `cap` (declared length first, then streamed)."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > cap:
        raise _too_large(cap, int(declared))
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > cap:
            raise _too_large(cap, size)
        chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):    # deeply nested `[` under the size cap raises RecursionError
        raise SceneError("invalid_input", "The request is not valid JSON") from None


def _check_lock(project: AuthorizedProject, db: DBSession, user: User | None) -> None:
    from routers.projects import _check_project_lock
    try:
        target = SimpleNamespace(id=uuid.UUID(project.uuid), name=project.name)
    except (TypeError, ValueError):
        return          # no registry row, no lock (as routers/flow.py's ack)
    _check_project_lock(db, target, user)


def _owner(user: User | None) -> str | None:
    return str(user.id) if user is not None else None


def _site_known(project: AuthorizedProject, site_id: str) -> None:
    """404 for a malformed or unknown Site id, before any scene I/O."""
    try:
        site_service.site_dir(project.directory, site_id)
        store.legacy_site_digest(site_service.read_sites(project.directory), site_id)
    except site_service.SitesInvalid:
        raise SceneError("not_found", "Site not found") from None


@router.get("/{name}/site-anchor")
def get_site_anchor(project: AuthorizedProject = ProjectAccessDep) -> dict:
    return anchor.read_anchor(project.directory)


@router.put("/{name}/site-anchor")
async def put_site_anchor(request: Request, project: AuthorizedProject = ProjectAccessDep,
                          db: DBSession = Depends(get_db),
                          user: User | None = Depends(optional_user)) -> dict:
    _check_lock(project, db, user)
    body = await _json_body(request, MAX_SMALL_BODY)
    if not isinstance(body, dict):
        raise SceneError("invalid_input", "Site coordinates: send anchor and expected_revision")
    doc = await _call(anchor.write_anchor, project.directory, body.get("anchor"), body.get("expected_revision"))
    stored = doc.get("anchor")
    if stored and stored.get("confirmed"):
        # One site location: the buses that were never placed take it (DC COH 06).
        from services import site_location_apply

        await run_in_threadpool(site_location_apply.apply_confirmed_anchor,
                                project.name, stored["lat"], stored["lng"])
        await run_in_threadpool(site_location_apply.rederive_ambient,
                                project.name, project.directory, stored["lat"])
    return doc


def _unbound_keys(project: AuthorizedProject, scene: dict) -> list[str] | None:
    """
    Placement and footprint keys (`<Class>:<name>`) whose component is not in
    the open network, or whose bound instance is gone (D06): the visible trace
    of a rename/delete hook whose scene write failed. None when the project is not the open one (not checked).
    """
    from services import site_bindings
    from services.pypsa_service import PyPSAService

    keys = set(scene["site"].get("placements") or {}) | set(scene.get("asset_footprints") or {})
    try:
        bindings = site_service.read_sites(project.directory).get("bindings") or {}
    except PermissionError:
        bindings = {}
    with PyPSAService.get_lock():
        n = site_bindings.open_network(project.directory)      # resolved under the lock: no switch in between
        if n is None:
            return None
        stale = site_bindings.stale_keys(n, keys, bindings)
        unbound = []
        for key in sorted(keys):
            cls, _, comp = key.partition(":")
            try:
                known = comp in n.components[cls].static.index
            except (KeyError, AttributeError):
                known = False                   # not a component class this network has
            # A same-name component that is not the instance the key was bound to (D06) is unbound too.
            if not known or key in stale:
                unbound.append(key)
    return unbound


@router.get("/{name}/sites/{site_id}/scene")
def get_scene(site_id: str, project: AuthorizedProject = ProjectAccessDep,
              user: User | None = Depends(optional_user)) -> dict:
    _site_known(project, site_id)
    with store.project_lock(project.directory):
        scene = store.read_scene(project.directory, site_id)
        if scene["state"] == "unadopted":
            # SC-01b: the adoption digest, from the same function adopt checks.
            # The browser cannot rebuild Python's canonical JSON (47.0 reads as 47).
            scene = {**scene, "digest": store.legacy_site_digest(site_service.read_sites(project.directory), site_id)}
    if scene["state"] == "enabled":
        from services.site_scene import chat

        # SC-07 S5 (GK B J4, J5): the caller's own previews a Resume can report; never another
        # owner's. No server-side cache on this route, so the list is per request and per sign-in.
        scene = {**scene, "unbound_keys": _unbound_keys(project, scene), **_read_back(project, scene),
                 "my_previews": chat.my_previews(project, _owner(user), site_id)}
    return scene


def _read_back(project: AuthorizedProject, scene: dict) -> dict:
    """SC-02a: each association by its uid, with live name and status; `not_checked` when the project is not open."""
    from services import site_bindings
    from services.pypsa_service import PyPSAService
    from services.site_scene import associations

    with PyPSAService.get_lock():
        n = site_bindings.open_network(project.directory)      # resolved under the lock: no switch in between
        return associations.read_back(scene, n)


@router.get("/{name}/sites/{site_id}/scene/results")
def get_scene_results(site_id: str, snapshot: str | None = None, period: str | None = None,
                      run: str | None = None, window_from: str | None = None, window_to: str | None = None,
                      project: AuthorizedProject = ProjectAccessDep) -> dict:
    """SC-03 (D07): native results at one exact snapshot on the scene's buildings and groups. Read only:
    no solve, write, mint or dirty mark; every unresolved number is `{value: null, available: false, reason}`."""
    from services import site_bindings
    from services.pypsa_service import PyPSAService
    from services.site_scene import results

    _site_known(project, site_id)
    with store.project_lock(project.directory):
        scene = store.read_scene(project.directory, site_id)
    if scene["state"] != "enabled":
        raise SceneError("not_found", "This site has no 3D scene yet: create it first")
    with PyPSAService.get_lock():
        n = site_bindings.open_network(project.directory)      # resolved under the lock: no switch in between
        query = None if n is None else results.parse_query(n, snapshot=snapshot, period=period,
                                                           window_from=window_from, window_to=window_to)
        verdict = results.gate(PyPSAService.get_active_context(), n, run)
        payload = results.project(scene, n, gate=verdict, query=query)
    return {"project": project.name, "site_id": site_id, "scene_revision": scene["revision"], **payload}


@router.post("/{name}/sites/{site_id}/scene/adopt")
async def adopt_scene(site_id: str, request: Request, project: AuthorizedProject = ProjectAccessDep,
                      db: DBSession = Depends(get_db),
                      user: User | None = Depends(optional_user)) -> dict:
    _check_lock(project, db, user)
    body = await _json_body(request, MAX_SMALL_BODY)
    await run_in_threadpool(_site_known, project, site_id)
    digest = body.get("expected_digest") if isinstance(body, dict) else None
    if not isinstance(digest, str):
        raise SceneError("invalid_input", "Adopt: expected_digest is required", {"field": "expected_digest"})
    await _call(store.adopt, project.directory, site_id, digest)
    return await _call(store.read_scene, project.directory, site_id)


@router.post("/{name}/sites/{site_id}/scene/proposals")
async def create_proposal(site_id: str, request: Request, project: AuthorizedProject = ProjectAccessDep,
                          db: DBSession = Depends(get_db),
                          user: User | None = Depends(optional_user)) -> dict:
    _check_lock(project, db, user)
    body = await _json_body(request, MAX_PROPOSAL_BODY)
    await run_in_threadpool(_site_known, project, site_id)
    return await _call(proposals.create, project.directory, project.registry_key, _owner(user), site_id, body)


@router.get("/{name}/sites/{site_id}/scene/proposals/{proposal_id}")
def get_proposal(site_id: str, proposal_id: str, project: AuthorizedProject = ProjectAccessDep,
                 user: User | None = Depends(optional_user)) -> dict:
    return proposals.view(proposals.get(project.registry_key, _owner(user), site_id, proposal_id))


@router.post("/{name}/sites/{site_id}/scene/proposals/{proposal_id}/apply")
async def apply_proposal(site_id: str, proposal_id: str, request: Request,
                         project: AuthorizedProject = ProjectAccessDep,
                         db: DBSession = Depends(get_db),
                         user: User | None = Depends(optional_user)) -> dict:
    _check_lock(project, db, user)
    body = await _json_body(request, MAX_SMALL_BODY)
    return await _call(proposals.apply, project.directory, project.registry_key, _owner(user), site_id,
                       proposal_id, body)


@router.post("/{name}/sites/{site_id}/scene/proposals/{proposal_id}/cancel")
def cancel_proposal(site_id: str, proposal_id: str, project: AuthorizedProject = ProjectAccessDep,
                    db: DBSession = Depends(get_db),
                    user: User | None = Depends(optional_user)) -> dict:
    _check_lock(project, db, user)
    return proposals.cancel(project.registry_key, _owner(user), site_id, proposal_id)


@router.post("/{name}/sites/{site_id}/scene/exports")
async def export_scene(site_id: str, request: Request, project: AuthorizedProject = ProjectAccessDep) -> Response:
    """
    SC-04: "Export for Blender", the neutral GLB + manifest bundle of the current
    generation as a zip download. A read: viewers may call it, it takes no edit
    lock, persists nothing and never starts Blender (V31). The body names the
    format and media policy explicitly (`glb_manifest`, `none`).
    """
    from datetime import UTC, datetime

    from services.http_filenames import content_disposition
    from services.site_scene import export

    body = await _json_body(request, MAX_SMALL_BODY)
    export.parse_request(body)
    await run_in_threadpool(_site_known, project, site_id)
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    data, meta = await _call(export.export_site, project.directory, project.name, site_id, stamp)
    name = f"{meta['site_name'] or site_id}-scene-r{meta['revision']}.zip"
    return Response(content=data, media_type="application/zip",
                    headers={"Content-Disposition": content_disposition(name),
                             "X-Scene-Revision": str(meta["revision"])})


@router.post("/{name}/sites/{site_id}/scene/blender-jobs")
async def start_blender_job(site_id: str, project: AuthorizedProject = ProjectAccessDep,
                            db: DBSession = Depends(get_db),
                            user: User | None = Depends(optional_user)) -> dict:
    """
    Issue 06 slice (a): queue one pinned-Blender run on the site's native export.
    It writes a download-only artifact under the project directory, so it takes the
    edit lock. With no configured container worker it is 503 `worker_unavailable`
    and names why; the Blender-free export is unaffected. No body.
    """
    from services import solve_queue as sq
    from services.site_scene import blender_job, blender_worker, export

    _check_lock(project, db, user)
    await run_in_threadpool(_site_known, project, site_id)
    ready = await run_in_threadpool(blender_worker.readiness)
    if not ready.available:
        raise SceneError("worker_unavailable", f"Blender is not available: {ready.reason}",
                         blender_worker.describe(ready))
    await _call(export.read_snapshot, project.directory, site_id)     # not_found before queueing
    job, created = sq.solve_queue.enqueue_unique(
        project.name,
        project_key=project.registry_key,
        storage_dir=str(project.directory),
        solver_config_json=blender_job.spec(site_id, project.name),
        enqueued_by_user_id=getattr(user, "id", None),
        kind=sq.KIND_BLENDER_SCENE,
    )
    if not created:
        raise SceneError("job_active",
                         f"This project already has a {job.kind} job {job.status}; wait for it or abort it",
                         {"job_id": str(job.id)})
    return sq.solve_queue.get_job(job.id) or job.to_public(None)


@router.get("/{name}/sites/{site_id}/scene/artifacts/{artifact_id}")
async def get_scene_artifact(site_id: str, artifact_id: str,
                             project: AuthorizedProject = ProjectAccessDep) -> Response:
    """
    Issue 06 slice (a): download one stored Blender artifact (`.blend`, GLB and
    meta.json, zipped). A read: viewers may call it. The id must be a canonical
    UUID and the artifact this site's, or it is 404; nothing is ever read back
    into the scene or the model here.
    """
    from services.http_filenames import content_disposition
    from services.site_scene import blender_job

    await run_in_threadpool(_site_known, project, site_id)
    data, meta = await _call(blender_job.read_artifact, project.directory, site_id, artifact_id)
    return Response(content=data, media_type="application/zip",
                    headers={"Content-Disposition": content_disposition(
                                 f"{site_id}-blender-r{meta.get('revision')}.zip"),
                             "X-Content-Type-Options": "nosniff"})
