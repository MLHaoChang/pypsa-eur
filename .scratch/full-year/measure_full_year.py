"""
Measurement harness for task 85 PR 1 (never collected by the suite: copy it into backend/tests under a
``test_*_tmp.py`` name to run it; see run.md). One case per process, so the peak memory is the case's own.

Env: FY_TID template id; FY_MODE today | year_tiled | year_season | year (concentrator's own year build);
FY_OUT folder for <tid>__<mode>.json; FY_STEPS comma list of plan,design (default both);
FY_UC auto | binary | plain | linearised (the project's unit-commitment setting; default: as the template has it);
FY_MIP_LIMIT seconds and FY_MIP_GAP (relative) for a binary solve; FY_CHECK_WEEKS=all checks starts and stops in all 52 weeks of a year
plan, not four; FY_CFG key=value,key=value merged into the project's solver settings (task 94: the ways to plan the years);
FY_BUDGET_H hours for the search and the run in place of the app's 8 and 10;
FY_TAG a suffix for the result file.
"""

from __future__ import annotations

import dataclasses
import json
import os
import pathlib
import queue
import resource
import sys
import threading
import time
import types

import numpy as np
import pandas as pd
import pytest

TID = os.environ.get("FY_TID", "")
MODE = os.environ.get("FY_MODE", "today")
OUT = pathlib.Path(os.environ.get("FY_OUT", "/tmp/fy-out"))
STEPS = os.environ.get("FY_STEPS", "plan,design").split(",")
UC = os.environ.get("FY_UC", "")
TAG = os.environ.get("FY_TAG", "")
MIP_LIMIT = os.environ.get("FY_MIP_LIMIT", "")
MIP_GAP = os.environ.get("FY_MIP_GAP", "")
CFG = os.environ.get("FY_CFG", "")
BUDGET_H = os.environ.get("FY_BUDGET_H", "")
CHECK_WEEKS = os.environ.get("FY_CHECK_WEEKS", "")
YEAR_H = 8760


def _rss_gb() -> float:
    """Peak resident memory so far, this process and its finished children (Linux: kB)."""
    own = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    kids = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return round(max(own, kids) / 1e6, 2)


def _now_gb() -> float:
    """Resident memory now, this process and its live children (the check's workers)."""
    total = 0
    me = os.getpid()
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            stat = (
                pathlib.Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            )
            if int(pid) == me or int(stat[1]) == me:
                total += int(stat[21]) * os.sysconf("SC_PAGE_SIZE")
        except (OSError, IndexError, ValueError):
            continue
    return total / 1e9


def _watch(path: pathlib.Path, peak: dict):
    """Writes the peak memory to ``path`` every 20 s, so a run the kernel kills still leaves its figure."""

    def loop():
        while True:
            peak["gb"] = max(peak.get("gb", 0.0), _now_gb())
            path.write_text(
                f"{peak['gb']:.2f} GB peak at {time.strftime('%H:%M:%S')}\n"
            )
            time.sleep(20)

    threading.Thread(target=loop, daemon=True).start()


def _settings(text: str) -> dict:
    """``a=1,b=true,c=name`` as settings (no quotes, so that a queue line passes it whole)."""
    pairs = (kv.split("=", 1) for kv in text.split(",") if kv)
    return {
        k: json.loads(v) if v[:1].isdigit() or v in ("true", "false") else v
        for k, v in pairs
    }


class _Log(queue.SimpleQueue):
    def __init__(self):
        super().__init__()
        self.phases: list[tuple[float, str]] = []

    def put(self, item, *a, **kw):
        if isinstance(item, str) and item.startswith("[PHASE]"):
            self.phases.append((round(time.monotonic(), 1), item[8:][:200]))


def _season(day: np.ndarray, summer: float, winter: float) -> np.ndarray:
    """A cosine between the week's own value in summer (day 182) and ``winter`` (day 0)."""
    c = 0.5 * (1 + np.cos(2 * np.pi * (day - 182) / 365.0))
    return winter + (summer - winter) * c


