"""
Unit commitment for process units on the solve path (grid-to-process ticket 03, design §2.3).

A process unit is a Link with ``eh_process=True``. When one is committable:

* **Planning** commits the units on or off (binary) under ``process_uc`` ``auto`` or ``binary``
  (E1-30, part 2; `services/solver/real_starts.py` solves it, prices it and holds the fallback).
  ``linearised``, the fallback, and ``auto`` on a full year, in windows (rolling), year by year
  (myopic) or with line contingencies run PyPSA's linearised UC (``linearized_unit_commitment=True``:
  u ∈ [0, 1], p ≥ p_min_pu·p_nom·u, min up/down on u). The keyword is network-wide in PyPSA, so only
  an explicit ``linearised`` relaxes a user's other committable units, and the phase line says so. This module writes nothing to the network: the units
  are committable in the data. The island path (``solver/island.py:linearised_uc``) stays the
  only writer and restorer of ``committable``; ``merge_uc_kwargs`` passes the keyword once.
* **The binary operational check** (``binary_check``) runs after every linearised plan whose result
  somebody can read; only a study's trial solves, whose results are thrown away, leave it out
  (``run_simulation(uc_check=False)``). The
  relaxation lets a unit sit "half on" below its minimum load, so it understates restarts and
  the shortfall. Per period it solves the first ``CHECK_WINDOW`` snapshots on a copy with every
  capacity fixed at the plan, once linearised and once binary, and flags the period above
  ``FLAG_PCT`` cost or any extra shortfall. It never fails the run or touches the plan.
* **The chronological year** (``stage_network(time_base="year")``, grid-to-process 09/10): linearised
  UC over 8,760 hours per period does not finish within the solve budget, so ``auto`` plans it as a
  plain LP (``plain``): ``relax_for_plan`` takes the process units' commitment and minimum load off
  for the plan solve and puts them back after it. The binary check then solves one week per
  season of each period (``YEAR_WINDOW_DAYS``), each starting from the plan's store levels and
  unit states at its first hour, so a week mid-year is not refilled from nothing.
* **The chronological window** (``stage_network(time_base="window")``, template-e2e 09 (b)): consecutive
  hours weighted to the year, marked ``n.meta["time_base"] = "window"``. ``auto`` plans it with real
  starts too; its fallback is ``plain`` as the year, and the check then solves two
  weeks spread inside each period's window (``_check_starts``), each from the plan's state. Keyed on the
  marker only: a weighted representative week stays ``linearised``.

**Upstream PyPSA gap (for an upstream report).** PyPSA 1.1.2 enters ``start_up_cost`` and
``shut_down_cost`` in the objective as ``var × cost`` with no snapshot or investment-period
weighting (``pypsa/optimization/optimize.py:301-316``), while marginal and stand-by costs are
weighted (``:211-216``, ``:257-275``). On a representative week standing for 52 weeks × years the
start-up cost is undercounted by the weight. The app does not pre-scale (weights may differ per
snapshot and the user would see a number that is not the real cost). Instead the solve adds the
missing Σ (w − 1) × cost × var term (``add_start_cost_weighting``, chained in every solve path by
``solver_service.build_lp_chain``; DC study chain 02), and the results price a start with the same
weight (``priced_start_cost``). Only a cost the term does not cover is still refused by the
template rules and warned about on a user network (``unweighted_start_cost_units``): a process
unit's (it prices a restart as lost production) and any on a network with scenarios.
"""
from __future__ import annotations

import contextlib
import dataclasses
import math
import multiprocessing
import os
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, wait
from contextvars import ContextVar

import numpy as np
import pandas as pd

from models.process_unit import product_role_generators
from services.solver import built_rings, committable_ramp, inactive_parts, open_branches, run_deadline, window_state
from services.solver.candidate_start import not_running

inactive_parts.install()
open_branches.install()

#: The ``process_uc`` value of a solve that must use the method without real starts, whatever ``auto`` would do:
#: the switch in Solver settings, and the comparison site of a relaxed plan.
RELAXED = "relaxed"
#: The app's own as well: real starts, and no plan at all where none is found. For a solve that is compared with a
#: plan with real starts.
REAL_ONLY = "real_only"
#: `REAL_ONLY` for one of several options ranked against each other: a coarser gap and a shorter limit, since a study
#: solves many. A difference within the gaps then decides nothing (`real_starts.too_close`).
RANKED = "ranked"
#: The values under which the app, not the user, asks for real starts.
_APPS_CHOICE = ("auto", REAL_ONLY, RANKED)
_PLAN_AS: ContextVar[str | None] = ContextVar("process_uc_plan_as", default=None)
_STUDY: ContextVar[_Study | None] = ContextVar("process_uc_study", default=None)
#: Snapshots per period the binary check solves: one representative week at 1 h.
CHECK_WINDOW = 168
#: On the chronological year: the day of the period each checked week starts (mid-January, -April, -July and
#: -October, one week per season).
YEAR_WINDOW_DAYS = (14, 105, 196, 287)
#: What the phase line, the check's message and its ledger say on the year base.
PLAIN_NOTE = f"plan solved as LP; unit commitment checked in {len(YEAR_WINDOW_DAYS)} sampled weeks per period"
#: The ``stage_network`` marker of the chronological window base.
WINDOW_TIME_BASE = "window"
YEAR_HOURS = 8760
#: Binary minus linearised operating cost, relative to linearised, above which a period is flagged.
FLAG_PCT = 0.02
#: Extra shortfall treated as "any": above numerical noise, relative to the product delivered in
#: the window (weighted), with an absolute floor in product units.
SHORTFALL_TOL_REL = 1e-6
SHORTFALL_TOL_ABS = 1e-6
FLAG_MESSAGE = "linearised UC understates restarts"
#: The reason on a trial solve's payload (``run_simulation(uc_check=False)``).
NOT_RUN = "not run, because this trial solve's own results are not kept"
_LIN = {"linearized_unit_commitment": True}


try:
    from gridspine.drivers.process_chain import truthy
except ImportError:  # a build without gridspine: the partial-build fallback below
    truthy = None


def _fallback_truthy(v) -> bool:
    """The flag rule for a partial build WITHOUT gridspine only (so ``committable`` stays right). The one rule is
    ``gridspine.drivers.process_chain.truthy``; a test pins the two to the same strings (grid-to-process issue 26)."""
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "1.0", "yes")
    return False if v is None or pd.isna(v) else bool(v)


def flag_column(df: pd.DataFrame, col: str) -> pd.Series:
    """A bool column as a clean bool Series (False where absent or NaN, and
    for a string that does not read as true: ``"False"``, ``"0"``, ``""``)."""
    if df.empty or col not in df.columns:
        return pd.Series(False, index=df.index)
    return df[col].map(truthy or _fallback_truthy).astype(bool)


def committable_mask(df: pd.DataFrame) -> pd.Series:
    return flag_column(df, "committable")


