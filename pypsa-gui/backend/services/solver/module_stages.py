"""How a solve plans plants whose modules must be planned one by one (E1-40, the rows are `module_units.add`).

One by one from the start costs hours for a year, because the solver has to choose for every module and hour. Most
plans need no such search, so the solve goes in stages:

1. The plant as a whole. No plan of the modules can cost less, so the solver's bound of this stage is a proven bound.
2. The starts and stops of that plan are given to single modules: the one that ran longest stops, the one that stood
   longest starts. With these fixed, the solve plans the outputs again, now with the limits of each module. The modules
   can run this plan. If it costs no more than the bound and the allowed gap, it is as good as asked for, and done.
3. Otherwise the solve is free to choose for each module. It runs until the allowed gap, the user's time limit or the
   end of the run (`run_deadline`), which all its windows and periods share. The plan of stage 2 stays if stage 3 finds
   none that is cheaper. After the end of the run a window still gets stages 1 and 2.

`install` does this in ``linopy.Model.solve``, which every solve of the backend calls, for the models that
`committable_ramp` has given to `later`.
"""

from __future__ import annotations

import functools
import logging
import weakref
from dataclasses import dataclass
from typing import Any

import linopy
import numpy as np
import pandas as pd
import xarray as xr

from services.solver import module_units, run_deadline, window_state

logger = logging.getLogger(__name__)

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


#: The modules of the plants by hour, as the last window left them: (network, {(component, plant): (their hours,
#: each module on, its output, its hours on or off)}) by the network's id. Not kept on the network: it would go into
#: its file.
_states: dict[int, tuple[weakref.ref, dict]] = {}


def forget(n) -> None:
    _states.pop(id(n), None)


def _kept(n) -> dict:
    ref, held = _states.get(id(n), (None, None))
    if ref is None or ref() is not n:
        held = {}
        _states[id(n)] = (
            weakref.ref(n, lambda _r, k=id(n): _states.pop(k, None)),
            held,
        )
    return held


def carried(n, comp, attr, on, status) -> dict[str, window_state.Carried]:
    """Each module of the plants ``on`` (plant: its modules on) the hour before the window of ``status``. From the
    window before where that planned them one by one, else from the number of modules on in the hours before."""
    i = n.snapshots.get_loc(status.indexes["snapshot"][0]) - 1
    hour, held, found = n.snapshots[i], _kept(n), {}
    c = n.c[comp]
    for u in on.index:
        if (comp, u) in held:
            hours, runs, p, moved = held[comp, u]
            if hour in hours and runs[at := hours.get_loc(hour)].sum() == on[u]:
                down = int(c.static.at[u, "min_down_time"])
                found[u] = window_state.Carried.of(runs[at], p[at], moved[at], down)
    rest = on.index.difference(found, sort=False)
    if len(rest):
        found |= window_state.modules_before(n, c, attr, rest, i)
    return found


_later: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_beside: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
#: Per model, what no plan of its last solve in stages can cost less than. The solver's own report is of the last
#: stage alone, which can be a linear solve with every whole number given.
_bounds: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def later(n, m, comp, limit, sized, **rows) -> None:
    """Plan the modules of these plants one by one when ``m`` is solved."""
    _later.setdefault(m, []).append(_Plants(weakref.ref(n), comp, limit, sized, rows))


def beside(n, m, write, read=None) -> None:
    """Rows that need the modules' own outputs. ``write(n, m)`` adds them each time after `module_units.add`; every name
    starts with `module_units.label`, so they go with the modules. ``read(n, m)`` reads the plan of the solve, also of
    one without such modules. Neither may hold on to ``n`` or ``m``."""
    _beside.setdefault(m, []).append((weakref.ref(n), write, read))


def proven_bound(m) -> float | None:
    """What no plan can cost less than, where the last solve of ``m`` went in stages and found a plan; else None, and
    the solver's own report holds."""
    return _bounds.get(m)


def install() -> None:
    plain = linopy.Model.solve
    if getattr(plain, "plans_modules", False):
        return

    @functools.wraps(plain)
    def solve(self, solver_name=None, *args, **kwargs):
        plants, rows = _later.pop(self, None), _beside.pop(self, [])
        _bounds.pop(self, None)
        run = functools.partial(plain, self, solver_name, *args)
        if not plants or args or kwargs.get("mock_solve") or kwargs.get("remote"):
            status = run(**kwargs)
        else:
            name = str(solver_name or "highs")
            status = _Stages(self, plants, run, name, kwargs, rows).solve()
        for network, _write, read in rows:
            n = network()
            if read is not None and n is not None and _has_plan(self, status):
                read(n, self)
        return status

    solve.plans_modules = True
    linopy.Model.solve = solve


