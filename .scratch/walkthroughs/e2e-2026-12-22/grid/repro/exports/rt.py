# ruff: noqa: E402, E731, F403, F405, F811, F841
import logging
import warnings

warnings.filterwarnings("ignore")
logging.disable(50)
import pathlib

import numpy as np
import pandapower as pp
import rawlf

from gridspine.handoff.dgs_writer import write_dgs
from gridspine.handoff.raw_writer import write_raw
from gridspine.ingest.dgs_import import read_dgs
from gridspine.ingest.psse_import import read_psse

D = pathlib.Path("out")
D.mkdir(exist_ok=True)


def base(f=50.0, kv=110.0, km=20.0, trafo={}, line={}):
    n = pp.create_empty_network(sn_mva=100, f_hz=f, name="T")
    b = [
        pp.create_bus(n, v, name=x)
        for v, x in ((kv, "B1"), (kv, "B2"), (20.0, "B3"), (20.0, "B4"))
    ]
    pp.create_ext_grid(
        n,
        0,
        vm_pu=1.02,
        s_sc_max_mva=3000,
        s_sc_min_mva=1000,
        rx_max=0.1,
        rx_min=0.1,
        name="GRID",
    )
    l = dict(
        length_km=km,
        r_ohm_per_km=0.06,
        x_ohm_per_km=0.12,
        c_nf_per_km=200,
        max_i_ka=0.6,
    )
    lk = dict(l, **line)
    g = lk.pop("g_us_per_km", 0)
    pp.create_line_from_parameters(n, 0, 1, name="L1", g_us_per_km=g, **lk)
    t = dict(
        sn_mva=63.0,
        vn_hv_kv=kv,
        vn_lv_kv=20.0,
        vkr_percent=0.4,
        vk_percent=12.0,
        pfe_kw=40.0,
        i0_percent=0.1,
    )
    t.update(trafo)
    pp.create_transformer_from_parameters(n, 1, 2, name="T1", **t)
    pp.create_line_from_parameters(
        n,
        2,
        3,
        length_km=2.0,
        r_ohm_per_km=0.1,
        x_ohm_per_km=0.11,
        c_nf_per_km=300,
        max_i_ka=0.5,
        name="L2",
    )
    pp.create_load(n, 3, p_mw=25, q_mvar=8, name="LD")
    return n


def cmp(tag, n, vers=(33, 35, 36)):
    pp.runpp(n, calculate_voltage_angles=True, max_iteration=30)
    ref = n.res_bus.vm_pu.values
    an = n.res_bus.va_degree.values
    nm = list(n.bus.name)
    s0 = n.res_ext_grid.p_mw.sum()
    out = []

    def err(v, a):
        k = [i for i in range(len(nm)) if np.isfinite(ref[i]) and nm[i] in v]
        da = [(a[nm[i]] - a[nm[0]]) - (an[i] - an[0]) for i in k]
        da = [(x + 180) % 360 - 180 for x in da]
        return f"dV={max(abs(v[nm[i]] - ref[i]) for i in k):.1e} dA={max(map(abs, da)):.1e}"

    for ver in vers:
        p = D / f"{tag}_{ver}.raw"
        write_raw(n, p, f_hz=n.f_hz, version=ver)
        try:
            r, s = rawlf.solve(p)
            out.append(
                f"own{ver} "
                + err({k: x[0] for k, x in r.items()}, {k: x[1] for k, x in r.items()})
                + f" dPslack={s.real - s0:+.3f}"
            )
        except Exception as e:
            out.append(f"own{ver} {e!r}")

    def pf(m, l):
        try:
            for c in ("Bus", "Line", "Transformer", "Load", "Generator"):
                pass
            r = m.pf()
            sn = m.snapshots[0]
            ok = bool(np.all(r.converged))
            out.append(
                l
                + f" conv={ok} "
                + err(
                    m.buses_t.v_mag_pu.loc[sn].to_dict(),
                    (m.buses_t.v_ang.loc[sn] * 180 / np.pi).to_dict(),
                )
                + f" cnt={len(m.buses)},{len(m.lines)},{len(m.transformers)},{len(m.loads)},{len(m.generators)},{len(m.shunt_impedances)} lnS={[round(x, 1) for x in m.lines.s_nom]} trS={[round(x, 1) for x in m.transformers.s_nom]}"
            )
        except Exception as e:
            out.append(l + f" {e!r}"[:200])

    try:
        pf(read_psse([D / f"{tag}_{vers[0]}.raw"], {}).network, "psse_imp")
    except Exception as e:
        out.append("psse_imp " + repr(e)[:200])
    try:
        ex = write_dgs(n, D / f"{tag}.dgs")
        pf(read_dgs([D / f"{tag}.dgs"]).network, "dgs")
        if ex.notes or len(ex.not_written):
            out.append(f"dgs notes={ex.notes} nw={ex.not_written.values.tolist()}")
    except Exception as e:
        out.append("dgs " + repr(e)[:200])
    print("##", tag)
    [print("   ", o) for o in out]


