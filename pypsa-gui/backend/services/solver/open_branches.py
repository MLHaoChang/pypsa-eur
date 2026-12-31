"""A line that can carry nothing is an open switch, and an open switch closes no ring (E1-41).

In a ring of lines and transformers power splits by impedance, so PyPSA adds one row per ring: the flows times
their impedances add up to 0. It keeps a branch in its ring also in the hours in which it can carry nothing. Its
flow is 0 there, so the others have to add up to 0 without it, and a ring of three then carries nothing at all.

It also takes the impedance by the bus carrier's name; ``by_reactance`` says where it splits by which.

``install`` puts ``define_voltage_law`` in the place of PyPSA's own function, for every solve in the process: the
one-year solve, periods, rolling windows, N-1 and the checks that solve a copy. Without such a branch or
name in a ring it calls PyPSA's own. ``by_opening`` gives the load flow the same answer to which branches are open in which hour.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace

import numpy as np
import pandas as pd

from services.period_utils import active_assets

LINES = ("Line", "Transformer")
ROWS = "Kirchhoff-Voltage-Law"
Branch = tuple[str, str]


def _numbers(col: pd.Series) -> np.ndarray:
    return pd.to_numeric(col, errors="coerce").to_numpy(dtype=float)


def carries_nothing(n, sns: pd.Index) -> dict[str, pd.DataFrame]:
    """Per class, hours x branches: True where the branch is there but can carry nothing. It is shut
    (``s_max_pu`` 0), or has a size of 0 that the solve can't change."""
    out = {}
    for cls in LINES:
        df = n.c[cls].static
        limit = n.get_switchable_as_dense(cls, "s_max_pu", sns).reindex(
            columns=df.index
        )
        sizeable = df.s_nom_extendable.astype(bool).to_numpy()
        # A size held at 0 has a limit of 1e-6 MW (``adequacy.sweep.freeze_capacities``).
        most = _numbers(df.s_nom_max)
        size = np.where(sizeable, np.where(most > 1e-5, most, 0.0), _numbers(df.s_nom))
        out[cls] = (limit <= 0) | (size <= 0)
    return out


def _any_shut(n) -> bool:
    """A quick look first: most networks have no such branch, and every freshness read asks."""
    for cls in LINES:
        df, limit = n.c[cls].static, n.c[cls].dynamic.get("s_max_pu")
        if (_numbers(df[["s_max_pu", "s_nom", "s_nom_max"]].min(axis=1)) <= 1e-5).any():
            return True
        if limit is not None and (limit.to_numpy(dtype=float) <= 0).any():
            return True
    return False


def _periods(sns: pd.Index, multi: bool) -> list[tuple[int | None, np.ndarray]]:
    """``(period, positions in sns)``; one period None when the solve has none."""
    if not multi:
        return [(None, np.arange(len(sns)))]
    level = sns.get_level_values(0)
    return [(p, np.flatnonzero(level == p)) for p in level.unique()]


def _there(n, period: int | None) -> dict[str, pd.Index]:
    """The branches that are switched on and, with periods, built and not yet retired."""
    return {
        cls: n.c[cls].static.index[
            active_assets(n, cls, period)
            .reindex(n.c[cls].static.index)
            .to_numpy(dtype=bool)
        ]
        for cls in LINES
    }


def rings(ends: dict[Branch, tuple[str, str]]) -> list[dict[Branch, float]]:
    """The independent rings of these branches: per ring, +1 for a branch that runs along it, -1 against it."""
    at: dict[str, list[tuple[Branch, str, float]]] = {}
    for branch, (a, b) in ends.items():
        at.setdefault(a, []).append((branch, b, 1.0))
        at.setdefault(b, []).append((branch, a, -1.0))
    # One tree per connected part; every branch outside it closes one ring.
    up: dict[str, tuple[Branch, str, float]] = {}
    depth: dict[str, int] = {}
    for root in at:
        if root in depth:
            continue
        depth[root], todo = 0, [root]
        for bus in todo:
            for branch, there, sign in at[bus]:
                if there not in depth:
                    depth[there], up[there] = depth[bus] + 1, (branch, bus, sign)
                    todo.append(there)
    tree = {branch for branch, _bus, _sign in up.values()}
    out = []
    for branch, (a, b) in ends.items():
        if branch in tree:
            continue
        ring = {branch: 1.0}  # a to b over the branch, then back over the tree
        while a != b:
            if depth[b] >= depth[a]:
                one, b, sign = up[b]
                ring[one] = -sign
            else:
                one, a, sign = up[a]
                ring[one] = sign
        out.append(ring)
    return out


