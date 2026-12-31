"""The multi-objective front's HTTP runner (DC 01 PR2a): start, record,
worker, and apply-a-point.

Modelled on ``frontier_loop_runner``: the route keeps the mesh refusal and the
FastAPI decorator, this module owns the synchronous refusals, the worker and
the apply. State is injected so this module never imports ``routers.*``.
"""

from __future__ import annotations

import contextvars as _contextvars
import logging
import math
import threading as _threading
import time
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel as _BaseModel
from pydantic import ConfigDict, StrictInt

from models.schemas import Finite as _Finite
from services.adequacy import study_rules
from services.pypsa_service import PyPSAService

logger = logging.getLogger("pypsa_gui.results")

# The front solves against a private copy of the project files a solve
# reads through its context's ``storage_dir`` (C#02, GK A F2-1), named by
# ``solve_capture.sidecars()`` (the queued solve's capture set: the island
# sidecar, its cuts and campus file, the template marker and the grid limits).
# The marker is copied from where ``template_marker`` reads it, a sensitivity
# case's base included. Every point then solves one set of inputs, and
# nothing a solve does can land in the open project.


def _digests(project_dir) -> dict[str, str]:
    """sha256 of each solve sidecar present for ``project_dir``."""
    from services import solve_capture

    return solve_capture.sidecar_hashes(project_dir)


def _snapshot_sidecars(project_dir) -> tuple[str | None, dict[str, str] | None]:
    """A private temporary copy of the project's solve sidecars and their
    digests, or (None, None) for a project with no directory (unsaved)."""
    import pathlib
    import shutil
    import tempfile

    from services import solve_capture

    if not project_dir:
        return None, None
    snap = pathlib.Path(tempfile.mkdtemp(prefix="pypsa-front-inputs-"))
    for name in solve_capture.sidecars():
        src = solve_capture._source(pathlib.Path(project_dir), name)
        if src is not None:
            (snap / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, snap / name)
    # Digests of the copies, so the basis is what the points actually read.
    return str(snap), _digests(snap)


def front_edited_since(record) -> bool | None:
    """``study_state.edited_since``, and True as well when a sidecar the
    front read has changed in the project since it started (an island save
    does not move the edit counter). None when that cannot be read."""
    from services.study_state import edited_since

    edited = edited_since(record)
    if edited is not False:
        return edited
    return sidecars_changed(
        record.get("project_dir"), (record.get("result") or {}).get("sidecar_digests")
    )


def sidecars_changed(project_dir, basis) -> bool | None:
    """Whether a solve sidecar in ``project_dir`` differs from ``basis`` (the
    digests ``_snapshot_sidecars`` returned): False for a project with no
    directory, None when there is no basis or the files cannot be read."""
    if basis is None or not project_dir:
        return None if project_dir else False
    try:
        return _digests(project_dir) != basis
    except OSError:
        return None


# The EH study's freshness basis (template-e2e 59, GK A A1): the solve
# sidecars' digests, except the campus file, which a solve reads only for its
# `campus.f_hz` (`solver.island.campus_f_hz`); its entry is that effective
# value, so a campus redraft that keeps the frequency leaves the study current.
STUDY_BASIS_UNREADABLE = "unreadable"


def study_basis(project_dir) -> dict[str, str]:
    """The inputs an EH study read from ``project_dir``: the sidecars' sha256,
    with the campus file's entry replaced by ``f_hz=<campus_f_hz>``, or
    ``STUDY_BASIS_UNREADABLE`` when that cannot be read. No campus file and a
    file stating 50 Hz are the same input."""
    from services.campus_electrical_service import CAMPUS_FILE, SUBDIR
    from services.solver.island import campus_f_hz

    basis = dict(_digests(project_dir))
    campus = f"{SUBDIR}/{CAMPUS_FILE}"
    try:
        basis[campus] = f"f_hz={float(campus_f_hz(project_dir))}"
    except Exception:  # noqa: BLE001 — any refusal: the input is not known
        basis[campus] = STUDY_BASIS_UNREADABLE
    return basis


def study_basis_changed(project_dir, basis) -> bool | None:
    """``sidecars_changed`` on ``study_basis``: False for a project with no
    directory; None when there is no basis, the files cannot be read, or the
    campus frequency was or is unreadable."""
    moved = study_basis_moved(project_dir, basis)
    return None if moved is None else bool(moved)