def to_year(n, season: bool):
    """
    The network with each period's hours repeated to 8,760 one-hour steps of weight 1.

    ``season``: a stand-in for seasons (NOT data): solar availability falls to 35 % of the week's in mid-winter,
    wind rises to 125 %. It exists only so that the year's solve isn't 52 identical weeks.
    """
    import pypsa  # noqa: F401

    multi = isinstance(n.snapshots, pd.MultiIndex)
    periods = list(n.investment_periods) if multi else [None]
    pos, index = [], []
    for p in periods:
        here = (
            np.flatnonzero(n.snapshots.get_level_values(0) == p)
            if multi
            else np.arange(len(n.snapshots))
        )
        pos.append(here[np.arange(YEAR_H) % len(here)])
        year = int(p) if p is not None else int(pd.Timestamp(n.snapshots[0]).year)
        hours = pd.date_range(f"{year}-01-01", periods=YEAR_H, freq="h")
        index += [(p, h) for h in hours] if multi else list(hours)
    pos = np.concatenate(pos)
    new = (
        pd.MultiIndex.from_tuples(index, names=n.snapshots.names)
        if multi
        else pd.DatetimeIndex(index, name=n.snapshots.name)
    )
    m = n.copy()
    ipw = n.investment_period_weightings.copy() if multi else None
    m.set_snapshots(new)
    if multi:
        m.investment_period_weightings = ipw
    m.snapshot_weightings = pd.DataFrame(
        1.0, index=new, columns=n.snapshot_weightings.columns
    )
    day = np.tile(np.arange(YEAR_H) // 24, len(periods))
    for c in n.components:
        for attr, df in c.dynamic.items():
            if df.empty or len(df.columns) == 0:
                continue
            vals = df.to_numpy()[pos]
            if season and attr == "p_max_pu" and c.name == "Generator":
                car = c.static.carrier.reindex(df.columns).fillna("").str.lower()
                for j, name in enumerate(car):
                    if "solar" in name or "pv" in name:
                        vals[:, j] = vals[:, j] * _season(day, 1.0, 0.35)
                    elif "wind" in name:
                        vals[:, j] = np.clip(vals[:, j] * _season(day, 1.0, 1.25), 0, 1)
            m.components[c.name].dynamic[attr] = pd.DataFrame(
                vals, index=new, columns=df.columns
            )
    m.meta = dict(n.meta)
    return m


def _sizes(n) -> dict:
    out = {}
    for comp, col in (
        ("Generator", "p_nom"),
        ("Link", "p_nom"),
        ("StorageUnit", "p_nom"),
        ("Store", "e_nom"),
        ("Line", "s_nom"),
    ):
        df = n.components[comp].static
        if df.empty or f"{col}_extendable" not in df:
            continue
        ext = df[df[f"{col}_extendable"].astype(bool)]
        for name, v in ext[f"{col}_opt"].items():
            if abs(v) > 1e-6:
                out[f"{comp}:{name}"] = round(float(v), 3)
    return out


def _total_cost(n, cfg) -> float | None:
    """
    The app's own cost over the whole horizon (``services.cost_totals``): capital and running cost of every
    year. Unlike the solver's objective it is comparable between the ways to plan the years.
    """
    from services import cost_totals

    try:
        return cost_totals.horizon_system_cost(n, cfg)
    except Exception as exc:  # noqa: BLE001 - a figure the table lacks, never a lost run
        return f"{type(exc).__name__}: {exc}"[:200]


def _plain(x):
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        return {f.name: _plain(getattr(x, f.name)) for f in dataclasses.fields(x)}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items()}
    if isinstance(x, (np.floating, np.integer)):
        return x.item()
    return x if isinstance(x, (str, int, float, bool, type(None))) else str(x)


