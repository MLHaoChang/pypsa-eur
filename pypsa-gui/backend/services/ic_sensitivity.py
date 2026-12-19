"""
The investment case's sensitivities, run through the run queue (business-case
20; owner decision TRIAGE-1201; GK B (80) plan conditions).

`start` (the route, on the request) records the base the steps depart from and
queues the first step as an `ic_sensitivity` job; each job (`run_queued`) takes
one step and `chain` queues the next once it has finished, so a user's solve
waits behind at most one sensitivity solve. A step:

1. loads the SAVED project into an off-to-the-side context and refuses as
   stale unless its input fingerprint and finance assumptions hash are the
   base's (the saved project is what the report was built on);
2. changes one driver on copies (`services.finance.sensitivity` for the
   contract and finance-input steps, `capex_step` / `opex_step` here for the
   network's owner assets — the set `build_finance_case` treats as owned);
3. re-solves the copy with `run_simulation`, isolated like the site-today
   baseline (a private lock, stop event, log queue and state sink: no run
   evidence, no live state, the project's files untouched);
4. builds the case with the investment case's own builder and runs the
   finance engine: NPV at the WACC and the post-tax project IRR, the
   report's headline pair.

Only `investment_sensitivity.json` is written, and only while its run is the
one running (`services.finance.sensitivity.set_step`).
"""

from __future__ import annotations

import copy
import json
import logging
import queue
import threading
import uuid
from functools import partial
from pathlib import Path

from services.asset_schema.derive import (
    apply_parts,
    effective_discount_rate,
    has_parts,
    number,
)
from services.asset_schema.schema import CLASS_ATTR, composite_parts
from services.finance import sensitivity as S
from services.finance.case import FinanceRefused
from services.pypsa_service import PyPSAService
from services.solve_queue import KIND_IC_SENSITIVITY as KIND

logger = logging.getLogger(__name__)


