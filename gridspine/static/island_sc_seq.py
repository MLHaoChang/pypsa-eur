"""Unbalanced faults by sequence networks, grid-connected and islanded (plan I5b).

Plan: ``docs/superpowers/plans/2026-10-07-campus-island-operation.md``.

pandapower's ``fault="1ph"`` cannot be used for the island (spike 6): it adds
converter current where there is no zero-sequence path, and it gives every
``gen`` a fixed zero-sequence shunt, so genset earthing cannot be written.
This module builds the three sequence networks itself and solves each fault
as one linear system:

    Y1 dV1 + e_f I1 = I_conv        Y2 V2 + e_f I2 = 0        Y0 V0 + e_f I0 = 0

with ``V1 = c + dV1`` (IEC 60909's equivalent voltage source c Un / sqrt 3
at the fault, every machine passive behind its corrected impedance) and the
fault's own three equations:

* 3-phase: V1_f = 0, I2 = I0 = 0;
* 1-phase to earth (phase a): I1 = I2 = I0, V1_f + V2_f + V0_f = 0;
* 2-phase (b to c, clear of earth): I1 = -I2, I0 = 0, V1_f = V2_f.

So Ik1 = 3 c / |Z1 + Z2 + Z0| and Ik2 = sqrt 3 c / |Z1 + Z2| (in pu) with only
machines, and a converter adds its current through the network's
distribution factors. IEC 60909-0:2016 adds those contributions by
magnitude, and so does I5 (``ISC.PHASE_RULE``): each converter is injected
at the angle -arg Z1_fj of its transfer impedance to the fault, so its
part of V1_f is in phase with c. Without a machine (Z1 undefined) every
converter is at 0, in phase with the others. A fault the passive network cannot
carry (pure positive-sequence current sources with no negative-sequence
path) is reported as not determinable, never as a number.

**What each element is:**

* cable: series in all three; Z0 from ``r0``/``x0`` (else drafted, below);
  R at the end-of-fault temperature in the min case, as I5;
* transformer: series Zk in the positive and negative sequence; in the zero
  sequence by its windings (``Campus.windings``): earthed star to earthed
  star is series Zk + 3 Z_N each side; an earthed star against a delta is a
  shunt Zk + 3 Z_N on the star's bus; anything else is open. A network
  transformer takes K_T, a genset's unit transformer the genset's K_S/K_SO
  (uncorrected for a fault inside the unit, at the genset's own bus, as
  pandapower does); transformers keep their rated ratio (an off-nominal
  tap against the bus voltages);
* genset: a shunt K (R + j x''d) / (R2 + j x2) / (R0 + j x0) + 3 R_N, with K
  as in I5 (K_G, or K_S/K_SO behind its unit transformer for a fault
  outside the unit); unearthed: no zero-sequence shunt;
* converter: a positive-sequence current source at its mode's k (I5's rules,
  min case included); optionally a negative-sequence admittance
  ``neg_seq`` = k2 on its rating (i2 = k2 u2, the grid-code k-factor),
  with its peak current held at its limit, |I1| + |I2| <= k In: both are
  scaled down together until they fit (a fixed point, as I4's current
  limit); never a zero-sequence path;
* the grid (grid-connected only): Z1 = Z2 = c Un^2 / Sk'', Z0 from the
  operator's ``x0x`` and ``r0x0``;
* an earthing transformer: a zero-sequence shunt j x0 + 3 R_N.

Loads, line capacitance and magnetising branches are left out, as IEC 60909
does. The earth-fault current of an unearthed zone is not IEC 60909; it is
reported apart as the cables' capacitive current sqrt 3 omega C0 Un.
"""
import dataclasses
import math

import numpy as np
import pandas as pd

from gridspine.schema.contracts import ContractError
from gridspine.schema.switches import refuse_built
from gridspine.static import fault_heat as FH
from gridspine.static import island_sc as ISC
from gridspine.static import series_caps as SC
from gridspine.static.cable_r import line_r20
from gridspine.static.voltage_factor import c_factor

#: The operator a = e^(j 120 deg).
A = complex(-0.5, math.sqrt(3) / 2)
#: IEC 60909-0 resistance temperature coefficient for the min case.
ALPHA_SC = 0.004
#: A drafted cable zero sequence: R0 = R + 3 R_screen with a 25 mm2 copper
#: screen (0.727 ohm/km at 20 degC), X0 = X, C0 = C (each core screened).
R_SCREEN_OHM_PER_KM = 0.727
#: A drafted genset zero-sequence reactance, as a share of x''d.
GENSET_X0_RATIO = 0.4
FAULTS = ("1ph", "2ph", "3ph")
#: The residual-current columns of ``Fault.branch``.
RESIDUALS = ("i_e_ka", "i_e_hv_ka", "i_e_lv_ka")
#: The grid's zero-sequence shunt in ``SeqNet.earth``.
GRID = "GRID"
#: A bus's Thevenin reactance with its protection-none series capacitors in,
#: as a fraction of the one with them shorted, below which ``sequence_net``
#: refuses the capacitors (series resonance; ``_resonance_guard``). 0.2: a
#: capacitor may cancel up to 80 % of the reactance in front of a bus.
RESONANCE_X_FLOOR = 0.2
#: The condition number above which a part's positive-sequence admittance
#: counts as singular (no shunt to earth) in ``_resonance_guard``.
SINGULAR_COND = 1e12
METHOD = "sequence networks (IEC 60909 equivalent source; converters as in I5)"
NO_EARTH = "no earth reference"
NO_NEG = ("not determinable: no negative-sequence path, so the fault current is set by the converters' "
          "unbalanced-fault control (neg_seq), not by the network")
BLIND_E = "earth-fault protection blind in island"
SEES_E = "sees the earth fault"

