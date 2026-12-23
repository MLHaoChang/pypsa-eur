# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
# Run from the repository root with the root and pypsa-gui/backend on PYTHONPATH.
"""Bolted faults in phase quantities (a, b, c), in kV, kA and ohm: no sequence networks. Compared with the engine."""

import itertools, math, sys
import numpy as np
from gridspine.ingest.campus import build_campus
from gridspine.static import island_sc_seq as SEQ
from tests.gridspine.test_campus import t
from tests.gridspine.test_island_schema import genset, gfm_bess

a = np.exp(2j * np.pi / 3)
T = np.array([[1, 1, 1], [1, a**2, a], [1, a, a**2]])
TI = np.linalg.inv(T)
circ = lambda z0, z1, z2: T @ np.diag([z0, z1, z2]) @ TI
LEAK = 1e-10


class Net:
    def __init__(s):
        s.n = {}
        s.items = []

    def nodes(s, b):
        return [s.n.setdefault((b, p), len(s.n)) for p in "abc"]

    def node(s, b):
        return s.n.setdefault(b, len(s.n))

    def add(s, idx, y):
        s.items.append((idx, y))

    def Y(s):
        Y = np.eye(len(s.n), dtype=complex) * LEAK
        for i, y in s.items:
            Y[np.ix_(i, i)] += y
        return Y


def series(net, b1, b2, z):
    y = np.linalg.inv(z)
    net.add(net.nodes(b1) + net.nodes(b2), np.block([[y, -y], [-y, y]]))


def machine(
    net, b, z, name, rn
):  # star behind z with its neutral open (None), solid (0) or through rn
    y = np.linalg.inv(z)
    i = net.nodes(b)
    if rn == 0:
        net.add(i, y)
        return
    N = net.node(("N", name))
    C = np.hstack([np.eye(3), -np.ones((3, 1))])
    net.add(i + [N], C.T @ y @ C)
    if rn:
        net.add([N], np.array([[1 / rn]]))


def trafo(
    net, name, hv, lv, uh, ul, z_lv, wh, wl, rh, rl
):  # three single-phase units; z_lv: ohm per phase as a star on the LV side
    H, L = net.nodes(hv), net.nodes(lv)
    idx = H + L
    rows = []

    def winding(w, ph, off, neutral, u):
        r = {}
        if w == "D":
            r = {off + ph: 1, off + (ph + 1) % 3: -1}
            return r, u
        r = {off + ph: 1}
        if neutral is not None:
            r[neutral] = -1
        return r, u / math.sqrt(3)

    nh = nl = None

    def neut(tag, r):
        if r == 0:
            return None
        k = net.node(("N", name, tag))
        idx.append(k)
        if r:
            net.add([k], np.array([[1 / r]]))
        return len(idx) - 1

    if wh == "Y":
        nh = neut("h", rh)
    if wl == "Y":
        nl = neut("l", rl)
    z = z_lv * (3 if wl == "D" else 1)
    m = len(idx)
    y = np.zeros((m, m), complex)
    W = []
    for ph in range(3):
        (h, Uh), (l, Ul) = winding(wh, ph, 0, nh, uh), winding(wl, ph, 3, nl, ul)
        c = np.zeros(m)
        for k, v in l.items():
            c[k] += v
        for k, v in h.items():
            c[k] -= v * Ul / Uh
        y += np.outer(c, c) / z
        W.append((c, l, h, Ul / Uh))
    net.add(idx, y)
    return idx, W, z


