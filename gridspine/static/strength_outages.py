"""The fault levels the strength study needs: intact and under outages.

``outage_fault_levels`` puts the hour's fault state on a copy of the net
through ``shortcircuit.apply_fault_state`` (the same state
``shortcircuit.fault_levels`` solves), takes the converter units at the
assessed PoC buses out, and runs the IEC 60909 MINIMUM case at those buses:
once per outage, then intact. ``strength.strength_table`` turns the
result into SCR, ESCR and WSCR.

The outages are ``contingency_set.branch_contingencies`` (N-1) and, when
asked, ``contingency_set.n2_candidates`` (N-2), used read-only: issue 13
extends that module. An N-2 row carries only its two N-1 contingency ids, so
it is applied through the N-1 rows' ``element_type`` / ``element_index``.

The cap is decided per order. While an order's count is at or under
``cap`` every outage of it is solved. Above the cap the order is
pre-screened: one intact fault at each PoC with branch results ranks the
branches by their fault contribution (MVA at the branch end with the larger
current), and only the top branch (N-1) or the top pair (N-2) per PoC is
outaged. ``outage_method`` says which was done for each order.

``judged`` narrows which converter units are taken out (default: every one
at the PoC buses), and ``current_sources`` credits units kept in service as
current sources at their k (DC 12 R5: the proposed grid-forming units).
IEC 60909's minimum case neglects converter infeed (pandapower adds the
current-source term in the maximum case only), so that credit is the Type-A
current-source term solved on a probe copy: the same net with only those
units as sgens, in the maximum case with the external grids' minimum
short-circuit power scaled by c_max/c_min (so the probe's grid impedance,
c_max * U^2 / S, is the minimum case's c_min * U^2 / S_sc_min; IEC 60909-0
Table 1), once with and once without them. The difference is
|sum_j Z_fj I_j| / |Z_ff| at each PoC: k * S_n for a unit at the PoC
itself, less for a remote one. The probe's lines are at the maximum case's
temperature, so a remote unit's transfer is slightly optimistic.

Every outage is applied to a fresh copy of the faulted net, so no outage
leaks into the next. A NaN Sk'' at a PoC means the outage disconnected it;
a solver exception is a ContractError naming the outage.

Allowed to import pandapower (``static/``).
"""
import copy
import dataclasses
import math

import numpy as np
import pandapower.shortcircuit as sc
import pandas as pd

from gridspine.schema.contracts import ContractError
from gridspine.static import series_caps as SC
from gridspine.static.cable_r import fault_basis
from gridspine.static.contingency_set import branch_contingencies, n2_candidates, take_out
from gridspine.static.island_sc import fold_k_g_on_shared_buses
from gridspine.static.shortcircuit import apply_fault_state

CASE = "min"
FULL_N1 = "full N-1"
FULL_N2 = "full N-2"
PRESCREEN_N1 = "N-1 pre-screen: highest-contributing line"
PRESCREEN_N2 = "N-2 pre-screen: top contributing pair"


@dataclasses.dataclass(frozen=True)
class OutageFaultLevels:
    """``intact``: S_sc (MVA) by PoC bus. ``outages``: index outage id, one
    column per PoC bus, NaN where the outage disconnects the bus.
    ``method``: what was solved, e.g. ``"full N-1; N-2 pre-screen: top
    contributing pair"``."""
    intact: pd.Series
    outages: pd.DataFrame
    method: str


def _bus_indexes(net, buses):
    by_name = pd.Series(net.bus.index, index=net.bus["name"].values)
    if by_name.index.duplicated().any():
        raise ContractError("bus names on the net are not unique")
    unknown = sorted(b for b in buses if b not in by_name.index)
    if unknown:
        raise ContractError(f"PoC bus(es) not on the net: {unknown}")
    return [int(by_name[b]) for b in buses]


def _sgen_indexes(sgen, by_name, what):
    """{sgen index: value} for the sgen names in ``by_name``; an unknown name is a ContractError."""
    if not by_name:
        return {}
    names = pd.Series(sgen.index, index=sgen["name"].astype(str).values) if sgen is not None else pd.Series(dtype=int)
    unknown = sorted(str(n) for n in by_name if str(n) not in names.index)
    clash = sorted({str(n) for n in by_name} & set(names.index[names.index.duplicated()]))
    if clash:
        raise ContractError(f"{what}(s) name more than one sgen on the net: {clash}")
    if unknown:
        raise ContractError(f"{what}(s) not an sgen on the net: {unknown}")
    return {int(names[str(n)]): v for n, v in by_name.items()}


def _solve(net, bus_idx, buses, what):
    try:
        sc.calc_sc(net, fault="3ph", case=CASE, bus=bus_idx)
    except Exception as exc:  # noqa: BLE001 — re-raised as a contract error naming the outage
        raise ContractError(f"IEC 60909 failed for {what}: {exc}") from exc
    return pd.Series(net.res_bus_sc["skss_mw"].reindex(bus_idx).values, index=buses, dtype=float)