def process_mask(links: pd.DataFrame) -> pd.Series:
    """The process units (``eh_process``) among ``links``."""
    return flag_column(links, "eh_process")


def _committed(n, comp: str) -> pd.Series:
    """Which units of ``comp`` the solve commits: committable, and in service at some time in the study."""
    c = n.c[comp]
    return committable_mask(c.static) & ~c.static.index.isin(c.inactive_assets)


def committable_counts(n) -> tuple[int, int]:
    """(committable Generators, committable Links) in service."""
    return int(_committed(n, "Generator").sum()), int(_committed(n, "Link").sum())


def process_committable(n) -> pd.Index:
    """The committable process units in service."""
    return n.links.index[_committed(n, "Link") & process_mask(n.links)]


def other_committable(n) -> tuple[int, int]:
    """(committable Generators, committable non-process Links) in service."""
    links = _committed(n, "Link") & ~process_mask(n.links)
    return int(_committed(n, "Generator").sum()), int(links.sum())


def _setting(cfg) -> str:
    return getattr(cfg, "process_uc", "auto") or "auto"


def is_year_base(n) -> bool:
    """Every period is one chronological year of hours (8,760 snapshots, every objective weighting 1): the
    ``year`` time base of ``eh_site.stage_network``."""
    sns = n.snapshots
    if not len(sns):
        return False
    periods = sns.get_level_values(0) if isinstance(sns, pd.MultiIndex) else np.zeros(len(sns))
    counts = pd.Series(1, index=periods).groupby(level=0).size()
    return bool((counts == YEAR_HOURS).all()
                and np.isclose(n.snapshot_weightings["objective"].to_numpy(float), 1.0).all())


def is_window_base(n) -> bool:
    """The network says it is the chronological window base (``stage_network(time_base="window")`` writes
    ``n.meta["time_base"]``); never inferred from the weightings (GK A (40) W1)."""
    meta = getattr(n, "meta", None)
    return isinstance(meta, dict) and meta.get("time_base") == WINDOW_TIME_BASE


