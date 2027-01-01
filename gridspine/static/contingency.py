"""Stage 2: full AC N-1 screening of a snapshot-applied net.

Branch outages run through lightsim2grid's ``ContingencyAnalysisCPP`` on a
GridModel built from the pandapower net — one batched solve for every branch,
matching pandapower to 1e-10 in |V| on the connected cases (probed). Unit
outages run through pandapower on a copy, because a generator is not a branch
id and its lost MW has to land on the slack. Both paths report ONE loading
definition, ``branch_loading_pct``: the larger current of the two ends over
its own winding's rating, as pandapower's ``loading_percent``. lightsim2grid's
batch returns the from/HV side only, so the other end comes from the outage's
own voltages and the branch admittances (``_end_currents``).

ISLANDED is a topology fact, not a solver failure. When an outage splits the
grid lightsim2grid reports ``is_grid_connected_after_contingency == 0`` and
all-zero voltages; it does not solve the surviving island. Such a row is
``islanded=True, converged=False`` with the sentinel severity — never a
missing row — and the flag exists because these outages are identical in
every hour (11 of case39's 46: nine radial generator connections and two that
cut off the BUS_19/BUS_20 pocket) and a ranking that could not tell them from
a divergence would carry them as a constant floor.

Severity is defined ONCE, here, and the report quotes it:

    severity = sum over branches of max(0, loading/100 - 1)
             + sum over buses of max(0, (V_MIN - V)/0.1, (V - V_MAX)/0.1)

Dimensionless, zero without violations, monotone in overload depth and in
voltage excursion. Non-convergence and islanding take ``NON_CONVERGED_SEVERITY``.

THE stage-order guard: the net must already carry the hour — loads, every gen
setpoint, every RES output matching the tables — or the screen refuses. It
checks; it does not apply. A screen of case39's native peak labelled as some
other hour is the increment-1 defect in a new file.

The caller's net is never mutated: everything happens on a deep copy.

Allowed to import pandapower and lightsim2grid (``static/``); never pypsa.
"""
import copy

import numpy as np
import pandapower as pp
import pandas as pd
from lightsim2grid.contingencyAnalysis import ContingencyAnalysisCPP
from lightsim2grid.gridmodel import init_from_pandapower
from pandapower.pypower.idx_brch import F_BUS, T_BUS
from pandapower.pypower.idx_bus import BASE_KV
from pandapower.pypower.makeYbus import branch_vectors
from pandapower.topology import unsupplied_buses

from gridspine.schema.contingency import (
    NON_CONVERGED_SEVERITY,
    validate_contingency_results,
    validate_contingency_set,
)
from gridspine.schema.contracts import ContractError
from gridspine.schema.dispatch import validate_dispatch, validate_loads
from gridspine.static import q_limits as QL
from gridspine.static import series_caps as SC
from gridspine.static.contingency_set import take_out
from gridspine.static.loadflow import apply_snapshot, branch_keys, check_net_carries_hour
from gridspine.static.lodf import dc_base, dc_loading_pct, n2_dc_flows

class BaseCaseNotConverged(ContractError):
    """The hour's own load flow does not converge, so there is nothing to screen.
    A ContractError to the screen; the year pass (`n1_severity_ac`) catches this
    one and records a NaN, because one bad hour must not lose the year."""


V_MIN_PU = 0.9
V_MAX_PU = 1.1
V_BAND_PU = 0.1          # one excursion unit = 0.1 pu beyond a limit
LOADING_MAX_PCT = 100.0

_LS2G_MAX_ITER = 20
_LS2G_TOL = 1e-8
#: How far the from/HV-side current of ``_end_currents`` may lie from the solver's: relative, plus kA.
_END_REL, _END_KA = 1e-3, 1e-5

N1_LEDGER = (
    *QL.LEDGER,
    "N-1 branch outages solved by lightsim2grid ContingencyAnalysisCPP on a "
    "GridModel from the pandapower net, initialised at the base-case voltages; "
    "unit outages solved on the same GridModel (deactivate, ac_pf from the "
    "base-case voltages, reactivate) with the lost MW picked up by the slack; "
    "pandapower is the oracle both paths are held to in the tests (1e-6 pu / "
    "1e-6 rel loading, all-on and decommitted grids)",
    "n1_severity_ac: per hour, the worst converged non-islanded N-1 row's "
    "severity from this screen — the number max_n1_severity ranks on (F2); "
    "a base case that does not converge is a NaN, reported by the driver",
    "the GridModel re-applies gen.in_service and sgen.in_service after "
    "init_from_pandapower: lightsim2grid 0.10.1's ext_grid slack adder "
    "re-initialises the generator container and drops the flags, which left "
    "every decommitted unit as a live PV bus in the branch and N-2 solves "
    "(found on the v3 year; hour 1803 base case 0.14 pu off); status vectors "
    "are checked against the net on every build",
    "branch loading is the larger current of the two ends over the rating (lines: i / "
    "(max_i_ka x df x parallel); transformers: each winding's i x sqrt(3) x its vn / "
    "(sn_mva x df x parallel)), as pandapower's loading_percent; lightsim2grid returns the "
    "from/HV side only, so the other end is computed from the outage's voltages and the "
    "branch admittances, which must also give the solver's from/HV current",
    "an outage that splits the grid is ISLANDED: recorded converged=False with "
    "the sentinel severity, the surviving island is not solved; on case39 that "
    "is 11 of 46 branch outages in every hour",
    f"violations: branch loading > {LOADING_MAX_PCT:g} %, bus voltage outside "
    f"[{V_MIN_PU}, {V_MAX_PU}] pu (assumed limits for the 39-bus case)",
    "severity = sum max(0, loading/100 - 1) + sum max(0, (Vmin - V)/0.1, "
    "(V - Vmax)/0.1); non-convergence and islanding carry NON_CONVERGED_SEVERITY",
    "shunts enter lightsim2grid at their present step (p and q times step, carried at "
    "step 1): lightsim2grid 0.10.1 ignores pandapower's shunt step, so a switched-off "
    "campus bank was solved with one full step in until this was corrected",
    "a transformer rated off its LV bus's kV enters lightsim2grid at the bus's kV with an "
    "equal LV ratio tap (lightsim2grid 0.10.1 ignores the rating: 0.05 pu on a campus); "
    "an off-nominal HV rating, or an off-nominal rating with a tap, is refused",
    "a three-winding transformer is refused by name (lightsim2grid 0.10.1 does not solve one)",
    "a series capacitor is solved as a line of its own -Xc; its N-1 is its "
    "bypass, solved by a pandapower AC run, never an opening; it is NOT loading-judged: "
    "the campus input carries no series-capacitor current rating",
    "a net with a closed bus-bus switch is refused: lightsim2grid 0.10.1 drops bus couplers",
)