LEDGER = (
    "island_sc_seq: transformer phase shifts are not modelled; fault-bus currents and residual currents do not "
    "depend on them in a network without phase-shift loops",
    "island_sc_seq: a transformer's zero-sequence impedance is its Zk (vk0 = vk, assumed); magnetising branches "
    "are open (a three-limb core's zero-sequence magnetising path is neglected)",
    "island_sc_seq: a cable without zero-sequence data is drafted R0 = R + 3 x 0.727 ohm/km, X0 = X, C0 = C "
    "(assumed: a 25 mm2 copper screen bonded both ends)",
    "island_sc_seq: a genset without x2_pu / x0_pu takes x2 = x''d and x0 = 0.4 x''d (assumed); one without "
    "island data is unearthed (assumed)",
    "island_sc_seq: the grid's zero sequence without x0x / r0x0 is X0 = X1, R0/X0 = R/X (assumed, earthed)",
    "island_sc_seq: a converter with neg_seq keeps |I1| + |I2| within its limit by scaling both together "
    "(first pass; real controls set their own priority between the sequences)",
    "island_sc_seq: the earth-fault current is its initial value; a genset's decrement is not applied",
    "island_sc_seq: a STATCOM feeds the max case as in I5 and is left out of the min case",
    "island_sc_seq: an unearthed zone's earth-fault current is the cables' capacitive current at Un, "
    "not IEC 60909",
    "island_sc_seq: a bypassed series capacitor is a short (IEC 60909-0 neglects a capacitor with a "
    "voltage-limiting device in parallel): its two buses are one node, and the bypass device's current "
    "(its duty) is not reported",
    "island_sc_seq: a series capacitor with protection none is r - jXc in the positive, negative and zero "
    "sequence; one that leaves a bus less than RESONANCE_X_FLOOR (0.2) of its reactance with the capacitor "
    "shorted, in the positive or the zero sequence, is refused as a series resonance (a part whose admittance "
    "matrix, or positive-sequence one, has a condition number above SINGULAR_COND, 1e12, counts as having no "
    "shunt to earth or only current sources and is not checked: current-limited)",
)


@dataclasses.dataclass
class Branch:
    name: str
    kind: str                    # line, trafo or series_cap
    i: int
    j: int
    y1: complex                  # series, positive and negative sequence (on the j side's base)
    y0: complex | None = None    # series, zero sequence
    shunt0: tuple | None = None  # (bus, y): a transformer's zero-sequence shunt on its earthed star side
    t: float = 1.0               # off-nominal ratio at the i side (a transformer's rated against its buses')

    def current(self, y, v):
        """The branch current at its i side, pu, for series admittance ``y``."""
        return y / self.t ** 2 * v[self.i] - y / self.t * v[self.j]

    def lv_per_hv(self, vn):
        """The kA at the j side of 1 kA at the i side: a transformer's rated ratio, 1 for a line."""
        return self.t * vn[self.i] / vn[self.j]


@dataclasses.dataclass
class SeqNet:
    buses: list                  # bus names, in net order
    vn: np.ndarray               # kV, by node
    y1: np.ndarray               # pu on sbase
    y2: np.ndarray
    y0: np.ndarray
    inj: np.ndarray              # fixed positive-sequence current sources (STATCOMs), pu, in phase
    conv: list                   # converters: (unit, bus, i_pu, y2_pu): current source and neg_seq admittance
    branches: list
    earth: dict                  # bus -> [(element, assumed)] zero-sequence shunts to earth
    c0_f: dict                   # line name -> its zero-sequence capacitance, farad
    case: str
    sbase: float
    f_hz: float
    node: dict                   # bus name -> node, the index of the matrices (a bypassed series capacitor's
                                 # buses share one)
    machines: list = dataclasses.field(default_factory=list)   # gensets: (unit, node, positive-sequence shunt
                                 # in y1 in pu, rated MVA)


@dataclasses.dataclass
class Fault:
    fault: str
    bus: str
    ik_ka: float                 # the fault current (1ph: 3 I0; 2ph: phase b; 3ph: I1); NaN if not determinable
    earth_ka: float              # 3 I0 at the fault
    determinable: bool
    earth_path: bool
    note: str
    branch: pd.DataFrame         # branch, kind, i_e_ka (residual 3 I0, where it flows) and the same at the
                                 # branch's two ends, i_e_hv_ka (from / HV) and i_e_lv_ka (to / LV); i_ka (its
                                 # largest phase current at the i side)

    def residual_ka(self, branch, side=None) -> float:
        """The residual current a relay on ``branch`` measures, on ``side`` (``hv`` or ``lv``) of a transformer."""
        row = self.branch.set_index("branch").loc[branch]
        return float(row[f"i_e_{side}_ka" if side else "i_e_ka"])


@dataclasses.dataclass
class RelayFault:
    """A 3-phase fault as the relay on one branch sees it (``relay_fault``)."""
    relay_ka: float              # on the relay's side of its branch; negative: away from the fault
    total_ka: float              # the fault current, at the fault bus's voltage
    total_at_relay_ka: float     # the same current brought to the relay's voltage by the transformers' ratios
    bypass_ka: float             # the part of it that does not pass the relay, at the fault bus's voltage
    vn_relay_kv: float           # the nominal voltage at the relay
    in_loop: bool                # the branch is in a loop, so no side of it is the fault's: direction not judged


def _p(campus, element, param):
    p = campus.params
    row = p[(p["element"] == element) & (p["param"] == param)]
    return float(row["value"].iloc[0]) if len(row) else None


def _assumed(campus, element):
    return any(a.startswith(f"{element}:") for a in campus.assumptions)


#: A transformer with no ``Campus.windings`` entry: Dyn11, the LV star solidly earthed (assumed).
DEFAULT_WINDINGS = {"hv": "D", "hv_earth": None, "lv": "Y", "lv_earth": "solid"}


def line_zero_seq(campus, name, r, x, c):
    """``(r0, x0, c0, drafted)`` of line ``name`` per km (ohm, ohm, nF): the
    campus's ``r0_ohm_per_km`` / ``x0_ohm_per_km`` / ``c0_nf_per_km``, each
    missing one drafted from the positive sequence ``r``, ``x``, ``c`` as
    R0 = R + 3 R_SCREEN_OHM_PER_KM, X0 = X, C0 = C. ``drafted`` is True when
    any one was."""
    r0, x0, c0 = (_p(campus, name, f) for f in ("r0_ohm_per_km", "x0_ohm_per_km", "c0_nf_per_km"))
    drafted = r0 is None or x0 is None or c0 is None
    r0 = r + 3.0 * R_SCREEN_OHM_PER_KM if r0 is None else r0
    x0 = x if x0 is None else x0
    c0 = c if c0 is None else c0
    return r0, x0, c0, drafted


def grid_zero_seq(campus, pcc, case, x1, rx):
    """``(z0, drafted)``: the grid's zero-sequence impedance at bus ``pcc``
    from its ``x0x_<case>`` and ``r0x0_<case>``, else X0 = X1 and R0/X0 = R/X
    (``drafted`` True when ``x0x`` is missing). Same unit as ``x1``."""
    x0x, r0x0 = _p(campus, pcc, f"x0x_{case}"), _p(campus, pcc, f"r0x0_{case}")
    x0 = (1.0 if x0x is None else x0x) * x1
    return complex((rx if r0x0 is None else r0x0) * x0, x0), x0x is None


