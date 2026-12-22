# ruff: noqa: E402, E731, F403, F405, F811, F841
import copy
import dataclasses
import json
import logging
import pathlib
import sys
import warnings

warnings.filterwarnings("ignore")
logging.disable(50)
import numpy as np
import pandas as pd
import rawlf

sys.path.insert(0, "/home/user/pypsa-eur")
from gridspine.handoff.campus_bundle import export_campus_bundle
from gridspine.handoff.dgs_writer import write_dgs
from gridspine.handoff.dyr_writer import machine_records
from gridspine.handoff.harmonic_filter_export import FilterBranch
from gridspine.ingest.campus import build_campus
from gridspine.static.campus_flow import apply_hour
from gridspine.static.loadflow import run_lf
from tests.gridspine.test_island_flow import rows, spec
from tests.gridspine.test_island_schema import t

s = spec()
c = s["campus"]
c["pcc"]["vm_pu"] = t(1.03)
c["compensation"] = [
    {"name": "SVC1", "kind": "statcom", "bus": "MV2", "q_mvar": t(8.0)}
]
c["earthing_transformers"] = {
    "ET1": {"bus": "MV1", "x0_ohm": t(20.0), "r_n_ohm": t(40.0)}
}
c["units"]["GEN2"] = copy.deepcopy(c["units"]["GEN1"])
c["units"]["GEN2"]["xd_pp"] = t(0.22)
camp = build_campus(s)
r = rows(bess=-15.0)
r = pd.concat(
    [r, pd.DataFrame({"unit_id": ["GEN2"], "p_mw": [5.0], "status": [1]})],
    ignore_index=True,
)
f = (FilterBranch("F1", "MV2", 20.0, "single-tuned", 6.0, 0.3, 66.7, 2.7, None, 0.02),)
for tag, fb in (("nofilter", ()), ("filter", f)):
    b = export_campus_bundle(
        pathlib.Path("out") / tag, camp, r, "h1", filter_branches=fb
    )
    case = b.path.name
    net = copy.deepcopy(camp.net)
    hc = dataclasses.replace(camp, net=net)
    apply_hour(hc, r)
    lf = run_lf(net)
    print("==", tag, "pp  ", lf.bus.vm_pu.round(4).to_dict())
    for p in (b.path / f"{case}.raw", b.path / "psse_v35" / f"{case}.raw"):
        v, sl = rawlf.solve(p)
        sec = rawlf.sections(p)[3]
        print(
            "  ",
            p.parent.name,
            p.name,
            {k: round(x[0], 4) for k, x in v.items()},
            "slack",
            np.round(sl, 2),
            "fixed shunts",
            len(sec["FIXED SHUNT"]),
        )
    man = (
        (b.path / "manifest.json").read_text()
        + (b.path / "README.md").read_text()
        + (b.path / "psse_v35" / "README.md").read_text()
    )
    print(
        "   filter named in v35 pack README/manifest:",
        "ilter"
        in (b.path / "psse_v35" / "README.md").read_text()
        + (b.path / "psse_v35" / "manifest.json").read_text(),
    )
print(
    json.dumps(
        json.loads((b.path / "manifest.json").read_text()).get("harmonic_filter")
    )
)
print(
    "statcom mention",
    [
        l
        for l in (b.path / "README.md").read_text().splitlines()
        + (b.path / "psse_v35" / "README.md").read_text().splitlines()
        if "SVC1" in l or "STATCOM" in l
    ],
)
print(
    "ZSORCE/zx mention",
    [l for l in man.splitlines() if "ZSO" in l or "ZX" in l or "source imp" in l],
)
sec = rawlf.sections(b.path / f"{case}.raw")[3]
print("GEN PG QG QT QB VS MBASE ZR ZX PT PB")
for u, g in zip(machine_records(net), sec["GENERATOR"]):
    print("  ", u[0], g[0], g[1], [g[i] for i in (2, 3, 4, 5, 6, 8, 9, 10, 16, 17)])
print((b.path / f"{case}.dyr").read_text())
print("seq gen")
print("\n".join((b.path / "psse_v35" / f"{case}.seq").read_text().splitlines()[4:16]))
print((b.path / "psse_v35" / f"{case}.con").read_text()[:1500])
e = write_dgs(net, "out/camp.dgs")
print(
    "DGS notes",
    e.notes,
    e.not_written.values.tolist(),
    "ET1" in open("out/camp.dgs").read(),
)