def branch_loading_pct(net, i_from_ka, i_hv_ka, i_to_ka, i_lv_ka) -> np.ndarray:
    """Loading in percent, lines then transformers, in table order: the larger
    current of the two ends, a transformer's each against its own winding's rating."""
    line, trafo = net.line, net.trafo
    l_df = line["df"].values if "df" in line.columns else 1.0
    l_par = line["parallel"].values if "parallel" in line.columns else 1.0
    i_line = np.fmax(np.asarray(i_from_ka, dtype=float), np.asarray(i_to_ka, dtype=float))
    line_pct = i_line / (line["max_i_ka"].values * l_df * l_par) * 100.0
    t_df = trafo["df"].values if "df" in trafo.columns else 1.0
    t_par = trafo["parallel"].values if "parallel" in trafo.columns else 1.0
    s_mva = np.sqrt(3.0) * np.fmax(np.asarray(i_hv_ka, dtype=float) * trafo["vn_hv_kv"].values,
                                   np.asarray(i_lv_ka, dtype=float) * trafo["vn_lv_kv"].values)
    trafo_pct = s_mva / (trafo["sn_mva"].values * t_df * t_par) * 100.0
    return np.concatenate([line_pct, trafo_pct])


def solved_loading_pct(net) -> np.ndarray:
    """``branch_loading_pct`` of a net pandapower has solved."""
    line, trafo = net.res_line, net.res_trafo
    return branch_loading_pct(net, line["i_from_ka"].values, trafo["i_hv_ka"].values,
                              line["i_to_ka"].values, trafo["i_lv_ka"].values)


def _end_currents(work, v):
    """``(from/HV, to/LV)`` current in kA of every line, then every transformer,
    of the solved net ``work`` at the complex bus voltages ``v`` (pu, bus-table
    order), from the branch admittances pandapower solved with."""
    ppc, lookup = work._ppc, work._pd2ppc_lookups
    spans = [range(*lookup["branch"][t]) for t in ("line", "trafo") if t in lookup["branch"]]
    branch = ppc["branch"][[k for span in spans for k in span]]
    f, t = branch[:, F_BUS].real.astype(int), branch[:, T_BUS].real.astype(int)
    v_ppc = np.full(len(ppc["bus"]), np.nan, dtype=complex)
    v_ppc[lookup["bus"][work.bus.index]] = v
    ytt, yff, yft, ytf = branch_vectors(branch, len(branch))[:4]
    i_base = float(ppc["baseMVA"]) / (np.sqrt(3.0) * ppc["bus"][:, BASE_KV].real)
    with np.errstate(invalid="ignore"):
        return (np.abs(yff * v_ppc[f] + yft * v_ppc[t]) * i_base[f],
                np.abs(ytf * v_ppc[f] + ytt * v_ppc[t]) * i_base[t])


def severity(loading_pct, vm_pu) -> float:
    ld = np.asarray(loading_pct, dtype=float)
    vm = np.asarray(vm_pu, dtype=float)
    over = np.clip(ld / LOADING_MAX_PCT - 1.0, 0.0, None)
    low = np.clip((V_MIN_PU - vm) / V_BAND_PU, 0.0, None)
    high = np.clip((vm - V_MAX_PU) / V_BAND_PU, 0.0, None)
    return float(np.nansum(over) + np.nansum(low) + np.nansum(high))


def _n_violations(loading_pct, vm_pu) -> int:
    ld = np.asarray(loading_pct, dtype=float)
    vm = np.asarray(vm_pu, dtype=float)
    return int(np.nansum(ld > LOADING_MAX_PCT) + np.nansum((vm < V_MIN_PU) | (vm > V_MAX_PU)))



def _label(kind, i, n) -> str:
    """An element's name, or ``"<kind> <index>"`` when it has none."""
    return str(n) if isinstance(n, str) and n.strip() else f"{kind} {i}"


def _off_nominal(work):
    """Transformer index -> LV ratio tap (percent) for each one whose LV rating
    differs from its LV bus's kV. One whose HV rating differs, or that has a
    tap already, is refused by name: only an LV-side ratio maps exactly onto a
    lightsim2grid tap (probed: HV-side off by 1.9e-3 pu). Known edge:
    ``ingest/campus.build_campus`` can build both refused shapes (a rating
    within its winding tolerance of the bus kV, with or without a tap), but no
    production caller sends a campus transformer net here today; an exact
    mapping is GC-01l."""
    tr = work.trafo
    if tr.empty:
        return {}
    vn = work.bus["vn_kv"].astype(float)
    lv = tr["vn_lv_kv"].astype(float).to_numpy() / vn.loc[tr["lv_bus"]].to_numpy()
    hv = tr["vn_hv_kv"].astype(float).to_numpy() / vn.loc[tr["hv_bus"]].to_numpy()
    tapped = tr["tap_pos"].notna().to_numpy() if "tap_pos" in tr.columns else np.zeros(len(tr), dtype=bool)
    refused = [
        _label("trafo", i, n)
        for k, (i, n) in enumerate(tr["name"].items())
        if hv[k] != 1.0 or (tapped[k] and lv[k] != 1.0)
    ]
    if refused:
        raise ContractError(
            f"AC contingency screen (lightsim2grid): transformer(s) {sorted(refused)} have an off-nominal "
            "HV rating, or an off-nominal rating and a tap; lightsim2grid 0.10.1 ignores the rating, and "
            "only an untapped off-nominal LV rating is carried as a tap here"
        )
    return {i: (r - 1.0) * 100.0 for i, r in zip(tr.index, lv) if r != 1.0}


def _lightsim_copy(work):
    """``work`` as lightsim2grid 0.10.1 must see it to solve what runpp solves.

    - Each shunt carries its power at its present step, at step 1: pandapower
      3 injects ``step x (p_mw + j q_mvar)``, lightsim2grid ignores the step,
      so a campus bank (built at step 0) was solved with one full step in.
    - A transformer rated off its LV bus's kV (campus 110/21 kV onto 20 kV)
      is rated at the bus's kV with an LV ratio tap of the same ratio:
      lightsim2grid ignores the rating (0.05 pu on a campus).
    A deep copy when either applies, so the caller's net is untouched;
    ``work`` itself otherwise."""
    sh = work.shunt
    step = sh["step"].astype(float) if "step" in sh.columns else pd.Series(1.0, index=sh.index)
    taps = _off_nominal(work)
    if (step == 1.0).all() and not taps:
        return work
    out = copy.deepcopy(work)
    out.shunt["p_mw"] = sh["p_mw"].astype(float) * step
    out.shunt["q_mvar"] = sh["q_mvar"].astype(float) * step
    out.shunt["step"] = 1
    for i, pct in taps.items():
        out.trafo.at[i, "vn_lv_kv"] = float(work.bus.at[work.trafo.at[i, "lv_bus"], "vn_kv"])
        out.trafo.at[i, "tap_side"] = "lv"
        out.trafo.at[i, "tap_neutral"] = 0
        out.trafo.at[i, "tap_pos"] = 1
        out.trafo.at[i, "tap_step_percent"] = pct
        out.trafo.at[i, "tap_step_degree"] = 0.0
        out.trafo.at[i, "tap_changer_type"] = "Ratio"
    return out