#: IEC 60909-0 Table 1 voltage factors as pandapower applies them (lv_tol_percent 10 below 1 kV):
#: the credit probe's grid impedance is put back to the minimum case's with c_max / c_min.
C_MAX_HV, C_MIN_HV = 1.1, 1.0
C_MAX_LV, C_MIN_LV = 1.1, 0.95


def _credit(net, bus_idx, buses, sources, what):
    """S_k'' (MVA) the units ``sources`` ({sgen index: k}) add at ``bus_idx`` as IEC 60909
    Type-A current sources. Works on its own copy; ``net`` is not changed."""
    probe = copy.deepcopy(net)
    probe.sgen["in_service"] = False
    for i, k in sources.items():
        probe.sgen.at[i, "in_service"] = True
        probe.sgen.at[i, "current_source"] = True
        probe.sgen.at[i, "k"] = float(k)
    eg = probe.ext_grid
    for lo, hi in (("s_sc_min_mva", "s_sc_max_mva"), ("rx_min", "rx_max")):
        if lo in eg.columns:
            eg[hi] = eg[lo]
    # The probe is a max case, whose grid impedance is c_max * U^2 / S_sc; the minimum case's is
    # c_min * U^2 / S_sc_min (IEC 60909-0 Table 1). Scaling S_sc by c_max / c_min gives the probe
    # the minimum case's grid impedance, so a remote transfer is not raised by the c factor.
    if "s_sc_max_mva" in eg.columns and len(eg):
        vn = probe.bus["vn_kv"].reindex(eg["bus"]).to_numpy(dtype=float)
        eg["s_sc_max_mva"] = eg["s_sc_max_mva"].to_numpy(dtype=float) * np.where(
            vn < 1.0, C_MAX_LV / C_MIN_LV, C_MAX_HV / C_MIN_HV)
    ikss = []
    for on in (True, False):
        probe.sgen.loc[list(sources), "in_service"] = on
        try:
            sc.calc_sc(probe, fault="3ph", case="max", bus=bus_idx)
        except Exception as exc:  # noqa: BLE001
            raise ContractError(f"IEC 60909 current-source credit failed for {what}: {exc}") from exc
        ikss.append(probe.res_bus_sc["ikss_ka"].reindex(bus_idx).values)
    vn = probe.bus["vn_kv"].reindex(bus_idx).values
    return pd.Series(math.sqrt(3) * vn * (ikss[0] - ikss[1]), index=buses, dtype=float)


def _contributions(net, bus) -> pd.Series:
    """Fault MVA each in-service branch carries for a fault at ``bus``, keyed
    ``(element_type, element_index)``; MVA at the end with the larger current."""
    out = {}
    vn = net.bus["vn_kv"]
    for i in net.line.index[net.line["in_service"].astype(bool)]:
        r = net.res_line_sc.loc[i]
        out[("line", int(i))] = max(
            math.sqrt(3) * float(vn[net.line.at[i, "from_bus"]]) * float(r["ikss_from_ka"]),
            math.sqrt(3) * float(vn[net.line.at[i, "to_bus"]]) * float(r["ikss_to_ka"]),
        )
    for i in net.trafo.index[net.trafo["in_service"].astype(bool)]:
        r = net.res_trafo_sc.loc[i]
        out[("trafo", int(i))] = max(
            math.sqrt(3) * float(net.trafo.at[i, "vn_hv_kv"]) * float(r["ikss_hv_ka"]),
            math.sqrt(3) * float(net.trafo.at[i, "vn_lv_kv"]) * float(r["ikss_lv_ka"]),
        )
    s = pd.Series(out, dtype=float).fillna(0.0)
    return s.sort_values(ascending=False, kind="mergesort")


def _top_branches(faulted, bus_idx, n1, k):
    """The N-1 ids of the ``k`` branches with the largest fault contribution,
    per PoC bus (order kept, duplicates across PoCs removed)."""
    id_of = {(t, int(i)): c for t, i, c in
             zip(n1["element_type"], n1["element_index"], n1["contingency_id"])}
    picked = []
    for b in bus_idx:
        work = copy.deepcopy(faulted)
        # pandapower 3.1.2 computes a switch loading from res_switch_sc.ikss_ka whenever
        # net.switch has in_ka, and that column is missing with only bus-bus switches (a
        # bypassed series capacitor's): a KeyError. The prescreen reads no switch result.
        work.switch = work.switch.drop(columns=["in_ka"], errors="ignore")
        try:
            sc.calc_sc(work, fault="3ph", case=CASE, bus=b, branch_results=True)
        except Exception as exc:  # noqa: BLE001
            raise ContractError(f"IEC 60909 branch contributions failed at bus {b}: {exc}") from exc
        ranked = [id_of[key] for key in _contributions(work, b).index if key in id_of]
        picked.append(ranked[:k])
    return picked


