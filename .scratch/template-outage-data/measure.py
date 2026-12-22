# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""usage: measure.py <backend dir> <out.json> <tid> <draws> <stages csv|rbd>"""

import json
import logging
import os
import sys
import time
import warnings

B = sys.argv[1]
sys.path[:0] = [B, B + "/project_templates", B + "/tests"]
os.chdir(B)
warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)
import project_templates.eh_templates as T  # noqa: E402
import test_energy_hub_critical_feeder as H  # noqa: E402
from models import energy_hub as M  # noqa: E402


def main():
    out, tid, draws, stages = sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]
    n = T.BUILDERS[tid]()
    t = time.time()
    r = {"tid": tid, "draws": draws}
    if stages == "rbd":
        from services.adequacy import rbd

        try:
            m = rbd.template_rbd(n)
            r["availability"] = rbd.availability(m.root)
            r["table"] = rbd.rbd_table(m)
        except Exception as e:
            r["error"] = repr(e)
    else:
        arch = T.TEMPLATE_META[tid]["recommended_archetype"]
        pack = getattr(M, f"default_{arch}_pack")()
        pack = pack.model_copy(update={"mc_draws": draws})
        rep = H._run_stages(n, pack, tuple(stages.split(",")))
        r["report"] = rep.model_dump(mode="json")
    r["s"] = round(time.time() - t, 1)
    json.dump(r, open(out, "w"), default=str)
    print(tid, stages, r["s"], r.get("error"))


# The simulation starts worker processes that import this file.
if __name__ == "__main__":
    main()
