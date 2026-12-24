# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
from common import *
from t1_roundtrip import base
from gridspine.handoff.raw_writer import write_raw
from gridspine.ingest.psse_import import read_psse
from gridspine.handoff.dgs_writer import write_dgs
from gridspine.ingest.dgs_import import read_dgs
from gridspine.static.loadflow import run_lf

n = base(shift=30)
lf = run_lf(n)
print("lf_bus angle", lf.bus.va_degree.round(2).to_dict())
p = OUT / "ang.raw"
write_raw(n, p)
m = read_psse([p], {}).network
m.lpf()
m.pf(use_seed=True)
print("RAW angle", np.degrees(m.buses_t.v_ang.iloc[0]).round(2).to_dict())
# >100 MW site: swing machine rating
n = base()
n.load.loc[0, "p_mw"] = 150.0
n.trafo["parallel"] = 4
p = OUT / "big.raw"
write_raw(n, p)
q = OUT / "big.dgs"
write_dgs(n, q)
for t, r in (("RAW", read_psse([p], {})), ("DGS", read_dgs([q]))):
    m = r.network
    g = m.generators
    m.lines["s_nom"] = 1e4
    m.transformers["s_nom_"] = 0
    print(
        t,
        "load",
        m.loads.p_set.sum(),
        "grid p_nom",
        g.p_nom[g.control == "Slack"].tolist(),
        "assumed on grid:",
        [
            str(a.parameter)
            for a in r.report.assumed
            if a.asset in g.index[g.control == "Slack"]
        ],
        "LOPF",
        m.optimize(solver_name="highs", log_to_console=False),
    )