def _refuse_bus_couplers(work) -> None:
    """lightsim2grid 0.10.1's ``init_from_pandapower`` drops every bus-bus
    switch: a closed one (a bus coupler, a series capacitor's bypass) would
    leave its buses unjoined and every flow wrong, silently (probed: 0.07 pu on
    a four-bus ring). Refuse such a net, naming the switches."""
    sw = work.switch
    closed = sw[(sw["et"] == "b") & sw["closed"].astype(bool)]
    if not closed.empty:
        names = sorted(str(n) if isinstance(n, str) and n.strip() else f"switch {i}" for i, n in closed["name"].items())
        raise ContractError(
            f"AC contingency screen (lightsim2grid): closed bus-bus switch(es) {names}; the contingency "
            "screen can't model bus couplers yet (lightsim2grid drops them), so open them or fuse their buses"
        )


def _with_caps_as_lines(work):
    """``work`` with each series capacitor (live and dead, GC-01f) also as a
    line of its own -Xc, appended after ``net.line`` in impedance order, and
    its impedance row dropped: lightsim2grid takes no ``net.impedance`` row. ``work``
    itself when it has none. Ids then run lines, capacitors, transformers;
    ``ls2g_order`` maps them to ``branch_keys``."""
    caps = SC.series_caps(work, live_only=False)
    if caps.empty:
        return work
    ls_net = copy.deepcopy(work)
    vn = work.bus["vn_kv"].astype(float)
    for i, sc in caps.iterrows():
        a, b = int(sc["from_bus"]), int(sc["to_bus"])
        r, x = SC.checked_pu(sc, vn, f"AC contingency screen: series capacitor {sc['name']}")
        z_base = float(vn[a]) ** 2 / float(sc["sn_mva"])
        pp.create_line_from_parameters(
            ls_net, a, b, length_km=1.0, r_ohm_per_km=r * z_base, x_ohm_per_km=x * z_base,
            c_nf_per_km=0.0, max_i_ka=float("nan"), name=str(sc["name"]),
            in_service=bool(sc["in_service"]),
        )
    ls_net.impedance = ls_net.impedance.drop(index=caps.index)  # it refuses even a dead impedance row
    return ls_net


def ls2g_order(work) -> np.ndarray:
    """The lightsim2grid branch id of each ``branch_keys`` position.

    ``branch_keys`` lists lines, transformers, then series capacitors;
    the GridModel ``gridmodel_for`` builds holds lines, the capacitors as
    lines, then transformers. Every lightsim2grid flow row is read through
    this order (``_keyed``)."""
    nl, nt = len(work.line), len(work.trafo)
    nc = len(SC.series_caps(work, live_only=False))
    return np.concatenate([np.arange(nl), nl + nc + np.arange(nt), nl + np.arange(nc)]).astype(int)


def _keyed_loading(work, keyed_amps, v, out=()) -> np.ndarray:
    """Loading, lines then transformers, of an outage's flow row in
    ``branch_keys`` order and its complex bus voltages ``v``; ``out`` are the
    positions taken out, never a series capacitor. Series capacitors come last in the keys and are not
    loading-judged: the campus input carries no capacitor current rating (LEDGER).

    The flow row holds the from/HV side; ``_end_currents`` gives both ends, and
    is refused when its from/HV side is not the solver's."""
    nl, nt = len(work.line), len(work.trafo)
    near = np.asarray(keyed_amps, dtype=float)[:nl + nt]
    own, far = _end_currents(work, v)
    own[list(out)] = far[list(out)] = 0.0
    off = np.abs(own - near) > _END_REL * np.abs(near) + _END_KA
    if off.any():
        keys = branch_keys(work)
        names = [f"{k.from_bus}-{k.to_bus}-{k.ckt}" for k in keys.itertuples(index=False)]
        raise ContractError(
            "AC contingency screen: the branch admittances do not reproduce the solver's current on "
            f"{[names[k] for k in np.flatnonzero(off)]}, so the other end cannot be judged"
        )
    return branch_loading_pct(work, near[:nl], near[nl:], far[:nl], far[nl:])


def gridmodel_for(work):
    """The one place a lightsim2grid GridModel is built from a solved pandapower net.

    lightsim2grid 0.10.1's `init_from_pandapower` applies `gen.in_service`, then
    — when the slack comes from `ext_grid` — its slack adder calls
    `init_generators` again over every pandapower gen plus the slack and never
    re-applies the flags: every out-of-service generator comes back as a live PV
    bus holding its setpoint. `sgen` is not re-initialised and keeps its flags.
    Re-apply both here and refuse a model whose status vectors disagree with the
    net, so the ranking, the screen and the prune measurement all solve the grid
    pandapower solved.
    """
    _refuse_bus_couplers(work)
    if len(work.trafo3w):
        names = sorted(_label("trafo3w", i, n) for i, n in work.trafo3w["name"].items())
        raise ContractError(
            f"AC contingency screen (lightsim2grid): three-winding transformer(s) {names}; "
            "lightsim2grid 0.10.1 does not solve one"
        )
    gm = init_from_pandapower(_lightsim_copy(_with_caps_as_lines(work)))
    for i, on in enumerate(work.gen["in_service"].values):
        if not bool(on):
            gm.deactivate_gen(i)
    sgen = getattr(work, "sgen", None)
    if sgen is not None:
        for i, on in enumerate(sgen["in_service"].values):
            if not bool(on):
                gm.deactivate_sgen(i)
    n_gen = len(work.gen)
    gen_status = np.asarray(gm.get_gen_status(), dtype=bool)
    want = work.gen["in_service"].to_numpy(dtype=bool)
    if len(gen_status) < n_gen or not np.array_equal(gen_status[:n_gen], want) or not gen_status[n_gen:].all():
        raise ContractError(
            "lightsim2grid GridModel generator status does not follow pandapower gen.in_service "
            f"(model {gen_status.tolist()}, net {want.tolist()} + slack)"
        )
    if sgen is not None:
        sgen_status = np.asarray(gm.get_sgens_status(), dtype=bool)
        if not np.array_equal(sgen_status, sgen["in_service"].to_numpy(dtype=bool)):
            raise ContractError("lightsim2grid GridModel sgen status does not follow pandapower sgen.in_service")
    return gm

def _row(cid, hour, *, converged, islanded, loading=None, vm=None):
    if not converged:
        return {
            "contingency_id": cid, "hour": hour, "converged": False, "islanded": bool(islanded),
            "max_branch_loading_pct": np.nan, "min_vm_pu": np.nan, "max_vm_pu": np.nan,
            "n_violations": 0, "severity": NON_CONVERGED_SEVERITY,
        }
    return {
        "contingency_id": cid, "hour": hour, "converged": True, "islanded": False,
        "max_branch_loading_pct": float(np.nanmax(loading)),
        "min_vm_pu": float(np.nanmin(vm)), "max_vm_pu": float(np.nanmax(vm)),
        "n_violations": _n_violations(loading, vm), "severity": severity(loading, vm),
    }


def _bypass_outcome(work, eidx):
    """A series capacitor's N-1 (GC-01f): a pandapower AC run of ``work`` with
    it bypassed, as ``_branch_outcomes`` returns it. lightsim2grid's N-1 of the
    line standing in for it would open it, and a bank leaves service through
    its bypass breaker. A bypass joins two buses, so it never islands."""
    net = copy.deepcopy(work)
    take_out(net, "series_cap", eidx)
    return _solved_here(net)


