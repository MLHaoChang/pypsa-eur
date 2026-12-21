"""
The mix comparison's routes (DC chain 21): ``/api/projects/{name}/mix-comparison``.

``{name}`` is the base project, authorized like every project route. The
forks are the scenario bundle's kind of fork, run on the same lifecycle
(``bundle_run.MIX``): reached only through the base's index and the
ownership rule, never by a name the client sends.

- ``GET``: the index, each mix fork's chain state and planning table, and
  the ranking (``option_ranking.mix_figures`` and ``rank_mixes``), with the
  recommended pick. Like the bundle's GET, it settles a run whose job is
  gone, and that is its one write.
- ``POST``: create the forks. The body ``{"mixes": [mix id, ...]}`` is
  optional; without it the forks are ``mix.DEFAULT_MIXES``.
- ``POST .../run`` and ``POST .../abort``: start or stop the durable run.
- ``DELETE``: delete the forks and the index.

A fork's mix is fixed at create: to compare other mixes, delete and create.
The writes check the base's edit lock, and a busy metadata lock answers 409
``project_metadata_busy``.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session as DBSession

from db.models import User
from db.session import get_db
from deps import optional_user
from routers.deps import AuthorizedProject, ProjectAccessDep
from routers.scenario_bundle import _base_row, _busy, _fork_view, _refuse, _write_gate
from services import project_meta
from services.study import option_ranking as OR
from services.study_chain import bundle as B
from services.study_chain import bundle_run as BR
from services.study_chain import mix as M

router = APIRouter()
logger = logging.getLogger(__name__)

FAM = BR.MIX


def _mix_of(fork: dict) -> str | None:
    return (fork.get("overrides") or {}).get(B.CANDIDATE_MIX)


def view(db: DBSession, base_id: str, idx: dict | None) -> dict:
    """The GET body for an index (or None): the forks and the ranking."""
    if idx is None:
        return {"comparison_set": None, "forks": [], "ranking": None}
    forks = [_fork_view(db, idx, f, base_id) for f in idx.get("forks", [])]
    for f in forks:
        f["mix"] = _mix_of(f)
        f["label"] = M.label(f["mix"])
    figures = OR.mix_figures(
        [
            {
                "option_id": f["mix"] or f"mix-{f['slot']}",
                "mix": f["mix"],
                "label": f["label"],
                "state": f["chain"],
                "result": f["result"],
            }
            for f in forks
        ]
    )
    # A mix whose step in the current run is not done is not ranked on an
    # earlier run's record (the bundle's rule, GK B (83) 5).
    steps = (idx.get("run") or {}).get("steps") or {}
    for f, fig in zip(forks, figures):
        status = (steps.get(str(f["slot"])) or {}).get("status")
        if status not in (None, "done"):
            reason = f"no lifecycle cost: this mix is {status} in the current run"
            fig["cost"], fig["reason"] = None, reason
            for key in ("availability", "co2_t_per_yr", "cfe"):
                fig[key] = {"value": None, "reason": reason}
            fig["meets_target"] = fig["judged_availability"] = False
    try:
        ranking = OR.rank_mixes(figures)
    except OR.VariantError as exc:
        ranking = {
            "variant": OR.BEST_MIX,
            "rule": None,
            "judged": 0,
            "recommended": None,
            "no_pick_reason": exc.message,
            "refused": {"error_kind": exc.kind, "message": exc.message},
            "rows": [
                {**f, "rank": None, "pareto": OR.NOT_COMPARED, "flags": []}
                for f in figures
            ],
        }
    # A fork's planning table only with a current cost (GK A (45) 1).
    costed = {r["option_id"] for r in figures if r.get("cost") is not None}
    for f, fig in zip(forks, figures):
        if fig["option_id"] not in costed:
            f["result"] = None
    comparison_set = {k: v for k, v in idx.items() if k != "forks"}
    return {"comparison_set": comparison_set, "forks": forks, "ranking": ranking}


def read_view(proj: AuthorizedProject, db: DBSession) -> dict:
    """The GET body: settles a run whose job is gone, never waits on the lock."""
    try:
        idx = BR.settle(proj.directory, wait=False, fam=FAM)
    except B.BundleError as exc:
        return _unreadable(proj, exc)
    except TimeoutError:
        try:
            idx = BR.peek(proj.directory, FAM)  # the settle waits for the next read
        except B.BundleError as exc:
            return _unreadable(proj, exc)
    return view(db, proj.uuid, idx)


def _unreadable(proj: AuthorizedProject, exc: B.BundleError) -> dict:
    logger.warning("mix comparison of %s unreadable", proj.name, exc_info=True)
    return {"comparison_set": None, "forks": [], "ranking": None, "problem": exc.message}


@router.get("/{name}/mix-comparison")
def get_mix_comparison(
    proj: AuthorizedProject = ProjectAccessDep, db: DBSession = Depends(get_db)
) -> dict:
    return {
        **read_view(proj, db),
        "mixes": {k: {"label": v["label"]} for k, v in M.MIXES.items()},
    }


@router.post("/{name}/mix-comparison", status_code=201)
def create_mix_comparison(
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
                "mix_comparison_nested",
                "a fork cannot hold a mix comparison of its own; open the base project",
                409,
            )
        )
    mixes = None
    if body is not None:
        unknown = sorted(set(body) - {"mixes"})
        if unknown:
            _refuse(
                B.BundleError(
                    "mix_comparison_body_invalid",
                    f"unknown field(s): {', '.join(unknown)}",
                )
            )
        mixes = body.get("mixes")
    try:
        idx = BR.create(db, user.id if user else None, row, mixes, fam=FAM)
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
    return view(db, proj.uuid, idx)


@router.post("/{name}/mix-comparison/run")
def run_mix_comparison(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    row = _base_row(db, proj)
    _write_gate(db, row, user)
    try:
        idx = BR.start(db, user.id if user else None, row, fam=FAM)
    except B.BundleError as exc:
        _refuse(exc)
    except TimeoutError as exc:
        _busy(exc)
    return view(db, proj.uuid, idx)


@router.post("/{name}/mix-comparison/abort")
def abort_mix_comparison(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    row = _base_row(db, proj)
    _write_gate(db, row, user)
    try:
        BR.abort(proj.directory, fam=FAM)
        idx = BR.read(proj.directory, FAM)
    except B.BundleError as exc:
        _refuse(exc)
    except TimeoutError as exc:
        _busy(exc)
    return view(db, proj.uuid, idx)


@router.delete("/{name}/mix-comparison")
def delete_mix_comparison(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    row = _base_row(db, proj)
    _write_gate(db, row, user)
    try:
        return BR.delete(db, row, fam=FAM)
    except B.BundleError as exc:
        _refuse(exc)
    except TimeoutError as exc:
        _busy(exc)
