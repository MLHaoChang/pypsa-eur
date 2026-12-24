"""How a solve plans plants whose modules must be planned one by one (E1-40, the rows are `module_units.add`).

One by one from the start costs hours for a year, because the solver has to choose for every module and hour. Most
plans need no such search, so the solve goes in stages:

1. The plant as a whole. No plan of the modules can cost less, so the solver's bound of this stage is a proven bound.
2. The starts and stops of that plan are given to single modules: the one that ran longest stops, the one that stood
   longest starts. With these fixed, the solve plans the outputs again, now with the limits of each module. The modules
   can run this plan. If it costs no more than the bound and the allowed gap, it is as good as asked for, and done.
3. Otherwise the solve is free to choose for each module. It runs until the allowed gap, the user's time limit or
   `LONGEST`; the plan of stage 2 stays if it finds none that is cheaper.

`install` does this in ``linopy.Model.solve``, which every solve of the backend calls, for the models that
`committable_ramp` has given to `later`.
"""

from __future__ import annotations

import functools
import logging
import time
import weakref
from dataclasses import dataclass
from typing import Any

import linopy
import numpy as np
import pandas as pd
import xarray as xr

from services.solver import module_units

logger = logging.getLogger(__name__)

#: The seconds after which stage 3 stops without a time limit of the user.
LONGEST = 24 * 3600.0
#: Key of ``n.meta``: the plan of the last solve may cost more than the allowed gap above the best one.
META_KEY = "module_plan_gap"
#: Each solver's options for the relative gap and the time limit.
_OPTIONS = {
    "highs": ("mip_rel_gap", "time_limit"),
    "gurobi": ("MIPGap", "TimeLimit"),
    "cplex": ("mip.tolerances.mipgap", "timelimit"),
    "scip": ("limits/gap", "limits/time"),
}


@dataclass
class _Plants:
    """What `module_units.add` needs for the plants of one component; ``limit`` is the most modules of each."""

    network: weakref.ref
    comp: str
    limit: pd.Series
    sized: pd.Series
    rows: dict[str, Any]


_later: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def later(n, m, comp, limit, sized, **rows) -> None:
    """Plan the modules of these plants one by one when ``m`` is solved."""
    _later.setdefault(m, []).append(_Plants(weakref.ref(n), comp, limit, sized, rows))


def install() -> None:
    plain = linopy.Model.solve
    if getattr(plain, "plans_modules", False):
        return

    @functools.wraps(plain)
    def solve(self, solver_name=None, *args, **kwargs):
        plants = _later.pop(self, None)
        run = functools.partial(plain, self, solver_name, *args)
        if not plants or args or kwargs.get("mock_solve") or kwargs.get("remote"):
            return run(**kwargs)
        return _Stages(self, plants, run, str(solver_name or "highs"), kwargs).solve()

    solve.plans_modules = True
    linopy.Model.solve = solve


def plan_caveat(n) -> str | None:
    """The sentence beside the cost of a plan whose search ran out of time."""
    left = (getattr(n, "meta", None) or {}).get(META_KEY)
    if not left:
        return None
    return (
        f"The search ran out of time: the best plan may be up to {left['gap']:.1%} cheaper than this one "
        f"({left['plants']}, planned module by module). A longer time limit for the solve may find it."
    )


