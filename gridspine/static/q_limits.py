"""
Load flow in which no machine gives more reactive power than its limits.

A machine that holds its voltage (``net.gen``) does so only while the reactive
power that takes is within ``min_q_mvar`` and ``max_q_mvar``. ``solve`` is the
one load flow of the outage screens, the connection check and the capacity
search with that rule. A result counts when it is consistent:

* a machine that holds its voltage is within its limits;
* a machine at its maximum has a voltage not above its set value (else it
  would hold it with less), one at its minimum not below.

pandapower's own ``enforce_q_lims`` fixes a machine at a limit and never lets
it go again (3.1.2, ``run_newton_raphson_pf``), so its result can break the
second rule. ``solve`` therefore fixes, checks and releases itself, a bounded
number of times; what does not settle is not solved.

``OutageCheck`` applies the same two rules to an outage another solver solved
(lightsim2grid's batch, on a ``model`` that holds some machines at a limit as
fixed injections), from the voltages alone.

Machines on one node (one bus, or buses joined by a closed coupler) share the
node's reactive power, so the node is judged against the sum of their limits.
A machine on the slack's node cannot be told from the slack: it is not limited,
and is named by ``limits_note`` with the slack when what they give together is
beyond what they can. A machine without a stated limit is not limited, and
neither is its node; it is named too. 0/0 is a limit: the machine gives none.

Allowed to import pandapower (``static/``); never pypsa.
"""

import copy
import dataclasses

import numpy as np
import pandapower as pp
import pandas as pd

from gridspine.schema.contracts import ContractError

#: A machine counts as beyond a limit by more than this; at the limit it is within it.
Q_TOL_MVAR = 0.01
#: A fixed machine's voltage counts as on the wrong side of its set value by more than this.
V_TOL_PU = 1e-6
#: Load flows one ``solve`` may take from one start before the case counts as not solved.
MAX_ROUNDS = 30

#: The caller's words for a case ``solve`` returns None for.
NO_SOLUTION = "found no solution with every generator within its reactive power limits"

LEDGER = (
    "generator reactive limits: every load flow of the N-1 and N-2 screens, the connection check, the "
    "capacity search and the planning screen keeps each machine within min_q_mvar and max_q_mvar; a machine "
    "at a limit no longer holds its voltage, and holds it again when it could with less "
    f"(beyond a limit: more than {Q_TOL_MVAR:g} Mvar; case not solved when this does not settle)",
    "generator reactive limits: a machine without a stated limit, the slack and the machines on the slack's "
    "bus are not limited; machines on one bus are judged against the sum of their limits",
)


@dataclasses.dataclass
class Node:
    """The machines on one node that hold its voltage together."""

    gens: list  # net.gen index
    buses: list  # their buses
    q_min: float
    q_max: float
    v_set: float


@dataclasses.dataclass
class Solved:
    """A load flow with limits: ``net`` as solved, each fixed machine as an sgen at its limit."""

    net: object
    fixed: dict  # node -> "max" or "min"
    nodes: dict  # node -> Node


def _on(table) -> pd.Series:
    return table["in_service"].astype(bool)


def _column(table, name) -> pd.Series:
    if name not in table.columns:
        return pd.Series(np.nan, index=table.index)
    return table[name].astype(float)


def _groups(net) -> dict:
    """``{bus: node}``, the lowest bus of those joined by closed bus-bus couplers in service."""
    node = {int(b): int(b) for b in net.bus.index}
    sw = net.switch
    if not len(sw):
        return node

    def find(b):
        while node[b] != b:
            b = node[b]
        return b

    for a, b in (
        sw.loc[(sw["et"] == "b") & sw["closed"].astype(bool), ["bus", "element"]]
        .astype(int)
        .itertuples(index=False)
    ):
        lo, hi = sorted((find(a), find(b)))
        node[hi] = lo
    return {b: find(b) for b in node}


def _slack_nodes(net, node) -> set:
    out = {node[int(b)] for b in net.ext_grid.loc[_on(net.ext_grid), "bus"]}
    if "slack" in net.gen.columns:
        out |= {
            node[int(b)]
            for b in net.gen.loc[
                _on(net.gen) & net.gen["slack"].fillna(False).astype(bool), "bus"
            ]
        }
    return out


def _named(net, gens) -> list:
    return sorted(str(net.gen.at[g, "name"]) for g in gens)