def build(spec, island, case, conv=True):
    c = spec["campus"]
    v = lambda x: x["value"] if isinstance(x, dict) and "value" in x else x
    net = Net()
    f = 1.24 if case == "min" else 1.0
    vn = {
        c["pcc"]["bus"]: c["pcc"]["vn_kv"],
        **{b: d["vn_kv"] for b, d in c["buses"].items()},
    }
    cf = lambda u: 1.1 if case == "max" else (1.0 if u > 1 else 0.95)
    br = {}
    for b in vn:
        net.nodes(b)
    for k, l in c["cables"].items():
        L = v(l["length_km"])
        z = circ(
            complex(v(l["r0_ohm_per_km"]) * f, v(l["x0_ohm_per_km"])) * L,
            *[complex(v(l["r_ohm_per_km"]) * f, v(l["x_ohm_per_km"])) * L] * 2,
        )
        series(net, l["from_bus"], l["to_bus"], z)
        br[k] = ("line", l["from_bus"], l["to_bus"], np.linalg.inv(z))
    for k, x in c["transformers"].items():
        s, uh, ul = v(x["sn_mva"]), v(x["vn_hv_kv"]), v(x["vn_lv_kv"])
        zk, rk = v(x["vk_percent"]) / 100, v(x["vkr_percent"]) / 100
        xk = math.sqrt(zk * zk - rk * rk)
        z = 0.95 * 1.1 / (1 + 0.6 * xk) * complex(rk, xk) * ul * ul / s
        g = x["vector_group"].upper().rstrip("0123456789").replace("N", "")
        e = lambda side: {
            None: None,
            "isolated": None,
            "solid": 0,
            "resistance": v(x.get(f"r_n_{side}_ohm", 0)),
        }[x.get(f"earthing_{side}")]
        br[k] = (
            "trafo",
            x["hv_bus"],
            x["lv_bus"],
            trafo(
                net,
                k,
                x["hv_bus"],
                x["lv_bus"],
                uh,
                ul,
                z,
                g[0],
                g[1],
                e("hv"),
                e("lv"),
            ),
            g,
        )
    if not island:
        p = c["pcc"]
        u = p["vn_kv"]
        r = v(p[f"rx_{case}"])
        x1 = cf(u) * u * u / v(p[f"sk_{case}_mva"]) / math.hypot(1, r)
        x0 = v(p[f"x0x_{case}"]) * x1
        net.add(
            net.nodes(p["bus"]),
            np.linalg.inv(
                circ(complex(v(p[f"r0x0_{case}"]) * x0, x0), *[complex(r * x1, x1)] * 2)
            ),
        )
    J = []
    for k, u in c["units"].items():
        if u["kind"] == "load":
            continue
        b, s = u["bus"], v(u["s_mva"])
        base = vn[b] ** 2 / s
        I = u["island"]
        if u["kind"] == "genset":
            xd, rx = v(u["xd_pp"]), v(u["rx_sc"])
            kg = 1.1 / (1 + xd * math.sqrt(1 - v(I["cos_phi_r"]) ** 2))
            z = lambda x: kg * complex(rx * x, x) * base
            machine(
                net,
                b,
                circ(z(v(I["x0_pu"])), z(xd), z(v(I["x2_pu"]))),
                k,
                {"solid": 0, "isolated": None, "resistance": v(I.get("r_n_ohm", 0))}[
                    I["neutral_earthing"]
                ],
            )
        else:
            J.append(
                (
                    b,
                    v(I["i_max_pu" if case == "max" else "k_gfm_min"])
                    * s
                    / (math.sqrt(3) * vn[b]),
                )
            )
    for k, e in c.get("earthing_transformers", {}).items():
        net.add(
            net.nodes(e["bus"]),
            np.full(
                (3, 3),
                1 / (complex(3 * v(e.get("r_n_ohm", 0)), v(e["x0_ohm"]))) / 3 * 1.0,
            ),
        )
    return net, vn, cf, br, J


def fault(m, bus, kind):
    net, vn, cf, br, J = m
    Z = np.linalg.inv(net.Y())
    i = net.nodes(bus)
    bal = np.array([1, a**2, a])
    E = cf(vn[bus]) * vn[bus] / math.sqrt(3)
    inj = np.zeros(len(net.n), complex)
    for (
        b,
        I,
    ) in J:  # its share of the fault voltage in phase with the source, seen in phase a's positive sequence
        k = net.nodes(b)
        w = (TI @ (Z[np.ix_(i, k)] @ bal))[1]
        inj[k] += I * bal * np.exp(-1j * np.angle(w))
    v0 = Z @ inj
    vth = E * bal + v0[i]
    z = Z[np.ix_(i, i)]
    if kind == "1":
        If = np.array([vth[0] / z[0, 0], 0, 0])
        val = abs(If[0])
    elif kind == "2":
        x = (vth[1] - vth[2]) / (z[1, 1] + z[2, 2] - z[1, 2] - z[2, 1])
        If = np.array([0, x, -x])
        val = abs(x)
    else:
        If = np.linalg.solve(z, vth)
        val = abs(If[0])
    d = np.zeros(len(net.n), complex)
    d[i] = If
    return val, v0 - Z @ d


def residual(m, k, V):
    net, _, _, br, _ = m
    b = br[k]
    if b[0] == "line":
        return abs(sum(b[3] @ (V[net.nodes(b[1])] - V[net.nodes(b[2])])))
    idx, W, z = b[3]
    ph = {"h": [0, 1, 2], "l": [3, 4, 5]}
    res = {"h": 0, "l": 0}
    for c, l, h, r in W:
        i = (c @ V[idx]) / z  # out of the LV terminal into the unit
        for side, w, s in (("l", l, 1), ("h", h, -r)):
            for q, sg in w.items():
                if q in ph[side]:
                    res[side] += sg * s * i
    return abs(res["h"]), abs(res["l"])