class _Stages:
    def __init__(self, m, plants, run, solver, options):
        self.m, self.plants, self.run, self.options = m, plants, run, options
        self.solver = solver.lower()
        self.gap_key, self.time_key = _OPTIONS.get(self.solver, (None, None))
        self.gap = float(options.get(self.gap_key, 1e-4) or 0.0)
        limit = options.get(self.time_key)
        self.asked = float(limit) if limit else None
        self.ends = time.monotonic() + (self.asked or LONGEST)

    def solve(self) -> tuple[str, str]:
        status = self.run(**self.options)
        if not self._has_plan(status):
            return status
        bound = self._bound()
        counts = [self._counts(x) for x in self.plants]
        whole = self._whole_numbers()
        status = self._with_the_starts_given(whole, counts)
        cost = self._cost(status)
        if self._near(cost, bound):
            return status
        self._say(cost, bound)
        proven = False
        if self._left() > 1.0 or not np.isfinite(cost):
            searched = self._one_by_one(counts)
            proven = searched[1] == "optimal"
            if self._cost(searched) <= cost:
                status, cost = searched, self._cost(searched)
            else:
                status = self._with_the_starts_given(whole, counts)
        if not proven and self._has_plan(status):
            self._record(cost, bound)
        return status

    def _with_the_starts_given(self, whole, counts) -> tuple[str, str]:
        """Stage 2; the rows are then as stage 3 needs them."""
        self._write(counts)
        fixed = self._fixed(whole, counts)
        free = self._hold(fixed)
        # With every whole number given there is none to look for: a linear problem, for which presolve is right.
        for k in fixed:
            self.m.variables[k].relax()
        options = {k: v for k, v in self.options.items() if k != self.time_key}
        if self.solver == "highs":
            options["presolve"] = "choose"
        try:
            status = self.run(**options)
            # A plan with whole numbers has no shadow prices; those of the given starts would pass for its prices.
            for _name, row in self.m.constraints.items():
                if "dual" in row.data:
                    row.dual = xr.zeros_like(row.dual)
            return status
        finally:
            for k in fixed:
                self.m.variables[k].unrelax()
            self._hold(free)

    def _one_by_one(self, counts) -> tuple[str, str]:
        """Stage 3. Again with more modules where a plant without a size limit takes all that it has here."""
        while True:
            status = self.run(**self._options())
            if not self._has_plan(status):
                return status
            more = False
            for x, c in zip(self.plants, counts, strict=True):
                if not x.sized.any():
                    continue
                built = self._read(f"{x.comp}-n_mod").reindex(c["number"].index)
                full = x.sized & (built > c["number"] - 0.5) & (c["number"] < x.limit)
                c["number"] = c["number"].where(
                    ~full, np.minimum(2 * c["number"], x.limit)
                )
                more |= bool(full.any())
            if not more or self._left() < 1.0:
                return status
            self._write(counts)

    # ── the plan of stage 1 ───────────────────────────────────────────────────

    def _counts(self, x: _Plants) -> dict[str, Any]:
        """Modules on, started and in service by hour and plant, and how many modules each plant gets here."""
        names, rows = x.limit.index, x.rows
        at = {"name": names}

        def table(values):
            frame = values.sel(**at).transpose("snapshot", "name").to_pandas()
            return frame.fillna(0.0).round().astype(int)

        on = table(self.m.variables[f"{x.comp}-status"].solution)
        started = table(rows["start_up"].solution)
        stopped = table(self.m.variables[f"{x.comp}-shut_down"].solution)
        here = rows["limits"]["active"].sel(**at).transpose("snapshot", "name")
        before = rows["before"][1].sel(**at).to_pandas().round().astype(int)
        built = pd.Series(0, index=names)
        if x.sized.any():
            sized = names[x.sized.to_numpy()]
            built = self._read(f"{x.comp}-n_mod").reindex(sized).reindex(names)
            built = built.fillna(0.0).round().astype(int)
        used = pd.concat([on.max(), built, before], axis=1).max(axis=1)
        # Some to spare: modules planned one by one may need more than the plant as a whole.
        number = np.minimum(x.limit, np.maximum(used + 2, np.ceil(1.5 * used)))
        return {
            "on": on,
            "started": started,
            "stopped": stopped,
            "here": here.to_pandas().astype(bool),
            "before": before,
            "built": built,
            "number": number.astype(int),
        }

    def _write(self, counts) -> None:
        for x, c in zip(self.plants, counts, strict=True):
            module_units.remove(self.m, x.comp)
            module_units.add(self.m, x.comp, c["number"], x.sized, **x.rows)

    def _whole_numbers(self) -> dict[str, Any]:
        """The plan's value of every whole-number decision of the model."""
        return {
            k: self.m.variables[k].solution.round()
            for k in (*self.m.binaries, *self.m.integers)
        }

    def _fixed(self, whole, counts) -> dict[str, tuple[Any, Any]]:
        """Both bounds of every whole-number decision, for stage 2."""
        found = {}
        for k, value in whole.items():
            v = self.m.variables[k]
            held = value.reindex_like(v.lower)
            known = held.notnull()
            found[k] = v.lower.where(~known, held), v.upper.where(~known, held)
        for x, c in zip(self.plants, counts, strict=True):
            on, begun = _by_module(c, x)
            for k, value in (("status", on), ("start_up", begun)):
                v = self.m.variables[module_units.label(x.comp, k)]
                found[v.name] = (v.lower.copy(data=value),) * 2
            starts = begun.sum(axis=2)
            for bound in found[f"{x.comp}-start_up"]:
                ours = {"name": x.limit.index}
                if f"{x.comp}-window_start_up" in self.m.variables:
                    # PyPSA books the first hour of a later window by itself (`committable_ramp._started_first`).
                    starts[0] = bound.sel(**ours).transpose("snapshot", "name")[0]
                known = bound.sel(**ours).transpose("snapshot", "name")
                bound.loc[ours] = known.copy(data=starts).where(known.notnull())
            before = np.minimum(c["before"].to_numpy(), on.shape[2])[None, :]
            running = np.concatenate([before, on.sum(axis=2)])
            stops = begun.sum(axis=2) - np.diff(running, axis=0)
            for bound in found[f"{x.comp}-shut_down"]:
                known = bound.sel(**ours).transpose("snapshot", "name")
                # In the first hour of a window PyPSA may not know of the module that stops.
                bound.loc[ours] = known.where(known.isnull() | (known > stops), stops)
            name = module_units.label(x.comp, "built")
            if name in self.m.variables:
                v = self.m.variables[name]
                number = c["built"].reindex(v.lower.indexes["name"]).to_numpy()
                held = v.lower.indexes["module"].to_numpy()[None, :] <= number[:, None]
                found[name] = (v.lower.copy(data=held.astype(float)),) * 2
        return found

    def _hold(self, bounds) -> dict[str, tuple[Any, Any]]:
        """Set these bounds; the ones they had."""
        had = {}
        for k, (lower, upper) in bounds.items():
            v = self.m.variables[k]
            had[k] = v.lower.copy(), v.upper.copy()
            v.lower, v.upper = lower, upper
        return had

    # ── the solver ────────────────────────────────────────────────────────────

    def _options(self) -> dict[str, Any]:
        left = max(1.0, self._left())
        return self.options | ({self.time_key: left} if self.time_key else {})

    def _left(self) -> float:
        return self.ends - time.monotonic()

    def _read(self, variable: str) -> pd.Series:
        return self.m.variables[variable].solution.to_pandas()

    def _has_plan(self, status) -> bool:
        cost = self.m.objective.value
        return status[0] == "ok" and cost is not None and bool(np.isfinite(cost))

    def _cost(self, status) -> float:
        return float(self.m.objective.value) if self._has_plan(status) else np.inf

    def _bound(self) -> float:
        """What no plan can cost less than: the solver's own bound, else its cost less the gap it was allowed."""
        cost = float(self.m.objective.value)
        report = getattr(self.m.solver, "report", None)
        bound = getattr(report, "dual_bound", None)
        if bound is not None and np.isfinite(bound) and bound <= cost + 1e-6:
            return float(bound)
        return cost - self.gap * abs(cost)

    def _near(self, cost: float, bound: float) -> bool:
        return bool(np.isfinite(cost)) and (
            cost - bound <= max(self.gap * abs(cost), 1e-6)
        )

    # ── what the user reads ───────────────────────────────────────────────────

    def _names(self) -> str:
        return ", ".join(str(u) for x in self.plants for u in x.limit.index)

    def _say(self, cost, bound) -> None:
        logger.warning(
            "%s: the modules are now planned one by one, which can take long for many hours. A plan that they can run "
            "is found%s; a time limit for the solve ends the search and keeps the best plan",
            self._names(),
            f", and the best one may be up to {_share(cost, bound):.2%} cheaper"
            if np.isfinite(cost)
            else " only so",
        )

    def _record(self, cost, bound) -> None:
        """Keep with the results how far the plan may be from the best one: the search ran out of time."""
        n = self.plants[0].network()
        if n is None:
            return
        # Of a run in windows, the widest gap of them.
        gap = max(_share(cost, bound), n.meta.get(META_KEY, {}).get("gap", 0.0))
        n.meta[META_KEY] = {"plants": self._names(), "gap": gap}