def _solved_here(net, near=None):
    """An outage already applied to ``net``, solved by pandapower with every
    machine within its limits (``q_limits.solve``), as ``_branch_outcomes``
    returns it."""
    if QL.solve(net, near) is None:
        return (False, False, None, None)
    return (True, False, solved_loading_pct(net), net.res_bus["vm_pu"].to_numpy(dtype=float))


def _branch_outcomes(work, gm, v0, branch_rows, volts=None) -> dict:
    """One batched lightsim2grid solve on the shared GridModel. Returns, per
    contingency_id, ``(converged, islanded, loading_pct, vm_pu)`` — the raw
    per-branch loading and per-bus voltage, before any summary. The screen
    reduces these to a severity; the connection-capacity search compares them
    element by element against the base case (``static/capacity.py``).
    A series capacitor's row is its bypass, solved by ``_bypass_outcome``.
    ``volts``, when given, takes the complex bus voltages of each row solved here."""
    keys = branch_keys(work)
    order = ls2g_order(work)
    by_key = {
        (k.from_bus, k.to_bus, k.ckt): (pos, k.element_type, k.element_index)
        for pos, k in enumerate(keys.itertuples(index=False))
    }
    wanted, out = {}, {}
    for r in branch_rows.itertuples(index=False):
        key = (r.from_bus, r.to_bus, str(r.ckt))
        if key not in by_key:
            raise ContractError(
                f"contingency {r.contingency_id} names a branch not on the net: {key}"
            )
        pos, etype, eidx = by_key[key]
        if etype == "series_cap":
            out[r.contingency_id] = _bypass_outcome(work, eidx)
        else:
            wanted[r.contingency_id] = int(order[pos])
    if not wanted:
        return out

    ca = ContingencyAnalysisCPP(gm)
    ca.add_all_n1()   # row k of every result is branch id k; no insertion-order assumption
    ca.compute(v0, _LS2G_MAX_ITER, _LS2G_TOL)
    ca.compute_flows()
    amps = np.asarray(ca.get_flows())
    v = np.asarray(ca.get_voltages())
    connected = np.asarray(ca.is_grid_connected_after_contingency()).astype(bool)

    for cid, k in wanted.items():
        if not connected[k]:
            out[cid] = (False, True, None, None)
            continue
        if abs(amps[k, k]) > 1e-6:
            raise ContractError(
                f"lightsim2grid N-1 row {k} carries current on branch {k}: result rows "
                "are not in branch-id order"
            )
        vm = np.abs(v[k])
        if vm.size == 0 or np.nanmin(vm) <= 0.0:
            out[cid] = (False, False, None, None)
            continue
        gone = np.flatnonzero(order == k)
        out[cid] = (True, False, _keyed_loading(work, amps[k, order], v[k], gone), vm)
        if volts is not None:
            volts[cid] = v[k]
    return out


#: How often the machines at a limit may change for one outage in the batch before pandapower solves it.
_BATCH_ROUNDS = 8


class _LimitedModel:
    """One GridModel for every set of machines at a limit: beside each machine that
    holds a voltage stands a static generator with its output at a limit, and
    ``at`` switches the one or the other on. A build per set cost most of the
    screen's time."""

    def __init__(self, work, nodes):
        self.work, self.nodes = work, nodes
        every = QL.model(work, nodes, dict.fromkeys(nodes, "max"))
        self.first = len(work.sgen)
        self.gens = [g for n in nodes.values() for g in n.gens]
        self.lo, self.hi = QL.gen_limits(work)
        self.net, self.gm = every, gridmodel_for(every)
        self.pos = {g: work.gen.index.get_loc(g) for g in self.gens}
        self.p = dict(zip(self.gens, every.sgen["p_mw"].iloc[self.first:].astype(float)))
        self.share = 1.0
        # the slacks as lightsim2grid numbers them, the ext_grid's after the machines (``_unit_outcomes``)
        self.slacks = {}
        for n in QL.slack_nodes(work).values():
            ids = [work.gen.index.get_loc(g) for g in n.gens]
            ids += [i for i in range(len(work.gen), len(self.gm.get_generators()))
                    if self.gm.get_generators()[i].bus_id in {work.bus.index.get_loc(b) for b in n.buses}]
            self.slacks.update(dict.fromkeys(ids, n.v_set))

    def at(self, fixed: dict):
        """``(net, GridModel)`` with the machines of ``fixed`` at their limit and the others free."""
        self._switch(fixed, None)
        net = copy.copy(self.net)
        net.gen = net.gen.copy()               # a unit outage reads here which machines hold a voltage
        net.gen.loc[self.gens, "in_service"] = [self.side[g] is None for g in self.gens]
        return net, self.gm

    def _switch(self, fixed, slack_v):
        # ``ac_pf`` holds the model's voltage at the slack, the batch the start's
        for i, v_set in self.slacks.items():
            self.gm.change_v_gen(i, v_set if slack_v is None else slack_v)
        side = self.side = {g: fixed.get(k) for k, n in self.nodes.items() for g in n.gens}
        for i, g in enumerate(self.gens):
            pq = self.first + i
            if side[g] is None:
                self.gm.reactivate_gen(self.pos[g])
                self.gm.deactivate_sgen(pq)
                self.gm.change_p_gen(self.pos[g], self.p[g] * self.share)
            else:
                self.gm.deactivate_gen(self.pos[g])
                self.gm.reactivate_sgen(pq)
                self.gm.change_p_sgen(pq, self.p[g] * self.share)
                self.gm.change_q_sgen(pq, float((self.hi if side[g] == "max" else self.lo).at[g]))

    def scale(self, share: float):
        """Every load and every unit at ``share`` of its power; a machine at a limit keeps its reactive power."""
        self.share, gm = share, self.gm
        for table, p, q in (("load", gm.change_p_load, gm.change_q_load), ("sgen", gm.change_p_sgen, gm.change_q_sgen),
                            ("gen", gm.change_p_gen, None)):
            t = self.work[table]
            by = (t["scaling"].astype(float) if "scaling" in t.columns else 1.0) * share
            for i, idx in enumerate(t.index):
                if not t.at[idx, "in_service"] or table == "gen" and idx in self.pos:
                    continue                   # the solver refuses one that is off; ``_switch`` does these machines
                p(i, float((t["p_mw"] * by).at[idx]))
                if q is not None:
                    q(i, float((t["q_mvar"] * by).at[idx]))

    def voltages(self, fixed, slack_v, v0, out, amps=None):
        """The complex bus voltages of one outage as in ``at``, None without a solution: a load flow and nothing
        else, for the search of ``_slack_held``. The slack is at ``slack_v`` (None: its set voltage). ``out``: ``(table, index)`` of each branch and unit taken out.
        ``amps``: a list that takes the current at the first end of each branch, in the order of ``branch_keys``."""
        self._switch(fixed, slack_v)
        does = {"line": (self.gm.deactivate_powerline, self.gm.reactivate_powerline),
                "trafo": (self.gm.deactivate_trafo, self.gm.reactivate_trafo),
                "gen": (self.gm.deactivate_gen, self.gm.reactivate_gen),
                "sgen": (self.gm.deactivate_sgen, self.gm.reactivate_sgen)}
        out = [(t, i) for t, i in out if self.work[t].at[i, "in_service"]]     # one that was off stays off
        for t, i in out:
            does[t][0](self.work[t].index.get_loc(i))
        try:
            v = np.asarray(self.gm.ac_pf(v0, _LS2G_MAX_ITER, _LS2G_TOL))
            if amps is not None and v.size:
                amps += [*np.asarray(self.gm.get_lineor_res()[3])[:len(self.work.line)],  # capacitor lines follow
                         *np.asarray(self.gm.get_trafohv_res()[3])]
        finally:
            for t, i in out:
                does[t][1](self.work[t].index.get_loc(i))
        return v if v.size else None

    def outcome(self, fixed, slack_v, v0, job):
        """``(outcome, complex bus voltages)`` of the outage ``job`` as in ``at``, solved by itself; None without a
        solution. The batch solves the grid without an outage first, and when that has no solution with these
        machines at a limit and this slack voltage it finds none for any outage."""
        gone, lost = job
        amps = []
        v = self.voltages(fixed, slack_v, v0, [*gone, lost] if lost is not None else gone, amps)
        if v is None:
            return None
        rows = [(k.element_type, k.element_index) for k in branch_keys(self.work).itertuples(index=False)]
        out = [rows.index(b) for b in gone]
        return (True, False, _keyed_loading(self.net, amps, v, out), np.abs(v)), v


