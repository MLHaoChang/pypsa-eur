"""
The scenario bundle's routes (DC chain 31): ``/api/projects/{name}/scenario-bundle``.

``{name}`` is the base project. It is authorized like every project route
(``ProjectAccessDep``: unknown and not-yours both read 404). Forks are
reached only through the base's index and the ownership rule
(``forks.is_bundle_owned``), never by a name the client sends.

- ``GET``: the index, each fork's chain state and planning table, and the
  comparison (``option_ranking.bundle_figures``). It takes no network lock:
  each fork's state is ``bundle_chain.comparison_state``, which judges an
  open fork on its own resident context (``study_chain.network_probe``) and
  a closed fork on its saved network.

  It settles a run whose job is gone (``bundle_run.settle``), and that is
  its one write. A crash or restart leaves a run recorded as running with
  no job left to move it (RUN-NEVER-ORPHANED-1), and nothing else would
  ever end it: the read that shows it is where it is noticed. ``settle``
  writes only when it stops such a run (the index, and the fork's stage
  that was running); a run with a live job, or none, is read and not
  written. It does not wait for the bundle lock: while a start, stop or
  chain holds it, the index is read as it is.
- ``POST``: create the three forks. The body ``{"forks": [overrides × 3]}``
  is optional; without it the forks are the stress bundle's members.
- ``POST .../run`` and ``POST .../abort``: start or stop the durable run.
- ``PATCH .../forks/{slot}``: replace one fork's overrides. An unchanged
  block is no change.
- ``DELETE``: delete the forks and the index.

The writes check the base's edit lock (``_check_project_lock``), and a busy
metadata lock answers 409 ``project_metadata_busy``.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session as DBSession

from db.models import Project, User
from db.session import get_db
from deps import optional_user
from routers.deps import AuthorizedProject, ProjectAccessDep
from services import project_meta, study_chain
from services.study import option_ranking as OR
from services.study_chain import bundle as B
from services.study_chain import bundle_chain as BC
from services.study_chain import bundle_run as BR

router = APIRouter()
logger = logging.getLogger(__name__)


def _refuse(exc: B.BundleError):
    raise HTTPException(
        exc.status, {"error_kind": exc.code, "message": exc.message}
    ) from exc


def _base_row(db: DBSession, proj: AuthorizedProject) -> Project:
    row = db.get(Project, uuid.UUID(proj.uuid))
    if row is None:  # resolved a moment ago; gone since
        raise HTTPException(404, f"Project '{proj.name}' not found")
    return row


def _write_gate(db: DBSession, row: Project, user: User | None) -> None:
    from routers.projects import _check_project_lock

    _check_project_lock(db, row, user)


def _busy(exc: Exception):
    raise HTTPException(409, project_meta.busy_detail()) from exc


def _fork_view(db: DBSession, idx: dict, fork: dict, base_id: str) -> dict:
    from services import project_registry

    row = BR._fork_by_id(db, fork, idx["bundle_id"], base_id)
    out = {
        "slot": fork["slot"],
        "name": fork["name"],
        "project_id": fork["project_id"],
        "overrides": fork["overrides"],
        "exists": row is not None,
        "chain": None,
        "result": None,
    }
    if row is None:
        return out
    fork_dir = project_registry.project_dir(row)
    # The cheap read first (GK A (45) 2): with no stored record there is
    # nothing to judge, so no network is probed, loaded or hashed.
    state = study_chain.chain_state(
        fork_dir, study_chain.NetworkProbe(None, study_chain.NOT_OPEN)
    )
    if any(s["record"] is not None for s in state["stages"]):
        probe = study_chain.network_probe(row.name, project_registry.registry_key(row))
        state = BC.comparison_state(fork_dir, row.name, probe)
    out["chain"] = state
    overrides, problem = B.read_overrides(fork_dir, B.SCENARIO_READ_KEYS)
    out["overrides"] = overrides if overrides is not None else fork["overrides"]
    out["overrides_problem"] = problem
    out["result"] = BC.read_result(fork_dir)
    return out


def _view(db: DBSession, proj: AuthorizedProject, idx: dict | None) -> dict:
    if idx is None:
        return {"bundle": None, "forks": [], "comparison": None}
    forks = [_fork_view(db, idx, f, proj.uuid) for f in idx.get("forks", [])]
    figures = OR.bundle_figures(
        [
            {
                "option_id": f"future-{f['slot']}",
                "label": f["name"],
                "state": f["chain"],
                "result": f["result"],
            }
            for f in forks
        ]
    )
    # A future whose step in the current run is not done is not ranked on
    # an earlier run's record (GK B (83) 5).
    steps = (idx.get("run") or {}).get("steps") or {}
    for f in figures:
        step = steps.get(f["option_id"].removeprefix("future-")) or {}
        status = step.get("status")
        if status not in (None, "done"):
            f["cost"] = None
            f["reason"] = (
                f"no lifecycle cost: this future is {status} in the current run"
            )
    try:
        comparison = OR.rank_lifecycle_cost(figures)
    except OR.VariantError as exc:
        comparison = {
            "variant": OR.LOWEST_LIFECYCLE_COST,
            "rule": None,
            "judged": 0,
            "refused": {"error_kind": exc.kind, "message": exc.message},
            "rows": [{**f, "rank": None} for f in figures],
        }
    # A fork's planning table only with a current cost (GK A (45) 1): a
    # stale or unjudged fork never shows its old lifecycle cost.
    costed = {r["option_id"] for r in figures if r.get("cost") is not None}
    for f in forks:
        if f"future-{f['slot']}" not in costed:
            f["result"] = None
        elif isinstance(f["result"], dict):
            # The mix figures (DC chain 21) are the mix comparison's; the
            # bundle's body stays as it was (GK A (64) Q1).
            f["result"].pop("figures", None)
    bundle = {k: v for k, v in idx.items() if k != "forks"}
    return {"bundle": bundle, "forks": forks, "comparison": comparison}


@router.get("/{name}/scenario-bundle")
def get_scenario_bundle(
    proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)
) -> dict:
    # The editor's hints (DC 31 PR B, GK B (83) Q3): the bounds are the very
    # object the writes validate with, and the members the stress picker
    # offers. The server stays the only check.
    return {
        **_read_view(proj, db),
        "override_bounds": B.BOUNDS,
        "stress_members": B.member_ids(proj.directory),
    }


def _read_view(proj: AuthorizedProject, db: DBSession) -> dict:
    try:
        idx = BR.settle(proj.directory, wait=False)
    except B.BundleError as exc:
        logger.warning("scenario bundle of %s unreadable", proj.name, exc_info=True)
        return {"bundle": None, "forks": [], "comparison": None, "problem": exc.message}
    except TimeoutError:
        try:
            idx = BR.peek(proj.directory)  # the settle waits for the next read
        except B.BundleError as exc:
            logger.warning("scenario bundle of %s unreadable", proj.name, exc_info=True)
            return {
                "bundle": None,
                "forks": [],
                "comparison": None,
                "problem": exc.message,
            }
    return _view(db, proj, idx)


@router.post("/{name}/scenario-bundle", status_code=201)
def create_scenario_bundle(
    body: dict | None = Body(default=None),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    row = _base_row(db, proj)
    _write_gate(db, row, user)
    if project_meta.read_key(proj.directory, "owner_bundle_id") is not None:
        _refuse(
            B.BundleError(
                "scenario_bundle_nested",
                "a scenario fork cannot hold a bundle of its own",
                409,
            )
        )
    forks = None
    if body is not None:
        unknown = sorted(set(body) - {"forks"})
        if unknown:
            _refuse(
                B.BundleError(
                    "scenario_bundle_body_invalid",
                    f"unknown field(s): {', '.join(unknown)}",
                )
            )
        forks = body.get("forks")
    try:
        idx = BR.create(db, user.id if user else None, row, forks)
    except B.BundleError as exc:
        _refuse(exc)
    except TimeoutError as exc:
        _busy(exc)
    except Exception as exc:
        from services.study.forks import ForkError

        if isinstance(exc, ForkError):
            raise HTTPException(
                exc.status, {"error_kind": exc.code, "message": exc.message}
            ) from exc
        raise
    return _view(db, proj, idx)


@router.post("/{name}/scenario-bundle/run")
def run_scenario_bundle(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    row = _base_row(db, proj)
    _write_gate(db, row, user)
    try:
        idx = BR.start(db, user.id if user else None, row)
    except B.BundleError as exc:
        _refuse(exc)
    except TimeoutError as exc:
        _busy(exc)
    return _view(db, proj, idx)


@router.post("/{name}/scenario-bundle/abort")
def abort_scenario_bundle(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    row = _base_row(db, proj)
    _write_gate(db, row, user)
    try:
        BR.abort(proj.directory)
        idx = BR.read(proj.directory)
    except B.BundleError as exc:
        _refuse(exc)
    except TimeoutError as exc:
        _busy(exc)
    return _view(db, proj, idx)


@router.patch("/{name}/scenario-bundle/forks/{slot}")
def update_fork_overrides(
    slot: int,
    body: dict = Body(...),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    row = _base_row(db, proj)
    _write_gate(db, row, user)
    unknown = sorted(set(body) - {"overrides"})
    if unknown or "overrides" not in body:
        _refuse(
            B.BundleError(
                "scenario_bundle_body_invalid", 'the body is {"overrides": {...}}'
            )
        )
    try:
        idx = BR.set_overrides(db, row, slot, body["overrides"])
    except B.BundleError as exc:
        _refuse(exc)
    except TimeoutError as exc:
        _busy(exc)
    return _view(db, proj, idx)


@router.delete("/{name}/scenario-bundle")
def delete_scenario_bundle(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    row = _base_row(db, proj)
    _write_gate(db, row, user)
    try:
        return BR.delete(db, row)
    except B.BundleError as exc:
        _refuse(exc)
    except TimeoutError as exc:
        _busy(exc)
