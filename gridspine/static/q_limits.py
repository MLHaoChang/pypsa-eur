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
A machine without a stated limit is not limited, and neither is its node; it is
named. 0/0 is a limit: the machine gives none.

The slack obeys the same two rules, with the machines on its node, but it cannot
become a fixed injection: its angle stays the reference and its active power
balances the grid. ``hold_slack`` therefore looks for the slack voltage at which
it gives just its limit. With slacks on more than one node this search is not
done: a case with one of them beyond its limits is not solved.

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
#: The search for the slack's voltage: its usual and largest step, the step it gives up at where there is no
#: solution, how far it goes, and the load flows it may take.
SLACK_STEP_PU, SLACK_MAX_STEP_PU, SLACK_MIN_STEP_PU = 0.01, 0.05, 5e-4
SLACK_RANGE_PU, SLACK_ROUNDS = 0.3, 60

#: The caller's words for a case ``solve`` returns None for.
NO_SOLUTION = "found no solution with every generator within its reactive power limits"

LEDGER = (
    "generator reactive limits: every load flow of the N-1 and N-2 screens, the connection check, the "
    "capacity search and the planning screen keeps each machine within min_q_mvar and max_q_mvar; a machine "
    "at a limit no longer holds its voltage, and holds it again when it could with less "
    f"(beyond a limit: more than {Q_TOL_MVAR:g} Mvar; case not solved when this does not settle)",
    "generator reactive limits: the slack, with the machines on its bus, gives no more than its limits either: "
    "beyond one its voltage follows; a slack or a machine without a stated limit is not limited; machines on "
    "one bus are judged against the sum of their limits",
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
    slacks: dict = dataclasses.field(
        default_factory=dict
    )  # node -> Node, at their set voltages
    slack_v: float | None = None  # the slack's voltage when it is at a limit, pu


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


def slack_nodes(net) -> dict:
    """``{node: Node}`` of the slacks in service, each with the machines on its node."""
    lo, hi = gen_limits(net)
    node = _groups(net)
    grid = net.ext_grid
    g_lo, g_hi = _column(grid, "min_q_mvar"), _column(grid, "max_q_mvar")
    out = {}
    for k in sorted(_slack_nodes(net, node)):
        ext = [i for i in grid.index[_on(grid)] if node[int(grid.at[i, "bus"])] == k]
        gens = [
            g
            for g in net.gen.index[_on(net.gen)]
            if node[int(net.gen.at[g, "bus"])] == k
        ]
        if (g_lo.loc[ext] > g_hi.loc[ext]).any():
            raise ContractError(
                f"the slack at {net.bus.at[k, 'name']}: the lowest reactive power is above the highest; "
                "correct min_q_mvar and max_q_mvar"
            )
        held = grid["vm_pu"].loc[ext].tolist() + net.gen["vm_pu"].loc[gens].tolist()
        out[k] = Node(
            gens,
            [int(b) for b in [*grid["bus"].loc[ext], *net.gen["bus"].loc[gens]]],
            float(g_lo.loc[ext].fillna(-np.inf).sum() + lo.loc[gens].sum()),
            float(g_hi.loc[ext].fillna(np.inf).sum() + hi.loc[gens].sum()),
            float(held[0]),
        )
    return out


def _slack_q(net, slack: Node) -> float:
    """What the slack ``slack`` gives on a solved ``net``, Mvar."""
    ext = net.ext_grid.index[_on(net.ext_grid) & net.ext_grid["bus"].isin(slack.buses)]
    return float(net.res_ext_grid["q_mvar"].loc[ext].sum()) + float(
        net.res_gen["q_mvar"].loc[slack.gens].sum()
    )


def beyond(node: Node, q: float) -> float | None:
    """The limit of ``node`` that ``q`` is beyond, or None."""
    if q > node.q_max + Q_TOL_MVAR:
        return node.q_max
    return node.q_min if q < node.q_min - Q_TOL_MVAR else None


def hold_slack(at, v, got, target):
    """
    The slack voltage at which the slack gives ``target`` Mvar, as ``(voltage, got)``; None when there is none.

    ``at(voltage, near)`` solves the case with that slack voltage and every machine within its limits, from the
    result ``near``, and returns ``(Mvar the slack gives, ...)`` or None without a solution. ``v`` and ``got``
    are the case solved already. A slack that gives too much lowers its voltage, one that takes too much raises
    it. What it gives can first move the wrong way, while the machines near it are at their limits, so the
    voltage goes on in that direction until the target is passed, to the end of ``SLACK_RANGE_PU`` or of the
    solutions; between the voltages on either side a false-position search finds it.
    """
    off, step, edge, first = got[0] - target, SLACK_STEP_PU, False, v
    way = -np.copysign(1.0, off)
    for _ in range(SLACK_ROUNDS):
        trial = v + way * step
        new = at(trial, got) if abs(trial - first) <= SLACK_RANGE_PU else None
        if new is None:
            edge, step = True, step / 2
            if step < SLACK_MIN_STEP_PU:
                return None
            continue
        moved = new[0] - target
        if moved * off <= 0:
            break
        gain = (abs(off) - abs(moved)) / abs(trial - v)
        v, off, got = trial, moved, new
        if not edge:  # 10 % beyond where a straight line passes the target
            step = (
                min(1.1 * abs(off) / gain, SLACK_MAX_STEP_PU)
                if gain > 0
                else SLACK_STEP_PU
            )
    else:
        return None
    (a, f_a), (b, f_b) = (v, off), (trial, moved)
    for _ in range(SLACK_ROUNDS):
        trial = (a * f_b - b * f_a) / (f_b - f_a)
        new = at(trial, got)
        if new is None:
            return None
        f, got = new[0] - target, new
        if abs(f) <= Q_TOL_MVAR:
            return trial, got
        if f * f_b < 0:
            a, f_a = b, f_b
        else:
            f_a /= 2
        b, f_b = trial, f
    return None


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


def worst(nodes, wrong, q, v) -> dict:
    """
    The one change of ``wrong`` to make when all of them together lead to no solution: the machine furthest
    beyond a limit, or, with none beyond one, the voltage furthest off.
    """
    over = {
        k: q[k] - nodes[k].q_max if side == "max" else nodes[k].q_min - q[k]
        for k, side in wrong.items()
        if side is not None
    }
    k = (
        max(over, key=over.get)
        if over
        else max(wrong, key=lambda k: abs(v[k] - nodes[k].v_set))
    )
    return {k: wrong[k]}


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


def _settle(net, nodes, start, last, options, single=False):
    """
    Solve, fix or release, solve again. A state seen before means the changes chase each other
    and nothing is solved; in 805 outages of the 14, 39 and 118-bus grids none did. ``single``:
    one change a round (``worst``), not all together, which can go too far.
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
        fixed = changed(fixed, worst(nodes, wrong, q, v) if single else wrong)
    return None


def _with_slack(net, nodes, slacks, fixed, last, options, single=False):
    """``_settle`` with the slack within its limits too."""
    if not slacks:
        return _settle(net, nodes, fixed, last, options, single)

    def at(v, near):
        w = net
        if v is not None:
            w = copy.copy(net)
            w.ext_grid, w.gen = net.ext_grid.copy(), net.gen.copy()
            w.ext_grid.loc[w.ext_grid["bus"].isin(slack.buses), "vm_pu"] = v
            w.gen.loc[slack.gens, "vm_pu"] = v
        got = _settle(w, nodes, *near, options, single)
        return None if got is None else (_slack_q(got.net, slack), got)

    slack = next(iter(slacks.values()))
    got = at(None, (fixed, last))
    if got is None:
        return None
    got[1].slacks = slacks
    over = [
        n for n in slacks.values() if beyond(n, _slack_q(got[1].net, n)) is not None
    ]
    if not over:
        return got[1]
    if len(slacks) > 1:
        return None
    limit = beyond(slack, got[0])
    held = hold_slack(
        lambda v, near: at(v, (near[1].fixed, near[1].net.res_bus)),
        slack.v_set,
        got,
        limit,
    )
    if held is None:
        return None
    v, (_q, done) = held
    done.slacks, done.slack_v = slacks, float(v)
    return done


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
    Solve ``net`` in place with every machine and the slack within their limits; None when that has no solution.

    ``near``: a similar case already solved (the base case of an outage). Its
    fixed machines and voltages are the start; when that leads nowhere all
    machines begin free, and at last they are fixed one a round. ``options`` go to pandapower's ``runpp``.
    """
    nodes, slacks = machine_nodes(net), slack_nodes(net)
    done = None
    if near is not None:
        fixed = {k: s for k, s in near.fixed.items() if k in nodes}
        done = _with_slack(net, nodes, slacks, fixed, near.net.res_bus, options)
    for single in (False, True):
        if done is None:
            done = _with_slack(net, nodes, slacks, {}, None, options, single)
    if done is not None:
        _write_back(net, done)
    return done


class OutageCheck:
    """The two rules for an outage that another solver solved with some machines held at a limit."""

    def __init__(self, solved: Solved):
        self.nodes = solved.nodes
        w = solved.net
        self.slacks = solved.slacks
        internal, lookup = w._ppc["internal"], w._pd2ppc_lookups
        #: False when pandapower joined buses or left some out: positions then differ and nothing is judged here
        self.plain = len(internal["V"]) == len(w.bus) and np.array_equal(
            lookup["bus"][w.bus.index], np.arange(len(w.bus))
        )
        if not self.plain:
            return
        self.at = {
            k: int(w.bus.index.get_loc(n.buses[0]))
            for k, n in {**self.nodes, **self.slacks}.items()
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
        for k, n in self.slacks.items():
            self.other[k] = q_bus[self.at[k]] - _slack_q(w, n)

    def start(self, fixed, v=None, slack_v=None) -> np.ndarray:
        """
        The voltages ``v`` (the base case's), each node not in ``fixed`` at its set voltage and the slack at
        ``slack_v`` (its own).
        """
        v = (self.v if v is None else v).copy()
        for k, n in {**self.nodes, **self.slacks}.items():
            if k not in fixed:
                held = slack_v if slack_v is not None and k in self.slacks else n.v_set
                v[self.at[k]] *= held / abs(v[self.at[k]])
        return v

    def given(self, v, out=(), gave=None) -> dict:
        """
        ``{node: Mvar}`` that the machines and the slack give at the bus voltages ``v`` (complex pu, bus-table
        order) of an outage.

        ``out``: ``(table, index)`` of each branch taken out. ``gave``: ``(node, Mvar)`` of a static generator
        that is out: the node's machines give that too now.
        """
        i = self.y @ v
        for b in out:
            row = self.of_branch[b]
            f, t = self.ends[row]
            i[f] -= (self.yf[row] @ v)[0]
            i[t] -= (self.yt[row] @ v)[0]
        q_bus = (v * np.conj(i)).imag * self.base_mva
        q = {k: float(q_bus[pos] - self.other[k]) for k, pos in self.at.items()}
        if gave is not None and gave[0] in q:
            q[gave[0]] += gave[1]
        return q

    def wrong(self, v, fixed, q, without=None) -> dict:
        """
        The nodes that break a rule at the voltages ``v`` and with what they give, ``q`` (``given``).

        ``fixed``: the nodes held at a limit in that solution. ``without``: a node whose only machine is out; it
        holds no voltage, so it is not judged.
        """
        nodes = {k: n for k, n in self.nodes.items() if k != without}
        return _wrong(nodes, fixed, q, self.vm(v))

    def vm(self, v) -> dict:
        """``{node: pu}`` of the machines at the bus voltages ``v``."""
        return {k: abs(v[self.at[k]]) for k in self.nodes}


def no_solution_note(net) -> str:
    """Why ``solve`` found nothing on ``net``, in one line: each machine that would leave its limits without them."""
    said = f"The load flow {NO_SOLUTION}"
    w = copy.copy(net)
    nodes = [
        (", ".join(_named(net, n.gens)), n, None) for n in machine_nodes(net).values()
    ]
    nodes += [
        (f"the slack at {net.bus.at[k, 'name']}", n, n)
        for k, n in slack_nodes(net).items()
    ]
    try:
        pp.runpp(w)
    except pp.LoadflowNotConverged:
        return f"{said}, and none without the limits either"
    low, high = [], []
    for names, n, slack in nodes:
        q = _slack_q(w, n) if slack else float(w.res_gen["q_mvar"].loc[n.gens].sum())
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
    lo, hi = _column(net.gen, "min_q_mvar"), _column(net.gen, "max_q_mvar")
    nodes, slacks = machine_nodes(net), slack_nodes(net)
    judged = sorted(g for n in nodes.values() for g in n.gens)
    unstated = _named(
        net, [g for g in judged if np.isnan(lo.at[g]) or np.isnan(hi.at[g])]
    )
    zero = _named(net, [g for g in judged if lo.at[g] == 0 and hi.at[g] == 0])
    for k, n in slacks.items():
        name = f"the slack at {net.bus.at[k, 'name']}"
        if np.isinf(n.q_min) or np.isinf(n.q_max):
            unstated.append(name)
        elif n.q_min == n.q_max == 0:
            zero.append(name)
    said = []
    if unstated:
        it, its = ("it", "its") if len(unstated) == 1 else ("them", "their")
        said.append(
            f"No reactive power limit is stated for {', '.join(unstated)}, so voltages near {it} may be too good. "
            f"Enter {its} limits in the grid data."
        )
    if zero:
        said.append(
            f"The limits of {', '.join(zero)} are 0 and 0 Mvar, so no reactive power is given. "
            "Check them: some files write 0 for a limit that is not known."
        )
    return " ".join(said)