def _check_starts(n, hours: int) -> list[int]:
    """The first hour in a period of each week the binary check solves: one per season on the year, two
    spread inside the window (centred at its quarter and three quarters, away from its edges), else the
    period's start."""
    if is_year_base(n):
        return [d * 24 for d in YEAR_WINDOW_DAYS]
    if is_window_base(n) and hours >= 2 * CHECK_WINDOW:
        return [max(0, hours // 4 - CHECK_WINDOW // 2), min(hours - CHECK_WINDOW, 3 * hours // 4 - CHECK_WINDOW // 2)]
    return [0]


def plain_note(n) -> str:
    """What the phase line, the check's message and its ledger say of a ``plain`` plan on ``n``."""
    period = n.snapshots.get_level_values(0)[0] if isinstance(n.snapshots, pd.MultiIndex) else None
    sns = n.snapshots if period is None else n.snapshots[n.snapshots.get_level_values(0) == period]
    return (f"plan solved as LP; unit commitment checked in {len(_check_starts(n, len(sns)))} sampled weeks "
            "per period")


def relaxed_uc_mode(n) -> str:
    """The method without real starts: "linearised", or "plain" on the year and the window base. A network with
    other committable units stays "binary": they are never relaxed silently."""
    if sum(other_committable(n)):
        return "binary"
    return "plain" if is_year_base(n) or is_window_base(n) else "linearised"


@contextlib.contextmanager
def plan_as(mode: str | None):
    """Inside, every reader of `planning_uc_mode` on this thread gets ``mode``, whatever the settings say: one
    attempt of a plan (`real_starts.solve_plan`) is built with one method throughout, its ramp rows too."""
    token = _PLAN_AS.set(mode)
    try:
        yield
    finally:
        _PLAN_AS.reset(token)


def _one_solve(cfg) -> bool:
    """One solve covers the whole horizon: not rolling, not year by year, no contingencies of lines."""
    from services.solver.assumptions import dispatched_strategy

    sclopf = bool(getattr(cfg, "sclopf", False))
    return not sclopf and dispatched_strategy(cfg, sclopf=False) == "full"


def planning_uc_mode(n, cfg) -> str | None:
    """How the plan commits the process units: "binary" (on or off: real starts and stops), "linearised", "plain"
    (no commitment in the plan), or None without any. ``auto`` plans with real starts wherever one solve covers
    the horizon, except on the full year (`relaxed_uc_mode` there; module docstring)."""
    if not len(process_committable(n)):
        return None
    if (forced := _PLAN_AS.get()) is not None:
        return forced
    mode = _setting(cfg)
    if mode in _APPS_CHOICE and _one_solve(cfg) and not is_year_base(n):
        return "binary"
    return relaxed_uc_mode(n) if mode in (RELAXED, *_APPS_CHOICE) else mode


#: The relative gap of a plan with process units while the project's own gap is untouched, and of the site it is
#: compared with in an investment case (finance ruling: 0.01 %); and of the options of a study that are ranked against
#: each other, and of a plan on the long window, where an hour more finds nothing better (0.1 %).
REAL_STARTS_GAP = 1e-4
RANKED_GAP = 1e-3
#: The setting's default, which a project stores whether or not somebody chose it.
DEFAULT_GAP = 0.01


def plan_gap(n, cfg) -> float:
    """The relative MIP gap a plan of ``n`` is solved to: the project's, except that an untouched one (the default)
    becomes `REAL_STARTS_GAP`, or `RANKED_GAP`, for a plan with real starts of process units."""
    gap = getattr(cfg, "mip_gap", DEFAULT_GAP)
    if gap == DEFAULT_GAP and not getattr(cfg, "mip_gap_chosen", False) and planning_uc_mode(n, cfg) == "binary":
        coarse = _setting(cfg) == RANKED or (is_window_base(n) and _setting(cfg) != REAL_ONLY)
        return RANKED_GAP if coarse else REAL_STARTS_GAP
    return gap


#: Seconds one on/off solve of a plan with process units may take while the project sets no limit of its own.
#: A plan stopped there keeps its best result and shows the gap it reached.
REAL_STARTS_LIMIT_S = 3600.0
RANKED_LIMIT_S = 1800.0


def plan_time_limit(n, cfg) -> float:
    """Seconds the MIP of a plan may take, 0 for no limit: the project's own, else `REAL_STARTS_LIMIT_S` where the
    app chose real starts. Beside other units that start and stop such a plan cannot fall back, and is limited too:
    its gap is the app's as well."""
    limit = float(getattr(cfg, "mip_time_limit_s", 0) or 0)
    if limit > 0 or _setting(cfg) not in _APPS_CHOICE or planning_uc_mode(n, cfg) != "binary":
        return limit
    return RANKED_LIMIT_S if _setting(cfg) == RANKED else REAL_STARTS_LIMIT_S


#: The least seconds an on/off solve gets when the time of its run is used up: 0 would mean no limit.
_LEAST_S = 60.0


@dataclasses.dataclass
class _Study:
    solves_left: int
    started: bool = False


@contextlib.contextmanager
def one_study(solves: int):
    """Inside, the solves of one study share the time limit of a run (`run_deadline`, owner decision RUNTIME-24H-1).
    ``solves`` is the most of them that can come."""
    with run_deadline.one_run():
        token = _STUDY.set(_Study(solves))
        try:
            yield
        finally:
            _STUDY.reset(token)


def next_time_limit(n, cfg) -> float:
    """`plan_time_limit` of the solve that starts now, where the app chose it at most what the run has left. In a study
    the main plan, its first solve, keeps the whole limit: every option is compared with it. Each later one gets at
    most an equal share of the time that is left, so what a quick solve does not use goes to the later ones. Every
    share is halved, because a plan can take two on/off solves (`real_starts.solve_plan`)."""
    limit, study, left = plan_time_limit(n, cfg), _STUDY.get(), run_deadline.left()
    share = left / 2
    if study is not None:
        if study.started:
            share /= max(study.solves_left, 1)
        study.started = True
        study.solves_left -= 1
    if not limit or limit == float(getattr(cfg, "mip_time_limit_s", 0) or 0):
        return limit  # none needed, or the user's own
    return max(_LEAST_S, min(limit, share))


def trial_time_limit(n, cfg, limit: float) -> float:
    """The limit of one more on/off solve of a search that took `next_time_limit` once (lines sized in a ring):
    ``limit``, but where the app chose it at most half of what the run has left now, as a plan can take two on/off
    solves. The whole search is one solve of its study, so this counts as none."""
    if not limit or limit == float(getattr(cfg, "mip_time_limit_s", 0) or 0):
        return limit  # none needed, or the user's own
    return max(_LEAST_S, min(limit, run_deadline.left() / 2))


def options_for_next_trial(n, cfg, options: dict, solver_name: str | None = None) -> dict:
    """``options`` for the solve of a search that starts now: its time limit by `trial_time_limit`."""
    from services.solver.assumptions import _MIP_KEYS_BY_SOLVER

    _gap_key, time_key = _MIP_KEYS_BY_SOLVER.get(str(solver_name or cfg.solver_name).lower(), (None, None))
    limit = options.get(time_key) if time_key else None
    if not limit:
        return options
    return {**options, time_key: trial_time_limit(n, cfg, float(limit))}


def may_fall_back(n, cfg) -> bool:
    """Whether a plan that finds no real starts may solve the relaxed method: for its sizes, and under ``auto``
    also as the plan. Never where that would relax a unit that is no process unit."""
    if _setting(cfg) not in _APPS_CHOICE or planning_uc_mode(n, cfg) != "binary":
        return False
    relaxed = relaxed_uc_mode(n)
    # PyPSA builds no linearised commitment for a unit of several modules: there the plan with real starts stands.
    return relaxed != "binary" and not (relaxed == "linearised" and modular_committable(n))


def planning_uc_kwargs(n, cfg) -> dict:
    """The ``optimize`` keywords the process units add to a planning solve."""
    return dict(_LIN) if planning_uc_mode(n, cfg) == "linearised" else {}


def planning_uc_note(n, cfg) -> str | None:
    """The phase line for the process units' commitment, or None without any."""
    mode = planning_uc_mode(n, cfg)
    if mode is None:
        return None
    k = len(process_committable(n))
    gens, links = other_committable(n)
    if mode == "plain":
        return (f"Process units: {plain_note(n)} ({k} process link(s); minimum load and min up / down are "
                "not in the plan)")
    if mode == "binary":
        return f"Process units: planned with real starts and stops on {k} process link(s)"
    line = f"Process units: linearised UC on {k} process link(s)"
    if gens or links:
        line += (f"; WARN: also relaxes {gens} committable generator(s) and {links} other "
                 "committable link(s) (process_uc: linearised is network-wide)")
    return line


def relax_for_plan(n, cfg):
    """Under ``plain``: the committable process units solve as plain Links (``committable`` False,
    ``p_min_pu`` 0). Returns the undo, which puts them back (idempotent); a no-op otherwise."""
    if planning_uc_mode(n, cfg) != "plain":
        return lambda: None
    return _relax(n, process_committable(n))


def _relax(n, units):
    """``units`` as plain Links (``committable`` False, ``p_min_pu`` 0); returns the idempotent undo."""
    saved = n.links.loc[units, ["committable", "p_min_pu"]].copy()
    series = n.links_t.p_min_pu[[u for u in units if u in n.links_t.p_min_pu.columns]].copy()
    n.links.loc[units, "committable"] = False
    n.links.loc[units, "p_min_pu"] = 0.0
    if len(series.columns):
        n.links_t.p_min_pu = n.links_t.p_min_pu.drop(columns=series.columns)
    done = False

    def undo() -> None:
        nonlocal done
        if done:
            return
        n.links.loc[saved.index, ["committable", "p_min_pu"]] = saved
        n.links["committable"] = n.links["committable"].astype(bool)
        for u in series.columns:
            n.links_t.p_min_pu[u] = series[u]
        done = True

    return undo


def merge_uc_kwargs(island_kw: dict, process_kw: dict) -> dict:
    """One set of UC keywords from the island path and the process units. Both only ever set
    ``linearized_unit_commitment=True``, so the union passes it once."""
    return {**(island_kw or {}), **(process_kw or {})}


class LinearisedModularRefusal(ValueError):
    """A solve refused before its LP is built: linearised unit commitment on a modular committable unit."""


def modular_committable(n) -> list[str]:
    """``"<Component>:<name>"`` for each committable unit in service with a module size (``p_nom_mod`` > 0)."""
    out = []
    for comp, df in (("Generator", n.generators), ("Link", n.links)):
        if df.empty or "committable" not in df.columns or "p_nom_mod" not in df.columns:
            continue
        mask = _committed(n, comp) & (pd.to_numeric(df["p_nom_mod"], errors="coerce").fillna(0.0) > 0)
        out += [f"{comp}:{name}" for name in df.index[mask]]
    return out


def refuse_linearised_modular(n, uc_kwargs: dict | None, error: type[ValueError] = LinearisedModularRefusal) -> None:
    """Refuse, naming the units and the setting, what PyPSA 1.1.2 would reject with its own error:
    ``linearized_unit_commitment=True`` with a modular committable unit (DC study chain 02's CCGT, GK A on
    #2310). A guard of ours, so the message says which unit and which setting. ``error`` is the class
    raised: the island path (``solver/island.py:linearised_uc``) raises its own refusal subclass."""
    if not (uc_kwargs or {}).get("linearized_unit_commitment"):
        return
    units = modular_committable(n)
    if units:
        raise error(
            f"Linearised unit commitment (linearized_unit_commitment=True, set by the island's or the process "
            f"units' planning UC) cannot run with the modular committable unit(s) {', '.join(units)}: turn "
            f"{_candidates_on(units)} off, or solve without linearised UC")


# The data-centre templates' modular candidates, by generator-name prefix (staged: ``<prefix>_<year>``).
_CANDIDATES = (("Generator:ccgt_new", "the CCGT candidate"),
               ("Generator:scgt_new", "the simple-cycle gas turbine (SCGT) candidate"))


def _candidates_on(units: list[str]) -> str:
    """The template candidates among ``units`` by name ("the CCGT candidate and the SCGT candidate"),
    or "those units" when none is a template candidate."""
    named = [label for prefix, label in _CANDIDATES if any(u.startswith(prefix) for u in units)]
    return " and ".join(named) or "those units"


def island_relaxes_binary_note(n, cfg, island_kw: dict) -> str | None:
    """The WARN line when the island's linearised UC relaxes process units the plan meant to
    keep binary (the keyword is network-wide), or None."""
    if planning_uc_mode(n, cfg) == "binary" and (island_kw or {}).get("linearized_unit_commitment"):
        return (f"WARN: the island's linearised_uc relaxes the {len(process_committable(n))} "
                "process link(s) too (linearized_unit_commitment is network-wide); the binary "
                "operational check runs")
    return None


def sclopf_model_kwargs(n, uc_kwargs: dict) -> dict:
    """The UC keyword for ``optimize_security_constrained`` (PyPSA 1.1.2 ``abstract.py``): it
    builds its model with ``model_kwargs``, except on a network with no passive branch, where it
    calls ``optimize`` directly and the keyword must go as itself. ``{}`` without it."""
    if not uc_kwargs:
        return {}
    if not len(n.passive_branches().index):
        return dict(uc_kwargs)
    from pypsa import options

    return {"model_kwargs": {**options.params.optimize.model_kwargs.copy(), **uc_kwargs}}


def _objective_weights(n) -> tuple[pd.Series, pd.Series]:
    sw = n.snapshot_weightings["objective"]
    pw = (n.investment_period_weightings["objective"]
          if len(getattr(n, "investment_periods", [])) else pd.Series(dtype=float))
    return sw, pw


def is_weighted(n) -> bool:
    """Any snapshot objective weight or investment-period objective weight ≠ 1 (design §2.3)."""
    sw, pw = _objective_weights(n)
    return bool((~np.isclose(sw.to_numpy(float), 1.0)).any()
                or (len(pw) and (~np.isclose(pw.to_numpy(float), 1.0)).any()))


def weighted_start_cost_units(n) -> list[tuple[str, str, str, float]]:
    """(component, name, attr, value) for every committable unit with a start-up or shut-down cost
    above 0 on a weighted network: PyPSA leaves those costs unweighted (module docstring)."""
    if not is_weighted(n):
        return []
    out = []
    for comp, df in (("Generator", n.generators), ("Link", n.links)):
        cmt = _committed(n, comp)
        for attr in ("start_up_cost", "shut_down_cost"):
            if attr not in df.columns:
                continue
            vals = pd.to_numeric(df[attr], errors="coerce").fillna(0.0)
            for name in df.index[cmt & (vals > 0)]:
                out.append((comp, str(name), attr, float(vals[name])))
    return out


# ── the start-cost weighting term (DC study chain 02, GK A plan C1-C3) ─────

#: The commitment costs PyPSA 1.1.2 leaves unweighted, with their LP variable. ``stand_by_cost`` is not here:
#: PyPSA multiplies it by the same weighting as a marginal cost.
UNWEIGHTED_COSTS = {"start_up_cost": "start_up", "shut_down_cost": "shut_down"}


def objective_weight(n, snapshots=None) -> pd.Series:
    """PyPSA's own marginal-cost weighting per snapshot: the snapshot objective weight, times the investment
    period's objective weight on a multi-period solve (so its discount is included)."""
    w = n.snapshot_weightings["objective"]
    multi = getattr(n, "_multi_invest", None)            # PyPSA's own flag once a solve has set it
    if multi is None:
        multi = isinstance(n.snapshots, pd.MultiIndex) and len(getattr(n, "investment_periods", []))
    if multi:
        w = w.mul(n.investment_period_weightings["objective"], level=0)
    return (w if snapshots is None else w.loc[snapshots]).astype(float)


def _term_covers(n, comp: str, name: str) -> bool:
    """A committable Generator, or a Link that is not a process unit, on a network without scenarios.
    A process unit is left out: it prices a restart as lost production (grid-to-process 03), so its start
    cost stays refused; a stochastic network's weighting is per scenario, which this term does not read."""
    if getattr(n, "has_scenarios", False):
        return False
    if comp == "Generator":
        return True
    return comp == "Link" and not bool(process_mask(n.links.loc[[name]]).iloc[0])


def start_cost_term_units(n) -> list[tuple[str, str, str, float]]:
    """The `weighted_start_cost_units` the LP term (`add_start_cost_weighting`) weights."""
    return [u for u in weighted_start_cost_units(n) if _term_covers(n, u[0], u[1])]


def unweighted_start_cost_units(n) -> list[tuple[str, str, str, float]]:
    """The `weighted_start_cost_units` the term does not cover: the template rules refuse them and the
    validation warns, as before the term existed."""
    return [u for u in weighted_start_cost_units(n) if not _term_covers(n, u[0], u[1])]


def add_start_cost_weighting(n, snapshots) -> int:
    """Add Σ (w_s − 1) × cost × var_s to the objective for each `start_cost_term_units` cost, so a start-up or
    shut-down is weighted like a marginal cost (w = `objective_weight`). Read at LP build, so per-period
    vintage rows count. A unit whose variable is absent (relaxed to plain) adds nothing. Returns the number
    of terms added."""
    import xarray as xr

    m = n.model
    extra = objective_weight(n, snapshots) - 1.0
    if np.allclose(extra.to_numpy(float), 0.0):
        return 0
    w = xr.DataArray(extra.to_numpy(float), coords={"snapshot": snapshots}, dims=["snapshot"])
    added = 0
    for comp, name, attr, cost in start_cost_term_units(n):
        var_name = f"{comp}-{UNWEIGHTED_COSTS[attr]}"
        if var_name not in m.variables or name not in m[var_name].coords["name"].values:
            continue
        var = m[var_name].sel(name=name, snapshot=snapshots)
        m.objective += (var * (w * cost)).sum()
        added += 1
    return added


def wrap_start_cost_weighting(network, user_fn, log_queue=None):
    """Chain `add_start_cost_weighting` after ``user_fn`` (`solver_service.build_lp_chain`, so every solve path
    gets it); ``user_fn`` unchanged on an unweighted network or one with no start cost."""
    if not is_weighted(network) or not start_cost_term_units(network):
        return user_fn

    def start_cost_fn(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        k = add_start_cost_weighting(n, snapshots)
        if k and log_queue is not None:
            try:
                log_queue.put(f"[UC] start-up/shut-down cost weighted by the snapshot weighting ({k} term(s))")
            except Exception:  # noqa: BLE001 - a log is never a reason to fail differently
                pass

    return start_cost_fn


def priced_start_cost(n, comp: str, name: str, attr: str, var: pd.Series | None) -> float:
    """The reader twin of the term: what the objective priced for ``attr`` of one unit, from the solved
    ``var`` (start-ups or shut-downs per snapshot). Weighted by `objective_weight` where the term covers the
    unit, unweighted otherwise (as PyPSA prices it then)."""
    if var is None:
        return 0.0
    df = n.generators if comp == "Generator" else n.links
    cost = float(pd.to_numeric(pd.Series([df.at[name, attr] if attr in df.columns else 0.0]),
                               errors="coerce").fillna(0.0).iloc[0])
    if cost == 0.0:
        return 0.0
    v = var.fillna(0.0).astype(float)
    if is_weighted(n) and _term_covers(n, comp, name) and bool(committable_mask(df.loc[[name]]).iloc[0]):
        v = v * objective_weight(n, v.index).to_numpy(float)
    return float(v.sum() * cost)


def commitment_cost_t(n, comp: str, name: str) -> pd.Series | None:
    """What a committable unit pays in each snapshot beside output × marginal cost, in EUR: its stand-by cost
    while it is on (a fuel curve's no-load fuel and O&M per running hour are one) and its starts and stops.

    A reader multiplies it by the objective weight, as it does output × marginal cost, and gets what the solve
    paid (`priced_start_cost`): a start the solve does not weight is divided by the snapshot weight here. None
    for a unit that is not committed or has no such cost."""
    df = {"Generator": n.generators, "Link": n.links}.get(comp)
    if df is None or name not in df.index or not bool(committable_mask(df.loc[[name]]).iloc[0]):
        return None
    dyn = n.c[comp].dynamic

    def price(attr: str) -> float:
        v = pd.to_numeric(df.at[name, attr], errors="coerce") if attr in df.columns else 0.0
        return 0.0 if pd.isna(v) else float(v)

    out = None
    hourly = dyn["stand_by_cost"] if "stand_by_cost" in dyn else pd.DataFrame()
    rate = hourly[name].fillna(0.0) if name in hourly.columns else price("stand_by_cost")
    on = dyn["status"]
    if name in on.columns and np.any(rate):
        out = on[name].fillna(0.0).astype(float) * rate
    w = n.snapshot_weightings["objective"].astype(float)
    for attr, var in UNWEIGHTED_COSTS.items():
        cost = price(attr)
        if not cost or name not in dyn[var].columns:
            continue
        term = dyn[var][name].fillna(0.0).astype(float) * cost
        if not _term_covers(n, comp, name):
            term = term / w.where(w > 0)
        out = term if out is None else out + term
    return None if out is None else out.fillna(0.0)


#: Marks a start-up or shut-down frame `weight_starts` has weighted, so a view of a view keeps one weight.
_WEIGHTED = "eh_starts_weighted"


#: What a stored figure notes when it counted starts as `weight_starts` does (`counts_starts`).
STARTS_WEIGHTED = "weighted"


def counts_starts(n) -> bool:
    """Whether a figure stored from ``n`` before `weight_starts` left out part of its start-up or shut-down
    costs, so a reader asks the stored figure for `STARTS_WEIGHTED`."""
    return bool(start_cost_term_units(n))


def weight_starts(view) -> None:
    """Make ``view.statistics`` price a start-up or shut-down as the objective did: PyPSA's ``opex`` adds
    ``var × cost`` without a weight. The frames are replaced by ``var × snapshot weight`` for the units the term
    covers; the period's weight stays the reader's, as for every other cost. ``view`` is a private copy
    (`periodized_costs.statistics_view`) whose time series are shared, so a frame is replaced, never written."""
    w = view.snapshot_weightings["objective"].to_numpy(float)
    if np.allclose(w, 1.0):
        return
    for comp, df in (("Generator", view.generators), ("Link", view.links)):
        units = [g for g in df.index[committable_mask(df)] if _term_covers(view, comp, g)]
        dyn = view.c[comp].dynamic
        for var in UNWEIGHTED_COSTS.values():
            frame = dyn[var]
            cols = [g for g in units if g in frame.columns]
            if not cols or frame.attrs.get(_WEIGHTED):
                continue
            frame = frame.copy()
            frame[cols] = frame[cols].mul(w, axis=0)
            frame.attrs[_WEIGHTED] = True
            dyn[var] = frame


# ── the binary operational check ───────────────────────────────────────────


def _fix_capacities(m) -> None:
    """Every extendable capacity fixed at the plan's optimum."""
    built_rings.fix(m, built_rings.solved_sizes(m))
    for attr, nom in (("generators", "p_nom"), ("links", "p_nom"), ("storage_units", "p_nom"),
                      ("stores", "e_nom"), ("lines", "s_nom"), ("transformers", "s_nom")):
        df = getattr(m, attr)
        ext = f"{nom}_extendable"
        if df.empty or ext not in df.columns:
            continue
        rows = df.index[flag_column(df, ext)]
        if len(rows):
            df.loc[rows, nom] = pd.to_numeric(df.loc[rows, f"{nom}_opt"], errors="coerce").fillna(0.0)
            df.loc[rows, ext] = False


def _shortfall(m, sns) -> dict[str, dict]:
    """Shortfall per product bus over ``sns``: {bus: {value, value_window, delivered, unit, t}}.
    ``value`` is weighted like the dispatch (generators weighting, so a representative week
    counts for the year it stands for); ``value_window`` is the window's own; ``delivered`` is
    the weighted demand on the bus; ``t`` is ``value`` in tonnes when the bus says how (unit t,
    or MWh with mwh_per_t), else None."""
    lost = product_role_generators(m, "shortfall")
    out: dict[str, dict] = {}
    if not len(lost):
        return out
    w = m.snapshot_weightings["generators"].reindex(sns).fillna(0.0)
    p = m.generators_t.p.reindex(index=sns, columns=lost).fillna(0.0)
    demand = m.loads_t.p.reindex(index=sns).fillna(0.0)
    for g in lost:
        bus = str(m.generators.at[g, "bus"])
        row = out.setdefault(bus, {"value": 0.0, "value_window": 0.0, "delivered": 0.0,
                                   "unit": _bus_unit(m, bus), "t": None})
        row["value"] += float((p[g] * w).sum())
        row["value_window"] += float(p[g].sum())
    for bus, row in out.items():
        loads = [c for c in m.loads.index[m.loads.bus == bus] if c in demand.columns]
        row["delivered"] = float(demand[loads].sum(axis=1).mul(w).sum()) if loads else 0.0
        row["t"] = _tonnes(m, bus, row["value"])
    return out


def _bus_unit(m, bus) -> str:
    unit = m.buses.at[bus, "unit"] if "unit" in m.buses.columns else ""
    return "" if unit is None or (isinstance(unit, float) and math.isnan(unit)) else str(unit)


def _tonnes(m, bus, value):
    unit = _bus_unit(m, bus)
    if unit == "t":
        return value
    f = m.buses.at[bus, "mwh_per_t"] if "mwh_per_t" in m.buses.columns else float("nan")
    try:
        f = float(f)
    except (TypeError, ValueError):
        return None
    return value / f if unit == "MWh" and math.isfinite(f) and f > 0 else None


def _solve_window(m, sns, multi, cfg, solver_options, kw) -> tuple[str, str, float]:
    # `include_objective_constant=False`: with every capacity fixed the objective is the
    # operating cost of the window (capex is a constant, not a decision).
    # The ramp rows are the unit's own, so the check has them as the plan does (E1-32). A link the plan sized holds
    # its connection schedule by a row, not in p_max_pu (E8-12): it needs it here too.
    # Planned stops (task 83): ``m`` has the plan's masked series; the rows hold its units off in a stop.
    from services.adequacy import planned_stops
    from services.adequacy.energization import wrap_lp

    common = dict(snapshots=sns, solver_name=cfg.solver_name, solver_options=solver_options,
                  transmission_losses=bool(getattr(cfg, "transmission_losses", False)),
                  include_objective_constant=False, extra_functionality=committable_ramp.wrap_lp(m, planned_stops.wrap_lp(m, wrap_lp(m, None))), **kw)
    # Multi-period: one period's snapshots with multi_investment_periods, so PyPSA applies
    # build_year and lifetime (an asset not active in the period has no capacity). No
    # single-period retry: it would make every asset active; a failure is "unverified".
    status, cond = m.optimize(multi_investment_periods=multi, **common)
    return status, cond, float(m.objective)


def _copy(n):
    """A copy of the solved network without its linopy model. PyPSA refuses to copy a network
    with its solver model attached (and would otherwise deep-copy the whole model), so the model
    is detached for the copy and put back, leaving ``n`` as it was."""
    model = n._model
    n._model = None
    try:
        return n.copy()
    finally:
        n._model = model


def _windows(n, period) -> list[tuple[int, pd.Index]]:
    """(first hour in the period, snapshots) of each window the check solves in ``period``: the first
    ``CHECK_WINDOW`` snapshots, or on the chronological year one week from each of ``YEAR_WINDOW_DAYS``."""
    sns = n.snapshots
    if period is not None:
        sns = sns[sns.get_level_values(0) == period]
    starts = _check_starts(n, len(sns))
    return [(h, sns[h:h + CHECK_WINDOW]) for h in starts]


def _runs_before(on: np.ndarray) -> int:
    """How many hours at the end of ``on`` hold its last value."""
    if not len(on):
        return 0
    change = np.flatnonzero(on != on[-1])
    return int(len(on) - (change[-1] + 1 if len(change) else 0))


def _start_from_plan(m, n, period, first: int) -> None:
    """A window starting ``first`` hours into ``period`` starts where the plan is then: each store and
    storage unit at the plan's level after the hour before (no longer cyclic within the window), and each
    committable process unit up or down for as long as the plan has had it so (a unit runs when its plan
    dispatch reaches its minimum load, p_min_pu · p_nom: a fractional plan hour below it counts as off).
    A window at the start of a period keeps the network's own start
    (cyclic, as the representative week)."""
    if first <= 0:
        return
    sns = n.snapshots
    if period is not None:
        sns = sns[sns.get_level_values(0) == period]
    before = sns[:first]
    last = before[-1]
    if len(m.stores):
        m.stores["e_initial"] = n.stores_t.e.loc[last].reindex(m.stores.index).fillna(0.0).to_numpy()
        for c in ("e_cyclic", "e_cyclic_per_period", "e_initial_per_period"):
            m.stores[c] = False
    if len(m.storage_units):
        soc = n.storage_units_t.state_of_charge.loc[last].reindex(m.storage_units.index).fillna(0.0)
        m.storage_units["state_of_charge_initial"] = soc.to_numpy()
        for c in ("cyclic_state_of_charge", "cyclic_state_of_charge_per_period",
                  "state_of_charge_initial_per_period"):
            m.storage_units[c] = False
    # ... and ends no emptier than the plan: each store at least at the plan's level after the window's last
    # hour, so the window cannot run its inventories down for free. A product short of it is lost
    # production: the shortfall slack may cover it in any hour of the window, at its value.
    after = sns[first:first + CHECK_WINDOW][-1]
    if len(m.stores):
        e_nom = pd.to_numeric(m.stores["e_nom"], errors="coerce").fillna(0.0)
        end = n.stores_t.e.loc[after].reindex(m.stores.index).fillna(0.0)
        for st in m.stores.index[e_nom > 0]:
            col = m.stores_t.e_min_pu[st] if st in m.stores_t.e_min_pu.columns else \
                pd.Series(float(m.stores.at[st, "e_min_pu"]), index=m.snapshots)
            col.loc[after] = min(1.0, max(float(col.loc[after]), float(end[st]) / float(e_nom[st])))
            m.stores_t.e_min_pu[st] = col
    for g in product_role_generators(m, "shortfall"):
        m.generators_t.p_max_pu.loc[sns[first:first + CHECK_WINDOW], g] = 1.0
    for u in process_committable(m):
        p_nom = float(m.links.at[u, "p_nom"]) or 1.0
        p_min = n.get_switchable_as_dense("Link", "p_min_pu", before)[u].to_numpy() * p_nom
        on = n.links_t.p0[u].loc[before].to_numpy() >= np.maximum(p_min * (1 - 1e-6), 1e-6 * p_nom)
        hours = _runs_before(on)
        m.links.at[u, "up_time_before"] = hours if on[-1] else 0
        m.links.at[u, "down_time_before"] = 0 if on[-1] else hours


def _empty_row(period, window=None, snapshots=0) -> dict:
    """The one shape of a period row, verified or not."""
    return {"period": period, "window": window, "snapshots": snapshots, "status": "ok",
            "reason": None, "cost_lin": None, "cost_bin": None, "delta": None, "pct": None,
            "shortfall_lin": {}, "shortfall_bin": {}, "extra_shortfall": {},
            "flagged": False, "non_finite": []}


def window_copy(n, period, first: int):
    """The copy a window solves on: capacities fixed at the plan, started from the plan (``_start_from_plan``)."""
    m = _copy(n)
    if isinstance(n.snapshots, pd.MultiIndex):
        m.snapshots.name = "snapshot"   # PyPSA's copy() drops the MultiIndex name
    not_running(m)   # E1-38: what the plan built started from standstill, also with its size fixed here
    _fix_capacities(m)
    _start_from_plan(m, n, period, first)
    start = first if period is None else first + int(np.argmax(m.snapshots.get_level_values(0) == period))
    if first > 0:
        window_state.whole_before(m, m.c.links, "p0", process_committable(m), start)
    elif start > 0:
        m.set_snapshots(m.snapshots[start:])   # the network's own start, as in the first period: no hour before it
    return m


def _window_text(period, first: int, sns) -> str:
    if first > 0:
        start = sns[0][1] if isinstance(sns, pd.MultiIndex) else sns[0]
        at = f"{len(sns)} snapshots from hour {first}"
        at += f" ({pd.Timestamp(start):%d %b})" if isinstance(start, (pd.Timestamp, np.datetime64)) else ""
        return at + (f" of period {period}" if period is not None else "")
    return (f"first {len(sns)} snapshots of period {period}" if period is not None
            else f"first {len(sns)} snapshots")


def _period_row(n, period, cfg, solver_options, solve, first: int = 0, sns=None) -> dict:
    if sns is None:
        first, sns = _windows(n, period)[0]
    multi = isinstance(n.snapshots, pd.MultiIndex)
    row = _empty_row(period, _window_text(period, first, sns), len(sns))
    # The reference solves as the plan did: linearised UC, or on the year base the plain LP, so the gap
    # is the plan's formulation against binary UC over the same window and start.
    plain = planning_uc_mode(n, cfg) == "plain"
    results = {}
    for label, kw in (("lin", {} if plain else _LIN), ("bin", {})):
        m = window_copy(n, period, first)
        if plain and label == "lin":
            _relax(m, process_committable(m))
        status, cond, cost = solve(m, sns, multi, cfg, solver_options, kw)
        if status != "ok":
            row.update(status="unverified", reason=f"{label} solve {status}/{cond}")
            return row
        results[label] = (cost, _shortfall(m, sns))
    (c_lin, s_lin), (c_bin, s_bin) = results["lin"], results["bin"]
    delta = c_bin - c_lin
    pct = delta / abs(c_lin) if abs(c_lin) > 1e-9 else (0.0 if abs(delta) <= 1e-9 else math.inf)
    # Both solves read the same shortfall Generators, so both carry the same buses.
    extra = {}
    for bus in sorted(s_bin):
        lin, b = s_lin[bus], s_bin[bus]
        v = b["value"] - lin["value"]
        tol = max(SHORTFALL_TOL_ABS, SHORTFALL_TOL_REL * b["delivered"])
        extra[bus] = {"value": v, "value_window": b["value_window"] - lin["value_window"],
                      "unit": b["unit"], "t": _tonnes(n, bus, v), "above_tolerance": v > tol}
    row.update(cost_lin=c_lin, cost_bin=c_bin, delta=delta, pct=pct, shortfall_lin=s_lin,
               shortfall_bin=s_bin, extra_shortfall=extra)
    row["flagged"] = bool(pct > FLAG_PCT or any(e["above_tolerance"] for e in extra.values()))
    for key in ("cost_lin", "cost_bin", "delta", "pct"):
        if not math.isfinite(row[key]):
            row["non_finite"].append(key)
            row[key] = None
    return row


def _ledger(rows, cfg, plain: bool = False, worst: dict | None = None, note: str = PLAIN_NOTE) -> list[dict]:
    gap = getattr(cfg, "mip_gap", 0.01)
    limit = getattr(cfg, "mip_time_limit_s", 0)
    method = ("binary operational check: each period re-solved on its own with every capacity fixed at the "
              "plan, once with linearised UC and once with binary UC; the plan's linearised result is not "
              "re-used")
    if plain:
        method = (f"{note}: each sampled week re-solved with every capacity fixed at the plan and "
                  "starting from the plan's store levels and unit states, once as the plan's plain LP and "
                  "once with binary UC; each store ends no lower than the plan, any shortfall is lost "
                  "production at its value")
    out = [{"item": "method", "value": method},
           {"item": "cost basis", "value": "operating cost of the window (capacities fixed, so capex "
            "is excluded), objective-weighted; pct = (binary − linearised) / linearised"},
           {"item": "MIP settings", "value": f"gap {gap:.3g}" + (f", time limit {int(limit)} s"
                                                               if limit and limit > 0 else ", no time limit")},
           {"item": "flag", "value": f"> {FLAG_PCT:.0%} cost, or any extra shortfall: \"{FLAG_MESSAGE}\""},
           {"item": "shortfall basis", "value": "shortfall Generator dispatch (process_role "
            "'shortfall') weighted by snapshot_weightings.generators, in the product bus unit (t "
            "where the bus gives a factor); 'any' means above "
            f"{SHORTFALL_TOL_REL:g} × the weighted delivery (floor {SHORTFALL_TOL_ABS:g})"},
           {"item": "caveat", "value": "extra_functionality not applied (island rows, commercial terms, "
            "reserve and adequacy rows); island gensets keep their own committable flag"}]
    if worst is not None and len(rows) > 1:
        out.append({"item": "worst window", "value": f"{worst['window']}: {result_line(worst)}"})
    per_period = pd.Series([r["period"] for r in rows], dtype=object).value_counts(dropna=False)
    for i, r in enumerate(rows):
        label = f"period {r['period']}" if r["period"] is not None else "window"
        if per_period.get(r["period"], 1) > 1:          # several weeks a period (the year base)
            label += f", week {sum(1 for q in rows[:i + 1] if q['period'] == r['period'])}"
        out.append({"item": f"{label}: window", "value": r["window"]})
        out.append({"item": f"{label}: result", "value": result_line(r)})
    return out


def result_line(r: dict) -> str:
    """One period row as a sentence (the ledger and the live log)."""
    if r["status"] != "ok":
        return f"unverified ({r['reason']})"
    pct = "n/a" if r["pct"] is None else f"{r['pct']:+.2%}"
    delta = "n/a" if r["delta"] is None else f"{r['delta']:,.0f}"
    extra = ", ".join(f"{b} {e['value']:.4g} {e['unit']}".rstrip()
                      for b, e in r["extra_shortfall"].items()) or "no shortfall slack"
    return (f"binary − linearised {delta} ({pct}); extra shortfall {extra}"
            + (f"; FLAGGED: {FLAG_MESSAGE}" if r["flagged"] else ""))


def binary_check(n, cfg, *, solver_options: dict | None = None, solve=None) -> dict:
    """The binary operational check on a solved network (module docstring). Never raises
    (except an abort's KeyboardInterrupt) and never changes ``n``: every solve is on a copy. A
    period that fails, times out or raises is ``unverified`` with its reason."""
    t0 = time.monotonic()
    solve = solve or _solve_window
    periods = (list(n.investment_periods) if isinstance(n.snapshots, pd.MultiIndex) else [None])
    slots: list = []                     # one per window, in order: a row, or the window to solve
    for period in periods:
        try:
            windows = _windows(n, period)
        except Exception as exc:                                 # noqa: BLE001
            slots.append({**_empty_row(period), "status": "unverified",
                          "reason": f"{type(exc).__name__}: {exc}"})
            continue
        slots += [(period, first, sns) for first, sns in windows]

    def one(slot) -> dict:
        if isinstance(slot, dict):
            return slot
        period, first, sns = slot
        try:
            return _period_row(n, period, cfg, solver_options or {}, solve, first, sns)
        except Exception as exc:                                 # noqa: BLE001
            return {**_empty_row(period, _window_text(period, first, sns), len(sns)),
                    "status": "unverified", "reason": f"{type(exc).__name__}: {exc}"}

    # The windows are independent solves on their own copies: on the year base they run side by side, in
    # worker processes (HiGHS keeps one thread pool per process, so threads would queue on it). An injected
    # ``solve`` (tests) stays in this process.
    pending = [s for s in slots if not isinstance(s, dict)]
    workers = min(check_workers(), len(pending)) if solve is _solve_window else 1
    workers = max(workers, 1)
    if workers > 1:
        solved = _solve_in_workers(n, cfg, solver_options or {}, pending, workers)
        rows = [s if isinstance(s, dict) else solved.pop(0) for s in slots]
    else:
        rows = [one(s) for s in slots]
    verified = [r for r in rows if r["status"] == "ok"]
    flagged = any(r["flagged"] for r in verified)
    status = "ok" if len(verified) == len(rows) else "unverified"
    plain = planning_uc_mode(n, cfg) == "plain"
    worst = _worst(verified)
    if flagged:
        message = (f"{_flag_message(plain)}: binary UC costs more than {FLAG_PCT:.0%} more or sheds more in "
                   + ", ".join(dict.fromkeys(str(r["period"]) if r["period"] is not None else "the window"
                                             for r in verified if r["flagged"])))
    elif status != "ok":
        several = is_year_base(n) or is_window_base(n)       # several weeks a period: name the week, not only the period
        message = "binary check unverified: " + "; ".join(
            f"{r['window'] if several and r['window'] else r['period']}: {r.get('reason')}"
            for r in rows if r["status"] != "ok")
    else:
        message = (f"binary check: {'the LP plan' if plain else 'linearised UC'} within the flag threshold "
                   "in every period")
    if plain:
        message = f"{plain_note(n)}. {message}"
    if worst is not None and len(verified) > 1:
        message += f"; worst window: {worst['window']} ({result_line(worst)})"
    out = _payload(n, status, flagged, message, rows, _ledger(rows, cfg, plain, worst, plain_note(n)), t0, worst)
    out["workers"] = workers
    return out


_WORKER: dict = {}


def _init_worker(path: str, cfg, opts: dict, left: float, token: str) -> None:
    import pypsa

    from services.adequacy import planned_stops

    planned_stops.adopt_token(token)  # the planned stops placed on the plan are read in this process too

    run_deadline.begin(left)  # the process ends with the check, and shares the end of its run
    _WORKER.update(n=pypsa.Network(path), cfg=cfg, opts=opts)


def _row_in_worker(slot) -> dict:
    period, first, sns = slot
    n, cfg, opts = _WORKER["n"], _WORKER["cfg"], _WORKER["opts"]
    try:
        return _period_row(n, period, cfg, opts, _solve_window, first, sns)
    except Exception as exc:                                     # noqa: BLE001
        return {**_empty_row(period, _window_text(period, first, sns), len(sns)),
                "status": "unverified", "reason": f"{type(exc).__name__}: {exc}"}


def _solve_in_workers(n, cfg, solver_options: dict, slots: list, workers: int) -> list[dict]:
    """``_period_row`` of each window in ``slots``, in order, on ``workers`` fresh processes. Each worker reads the
    solved network once from a temporary NetCDF export (a Network does not pickle); an abort's KeyboardInterrupt
    stops them all."""
    from services.adequacy import planned_stops
    from services.pypsa_service import PyPSAService

    with tempfile.TemporaryDirectory(prefix="uc-check-") as tmp:
        path = os.path.join(tmp, "plan.nc")
        plan = _copy(n)
        with PyPSAService.get_netcdf_io_lock():
            plan.export_to_netcdf(path)
        pool = ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"),
                                   initializer=_init_worker, initargs=(path, cfg, solver_options, run_deadline.left(),
                                             planned_stops.process_token()))
        try:
            futures = [pool.submit(_row_in_worker, slot) for slot in slots]
            pending = set(futures)
            while pending:      # a timed wait, so an abort's KeyboardInterrupt lands within a second
                _, pending = wait(pending, timeout=1.0)
            rows = [f.result() for f in futures]
        except BaseException:
            for proc in list(getattr(pool, "_processes", {}).values()):
                proc.terminate()
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        pool.shutdown()
    return rows


def check_workers() -> int:
    """How many windows to check at once, within the run's helper allocation."""
    from services.helper_share import allowed

    return allowed(max(1, (os.cpu_count() or 1) - 1))


def _flag_message(plain: bool) -> str:
    return "the LP plan understates restarts" if plain else FLAG_MESSAGE


def _worst(rows: list[dict]) -> dict | None:
    """The verified window with the largest extra lost production above tolerance (noise ranks as none), then the
    largest cost gap."""
    def key(r):
        lost = sum(float(e["value"]) for e in r["extra_shortfall"].values() if e["above_tolerance"])
        return (lost, r["pct"] if r["pct"] is not None else math.inf)
    return max(rows, key=key) if rows else None


def _payload(n, status, flagged, message, rows, ledger, t0, worst=None) -> dict:
    return {"status": status, "flagged": flagged, "message": message, "workers": None,
            "worst": None if worst is None else {
                k: worst[k] for k in ("period", "window", "delta", "pct", "extra_shortfall")},
            "process_units": [str(u) for u in process_committable(n)],
            "threshold": {"pct": FLAG_PCT, "extra_shortfall_rel": SHORTFALL_TOL_REL,
                          "extra_shortfall_abs": SHORTFALL_TOL_ABS},
            "cost_basis": "operating cost of the window, capacities fixed (capex excluded)",
            "periods": rows, "ledger": ledger, "wall_time_s": time.monotonic() - t0}


def unverified_payload(n, reason: str, t0: float) -> dict:
    """The payload of a check that could not run at all, in ``binary_check``'s shape."""
    message = f"binary check unverified: {reason}"
    return _payload(n, "unverified", False, message, [], [{"item": "result", "value": message}], t0)


def sanitize_check_payload(payload: dict) -> dict:
    """``payload`` as strict JSON: every non-finite number becomes None and its path is listed
    in ``non_finite_paths`` (the response is dumped with ``allow_nan=False``, #329)."""
    paths: list[str] = []

    def walk(v, path):
        if isinstance(v, dict):
            return {k: walk(x, f"{path}.{k}" if path else str(k)) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [walk(x, f"{path}[{i}]") for i, x in enumerate(v)]
        if isinstance(v, (float, np.floating)):
            if not math.isfinite(float(v)):
                paths.append(path)
                return None
            return float(v)
        if isinstance(v, np.integer):
            return int(v)
        if isinstance(v, np.bool_):
            return bool(v)
        return v

    out = walk(payload, "")
    out["non_finite_paths"] = paths
    return out
