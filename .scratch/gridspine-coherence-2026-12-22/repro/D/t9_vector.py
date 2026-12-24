# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""Campus vector group / genset class / zero sequence / Sk across RAW, SEQ, DYR, DGS, EMT; genset x''d != 0.15."""

from common import *
import copy, dataclasses, shutil, glob
from project_templates import eh_templates as T
from gridspine.schema.island import validate_island_config
from gridspine.producers.campus import draft_campus
from gridspine.ingest.campus import build_campus
from gridspine.static.campus_flow import apply_hour
from gridspine.static.campus_reactive import reactive_need, requirement_from
from gridspine.handoff.campus_bundle import export_campus_bundle
from gridspine.handoff.dgs_writer import write_dgs
from gridspine.ingest.psse_import import read_psse

n = T.build_eh_datacenter()
for c in ("generators", "storage_units", "links"):
    d = getattr(n, c)
    e = d.p_nom_extendable
    d.loc[e, "p_nom_opt"] = 20.0
s = draft_campus(
    n, island=validate_island_config(T.ISLAND_CONFIG["eh_datacenter"]), f_hz=50
).spec
c = s["campus"]
t = lambda v: {"value": v, "source": "assumed"}
c["transformers"]["GRID_IMPORT"].update(vector_group="YNd1")
c["transformers"]["SITE_TRANSFO"].update(vector_group="Dyn11")
c["units"]["GENSET_1"]["xd_pp"] = t(0.24)
c["transformers"]["GRID_IMPORT"]["tap"] = {
    "side": "hv",
    "neutral": 0,
    "min": -8,
    "max": 8,
    "pos": 0,
    "step_percent": t(1.25),
}
c["compensation"] = [
    {
        "name": "CAP1",
        "kind": "capacitor_bank",
        "bus": "DC_MV",
        "q_mvar": t(12.0),
        "steps": 4,
    },
    {"name": "ST1", "kind": "statcom", "bus": "DC_MV", "q_mvar": t(4.0)},
]
try:
    campus = build_campus(s)
except Exception as e:
    print("build", e)
    c["transformers"]["GRID_IMPORT"].pop("tap")
    campus = build_campus(s)
u = campus.units
rows = pd.DataFrame(
    {
        "unit_id": u.index,
        "p_mw": [
            -0.8 * p if k == "load" else 0.0 if k != "genset" else 0.3 * p
            for k, p in zip(u.kind, u.p_mw)
        ],
        "status": 1,
    }
)
shutil.rmtree(OUT / "dc9", ignore_errors=True)
b = export_campus_bundle(OUT / "dc9", campus, rows, "p1_h10")
case = b.path.name
h = dataclasses.replace(campus, net=copy.deepcopy(campus.net))
apply_hour(h, rows)
dg = OUT / "dc9" / "x.dgs"
ex = write_dgs(h.net, dg)
print("campus windings", campus.windings)
raw = read_psse([b.path / f"{case}.raw"], {}).network
print(
    "RAW ANG1",
    raw.transformers.phase_shift.to_dict(),
    "VECGRP",
    raw.transformers.vector_group.tolist(),
)
L = open(dg).read().splitlines()
for k in ("TypTr2", "TypLne", "TypSym", "ElmSym", "ElmXnet"):
    print(k, [x for x in L if x.startswith("$$" + k + ";")])
print("DGS nt2ag row:", [x for x in L if "GRID_IMPORT_type" in x])
print(
    "DGS classes of units:",
    ex.names[ex.names.pp_table.isin(["gen", "sgen"])][
        ["pp_name", "dgs_class"]
    ].values.tolist(),
)
print("DGS notes", ex.notes, "not_written", ex.not_written.values.tolist())
print(
    "SEQ trafo:",
    [
        x.strip()
        for x in open(b.path / "psse_v35" / f"{case}.seq")
        if x.startswith(("1,2,0", "2,3,0"))
    ],
)
print(
    "DYR GENSET_1:",
    [x.strip() for x in open(b.path / f"{case}.dyr") if "'GENSAL' '1 '" in x],
)
print(
    "RAW ZX of machine 2-1:",
    raw.generators.source_x_pu["Gen DC_MV 1"],
    "grid ZX",
    raw.generators.source_x_pu["Gen GRID 1"],
    "=> Sk",
    100 / raw.generators.source_x_pu["Gen GRID 1"],
    "MVA; campus Sk",
    c["pcc"]["sk_max_mva"]["value"],
)
req = requirement_from({}, 40.0, pf=0.98)
R = reactive_need(campus, rows, req)
print(
    "study setpoints:",
    {
        k: {a: round(float(x), 2) for a, x in v.items() if x}
        for k, v in R.setpoints.items()
    },
    "PCC Q before/after",
    round(R.q0_mvar, 2),
    round(R.q_final_mvar, 2),
)
print(
    "handoff net: Q sgen",
    h.net.sgen.q_mvar.unique().tolist(),
    "cap step",
    h.net.shunt.step.tolist(),
)
raw.lpf()
raw.pf(use_seed=True)
print("RAW solved PCC Q", round(raw.generators_t.q["Gen GRID 1"].iloc[0], 2))
txt = "".join(
    open(f, errors="ignore").read()
    for f in glob.glob(str(b.path / "**/*"), recursive=True)
    if f.endswith(("md", "json"))
)
print(
    "disclosed? 'Q = 0'/'reactive':",
    [
        l
        for l in txt.splitlines()
        if "reactive" in l.lower()
        or "capacitor bank" in l.lower()
        or "unity" in l.lower()
    ][:6],
    " ZSORCE:",
    "ZSORCE" in txt,
)
print("---- why PCC Q differs")
import pandapower as pp

print(raw.generators[["bus", "control", "p_set", "q_set"]].to_string())
print(raw.generators_t.q.iloc[0].round(3).to_dict())
print(raw.loads[["bus", "p_set", "q_set"]].to_string())
print(raw.buses_t.v_mag_pu.iloc[0].round(4).to_dict())
pp.runpp(h.net)
print(
    "pandapower exported net PCC Q",
    h.net.res_ext_grid.round(3).values.tolist(),
    h.net.load[["name", "p_mw", "q_mvar"]].values.tolist(),
    h.net.res_bus.vm_pu.round(4).tolist(),
)
for l in open(b.path / f"{case}.raw").read().splitlines()[:45]:
    print(l[:150])
