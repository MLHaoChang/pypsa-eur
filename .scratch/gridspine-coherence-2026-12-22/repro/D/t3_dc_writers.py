# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""DC template -> campus -> one hour -> RAW/DYR/SEQ/PSS/E pack/EMT and DGS: do they hold the same net?"""

from common import *
import copy, dataclasses, json, yaml, glob
from project_templates import eh_templates as T
from gridspine.schema.island import validate_island_config
from gridspine.producers.campus import draft_campus
from gridspine.ingest.campus import build_campus
from gridspine.static.campus_flow import apply_hour
from gridspine.handoff.campus_bundle import export_campus_bundle
from gridspine.handoff.dgs_writer import write_dgs
from gridspine.ingest.psse_import import read_psse
from gridspine.ingest.dgs_import import read_dgs

n = T.build_eh_datacenter()
for c in (
    "generators",
    "storage_units",
    "links",
):  # unsolved: give every extendable a size
    d = getattr(n, c)
    e = d.p_nom_extendable
    d.loc[e, "p_nom_opt"] = np.where(d.loc[e, "p_nom"] > 0, d.loc[e, "p_nom"], 20.0)
d = draft_campus(
    n, island=validate_island_config(T.ISLAND_CONFIG["eh_datacenter"]), f_hz=50
)
s = d.spec
c = s["campus"]
print("skipped", d.skipped)
print(
    "pypsa comps:",
    {
        k: len(getattr(n, k))
        for k in (
            "generators",
            "storage_units",
            "stores",
            "links",
            "loads",
            "lines",
            "transformers",
        )
    },
)
# a 0.5 km 132 kV cable, a 12 Mvar cap bank and STATCOM, an off-nominal tapped transformer
t = lambda v: {"value": v, "source": "assumed"}
pcc = c["pcc"]["bus"]
hvT = [k for k, v in c["transformers"].items() if v["hv_bus"] == pcc]
print(
    "trafos",
    {k: (v["hv_bus"], v["lv_bus"]) for k, v in c["transformers"].items()},
    "cables",
    list(c.get("cables", {})),
)
c["buses"]["HV_S"] = {"vn_kv": 132.0}
for k in hvT:
    c["transformers"][k]["hv_bus"] = "HV_S"
c.setdefault("cables", {})["HV_CBL"] = {
    "from_bus": pcc,
    "to_bus": "HV_S",
    "length_km": t(0.05),
    "r_ohm_per_km": t(0.03),
    "x_ohm_per_km": t(0.12),
    "c_nf_per_km": t(200.0),
    "max_i_ka": t(0.8),
}
mv = c["transformers"][hvT[0]]["lv_bus"]
c["compensation"] = {
    "CAP1": {"kind": "capacitor_bank", "bus": mv, "q_mvar": t(12.0), "steps": 3},
    "ST1": {"kind": "statcom", "bus": mv, "q_mvar": t(10.0)},
}
try:
    campus = build_campus(s)
except Exception as e:
    c["compensation"] = [dict(name=k, **v) for k, v in c["compensation"].items()]
    campus = build_campus(s)
campus.net.shunt["step"] = 2  # study setting: two steps in
u = campus.units
rows = pd.DataFrame(
    {
        "unit_id": u.index,
        "p_mw": [(-0.8 if k == "load" else 0.4) * p for k, p in zip(u.kind, u.p_mw)],
        "status": 1,
    }
)
import shutil

shutil.rmtree(OUT / "dc", ignore_errors=True)
b = export_campus_bundle(OUT / "dc", campus, rows, "p1_h10")
h = dataclasses.replace(campus, net=copy.deepcopy(campus.net))
apply_hour(h, rows)
net = h.net
dg = OUT / "dc" / "x.dgs"
e = write_dgs(net, dg)
pp.runpp(net, calculate_voltage_angles=True)
ref = net.res_bus.vm_pu.copy()
ref.index = net.bus.name
case = b.path.name
for tag, r in (
    ("bundle RAW33", read_psse([b.path / f"{case}.raw", b.path / f"{case}.dyr"], {})),
    (
        "pack RAW35",
        read_psse(
            [b.path / "psse_v35" / f"{case}.raw", b.path / "psse_v35" / f"{case}.dyr"],
            {},
        ),
    ),
    ("DGS", read_dgs([dg])),
):
    m = r.network
    m.lpf()
    m.pf(use_seed=True)
    v = m.buses_t.v_mag_pu.iloc[0]
    print(
        f"{tag:14s} gens {len(m.generators)} loads {len(m.loads)} trafos {len(m.transformers)} lines {len(m.lines)} shunts {[(k, round(x * m.buses.v_nom[bb] ** 2, 2)) for k, x, bb in zip(m.shunt_impedances.index, m.shunt_impedances.b, m.shunt_impedances.bus) if abs(x * m.buses.v_nom[bb] ** 2) > 0.5]} dV={(v.reindex(ref.index) - ref).abs().max():.4f} sumPgen_set={m.generators.p_set.sum():.2f} load={m.loads.p_set.sum():.2f} Q={m.loads.q_set.sum():.2f}"
    )
    if tag != "DGS":
        print("   line r,x ohm:", m.lines[["r", "x"]].round(6).to_dict("index"))
        print(
            "   warnings",
            r.report.warnings,
            "\n   unmapped",
            [str(z)[:120] for z in r.report.unmapped][:6],
        )
        g = m.generators
        print(
            "   machines (MBASE, ZX):",
            {
                k: (round(a, 1), x)
                for k, a, x in zip(g.index, g.machine_base_mva, g.source_x_pu)
            },
        )
print(
    "net lines ohm",
    [
        (l["name"], l.r_ohm_per_km * l.length_km, l.x_ohm_per_km * l.length_km)
        for _, l in net.line.iterrows()
    ],
)
print(
    "pp: sgen",
    net.sgen[["name", "p_mw", "sn_mva"]].values.tolist(),
    "shunt",
    net.shunt[["name", "q_mvar", "step"]].values.tolist(),
)
print(
    "pack manifest text mentions CAP1:",
    any(
        "CAP1" in open(f, errors="ignore").read()
        for f in glob.glob(str(b.path) + "/**/*", recursive=True)
        if os.path.isfile(f)
    ),
    [
        os.path.relpath(f, b.path)
        for f in glob.glob(str(b.path) + "/**/*", recursive=True)
        if os.path.isfile(f) and "CAP1" in open(f, errors="ignore").read()
    ],
)
print("DYR x''d vs RAW ZX:")
print(
    "\n".join(l for l in open(b.path / f"{case}.dyr") if "GENSAL" in l or "GENCLS" in l)
)
print("SEQ grid/gen:", [l for l in open(b.path / "psse_v35" / f"{case}.seq")][8:16])
print(
    "grid Sk",
    c["pcc"]["sk_max_mva"]["value"],
    "-> Z on 100 MVA",
    100 / c["pcc"]["sk_max_mva"]["value"],
)
print(
    sorted(
        os.path.relpath(f, b.path)
        for f in glob.glob(str(b.path) + "/**/*", recursive=True)
    )
)
