"""Short circuit by control mode, grid-connected and islanded (plan I5).

Plan: ``docs/superpowers/plans/2026-10-07-campus-island-operation.md``.

This module holds the parts the campus and island short-circuit checks share:

* ``current_source_fault(net, fault_bus, injections)``: a bolted fault fed
  only by current sources (converters) through the passive network. Every
  injected ampere ends in the fault (KCL; IEC 60909 neglects shunts), so
  Ik'' is the sum of the injections referred to the fault bus voltage (less
  what running motors, given as ``shunts``, take past the fault), and
  each branch carries what the nodal solution gives it. This is the case
  pandapower cannot solve (an inverter-only island, plan spike 4).
  - Converter currents are added **in phase**: every converter is assumed to
    inject reactive current during the fault, the usual grid-code behaviour.
    The report says so (``PHASE_RULE``).
  - Transformers are their series impedance at the nominal ratio; off-nominal
    windings and magnetising branches are neglected (ledgered).
* ``mu(x, t_min)``: the IEC 60909-0 decay factor of a synchronous machine's
  current, I_b = μ·Ik'', with x = Ik''G / IrG.
* ``lam(excitation, xd_sat, ik_sustained_pu)``: the steady-state current a
  time-delayed relay sees, Ik = λ·IrG.
  - Without field forcing (``none``, or a shunt-excited AVR that collapses
    with the terminal voltage), λ = 1/x_d,sat: constant no-load excitation
    behind the saturated synchronous reactance.
  - With PMG field forcing (``avr_pmg``), λ is the sustained current the
    datasheet states (``ik_sustained_pu``), else ``PMG_SUSTAINED_PU``,
    tagged assumed.
  - This is a first pass, not IEC 60909's λ curves, which are not reproduced
    here (ledgered).

Allowed to import pandapower (``static/``).
"""
import dataclasses
import math

import numpy as np
import pandas as pd

from gridspine.schema.switches import refuse_built
from gridspine.static import fault_heat as FH
from gridspine.static import series_caps as SC
from gridspine.static import voltage_factor as VF
from gridspine.static.branch_years import needs_period
from gridspine.static.cable_r import fault_basis
from gridspine.static.motor_fault import add_motors, has_range, motor_sources

#: The phase assumption behind adding converter currents.
PHASE_RULE = ("converter fault currents are added in phase: every converter is "
              "assumed to inject reactive current during the fault (assumed)")
#: The sustained fault current of a genset with PMG field forcing, in pu of
#: its rated current, when its datasheet gives none. 3 pu is the usual
#: datasheet figure; tagged assumed.
PMG_SUSTAINED_PU = 3.0
#: IEC 60909-0 μ = a + b * exp(-c * Ik''G/IrG) by minimum time delay t_min
#: (s). The coefficients are as recalled from the standard and have not been
#: checked against its text, so they are ledgered as assumed, as campus_sc's
#: PEAK_FACTOR is.
MU_COEFFICIENTS = {0.02: (0.84, 0.26, 0.26), 0.05: (0.71, 0.51, 0.30),
                   0.10: (0.62, 0.72, 0.32), 0.25: (0.56, 0.94, 0.38)}

LEDGER = (
    "island_sc: " + PHASE_RULE,
    "island_sc: the minimum and the phase relays solve every source together (island_sc_seq): the gensets share the "
    "path to the fault, and part of a converter's current flows back into them",
    "island_sc: mu and lambda of a genset at its own terminal current with every genset feeding the fault, the "
    "converters' backflow left out",
    "island_sc: transformers are their series impedance at the nominal ratio in the "
    "current-source solve (the maximum of an island without a genset); off-nominal windings and magnetising branches are neglected",
    "island_sc: the IEC 60909-0 mu coefficients are as recalled and not checked against "
    "the text (assumed)",
    "island_sc: a bypassed series capacitor is a short (IEC 60909-0 neglects a capacitor with a "
    "voltage-limiting device in parallel): its two buses are one node, and the bypass device's current "
    "(its duty) is not reported",
    "island_sc: a series capacitor with protection none is r - jXc; the current-source solve needs no "
    "series-resonance guard (KCL bounds every current by the injections), the machine solve takes "
    "island_sc_seq's",
    "island_sc: lambda is a first pass (1/x_d,sat without field forcing, the sustained "
    "current with PMG forcing), not the IEC 60909 lambda curves",
)