def _ends(n, there: dict[str, pd.Index]) -> dict[Branch, tuple[str, str]]:
    return {
        (cls, name): (bus0, bus1)
        for cls, names in there.items()
        for name, bus0, bus1 in n.c[cls]
        .static.loc[names, ["bus0", "bus1"]]
        .itertuples()
    }


#: Direct current by the bus carrier's name: "DC", "HVDC", "dc bus".
DIRECT = re.compile(r"(?<![a-z])((uh|eh|[elmh])?v)?dc(?![a-z])", re.IGNORECASE)


def by_reactance(n) -> pd.Series:
    """Per bus: whether power splits by reactance on the lines there, as in the load flow, and not by resistance, as
    direct current does. PyPSA's solve does it only where the carrier is called "AC" (E1-53)."""
    carrier = n.c.buses.static["carrier"].fillna("").astype(str)
    return ~carrier.str.contains(DIRECT).astype(bool)


def renamed_rings(n, sns: pd.Index, multi: bool | None = None) -> bool:
    """Whether a ring lies on buses that PyPSA's solve takes for direct current by their name, and aren't."""
    carrier = n.c.buses.static["carrier"]
    if n.has_scenarios or not (named := carrier.ne("AC") & by_reactance(n)).any():
        return False
    multi = isinstance(sns, pd.MultiIndex) if multi is None else multi
    return any(
        named[bus]
        for period, _at in _periods(sns, multi)
        for ends in [_ends(n, _there(n, period))]
        for ring in rings(ends)
        for branch in ring
        for bus in ends[branch]
    )


def in_a_ring(n, sns: pd.Index, multi: bool | None = None) -> dict[Branch, np.ndarray]:
    """The branches of rings that can carry nothing in at least one of ``sns``, and in which of them.
    ``multi``: the solve counts build years and lifetimes; by default when the snapshots have periods."""
    if n.has_scenarios or not _any_shut(n):
        return {}
    nothing = carries_nothing(n, sns)
    out: dict[Branch, np.ndarray] = {}
    multi = isinstance(sns, pd.MultiIndex) if multi is None else multi
    for period, at in _periods(sns, multi):
        there = _there(n, period)
        ringed = {branch for ring in rings(_ends(n, there)) for branch in ring}
        for cls, name in ringed:
            hours = at[nothing[cls][name].to_numpy()[at]]
            if len(hours):
                out.setdefault((cls, name), np.zeros(len(sns), dtype=bool))[hours] = (
                    True
                )
    return out


@contextmanager
def without(n, branches) -> Iterator[None]:
    """``n`` without ``branches`` for the block. Their rows come back unchanged, in no sub-network. So do the
    generators' controls: PyPSA marks a slack in every part of the network, and a mark that stays would read as
    a changed input."""
    if not branches:
        yield
        return
    kept = {cls: n.c[cls].static for cls in LINES}
    control = n.c.generators.static["control"].copy()
    gone = {cls: [name for c, name in branches if c == cls] for cls in LINES}
    try:
        for cls in LINES:
            n.c[cls].static = kept[cls].drop(index=gone[cls])
        yield
    finally:
        for cls in LINES:
            now, whole = n.c[cls].static, kept[cls]
            for col in now.columns:
                whole.loc[now.index, col] = now[col]
            whole.loc[gone[cls], "sub_network"] = ""
            n.c[cls].static = whole
        n.c.generators.static["control"] = control