def _within_limits(work, solved, jobs, batch) -> dict:
    """``{key: (converged, islanded, loading, vm)}`` of the outages ``jobs``, every
    machine within its reactive limits. ``solved`` is ``q_limits.solve`` of ``work``.

    ``jobs``: ``{key: (branches out, unit out or None)}``, each ``(table, index)``.
    ``batch(model, gm, v0, keys)`` solves some of them with lightsim2grid on a model
    that holds a given set of machines at a limit, and returns their outcomes and
    complex voltages. ``v0`` is the base case's voltages with each machine that is
    not at a limit at its set voltage: lightsim2grid holds the start's magnitude.
    The first set is the base case's. An outage whose voltages obey both rules of
    ``q_limits`` is done; for the others the set changes as the rules ask, and
    those with the same set go through the batch together again. One that does not
    converge starts again with every machine free, and then once more with one change
    a round (``q_limits.worst``); then it has no solution.
    What does not settle is solved by ``q_limits.solve``. An outage that cuts the
    grid in two keeps its row. In one that leaves the slack beyond a limit
    ``q_limits.hold_slack`` finds its voltage, with the same model."""
    check = QL.OutageCheck(solved)
    if not check.plain:
        gridmodel_for(solved.net)          # refuses what the screen does not judge, whoever solves it
    out, left, slack, without, seen, starts = {}, [], [], {}, {}, {}
    at_bus = {b: k for k, n in {**solved.nodes, **check.slacks}.items() for b in n.buses}
    gave = {}                              # key -> (node, Mvar) of a static generator lost beside its machines
    todo: dict = {}
    for key, (gone, lost) in jobs.items():
        node = None
        if lost is not None and lost[0] == "gen":
            node = next((k for k, n in solved.nodes.items() if lost[1] in n.gens), None)
        shared = node is not None and len(solved.nodes[node].gens) > 1
        if lost is not None and lost[0] == "gen":
            shared = shared or any(lost[1] in n.gens for n in check.slacks.values())
        if lost is not None and lost[0] == "sgen":
            gave[key] = (at_bus.get(int(work.sgen.at[lost[1], "bus"])), float(work.res_sgen.at[lost[1], "q_mvar"]))
        if not check.plain or shared:
            left.append(key)               # what the machines left on that bus must give has changed
            continue
        without[key], seen[key] = node, set()
        start = frozenset((k, s) for k, s in solved.fixed.items() if k != node)
        todo.setdefault(start, []).append(key)
    models = _LimitedModel(work, solved.nodes) if todo else None
    for _ in range(_BATCH_ROUNDS):
        again: dict = {}
        for fixed, keys in todo.items():
            got, volts = batch(*models.at(dict(fixed)), check.start(dict(fixed)), keys)
            for key in keys:
                if got[key][1]:
                    out[key] = got[key]
                    continue
                if key not in volts and jobs[key][1] is None:      # a unit's outage was solved by itself already
                    alone = models.outcome(dict(fixed), None, check.start(dict(fixed)), jobs[key])
                    if alone is not None:
                        got[key], volts[key] = alone
                if key not in volts:
                    # no solution from there: again with every machine free, then one change a round
                    if starts.get(key, 0) < 2:
                        starts[key] = 2 if not solved.fixed else starts.get(key, 0) + 1
                        seen[key] = set()
                        again.setdefault(frozenset(), []).append(key)
                    else:
                        out[key] = got[key]
                    continue
                seen[key].add(fixed)
                q = check.given(volts[key], jobs[key][0], gave.get(key))
                wrong = check.wrong(volts[key], dict(fixed), q, without[key])
                if not wrong:
                    if any(QL.beyond(n, q[k]) is not None for k, n in check.slacks.items()):
                        slack.append((key, fixed, volts[key], q))
                    else:
                        out[key] = got[key]
                    continue
                if starts.get(key) == 2:
                    wrong = QL.worst(solved.nodes, wrong, q, check.vm(volts[key]))
                then = frozenset(QL.changed(dict(fixed), wrong).items())
                if then in seen[key]:
                    left.append(key)
                else:
                    again.setdefault(then, []).append(key)
        todo = again
    left += [key for keys in todo.values() for key in keys]
    for key, *settled in slack:
        out[key] = _slack_held(check, models, *settled, jobs[key], without[key], gave.get(key))
    for key in left:
        gone, lost = jobs[key]
        net = copy.deepcopy(work)
        if lost is not None:
            net[lost[0]].at[lost[1], "in_service"] = False
        for etype, eidx in gone:
            take_out(net, etype, eidx)
        if unsupplied_buses(net) - unsupplied_buses(work):
            out[key] = (False, True, None, None)
        else:
            out[key] = _solved_here(net, solved)
    return out


class _OneOutage:
    """One outage on the model of a solved base case, with every machine and the slack within their limits."""

    def __init__(self, check, models, job, without=None, gave=None):
        self.check, self.models, self.without, self.gave = check, models, without, gave
        self.gone, lost = job
        self.out = [*self.gone, lost] if lost is not None else self.gone
        (self.slack, self.node), = check.slacks.items()

    def at(self, slack_v, near):
        """``(Mvar of the slack, machines at a limit, voltages)`` with the slack at ``slack_v`` (None: its set
        voltage), from the result ``near``; None without a solution."""
        _q, fixed, v = near
        seen = set()
        while fixed not in seen and len(seen) < QL.MAX_ROUNDS:
            seen.add(fixed)
            v = self.models.voltages(dict(fixed), slack_v, self.check.start(dict(fixed), v, slack_v), self.out)
            if v is None:
                return None
            q = self.check.given(v, self.gone, self.gave)
            wrong = self.check.wrong(v, dict(fixed), q, self.without)
            if not wrong:
                return q[self.slack], fixed, v
            fixed = frozenset(QL.changed(dict(fixed), wrong).items())
        return None

    def held(self, near):
        """``near``, solved at the slack's set voltage, with the slack within its limits: ``(its voltage or None, as
        ``at``)``; None when that has no solution."""
        limit = QL.beyond(self.node, near[0])
        return (None, near) if limit is None else QL.hold_slack(self.at, self.node.v_set, near, limit)


