"""
The study chain's read route (DC chain 01): ``GET /api/projects/{name}/study-chain``,
and the study basis's two writes (DC chain 40b, at the end of the file).

The read is read only. It returns every stage of the site study chain with its
stored record, its effective status and its freshness, "out of date" worked
out from exact fingerprint compares (``services.study_chain.chain_state``).
The network is compared only on this project's own resident context and takes
no lock; otherwise freshness reads "unknown". It never
writes, and a store it cannot read is reported, not repaired. The Guided
project flow reads the same state for its readiness rows. Stages write their
records through ``services.study_chain.record_stage``, not over HTTP.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session as DBSession

from db.models import User
from db.session import get_db
from deps import optional_user
from routers import chain_feedback, scenario_bundle
from routers.deps import AuthorizedProject, ProjectAccessDep
from services import study_chain
from services.adequacy.island_config import project_island
from services.study_chain import feedback_run, marking
from services.upload_guard import read_capped

logger = logging.getLogger(__name__)

router = APIRouter()
# The scenario bundle (DC chain 31) mounts here, under the same prefix and
# guard, so it needs no line of its own in `main.py`.
router.include_router(scenario_bundle.router)
# The chain feedback loop's durable task (DC 32 PR2), the same way.
router.include_router(chain_feedback.router)


@router.get("/{name}/study-chain")
def get_study_chain(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    try:
        # A feedback run whose worker is gone, or a copied project's: its planning attempt is not running.
        feedback_run.settle(proj.directory, wait=False)
    except study_chain.StudyChainStoreError:
        pass  # the state below names what cannot be read
    probe = study_chain.network_probe(proj.name, proj.registry_key)
    out = study_chain.chain_state(proj.directory, probe)
    diagram = draws_diagram(proj)
    stages = [
        {
            **s,
            "marking": None
            if s["status"] == study_chain.R.DONE
            else marking.of(proj.directory, s["stage"], diagram),
        }
        for s in out["stages"]
    ]
    # These two first: a long answer reaches the assistant as its beginning only.
    return {
        "data_centre_load": _data_centre_load(proj),
        "cannot_be_finished_here": [
            {"stage": s["label"], "reason": s["marking"]["reason"]}
            for s in stages
            if s["marking"] and s["marking"]["reason"]
        ],
        **out,
        "stages": stages,
    }


def _data_centre_load(proj: AuthorizedProject) -> bool | None:
    """Whether the site has a data-centre load (``site_facts``): None also while the project is busy."""
    from services import site_facts

    return _of_open_network(
        proj,
        lambda n: site_facts.project_has_data_centre(proj.directory, n),
        lambda: site_facts.project_has_data_centre(proj.directory, None),
    )


def draws_diagram(proj: AuthorizedProject) -> bool | None:
    """``marking.draws_diagram`` of the open project; None while it is not open or busy."""
    return _of_open_network(proj, marking.draws_diagram, lambda: None)


def _of_open_network(proj: AuthorizedProject, read, closed):
    """``read(network)``; ``closed()`` for a project that is not open; None while it is busy, so that the chain's read
    is never refused for it and never waits (the pages poll it)."""
    ctx = study_chain._resident(proj.name, proj.registry_key)
    if getattr(ctx, "network", None) is None:
        return closed()
    try:
        return study_chain.quiet_read(ctx, lambda: read(ctx.network), wait=False)
    except study_chain.NetworkBusy:
        return None


@router.get("/{name}/study-chain/assumptions")
def get_assumptions(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    return assumptions_payload(proj)


def assumptions_payload(proj: AuthorizedProject) -> dict:
    """Every assumption the project's runs used (DC chain 05); the route's body, which the report's
    "Inputs and assumptions" chapter reads too (DC chain 33).

    The run's fallbacks are read from the open network under its write epoch
    (``study_chain._quiet``): never under the mutation lock a solve holds. A
    write in flight after one retry is a 409 ``network_busy``."""
    from services.adequacy.run_assumptions import run_assumptions
    from services import reliability_goal
    from services.study_chain import data_gaps

    ctx = study_chain._resident(proj.name, proj.registry_key)
    run_rows, run_problem = None, None
    from services import flow_service
    from services.flow_service import read_template

    links: frozenset[str] = frozenset()
    if ctx is not None and getattr(ctx, "network", None) is not None:

        def take():
            # {name}'s own config: the live one if open, else its file.
            cfg = reliability_goal.stored_config(proj.directory)
            template = read_template(proj.directory)
            rows = run_assumptions(
                ctx.network, cfg, template, project_island(proj.directory)
            )
            return rows, frozenset(
                flow_service._connection(ctx.network, cfg, template)[1]
            )

        try:
            run_rows, links = study_chain.quiet_read(ctx, take)
        except study_chain.NetworkBusy:
            raise HTTPException(
                409,
                {
                    "error_kind": "network_busy",
                    "message": "The network is being changed; try again.",
                },
            ) from None
        except Exception:  # noqa: BLE001 - an unreadable source is a row, not a 500
            logger.warning(
                "assumptions: the run's assumed inputs of %s could not be read",
                proj.name,
                exc_info=True,
            )
            run_problem = "the run's assumed inputs could not be read"
    else:
        # No network open: the goal rows still stand (run_assumptions(None, ...)).
        try:
            cfg = reliability_goal.stored_config(proj.directory)
            run_rows = run_assumptions(None, cfg, read_template(proj.directory))
        except Exception:  # noqa: BLE001
            logger.warning(
                "assumptions: the run's assumed inputs of %s could not be read",
                proj.name,
                exc_info=True,
            )
            run_problem = "the run's assumed inputs could not be read"
    # After the read, so never older than the rows beside it.
    probe = study_chain.network_probe(proj.name, proj.registry_key)
    return {
        "rows": data_gaps.project_rows(
            proj.directory,
            probe=probe,
            run_rows=run_rows,
            run_problem=run_problem,
            links=links,
        )
    }


def _pq_ctx(proj: AuthorizedProject):
    """The open project's context, or 409 ``project_not_open``."""
    ctx = study_chain._resident(proj.name, proj.registry_key)
    if ctx is None or getattr(ctx, "network", None) is None:
        raise HTTPException(
            409,
            {
                "error_kind": "project_not_open",
                "message": "Open the project to check its power quality.",
                "field": None,
            },
        )
    return ctx