def genset_seq(block, xd):
    """``(x2, x0, earthing, r_n_ohm)`` of a genset from its island block
    (None when it has none): x2 = ``x2_pu`` else x''d, x0 = ``x0_pu`` else
    GENSET_X0_RATIO x''d (pu on the unit's rating), the neutral earthing
    (``isolated`` without a block) and its resistance in ohm (0 when solid,
    None when isolated)."""
    vals = block["values"] if block else {}
    earthing = block["neutral_earthing"] if block else "isolated"
    rn = None if earthing == "isolated" else (vals["r_n_ohm"] if earthing == "resistance" else 0.0)
    return vals.get("x2_pu", xd), vals.get("x0_pu", GENSET_X0_RATIO * xd), earthing, rn


def trafo_neutral_ohm(campus, name, windings, side):
    """The neutral resistance in ohm of transformer ``name``'s ``side``
    (``hv`` or ``lv``) star: ``r_n_<side>_ohm`` when resistance-earthed, 0
    when solid, None when the winding has no earthed neutral."""
    e = windings[f"{side}_earth"]
    if e not in ("solid", "resistance"):
        return None
    return _p(campus, name, f"r_n_{side}_ohm") if e == "resistance" else 0.0


def _unit_trafos(campus, sources):
    """``{transformer index: genset id}`` for the online gensets behind their
    own unit transformer (the rule of ``ISC.machine_net``)."""
    net, out = campus.net, {}
    for uid in sources:
        block = campus.island["units"].get(uid)
        if campus.units.at[uid, "kind"] != "genset" or not (block and block.get("unit_transformer")):
            continue
        bus = int(net.bus.index[net.bus["name"] == campus.units.at[uid, "bus"]][0])
        tr = net.trafo.index[(net.trafo["lv_bus"] == bus) & net.trafo["in_service"].astype(bool)]
        if len(tr) != 1:
            raise ValueError(f"genset {uid} has unit_transformer set, but its bus has {len(tr)} step-up "
                             "transformers; it needs exactly one")
        out[int(tr[0])] = uid
    return out


def _x_own(net, k):
    """A transformer's short-circuit reactance in pu of its own rating."""
    zk, rk = float(net.trafo.at[k, "vk_percent"]) / 100.0, float(net.trafo.at[k, "vkr_percent"]) / 100.0
    return math.sqrt(zk ** 2 - rk ** 2)


def genset_k(campus, uid, unit_trafo=None):
    """IEC 60909's correction for a genset: K_G, or K_S / K_SO behind its
    unit transformer (index ``unit_trafo``), as pandapower applies them."""
    refuse_built(campus)
    net = campus.net
    block = campus.island["units"].get(uid)
    xd = ISC._param(campus, uid, "xd_pp")
    cos_phi = block["values"]["cos_phi_r"] if block else ISC.GENSET_COS_PHI
    sin_phi = math.sqrt(1.0 - cos_phi ** 2)
    if unit_trafo is None:
        return 1.1 / (1.0 + xd * sin_phi)
    t = net.trafo.loc[unit_trafo]
    u_nq = float(net.bus.at[int(t["hv_bus"]), "vn_kv"])
    u_rg = float(net.bus.at[int(t["lv_bus"]), "vn_kv"])
    ratio = (u_nq / u_rg) * (float(t["vn_lv_kv"]) / float(t["vn_hv_kv"]))
    if block.get("unit_transformer_oltc"):
        return ratio ** 2 * 1.1 / (1.0 + abs(xd - _x_own(net, unit_trafo)) * sin_phi)
    return ratio * 1.1 / (1.0 + xd * sin_phi)