def _slack_held(check, models, fixed, v, q, job, without, gave):
    """The outcome of the outage ``job`` of ``_within_limits`` with the slack at its limit. ``fixed``, ``v`` and
    ``q`` are its solution at the slack's set voltage, where it gives more, or takes more, than it can."""
    held = None
    if len(check.slacks) == 1:
        one = _OneOutage(check, models, job, without, gave)
        held = one.held((q[one.slack], fixed, v))
    if held is None:
        return False, False, None, None
    slack_v, (_q, fixed, v) = held
    return models.outcome(dict(fixed), slack_v, check.start(dict(fixed), v, slack_v), job)[0]


def outage_at_shares(work, solved, outage):
    """``f(share)``: the bus voltages (pu, bus-table order) with ``outage`` (a row of a contingency set) taken out
    of ``work`` and its load and generation at ``share``, None without a solution. ``solved`` is ``q_limits.solve``
    of ``work``. None instead of ``f`` where ``_within_limits`` solves such an outage by itself."""
    unit = outage.element_ids[0]
    job = ([], _unit_index(work)[unit]) if outage.kind == "unit" else (
        [_branch_index(work)[(outage.from_bus, outage.to_bus, str(outage.ckt))]], None)
    check = QL.OutageCheck(solved)
    lost = job[1] and job[1][1] if job[1] and job[1][0] == "gen" else None
    node = next((k for k, n in solved.nodes.items() if lost in n.gens), None)
    if (not check.plain or len(check.slacks) != 1 or [t for t, _i in job[0] if t == "series_cap"]
            or any(lost in n.gens for n in check.slacks.values())
            or node is not None and len(solved.nodes[node].gens) > 1):
        return None
    models = _LimitedModel(work, solved.nodes)
    gave = None
    if job[1] and job[1][0] == "sgen":
        at_bus = {b: k for k, n in {**solved.nodes, **check.slacks}.items() for b in n.buses}
        gave = at_bus.get(int(work.sgen.at[job[1][1], "bus"])), float(work.res_sgen.at[job[1][1], "q_mvar"])
    other = check.other
    starts = [(None, frozenset((k, s) for k, s in solved.fixed.items() if k != node), check.v), (None, frozenset(), check.v)]

    def at_share(share):
        models.scale(share)
        check.other = {k: q * share for k, q in other.items()}
        one = _OneOutage(check, models, job, node, gave and (gave[0], gave[1] * share))
        for near in starts:
            got = one.at(None, near)
            if got is not None:
                held = one.held(got)
                if held is not None:
                    starts[:-1] = [held[1]]    # a share close by starts from here
                    return np.abs(held[1][2])
        return None

    return at_share


def limited_outcomes(work, solved, rows) -> dict:
    """The branch and unit outages ``rows`` of ``work``, which ``q_limits.solve``
    has solved as ``solved``, as ``_branch_outcomes`` returns them, with every
    machine within its reactive limits (``_within_limits``)."""
    branch, unit = _branch_index(work), _unit_index(work)
    out, jobs = {}, {}
    for r in rows.itertuples(index=False):
        if r.kind == "unit":
            uid = r.element_ids[0]
            if uid not in unit:
                raise ContractError(f"contingency {r.contingency_id} names a unit not on the net: {uid}")
            jobs[r.contingency_id] = ([], unit[uid])
            continue
        at = (r.from_bus, r.to_bus, str(r.ckt))
        if at not in branch:
            raise ContractError(f"contingency {r.contingency_id} names a branch not on the net: {at}")
        gone = branch[at]
        if gone[0] == "series_cap":
            out[r.contingency_id] = _bypass_outcome(work, gone[1])
        else:
            jobs[r.contingency_id] = ([gone], None)

    def batch(model, gm, v0, keys):
        some = rows[rows["contingency_id"].isin(keys)]
        is_unit = some["kind"] == "unit"
        volts: dict = {}
        got = _branch_outcomes(model, gm, v0, some[~is_unit], volts)
        got.update(_unit_outcomes(model, gm, v0, some[is_unit], volts))
        return got, volts

    out.update(_within_limits(work, solved, jobs, batch))
    return out


def _branch_index(work) -> dict:
    """``{(from_bus, to_bus, ckt): (table, index)}`` of every branch."""
    return {(k.from_bus, k.to_bus, k.ckt): (k.element_type, k.element_index)
            for k in branch_keys(work).itertuples(index=False)}


def _unit_index(work) -> dict:
    """``{unit name: (table, index)}`` of every machine and static generator."""
    return {work[t].at[i, "name"]: (t, i) for t in ("sgen", "gen") for i in work[t].index}


def unsolved_rows(net, contingencies, hour) -> pd.DataFrame:
    """The rows of an hour whose own load flow has no solution, so no outage of it is
    judged. An outage that cuts the grid in two says so: that is topology."""
    cset = validate_contingency_set(contingencies)
    branch = {f"{f}-{t}-{c}": at for (f, t, c), at in _branch_index(net).items()}
    base = unsupplied_buses(net)
    rows = []
    for r in cset.itertuples(index=False):
        work = copy.copy(net)
        for etype, eidx in (branch[e] for e in r.element_ids if e in branch):
            if etype != "series_cap":                 # its outage is a bypass
                work[etype] = work[etype].copy()
                work[etype].at[eidx, "in_service"] = False
        cut = bool(unsupplied_buses(work) - base)
        rows.append(_row(r.contingency_id, int(hour), converged=False, islanded=cut))
    return validate_contingency_results(pd.DataFrame(rows))


def _as_rows(outcomes: dict, hour) -> dict:
    return {
        cid: _row(cid, hour, converged=conv, islanded=isl, loading=ld, vm=vm)
        for cid, (conv, isl, ld, vm) in outcomes.items()
    }