def study_basis_moved(project_dir, basis) -> list[str] | None:
    """The files of ``study_basis`` that differ from ``basis``; None as
    ``study_basis_changed``."""
    if basis is None or not project_dir:
        return None if project_dir else []
    try:
        now = study_basis(project_dir)
    except OSError:
        return None
    if (
        STUDY_BASIS_UNREADABLE in basis.values()
        or STUDY_BASIS_UNREADABLE in now.values()
    ):
        return None
    return sorted(k for k in now.keys() | basis.keys() if now.get(k) != basis.get(k))


class FrontRequest(_BaseModel):
    # No budget field: the route always runs at MAX_FRONT_SOLVES (GK A), and
    # an unknown field is refused rather than ignored.
    model_config = ConfigDict(extra="forbid")

    levels: list[_Finite]
    # t/yr; null is the uncapped column. Omitted → uncapped only.
    co2_caps_t: list[_Finite | None] | None = None
    lever: Literal["ens_cap", "reserve_margin"] | None = None
    mc_draws: StrictInt | None = None


class FrontApplyExpect(_BaseModel):
    """The row the caller showed (chat's card, DC 01a): the apply refuses when
    the record's row at ``index`` no longer reads the same (GK B C1)."""

    model_config = ConfigDict(extra="forbid")

    level: str
    co2_cap: str
    cost: _Finite
    currency: str
    built: list[str]


