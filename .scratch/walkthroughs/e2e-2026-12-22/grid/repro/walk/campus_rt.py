# ruff: noqa: E402, E731, F403, F405, F811, F841
import glob
import io
import logging
import zipfile

import numpy as np
import pypsa
import rawpf
from api import *

logging.disable(50)
P = "gdc"
n0 = "GDC_p2030_h0"
for k in ("psse", "powerfactory"):
    s, b = call("GET", f"/campus-electrical/{P}/{k}/{n0}/download", raw=True)
    z = zipfile.ZipFile(io.BytesIO(b))
    z.extractall(f"c_{k}")
    print(k, s, len(z.namelist()), "files")
raw = [f for f in glob.glob("c_psse/**/*.raw", recursive=True)]
dgs = glob.glob("c_powerfactory/**/*.dgs", recursive=True)
print(raw, dgs)
for f in raw:
    try:
        d = rawpf.read(f)
        ids, V, F = rawpf.solve(d)
        print(
            f.split("/")[-1],
            {k: len(v) for k, v in d.items() if k != "sb"},
            {
                b[1].strip(): (
                    round(abs(v), 6),
                    round(float(np.degrees(np.angle(v))), 4),
                )
                for b, v in zip(d["BUS"], V)
            },
            "slack MW",
            round(sum((x[4]).real for x in F if x[1] == 1), 3),
        )
    except BaseException as e:
        print(f, "mine:", type(e).__name__, e)
for f, nm in ((raw[0], "rtcraw"), (dgs[0], "rtcdgs")):
    b = open(f, "rb").read()
    fl = [("files", f.split("/")[-1], b)]
    s, r = call("POST", "/model-import/preview", files=fl)
    print(
        nm,
        s,
        r.get("counts") if s == 200 else r,
        len(r.get("unmapped", [])),
        len(r.get("warnings", []) or []),
    )
    if s != 200:
        continue
    call(
        "POST",
        "/model-import/import",
        files=fl,
        form={"expected_sha256": r["sha256"], "name": nm},
    )
    call("GET", "/projects/" + nm)
    open(nm + ".nc", "wb").write(call("GET", "/io/export/netcdf", raw=True)[1])
    n = pypsa.Network(nm + ".nc")
    n.transformers["phase_shift"] = 0.0
    c = n.pf().converged.values.all()
    print(
        "  pf",
        c,
        {
            b: (
                round(n.buses_t.v_mag_pu.iloc[0][b], 6),
                round(float(np.degrees(n.buses_t.v_ang.iloc[0][b])), 4),
            )
            for b in n.buses.index
        },
    )