def _share(cost: float, bound: float) -> float:
    """How much of its cost a plan may at most be too dear."""
    return (cost - bound) / max(abs(cost), 1e-9)


def _by_module(c, x) -> tuple[np.ndarray, np.ndarray]:
    """Which module runs and which starts, by hour, plant and module: the one that ran longest stops, the one that
    stood longest starts. Of the modules that stood still before the solve, the first runs most, as in
    `module_units._order`."""
    names = c["number"].index
    module = pd.RangeIndex(1, int(c["number"].max()) + 1, name="module")
    shape = (len(c["on"]), len(names), len(module))
    on, begun = np.zeros(shape), np.zeros(shape)
    for i, u in enumerate(names):
        have = int(c["built"][u] if x.sized[u] else c["number"][u])
        ran = min(int(c["before"][u]), have)
        runs = np.arange(have) < ran
        since = np.full(have, -np.inf)  # the hour of its last start or stop
        wanted = c["on"][u].to_numpy()
        starts, stops = c["started"][u].to_numpy(), c["stopped"][u].to_numpy()
        here = c["here"][u].to_numpy()
        for t in range(shape[0]):
            if not here[t]:
                runs[:] = False
                continue
            # The plant as a whole may count a start without the stop that makes room for it.
            more = int(wanted[t]) - int(runs.sum())
            start = max(more, min(int(starts[t]), more + int(stops[t])), 0)
            stop = start - more
            order = np.argsort(since, kind="stable")
            off, up = order[~runs[order]][:start], order[runs[order]][:stop]
            runs[off], runs[up] = True, False
            since[off] = since[up] = t
            on[t, i, :have] = runs
            begun[t, i, off] = 1.0
        idle = np.arange(ran, have)
        idle = idle[np.argsort(-on[:, i, ran:have].sum(axis=0), kind="stable")]
        order = np.r_[np.arange(ran), idle].astype(int)
        on[:, i, :have], begun[:, i, :have] = on[:, i, order], begun[:, i, order]
    return on, begun