def mu(x, t_min):
    """IEC 60909-0 μ for a synchronous machine with Ik''G/IrG = ``x`` at the
    minimum time delay ``t_min`` (one of ``MU_COEFFICIENTS``). μ = 1 when the
    machine is far enough from the fault (x ≤ 2)."""
    if t_min not in MU_COEFFICIENTS:
        raise ValueError(f"no mu formula for t_min = {t_min} s; allowed {sorted(MU_COEFFICIENTS)}")
    if x <= 2.0:
        return 1.0
    a, b, c = MU_COEFFICIENTS[t_min]
    return a + b * math.exp(-c * x)          # continuous at x = 2: each formula gives about 1 there


def lam(excitation, xd_sat, ik_sustained_pu=None):
    """Ik / IrG at the operating time of a time-delayed relay (module
    docstring)."""
    if excitation == "avr_pmg":
        return PMG_SUSTAINED_PU if ik_sustained_pu is None else float(ik_sustained_pu)
    return 1.0 / float(xd_sat)


@dataclasses.dataclass
class SourceFault:
    ik_ka: float                 # at the fault bus
    branch: pd.DataFrame         # branch, kind, i_ka (at the branch's from / HV side)


def _branches(net, sbase):
    """``(name, kind, i, j, y_pu, vn_i)`` for every in-service line and
    transformer, the series admittance on ``sbase`` at the nominal ratio, and
    every series capacitor with protection ``none`` (-jXc, kind
    ``series_cap``). A bypassed capacitor is a short (IEC 60909-0): its buses
    are one node, so every end is its node's bus (``_nodes``)."""
    caps = SC.fault_branches(net, sbase, "island fault levels")
    node = SC.fused(caps)
    out = [(name, "series_cap", i, j, 1.0 / z, float(net.bus.at[i, "vn_kv"])) for name, i, j, z in caps
           if z is not None]
    for k in net.line.index[net.line["in_service"].astype(bool)]:
        i, j = int(net.line.at[k, "from_bus"]), int(net.line.at[k, "to_bus"])
        vn = float(net.bus.at[i, "vn_kv"])
        length, par = float(net.line.at[k, "length_km"]), float(net.line.at[k, "parallel"])
        z_ohm = complex(net.line.at[k, "r_ohm_per_km"], net.line.at[k, "x_ohm_per_km"]) * length / par
        out.append((str(net.line.at[k, "name"]), "line", i, j, 1.0 / (z_ohm / (vn ** 2 / sbase)), vn))
    for k in net.trafo.index[net.trafo["in_service"].astype(bool)]:
        i, j = int(net.trafo.at[k, "hv_bus"]), int(net.trafo.at[k, "lv_bus"])
        sn = float(net.trafo.at[k, "sn_mva"]) * float(net.trafo.at[k, "parallel"])
        zk = float(net.trafo.at[k, "vk_percent"]) / 100.0 * sbase / sn
        rk = float(net.trafo.at[k, "vkr_percent"]) / 100.0 * sbase / sn
        out.append((str(net.trafo.at[k, "name"]), "trafo", i, j, 1.0 / complex(rk, math.sqrt(zk ** 2 - rk ** 2)),
                    float(net.bus.at[i, "vn_kv"])))
    return [(name, kind, node.get(i, i), node.get(j, j), y, vn) for name, kind, i, j, y, vn in out]


def _nodes(net, sbase):
    """``{bus: its node's bus}`` for the buses a bypassed series capacitor
    shorts together (``SC.fused``)."""
    return SC.fused(SC.fault_branches(net, sbase, "island fault levels"))