def sequence_net(campus, sources, island=True, case="max", gfl_min_case="drop", gfm_override=None,
                 inside=None, theta=None) -> SeqNet:
    """The three sequence networks of the campus with ``sources`` online
    (``{unit: MVA}``, as ``ISC._sources``), islanded or grid-connected.
    ``inside`` is a fault bus inside a power station unit (a genset's own
    bus behind its unit transformer): that unit then takes K_G and its
    transformer no correction. ``theta`` is ``{cable: degC}`` for the minimum
    case (``hot_net``); a cable it does not name is at its operating limit."""
    refuse_built(campus)
    theta = theta or {}
    net = campus.net
    sbase = float(net.sn_mva)
    caps = SC.fault_branches(net, sbase, "sequence networks (unbalanced faults, earthing)")
    # a bypassed series capacitor is a short (IEC 60909-0): its buses are one node
    rep = SC.fused(caps)
    names = [str(b) for b in net.bus["name"]]
    nodes = list(dict.fromkeys(rep.get(int(b), int(b)) for b in net.bus.index))
    pos = {b: k for k, b in enumerate(nodes)}
    at = {int(b): pos[rep.get(int(b), int(b))] for b in net.bus.index}
    by_name = {}
    for b, nm in zip(net.bus.index, names):
        by_name.setdefault(nm, at[int(b)])
    vn = np.array([float(net.bus.at[b, "vn_kv"]) for b in nodes])
    zb = vn ** 2 / sbase
    n = len(nodes)
    y1, y2, y0 = (np.zeros((n, n), dtype=complex) for _ in range(3))
    inj = np.zeros(n, dtype=complex)
    earth = {k: [] for k in range(n)}
    branches, c0_f, conv, machines = [], {}, [], []

    def series(y, a, b, yb, t=1.0):
        y[a, a] += yb / t ** 2
        y[b, b] += yb
        y[a, b] -= yb / t
        y[b, a] -= yb / t

    for k in net.line.index[net.line["in_service"].astype(bool)]:
        name = str(net.line.at[k, "name"])
        f_t = 1.0 + ALPHA_SC * (theta.get(name, FH.THETA_START_C) - 20.0) if case == "min" else 1.0
        a, b = at[int(net.line.at[k, "from_bus"])], at[int(net.line.at[k, "to_bus"])]
        length, par = float(net.line.at[k, "length_km"]), float(net.line.at[k, "parallel"])
        r, x = line_r20(net.line.loc[k]), float(net.line.at[k, "x_ohm_per_km"])   # LG-05: IEC 60909 at 20 degC
        r0, x0, c0, _ = line_zero_seq(campus, name, r, x, float(net.line.at[k, "c_nf_per_km"]))
        yb1 = 1.0 / (complex(r * f_t, x) * length / par / zb[a])
        yb0 = 1.0 / (complex(r0 * f_t, x0) * length / par / zb[a])
        series(y1, a, b, yb1)
        series(y2, a, b, yb1)
        series(y0, a, b, yb0)
        branches.append(Branch(name, "line", a, b, yb1, y0=yb0))
        c0_f[name] = c0 * 1e-9 * length * par

    # a series capacitor with protection none, one per phase: the same -jXc in every sequence
    for name, i, j, z in caps:
        if z is None:
            continue
        a, b = at[i], at[j]
        for y in (y1, y2, y0):
            series(y, a, b, 1.0 / z)
        branches.append(Branch(name, "series_cap", a, b, 1.0 / z, y0=1.0 / z))

    units = _unit_trafos(campus, sources)
    for k in net.trafo.index[net.trafo["in_service"].astype(bool)]:
        name = str(net.trafo.at[k, "name"])
        a, b = at[int(net.trafo.at[k, "hv_bus"])], at[int(net.trafo.at[k, "lv_bus"])]
        sn = float(net.trafo.at[k, "sn_mva"]) * float(net.trafo.at[k, "parallel"])
        hv_t, lv_t = float(net.trafo.at[k, "vn_hv_kv"]), float(net.trafo.at[k, "vn_lv_kv"])
        # Zk on the LV bus's base at the rated LV voltage; the rated ratio is an off-nominal tap at HV
        zk = float(net.trafo.at[k, "vk_percent"]) / 100.0 * sbase / sn * (lv_t / vn[b]) ** 2
        rk = float(net.trafo.at[k, "vkr_percent"]) / 100.0 * sbase / sn * (lv_t / vn[b]) ** 2
        t = (hv_t / vn[a]) / (lv_t / vn[b])
        if k in units:
            corr = 1.0 if campus.units.at[units[k], "bus"] == inside else genset_k(campus, units[k], k)
        else:
            corr = 0.95 * 1.1 / (1.0 + 0.6 * _x_own(net, k))           # K_T, network transformer
        z = corr * complex(rk, math.sqrt(zk ** 2 - rk ** 2))
        series(y1, a, b, 1.0 / z, t)
        series(y2, a, b, 1.0 / z, t)
        br = Branch(name, "trafo", a, b, 1.0 / z, t=t)
        w = campus.windings.get(name, DEFAULT_WINDINGS)
        zn = {}
        for side, bus in (("hv", a), ("lv", b)):
            rn = trafo_neutral_ohm(campus, name, w, side)
            if rn is not None:
                zn[side] = 3.0 * rn / zb[bus]
        assumed = _assumed(campus, name)
        if "hv" in zn and "lv" in zn:
            br.y0 = 1.0 / (z + zn["hv"] / t ** 2 + zn["lv"])
            series(y0, a, b, br.y0, t)
        elif "hv" in zn and w["lv"] == "D":
            br.shunt0 = (a, 1.0 / (t ** 2 * z + zn["hv"]))
        elif "lv" in zn and w["hv"] == "D":
            br.shunt0 = (b, 1.0 / (z + zn["lv"]))
        if br.shunt0 is not None:
            y0[br.shunt0[0], br.shunt0[0]] += br.shunt0[1]
            earth[br.shunt0[0]].append((name, assumed))
        branches.append(br)

    if not island:
        for k in net.ext_grid.index[net.ext_grid["in_service"].astype(bool)]:
            bus = at[int(net.ext_grid.at[k, "bus"])]
            s_sc = float(net.ext_grid.at[k, f"s_sc_{case}_mva"])
            rx = float(net.ext_grid.at[k, f"rx_{case}"])
            zabs = c_factor(vn[bus], case) * sbase / s_sc
            x1 = zabs / math.sqrt(1.0 + rx ** 2)
            y1[bus, bus] += 1.0 / complex(rx * x1, x1)
            y2[bus, bus] += 1.0 / complex(rx * x1, x1)
            pcc = str(net.bus.at[int(net.ext_grid.at[k, "bus"]), "name"])
            z0, drafted = grid_zero_seq(campus, pcc, case, x1, rx)
            y0[bus, bus] += 1.0 / z0
            earth[bus].append((GRID, drafted))

    for uid, s_mva in sources.items():
        u = campus.units.loc[uid]
        bus = by_name[str(u["bus"])]
        block = campus.island["units"].get(uid)
        if u["kind"] == "genset":
            xd, rx = ISC._param(campus, uid, "xd_pp"), ISC._param(campus, uid, "rx_sc")
            unit_trafo = next((k for k, g in units.items() if g == uid), None)
            kg = genset_k(campus, uid, None if u["bus"] == inside else unit_trafo)
            x2, x0, earthing, rn = genset_seq(block, xd)
            y_g = 1.0 / (kg * complex(rx * xd, xd) * sbase / s_mva)
            y1[bus, bus] += y_g
            machines.append((uid, bus, y_g, s_mva))
            y2[bus, bus] += 1.0 / (kg * complex(rx * x2, x2) * sbase / s_mva)
            if earthing != "isolated":
                y0[bus, bus] += 1.0 / (kg * complex(rx * x0, x0) * sbase / s_mva + 3.0 * rn / zb[bus])
                earth[bus].append((uid, False))
            continue
        if case == "min" and not ISC._counted_in_min(campus, uid, gfl_min_case):
            continue
        k2 = (block or {}).get("values", {}).get("neg_seq", 0.0)
        conv.append((uid, bus, ISC.converter_k(campus, uid, case, gfm_override) * s_mva / sbase,
                     -1j * k2 * s_mva / sbase))

    if case == "max":
        for i in net.sgen.index[net.sgen["in_service"].astype(bool)]:
            if str(net.sgen.at[i, "name"]) in campus.units.index:
                continue
            inj[at[int(net.sgen.at[i, "bus"])]] += float(net.sgen.at[i, "k"]) * float(net.sgen.at[i, "sn_mva"]) / sbase

    for name, row in campus.earthing_transformers.iterrows():
        bus = by_name[row["bus"]]
        rn = 0.0 if row["r_n_ohm"] != row["r_n_ohm"] else float(row["r_n_ohm"])
        y0[bus, bus] += 1.0 / (complex(3.0 * rn, float(row["x0_ohm"])) / zb[bus])
        earth[bus].append((name, False))

    sn = SeqNet(names, vn, y1, y2, y0, inj, conv, branches, earth, c0_f, case, sbase, float(net.f_hz), by_name,
                machines)
    _resonance_guard(sn)
    return sn


