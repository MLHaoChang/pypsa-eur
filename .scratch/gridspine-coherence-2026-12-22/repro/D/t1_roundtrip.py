# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""pandapower net -> RAW (33/35) and DGS -> reader -> PyPSA AC pf vs pandapower, one asset kind at a time."""

from common import *
from gridspine.handoff.raw_writer import write_raw
from gridspine.handoff.dgs_writer import write_dgs
from gridspine.ingest.psse_import import read_psse
from gridspine.ingest.dgs_import import read_dgs


def base(f=50.0, tap=True, par=1, tct="Ratio", shift=0, side="hv"):
    n = pp.create_empty_network(sn_mva=100, f_hz=f)
    b = [
        pp.create_bus(n, 132, name="HV"),
        pp.create_bus(n, 132, name="HV2"),
        pp.create_bus(n, 33, name="MV"),
        pp.create_bus(n, 33, name="MV2"),
    ]
    pp.create_ext_grid(
        n,
        b[0],
        vm_pu=1.02,
        s_sc_max_mva=3000,
        s_sc_min_mva=2000,
        rx_max=0.1,
        rx_min=0.1,
        name="GRID",
    )
    for k in range(2):
        pp.create_line_from_parameters(
            n, b[0], b[1], 20, 0.08, 0.38, 9, 0.6, name=f"L{k}", parallel=1 if k else 2
        )
    kw = dict(
        tap_side=side,
        tap_neutral=0,
        tap_min=-8,
        tap_max=8,
        tap_step_percent=1.25,
        tap_pos=3,
    )
    if tct:
        kw["tap_changer_type"] = tct
    pp.create_transformer_from_parameters(
        n,
        b[1],
        b[2],
        63,
        138,
        33,
        0.4,
        12,
        30,
        0.1,
        shift_degree=shift,
        name="T1",
        parallel=par,
        **kw,
    )
    pp.create_line_from_parameters(n, b[2], b[3], 3, 0.1, 0.11, 250, 0.5, name="C1")
    pp.create_load(n, b[3], 40, 12, name="LD", scaling=1.0)
    pp.create_load(n, b[2], 5, 1, name="LDOFF", in_service=False)
    pp.create_sgen(n, b[3], 8, 1, sn_mva=12, name="PV")
    return n


def pf(r):
    n = r.network
    n.pf(use_seed=False) if False else None
    n.lpf()
    n.pf(use_seed=True)
    return n


def cmp(tag, n, only=("raw33", "raw35", "dgs"), names=None):
    pp.runpp(n, calculate_voltage_angles=True)
    ref = n.res_bus.vm_pu.copy()
    ref.index = n.bus.name
    ang = n.res_bus.va_degree.copy()
    ang.index = n.bus.name
    pg = n.res_ext_grid.p_mw.sum()
    for w in only:
        try:
            if w == "dgs":
                p = OUT / f"{tag}.dgs"
                e = write_dgs(n, p)
                r = read_dgs([p])
                notes = list(e.notes)
            else:
                p = OUT / f"{tag}_{w}.raw"
                write_raw(n, p, f_hz=n.f_hz, version=int(w[3:]))
                r = read_psse([p], {})
                notes = []
            m = pf(r)
            v = m.buses_t.v_mag_pu.iloc[0]
            a = np.degrees(m.buses_t.v_ang.iloc[0])
            dv = (v.reindex(ref.index) - ref).abs().max()
            da = a.reindex(ang.index) - ang
            da = (da + 180) % 360 - 180
            slack = m.generators.index[m.generators.control == "Slack"]
            print(
                f"{tag:22s} {w:6s} dV={dv:.2e} dAng={da.abs().max():.3f} Pgrid pp={pg:.3f} imp={m.generators_t.p[slack].iloc[0].sum():.3f} n: gen{len(m.generators)} ld{len(m.loads)} shunt{len(m.shunt_impedances)} ln{len(m.lines)} tr{len(m.transformers)} unmapped={len(r.report.unmapped)} notes={notes}"
            )
        except Exception as x:
            print(f"{tag:22s} {w:6s} {type(x).__name__}: {str(x)[:200]}")


if __name__ == "__main__":
    cmp("base", base())
    cmp("f60", base(60.0))
    cmp("taplv", base(side="lv"))
    cmp("parallel2", base(par=2))
    cmp("shift150", base(shift=150))
    cmp("tapNaN", base(tct=None))
    cmp("tapNone", base(tct="Symmetrical"))
    n = base()
    pp.create_shunt(n, 2, q_mvar=-10, p_mw=0, name="CAP", step=2, max_step=3)
    cmp("shunt", n)
    n = base()
    pp.create_storage(n, 3, p_mw=6, max_e_mwh=10, name="BESS")
    cmp("pp_storage", n)
    n = base()
    pp.create_bus(n, 132, name="DC2")
    pp.create_ext_grid(
        n, 4, name="G2", s_sc_max_mva=3000, s_sc_min_mva=2000, rx_max=0.1, rx_min=0.1
    )
    pp.create_dcline(
        n,
        4,
        3,
        p_mw=15,
        loss_percent=1,
        loss_mw=0,
        vm_from_pu=1,
        vm_to_pu=1,
        name="HVDC",
    )
    n.bus.loc[4, "vn_kv"] = 132
    cmp("dcline", n)
    n = base()
    pp.create_bus(n, 11, name="TV")
    pp.create_transformer3w_from_parameters(
        n,
        1,
        2,
        4,
        132,
        33,
        11,
        60,
        60,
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
    pp.create_load(n, 4, 10, 2, name="LTV")
    cmp("trafo3w", n)
    n = base()
    pp.create_impedance(n, 0, 1, rft_pu=0.001, xft_pu=0.02, sn_mva=100, name="REACTOR")
    cmp("impedance", n)
    n = base()
    pp.create_switch(n, 0, 0, et="l", closed=False)
    cmp("lineswitch_open", n)
    n = base()
    pp.create_bus(n, 33, name="MV3")
    pp.create_switch(n, 3, 4, et="b", closed=True, name="CB")
    pp.create_load(n, 4, 10, 2, name="LSW")
    cmp("busswitch", n)
    n = base()
    n.line.loc[0, "in_service"] = False
    cmp("line_out", n)
    n = base()
    pp.create_gen(n, 2, 20, vm_pu=1.0, name="SM")
    cmp("gen_no_sn", n)
    n = base()
    pp.create_gen(n, 2, 20, vm_pu=1.0, sn_mva=30, name="SM", scaling=0.5)
    cmp("gen_sn_scaled", n)
    n = base()
    n.line["g_us_per_km"] = [20.0] * 3
    cmp("line_g", n)
    n = base()
    n.ext_grid["va_degree"] = 10.0
    cmp("grid_angle", n)
