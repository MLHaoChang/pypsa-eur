# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""Same hour, four answers at the PCC: study (reactive dispatch), DGS/lf_bus (Q 0), RAW with a STATCOM (PV bus, +-4)."""

from common import *
import re, io, contextlib

with contextlib.redirect_stdout(io.StringIO()):
    exec(open("t9_vector.py").read())
import pandapower as pp


def sol(net, **k):
    pp.runpp(net, **k)
    return dict(
        pcc_q=round(net.res_ext_grid.q_mvar[0], 2),
        V_DC_MV=round(net.res_bus.vm_pu[net.bus.index[net.bus.name == "DC_MV"][0]], 4),
    )


print("exported net (DGS, lf_bus.csv)", sol(copy.deepcopy(h.net)))
m = copy.deepcopy(h.net)
i = m.sgen.index[m.sgen.name == "ST1"][0]
b0 = m.sgen.at[i, "bus"]
m.sgen.drop(i, inplace=True)
pp.create_gen(m, b0, 0, vm_pu=1.0, max_q_mvar=4, min_q_mvar=-4, name="ST1", sn_mva=4)
print("RAW as PSS/E solves it, limits on", sol(copy.deepcopy(m), enforce_q_lims=True))
print("limits off", sol(m))
print("study", round(R.q_final_mvar, 2))