def _resonance_guard(sn):
    """Refuse a series capacitor with protection none that (nearly) cancels
    the reactance in front of a bus, in the positive or the zero sequence:
    in each part of that sequence's network holding one, each bus's
    Thevenin reactance with the capacitors as built must be at least
    ``RESONANCE_X_FLOOR`` times the one with them shorted (their buses fused,
    exact). Below that, or negative, the fault level runs away (series
    resonance at the fundamental), so the capacitor is named. A part whose
    admittance matrix, or whose positive-sequence one, is singular
    (condition number above ``SINGULAR_COND``: no shunt to earth, or only
    current sources such as an inverter-only island) is current-limited and
    left alone."""
    caps = [br for br in sn.branches if br.kind == "series_cap"]
    if not caps:
        return
    n = len(sn.vn)
    node_of = SC.fused([(br.name, br.i, br.j, None) for br in caps])   # node -> its shorted node
    merged = sorted({node_of.get(k, k) for k in range(n)})
    col = {k: merged.index(node_of.get(k, k)) for k in range(n)}
    fuse = np.zeros((n, len(merged)))
    for k in range(n):
        fuse[k, col[k]] = 1.0
    name_of = {}
    for nm, k in sn.node.items():
        name_of.setdefault(k, nm)
    for seq, y_built, zero in (("positive", sn.y1, False), ("zero", sn.y0, True)):
        y_open = y_built.copy()
        for br in caps:
            yb = br.y0 if zero else br.y1
            y_open[br.i, br.i] -= yb
            y_open[br.j, br.j] -= yb
            y_open[br.i, br.j] += yb
            y_open[br.j, br.i] += yb
        y_shorted = fuse.T @ y_open @ fuse
        done = set()
        for br in caps:
            if br.i in done:
                continue
            part = _component(sn, br.i, zero=zero)
            done.update(part)
            y_part = y_built[np.ix_(part, part)]
            pos = _component(sn, br.i)
            if max(np.linalg.cond(y_part), np.linalg.cond(sn.y1[np.ix_(pos, pos)])) > SINGULAR_COND:
                continue                                    # current sources only, or no earth: current-limited
            x_built = np.diag(np.linalg.inv(y_part)).imag
            cols = sorted({col[k] for k in part})
            z_shorted = np.linalg.inv(y_shorted[np.ix_(cols, cols)])
            x_shorted = {c: z_shorted[m, m].imag for m, c in enumerate(cols)}
            for m, k in enumerate(part):
                ref = x_shorted[col[k]]
                if ref > 0 and x_built[m] < RESONANCE_X_FLOOR * ref:
                    names = sorted(c.name for c in caps if c.i in part)
                    raise ContractError(
                        f"sequence networks: series capacitor(s) {names} cancel the {seq}-sequence reactance in "
                        f"front of bus {name_of[k]} (X {x_built[m]:.4g} pu with them, {ref:.4g} pu with them "
                        f"shorted, below {RESONANCE_X_FLOOR} x): series resonance at the fundamental, fault "
                        f"level not judged"
                    )