def _pq_refusals() -> tuple[type[Exception], ...]:
    """The refusals pq_view.checked raises when its inputs no longer serve a
    check; a lock timeout, a store error or a bug is none of them."""
    from services.dc_cooling_plant import CoolingPlantUnreadable
    from services.study_chain import pq_check, pq_view

    return (
        pq_view.NotADataCentre,
        pq_view.DataCentreNotKnown,
        pq_view.SettingsUnreadable,
        pq_view.BasisUnreadable,
        CoolingPlantUnreadable,
        pq_check.PqCheckError,
    )


def _pq_read(ctx, read):
    """``read(network, timezone)`` under the write epoch, each refusal of the
    check (``pq_view``) a 409 with its error kind."""
    from routers.campus_electrical import _quiet_read
    from services.dc_cooling_plant import CoolingPlantUnreadable
    from services.study_chain import pq_check, pq_view

    try:
        return _quiet_read(ctx, read)
    except pq_view.NotADataCentre as err:
        detail = {"error_kind": "pq_not_dc", "message": str(err), "field": None}
    except pq_view.DataCentreNotKnown as err:
        detail = {"error_kind": "pq_dc_not_known", "message": str(err), "field": None}
    except pq_view.SettingsUnreadable as err:
        detail = {
            "error_kind": "pq_settings_unreadable",
            "message": str(err),
            "field": None,
        }
    except pq_view.BasisUnreadable as err:
        detail = {
            "error_kind": "study_basis_unreadable",
            "message": str(err),
            "field": None,
        }
    except CoolingPlantUnreadable as err:
        detail = {
            "error_kind": "cooling_plant_unreadable",
            "message": str(err),
            "field": None,
        }
    except pq_check.PqCheckError as err:
        detail = {"error_kind": "pq_check_refused", "message": str(err), "field": None}
    raise HTTPException(409, detail)