def define_voltage_law(n, sns: pd.Index) -> None:
    """PyPSA's rows, but in every hour only for the rings that are closed then. ``n._ring_law`` (`built_rings`):
    the lines that the solve sizes get the impedance of their size."""
    own = define_voltage_law.pypsa_original
    multi, law = bool(n._multi_invest), getattr(n, "_ring_law", None)
    if (
        law is None
        and not in_a_ring(n, sns, multi)
        and not renamed_rings(n, sns, multi)
    ):
        return own(n, sns)
    flows = {
        cls: n.model[f"{cls}-s"] for cls in LINES if f"{cls}-s" in n.model.variables
    }
    return _write(n, sns, flows, law, ROWS, topology=True)


def ring_rows(n, sns: pd.Index, flows: dict[str, object], name: str) -> None:
    """The same rows for other ``flows`` over some of the network's branches (`island_site`). A line that the solve
    sizes splits them at the impedance it has in this solve, also while the search looks around a plan: the solve
    with the sizes held decides."""
    law = getattr(n, "_ring_law", None)
    if law is not None and law.flows is not None:
        law = replace(law, flows=None)
    _write(n, sns, flows, law, name, topology=False)


def _write(
    n, sns: pd.Index, flows: dict, law, rows_name: str, *, topology: bool
) -> None:
    from services.solver import built_rings

    import xarray as xr
    from linopy import LinearExpression

    m = next(iter(flows.values())).model if flows else n.model
    multi = bool(n._multi_invest)
    nothing = carries_nothing(n, sns)
    n.calculate_dependent_values()
    column = {cls: pd.Index(flow.indexes["name"]) for cls, flow in flows.items()}
    label = {cls: flow.labels.to_numpy() for cls, flow in flows.items()}
    rows: list[tuple[np.ndarray, int, list[tuple[Branch, float]]]] = []
    for period, at in _periods(sns, multi):
        there = _there(n, period)
        ends = _ends(n, there)
        if not topology:
            ends = {
                (c, x): e
                for (c, x), e in ends.items()
                if c in column and x in column[c]
            }
        always = [b for b in ends if nothing[b[0]][b[1]].to_numpy()[at].all()]
        # N-1 reads the sub-networks for its outage factors, and the results their angles.
        if topology:
            with without(n, always):
                n.determine_network_topology(
                    investment_period=period, skip_isolated_buses=True
                )
        reactance = by_reactance(n)
        z = {
            (cls, name): x if reactance[bus0] else r
            for cls, names in there.items()
            for name, bus0, x, r in n.c[cls]
            .static.loc[names, ["bus0", "x_pu_eff", "r_pu_eff"]]
            .itertuples()
        }
        # As PyPSA: a transformer without a size has no finite impedance, and closes no ring.
        if law is not None:
            sized = built_rings.candidates(n, sns, multi) if law.bound else []
            ends = {b: e for b, e in ends.items() if b not in sized}
        ends = {b: e for b, e in ends.items() if np.isfinite(z[b])}
        if not ends:
            continue
        dead = np.column_stack([nothing[c][name].to_numpy()[at] for c, name in ends])
        sets, which = np.unique(dead, axis=0, return_inverse=True)
        which = np.ravel(which)
        for k, shut in enumerate(sets):
            left = {b: e for b, e, off in zip(ends, ends.values(), shut) if not off}
            for i, ring in enumerate(rings(left)):
                terms = [(b, sign * z[b] * 1e5) for b, sign in ring.items()]
                rows.append((at[which == k], i, terms))
    if not rows:
        return None
    size = (
        len(sns),
        max(i for _h, i, _t in rows) + 1,
        max(len(t) for _h, _i, t in rows),
    )
    # Around a plan's sizes each candidate has a second term, the tangent in its size (`built_rings`).
    tangent = law.flows if law is not None and law.flows is not None else {}
    width = size[2]
    size = (*size[:2], width * 2 if tangent else width)
    names, factors = np.full(size, -1), np.full(size, np.nan)
    right = np.zeros(size[:2])
    for hours, i, terms in rows:
        for k, ((cls, name), factor) in enumerate(terms):
            names[hours, i, k] = label[cls][hours, column[cls].get_loc(name)]
            factors[hours, i, k] = factor
            if (cls, name) in tangent:
                held = factor * tangent[cls, name][hours]
                names[hours, i, width + k] = int(
                    m[f"{cls}-s_nom"].labels.sel(name=name)
                )
                factors[hours, i, width + k] = -held / law.sizes[cls, name]
                right[hours, i] -= held
    some = next(iter(column))
    coords = {
        "snapshot": flows[some].coords["snapshot"],
        "cycle": np.arange(size[1]),
    }
    dims = ("snapshot", "cycle", "_term")
    lhs = LinearExpression(
        xr.Dataset({"coeffs": (dims, factors), "vars": (dims, names)}, coords=coords), m
    )
    mask = xr.DataArray(
        (names >= 0).any(axis=2), dims=("snapshot", "cycle"), coords=coords
    )
    rhs = xr.DataArray(right, dims=dims[:2], coords=coords) if tangent else 0.0
    m.add_constraints(lhs, "=", rhs, name=rows_name, mask=mask)
    return None