def _component(sn, start, zero=False, without=None):
    """The buses reached from ``start`` through series branches (the zero
    sequence's series branches only, with ``zero``), not through the branch
    ``without``."""
    adj = {}
    for br in sn.branches:
        if br is without or (zero and br.y0 is None):
            continue
        adj.setdefault(br.i, set()).add(br.j)
        adj.setdefault(br.j, set()).add(br.i)
    seen, todo = {start}, [start]
    while todo:
        for nxt in adj.get(todo.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return sorted(seen)


def earth_zone(sn, bus):
    """``(earthed, rests_on_assumed, zone)``: whether the zero-sequence zone
    of ``bus`` has a path to earth, and whether every such path is assumed."""
    zone = _component(sn, bus, zero=True)
    shunts = [s for b in zone for s in sn.earth[b]]
    return bool(shunts), bool(shunts) and all(a for _, a in shunts), zone


def capacitive_earth_ka(sn, zone):
    """The earth-fault current of an unearthed zone: sqrt 3 omega C0 Un,
    C0 the zone's cable capacitance to earth per phase (not IEC 60909)."""
    zone = set(zone)
    c0 = sum(sn.c0_f[br.name] for br in sn.branches if br.kind == "line" and br.i in zone)
    un_kv = sn.vn[min(zone)]
    return math.sqrt(3.0) * 2.0 * math.pi * sn.f_hz * c0 * un_kv           # kV * S = kA


MAX_LIMIT_ITER = 100


def _rotation(sn, comp, f):
    """``e^(-j arg Z1_fj)`` for every bus j of ``comp``, so that a current
    injected there adds to the fault in phase with the equivalent source;
    ones without a machine in the positive sequence."""
    y = sn.y1[np.ix_(comp, comp)]
    if np.linalg.cond(y) > 1e12:
        return np.ones(len(comp), dtype=complex)
    z = np.linalg.inv(y)[f]
    return np.exp(-1j * np.angle(z))


def _linear(sn, comp, f, fault, c, scale, rot):
    """The solution vector ``[dV1, V2, V0, I1, I2, I0]`` over ``comp`` with
    each converter scaled by ``scale``, or None when the passive network
    cannot carry the fault (the system is inconsistent). A consistent
    system has unique fault currents: a floating sequence network's KCL
    forces its current to zero, and otherwise (Z1 + Z2 + Z0) I = 0 (or its
    two-phase form) does; only node voltages of floating parts are free,
    and branch currents do not see them."""
    n = len(comp)
    ix = np.ix_(comp, comp)
    y2 = sn.y2.copy()
    inj = sn.inj.copy()
    for uid, b, i_pu, y2c in sn.conv:
        inj[b] += scale[uid] * i_pu
        y2[b, b] += scale[uid] * y2c
    m = np.zeros((3 * n + 3, 3 * n + 3), dtype=complex)
    rhs = np.zeros(3 * n + 3, dtype=complex)
    for s, y in enumerate((sn.y1, y2, sn.y0)):
        m[s * n:(s + 1) * n, s * n:(s + 1) * n] = y[ix]
        m[s * n + f, 3 * n + s] = 1.0
    rhs[:n] = [inj[b] * rot[k] for k, b in enumerate(comp)]
    i1, i2, i0 = 3 * n, 3 * n + 1, 3 * n + 2
    r = 3 * n
    if fault == "3ph":
        m[r, f], rhs[r] = 1.0, -c
        m[r + 1, i2] = 1.0
        m[r + 2, i0] = 1.0
    elif fault == "1ph":
        m[r, i1], m[r, i2] = 1.0, -1.0
        m[r + 1, i1], m[r + 1, i0] = 1.0, -1.0
        m[r + 2, f], m[r + 2, n + f], m[r + 2, 2 * n + f], rhs[r + 2] = 1.0, 1.0, 1.0, -c
    else:
        m[r, i1], m[r, i2] = 1.0, 1.0
        m[r + 1, i0] = 1.0
        m[r + 2, f], m[r + 2, n + f], rhs[r + 2] = 1.0, -1.0, -c
    x, *_ = np.linalg.lstsq(m, rhs, rcond=None)
    if np.linalg.norm(m @ x - rhs) > 1e-8 * (np.linalg.norm(m) * np.linalg.norm(x) + np.linalg.norm(rhs)):
        return None
    return x


def solve_fault(sn, bus, fault) -> Fault:
    """One bolted fault of kind ``fault`` at bus name ``bus``."""
    if fault not in FAULTS:
        raise ValueError(f"fault must be one of {FAULTS}, got {fault!r}")
    f_all = sn.node[bus]
    comp = _component(sn, f_all)
    pos = {b: k for k, b in enumerate(comp)}
    n, f = len(comp), pos[f_all]
    ibase = sn.sbase / (math.sqrt(3.0) * sn.vn[f_all])
    earthed = earth_zone(sn, f_all)[0]
    zero_rows = [{"branch": br.name, "kind": br.kind, **dict.fromkeys((*RESIDUALS, "i_ka"), 0.0)} for br in sn.branches]
    if fault == "1ph" and not earthed:
        return Fault(fault, bus, 0.0, 0.0, True, False, NO_EARTH, pd.DataFrame(zero_rows, columns=["branch", "kind", *RESIDUALS, "i_ka"]))
    c = c_factor(sn.vn[f_all], sn.case)
    scale = {uid: 1.0 for uid, *_ in sn.conv}
    rot = _rotation(sn, comp, f)
    for _ in range(MAX_LIMIT_ITER):
        x = _linear(sn, comp, f, fault, c, scale, rot)
        if x is None:
            nan = pd.DataFrame([{**row, **dict.fromkeys((*RESIDUALS, "i_ka"), math.nan)} for row in zero_rows],
                               columns=["branch", "kind", *RESIDUALS, "i_ka"])
            return Fault(fault, bus, math.nan, math.nan, False, earthed, NO_NEG, nan)
        new = {}
        for uid, b, i_pu, y2c in sn.conv:
            if not i_pu or not y2c or b not in pos:
                new[uid] = 1.0
                continue
            peak = scale[uid] * (i_pu + abs(y2c * x[n + pos[b]]))
            new[uid] = scale[uid] * i_pu / peak
        if all(abs(new[u] - scale[u]) < 1e-10 for u in scale):
            break
        scale = new
    else:
        raise RuntimeError(f"the converter current limits did not settle for a {fault} fault at {bus}")
    i1, i2, i0 = 3 * n, 3 * n + 1, 3 * n + 2
    s1, s2, s0 = x[i1], x[i2], x[i0]
    phase = {"3ph": s1, "1ph": s1 + s2 + s0, "2ph": A ** 2 * s1 + A * s2 + s0}[fault]
    v1, v2, v0 = (np.zeros(len(sn.vn), dtype=complex) for _ in range(3))
    v1[comp], v2[comp], v0[comp] = x[:n], x[n:2 * n], x[2 * n:3 * n]
    rows = []
    for br in sn.branches:
        ends = [0.0, 0.0]                                                  # its from / HV end and its to / LV end
        if br.i not in pos:
            i_e = 0.0
        elif br.y0 is not None:
            i_e = 3.0 * abs(br.current(br.y0, v0)) * sn.sbase / (math.sqrt(3.0) * sn.vn[br.i])
            ends = [i_e, i_e * br.lv_per_hv(sn.vn)]
        elif br.shunt0 is not None:
            b = br.shunt0[0]
            i_e = 3.0 * abs(br.shunt0[1] * v0[b]) * sn.sbase / (math.sqrt(3.0) * sn.vn[b])
            ends[0 if b == br.i else 1] = i_e                              # none in the lines of a delta
        else:
            i_e = 0.0
        i_ph = 0.0
        if br.i in pos:
            p1, p2, p0 = br.current(br.y1, v1), br.current(br.y1, v2), br.current(br.y0, v0) if br.y0 is not None else 0.0
            i_ph = (max(abs(p1 + p2 + p0), abs(A ** 2 * p1 + A * p2 + p0), abs(A * p1 + A ** 2 * p2 + p0))
                    * sn.sbase / (math.sqrt(3.0) * sn.vn[br.i]))
        rows.append({"branch": br.name, "kind": br.kind, **dict(zip(RESIDUALS, map(float, (i_e, *ends)))),
                     "i_ka": float(i_ph)})
    return Fault(fault, bus, float(abs(phase) * ibase), float(abs(3.0 * s0) * ibase), True, earthed, "",
                 pd.DataFrame(rows, columns=["branch", "kind", *RESIDUALS, "i_ka"]))


def relay_fault(sn, bus, branch, decay=None, side=None) -> RelayFault:
    """A bolted 3-phase fault at bus name ``bus`` of an island, with every
    source at once, as the relay on ``branch`` sees it at its operating time.

    Two parts add as phasors, in the network with the fault bus at 0 V:

    * the gensets: each one's current with all gensets and no converter, times
      ``decay(unit, x)``, x that current over its rated current. IEC 60909's
      mu and lambda belong to a machine's own terminal current, and the
      converters' backflow is not part of it (GK GridSpine, 2026-12-22);
    * the converters, through the network with the gensets passive in it, so
      the part that flows back into a genset does not reach the fault. They
      are current-limited: no decay.

    Without ``decay`` it is ``solve_fault(sn, bus, "3ph")``, whose voltage
    factor and phases it takes. A ``decay`` of NaN makes every current NaN.
    ``side``: the winding of a transformer the relay measures at, ``hv`` or ``lv`` (else the branch's from / HV side)."""
    f_all = sn.node[bus]
    comp = _component(sn, f_all)
    pos = {b: k for k, b in enumerate(comp)}
    f, n = pos[f_all], len(comp)
    keep = [k for k in range(n) if k != f]
    machines = [m for m in sn.machines if m[1] in pos]
    y = sn.y1[np.ix_(comp, comp)]                                          # the machines passive in it
    y_no_machines = y.copy()
    for _, b, y_g, _ in machines:
        y_no_machines[pos[b], pos[b]] -= y_g

    def solve(y, v_f, inj):
        v = np.full(n, v_f, dtype=complex)
        if keep:
            v[keep] = np.linalg.solve(y[np.ix_(keep, keep)], inj[keep] - y[keep, f] * v_f)
        return v, inj[f] - y[f] @ v                                       # the node voltages, the current into the fault

    c = c_factor(sn.vn[f_all], sn.case)
    v, _ = solve(y, -c, np.zeros(n, dtype=complex))
    inj_g = np.zeros(n, dtype=complex)
    for uid, b, y_g, s_mva in machines:
        i = -y_g * v[pos[b]]
        inj_g[pos[b]] += i * (1.0 if decay is None else decay(uid, abs(i) * sn.sbase / s_mva))
    inj_c = sn.inj[comp].copy()
    for _, b, i_pu, _ in sn.conv:
        if b in pos:
            inj_c[pos[b]] += i_pu
    v_g, i_g = solve(y_no_machines, -c, inj_g)
    v_c, i_c = solve(y, 0.0, inj_c * _rotation(sn, comp, f))
    total = i_g + i_c

    br = next(b for b in sn.branches if b.name == branch)
    ibase_f = sn.sbase / (math.sqrt(3.0) * sn.vn[f_all])
    # everything below is at the branch's from / HV side; the rated ratio brings it to the relay's
    end_r, to_side = (br.j, br.lv_per_hv(sn.vn)) if side == "lv" else (br.i, 1.0)
    ibase_r = sn.sbase / (math.sqrt(3.0) * sn.vn[br.i]) * to_side
    whole = float(abs(total))
    vn_r = float(sn.vn[end_r])
    if math.isnan(whole):                                                  # a genset's current is not known
        return RelayFault(math.nan, math.nan, math.nan, math.nan, vn_r, False)
    if br.i not in pos:
        return RelayFault(0.0, whole * ibase_f, whole * ibase_r, whole * ibase_f, vn_r, False)
    volt = np.zeros(len(sn.vn), dtype=complex)
    volt[comp] = v_g + v_c
    into_i, out_of_j = br.current(br.y1, volt), br.y1 * (volt[br.i] / br.t - volt[br.j])
    i_side = _component(sn, br.i, without=br)
    in_loop = br.j in i_side
    if f_all in i_side and not in_loop:                                    # the fault is on the relay's own side
        seen, leaves, end, ratio = -into_i, -into_i, br.i, 1.0
    else:
        seen, leaves, end, ratio = into_i, out_of_j, br.j, br.t
    toward = (seen * total.conjugate()).real
    if in_loop and toward < 0:
        seen, leaves, toward = -seen, -leaves, -toward
    # what 1 pu leaving the relay's branch is at the fault: 1, but for transformers off their nominal ratio
    one = np.zeros(n, dtype=complex)
    one[pos[end]] = 1.0
    at_fault = solve(y_no_machines, 0.0, one)[1]
    if abs(seen) <= 1e-9 * whole:                                          # rounding, not a current with a direction
        relay = 0.0
    else:
        relay = float(math.copysign(abs(seen), toward)) * ibase_r
    return RelayFault(relay, whole * ibase_f, float(abs(total / at_fault)) / ratio * ibase_r,
                      float(abs(total - leaves * at_fault)) * ibase_f, vn_r, in_loop)


# ── the studies ─────────────────────────────────────────────────────────────

def _unit_buses(campus, sources):
    """The own buses of the online gensets behind their unit transformers."""
    return {campus.units.at[g, "bus"] for g in _unit_trafos(campus, sources).values()}


def _net_at(campus, sources, island, case, gfl, bus, cache, gfm_override=None):
    """The sequence networks for a fault at ``bus`` (``inside`` a power
    station unit when it is one's own bus), memoised in ``cache``, which
    serves one campus."""
    inside = bus if bus in _unit_buses(campus, sources) else None
    key = (inside, island, case, gfl, gfm_override, frozenset(sources.items()))
    if key not in cache:
        cache[key] = sequence_net(campus, sources, island, case, gfl, gfm_override, inside=inside)
    return cache[key]


def hot_net(campus, sources, island, gfl, bus, fault, t_s, cache, gfm_override=None):
    """``(SeqNet, {cable: degC}, settled)``: the minimum case for a ``fault``
    at ``bus`` with every cable at the temperature ``t_s`` seconds of that
    fault leave it at (``fault_heat``; an infinite time: its limit).
    Memoised in ``cache`` beside ``_net_at``'s."""
    refuse_built(campus)
    key = ("hot", bus, fault, t_s, island, gfl, gfm_override, frozenset(sources.items()))
    if key in cache:
        return cache[key]
    line = campus.net.line[campus.net.line["in_service"].astype(bool)]
    parallel = dict(zip(line["name"].astype(str), line["parallel"].astype(float)))
    inside = bus if bus in _unit_buses(campus, sources) else None

    def net_at(theta):
        return sequence_net(campus, sources, island, "min", gfl, gfm_override, inside=inside, theta=theta)

    def currents(theta):
        b = solve_fault(net_at(theta), bus, fault).branch
        i = dict(zip(b["branch"], b["i_ka"]))
        return {name: i[name] / n if i[name] == i[name] else 0.0 for name, n in parallel.items()}

    r20 = {str(r["name"]): line_r20(r) for _, r in line.iterrows()}
    theta, settled = FH.settle(currents, r20, t_s)
    cache[key] = net_at(theta), theta, settled
    return cache[key]


def relay_clearing_s(relay):
    """How long a fault lasts that ``relay`` clears: its operating time plus
    the breaker's (``fault_heat``); one with a time delay states none, so the
    study's clearing time."""
    return float(relay["t_min_s"]) + FH.BREAKER_S if relay["timing"] == "instantaneous" else FH.CLEARING_S


#: What a relay's detail adds where its cables' temperature did not settle.
NOT_SETTLED = f"the cable temperature did not settle, so {FH.THETA_MAX_C:g} °C is taken"


def _gfl_min_case(campus, gfl_min_case):
    req = campus.island.get("requirements")
    if gfl_min_case is None:
        gfl_min_case = req["gfl_min_case"] if req else "drop"
    return gfl_min_case


def unbalanced_fault_levels(campus, online=None, island=True, gfl_min_case=None, gfm_override=None) -> pd.DataFrame:
    """One row per bus: ``ik1_max_ka``, ``ik1_min_ka`` (1-phase to earth),
    ``ik2_max_ka``, ``ik2_min_ka`` (2-phase), ``ik3_max_ka``, ``ik3_min_ka``
    (3-phase, the same method), ``earth_path``, ``earth_assumed`` (every
    earth path in the zone is assumed), ``ic_e_ka`` (an unearthed zone's
    capacitive earth-fault current, else NaN), ``note`` and ``method``.
    ``online`` as in ``ISC.island_fault_levels``; ``island=False`` is the
    grid-connected campus with every unit installed in ``online``."""
    refuse_built(campus)
    gfl = _gfl_min_case(campus, gfl_min_case)
    sources = ISC._sources(campus, online)
    nets = {case: sequence_net(campus, sources, island, case, gfl, gfm_override) for case in ("max", "min")}
    inner = _unit_buses(campus, sources)
    rows = []
    for bus in nets["max"].buses:
        row = {"bus": bus}
        notes = []
        for case in ("max", "min"):
            sn = (sequence_net(campus, sources, island, case, gfl, gfm_override, inside=bus) if bus in inner
                  else nets[case])
            for fault in FAULTS:
                res = solve_fault(sn, bus, fault)
                row[f"ik{fault[0]}_{case}_ka"] = res.ik_ka
                if res.note and res.note not in notes:
                    notes.append(res.note)
        earthed, assumed, zone = earth_zone(nets["min"], nets["min"].node[bus])
        row.update(earth_path=earthed, earth_assumed=assumed,
                   ic_e_ka=math.nan if earthed else capacitive_earth_ka(nets["min"], zone),
                   note="; ".join(notes), method=METHOD)
        rows.append(row)
    return pd.DataFrame(rows)


def earth_reference(campus, online=None) -> pd.DataFrame:
    """One row per bus: ``earthed_grid`` and ``earthed_island`` (a
    zero-sequence path to earth in the bus's zone), ``lost_on_islanding``,
    ``island_assumed`` (the island's earth paths are all assumed) and the
    ``finding``. Losing the earth reference on islanding is a headline
    finding for the island design."""
    refuse_built(campus)
    sources = ISC._sources(campus, online)
    grid = sequence_net(campus, ISC._sources(campus, None), island=False)
    isl = sequence_net(campus, sources, island=True)
    rows = []
    for bus in isl.buses:
        eg = earth_zone(grid, grid.node[bus])[0]
        ei, assumed, _ = earth_zone(isl, isl.node[bus])
        if not ei:
            finding = "no earth reference in island" + (" (earthed when grid-connected)" if eg else "")
        elif assumed:
            finding = "earth reference in island rests on assumed data"
        else:
            finding = "earthed in island"
        rows.append({"bus": bus, "earthed_grid": eg, "earthed_island": ei, "lost_on_islanding": eg and not ei,
                     "island_assumed": assumed, "finding": finding})
    return pd.DataFrame(rows)


def earth_fault_relay_check(campus, online=None, gfl_min_case=None, sensitivity=None, as_built=None) -> pd.DataFrame:
    """One row per relay with an earth-fault pickup: the residual current
    3 I0 through its branch for a 1-phase fault at its ``fault_bus`` in the
    island's min case, the cables as hot as the fault leaves them
    (``hot_net``; ``relay_e_ka``), the fault's earth current there
    (``fault_e_ka``), the same residual grid-connected (``grid_e_ka``), and
    the verdict at s * ``i_pickup_e_ka`` (s: the requirements'
    ``relay_sensitivity``, else 1.5). ``as_built``: as in
    ``ISC.relay_check``. A relay on a transformer measures on its
    ``side``; without one it has no current and is not judged
    (``ISC.NO_SIDE``), unless it is blind on both.
    A screening, not a protection study."""
    refuse_built(campus)
    req = campus.island.get("requirements")
    gfl = _gfl_min_case(campus, gfl_min_case)
    s = sensitivity or (req["values"]["relay_sensitivity"] if req else ISC.RELAY_S_DEFAULT)
    as_built = as_built or campus
    sources, every = ISC._sources(campus, online), ISC._sources(as_built, None)
    nets, grid = {}, {}
    rows = []
    for _, r in campus.relays.iterrows():
        pickup = r["i_pickup_e_ka"]
        if not pickup == pickup:
            continue
        need = s * float(pickup)

        def seen(site, units, island, cache, side=r["side"]):
            """``(Fault, the relay's 3 I0, settled, cleared_ka)``; a relay that does
            not see the fault does not clear it, so its cables reach their limit.
            ``cleared_ka``: as in ``ISC.relay_check``."""
            cleared = None
            for t_s in (relay_clearing_s(r), math.inf):
                sn, _, settled = hot_net(site, units, island, gfl, r["fault_bus"], "1ph", t_s, cache)
                res = solve_fault(sn, r["fault_bus"], "1ph")
                i_e = res.residual_ka(r["branch"], side)
                cleared = i_e if cleared is None else cleared
                if not i_e < need:
                    break
            return res, i_e, settled, cleared

        fi, relay_ka, settled, cleared_ka = seen(campus, sources, True, nets)
        unknown = ISC.no_side(r)
        if unknown:
            relay_ka = grid_ka = math.nan
        else:
            grid_ka = seen(as_built, every, False, grid)[1]
        if not fi.determinable:
            verdict, detail = "not determinable", fi.note
        elif unknown:
            # each side on its own, as in ``ISC.relay_check``
            (_, hv, ok_hv, cl_hv), (_, lv, ok_lv, cl_lv) = (seen(campus, sources, True, nets, x) for x in ("hv", "lv"))
            if max(hv, lv) < need:
                verdict = BLIND_E
                detail = ISC.blind_on_both(hv, lv, need, "" if fi.earth_path else f": {NO_EARTH}")
                settled, cleared_ka = ok_hv and ok_lv, max(cl_hv, cl_lv)
            else:
                verdict, detail, settled, cleared_ka = ISC.NOT_JUDGED, ISC.NO_SIDE, True, math.nan
        elif relay_ka >= need:
            verdict, detail = SEES_E, ""
        else:
            verdict = BLIND_E
            detail = NO_EARTH if not fi.earth_path else f"{relay_ka:.3f} kA < {s:g} x {float(pickup):.3f} kA"
        if not settled:
            detail = "; ".join(filter(None, [detail, NOT_SETTLED]))
        rows.append({"relay": r["relay"], "branch": r["branch"], "side": r["side"], "fault_bus": r["fault_bus"],
                     "i_pickup_e_ka": float(pickup), "relay_e_ka": relay_ka, "fault_e_ka": fi.earth_ka,
                     "grid_e_ka": grid_ka, "sensitivity": s, "verdict": verdict, "detail": detail,
                     "cleared_ka": cleared_ka})
    return pd.DataFrame(rows, columns=["relay", "branch", "side", "fault_bus", "i_pickup_e_ka", "relay_e_ka",
                                       "fault_e_ka", "grid_e_ka", "sensitivity", "verdict", "detail", "cleared_ka"])