def gen_limits(net) -> tuple:
    """``(lowest, highest)`` reactive power per machine; no stated limit is infinite."""
    lo, hi = _column(net.gen, "min_q_mvar"), _column(net.gen, "max_q_mvar")
    crossed = net.gen.index[_on(net.gen) & (lo > hi)]
    if len(crossed):
        raise ContractError(
            f"generator(s) {_named(net, crossed)}: the lowest reactive power is above the highest; "
            "correct min_q_mvar and max_q_mvar"
        )
    return lo.fillna(-np.inf), hi.fillna(np.inf)


def machine_nodes(net) -> dict:
    """``{node: Node}`` of every machine in service that holds a voltage, those on the slack's node left out."""
    lo, hi = gen_limits(net)
    node = _groups(net)
    slack = _slack_nodes(net, node)
    out = {}
    live = _on(net.bus)
    for g in net.gen.index[_on(net.gen)]:
        b = int(net.gen.at[g, "bus"])
        if node[b] in slack or not live.at[b]:
            continue
        n = out.setdefault(
            node[b], Node([], [], 0.0, 0.0, float(net.gen.at[g, "vm_pu"]))
        )
        n.gens.append(g)
        n.buses.append(b)
        n.q_min += float(lo.at[g])
        n.q_max += float(hi.at[g])
    return out


def model(net, nodes, fixed):
    """``net`` with the machines of each fixed node as sgens at their limit; ``net`` keeps its tables."""
    w = copy.copy(net)
    gens = [g for k in fixed for g in nodes[k].gens]
    if not gens:
        return w
    lo, hi = gen_limits(net)
    w.gen = net.gen.copy()
    w.gen.loc[gens, "in_service"] = False
    w.sgen = net.sgen.copy()
    scale = net.gen["scaling"].astype(float) if "scaling" in net.gen.columns else 1.0
    pp.create_sgens(
        w,
        net.gen.loc[gens, "bus"].astype(int).tolist(),
        p_mw=(net.gen["p_mw"].astype(float) * scale).loc[gens].tolist(),
        q_mvar=[
            float((hi if side == "max" else lo).at[g])
            for k, side in fixed.items()
            for g in nodes[k].gens
        ],
        name=[f"AT_LIMIT:{n}" for n in net.gen.loc[gens, "name"]],
    )
    return w


def _wrong(nodes, fixed, q, v) -> dict:
    """``{node: its new side, or None to let it go}`` for the nodes that break a rule (module docstring)."""
    out = {}
    for k, n in nodes.items():
        side = fixed.get(k)
        if side is None:
            if q[k] > n.q_max + Q_TOL_MVAR:
                out[k] = "max"
            elif q[k] < n.q_min - Q_TOL_MVAR:
                out[k] = "min"
        else:
            off = v[k] - n.v_set if side == "max" else n.v_set - v[k]
            if off > V_TOL_PU:
                out[k] = None
    return out


def changed(fixed, wrong) -> dict:
    """``fixed`` after the changes ``wrong`` asks for."""
    out = {k: s for k, s in fixed.items() if k not in wrong}
    out.update({k: side for k, side in wrong.items() if side is not None})
    return out


def _run(w, last, options) -> bool:
    """
    One load flow of ``w``, from the voltages ``last`` of the round before when there are any.

    With several machines at a limit a flat start can end on the low-voltage
    solution beside the real one (39-bus grid at night: 0.93 pu where 1.17 pu is
    the answer), so the default start is only the second try.
    """
    starts = [options]
    if last is not None:
        starts.insert(
            0,
            {
                **options,
                "init": "auto",
                "init_vm_pu": last["vm_pu"],
                "init_va_degree": last["va_degree"],
            },
        )
    for how in starts:
        try:
            pp.runpp(w, **how)
        except pp.LoadflowNotConverged:
            continue
        return True
    return False


def _settle(net, nodes, start, last, options):
    """
    Solve, fix or release, solve again. A state seen before means the changes chase each other
    and nothing is solved; in 805 outages of the 14, 39 and 118-bus grids none did.
    """
    fixed, seen = dict(start), set()
    for _ in range(MAX_ROUNDS):
        w = model(net, nodes, fixed)
        if not _run(w, last, options):
            return None
        last = w.res_bus
        res = w.res_gen["q_mvar"]
        q = {
            k: float(res.loc[n.gens].sum()) for k, n in nodes.items() if k not in fixed
        }
        v = {k: float(w.res_bus.at[n.buses[0], "vm_pu"]) for k, n in nodes.items()}
        wrong = _wrong(nodes, fixed, q, v)
        if not wrong:
            return Solved(w, fixed, nodes)
        state = frozenset(fixed.items())
        if state in seen:
            return None
        seen.add(state)
        fixed = changed(fixed, wrong)
    return None