def current_source_fault(net, fault_bus, injections, sbase=1.0, shunts=None) -> SourceFault:
    """The fault at ``fault_bus`` (a net bus index) fed by ``injections``
    (``{bus index: kA at that bus's nominal voltage}``), every current in
    phase (``PHASE_RULE``). ``shunts`` (``{bus index: MVA at nominal
    voltage}``, complex) are impedances to earth beside the network, the
    motors': they carry a part of the current past the fault."""
    every = _branches(net, sbase)
    node = _nodes(net, sbase)
    fault_bus = node.get(int(fault_bus), int(fault_bus))
    merged = {}
    for b, ka in injections.items():
        merged[node.get(int(b), int(b))] = merged.get(node.get(int(b), int(b)), 0.0) + ka
    injections = merged
    loads = {}
    for b, s in (shunts or {}).items():
        loads[node.get(int(b), int(b))] = loads.get(node.get(int(b), int(b)), 0.0) + s
    # only the part of the network that is connected to the fault takes part
    adj = {}
    for _, _, i, j, _, _ in every:
        adj.setdefault(i, set()).add(j)
        adj.setdefault(j, set()).add(i)
    seen, todo = {int(fault_bus)}, [int(fault_bus)]
    while todo:
        for nxt in adj.get(todo.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    buses = sorted(seen)
    pos = {b: n for n, b in enumerate(buses)}
    vn = {b: float(net.bus.at[b, "vn_kv"]) for b in buses}
    ibase = {b: sbase / (math.sqrt(3) * vn[b]) for b in buses}            # kA
    br = [b for b in every if b[2] in pos]
    injections = {int(b): ka for b, ka in injections.items() if int(b) in pos}
    y = np.zeros((len(buses), len(buses)), dtype=complex)
    for _, _, i, j, yb, _ in br:
        a, b = pos[i], pos[j]
        y[a, a] += yb
        y[b, b] += yb
        y[a, b] -= yb
        y[b, a] -= yb
    ys = np.zeros(len(buses), dtype=complex)
    for b, s in loads.items():
        if b in pos:
            ys[pos[b]] += s / sbase
    y += np.diag(ys)
    inj = np.zeros(len(buses), dtype=complex)
    for b, ka in injections.items():
        inj[pos[int(b)]] += ka / ibase[int(b)]                             # pu, real: one phase reference
    f = pos[int(fault_bus)]
    keep = [n for n in range(len(buses)) if n != f]
    v = np.zeros(len(buses), dtype=complex)
    if keep:
        sub = y[np.ix_(keep, keep)]
        v[keep] = np.linalg.solve(sub, inj[keep])
    ik_pu = inj.sum() - (ys * v).sum()                                    # KCL: the rest reaches the fault
    rows = [{"branch": name, "kind": kind, "i_ka": 0.0} for name, kind, i, *_ in every if i not in pos]
    for name, kind, i, j, yb, vn_i in br:
        i_pu = yb * (v[pos[i]] - v[pos[j]])
        rows.append({"branch": name, "kind": kind, "i_ka": abs(i_pu) * sbase / (math.sqrt(3) * vn_i)})
    return SourceFault(ik_ka=abs(ik_pu) * ibase[int(fault_bus)], branch=pd.DataFrame(rows))


# ── the machine net: gensets as synchronous machines, converters by mode ──

#: Rated power factor of a genset without island data (producers/campus.py
#: drafts every genset at it).
GENSET_COS_PHI = 0.8
#: How the minimum fault currents and the phase relays are calculated. A stored study made under another rule may
#: hold a wrong relay verdict (E2-13), so it is marked: change this text with the rule.
FAULT_RULE = "one-solve-end-of-fault-motors-3"
METHOD_MIN = "converter-aware (not IEC 60909)"
NOT_CALCULATED = "not calculated"


def converter_k(campus, uid, case="max", override=None):
    """The fault current of a converter, in pu of its rated current, by its
    control mode: a GFM feeds its current limit (``i_max_pu`` in the max
    case, ``k_gfm_min`` in the min case, or ``override``); a GFL unit, or one
    without island data, feeds ``k_sc``. A UPS feeds nothing."""
    u = campus.units.loc[uid]
    if u["kind"] == "ups":
        return 0.0
    block = campus.island["units"].get(uid)
    if block and block.get("control") in ("gfm_droop", "gfm_vsm"):
        if override is not None:
            return float(override)
        return block["values"]["i_max_pu" if case == "max" else "k_gfm_min"]
    p = campus.params
    row = p[(p["element"] == uid) & (p["param"] == "k_sc")]
    return float(row["value"].iloc[0])


def _param(campus, uid, name):
    p = campus.params
    row = p[(p["element"] == uid) & (p["param"] == name)]
    return float(row["value"].iloc[0])


def genset_machine(campus, net, i):
    """Swap the genset sgen ``i`` of ``net`` for a synchronous machine behind
    its x''d, R/X and rated cos_phi, so IEC 60909 applies K_G (or K_S / K_SO
    behind its own unit transformer). The sgen goes out of service. Returns
    the new gen's index. Mutates ``net``."""
    import pandapower as pp

    uid = str(net.sgen.at[i, "name"])
    u = campus.units.loc[uid]
    block = campus.island["units"].get(uid)
    vn = float(net.bus.at[int(net.sgen.at[i, "bus"]), "vn_kv"])
    xd = _param(campus, uid, "xd_pp")
    sn = float(u["s_mva"])
    cos_phi = block["values"]["cos_phi_r"] if block else GENSET_COS_PHI
    net.sgen.at[i, "in_service"] = False
    g = pp.create_gen(net, int(net.sgen.at[i, "bus"]), p_mw=0.0, vm_pu=1.0, sn_mva=sn, vn_kv=vn,
                      xdss_pu=xd, rdss_ohm=_param(campus, uid, "rx_sc") * xd * vn ** 2 / sn,
                      cos_phi=cos_phi, name=uid)
    if block and block.get("unit_transformer"):
        bus = int(net.sgen.at[i, "bus"])
        trafos = net.trafo.index[(net.trafo["lv_bus"] == bus) & net.trafo["in_service"].astype(bool)]
        if len(trafos) != 1:
            raise ValueError(f"genset {uid} has unit_transformer set, but its bus has {len(trafos)} "
                             "step-up transformers; it needs exactly one")
        # IEC 60909 power station unit: K_S with an on-load tap changer,
        # K_SO without (the usual genset step-up); the transformer then
        # takes no network K_T of its own
        net.gen.at[g, "power_station_trafo"] = int(trafos[0])
        net.trafo.at[trafos[0], "power_station_unit"] = True
        net.trafo.at[trafos[0], "oltc"] = bool(block.get("unit_transformer_oltc"))
    return g


def machine_net(campus, installed, island=False, case="max", gfm_override=None, motors=True, high=False, built=None):
    """A copy of the campus net for IEC 60909: every installed genset a
    synchronous machine behind x''d (K_G, or K_S behind its own unit
    transformer), every installed converter a current source at its mode's
    k, the rest out of service. ``island`` takes the grid out, and refuses
    switches. The max case has the loads' stated motors, unless ``motors`` is
    False, and with ``high`` the rest of each load as motors
    (``add_motors``). ``built``: the units whose loads and UPSs exist, where
    ``installed`` names the sources alone (None: ``installed``)."""
    if island:
        refuse_built(campus)
    needs_period(campus)

    # IEC 60909-0: a bypassed series capacitor is neglected
    net = SC.bypass_for_faults(__import__("copy").deepcopy(campus.net))
    fault_basis(net)                                 # LG-05: IEC 60909 at 20 degC cable R
    installed = set(installed)
    if island:
        net.ext_grid["in_service"] = False
    for i in net.sgen.index:
        uid = str(net.sgen.at[i, "name"])
        if uid not in campus.units.index:            # a STATCOM: as built, in service
            continue
        u = campus.units.loc[uid]
        on = uid in installed
        net.sgen.at[i, "in_service"] = on
        if not on:
            continue
        if u["kind"] == "genset":
            genset_machine(campus, net, i)
        else:
            net.sgen.at[i, "k"] = converter_k(campus, uid, case, gfm_override)
    if case == "max" and motors:
        add_motors(net, campus, high, installed if built is None else built)
    fold_k_g_on_shared_buses(net)
    return net


def _fused_buses(net):
    """GC-08i: the bus each bus becomes in pandapower's short-circuit
    calculation. pandapower fuses the two buses of every closed bus-bus
    switch without an impedance (``z_ohm`` <= 0) when both are in service,
    also along a chain of such switches, and those buses share one K_G, so
    the fold groups on them. A copy of pandapower's rule, pinned clause by
    clause by the canary in ``tests/gridspine/test_island_sc.py``. Returns a
    Series bus -> the smallest bus index of its fused set, in bus order."""
    root = {b: b for b in net.bus.index}

    def find(b):
        while root[b] != b:
            root[b] = root[root[b]]
            b = root[b]
        return b

    sw = net.switch
    if len(sw):
        z = sw["z_ohm"].fillna(0.0) if "z_ohm" in sw else pd.Series(0.0, index=sw.index)
        on = net.bus["in_service"].astype(bool)
        fused = sw[(sw["et"] == "b") & sw["closed"].astype(bool) & (z <= 0)]
        for a, b in zip(fused["bus"], fused["element"]):
            if on.at[a] and on.at[b]:
                ra, rb = find(a), find(b)
                root[max(ra, rb)] = min(ra, rb)
    return pd.Series({b: find(b) for b in net.bus.index}, dtype="int64")


def fold_k_g_on_shared_buses(net):
    """GC-08f: pandapower sums the admittances of every ``gen`` on a bus and
    divides them by a single K_G per bus, the last generator's, so two
    machines of different x''d (or cos phi) on one bus take the wrong
    correction, above or below the IEC 60909-0 sum depending on their order.
    On a bus with two or more in-service gens, fold each machine's own K_G
    ratio into its impedance instead: x''d and R divided by
    (1 + x''d sin phi_r), cos phi set to 1, so pandapower's K_G is
    c_max U_n / U_rG for all of them and each impedance comes out as K_G Z.
    The peak current's fictitious R (a fixed share of X) scales with it.
    A "bus" here is the one pandapower calculates on: buses joined by a
    closed bus-bus switch are fused into one (GC-08i, ``_fused_buses``).
    A gen alone on its bus (out-of-service gens not counted) is left as
    built. Works on the short-circuit copy only: ``machine_net`` deep-copies
    the campus net first. Mutates ``net``."""
    gen = net.gen[net.gen["in_service"].astype(bool)]
    fused = _fused_buses(net)
    for root, group in gen.groupby(gen["bus"].map(fused)):
        if len(group) < 2:
            continue
        names = [str(net.bus.at[b, "name"]) for b in fused.index[fused == root]]
        machines = f"generators {', '.join(map(str, group['name']))}"
        where = (f"bus {names[0]} ({machines})" if len(names) == 1
                 else f"buses {', '.join(names)} (switch-fused; {machines})")
        if "power_station_trafo" in group and group["power_station_trafo"].notna().any():
            raise ValueError(f"{where}: a power station unit transformer on a shared bus; an IEC 60909 "
                             "power station unit is one generator behind its own transformer")
        pg = group["pg_percent"].fillna(0.0) if "pg_percent" in group else pd.Series(0.0, index=group.index)
        if group["vn_kv"].nunique() > 1 or pg.nunique() > 1:
            raise ValueError(f"{where}: generators of different rated voltage or voltage control range "
                             "share one K_G in pandapower")
        xd, cos_phi = group["xdss_pu"].astype(float), group["cos_phi"].astype(float)
        if not ((xd > 0).all() and (cos_phi > 0).all() and (cos_phi <= 1).all()):
            raise ValueError(f"{where}: x''d must be > 0 and cos phi in (0, 1] on every generator to fold "
                             "its K_G")
        rdss = group["rdss_ohm"].astype(float)
        if not (rdss >= 0).all():
            raise ValueError(f"{where}: the stator R must be finite and >= 0 on every generator to fold "
                             "its K_G")
        sin_phi = (1.0 - cos_phi ** 2) ** 0.5
        scale = 1.0 + xd * sin_phi
        net.gen.loc[group.index, "xdss_pu"] = xd / scale
        net.gen.loc[group.index, "rdss_ohm"] = rdss / scale
        net.gen.loc[group.index, "cos_phi"] = 1.0


def _sources(campus, online):
    """Every online genset and converter, with its rated MVA."""
    out = {}
    for uid, u in campus.units.iterrows():
        if u["kind"] in ("load", "ups") or (online is not None and uid not in online):
            continue
        out[uid] = float(u["s_mva"])
    return out


def _counted_in_min(campus, uid, gfl_min_case):
    if campus.units.at[uid, "kind"] == "genset":
        return False
    block = campus.island["units"].get(uid)
    if block and block.get("control") in ("gfm_droop", "gfm_vsm"):
        return True
    return gfl_min_case == "keep"


def _island_min(campus, sources, gfl_min_case, gfm_override, nets, hot=False):
    """``{bus name: (kA, why it is not calculated)}``: the current of the
    gensets and every counted converter together (E2-13), by the sequence
    networks' 3-phase solve. ``nets``: ``SEQ._net_at``'s cache. The cables
    are at their operating limit, or with ``hot`` as the fault leaves them."""
    from gridspine.static import island_sc_seq as SEQ       # no cycle at import

    out = {}
    for name in campus.net.bus["name"].astype(str):
        sn, _, settled = (
            SEQ.hot_net(campus, sources, True, gfl_min_case, name, "3ph", FH.CLEARING_S, nets, gfm_override) if hot else
            (SEQ._net_at(campus, sources, True, "min", gfl_min_case, name, nets, gfm_override), None, True))
        res = SEQ.solve_fault(sn, name, "3ph")
        out[name] = (res.ik_ka, res.note if settled else "; ".join(filter(None, [res.note, SEQ.NOT_SETTLED])))
    return out


def _island_max(campus, sources, high=False, built=None) -> dict:
    """``{bus: kA}``: the island's maximum, with the motors of ``add_motors``."""
    net = machine_net(campus, sources, island=True, case="max", high=high,
                      built=campus.units.index if built is None else built)
    names = list(net.bus["name"].astype(str))
    if net.gen["in_service"].astype(bool).any():
        VF.calc_sc(net, case="max")
        return dict(zip(names, map(float, net.res_bus_sc["ikss_ka"])))
    inj = {}
    for uid in sources:
        i = net.sgen.index[net.sgen["name"] == uid][0]
        bus = int(net.sgen.at[i, "bus"])
        inj[bus] = inj.get(bus, 0.0) + float(net.sgen.at[i, "k"]) * sources[uid] / (
            math.sqrt(3) * float(net.bus.at[bus, "vn_kv"]))
    # pandapower needs a generator to see the island; the motors are a shunt and a current each here, and the
    # two parts add up as amounts, as pandapower adds a converter's
    shunts, emf = motor_sources(campus, high, built)
    return {name: current_source_fault(net, int(b), inj, shunts=shunts).ik_ka
            + (current_source_fault(net, int(b), emf, shunts=shunts).ik_ka if emf else 0.0)
            for b, name in zip(net.bus.index, names)}


def island_fault_levels(campus, online=None, gfl_min_case=None, gfm_override=None) -> pd.DataFrame:
    """One row per bus of the islanded campus: ``ikss_max_ka`` (IEC 60909,
    or the current-source solve when no synchronous machine is online),
    ``ikss_max_high_ka`` (the same with the whole load as motors),
    ``ikss_min_ka`` and ``ikss_min_n1_ka`` (converter-aware, with the largest
    source out: ``largest_out``), and ``method_min`` (why, where a minimum is
    not calculated and so NaN). ``ikss_min_end_ka`` is the minimum with the
    cables as hot as the fault leaves them (``fault_heat``), for protection;
    the others take them at their operating limit. ``online`` is the set
    of units in the island (None: every unit). ``gfl_min_case`` defaults to
    the campus requirements', else ``drop``."""
    refuse_built(campus)
    req = campus.island.get("requirements")
    if gfl_min_case is None:
        gfl_min_case = req["gfl_min_case"] if req else "drop"
    sources = _sources(campus, online)
    if not SC.series_caps(campus.net).empty:
        from gridspine.static import island_sc_seq as SEQ   # its series-resonance guard (no cycle at import)

        for case in ("max", "min"):
            SEQ.sequence_net(campus, sources, island=True, case=case, built=online)
    ik_max = _island_max(campus, sources, built=online)
    ik_high = _island_max(campus, sources, high=True, built=online) if has_range(campus, online) else ik_max
    names = list(ik_max)
    nets = {}
    ik_min = _island_min(campus, sources, gfl_min_case, gfm_override, nets)
    ik_end = _island_min(campus, sources, gfl_min_case, gfm_override, nets, hot=True)
    largest = max(sorted(sources), key=lambda u: sources[u]) if sources else None
    rest = {u: s for u, s in sources.items() if u != largest}
    ik_n1 = (_island_min(campus, rest, gfl_min_case, gfm_override, nets) if largest
             else dict.fromkeys(names, (0.0, "")))
    rows = []
    for n in names:
        why, why_n1 = ik_min[n][1], ik_n1[n][1]
        method = (f"{NOT_CALCULATED}: {why}" if why else
                  f"{METHOD_MIN}; with one out {NOT_CALCULATED}: {why_n1}" if why_n1 else METHOD_MIN)
        if ik_end[n][1] and ik_end[n][1] != why:
            method += f"; hot cables: {ik_end[n][1]}"
        rows.append({"bus": n, "ikss_max_ka": ik_max[n], "ikss_max_high_ka": ik_high[n],
                     "ikss_min_ka": ik_min[n][0], "ikss_min_end_ka": ik_end[n][0],
                     "ikss_min_n1_ka": ik_n1[n][0],
                     "largest_out": largest, "method_min": method})
    return pd.DataFrame(rows)


# ── relays ─────────────────────────────────────────────────────────────────

RELAY_S_DEFAULT = 1.5


def _decay(campus, relay):
    """``decay(unit, x)`` for ``SEQ.relay_fault``: what is left of a genset's
    initial current x (in its rated current) at the relay's operating time.
    NaN for a genset without island data at a time-delayed relay: its
    sustained current is not known."""
    if relay["timing"] == "instantaneous":
        return lambda uid, x: mu(x, float(relay["t_min_s"]))

    def sustained(uid, x):
        block = campus.island["units"].get(uid)
        if block is None:
            return math.nan
        v = block["values"]
        return min(1.0, lam(block["excitation"], v["xd_sat"], v.get("ik_sustained_pu")) / x) if x > 0 else 1.0

    return sustained


#: The verdict of a relay that picks the fault up.
SEES = "sees the fault"


def relay_check(campus, online=None, gfl_min_case=None, sensitivity=None, as_built=None) -> pd.DataFrame:
    """One row per relay with a phase pickup: the current it sees in the island's minimum case, the cables as hot
    as the fault leaves them (``SEQ.hot_net``), every source
    solved together and the gensets' part decayed to its operating time (``SEQ.relay_fault``; ``relay_ka``;
    ``initial_ka`` before decay; every relay current is negative when it flows away from the fault), the fault's total there
    (``fault_total_ka``) and what bypasses the relay (``bypass_ka``; currents add as phasors, so the parts can
    add up to more than the total), the
    verdict at s * pickup, the grid-connected Ik''max at the fault bus and
    its ratio to the island current (the setting-group question), the
    current with the largest source out (``relay_n1_ka``, reported only: a
    feeder whose only source is out carries no fault to clear), and the
    current at each GFM current limit in ``sensitivity`` (default: the
    requirements' ``i_max_sensitivity_pu``). ``cleared_ka`` decides the verdict
    at any s: the current with the cables as hot as when the relay clears the
    fault (``island_hours._two_values``). ``as_built``: the campus of the
    grid-connected figures, where ``campus`` holds only running units. A
    screening, not a protection study."""
    refuse_built(campus)
    from gridspine.static import island_sc_seq as SEQ       # no cycle at import
    from gridspine.static.campus_sc import campus_fault_levels

    req = campus.island.get("requirements")
    if gfl_min_case is None:
        gfl_min_case = req["gfl_min_case"] if req else "drop"
    s = req["values"]["relay_sensitivity"] if req else RELAY_S_DEFAULT
    if sensitivity is None:
        sensitivity = req["values"]["i_max_sensitivity_pu"] if req else []
    sources = _sources(campus, online)
    largest = max(sorted(sources), key=lambda u: sources[u]) if sources else None
    rest = {u: v for u, v in sources.items() if u != largest}
    grid = campus_fault_levels(as_built or campus, set(campus.units.index), motors=False).set_index("bus")
    vn = dict(zip(campus.net.bus["name"].astype(str), campus.net.bus["vn_kv"].astype(float)))
    nets = {}
    rows = []
    for _, r in campus.relays.iterrows():
        if not r["i_pickup_ka"] == r["i_pickup_ka"]:          # an earth-fault relay only (island_sc_seq)
            continue
        bus, decay = r["fault_bus"], _decay(campus, r)

        need = s * float(r["i_pickup_ka"])

        def seen(units, override=None):
            """``(RelayFault, its SeqNet, settled, cleared_ka)`` with the cables as hot
            as the fault leaves them; a relay that does not see the fault does not
            clear it, so its cables reach their limit. ``cleared_ka``: its current
            with the cables as hot as they are when it clears the fault."""
            cleared = None
            for t_s in (SEQ.relay_clearing_s(r), math.inf):
                sn, _, settled = SEQ.hot_net(campus, units, True, gfl_min_case, bus, "3ph", t_s, nets, override)
                res = SEQ.relay_fault(sn, bus, r["branch"], decay)
                cleared = res.relay_ka if cleared is None else cleared
                if not res.relay_ka < need:
                    break
            return res, sn, settled, cleared

        now, hot, settled, cleared_ka = seen(sources)
        initial = SEQ.relay_fault(hot, bus, r["branch"])
        relay_ka, whole = now.relay_ka, now.total_at_relay_ka
        at_relay = f" (at the relay's {now.vn_relay_kv:g} kV)" if now.vn_relay_kv != vn[bus] else ""
        if math.isnan(relay_ka):
            no_data = sorted(u for u in sources if campus.units.at[u, "kind"] == "genset"
                             and u not in campus.island["units"])
            verdict = NOT_CALCULATED
            detail = f"no island data for {', '.join(no_data)}, so its current at the relay's time is not known"
        elif relay_ka >= need:
            verdict, detail = SEES, f"{relay_ka:.3f} kA against {need:.3f} kA (s = {s:g} x pickup)"
        else:
            verdict = "protection blind in island"
            detail = (f"{-relay_ka:.3f} kA flows through the relay away from the fault; the check "
                      "assumes a relay that acts only towards the fault"
                      if relay_ka < 0 else
                      f"blinded by infeed that bypasses the relay: it sees {relay_ka:.3f} of {whole:.3f} kA{at_relay}, "
                      f"against {need:.3f} kA" if whole >= need else
                      f"the island drives only {whole:.3f} kA into the fault{at_relay}, against {need:.3f} kA")
        if now.in_loop:
            detail += "; the relay's branch is part of a loop: direction not judged"
        if not settled:
            detail += f"; {SEQ.NOT_SETTLED}"
        grid_ik = float(grid.at[bus, "ikss_max_ka"])
        out = {"relay": r["relay"], "branch": r["branch"], "fault_bus": bus, "timing": r["timing"],
               "relay_ka": relay_ka, "initial_ka": initial.relay_ka, "fault_total_ka": now.total_ka,
               "bypass_ka": now.bypass_ka, "pickup_ka": float(r["i_pickup_ka"]), "s": s,
               "verdict": verdict, "detail": detail, "grid_ikss_max_ka": grid_ik,
               "grid_to_island": math.nan if math.isnan(relay_ka) else grid_ik / relay_ka if relay_ka > 0
               else math.inf,
               "largest_out": largest, "relay_n1_ka": seen(rest)[0].relay_ka if largest else 0.0}
        for v in sensitivity:
            out[f"relay_ka_at_{v:g}"] = seen(sources, v)[0].relay_ka
        out["cleared_ka"] = cleared_ka
        rows.append(out)
    return pd.DataFrame(rows)
