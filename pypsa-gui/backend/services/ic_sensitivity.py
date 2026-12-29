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

import contextvars
import copy
import json
import logging
import queue
import threading
import uuid
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from services import fuel_curve
from services.asset_schema.derive import (
    apply_parts,
    effective_discount_rate,
    has_parts,
    number,
    scale_purchase_cost,
    upfront_zero_beside_yearly,
)
from services.asset_schema.schema import CLASS_ATTR, composite_parts
from services.finance import sensitivity as S
from services.finance.case import FinanceRefused
from services.solver.periodized_costs import Rates
from services.solver.process_uc import RANKED, REAL_ONLY, is_window_base
from services.solver.real_starts import (
    MethodUnknown,
    not_solved_reason,
    with_the_plans_method,
)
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


def _rate(row, global_rate: Rates | float) -> float:
    return effective_discount_rate(row.get("discount_rate"), global_rate)


def capex_step(n, owned, f: float, global_rate: Rates | float) -> list[str]:
    """Owner assets' purchase costs × `f` on `n` (mutated); the assets
    touched (`derive.scale_purchase_cost`); the fixed O&M is the opex driver."""
    touched: list[str] = []
    for comp, name in owned:
        df = _frame(n, comp)
        if name not in df.index:
            continue
        if scale_purchase_cost(
            n, comp, name, f, discount_rate=_rate(df.loc[name], global_rate)
        ):
            touched.append(name)
    if not touched:
        for comp, name in owned:
            df = _frame(n, comp)
            if name in df.index and upfront_zero_beside_yearly(df.loc[name]):
                raise S.StepRefused(
                    "no_owner_capex",
                    f"the upfront cost of \u201c{name}\u201d is 0, and the solve then ignores its yearly cost. "
                    "Enter the upfront cost, or clear it to use the yearly cost",
                )
        raise S.StepRefused(
            "no_owner_capex", "the owner's assets carry no purchase cost"
        )
    return touched