def _write_back(net, solved) -> None:
    """The results of ``solved`` in ``net``, whose machines keep their rows: a fixed one gives its limit."""
    w = solved.net
    gens = [g for k in solved.fixed for g in solved.nodes[k].gens]
    res_gen = w.res_gen
    if gens:
        res_gen = res_gen.copy()
        added = w.sgen.index.difference(net.sgen.index)
        for g, s in zip(gens, added):
            b = int(net.gen.at[g, "bus"])
            res_gen.loc[g, ["p_mw", "q_mvar"]] = w.res_sgen.loc[
                s, ["p_mw", "q_mvar"]
            ].to_numpy(dtype=float)
            res_gen.loc[g, ["vm_pu", "va_degree"]] = w.res_bus.loc[
                b, ["vm_pu", "va_degree"]
            ].to_numpy(dtype=float)
    for key in w.keys():
        if key.startswith("res_") or key in (
            "_ppc",
            "_pd2ppc_lookups",
            "converged",
            "_is_elements",
        ):
            net[key] = w[key]
    net["res_gen"] = res_gen
    net["res_sgen"] = w.res_sgen.reindex(net.sgen.index)


def solve(net, near: Solved | None = None, **options) -> Solved | None:
    """
    Solve ``net`` in place with every machine within its limits; None when that has no solution.

    ``near``: a similar case already solved (the base case of an outage). Its
    fixed machines and voltages are the start; when that leads nowhere all
    machines begin free. ``options`` go to pandapower's ``runpp``.
    """
    nodes = machine_nodes(net)
    done = None
    if near is not None:
        fixed = {k: s for k, s in near.fixed.items() if k in nodes}
        done = _settle(net, nodes, fixed, near.net.res_bus, options)
    if done is None:
        done = _settle(net, nodes, {}, None, options)
    if done is not None:
        _write_back(net, done)
    return done


class OutageCheck:
    """The two rules for an outage that another solver solved with some machines held at a limit."""

    def __init__(self, solved: Solved):
        self.nodes = solved.nodes
        w = solved.net
        internal, lookup = w._ppc["internal"], w._pd2ppc_lookups
        #: False when pandapower joined buses or left some out: positions then differ and nothing is judged here
        self.plain = len(internal["V"]) == len(w.bus) and np.array_equal(
            lookup["bus"][w.bus.index], np.arange(len(w.bus))
        )
        if not self.plain:
            return
        self.at = {
            k: int(w.bus.index.get_loc(n.buses[0])) for k, n in self.nodes.items()
        }
        self.base_mva = float(w._ppc["baseMVA"])
        self.y, self.yf, self.yt = (internal[k].tocsr() for k in ("Ybus", "Yf", "Yt"))
        self.ends = internal["branch"][:, [0, 1]].real.astype(int)
        self.of_branch = {}
        live = np.flatnonzero(internal["branch_is"])
        for etype, (a, _b) in lookup["branch"].items():
            for pos, idx in enumerate(w[etype].index):
                hit = np.flatnonzero(live == a + pos)
                if len(hit):
                    self.of_branch[(etype, idx)] = int(hit[0])
        v = self.v = internal["V"]
        q_bus = (v * np.conj(self.y @ v)).imag * self.base_mva
        # what a bus gives apart from its machines: the same in every outage
        self.other = {}
        for k, n in self.nodes.items():
            side = solved.fixed.get(k)
            own = {"max": n.q_max, "min": n.q_min}.get(side)
            if own is None:
                own = float(w.res_gen["q_mvar"].loc[n.gens].sum())
            self.other[k] = q_bus[self.at[k]] - own

    def start(self, fixed) -> np.ndarray:
        """The base case's voltages, each node not in ``fixed`` at its set voltage."""
        v = self.v.copy()
        for k, n in self.nodes.items():
            if k not in fixed:
                v[self.at[k]] *= n.v_set / abs(v[self.at[k]])
        return v

    def wrong(self, v, fixed, out=(), without=None, gave=None) -> dict:
        """
        The nodes that break a rule at the bus voltages ``v`` (complex pu, bus-table order) of an outage.

        ``fixed``: the nodes held at a limit in that solution. ``out``: ``(table, index)`` of each branch taken
        out. ``without``: a node whose only machine is out; it holds no voltage, so it is not judged.
        ``gave``: ``(node, Mvar)`` of a static generator that is out: the node's machines give that too now.
        """
        i = self.y @ v
        for b in out:
            row = self.of_branch[b]
            f, t = self.ends[row]
            i[f] -= (self.yf[row] @ v)[0]
            i[t] -= (self.yt[row] @ v)[0]
        q_bus = (v * np.conj(i)).imag * self.base_mva
        nodes = {k: n for k, n in self.nodes.items() if k != without}
        q = {k: q_bus[self.at[k]] - self.other[k] for k in nodes}
        if gave is not None and gave[0] in q:
            q[gave[0]] += gave[1]
        vm = {k: abs(v[self.at[k]]) for k in nodes}
        return _wrong(nodes, fixed, q, vm)