def shut_by_the_hour(n, sns: pd.Index) -> list[Branch]:
    """The branches of rings that can carry nothing in some of ``sns`` and something in others. N-1 has one
    outage factor per pair of branches for all hours, so it would get wrong ones there."""
    ringed = in_a_ring(n, sns)
    if not ringed:
        return []
    nothing = carries_nothing(n, sns)
    return sorted(b for b in ringed if not nothing[b[0]][b[1]].all())


def named(branches, detail=lambda _branch: "") -> str:
    """“ab” with its class and ``detail``, five at most, then how many more."""
    listed = [f"{cls.lower()} “{name}”{detail((cls, name))}" for cls, name in branches]
    more = f" and {len(listed) - 5} more" if len(listed) > 5 else ""
    return ", ".join(listed[:5]) + more


def hourly_opening_text(names: list[Branch]) -> str:
    one = len(names) == 1
    return (
        f"N-1 security can't run while {named(names)} can carry power in some hours only: "
        f"{'its' if one else 'their'} hourly series “Usable share of rating” is 0 in the others. After an outage "
        "the power would split differently from hour to hour. Change the series so that it is above 0 in every "
        "hour, or 0 in every hour. Or switch N-1 security off under What the Run computes."
    )


def opening_text(n, sns: pd.Index) -> str | None:
    """For the run's log: which branches the solve leaves out of their ring, and in how many snapshots."""
    out = in_a_ring(n, sns)
    if not out:
        return None
    count = named(
        sorted(out), lambda b: f" in {int(out[b].sum())} of {len(sns)} snapshots"
    )
    return f"Left out of their ring while they can carry nothing: {count}."


def by_opening(n, sns: pd.Index) -> list[tuple[pd.Index, list[Branch]]]:
    """``sns`` in groups with the same shut branches, the group with the fewest last. A switched-off branch is in
    no flow anyway, so it isn't listed."""
    if n.has_scenarios or not _any_shut(n):
        return [(sns, [])]
    nothing = pd.concat(
        {
            cls: shut & n.c[cls].static["active"].astype(bool)
            for cls, shut in carries_nothing(n, sns).items()
        },
        axis=1,
    )
    sets, which = np.unique(nothing.to_numpy(dtype=bool), axis=0, return_inverse=True)
    which = np.ravel(which)
    order = sorted(range(len(sets)), key=lambda k: -sets[k].sum())
    return [(sns[which == k], list(nothing.columns[sets[k]])) for k in order]


def install() -> None:
    """Once per process. Every module that solves calls it at import."""
    from pypsa.optimization import optimize

    own = optimize.define_kirchhoff_voltage_constraints
    if own is not define_voltage_law:
        define_voltage_law.pypsa_original = own
        optimize.define_kirchhoff_voltage_constraints = define_voltage_law