def _unit_outcomes(work, gm, v0, unit_rows, volts=None) -> dict:
    """Unit outages, as ``_branch_outcomes`` returns them, on the shared
    GridModel: deactivate, solve from the base-case voltages, read the currents,
    reactivate. lightsim2grid ids are the pandapower table positions (gens in
    table order, then the slack it adds from ext_grid; sgens in table order), so
    the mapping is positional and ``gridmodel_for`` has already checked the
    status vectors against the net. A unit that is off in the hour is
    deactivated again (a no-op) and left off. An empty solve is a recorded
    collapse: converged=False, islanded=False (G_BUS_39, ruling 16).
    pandapower remains the oracle in the tests."""
    gen_pos = {work.gen.at[i, "name"]: pos for pos, i in enumerate(work.gen.index)}
    sgen = getattr(work, "sgen", None)
    sgen_pos = {sgen.at[i, "name"]: pos for pos, i in enumerate(sgen.index)} if sgen is not None else {}
    gen_on = work.gen["in_service"].to_numpy(dtype=bool)
    sgen_on = sgen["in_service"].to_numpy(dtype=bool) if sgen is not None else np.zeros(0, dtype=bool)
    out = {}
    for r in unit_rows.itertuples(index=False):
        uid = r.element_ids[0]
        if uid in gen_pos:
            pos, was_on = gen_pos[uid], bool(gen_on[gen_pos[uid]])
            off, on = gm.deactivate_gen, gm.reactivate_gen
        elif uid in sgen_pos:
            pos, was_on = sgen_pos[uid], bool(sgen_on[sgen_pos[uid]])
            off, on = gm.deactivate_sgen, gm.reactivate_sgen
        else:
            raise ContractError(f"contingency {r.contingency_id} names a unit not on the net: {uid}")
        off(pos)
        try:
            v = np.asarray(gm.ac_pf(v0, _LS2G_MAX_ITER, _LS2G_TOL))
            if v.size == 0:
                out[r.contingency_id] = (False, False, None, None)
                continue
            i_line = np.asarray(gm.get_lineor_res()[3])[: len(work.line)]  # capacitor lines follow
            i_trafo = np.asarray(gm.get_trafohv_res()[3])
        finally:
            if was_on:
                on(pos)
        loading = _keyed_loading(work, np.concatenate([i_line, i_trafo]), v)
        out[r.contingency_id] = (True, False, loading, np.abs(v))
        if volts is not None:
            volts[r.contingency_id] = v
    return out


def n1_severity_ac(net, contingencies, dispatch, loads, registry, hours=None, on_hour=None) -> pd.Series:
    """The AC screen's worst N-1 severity per hour, over the year — the column
    `max_n1_severity` ranks on.

    Per hour: `apply_snapshot` on a work copy of the net, `screen_n1`, and the
    maximum `severity` over converged non-islanded rows — the same number the
    driver reports per selected hour as `n1_worst_severity`, from the same code
    path. A base case that does not converge is a NaN (reported by the driver);
    any other error propagates. `hours` defaults to every hour in the dispatch;
    an hour not in the tables is refused.

    Cost measured on case39 (2026-09-05, 4 cores): ~70 ms per hour, ~10 min for
    8760 h — the reason F2 could replace the DC proxy of increment 3.

    `on_hour(done, total)` is called after each hour; it is how a 20-minute
    pass reports progress and how a caller stops it (raising from the callback
    leaves nothing half-written — the Series is returned only at the end).
    """
    dispatch = validate_dispatch(dispatch)
    loads = validate_loads(loads)
    have = sorted(set(int(h) for h in dispatch["hour"]))
    if hours is None:
        hours = have
    else:
        hours = sorted(int(h) for h in hours)
        missing = sorted(set(hours) - set(have))
        if missing:
            raise ContractError(f"n1_severity_ac: hours not in the dispatch table: {missing[:10]}")
    work = copy.deepcopy(net)
    out = {}
    for hour in hours:
        apply_snapshot(work, dispatch, loads, hour=hour, registry=registry)
        try:
            rows = screen_n1(work, contingencies, dispatch, loads, hour, registry)
        except BaseCaseNotConverged:
            out[hour] = np.nan
        else:
            ok = rows[rows["converged"] & ~rows["islanded"]]
            out[hour] = float(ok["severity"].max()) if len(ok) else np.nan
        # reported for EVERY hour, a non-convergent one included: a progress
        # bar that skips the bad hours cannot reach its own total
        if on_hour is not None:
            on_hour(len(out), len(hours))
    return pd.Series(out, name="n1_severity_ac", dtype=float).rename_axis("hour")


def screen_n1(net, contingencies, dispatch, loads, hour, registry) -> pd.DataFrame:
    """Validated results, one row per N-1 contingency, in the set's order."""
    cset = validate_contingency_set(contingencies)
    dispatch = validate_dispatch(dispatch)
    loads = validate_loads(loads)
    hour = int(hour)
    if (cset["order"] != 1).any():
        raise ContractError("screen_n1 takes an N-1 set; got rows with order != 1")
    unjudged = sorted(set(cset["kind"]) - {"branch", "unit"})
    if unjudged:
        raise ContractError(f"screen_n1 judges branch and unit outages only; kind not judged here: {unjudged}")
    check_net_carries_hour(net, dispatch, loads, hour, registry)

    work = copy.deepcopy(net)
    solved = QL.solve(work)
    if solved is None:
        raise BaseCaseNotConverged(f"base case at hour {hour} does not converge with every generator within its "
                                   "reactive power limits; nothing to screen")
    rows = _as_rows(limited_outcomes(work, solved, cset), hour)
    ordered = [rows[cid] for cid in cset["contingency_id"]]
    return validate_contingency_results(pd.DataFrame(ordered))


# ===========================================================================
# N-2: DC-LODF prune, AC verify the survivors
# ===========================================================================

def _branch_positions(state):
    """N-1 branch contingency id -> branch position, built (not parsed) from the keys."""
    keys = state.branch_keys
    return {
        f"{r.from_bus}-{r.to_bus}-{r.ckt}": i for i, r in enumerate(keys.itertuples(index=False))
    }


def _limited_pairs(work, solved, pairs):
    """``_ac_pairs`` with every machine within its reactive limits: ``[(converged,
    islanded, loading, vm)]`` in the order of ``pairs`` (``_within_limits``)."""
    at = [(k.element_type, k.element_index) for k in branch_keys(work).itertuples(index=False)]
    jobs = {i: ([at[int(p)] for p in pair], None) for i, pair in enumerate(pairs)}

    def batch(model, gm, v0, keys):
        amps, v, connected = _ac_pairs(model, [pairs[i] for i in keys], gm, v0)
        got, volts = {}, {}
        for n, i in enumerate(keys):
            got[i] = (False, not connected[n], None, None)
            if connected[n] and v[n].size and np.nanmin(np.abs(v[n])) > 0.0:
                got[i] = (True, False, _keyed_loading(model, amps[n], v[n], pairs[i]), np.abs(v[n]))
                volts[i] = v[n]
        return got, volts

    got = _within_limits(work, solved, jobs, batch)
    return [got[i] for i in range(len(pairs))]