def outage_fault_levels(net, dispatch, loads, hour, registry, templates, buses,
                        *, cap: int, n2: bool = False, judged=None,
                        current_sources=None) -> OutageFaultLevels:
    """IEC 60909 minimum-case S_sc at ``buses`` (PoC bus names), intact and
    under the N-1 branch outages (and the N-2 pairs when ``n2``), each order
    pre-screened above ``cap``. A series capacitor's N-1 (its bypass) is
    always solved and does not count towards ``cap``: the prescreen ranks
    lines and transformers only. Gens sharing a bus each take their own
    IEC 60909 K_G (``island_sc.fold_k_g_on_shared_buses``, GC-08h). The
    caller's net is not changed.

    ``judged`` (sgen names): only these units are taken out; None takes out
    every sgen at ``buses``. ``current_sources`` ({sgen name: k}): units kept
    in service and credited as IEC 60909 current sources at k (module
    docstring); never judged."""
    if not isinstance(cap, int) or isinstance(cap, bool) or cap < 1:
        raise ContractError(f"cap must be a whole number >= 1, got {cap!r}")
    buses = list(dict.fromkeys(buses))
    if not buses:
        raise ContractError("no PoC bus given")
    faulted = fault_basis(SC.bypass_for_faults(copy.deepcopy(net)))  # IEC 60909-0: a bypassed series cap is neglected
    apply_fault_state(faulted, dispatch, loads, hour, registry, templates)
    # GC-08h: each machine's own K_G on a bus shared by two or more gens; after the
    # template write-back, so the templates (and the caller's net) keep the as-built x''d
    fold_k_g_on_shared_buses(faulted)
    bus_idx = _bus_indexes(faulted, buses)
    # The plant being judged is out of its own fault level (ledgered in strength.STUDY_LEDGER).
    sgen = getattr(faulted, "sgen", None)
    for name, k in (current_sources or {}).items():
        if isinstance(k, bool) or not isinstance(k, (int, float)) or not math.isfinite(k) or k < 0:
            raise ContractError(f"current source {name!r}: k must be a finite number >= 0, got {k!r}")
    credited = _sgen_indexes(sgen, current_sources or {}, "current source")
    if judged is not None:
        out = _sgen_indexes(sgen, dict.fromkeys(judged), "judged unit")
        both = sorted(str(sgen.at[i, "name"]) for i in set(out) & set(credited))
        if both:
            raise ContractError(f"unit(s) both judged and credited: {both}")
        if out:
            sgen.loc[list(out), "in_service"] = False
    elif sgen is not None and len(sgen):
        sgen.loc[sgen["bus"].isin(bus_idx) & ~sgen.index.isin(list(credited)), "in_service"] = False
    for i in credited:
        sgen.at[i, "in_service"] = True

    def solve(work, what):
        sk = _solve(work, bus_idx, buses, what)
        return sk + _credit(work, bus_idx, buses, credited, what) if credited else sk

    n1 = branch_contingencies(net)
    handle = {c: (t, int(i)) for c, t, i in
              zip(n1["contingency_id"], n1["element_type"], n1["element_index"])}

    # A series capacitor's N-1 (its bypass) is always solved: the IEC 60909 branch-contribution
    # prescreen ranks lines and transformers only, and caps are few. They do not count towards `cap`.
    is_cap = n1["element_type"] == "series_cap"
    branches = n1[~is_cap]
    outages, methods = [], []
    if len(branches) <= cap:
        outages += [(c, [c]) for c in branches["contingency_id"]]
        methods.append(FULL_N1)
    else:
        tops = _top_branches(faulted, bus_idx, branches, 1)
        outages += [(c, [c]) for c in dict.fromkeys(t[0] for t in tops if t)]
        methods.append(PRESCREEN_N1)
    outages += [(c, [c]) for c in n1.loc[is_cap, "contingency_id"]]
    if n2:
        pairs = n2_candidates(n1)
        if len(pairs) <= cap:
            outages += [(c, list(e)) for c, e in zip(pairs["contingency_id"], pairs["element_ids"])]
            methods.append(FULL_N2)
        else:
            tops = _top_branches(faulted, bus_idx, n1, 2)
            for t in tops:
                if len(t) == 2:
                    a, b = sorted(t)
                    outages.append((f"{a}--{b}", [a, b]))
            outages = list(dict(outages).items())
            methods.append(PRESCREEN_N2)

    rows = {}
    for cid, elements in outages:
        work = copy.deepcopy(faulted)
        for e in elements:
            if e not in handle:
                raise ContractError(f"outage {cid}: element {e!r} is not an N-1 branch contingency")
            take_out(work, *handle[e])  # a capacitor's is its bypass: a no-op once bypassed for faults
        # GC-08i: a capacitor's bypass can fuse two genset buses; the fold is idempotent
        fold_k_g_on_shared_buses(work)
        rows[cid] = solve(work, f"outage {cid}")
    # Solved after the outages: equal to fault_levels' minimum case only if no
    # outage leaked into the shared faulted net (pinned by the tests).
    intact = solve(copy.deepcopy(faulted), "the intact network")
    table = pd.DataFrame.from_dict(rows, orient="index", columns=buses, dtype=float)
    table.index.name = "outage"
    return OutageFaultLevels(intact=intact, outages=table, method="; ".join(methods))