def spec(vg="Dyn11", el="resistance", eh=None, ge="resistance", et=True, conv=True):
    g = genset()
    g.update(neutral_earthing=ge, x2_pu=t(0.17), x0_pu=t(0.07))
    if ge == "resistance":
        g["r_n_ohm"] = t(8.0)
    cable = lambda f, to, km, r0, x0: {
        "from_bus": f,
        "to_bus": to,
        "length_km": t(km),
        "r_ohm_per_km": t(0.13),
        "x_ohm_per_km": t(0.11),
        "c_nf_per_km": t(0.0),
        "max_i_ka": t(1.0),
        "r0_ohm_per_km": t(r0),
        "x0_ohm_per_km": t(x0),
        "c0_nf_per_km": t(0.0),
    }
    T1 = {
        "hv_bus": "PCC",
        "lv_bus": "M1",
        "sn_mva": t(40.0),
        "vn_hv_kv": t(110.0),
        "vn_lv_kv": t(20.0),
        "vk_percent": t(12.0),
        "vkr_percent": t(0.4),
        "pfe_kw": t(0.0),
        "i0_percent": t(0.0),
        "vector_group": vg,
    }
    if el:
        T1["earthing_lv"] = el
    if el == "resistance":
        T1["r_n_lv_ohm"] = t(12.0)
    if eh:
        T1["earthing_hv"] = eh
    if eh == "resistance":
        T1["r_n_hv_ohm"] = t(20.0)
    T2 = {
        "hv_bus": "M3",
        "lv_bus": "LV",
        "sn_mva": t(2.0),
        "vn_hv_kv": t(20.0),
        "vn_lv_kv": t(0.4),
        "vk_percent": t(6.0),
        "vkr_percent": t(1.0),
        "pfe_kw": t(0.0),
        "i0_percent": t(0.0),
        "vector_group": "Dyn5",
        "earthing_lv": "solid",
    }
    units = {
        "L": {"kind": "load", "bus": "M2", "p_mw": t(10.0), "pf": t(0.95)},
        "G": {
            "kind": "genset",
            "bus": "M3",
            "p_mw": t(10.0),
            "s_mva": t(12.5),
            "xd_pp": t(0.15),
            "rx_sc": t(0.07),
            "island": g,
        },
    }
    if conv:
        units["B"] = {
            "kind": "bess",
            "bus": "M2",
            "p_mw": t(20.0),
            "e_mwh": t(20.0),
            "s_mva": t(22.0),
            "k_sc": t(1.1),
            "rx_sc": t(0.1),
            "island": gfm_bess(),
        }
    R = lambda n, b, f: {
        "name": n,
        "branch": b,
        "fault_bus": f,
        "timing": "time_delayed",
        "i_pickup_e_ka": t(0.1, "datasheet"),
    }
    s = {
        "campus": {
            "name": "X",
            "f_hz": 50,
            "pcc": {
                "bus": "PCC",
                "vn_kv": 110.0,
                "vm_pu": t(1.0),
                "sk_max_mva": t(3000.0),
                "sk_min_mva": t(2000.0),
                "rx_max": t(0.1),
                "rx_min": t(0.12),
                "x0x_max": t(1.2),
                "r0x0_max": t(0.1),
                "x0x_min": t(1.4),
                "r0x0_min": t(0.15),
            },
            "buses": {
                "M1": {"vn_kv": 20.0},
                "M2": {"vn_kv": 20.0},
                "M3": {"vn_kv": 20.0},
                "LV": {"vn_kv": 0.4},
            },
            "transformers": {"T1": T1, "T2": T2},
            "cables": {
                "C12": cable("M1", "M2", 3.0, 0.8, 0.35),
                "C23": cable("M2", "M3", 5.0, 1.1, 0.3),
                "C13": cable("M1", "M3", 4.0, 0.5, 0.2),
            },
            "units": units,
            "relays": [
                R("R1", "C12", "M2"),
                R("R2", "C23", "M2"),
                R("R3", "C13", "M1"),
                R("R4", "T1", "M1"),
                R("R5", "T2", "LV"),
            ],
        }
    }
    if et:
        s["campus"]["earthing_transformers"] = {
            "ET": {"bus": "M2", "x0_ohm": t(25.0), "r_n_ohm": t(5.0)}
        }
    return s