def _ac_pairs(work, pairs, gm=None, v0=None):
    """AC solve of the given (a, b) pairs, one analysis per pair on one GridModel.

    NOT batched on purpose. lightsim2grid deduplicates and reorders the
    contingencies it is given (probed: six requested pairs with one repeat came
    back as five rows, two of them not the pair at that position), so a batched
    result cannot be aligned to the request by insertion order. Solving one
    pair per analysis makes the alignment structural; the zero-current check on
    the outaged branches stays as the assertion that it holds.

    ``pairs`` are ``branch_keys`` positions, and each ``amps`` row comes back
    in ``branch_keys`` order (``ls2g_order``).
    """
    order = ls2g_order(work)
    n_branch = len(order)
    n_kept = len(work.line) + len(work.trafo)  # keys put the series capacitors last
    caps = sorted({int(p) for pair in pairs for p in pair if int(p) >= n_kept})
    if caps:
        # lightsim2grid's N-k would open the line standing in for it; a capacitor's outage is its bypass
        raise ContractError(
            f"AC N-2 verification: branch position(s) {caps} are series capacitors, whose outage is a "
            "bypass this solver does not take; N-2 with a series capacitor waits for GC-01f slice 2c"
        )
    n_bus = len(work.bus)
    amps = np.zeros((len(pairs), n_branch))
    volts = np.zeros((len(pairs), n_bus), dtype=complex)
    connected = np.zeros(len(pairs), dtype=bool)
    if not pairs:
        return amps, volts, connected
    if gm is None:
        gm, v0 = gridmodel_for(work), work._ppc["internal"]["V"]
    for i, (a, b) in enumerate(pairs):
        ca = ContingencyAnalysisCPP(gm)
        la, lb = int(order[a]), int(order[b])
        ca.add_nk([la, lb])
        ca.compute(v0, _LS2G_MAX_ITER, _LS2G_TOL)
        ca.compute_flows()
        flows = np.asarray(ca.get_flows())[0]
        amps[i] = flows[order]
        volts[i] = np.asarray(ca.get_voltages())[0]
        connected[i] = bool(np.asarray(ca.is_grid_connected_after_contingency())[0])
        if connected[i] and (abs(amps[i, a]) > 1e-6 or abs(amps[i, b]) > 1e-6):
            raise ContractError(
                f"lightsim2grid result for pair {(a, b)} carries current on an outaged "
                "branch; the solver did not apply the requested outage"
            )
    return amps, volts, connected


def _dc_estimate(state, base_over, a, b):
    """(islanded, dc_max_loading, dc_max_new_loading, dc_new_overloads)."""
    flows, islanded = n2_dc_flows(state, a, b)
    if islanded:
        return True, np.nan, np.nan, 0
    ld = dc_loading_pct(state, flows)
    fresh = ~base_over
    new_over = int(((ld > LOADING_MAX_PCT) & fresh).sum())
    max_new = float(ld[fresh].max()) if fresh.any() else 0.0
    return False, float(ld.max()), max_new, new_over


def _n2_prepare(net, candidates, dispatch, loads, hour, registry):
    # the DC prune divides by a rating a series capacitor does not have: NaN would prune every pair
    SC.refuse(net, "N-2 screen (DC prune)")
    cset = validate_contingency_set(candidates)
    dispatch = validate_dispatch(dispatch)
    loads = validate_loads(loads)
    hour = int(hour)
    if (cset["order"] != 2).any() or (cset["kind"] != "branch").any():
        raise ContractError("screen_n2 takes an N-2 branch set; got rows with order != 2 or kind != branch")
    check_net_carries_hour(net, dispatch, loads, hour, registry)
    work = copy.deepcopy(net)
    solved = QL.solve(work)
    if solved is None:
        raise BaseCaseNotConverged(f"base case at hour {hour} does not converge with every generator within its "
                                   "reactive power limits; nothing to screen")
    state = dc_base(work)
    pos = _branch_positions(state)
    pairs = []
    for r in cset.itertuples(index=False):
        a, b = r.element_ids
        if a not in pos or b not in pos:
            raise ContractError(
                f"contingency {r.contingency_id} names a branch not on the net: "
                f"{[e for e in (a, b) if e not in pos]}"
            )
        pairs.append((pos[a], pos[b]))
    base_over = dc_loading_pct(state, state.flows_mw) > LOADING_MAX_PCT
    return cset, work, solved, state, pairs, base_over, hour


def screen_n2(net, candidates, dispatch, loads, hour, registry, prune_threshold_pct):
    """(results, prune_log). Results hold AC-verified and islanded pairs only;
    pruned pairs appear in the log with their DC estimate and nowhere else."""
    cset, work, solved, state, pairs, base_over, hour = _n2_prepare(net, candidates, dispatch, loads, hour, registry)

    log_rows, to_verify = [], []
    for cid, (a, b) in zip(cset["contingency_id"], pairs):
        islanded, mx, mx_new, new_over = _dc_estimate(state, base_over, a, b)
        if islanded:
            decision = "islanded"
        elif mx_new >= prune_threshold_pct:
            decision = "verified"
            to_verify.append((cid, a, b))
        else:
            decision = "pruned"
        log_rows.append({
            "contingency_id": cid, "decision": decision,
            "dc_max_loading_pct": mx, "dc_max_new_loading_pct": mx_new, "dc_new_overloads": new_over,
        })
    log = pd.DataFrame(log_rows)

    verified = _limited_pairs(work, solved, [(a, b) for _c, a, b in to_verify])
    rows = _as_rows({cid: got for (cid, _a, _b), got in zip(to_verify, verified)}, hour)
    for cid, decision in zip(log["contingency_id"], log["decision"]):
        if decision == "islanded":
            rows[cid] = _row(cid, hour, converged=False, islanded=True)

    ordered = [rows[cid] for cid in cset["contingency_id"] if cid in rows]
    results = validate_contingency_results(pd.DataFrame(ordered))
    return results, log


def measure_prune_threshold(net, candidates, dispatch, loads, hour, registry):
    """The plan's Step 5 as code: full AC N-2 as ground truth, threshold = the
    largest value that keeps every pair creating a violation the base case did
    not already have, and every pair without a solution. Returns (threshold, report)."""
    cset, work, solved, state, pairs, base_over, hour = _n2_prepare(net, candidates, dispatch, loads, hour, registry)
    base_ld = solved_loading_pct(work)
    base_vm = work.res_bus["vm_pu"].values
    base_branch_viol = base_ld > LOADING_MAX_PCT
    base_bus_viol = (base_vm < V_MIN_PU) | (base_vm > V_MAX_PU)

    estimates = {cid: _dc_estimate(state, base_over, a, b) for cid, (a, b) in zip(cset["contingency_id"], pairs)}
    live = [(cid, a, b) for cid, (a, b) in zip(cset["contingency_id"], pairs) if not estimates[cid][0]]
    verified = _limited_pairs(work, solved, [(a, b) for _c, a, b in live])

    flagged, by_voltage_only, unsolved, n_connected = [], [], [], 0
    for (cid, _a, _b), (converged, _islanded, ld, vm) in zip(live, verified):
        if not converged:
            unsolved.append(cid)
            continue
        n_connected += 1
        new_branch = ((ld > LOADING_MAX_PCT) & ~base_branch_viol).any()
        new_bus = (((vm < V_MIN_PU) | (vm > V_MAX_PU)) & ~base_bus_viol).any()
        if new_branch or new_bus:
            flagged.append(cid)
            if new_bus and not new_branch:
                by_voltage_only.append(cid)

    if flagged or unsolved:
        threshold = float(min(estimates[cid][2] for cid in flagged + unsolved))
    else:
        threshold = 0.0
    report = {
        "ac_pairs_connected": n_connected,
        "ac_pairs_with_new_violation": len(flagged),
        "new_violation_pairs": flagged,
        "pairs_without_solution": unsolved,
        "flagged_by_voltage_only": by_voltage_only,
        "min_dc_loading_among_flagged": threshold,
        "base_case_overloaded_branches": int(base_branch_viol.sum()),
    }
    return threshold, report