@pytest.mark.skipif(not TID, reason="set FY_TID")
def test_measure(client, tmp_projects_dir, bound_ctx):
    import pypsa
    from services import ic_sensitivity, network_lengths
    from services.integrated_design import engine, input_values, inputs, job, run, store
    from services.solver import process_uc
    from services.solver_service import run_simulation

    OUT.mkdir(parents=True, exist_ok=True)
    name = f"fy_{TID}"
    rec: dict = {
        "tid": TID,
        "mode": MODE,
        "uc": UC or "template",
        "cfg": CFG,
        "mip_limit": MIP_LIMIT,
        "mip_gap": MIP_GAP or "template",
        "check_weeks": CHECK_WEEKS or "default",
        "cores": os.cpu_count(),
        "steps": STEPS,
    }
    dest = OUT / f"{TID}__{MODE}{('__' + TAG) if TAG else ''}.json"

    peak: dict = {}
    _watch(dest.with_suffix(".mem"), peak)

    def save():
        rec["peak_gb_sampled"] = round(peak.get("gb", 0.0), 2)
        dest.write_text(json.dumps(rec, indent=1, default=str))

    t0 = time.monotonic()
    r = client.post(
        f"/api/projects/from_template/{TID}",
        params={"name": name},
        json={} if TID == "eh_site" else None,
    )
    assert r.status_code == 200, r.text
    with bound_ctx(client):
        d = pathlib.Path(network_lengths.active_project_dir())
    rec["build_s"] = round(time.monotonic() - t0, 1)

    if MODE != "today":
        t0 = time.monotonic()
        n = pypsa.Network(str(d / "network.nc"))
        if MODE == "year":
            assert TID == "eh_concentrator_staged"
            sys.path.insert(
                0,
                str(
                    pathlib.Path(run.__file__).resolve().parents[2]
                    / "project_templates"
                ),
            )
            import eh_concentrator as C
            import eh_templates as T

            m = C.build_eh_concentrator_staged(
                types.SimpleNamespace(**vars(T)), time_base="year"
            )
            m.name = n.name
        else:
            m = to_year(n, MODE == "year_season")
        m.export_to_netcdf(str(d / "network.nc"))
        rec["to_year_s"] = round(time.monotonic() - t0, 1)

    if UC or MIP_LIMIT or MIP_GAP or CFG:
        p = d / "solver_config.json"
        cfg = json.loads(p.read_text()) if p.is_file() else {}
        if UC:
            cfg["process_uc"] = UC
        if MIP_LIMIT:
            cfg["mip_time_limit_s"] = int(MIP_LIMIT)
        if MIP_GAP:
            cfg["mip_gap"] = float(MIP_GAP)
        cfg.update(_settings(CFG))  # task 94: solve_strategy, lf_aggregate_future, ...
        p.write_text(json.dumps(cfg))
    if CHECK_WEEKS == "all":
        # The way in between: the plan's sizes from the year, starts and stops checked in every week of it.
        process_uc.YEAR_WINDOW_DAYS = tuple(range(0, 364, 7))

    ctx = ic_sensitivity._load_saved(str(d), name)
    n, cfg = ctx.network, ctx.solver_state["solver_config"]
    multi = isinstance(n.snapshots, pd.MultiIndex)
    rec.update(
        hours=len(n.snapshots),
        periods=len(n.investment_periods) if multi else 1,
        weight=float(n.snapshot_weightings.objective.iloc[0]),
        committable=list(process_uc.process_committable(n)),
        uc_mode=process_uc.planning_uc_mode(n, cfg),
        uc_setting=getattr(cfg, "process_uc", None),
        solver=cfg.solver_name,
        solver_options=str(getattr(cfg, "solver_options", None))[:200],
    )
    save()

    if "plan" in STEPS:
        log, state = _Log(), {}
        t0 = time.monotonic()
        from services.pypsa_service import PyPSAService

        token = PyPSAService.bind_request_context(ctx)
        try:
            status, cond = run_simulation(
                cfg,
                n,
                threading.Lock(),
                threading.Event(),
                log,
                state_update=lambda **k: state.update(k),
            )
        finally:
            PyPSAService.reset_request_context(token)
        took = time.monotonic() - t0
        check = state.get("last_process_uc_check") or {}
        rec["plan"] = {
            "status": status,
            "condition": cond,
            "total_s": round(took, 1),
            "check_s": check.get("seconds") or check.get("elapsed_s"),
            "phases": [(round(t - t0, 1), msg) for t, msg in log.phases][-40:],
            "rss_gb": _rss_gb(),
        }
        if status in ("ok", "optimal"):
            rec["plan"].update(
                objective=float(n.objective),
                cost=_total_cost(n, cfg),
                sizes=_sizes(n),
                lost_load_mwh=(state.get("last_lost_load") or {}).get(
                    "lost_load_total_mwh"
                ),
                lost_load_eur=(state.get("last_lost_load") or {}).get(
                    "lost_load_cost_eur"
                ),
                check={k: v for k, v in check.items() if k != "periods"},
                check_periods=_plain(check.get("periods"))[:40]
                if check.get("periods")
                else None,
            )
        save()

    if "design" in STEPS:
        if BUDGET_H:
            # The search without its own limits, to see what the uncut run takes.
            engine.BUDGET_S = job.LONGEST_S = float(BUDGET_H) * 3600
            rec["budget_h"] = float(BUDGET_H)
        if "plan" in STEPS and rec["plan"]["status"] in ("ok", "optimal"):
            n.export_to_netcdf(
                str(d / "network.nc")
            )  # the solved plan, as a save after the solve leaves it
        told = []
        prog = dest.with_suffix(".progress")
        prog.write_text("")
        t0 = time.monotonic()
        ended = job.execute(
            lambda: run._open_saved(d, name),
            d,
            lambda taken, files: run.goal_of(taken.network, taken.solver_config, files),
            engine.design,
            threading.Event(),
            may_write=lambda: True,
            told=lambda at: (
                told.append((round(time.monotonic() - t0, 1), str(at)[:160])),
                prog.open("a").write(f"{time.monotonic() - t0:8.1f} {str(at)[:200]}\n"),
            ),
        )
        took = time.monotonic() - t0
        rec["design"] = {
            "ended": ended,
            "total_s": round(took, 1),
            "rss_gb": _rss_gb(),
            "told": told[-30:],
            "attempts": _plain(job.attempts(d)),
        }
        save()
        if ended == job.COMPLETED:
            ctx2 = run._open_saved(d, name)
            now = inputs.now(d, ctx2)
            got = store.read(
                d, dataclasses.replace(now, inputs=input_values.of(ctx2.network, d))
            )
            res = got.result
            rec["design"].update(
                state=got.state,
                steps=_plain(res.steps),
                verdict=_plain(res.verdict),
                upgrade=_plain(res.upgrade),
                compliance=_plain(res.compliance),
                baseline=_plain(res.baseline),
                time=_plain(res.time),
                goal=_plain(res.goal),
                left_out=_plain(res.left_out),
            )
        save()
    rec["rss_gb"] = _rss_gb()
    save()