def relay_side():
    from gridspine.static import island_sc as I

    sp = spec("Dyn11", "solid", None, "solid", False, False)
    sp["campus"]["relays"] = [
        {
            "name": "P",
            "branch": "T2",
            "fault_bus": "LV",
            "timing": "time_delayed",
            "i_pickup_ka": t(1.0, "datasheet"),
            "i_pickup_e_ka": t(1.0, "datasheet"),
        }
    ]
    c = build_campus(sp)
    r = I.relay_check(c).iloc[0]
    print(
        r[
            [
                "relay_ka",
                "fault_total_ka",
                "bypass_ka",
                "grid_ikss_max_ka",
                "grid_to_island",
                "verdict",
                "detail",
            ]
        ].to_dict()
    )
    e = SEQ.earth_fault_relay_check(c).iloc[0]
    print(e[["relay_e_ka", "fault_e_ka", "verdict"]].to_dict())
    m = build(sp, True, "min")
    _, V = fault(m, "LV", "1")
    print("earth current by hand, HV and LV side", residual(m, "T2", V))
    v, V = fault(m, "LV", "3")
    b = m[3]["T2"][3]
    idx, W, z = b
    print("three-phase total by hand", v)
    i = np.zeros(6, complex)
    for cc, l, h, q in W:
        x = (cc @ V[idx]) / z
        for k, w in l.items():
            i[k] += w * x
        for k, w in h.items():
            i[k] -= w * q * x
    print("phase current by hand, HV and LV side", abs(i[0]), abs(i[3]))


if __name__ == "__main__":
    worst = {}
    n = 0
    bad = []
    grid = [
        ("Dyn11", "resistance", None),
        ("Dyn11", "solid", None),
        ("YNd11", None, "resistance"),
        ("YNyn0", "resistance", "solid"),
        ("Dy11", None, None),
    ]
    for (vg, el, eh), ge, et, cv in itertools.product(
        grid, ("solid", "resistance", "isolated"), (True, False), (True, False)
    ):
        sp = spec(vg, el, eh, ge, et, cv)
        try:
            camp = build_campus(sp)
        except Exception as x:
            print("not built", vg, el, eh, ge, str(x)[:150])
            continue
        for island in (True, False):
            E = SEQ.unbalanced_fault_levels(camp, island=island).set_index("bus")
            for case in ("max", "min"):
                m = build(sp, island, case)
                for bus in E.index:
                    for k in "123":
                        e = E.at[bus, f"ik{k}_{case}_ka"]
                        o, _ = fault(m, bus, k)
                        n += 1
                        d = abs(e - o) / max(abs(o), 1e-3)
                        key = (case, k, cv, island)
                        worst[key] = max(worst.get(key, 0), d if d == d else 9)
                        if not d < 1e-4:
                            bad.append(
                                (
                                    vg,
                                    el,
                                    eh,
                                    ge,
                                    "ET" if et else "-",
                                    "conv" if cv else "-",
                                    "island" if island else "grid",
                                    case,
                                    bus,
                                    k,
                                    round(float(e), 4),
                                    round(float(o), 4),
                                )
                            )
        RC = SEQ.earth_fault_relay_check(camp).set_index("relay")
        for r in RC.index:
            for island, col in ((True, "relay_e_ka"), (False, "grid_e_ka")):
                m = build(sp, island, "min")
                _, V = fault(m, RC.at[r, "fault_bus"], "1")
                o = residual(m, RC.at[r, "branch"], V)
                e = RC.at[r, col]
                o = o if np.isscalar(o) else o
                n += 1
                cand = [o] if np.isscalar(o) else list(o)
                d = min(abs(e - x) / max(abs(x), 1e-3) for x in cand)
                key = ("relay", RC.at[r, "branch"], cv, island)
                worst[key] = max(worst.get(key, 0), d if d == d else 9)
                if not d < 1e-4:
                    bad.append(
                        (
                            vg,
                            el,
                            eh,
                            ge,
                            "ET" if et else "-",
                            "conv" if cv else "-",
                            "island" if island else "grid",
                            "relay",
                            RC.at[r, "fault_bus"],
                            RC.at[r, "branch"],
                            round(float(e), 4),
                            [round(float(x), 4) for x in cand],
                        )
                    )
    print(n, "compared,", len(bad), "differ")
    [print(k, f"{v:.1e}") for k, v in sorted(worst.items(), key=str)]
    [print(b) for b in bad[:40]]
    relay_side()
