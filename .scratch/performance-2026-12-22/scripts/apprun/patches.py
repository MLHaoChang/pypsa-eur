# ruff: noqa
"""Upper-bound experiments, applied in-process only (no repo file is changed). See bench_main --patch."""

import functools, os, pickle, tempfile, threading, uuid
import numpy as np, pandas as pd

CALLS = {}


def eq():
    """MultiIndex.equals: a level whose level object and codes are the very same objects is equal; skip the take()."""
    orig = pd.MultiIndex.equals

    def equals(self, other):
        if self is other:
            return True
        if (
            isinstance(other, pd.MultiIndex)
            and self.nlevels == other.nlevels
            and len(self) == len(other)
        ):
            if all(
                (a is b or a.is_(b) or (a.dtype == b.dtype and a.equals(b)))
                and (c is d or np.array_equal(c, d))
                for a, b, c, d in zip(
                    self._levels, other._levels, self._codes, other._codes
                )
            ):
                return True
        return orig(self, other)

    pd.MultiIndex.equals = equals


def digest():
    """Input-digest walk reused while context, network object, revision, shapes and config are unchanged."""
    from services import workflow_tools as W

    orig, memo = W._digest_sets, {}

    def f(ctx, forms):
        if W._solve_snapshot(ctx.network) is not None:
            return orig(ctx, forms)
        k = (
            id(ctx),
            id(ctx.network),
            getattr(ctx, "network_revision", None),
            W._walk_guard(ctx),
            repr(ctx.solver_state["solver_config"]),
        )
        if memo.get("k") != k:
            memo.clear()
            memo["k"] = k
            memo["v"] = orig(ctx, (False, True))
        return {e: memo["v"][e] for e in forms}

    W._digest_sets = f


def yaml():
    import yaml as Y

    Y.safe_load = lambda s: Y.load(s, Loader=Y.CSafeLoader)


def start_from_file(path):
    init, args = pickle.load(open(path, "rb"))
    return init(*args)


def memo():
    island(ship=False)


def ship():
    island(memoise=False)


def island(memoise=True, ship=True):
    """(a) IEC 60909 / earth-fault tables memoised per online set; (b) worker context handed over in a file."""
    from gridspine.static import island_hours as H, parallel as PP

    for mod, names in (
        ()
        if not memoise
        else (
            (H.SC, ("island_fault_levels", "relay_check")),
            (
                H.SEQ,
                (
                    "unbalanced_fault_levels",
                    "earth_reference",
                    "earth_fault_relay_check",
                ),
            ),
        )
    ):
        for nm in names:
            o = getattr(mod, nm)

            def mk(o=o, nm=nm, memo={}, depth=threading.local()):
                memo = {}

                @functools.wraps(o)
                def w(campus, *a, online=None, **k):
                    if a or k or online is None:
                        return o(campus, *a, online=online, **k)
                    key = (id(campus), tuple(sorted(map(str, online))))
                    CALLS[nm] = CALLS.get(nm, 0) + 1
                    if key not in memo:
                        memo[key] = (campus, o(campus, online=online))
                        CALLS[nm + "_miss"] = CALLS.get(nm + "_miss", 0) + 1
                    return memo[key][1].copy(deep=True)

                return w

            setattr(mod, nm, mk())
    if not ship:
        return
    om = PP.ordered_map

    def ordered_map(fn, items, init, initargs=(), *, n_workers=1, should_stop=None):
        items = list(items)
        if PP.used(n_workers, len(items)) <= 1:
            return om(
                fn, items, init, initargs, n_workers=n_workers, should_stop=should_stop
            )
        p = os.path.join(tempfile.gettempdir(), uuid.uuid4().hex + ".pkl")
        b = pickle.dumps((init, initargs), -1)
        CALLS["ctx_pickle_bytes"] = len(b)
        open(p, "wb").write(b)
        try:
            return om(
                fn,
                items,
                start_from_file,
                (p,),
                n_workers=n_workers,
                should_stop=should_stop,
            )
        finally:
            os.unlink(p)

    PP.ordered_map = ordered_map


def rows():
    """Island LP rows: one merge per row instead of a chain of `+`; each variable slice and scaled term built once per solve."""
    import linopy
    from services.solver import island as I

    st = {"on": False}
    osel = linopy.Variable.sel

    def sel(self, *a, **k):
        if (
            not st["on"]
            or a
            or set(k) - {"snapshot", "name"}
            or not isinstance(k.get("name"), str)
        ):
            return osel(self, *a, **k)
        key = (self.name, id(k.get("snapshot")), k["name"])
        if key not in st["sel"]:
            st["sel"][key] = (k.get("snapshot"), osel(self, **k))
        return st["sel"][key][1]

    linopy.Variable.sel = sel
    ovar = I._Lin.var

    def var(self, v, coef=1.0, coord=None):
        if (
            not st["on"]
            or not isinstance(v, linopy.Variable)
            or isinstance(coef, pd.Series)
        ):
            return ovar(self, v, coef, coord)
        if coef == 0:
            return self
        key = (id(v), float(coef))
        if key not in st["term"]:
            st["term"][key] = (v, v * coef)
        self.terms.append(st["term"][key][1])
        return self

    I._Lin.var = var
    orow = I._row

    def _row(m, lhs, rhs, name, coord, refuse=None, facts=None):
        n = len(lhs.terms) + len(rhs.terms)
        if n < 3:
            return orow(m, lhs, rhs, name, coord, refuse, facts)
        ts = [
            t if isinstance(t, linopy.LinearExpression) else t.to_linexpr()
            for t in lhs.terms + [t * -1 for t in rhs.terms]
        ]
        one = I._Lin(lhs.idx)
        one.terms = [linopy.merge(ts, dim="_term")]
        one.const = lhs.const
        r = I._Lin(rhs.idx)
        r.const = rhs.const
        return orow(m, one, r, name, coord, refuse, facts)

    I._row = _row
    oadd = I.add_island_rows

    def add(*a, **k):
        st.update(on=True, sel={}, term={})
        try:
            return oadd(*a, **k)
        finally:
            st.update(on=False, sel={}, term={})

    I.add_island_rows = add


def direct():
    """linopy hands HiGHS the matrix in memory instead of writing and re-reading an LP file."""
    import linopy

    o = linopy.Model.solve

    def solve(self, *a, **k):
        k["io_api"] = "direct"
        return o(self, *a, **k)

    linopy.Model.solve = solve