class FrontApplyRequest(_BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: StrictInt
    expected_revision: StrictInt
    # Optional: the panel applies the row it renders from this same record.
    expect: FrontApplyExpect | None = None


def _engine_kwargs(body: FrontRequest) -> dict:
    from services.adequacy.front import DEFAULT_MC_DRAWS, MAX_FRONT_SOLVES

    return {
        "levels": list(body.levels),
        "co2_caps_t": list(body.co2_caps_t) if body.co2_caps_t else [None],
        "lever": body.lever,
        "budget_solves": MAX_FRONT_SOLVES,
        "mc_draws": body.mc_draws if body.mc_draws is not None else DEFAULT_MC_DRAWS,
    }


def start_front(body: FrontRequest, *, solver_state: dict, publish_study):
    """Refuse a bad request with 422 before anything is published, then start
    the front in a worker thread (one capacity re-optimisation per point)."""
    # A missing site location blocks every solve-the-network run (STUDY-GATE-1,
    # issue 48): refuse before any worker, record or publish.
    from services import site_location

    _no_location = site_location.active_refusal()
    if _no_location:
        raise HTTPException(422, _no_location)

    from services import dirty_state
    from services.adequacy.front import (
        FrontBudgetError,
        FrontConfigError,
        check_front_request,
        run_front_study,
    )

    cfg = solver_state.get("solver_config")
    if cfg is None:
        raise HTTPException(422, "no solver configuration is set")
    kw = _engine_kwargs(body)
    n = PyPSAService.get_network()
    lock = PyPSAService.get_lock()
    try:
        plan = check_front_request(n, lock, cfg, **kw)
    except (FrontConfigError, FrontBudgetError) as exc:
        raise HTTPException(422, str(exc)) from None

    stop_event = _threading.Event()
    record: dict = {
        "status": "running",
        "result": None,
        "error": None,
        "plan": plan,
        "started_at": time.time(),
        # The edit counter when the study STARTED; `edited_since` and the
        # apply compare against it.
        "network_revision": None,
        **study_rules.mark(),
        "thread": None,
        "stop_event": stop_event,
    }
    study_ctx = PyPSAService.get_active_context()
    project_dir = getattr(study_ctx, "storage_dir", None)
    record["project_dir"] = project_dir

    def worker():
        import shutil

        from services.adequacy.ram_inputs import (
            maintenance_note,
            mw_note_field,
            not_modelled_note,
            note_field,
        )

        snap = None
        try:
            dirty_state.capture(record, study_ctx, lock=lock)
            snap, digests = _snapshot_sidecars(project_dir)
            cc_note = not_modelled_note(project_dir)
            mw_note = maintenance_note(project_dir)
            res = run_front_study(
                n, lock, cfg, stop_event=stop_event, storage_dir=snap, **kw
            )
            res["sidecar_digests"] = digests
            # The front's MC treats every unit as independent (DC 72 1b).
            res.update(note_field(cc_note))
            # Nor the stored maintenance windows (DC 72 2b).
            res.update(mw_note_field(mw_note))
            record.update(
                status="aborted" if res.get("aborted") else "done",
                result=res,
                error=None,
                finished_at=time.time(),
            )
        except Exception as exc:  # noqa: BLE001  the record says why; the lock is released by `with`
            logger.exception("front study failed")
            record.update(
                status="failed",
                result=None,
                error=str(exc) or type(exc).__name__,
                finished_at=time.time(),
            )
        finally:
            if snap:
                shutil.rmtree(snap, ignore_errors=True)

    _ctx = _contextvars.copy_context()
    t = _threading.Thread(
        target=lambda: _ctx.run(worker), daemon=True, name="adequacy-front"
    )
    record["thread"] = t
    publish_study("front", record, t)
    return {"status": "running", "plan": plan}


# --------------------------------------------------------------------------
# Apply a point
# --------------------------------------------------------------------------


def _class_of(table: str) -> str:
    from services.network_bulk import _COMPONENT_ATTRS

    for cls, attr in _COMPONENT_ATTRS.items():
        if attr == table:
            return cls
    raise HTTPException(422, f"capacities of {table} cannot be applied")


#: At or under this size (MW or MWh) a design does not build the asset.
_UNBUILT = 1e-6


def _apply_rows(
    record: dict | None, index: int, expected_revision: int, expect: dict | None = None
) -> dict:
    """``{component_class: [{"name", "updates"}]}`` for the point, or the
    refusal, before any write (no partial apply)."""
    import pandas as pd

    from services import dirty_state
    from services.adequacy.sweep import _CAPACITY_ATTRS
    from services.study_state import out_of_date_note

    if not record:
        raise HTTPException(404, "no front study has been run in this session")
    if record.get("status") not in ("done", "aborted") or not record.get("result"):
        raise HTTPException(409, f"the front study is {record.get('status')}")
    if front_edited_since(record) is not False:
        raise HTTPException(
            409,
            out_of_date_note(record)
            or "the network has changed since the front study started; rerun it",
        )
    current = dirty_state.revision()
    if expected_revision != current:
        raise HTTPException(
            409,
            f"expected network revision {expected_revision}, it is {current}",
        )
    points = record["result"].get("points") or []
    if not 0 <= index < len(points):
        raise HTTPException(422, f"no front point {index}")
    if expect is not None:
        # Under the mutation lock: a run that finished after the caller read
        # the row has replaced the record, and its point at `index` may be
        # another design though the network revision has not moved.
        from services.adequacy.front_words import (
            APPLY_ROW_CHANGED,
            bound_row_changed,
            front_rows,
        )

        changed = bound_row_changed(front_rows(record)[index], expect)
        if changed:
            raise HTTPException(
                409, f"{APPLY_ROW_CHANGED} (differs: {', '.join(changed)})"
            )
    p = points[index]
    if p.get("status") != "ok" or not p.get("point"):
        raise HTTPException(422, f"front point {index} did not solve")
    caps = p["point"].get("capacities") or {}

    n = PyPSAService.get_network()
    if isinstance(n.snapshots, pd.MultiIndex):
        raise HTTPException(
            422,
            "a front point holds one size per asset; applying it to a "
            "multi-period network is not defined",
        )
    want: dict[str, tuple[str, str]] = {}
    for table, nom in _CAPACITY_ATTRS:
        df = getattr(n, table)
        ext = f"{nom}_extendable"
        if not df.empty and ext in df.columns:
            for name in df.index[df[ext].astype(bool)]:
                want[f"{table}:{name}"] = (table, nom)
    unknown = sorted(set(caps) - set(want))
    missing = sorted(set(want) - set(caps))
    if unknown or missing:
        raise HTTPException(
            422,
            "the point does not match the network's extendable assets "
            f"(not extendable here: {unknown[:5]}; not in the point: {missing[:5]})",
        )
    rows: dict[str, list] = {}
    for key, size in caps.items():
        table, nom = want[key]
        if (
            isinstance(size, bool)
            or not isinstance(size, (int, float))
            or not math.isfinite(size)
            or size < 0
        ):
            raise HTTPException(
                422, f"{key} has no finite, non-negative solved size ({size})"
            )
        rows.setdefault(_class_of(table), []).append(
            {
                "name": key.split(":", 1)[1],
                # A fixed size of 0 is refused by every later solve. An asset
                # the design leaves out keeps its limits and is set inactive.
                "updates": {nom: float(size), f"{nom}_extendable": False}
                if size > _UNBUILT
                else {nom: 0.0, "active": False},
            }
        )
    return rows


def _left_out_size(row: dict) -> list[str]:
    """The solved-size column of an asset the design leaves out, else none. A
    solve skips an inactive asset, so the last plan's size would stay there
    and count in every reader of the solved sizes."""
    if "active" not in row["updates"]:
        return []
    return [f"{next(c for c in row['updates'] if c != 'active')}_opt"]


def _snapshot_rows(n, rows: dict) -> list:
    """The current values of every cell the apply writes, to put back if a later class's bulk edit refuses."""
    from services.network_bulk import _COMPONENT_ATTRS

    saved = []
    for cls, cls_rows in rows.items():
        df = getattr(n, _COMPONENT_ATTRS[cls])
        for r in cls_rows:
            for col in [*r["updates"], *_left_out_size(r)]:
                saved.append((df, r["name"], col, df.at[r["name"], col]))
    return saved


def _undo_top():
    from services import undo_service

    top = undo_service.peek_entry()
    return (undo_service.depth(), top[0] if top else None)


def apply_front_point(
    record: dict | None,
    index: int,
    expected_revision: int,
    *,
    expect: dict | None = None,
    refuse_busy=None,
    state_update=None,
) -> dict:
    """Fix every extendable asset at the point's size (nominal = size,
    extendable off), and set one the point does not build inactive, through the bulk edit and its validators, as ONE undo
    step and ONE revision bump. All or nothing: every check runs under the
    mutation lock before the first write (``refuse_busy``, the study mesh,
    under the solver-state lock as `_publish_study` takes it); an undo step
    that cannot be recorded refuses; a bulk edit that refuses after an earlier
    class was written puts that class's values back. Like any edit outside
    /api/network/ (`routers/flow.py`'s energization edit), it marks the
    project dirty, bumps the inputs and clears the dispatch the old sizes
    produced; ``state_update`` then resets the solve status."""
    from services import dirty_state
    from services.dispatch_status import clear_dispatch
    from services.network_bulk import _COMPONENT_ATTRS, apply_bulk_update
    from services.network_undo import push_undo_snapshot

    lock = PyPSAService.get_lock()
    with lock:
        if refuse_busy is not None:
            with PyPSAService.get_solver_state_lock():
                refuse_busy()
        rows = _apply_rows(record, index, expected_revision, expect)
        n = PyPSAService.get_network()
        saved = _snapshot_rows(n, rows)
        before = _undo_top()
        push_undo_snapshot()
        if _undo_top() == before:
            raise HTTPException(
                409, "the undo step could not be recorded; nothing was applied"
            )
        try:
            for cls, cls_rows in rows.items():
                apply_bulk_update({"component_class": cls, "rows": cls_rows})
            # The bulk edit takes inputs only, and a solved size is a result.
            for cls, cls_rows in rows.items():
                df = getattr(n, _COMPONENT_ATTRS[cls])
                for r in cls_rows:
                    for col in _left_out_size(r):
                        df.at[r["name"], col] = 0.0
            rev = dirty_state.bump_revision()
            dirty_state.mark_dirty()
            cleared = clear_dispatch(n)
        except BaseException:
            from services import undo_service

            for df, name, col, value in saved:
                df.at[name, col] = value
            # The step this apply pushed would undo to the state it is back
            # at already; drop it so the user's next undo is their own edit.
            undo_service.pop_entry()
            raise
        finally:
            dirty_state.bump_inputs()
        left_out = [
            r["name"] for rs in rows.values() for r in rs if "active" in r["updates"]
        ]
        # The chosen point, read by both results surfaces (Guided §10 and
        # Expert): which design was put on the network, at which revision.
        record["applied"] = {
            "index": index,
            "network_revision": rev,
            "at": time.time(),
            "left_out": left_out,
        }
    if cleared and state_update is not None:
        state_update(status="idle", condition=None, objective=None, solve_time=None)
    return {
        "applied": index,
        "fixed": sum(len(r) for r in rows.values()) - len(left_out),
        "left_out": left_out,
        "network_revision": rev,
    }
