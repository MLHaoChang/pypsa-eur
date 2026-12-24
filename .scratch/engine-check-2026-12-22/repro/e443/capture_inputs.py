# ruff: noqa: E402
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E4-43, rough check of the templates. capture_inputs.py <backend> <template id> <out.pkl>; simulate_tank.py <dir with tank/*.pkl>"""

import logging
import os
import pickle
import sys
import time
import warnings

B = sys.argv[1]
tid = sys.argv[2]
out = sys.argv[3]
sys.path[:0] = [B, B + "/project_templates", B + "/tests"]
os.chdir(B)
warnings.filterwarnings("ignore")
logging.disable(30)
import project_templates.eh_templates as T
import test_energy_hub_critical_feeder as H
from models import energy_hub as M
from services.adequacy import mc

seen = []
real = mc.mc_adequacy


def spy(i, **k):
    seen.append(("hub", i))
    return real(i, **k)


mc.mc_adequacy = spy
from services.adequacy import mc_zonal

rz = mc_zonal.zonal_mc_adequacy if hasattr(mc_zonal, "zonal_mc_adequacy") else None
if rz:

    def sz(z, **k):
        seen.append(("zonal", z))
        return rz(z, **k)

    mc_zonal.zonal_mc_adequacy = sz
n = T.BUILDERS[tid]()
arch = T.TEMPLATE_META[tid]["recommended_archetype"]
pack = getattr(M, f"default_{arch}_pack")().model_copy(update={"mc_draws": 200})
t = time.time()
rep = H._run_stages(n, pack, ("apply_pack", "ens_solve", "mc_certify", "assemble"))
pay = (
    rep.sections.get("certification") and rep.sections["certification"].payload
) or {}
pickle.dump({"seen": seen, "pay": pay, "lole": rep.mc_lole_h}, open(out, "wb"))
print(
    tid,
    arch,
    round(time.time() - t),
    "calls",
    [s[0] for s in seen],
    "lole",
    rep.mc_lole_h,
    "verdict",
    pay.get("verdict"),
)