@router.get("/{name}/study-chain/power-quality")
def get_power_quality(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    """The DC load's power-quality check at the point of connection (DC chain
    46b, ``services.study_chain.pq_view``): pass, fail or incomplete per limit,
    the worst judged limit, the emission table, the flicker intervals, the
    data gaps and the check record's state (46c). Read only: the network is
    read under its write epoch (``campus_electrical._quiet_read``), never
    under a lock, and nothing is written; the 06 windows are read back, never
    regenerated."""
    from services.study_chain import pq_view

    ctx = _pq_ctx(proj)
    return _pq_read(ctx, lambda n, tz: pq_view.build(proj.directory, n, tz))


#: The 409 of a record whose inputs moved while the check ran.
PQ_INPUTS_MOVED = {
    "error_kind": "pq_inputs_moved",
    "message": "The project changed while the check ran. Record the check again.",
    "field": None,
}
#: The 409 of a study-chain store that cannot be read (fixed words: the
#: store's own problem text is never sent).
PQ_STORE_UNREADABLE = {
    "error_kind": "pq_record_store_unreadable",
    "message": "The study chain's stored records cannot be read, so the check was not recorded.",
    "field": None,
}


@router.post("/{name}/study-chain/power-quality/record")
def record_power_quality(
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """Record the power-quality check (DC chain 46c, ``pq_record``): a check
    record beside the stage records, never a stage. The check runs under the
    network's write epoch with no lock held. Only the record write takes the
    metadata lock, and under it the check's fingerprint is computed again
    from every input (network, basis, spec, settings, 06 windows): one that
    moved, or a network write in flight, is refused (409 ``pq_inputs_moved``),
    so a record never pins inputs it did not judge. Answers the view as GET
    reads it. Residual: a REST edit that lands wholly inside the recompute and
    before its revision bump (``study_chain._quiet``)."""
    from routers.scenario_bundle import _base_row, _write_gate
    from services import harness_locks, project_meta
    from services.profile_gen.apply import commercial_timezone
    from services.study_chain import pq_record, pq_view

    _write_gate(db, _base_row(db, proj), user)
    if harness_locks.refuses(proj.uuid):
        raise HTTPException(409, harness_locks.detail())
    ctx = _pq_ctx(proj)
    since = study_chain.replacements(ctx)
    out, windows_state = _pq_read(
        ctx, lambda n, tz: pq_view.checked(proj.directory, n, tz)
    )

    def guard(_stored):
        epoch = study_chain._quiet(ctx)
        try:
            again = pq_view.checked(
                proj.directory, ctx.network, commercial_timezone(ctx)
            )[0]
        except _pq_refusals() as exc:  # the check now refuses: its inputs moved
            raise pq_record.InputsMoved("the check no longer runs") from exc
        if (
            epoch is None
            or study_chain.superseded(ctx, since)
            or study_chain._quiet(ctx) != epoch
            or again["fingerprint"] != out["fingerprint"]
        ):
            raise pq_record.InputsMoved("the inputs moved")

    try:
        pq_record.write(proj.directory, pq_record.build_record(out), guard=guard)
    except pq_record.InputsMoved as exc:
        raise HTTPException(409, PQ_INPUTS_MOVED) from exc
    except study_chain.StudyChainStoreError as exc:
        raise HTTPException(409, PQ_STORE_UNREADABLE) from exc
    except TimeoutError as exc:
        raise HTTPException(409, project_meta.busy_detail()) from exc
    return pq_view.live(out, windows_state, pq_record.CURRENT)


_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_MAX_REQUEST_BYTES = 10 * 1024 * 1024


@router.get("/{name}/study-chain/data-request")
def download_data_request(proj: AuthorizedProject = ProjectAccessDep) -> Response:
    """The data-request workbook (DC chain 41): one sheet per asset class for
    the assumptions still to be answered. Read only."""
    from services.study_chain import data_request

    ledger, problem = study_chain._ledger(proj.directory)
    if problem:
        raise HTTPException(
            409, {"error_kind": "study_chain_ledger_unreadable", "message": problem}
        )
    return Response(
        data_request.export_workbook(ledger),
        media_type=_XLSX,
        headers={"Content-Disposition": 'attachment; filename="data-request.xlsx"'},
    )


@router.post("/{name}/study-chain/data-request")
async def upload_data_request(
    file: UploadFile = File(...),
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """Read the filled workbook back: each good answer replaces its assumed
    ledger row with its provenance and status; a bad row is reported with its
    cell and allowed range and not applied."""
    from routers.scenario_bundle import _base_row, _write_gate
    from services import harness_locks, project_meta
    from services.adequacy.dc_backup import DcBackupError
    from services.study_chain import data_request

    _write_gate(db, _base_row(db, proj), user)
    # A harness run pins ledger fingerprints between stages: an upload now would stale its verdict.
    if harness_locks.refuses(proj.uuid):
        raise HTTPException(409, harness_locks.detail())
    data = await read_capped(file, _MAX_REQUEST_BYTES)
    try:
        return data_request.apply_upload(proj.directory, data)
    except TimeoutError as exc:
        raise HTTPException(409, project_meta.busy_detail()) from exc
    except DcBackupError as exc:
        raise HTTPException(
            409, {"error_kind": "data_request_no_template", "message": str(exc)}
        ) from exc
    except data_request.NotAWorkbook as exc:
        logger.info("data-request upload unreadable", exc_info=True)
        raise HTTPException(
            422,
            {
                "error_kind": "data_request_unreadable",
                "message": "That file is not a data-request workbook (.xlsx).",
            },
        ) from exc


# ── The study basis's writes (DC chain 40b) ──────────────────────────────────


class CriterionOverride(BaseModel):
    """A per-criterion override: the new value (a number, a [low, high] band,
    or null on a reported criterion) and why (required)."""

    value: Any = None
    note: str = ""


class BoundaryBody(BaseModel):
    """The system boundary as the basis holds it (``basis._boundary``) and
    why it changed (``note``, required)."""

    poc: dict | None = None
    assets_in: list = []
    assets_out: list = []
    grid_role: str = ""
    note: str = ""


def _basis_write(
    proj: AuthorizedProject,
    db: DBSession,
    user: User | None,
    write,
    cid: str | None = None,
) -> dict:
    """Run one basis write behind the project's edit lock and the harness's,
    and answer the basis as GET reads it. A criterion route passes ``cid``:
    an unknown id, a settings criterion or one the set grid code states is
    refused (422) after the gates,
    so a viewer or a held project reads 403 or 409 first. A refusal stores nothing: 422 names
    the criterion and field (never a value), 409 a stored basis or setting
    that cannot be read, or a busy store."""
    from routers.scenario_bundle import _base_row, _write_gate
    from services import harness_locks, project_meta
    from services.study_chain import basis as B

    _write_gate(db, _base_row(db, proj), user)
    # A basis write moves the fingerprints a running harness stage pins (HARNESS-GATE-ON-PROJECT-WRITES-1).
    if harness_locks.refuses(proj.uuid):
        raise HTTPException(409, harness_locks.detail())
    if cid is not None:
        _refuse_unknown_or_settings(cid)
        # DC-COH-D3: a criterion the set grid code states. A courtesy before the store is read;
        # the write resolves it again under the metadata lock (GK A C13b-2).
        try:
            held = study_chain.held_for(proj.directory, cid)
            B.not_held(cid, held.get(cid))
        except B.BasisError as exc:
            raise HTTPException(422, {"message": str(exc)}) from exc
        except study_chain.StudyChainStoreError as exc:
            raise HTTPException(409, {"message": str(exc)}) from exc
    try:
        write()
    except B.BasisError as exc:
        raise HTTPException(422, {"message": str(exc)}) from exc
    except study_chain.StudyChainStoreError as exc:
        raise HTTPException(409, {"message": str(exc)}) from exc
    except TimeoutError as exc:
        raise HTTPException(409, project_meta.busy_detail()) from exc
    return study_chain.study_basis(proj.directory)


def _refuse_unknown_or_settings(cid: str) -> None:
    """The early 422 of both criterion routes: an unknown id, or a criterion
    the settings hold (set in Goal or the finance settings, DC40B-BASIS-1)."""
    from services.study_chain import basis as B

    if cid not in B.CRITERIA:
        raise HTTPException(422, {"message": "unknown criterion id"})
    if cid in B.SETTINGS_CRITERIA:
        raise HTTPException(
            422,
            {
                "message": f"criterion {cid} is set in {B.SETTINGS_CRITERIA[cid]}, not in the study basis"
            },
        )


@router.put("/{name}/study-chain/basis/criteria/{cid}")
def put_basis_criterion(
    cid: str,
    body: CriterionOverride,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """Override one criterion as a user choice, with why. The criteria the
    settings hold (availability, CO2, CFE, the cost basis) are refused after
    the gates and before the store is read: they are set in the goal or the finance settings."""

    return _basis_write(
        proj,
        db,
        user,
        lambda: study_chain.override_criterion(
            proj.directory, cid, body.value, body.note
        ),
        cid,
    )


@router.put("/{name}/study-chain/basis/boundary")
def put_basis_boundary(
    body: BoundaryBody,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """Replace the system boundary. Only the boundary is taken; the criteria
    stay as stored, the settings' four read live, so an echoed basis cannot
    store a setting as a user choice."""
    boundary = body.model_dump(exclude={"note"})
    return _basis_write(
        proj,
        db,
        user,
        lambda: study_chain.set_boundary(proj.directory, boundary, body.note),
    )


@router.delete("/{name}/study-chain/basis/criteria/{cid}")
def delete_basis_criterion(
    cid: str,
    proj: AuthorizedProject = ProjectAccessDep,
    db: DBSession = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> dict:
    """Put one criterion back to the template default (undo an override).
    The settings' criteria are refused after the gates and before the store
    is read, as the PUT refuses them."""

    return _basis_write(
        proj, db, user, lambda: study_chain.reset_criterion(proj.directory, cid), cid
    )