def opex_step(n, owned, f: float, global_rate: Rates | float) -> list[str]:
    """Owner assets' operating costs × `f` on `n` (mutated): the marginal and
    stand-by cost (their time series too) and the fixed O&M (a composite
    asset's FOM share); the assets touched. A cost the solve derives from a
    fuel curve or a run-hour O&M moves through its inputs, since the solve
    writes the derived column again (`fuel_curve.apply`). Start-up and
    shut-down costs stay put."""
    touched: list[str] = []
    for comp, name in owned:
        df = _frame(n, comp)
        if name not in df.index:
            continue
        moved = False
        row = df.loc[name]
        derived = fuel_curve.owned(row) if comp == "Generator" else ()
        inputs = (
            (fuel_curve.PRICE, fuel_curve.OM_MWH, fuel_curve.OM_HOUR) if derived else ()
        )
        for col in ("marginal_cost", "stand_by_cost", *inputs):
            v = number(row.get(col))
            if v:
                df.at[name, col] = v * f
                moved = True
        dyn = getattr(n, f"{CLASS_ATTR[comp]}_t", None)
        for col in ("marginal_cost", "stand_by_cost"):
            series = getattr(dyn, col, None) if dyn is not None else None
            if series is not None and name in series.columns:
                series[name] = series[name] * f
                moved = moved or bool((series[name] != 0).any())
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
    digest: bool = False,
) -> dict:
    """One step's NPV and IRR (see the module docstring). Raises `StepStale`,
    `StepAborted`, `S.StepRefused` or `FinanceRefused`. With `digest`, also
    the stepped inputs' assumptions hash (`assumptions_hash`), read on the
    copy and its solve (a chat step's run evidence, live-voice 24)."""
    from routers import results as R
    from services.provenance_graph.runs import input_fingerprint
    from services.solver.periodized_costs import rate_in_force, rates_in_force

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
    try:
        cfg = copy.deepcopy(
            with_the_plans_method(n0, cfg0, ranked=is_window_base(n0))
        )  # a step is compared with the case it varies, and solved to the same precision
    except MethodUnknown as exc:
        raise S.StepRefused("plan_method_unknown", str(exc)) from exc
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
        rate_in_force(getattr(cfg0, "discount_rate", None))  # a null is refused
        rate = rates_in_force(cfg0)
        step = capex_step if d.key == "capex" else opex_step
        detail["assets"] = step(n, owned, 1.0 + delta, rate)
    elif d.key == "discount_rate":
        cfg.finance = S.discount_rate_step(dict(cfg0.finance or {}), delta)
        detail["wacc"] = cfg.finance["wacc_nominal"]
    else:
        cfg.finance, detail["floored"] = S.degradation_step(
            dict(cfg0.finance or {}),
            delta,
            storages={*n0.storage_units.index, *n0.stores.index},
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
            uc_check=False,
        )
    if stop_event.is_set():
        raise StepAborted()
    if status not in ("ok", "optimal"):
        why = "the optimisation found no answer"
        if getattr(cfg, "process_uc", None) in (REAL_ONLY, RANKED):
            why += f": {not_solved_reason(condition)}"
        else:
            why += f" ({condition or status})"
        raise S.StepRefused("not_solved", why)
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
        if digest:
            detail["assumptions_hash"] = R._ic_assumptions(
                cfg,
                n,
                lock=threading.Lock(),
                extra_assets=base.get("campus_digest"),
                result_df=partial(R._result_df, state=sink),
            )[0]
    if stop_event.is_set():
        raise StepAborted()
    from services.finance.engine import run_case
    from services.finance import irr_note
    from services.results import starts_flags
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
        **(
            {
                "irr_note": note,
                "irr_note_figures": irr_note.figures(
                    result.flags, m, "project_post_tax"
                ),
            }
            if (note := irr_note.notes(result.flags, m).get("project_post_tax"))
            else {}
        ),
        "flags": list(result.flags),
        "precision": starts_flags.reach(result.flags),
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
    if spec.get("chat_step"):
        return run_step(job, spec, stop_event, solve=solve)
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
    mark the run done. A run another job of the project now blocks is stale.
    A chat step is one job: nothing follows it."""
    spec = json.loads(job.solver_config_json or "{}")
    if spec.get("chat_step"):
        return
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
    """The queue cancelled this step's job before it ran: stop its run (a
    chat step: its outcome row reads interrupted, with no values)."""
    spec = json.loads(job.solver_config_json or "{}")
    if spec.get("chat_step"):
        _publish_step(spec["chat_step"], "interrupted", error=_STEP_GONE)
        return
    if job.storage_dir and spec.get("run_id"):
        S.stop(job.storage_dir, spec["run_id"], status="aborted", reason=_GONE_REASON)


def chain_failed(job) -> None:
    """`chain` raised after this step's job finished: no next step will be
    queued, so stop the run rather than leave it running (GK B (80) #2280)."""
    spec = json.loads(job.solver_config_json or "{}")
    if spec.get("chat_step"):
        return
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


# ── one step from chat (live-voice 24; owner decision LV10-COMM-1) ──────────
#
# The chat queues ONE step (a driver and a side) as an `ic_sensitivity` job
# on the saved project, through the panel's own guards (`routers.results.
# _ics_base`). The model names a driver key and a side and nothing else: the
# step is the server's (`S.DRIVERS`). The card binds the saved input
# fingerprint, the base assumptions hash and the step (`card`); the approve
# re-checks them (`require_current`), and the queue re-checks every guard and
# the binding once more under the record lock (`queue_step`). A card queues at
# most one job. The step publishes run evidence of kind
# `run_evidence.IC_SENSITIVITY_STEP_KIND`: an attempt row when it is queued,
# then one outcome row; only a finished step's row carries values.

_ARGS = frozenset({"driver", "side"})
# Arguments a model might send to set the step itself: refused by name.
_NUMERIC_ARGS = frozenset(
    {"step", "value", "factor", "delta", "size", "percent", "amount"}
)
_BOUND = ("project", "fingerprint", "assumptions_hash", "key")
_CARD: contextvars.ContextVar = contextvars.ContextVar("ic_step_card", default=None)
STEP_UNAVAILABLE = {
    "error_kind": "sensitivity_step_unavailable",
    "message": "the step's card could not be prepared; nothing was queued",
}
_STEP_GONE = {
    "error_kind": "sensitivity_step_interrupted",
    "message": "the step's run-queue job was stopped or the app restarted; no value was kept",
}


def _refuse(detail: dict, status: int = 409):
    """Each call writes its `{"error_kind": ..., "message": ...}` as a literal,
    so the error-kind manifest test finds the kind (ERROR-KIND-KEY-1)."""
    from fastapi import HTTPException

    raise HTTPException(status, detail)


def step_key(args: dict) -> str:
    """The step key (`driver:side`) of a chat call, or a typed refusal: an
    argument that sets the step, any argument but driver and side, an unknown
    driver or side."""
    args = args or {}
    extra = set(args) - _ARGS
    if extra & _NUMERIC_ARGS or any(
        isinstance(args[k], (int, float)) and not isinstance(args[k], bool)
        for k in args
    ):
        _refuse(
            {
                "error_kind": "sensitivity_step_numeric_step",
                "message": "the step size is the server's for each driver; name only a driver and a side",
            },
            422,
        )
    if extra:
        _refuse(
            {
                "error_kind": "sensitivity_step_path_refused",
                "message": "only a driver and a side are accepted; no path, target or other argument",
            },
            422,
        )
    driver, side = args.get("driver"), args.get("side")
    if not isinstance(driver, str) or driver not in S.DRIVER_BY_KEY:
        _refuse(
            {
                "error_kind": "sensitivity_step_unknown_driver",
                "message": "unknown driver; use one of " + ", ".join(S.DRIVER_BY_KEY),
            },
            422,
        )
    if side not in S.SIDES:
        _refuse(
            {
                "error_kind": "sensitivity_step_unknown_side",
                "message": "unknown side; use low or high",
            },
            422,
        )
    return f"{driver}:{side}"


def _binding(key: str) -> tuple[dict, object, dict]:
    """(the binding, the active context, the base) for step `key` now, through
    the panel's guards (each refuses with its own `ic_sensitivity_*` kind)."""
    from routers import results as R

    ctx, base = R._ics_base()
    d, side = S.split_key(key)
    binding = {
        "project": str(ctx.project_uuid or ctx.loaded_project),
        "fingerprint": base["fingerprint"],
        "assumptions_hash": base["assumptions_hash"],
        "key": key,
        "driver": d.key,
        "side": side,
        "step": S.signed_step(key),
        "mode": d.mode,
        "unit": d.unit,
    }
    return binding, ctx, base


def _running_chain(storage_dir: str) -> None:
    rec = settle(storage_dir)
    if rec and rec.get("status") == "running":
        _refuse(
            {
                "error_kind": "ic_sensitivity_project_busy",
                "message": "the investment case's sensitivities are running; wait for them or stop them",
            }
        )


# A chat step's NPV and IRR are the step's own values, not changes from the
# base: the card says so and the evidence row records it (GK B (110)).
STEP_BASIS = "absolute"


def _says(binding: dict) -> str:
    """The card's headline: two plain sentences, the driver and step as the
    Sensitivities panel writes them ("Capex +15\u00a0%", a true minus)."""
    d = S.DRIVER_BY_KEY[binding["driver"]]
    step = binding["step"]
    n = float(f"{abs(step) * 100:.3g}")
    sign = "\u2212" if step < 0 else "+"
    return (
        f"Run one sensitivity step: {d.label} {sign}{n:g}\u00a0{d.unit}, "
        "on a copy of the saved project, with the other drivers at the base. "
        "Its NPV and IRR are absolute values for this step, and the base case "
        "does not change."
    )


def card(args: dict) -> dict:
    """What the card binds, read before it is shown: a refusal means no card."""
    binding, ctx, _base = _binding(step_key(args))
    _running_chain(str(ctx.storage_dir))
    return {**binding, "basis": STEP_BASIS, "says": _says(binding), "used": False}


_VIEW = ("says", "key", "driver", "side", "step", "mode", "unit", "basis")


def card_view(bound: dict) -> dict:
    """What the confirmation card shows: the server's step and its words, never
    the binding's project, fingerprint or hashes."""
    return {k: bound[k] for k in _VIEW}


def require_current(args: dict, bound: dict | None) -> None:
    """At approve: the card's binding still holds (the saved project, its
    assumptions and the step), else `sensitivity_step_card_stale`."""
    if not bound:
        _refuse(
            {
                "error_kind": "sensitivity_step_card_required",
                "message": "a sensitivity step queues only from its confirmation card",
            }
        )
    now, _ctx, _base = _binding(step_key(args))
    if any(now[k] != bound.get(k) for k in _BOUND):
        _refuse(
            {
                "error_kind": "sensitivity_step_card_stale",
                "message": "the project or its investment case changed after the card was shown; ask again",
            }
        )


@contextmanager
def card_scope(bound: dict | None):
    """The approved card, for `queue_step` in the same call."""
    token = _CARD.set(bound)
    try:
        yield
    finally:
        _CARD.reset(token)


def _start_step_run(ctx, binding: dict, base: dict) -> dict:
    """The attempt row: a running marker under the project the request is
    bound to. Returns the publish token the job carries."""
    from services import run_evidence as RE

    root, project_id, actor = RE._authority()
    run_id = f"ics-{uuid.uuid4().hex[:24]}"
    started = RE._now()
    RE.start_run(
        root,
        project_id,
        run_id=run_id,
        kind=RE.IC_SENSITIVITY_STEP_KIND,
        started_at=started,
        mode=binding["key"],
        fingerprint=binding["fingerprint"],
        job_id=run_id,
        actor_id=actor,
    )
    return {
        "root": str(root),
        "project_id": project_id,
        "actor_id": actor,
        "run_id": run_id,
        "started_at": started,
        "key": binding["key"],
        "fingerprint": binding["fingerprint"],
        "base_assumptions_hash": base["assumptions_hash"],
        "currency": base.get("currency"),
    }


def _publish_step(
    token: dict,
    status: str,
    *,
    error: dict | None = None,
    metrics: dict | None = None,
    sections: dict | None = None,
    warnings: list[str] | None = None,
):
    """The outcome row. Best effort, as every publisher: a failure is logged."""
    from services import run_evidence as RE

    try:
        return RE.publish_run(
            Path(token["root"]),
            token["project_id"],
            run_id=token["run_id"],
            kind=RE.IC_SENSITIVITY_STEP_KIND,
            status=status,
            started_at=token.get("started_at"),
            mode=token.get("key"),
            fingerprint=token.get("fingerprint"),
            job_id=token["run_id"],
            actor_id=token.get("actor_id"),
            error=error,
            metrics=metrics,
            sections=sections,
            warnings=warnings,
        )
    except Exception:  # noqa: BLE001 - the outcome stays unpublished, never invented
        logger.exception(
            "ic_sensitivity: step %s evidence not published", token.get("run_id")
        )
        return None


_PROJECT_LOCKS: dict[str, threading.Lock] = {}
_PROJECT_LOCKS_GUARD = threading.Lock()


def _project_lock(project) -> threading.Lock:
    with _PROJECT_LOCKS_GUARD:
        return _PROJECT_LOCKS.setdefault(str(project), threading.Lock())


def queue_step(args: dict, *, user_id=None) -> dict:
    """Queue the approved card's one step. Every guard and the card's binding
    are read again under the record lock; the card is then spent."""
    bound = _CARD.get()
    if not bound:
        _refuse(
            {
                "error_kind": "sensitivity_step_card_required",
                "message": "a sensitivity step queues only from its confirmation card",
            }
        )
    key = step_key(args)
    # The guards load the saved project and wait for the network lock: under
    # the project's own lock, so the record lock every project shares is held
    # only for the record, the card and the queue (as the panel's `start`).
    with _project_lock(bound.get("project")):
        if bound.get("used"):
            _refuse(
                {
                    "error_kind": "sensitivity_step_card_used",
                    "message": "this card already queued its step; ask again for another",
                }
            )
        binding, ctx, base = _binding(key)
        if any(binding[k] != bound.get(k) for k in _BOUND):
            _refuse(
                {
                    "error_kind": "sensitivity_step_card_stale",
                    "message": "the project or its investment case changed after the card was shown; ask again",
                }
            )
        sd = str(ctx.storage_dir)
        with S._LOCK:
            return _queue_bound(bound, binding, ctx, base, sd, key, user_id)


def _queue_bound(bound, binding, ctx, base, sd, key, user_id) -> dict:
    """Under the record lock: no panel run, the card spent, one job queued."""
    _running_chain(sd)
    bound["used"] = True
    token = _start_step_run(ctx, binding, base)
    spec = {"chat_step": token, "step": key, "base": base}
    from services import solve_queue as sq

    try:
        job, created = sq.solve_queue.enqueue_unique(
            ctx.loaded_project,
            project_key=ctx.registry_key,
            storage_dir=sd,
            solver_config_json=json.dumps(spec),
            enqueued_by_user_id=user_id,
            kind=KIND,
        )
    except BaseException:
        _publish_step(
            token,
            "failed",
            error={
                "error_kind": "sensitivity_step_not_queued",
                "message": "the step could not be queued; nothing ran",
            },
        )
        raise
    if not created:
        _publish_step(
            token,
            "failed",
            error={
                "error_kind": "sensitivity_step_not_queued",
                "message": "the project already had a job; nothing ran",
            },
        )
        _refuse(
            {
                "error_kind": "ic_sensitivity_project_busy",
                "message": f"the project already has a {job.kind} job {job.status}; wait for it or stop it",
            }
        )
    return {
        "status": "queued",
        "job_id": str(job.id),
        "run_id": token["run_id"],
        "driver": binding["driver"],
        "side": binding["side"],
        "step": binding["step"],
        "mode": binding["mode"],
        "unit": binding["unit"],
        "base": {
            "npv": base.get("npv"),
            "irr": base.get("irr"),
            "currency": base.get("currency"),
        },
        "note": "One step, re-solved on a copy of the saved project; follow it with "
        "wait_for_job. Its NPV is this step's, not the base case's.",
    }


def run_step(job, spec: dict, stop_event: threading.Event, *, solve=None) -> str:
    """The queue's body for a chat step: the step's values, then its outcome
    row. Only a finished step's row carries values; an aborted, stale or failed
    one publishes its outcome with none."""
    token, key, base = spec["chat_step"], spec.get("step"), spec.get("base") or {}
    try:
        vals = evaluate(
            job.storage_dir,
            job.project_id,
            base,
            key,
            stop_event,
            solve=solve,
            digest=True,
        )
    except StepStale as exc:
        _publish_step(
            token,
            "failed",
            error={"error_kind": "sensitivity_step_stale", "message": exc.reason},
        )
        return "failed"
    except StepAborted:
        _publish_step(token, "interrupted", error=_STEP_GONE)
        return "aborted"
    except (S.StepRefused, FinanceRefused) as exc:
        _publish_step(
            token,
            "failed",
            error={
                "error_kind": "sensitivity_step_failed",
                "message": f"the step could not be priced ({exc.code})",
            },
        )
        return "failed"
    except Exception:  # noqa: BLE001 - recorded, never re-raised
        logger.exception("ic_sensitivity: chat step %s failed", key)
        _publish_step(
            token,
            "failed",
            error={
                "error_kind": "sensitivity_step_failed",
                "message": "the step stopped on an internal error",
            },
        )
        return "failed"
    if stop_event.is_set():
        _publish_step(token, "interrupted", error=_STEP_GONE)
        return "aborted"
    if vals.get("npv") is None:
        _publish_step(
            token,
            "failed",
            error={
                "error_kind": "sensitivity_step_failed",
                "message": "the step gave no finite NPV",
            },
        )
        return "failed"
    d, side = S.split_key(key)
    metrics = {"npv": {"value": vals["npv"], "unit": token.get("currency") or ""}}
    if vals.get("irr") is not None:
        metrics["irr"] = {"value": vals["irr"], "unit": "fraction"}
    step = {
        "driver": d.key,
        "side": side,
        "key": key,
        "step": S.signed_step(key),
        "mode": d.mode,
        "unit": d.unit,
        "basis": STEP_BASIS,
        "base_case": False,
        "base_assumptions_hash": token["base_assumptions_hash"],
        "step_assumptions_hash": vals.get("assumptions_hash"),
        "input_fingerprint": token["fingerprint"],
        "flags": [str(f) for f in vals.get("flags") or []][:20],
    }
    if (
        _publish_step(
            token,
            "completed",
            metrics=metrics,
            sections={"step": step},
            warnings=[f"IRR: {vals['irr_note']}"] if vals.get("irr_note") else None,
        )
        is None
    ):
        # The values could not be kept: the attempt still gets its outcome row.
        _publish_step(
            token,
            "failed",
            error={
                "error_kind": "sensitivity_step_failed",
                "message": "the step's values could not be recorded",
            },
        )
        return "failed"
    return "completed"