def plan_caveat(n) -> str | None:
    """The sentence beside the cost of a plan whose search ran out of time."""
    left = (getattr(n, "meta", None) or {}).get(META_KEY)
    if not left:
        return None
    from services.adequacy.rare_outages import quoted

    share = f"{left['gap']:.1%}"
    much = "is less than 0.1%" if share == "0.0%" else f"may be up to {share}"
    return (
        f"The search ran out of time: the best plan {much} cheaper than this one. The modules of "
        f"{quoted(left['plants'])} are planned one by one, which takes long. A longer time limit for the solve may "
        "find a better plan."
    )


class _Stages:
    def __init__(self, m, plants, run, solver, options, beside=()):
        self.beside = beside
        self.m, self.plants, self.run, self.options = m, plants, run, options
        self.solver = solver.lower()
        self.gap_key, self.time_key = _OPTIONS.get(self.solver, (None, None))
        self.gap = float(options.get(self.gap_key, 1e-4) or 0.0)
        limit = options.get(self.time_key)
        self.asked = float(limit) if limit else None
        longest = min(run_deadline.left(), self.asked or run_deadline.LONGEST_S)
        self.ends = run_deadline._now() + longest

    def solve(self) -> tuple[str, str]:
        status = self._plan()
        if self._has_plan(status):
            self._keep()
        return status

    def _plan(self) -> tuple[str, str]:
        status = self.run(**self.options)
        if not self._has_plan(status):
            return status
        bound = self._bound()
        counts = [self._counts(x) for x in self.plants]
        whole = self._whole_numbers()
        status = self._with_the_starts_given(whole, counts)
        cost = self._cost(status)
        if self._near(cost, bound):
            _bounds[self.m] = bound
            return status
        self._say(cost, bound)
        proven = False
        if self._left() > 1.0 or not np.isfinite(cost):
            searched, proven = self._one_by_one(counts)
            if self._cost(searched) <= cost:
                status, cost = searched, self._cost(searched)
            else:
                status = self._with_the_starts_given(whole, counts)
        if self._has_plan(status):
            if proven:
                # Stage 3 is the plant as it is, solved to the allowed gap.
                bound = max(bound, cost - self.gap * abs(cost))
            else:
                self._record(cost, bound)
            _bounds[self.m] = min(bound, cost)
        return status

    def _with_the_starts_given(self, whole, counts) -> tuple[str, str]:
        """Stage 2; the rows are then as stage 3 needs them."""
        self._write(counts)
        fixed = self._fixed(whole, counts)
        free = self._hold(fixed)
        # With every whole number given there is none to look for: a linear problem, for which presolve is right.
        for k in fixed:
            self.m.variables[k].relax()
        options = self._untimed()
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

    def _one_by_one(self, counts) -> tuple[tuple[str, str], bool]:
        """Stage 3; also whether its plan is the best one. A plant of a fixed size has all its modules here: with a
        minimum down time they take turns, so a plan can need many more than ever run at once. One that the solve
        sizes gets more where it takes all that it has, or where there is no plan."""
        for x, c in zip(self.plants, counts, strict=True):
            c["number"] = c["number"].where(x.sized, x.limit).astype(int)
        kept = None
        while True:
            self._write(counts)
            status = self.run(**self._options())
            found, more = self._has_plan(status), False
            if found and (kept is None or self._cost(status) <= kept[0]):
                numbers = [c["number"] for c in counts]
                kept = self._cost(status), numbers, self._whole_numbers()
            tried = [c["number"] for c in counts]
            for x, c in zip(self.plants, counts, strict=True):
                if not x.sized.any():
                    continue
                if found:
                    built = self._read(f"{x.comp}-n_mod").reindex(c["number"].index)
                    full = built > c["number"] - 0.5
                else:
                    full = c["number"] < c["enough"]
                full &= x.sized & (c["number"] < x.limit)
                twice = np.minimum(2 * c["number"], x.limit)
                c["number"] = c["number"].where(~full, twice).astype(int)
                more |= bool(full.any())
            if more and self._left() >= 1.0 and (found or kept is None):
                continue
            best = status[1] == "optimal" and not more
            if kept is not None and self._cost(status) > kept[0]:
                # The plan with fewer modules is the cheaper one: the time ended, or both are within the allowed gap.
                for c, number in zip(counts, kept[1], strict=True):
                    c["number"] = number
                self._write(counts)
                free = self._hold(self._given(kept[2]))
                status = self.run(**self._untimed())
                self._hold(free)
            else:
                for c, number in zip(counts, tried, strict=True):
                    c["number"] = number
            return status, best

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
        # A module that stopped is not there for a start until its minimum down time is over.
        last = {u: max(int(x.rows["times"]["down"][u]), 1) for u in names}
        held = {u: stopped[u].rolling(last[u], min_periods=1).sum() for u in names}
        busy = (on + pd.DataFrame(held)).max()
        off = {u: s.held for u, s in x.rows["carried"].items()}
        away = pd.Series(off, dtype=int).reindex(names).fillna(0).astype(int)
        used = pd.concat([busy + away, built, before + away], axis=1).max(axis=1)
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
            # With a module for every start, no minimum down time stands in the way of a plan.
            "enough": before + started.sum() + 2,
        }

    def _write(self, counts) -> None:
        for x, c in zip(self.plants, counts, strict=True):
            module_units.remove(self.m, x.comp)
            module_units.add(self.m, x.comp, c["number"], x.sized, **x.rows)
        for network, write, _read in self.beside:
            write(network(), self.m)

    def _whole_numbers(self) -> dict[str, Any]:
        """The plan's value of every whole-number decision of the model."""
        return {
            k: self.m.variables[k].solution.round()
            for k in (*self.m.binaries, *self.m.integers)
        }

    def _fixed(self, whole, counts) -> dict[str, tuple[Any, Any]]:
        """Both bounds of every whole-number decision, for stage 2."""
        found = self._given(whole)
        for x, c in zip(self.plants, counts, strict=True):
            on, begun = _by_module(c, x)
            for k, value in (("status", on), ("start_up", begun)):
                v = self.m.variables[module_units.label(x.comp, k)]
                found[v.name] = (v.lower.copy(data=value),) * 2
            starts = begun.sum(axis=2)
            for bound in found[f"{x.comp}-start_up"]:
                ours = {"name": x.limit.index}
                known = bound.sel(**ours).transpose("snapshot", "name")
                bound.loc[ours] = known.copy(data=starts).where(known.notnull())
            before = np.minimum(c["before"].to_numpy(), on.shape[2])[None, :]
            running = np.concatenate([before, on.sum(axis=2)])
            stops = begun.sum(axis=2) - np.diff(running, axis=0)
            for bound in found[f"{x.comp}-shut_down"]:
                known = bound.sel(**ours).transpose("snapshot", "name")
                # The plant as a whole may count a stop more, with a start in its place.
                bound.loc[ours] = known.where(known.isnull() | (known > stops), stops)
            name = module_units.label(x.comp, "built")
            if name in self.m.variables:
                v = self.m.variables[name]
                number = c["built"].reindex(v.lower.indexes["name"]).to_numpy()
                held = v.lower.indexes["module"].to_numpy()[None, :] <= number[:, None]
                found[name] = (v.lower.copy(data=held.astype(float)),) * 2
        return found

    def _given(self, whole) -> dict[str, tuple[Any, Any]]:
        """Both bounds that hold each of these decisions at its value."""
        found = {}
        for k, value in whole.items():
            v = self.m.variables[k]
            held = value.reindex_like(v.lower)
            known = held.notnull()
            found[k] = v.lower.where(~known, held), v.upper.where(~known, held)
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

    def _untimed(self) -> dict[str, Any]:
        return {k: v for k, v in self.options.items() if k != self.time_key}

    def _left(self) -> float:
        return self.ends - run_deadline._now()

    def _read(self, variable: str) -> pd.Series:
        return self.m.variables[variable].solution.to_pandas()

    def _has_plan(self, status) -> bool:
        return _has_plan(self.m, status)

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

    def _keep(self) -> None:
        """Each module by hour, for the window that starts after one of these hours."""
        n = self.plants[0].network()
        if n is None:
            return
        kept = _kept(n)
        for x in self.plants:
            on, p = (
                self.m.variables[module_units.label(x.comp, k)]
                .solution.transpose("snapshot", "name", "module")
                .fillna(0.0)
                for k in ("status", "p")
            )
            hours = on.indexes["snapshot"]
            for u in x.limit.index:
                runs = on.sel(name=u).to_numpy() > 0.5
                number = runs.shape[1]
                state = x.rows["carried"].get(u)
                if state is None:
                    up, down = x.rows["initial"].loc[u]
                    was = np.arange(number) < (up > 0)
                    since = np.where(
                        was, up, down if up <= 0 and down > 0 else window_state.LONG
                    )
                else:
                    was, _p, since = state.modules(number)
                moved = np.empty(runs.shape, dtype=np.int64)
                for t in range(len(hours)):
                    since = np.where(
                        runs[t] == was, np.minimum(since + 1, window_state.LONG), 1
                    )
                    was, moved[t] = runs[t], since
                kept[x.comp, u] = hours, runs, p.sel(name=u).to_numpy(), moved

    # ── what the user reads ───────────────────────────────────────────────────

    def _names(self) -> list[str]:
        return [str(u) for x in self.plants for u in x.limit.index]

    def _say(self, cost, bound) -> None:
        logger.warning(
            "%s: the modules are now planned one by one, which can take long for many hours. A plan that they can run "
            "is found%s; a time limit for the solve ends the search and keeps the best plan",
            ", ".join(self._names()),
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


def _has_plan(m, status) -> bool:
    cost = m.objective.value
    return status[0] == "ok" and cost is not None and bool(np.isfinite(cost))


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
        state = x.rows.get("carried", {}).get(u)
        if state is not None:
            runs, _p, hours = state.modules(have)
            since = np.where(hours < window_state.LONG, -1.0 * hours, -np.inf)
            ran += state.held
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