if __name__ == "__main__":
    cmp("base", base())
    cmp("f60", base(60.0), (33,))
    tp = dict(
        tap_neutral=0,
        tap_min=-9,
        tap_max=9,
        tap_pos=4,
        tap_step_percent=1.25,
        tap_changer_type="Ratio",
    )
    cmp("taphv", base(trafo=dict(tp, tap_side="hv")))
    cmp("taplv", base(trafo=dict(tp, tap_side="lv")))
    cmp("tapNone", base(trafo=dict(tp, tap_side="hv", tap_changer_type=None)), (33,))
    cmp(
        "tapIdeal",
        base(
            trafo=dict(
                tp,
                tap_side="hv",
                tap_changer_type="Ideal",
                tap_step_degree=1.0,
                tap_step_percent=np.nan,
            )
        ),
        (33,),
    )
    cmp("tapRatioDeg", base(trafo=dict(tp, tap_side="hv", tap_step_degree=30.0)), (33,))
    cmp("offnom", base(trafo=dict(vn_hv_kv=115.0, vn_lv_kv=21.0)), (33,))
    cmp("shift150", base(trafo=dict(shift_degree=150.0)))
    cmp("par", base(trafo=dict(parallel=2), line=dict(parallel=3)), (33,))
    n = base()
    n.line.loc[2] = n.line.loc[0]
    n.line.loc[2, "name"] = "L1b"
    n.line.loc[2, "from_bus"] = 1
    n.line.loc[2, "to_bus"] = 0
    n.trafo.loc[1] = n.trafo.loc[0]
    n.trafo.loc[1, "name"] = "T1b"
    n.line[["from_bus", "to_bus"]] = n.line[["from_bus", "to_bus"]].astype(int)
    n.trafo[["hv_bus", "lv_bus"]] = n.trafo[["hv_bus", "lv_bus"]].astype(int)
    n.trafo.in_service = n.trafo.in_service.astype(bool)
    n.line.in_service = n.line.in_service.astype(bool)
    n.line.loc[2, "in_service"] = True
    cmp("parrows", n, (33,))
    n.line.loc[0, "in_service"] = False
    n.trafo.loc[1, "in_service"] = False
    cmp("oos", n)
    cmp("g_us", base(line=dict(g_us_per_km=50.0)), (33,))
    n = base(line=dict(df=0.7), trafo=dict(df=0.8))
    cmp("df", n, (33,))
    print(
        "   pp loading",
        n.res_line.loading_percent.round(2).tolist(),
        n.res_trafo.loading_percent.round(2).tolist(),
        "i_ka",
        n.res_line.i_ka.round(4).tolist(),
    )
    for kv, km in ((110, 0.03), (132, 0.05), (220, 0.2), (400, 0.05), (400, 0.2)):
        cmp(f"short{kv}_{int(km * 1000)}m", base(kv=float(kv), km=km), (33,))
        print(
            "   ",
            rawlf.sections(D / f"short{kv}_{int(km * 1000)}m_33.raw")[3]["BRANCH"][0][
                :6
            ],
            "exact r,x",
            0.06 * km / (kv**2 / 100),
            0.12 * km / (kv**2 / 100),
            "b",
            2 * np.pi * 50 * 200e-9 * km * kv**2 / 100,
        )
    n = base()
    n.load["scaling"] = 0.6
    pp.create_sgen(n, 3, 10, 2, scaling=0.5, sn_mva=12, name="S1")
    pp.create_sgen(n, 3, 10, 2, in_service=False, name="S2")
    n.ext_grid.va_degree = 15.0
    cmp("scal_ang", n, (33,))
    n = base()
    n.load["const_z_p_percent"] = 100.0
    n.load["const_z_q_percent"] = 100.0
    cmp("constz", n, (33,))
    n = base()
    pp.create_gen(
        n, 2, 10, vm_pu=1.03, name="G1", sn_mva=20.0, min_q_mvar=-5, max_q_mvar=5
    )
    pp.create_sgen(n, 2, 5, name="S1")
    cmp("gen+sgen", n, (33,))
    n = base()
    pp.create_shunt(n, 2, -5.0, p_mw=0.0, step=2, max_step=3, name="C")
    cmp("shunt", n, (33,))
    for nmx, f in (
        ("ward", lambda n: pp.create_ward(n, 2, 3, 1, 1, -2, name="W")),
        ("xward", lambda n: pp.create_xward(n, 2, 3, 1, 0, 0, 0.1, 0.1, 1.0, name="W")),
        ("storage", lambda n: pp.create_storage(n, 2, -5, 10, name="W")),
        ("motor", lambda n: pp.create_motor(n, 2, 3.0, 0.9, name="W")),
        ("asymm", lambda n: pp.create_asymmetric_load(n, 2, 1, 1, 1, name="W")),
        ("imped", lambda n: pp.create_impedance(n, 2, 3, 0.01, 0.02, 100, name="W")),
        (
            "sw_bb",
            lambda n: (
                pp.create_bus(n, 20.0, name="B5"),
                pp.create_switch(n, 3, 4, "b", closed=True),
                pp.create_load(n, 4, 5, name="X"),
            ),
        ),
        (
            "sw_line",
            lambda n: (
                n.line.__setitem__("name", n.line.name),
                pp.create_line_from_parameters(
                    n, 0, 1, 20, 0.06, 0.12, 200, 0.6, name="Lx"
                ),
                pp.create_switch(n, 0, 0, "l", closed=False),
            ),
        ),
        (
            "sw_tr",
            lambda n: (
                pp.create_transformer_from_parameters(
                    n, 1, 2, 63, 110, 20, 0.4, 12, 40, 0.1, name="T2"
                ),
                pp.create_switch(n, 1, 0, "t", closed=False),
            ),
        ),
    ):
        n = base()
        f(n)
        cmp(nmx, n, (33,))
    n = base()
    pp.create_bus(n, 10.0, name="B5")
    pp.create_transformer3w_from_parameters(
        n,
        1,
        2,
        4,
        110,
        20,
        10,
        63,
        40,
        20,
        10,
        11,
        12,
        0.3,
        0.3,
        0.3,
        30,
        0.1,
        name="T3",
    )
    pp.create_load(n, 4, 5, name="X")
    cmp("trafo3w", n, (33,))