def no_solution_note(net) -> str:
    """Why ``solve`` found nothing on ``net``, in one line: each machine that would leave its limits without them."""
    said = f"The load flow {NO_SOLUTION}"
    w, nodes = copy.copy(net), machine_nodes(net)
    try:
        pp.runpp(w)
    except pp.LoadflowNotConverged:
        return f"{said}, and none without the limits either"
    low, high = [], []
    for n in nodes.values():
        q, names = (
            float(w.res_gen["q_mvar"].loc[n.gens].sum()),
            ", ".join(_named(net, n.gens)),
        )
        if q < n.q_min - Q_TOL_MVAR:
            low.append(f"{names} (at least {n.q_min:.0f} Mvar, needed {q:.0f})")
        elif q > n.q_max + Q_TOL_MVAR:
            high.append(f"{names} (at most {n.q_max:.0f} Mvar, needed {q:.0f})")
    if low:
        said += f". Must give more than the grid needs: {'; '.join(low)}"
    if high:
        said += f". Cannot give what the grid needs: {'; '.join(high)}"
    return f"{said}. Check these limits." if low or high else said


def limits_note(net) -> str:
    """What the limits leave open on a solved ``net``, in full sentences; empty when nothing."""
    on = _on(net.gen)
    lo, hi = _column(net.gen, "min_q_mvar"), _column(net.gen, "max_q_mvar")
    node = _groups(net)
    slack = _slack_nodes(net, node)
    at_slack = net.gen["bus"].map(lambda b: node[int(b)] in slack).astype(bool)
    said = []
    open_ended = net.gen.index[on & ~at_slack & (lo.isna() | hi.isna())]
    if len(open_ended):
        said.append(
            f"No reactive power limit is stated for {', '.join(_named(net, open_ended))}, "
            "so voltages near it may be too good. Enter its limits in the grid data."
            if len(open_ended) == 1
            else f"No reactive power limit is stated for {', '.join(_named(net, open_ended))}, "
            "so voltages near them may be too good. Enter their limits in the grid data."
        )
    zero = net.gen.index[on & ~at_slack & (lo == 0) & (hi == 0)]
    if len(zero):
        said.append(
            f"The limits of {', '.join(_named(net, zero))} are 0 and 0 Mvar, so no reactive power is given. "
            "Check them: some files write 0 for a limit that is not known."
        )
    said += _slack_note(net, node, slack, on & at_slack, lo, hi)
    return " ".join(said)


def _slack_note(net, node, slack, at_slack, lo, hi) -> list:
    """The slack's reactive power against its own limits, with the machines on its node."""
    out = []
    grid = net.ext_grid
    g_lo, g_hi = _column(grid, "min_q_mvar"), _column(grid, "max_q_mvar")
    for k in sorted(slack):
        ext = [
            i
            for i in grid.index
            if bool(grid.at[i, "in_service"]) and node[int(grid.at[i, "bus"])] == k
        ]
        gens = [
            g for g in net.gen.index[at_slack] if node[int(net.gen.at[g, "bus"])] == k
        ]
        q = float(net.res_ext_grid["q_mvar"].loc[ext].sum()) + float(
            net.res_gen["q_mvar"].loc[gens].sum()
        )
        q_lo = float(g_lo.loc[ext].sum(skipna=False)) + float(
            lo.loc[gens].sum(skipna=False)
        )
        q_hi = float(g_hi.loc[ext].sum(skipna=False)) + float(
            hi.loc[gens].sum(skipna=False)
        )
        bus = str(net.bus.at[k, "name"])
        so = "so the real voltages can differ. Check its limit or the reactive power of the generators near it."
        if q > q_hi + Q_TOL_MVAR:
            out.append(
                f"The slack at {bus} gives {q:.0f} Mvar, more than its limit of {q_hi:.0f}, {so}"
            )
        elif q < q_lo - Q_TOL_MVAR:
            out.append(
                f"The slack at {bus} takes {-q:.0f} Mvar, more than its limit of {-q_lo:.0f}, {so}"
            )
    return out