class StepStale(Exception):
    """The saved project is no longer the base the run started from."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class StepAborted(Exception):
    """The run was stopped while this step ran; nothing is written."""


# ── the network steps ──────────────────────────────────────────────────────


def _frame(n, comp: str):
    return getattr(n, CLASS_ATTR[comp])


def _rate(row, global_rate: float) -> float:
    return effective_discount_rate(row.get("discount_rate"), global_rate)


def capex_step(n, owned, f: float, global_rate: float) -> list[str]:
    """Owner assets' purchase costs × `f` on `n` (mutated); the assets
    touched. A priced composite asset moves each part's upfront cost, and its
    FOM share ÷ `f` so its fixed O&M stays put (that is the opex driver); a
    plain asset moves `overnight_cost` and `capital_cost` together."""
    touched: list[str] = []
    for comp, name in owned:
        df = _frame(n, comp)
        if name not in df.index:
            continue
        row = df.loc[name]
        if has_parts(comp, row):
            parts: dict[str, float] = {}
            for spec in composite_parts(comp):
                ov = number(row.get(spec.column("overnight")))
                if ov is None:
                    continue
                parts[spec.column("overnight")] = ov * f
                share = number(row.get(spec.column("fom_share")))
                if share:
                    parts[spec.column("fom_share")] = share / f
            apply_parts(n, comp, name, parts, discount_rate=_rate(row, global_rate))
            touched.append(name)
            continue
        moved = False
        for col in ("capital_cost", "overnight_cost"):
            if col in df.columns:
                v = number(df.at[name, col])
                if v is not None and v != 0:
                    df.at[name, col] = v * f
                    moved = True
        if moved:
            touched.append(name)
    if not touched:
        raise S.StepRefused(
            "no_owner_capex", "the owner's assets carry no purchase cost"
        )
    return touched


def opex_step(n, owned, f: float, global_rate: float) -> list[str]:
    """Owner assets' operating costs × `f` on `n` (mutated): the marginal
    cost (its time series too) and the fixed O&M (a composite asset's FOM
    share); the assets touched."""
    touched: list[str] = []
    for comp, name in owned:
        df = _frame(n, comp)
        if name not in df.index:
            continue
        moved = False
        if "marginal_cost" in df.columns:
            v = number(df.at[name, "marginal_cost"])
            if v:
                df.at[name, "marginal_cost"] = v * f
                moved = True
        dyn = getattr(n, f"{CLASS_ATTR[comp]}_t", None)
        mc_t = getattr(dyn, "marginal_cost", None) if dyn is not None else None
        if mc_t is not None and name in mc_t.columns:
            mc_t[name] = mc_t[name] * f
            moved = moved or bool((mc_t[name] != 0).any())
        row = df.loc[name]
        if has_parts(comp, row):
            parts = {}
            for spec in composite_parts(comp):
                share = number(row.get(spec.column("fom_share")))
                if share:
                    parts[spec.column("fom_share")] = share * f
            if parts:
                apply_parts(n, comp, name, parts, discount_rate=_rate(row, global_rate))
                moved = True
        elif "fom_cost" in df.columns:
            v = number(df.at[name, "fom_cost"])
            if v:
                df.at[name, "fom_cost"] = v * f
                moved = True
        if moved:
            touched.append(name)
    if not touched:
        raise S.StepRefused(
            "no_owner_opex", "the owner's assets carry no operating cost"
        )
    return touched


# ── one step ───────────────────────────────────────────────────────────────

# The files `_hydrate_context_from_disk` reads: a save rewrites them.
_SAVED_FILES = ("network.nc", "solver_config.json", "results_state.pkl", "user_ts.json")
_LOAD_TRIES = 3


def _saved_stamp(storage_dir: str) -> tuple:
    out = []
    for f in _SAVED_FILES:
        try:
            st = (Path(storage_dir) / f).stat()
        except FileNotFoundError:
            out.append((f, None))
            continue
        out.append((f, st.st_ino, st.st_size, st.st_mtime_ns))
    return tuple(out)


def _load_saved(storage_dir: str, name: str):
    """The saved project as a private context. A save that lands while the
    files are read would mix two saves, so the files' stamps are compared
    before and after the load (GK B (80) C2: re-check after loading, never
    the live `mutation_lock`); a load that never sees them settle is stale."""
    from routers.projects import _hydrate_context_from_disk

    for _ in range(_LOAD_TRIES):
        before = _saved_stamp(storage_dir)
        ctx = PyPSAService.build_context()
        ctx.storage_dir = str(storage_dir)
        _hydrate_context_from_disk(ctx, Path(storage_dir), name)
        if _saved_stamp(storage_dir) == before:
            return ctx
    raise StepStale("the saved project was being saved while it was read: run again")


def _same_table(a, b) -> bool:
    import numpy as np

    if a is None or b is None:
        return a is None and b is None
    if a.shape != b.shape or not a.index.equals(b.index):
        return False
    if hasattr(a, "columns") and list(a.columns) != list(b.columns):
        return False
    try:
        return bool(
            np.array_equal(
                a.to_numpy(dtype=float), b.to_numpy(dtype=float), equal_nan=True
            )
        )
    except (TypeError, ValueError):
        return bool(a.equals(b))


def _as_saved(live, saved, acc: str, attr: str, a, b):
    """Both tables over the union of their columns, a column one of them lacks
    read as the attribute's PyPSA default. A save writes only the columns that
    differ from that default (`Network.export_to_netcdf`), so a unit that never
    dispatched reloads with no column at all (finance-2 walkthrough 04: the
    data-centre template's idle UPS and BESS). Only an asset both networks
    have is filled: a column of an asset one side lacks still differs."""
    from services.dispatch_status import output_default

    if a is None or b is None:
        return a, b
    comp = acc.removesuffix("_t")
    default = output_default(live, acc, attr)
    if default is None:
        return a, b
    both = live.components[comp].static.index.intersection(
        saved.components[comp].static.index
    )
    cols = a.columns.union(b.columns, sort=False)
    if not cols.difference(a.columns.intersection(b.columns)).isin(both).all():
        return a, b
    return (
        a.reindex(columns=cols, fill_value=default),
        b.reindex(columns=cols, fill_value=default),
    )


def same_dispatch(live, saved) -> bool:
    """The saved network's solve is the live one's, value for value: the
    objective and every table `dispatch_digest` reads. A digest cannot say
    so — it hashes the bytes, and a save writes a −0.0 price as +0.0 and
    leaves out an all-default column (`_as_saved`)."""
    from services import dispatch_status as D

    if getattr(live, "objective", None) != getattr(saved, "objective", None):
        return False
    for acc, attr in D._DIGEST_T_TABLES:
        a, b = _as_saved(
            live,
            saved,
            acc,
            attr,
            getattr(getattr(live, acc, None), attr, None),
            getattr(getattr(saved, acc, None), attr, None),
        )
        if not _same_table(a, b):
            return False
    for comp, col in D._DIGEST_STATIC:
        fa, fb = getattr(live, comp, None), getattr(saved, comp, None)
        ca = fa[col] if fa is not None and col in fa.columns else None
        cb = fb[col] if fb is not None and col in fb.columns else None
        if not _same_table(ca, cb):
            return False
    return _same_table(
        getattr(live, "snapshot_weightings", None),
        getattr(saved, "snapshot_weightings", None),
    )


def _saved_key(ctx, campus_digest) -> tuple[str, dict, str]:
    """(assumptions hash, its parts, input fingerprint) of a loaded saved project."""
    from routers import results as R
    from services.workflow_tools import _network_input_fingerprint

    h, parts = R._ic_assumptions(
        ctx.solver_state.get("solver_config"),
        ctx.network,
        lock=threading.Lock(),
        extra_assets=campus_digest,
        result_df=partial(R._result_df, state=ctx.solver_state),
    )
    return h, parts, _network_input_fingerprint(ctx)


def saved_base(
    storage_dir: str,
    project_name: str,
    *,
    live_network,
    live_parts: dict,
    live_fingerprint: str,
    campus_digest,
) -> tuple[str, str]:
    """(the saved project's assumptions hash, its input fingerprint) when the
    saved project is the live base the report was built on: the same input
    fingerprint, the same assumption parts but the dispatch digest, and the
    same solve value for value (`same_dispatch`). Raises `StepStale`
    otherwise. The steps then compare the saved project to these exactly."""
    ctx = _load_saved(storage_dir, project_name)
    h, parts, fp = _saved_key(ctx, campus_digest)
    if fp != live_fingerprint:
        raise StepStale("the saved project differs from the open one: save it first")
    differ = sorted(
        k
        for k in set(parts) | set(live_parts)
        if k != "dispatch" and parts.get(k) != live_parts.get(k)
    )
    if differ or not same_dispatch(live_network, ctx.network):
        raise StepStale("the saved project differs from the open one: save it first")
    return h, fp


def owner_assets(n, cfg, owner, *, result_df, lost_load):
    """(the owner, its assets) exactly as `build_finance_case` resolves them."""
    from services.results.finance_case import _resolve_owner
    from services.results.value_flows import value_flow_ledger

    got = value_flow_ledger(n, cfg, result_df=result_df, lost_load=lost_load)
    if got is None:
        raise S.StepRefused(
            "value_flows_not_configured", "the project has no value flows"
        )
    return _resolve_owner(got[1], owner)


def evaluate(
    storage_dir: str,
    project_name: str,
    base: dict,
    key: str,
    stop_event: threading.Event,
    *,
    solve=None,
) -> dict:
    """One step's NPV and IRR (see the module docstring). Raises `StepStale`,
    `StepAborted`, `S.StepRefused` or `FinanceRefused`."""
    from routers import results as R
    from services.provenance_graph.runs import input_fingerprint
    from services.solver.periodized_costs import rate_in_force

    if solve is None:
        from services.solver_service import run_simulation as solve
    ctx = _load_saved(storage_dir, project_name)
    a_hash, _parts, fp = _saved_key(ctx, base.get("campus_digest"))
    if fp != base["fingerprint"]:
        # A base recorded under an older recipe still matches unchanged inputs (FP-OLD-1): one more walk, only
        # on a mismatch (a step, never a poll); unreadable inputs read None, so stale.
        fp = input_fingerprint(ctx, recorded=base["fingerprint"])
    if fp != base["fingerprint"]:
        raise StepStale("the saved project changed since the sensitivities started")
    if a_hash != base["assumptions_hash"]:
        raise StepStale(
            "the investment case's inputs changed since the sensitivities started"
        )
    n0 = ctx.network
    cfg0 = ctx.solver_state.get("solver_config")
    rdf0 = partial(R._result_df, state=ctx.solver_state)
    if stop_event.is_set():
        raise StepAborted()

    d, _side = S.split_key(key)
    delta = S.signed_step(key)
    n = n0.copy()
    cfg = copy.deepcopy(cfg0)
    detail: dict = {}
    if d.key == "ppa_price":
        owner, _ = owner_assets(
            n0,
            cfg0,
            base.get("owner"),
            result_df=rdf0,
            lost_load=ctx.solver_state.get("last_lost_load"),
        )
        com = cfg0.commercial
        raw = (
            com.model_dump(mode="json")
            if hasattr(com, "model_dump")
            else copy.deepcopy(com or {})
        )
        raw, detail["contracts"] = S.ppa_step(raw, owner, 1.0 + delta)
        cfg.commercial = (
            type(com).model_validate(raw) if hasattr(com, "model_validate") else raw
        )
    elif d.key in ("capex", "opex"):
        _, owned = owner_assets(
            n0,
            cfg0,
            base.get("owner"),
            result_df=rdf0,
            lost_load=ctx.solver_state.get("last_lost_load"),
        )
        rate = rate_in_force(getattr(cfg0, "discount_rate", None))
        step = capex_step if d.key == "capex" else opex_step
        detail["assets"] = step(n, owned, 1.0 + delta, rate)
    elif d.key == "discount_rate":
        cfg.finance = S.discount_rate_step(dict(cfg0.finance or {}), delta)
        detail["wacc"] = cfg.finance["wacc_nominal"]
    else:
        cfg.finance, detail["floored"] = S.degradation_step(
            dict(cfg0.finance or {}), delta
        )

    side = PyPSAService.build_context()
    side.network = n
    side.storage_dir = str(storage_dir)
    sink: dict = {}
    with PyPSAService.solving_context(side):
        status, condition = solve(
            cfg,
            n,
            threading.Lock(),
            stop_event,
            queue.SimpleQueue(),
            state_update=lambda **kw: sink.update(kw),
        )
    if stop_event.is_set():
        raise StepAborted()
    if status not in ("ok", "optimal"):
        raise S.StepRefused(
            "not_solved", f"the optimisation found no answer ({condition or status})"
        )
    with PyPSAService.solving_context(side):
        case = R._ic_build_case(
            n,
            cfg,
            owner=base.get("owner"),
            lost_load=sink.get("last_lost_load"),
            campus=None,
            growth_flags=tuple(base.get("growth_flags") or ()),
            result_df=partial(R._result_df, state=sink),
            project_dir=Path(storage_dir),
            lock=threading.Lock(),
        )()
    if stop_event.is_set():
        raise StepAborted()
    from services.finance.engine import run_case
    from services.finance.packs.base import load_pack

    pack = (
        load_pack(case.inputs.tax_pack_id, as_of=case.inputs.financial_close)
        if case.inputs.tax_pack_id
        else None
    )
    result = run_case(case, pack)
    m = result.metrics
    return {
        "npv": _num(m.get("project_post_tax_npv")),
        "irr": _num(m.get("project_post_tax_irr")),
        "flags": list(result.flags),
        **detail,
    }


def _num(v):
    import math

    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def run_queued(job, stop_event: threading.Event, *, solve=None) -> str:
    """The queue's runner body for an `ic_sensitivity` job: one step, its
    outcome written to the record. Returns the queue status for the job."""
    spec = json.loads(job.solver_config_json or "{}")
    run_id, key, sd = spec.get("run_id"), spec.get("step"), job.storage_dir
    rec = S.read_record(sd) if sd else None
    if not rec or rec.get("run_id") != run_id or rec.get("status") != "running":
        return "aborted"  # superseded or stopped: nothing to do
    if not S.set_step(sd, run_id, key, status="running", job_id=str(job.id)):
        return "aborted"
    try:
        vals = evaluate(sd, job.project_id, rec["base"], key, stop_event, solve=solve)
    except StepStale as exc:
        S.stop(sd, run_id, status="stale", reason=exc.reason)
        return "failed"
    except StepAborted:
        S.stop(sd, run_id, status="aborted")
        return "aborted"
    except S.StepRefused as exc:
        S.set_step(sd, run_id, key, status="failed", code=exc.code, reason=exc.reason)
        return "failed"
    except FinanceRefused as exc:
        S.set_step(
            sd,
            run_id,
            key,
            status="failed",
            code=exc.code,
            reason="the investment case could not be priced on this step",
        )
        return "failed"
    except Exception:  # noqa: BLE001 - recorded, the chain goes on
        logger.exception("ic_sensitivity: step %s failed", key)
        S.set_step(
            sd,
            run_id,
            key,
            status="failed",
            code="internal_error",
            reason="the step stopped on an internal error",
        )
        return "failed"
    S.set_step(sd, run_id, key, status="done", **vals)
    return "completed"


# ── the chain ──────────────────────────────────────────────────────────────


def _enqueue(
    project_name: str,
    *,
    project_key,
    storage_dir: str,
    run_id: str,
    key: str,
    user_id=None,
):
    from services import solve_queue as sq

    return sq.solve_queue.enqueue_unique(
        project_name,
        project_key=project_key,
        storage_dir=storage_dir,
        solver_config_json=json.dumps({"run_id": run_id, "step": key}),
        enqueued_by_user_id=user_id,
        kind=KIND,
    )


def chain(job) -> None:
    """After a step's job has finished: queue the next step of its run, or
    mark the run done. A run another job of the project now blocks is stale."""
    spec = json.loads(job.solver_config_json or "{}")
    run_id, sd = spec.get("run_id"), job.storage_dir
    rec = S.read_record(sd) if sd else None
    if not rec or rec.get("run_id") != run_id or rec.get("status") != "running":
        return
    key = S.next_step(rec)
    if key is None:
        S.finish_if_done(sd, run_id)
        return
    nxt, created = _enqueue(
        job.project_id,
        project_key=job.project_key,
        storage_dir=sd,
        run_id=run_id,
        key=key,
        user_id=job.enqueued_by_user_id,
    )
    if not created:
        S.stop(
            sd,
            run_id,
            status="stale",
            reason="another run of this project was queued while the sensitivities ran",
        )
        return
    S.update(sd, run_id, lambda r: r.__setitem__("job_id", str(nxt.id)))


# A step's queue job in one of these states will never run or chain: a
# queue-level cancel (`aborted`) or a restart under it (`interrupted`, or the
# job gone from the in-memory queue).
_JOB_GONE = ("aborted", "interrupted")
_GONE_REASON = "the step's run-queue job was stopped or the app restarted"


def settle(storage_dir: str) -> dict | None:
    """The record, after stopping a running run whose current step's queue
    job is gone (GK B (80) #2280 ask 3): otherwise it would read running for
    ever and refuse every start until Stop. A job that has finished is the
    gap before `chain` queues the next step, and stays running."""
    from services import solve_queue as sq

    rec = S.read_record(storage_dir)
    if not rec or rec.get("status") != "running":
        return rec
    try:
        job = sq.solve_queue.get_job(uuid.UUID(rec.get("job_id") or ""))
    except ValueError:
        job = None
    if job is not None and job.get("status") not in _JOB_GONE:
        return rec
    return S.stop(
        storage_dir, rec["run_id"], status="aborted", reason=_GONE_REASON
    ) or S.read_record(storage_dir)


def job_cancelled(job) -> None:
    """The queue cancelled this step's job before it ran: stop its run."""
    spec = json.loads(job.solver_config_json or "{}")
    if job.storage_dir and spec.get("run_id"):
        S.stop(job.storage_dir, spec["run_id"], status="aborted", reason=_GONE_REASON)


def chain_failed(job) -> None:
    """`chain` raised after this step's job finished: no next step will be
    queued, so stop the run rather than leave it running (GK B (80) #2280)."""
    spec = json.loads(job.solver_config_json or "{}")
    if job.storage_dir and spec.get("run_id"):
        S.stop(
            job.storage_dir,
            spec["run_id"],
            status="aborted",
            reason="the next step could not be queued",
        )


def start(
    *, project_name: str, project_key, storage_dir: str, base: dict, user_id=None
) -> dict:
    """Record the run and queue its first step; the record. 409 while a run
    is recorded as running (between two steps no job is queued, so the queue
    alone would let a second start replace it; Stop ends a run whose job is
    gone), and 409 when the project already has a queued or running job (the
    queue's one-job rule): the earlier record is then put back untouched."""
    from fastapi import HTTPException

    with S._LOCK:
        prev = settle(storage_dir)
        if prev and prev.get("status") == "running":
            raise HTTPException(
                409,
                {
                    "error_kind": "ic_sensitivity_project_busy",
                    "message": "the sensitivities are already running; wait for them or stop them",
                },
            )
        rec = S.new_record(storage_dir, base)
        job, created = _enqueue(
            project_name,
            project_key=project_key,
            storage_dir=storage_dir,
            run_id=rec["run_id"],
            key=S.STEP_KEYS[0],
            user_id=user_id,
        )
        if not created:
            S.restore(storage_dir, prev)
            raise HTTPException(
                409,
                {
                    "error_kind": "ic_sensitivity_project_busy",
                    "message": f"the project already has a {job.kind} job {job.status}; "
                    "wait for it or stop it",
                },
            )
        return (
            S.update(
                storage_dir,
                rec["run_id"],
                lambda r: r.__setitem__("job_id", str(job.id)),
            )
            or rec
        )


def abort(storage_dir: str) -> dict | None:
    """Stop the running run: every unfinished step reads stopped, and the
    queue job of the current step is aborted. None when nothing runs."""
    from services import solve_queue as sq

    rec = S.read_record(storage_dir)
    if not rec or rec.get("status") != "running":
        return None
    got = S.stop(storage_dir, rec["run_id"], status="aborted")
    jid = rec.get("job_id")
    if jid:
        try:
            sq.solve_queue.abort(uuid.UUID(jid))
        except ValueError:
            pass
    return got
