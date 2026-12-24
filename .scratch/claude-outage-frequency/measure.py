# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""usage: measure.py <backend dir> <out.json> <tid> <draws> <count 0|1>: the table's setup of #3277's builder; count=1 adds the counter to every one-area run."""
import json, logging, os, sys, time, warnings
B = sys.argv[1]
sys.path[:0] = [B, B + "/project_templates", B + "/tests"]
os.chdir(B); warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
import project_templates.eh_templates as T
import test_energy_hub_critical_feeder as H
from models import energy_hub as M
from services.adequacy import mc, mc_zonal
out, tid, draws, on = sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5] == "1"
runs = []
real, zonal = mc._simulate_blocks, mc_zonal.simulate_zonal_blocks
def hub(inputs, **k):
    from services.adequacy import outage_frequency as of
    c = of.Count(); got = real(inputs, count=c, **k)
    runs.append({"kind": "hub", "draws": k["draws"], "certain": any(getattr(u, "certain_outage", False) for u in inputs.units),
        "rows": {str(p[0]): {"events": float(c.draws(p[0], "events")["all_load"].mean()), "hours": float(c.draws(p[0], "hours")["all_load"].mean()),
        "with_one": int((c.draws(p[0], "events")["all_load"] > 0).sum()), "years": float(inputs.weights[p[1]:p[2]].sum() / 8760)} for p in inputs.periods}})
    return got
def two(z, **k):
    runs.append({"kind": "zonal", "draws": k["draws"]}); return zonal(z, **k)
if on:
    mc._simulate_blocks, mc_zonal.simulate_zonal_blocks = hub, two
n = T.BUILDERS[tid](); t = time.time()
pack = getattr(M, f"default_{T.TEMPLATE_META[tid]['recommended_archetype']}_pack")().model_copy(update={"mc_draws": draws})
rep = H._run_stages(n, pack, ("apply_pack", "ens_solve", "mc_certify", "assemble"))
json.dump({"tid": tid, "draws": draws, "runs": runs, "report": rep.model_dump(mode="json"), "s": round(time.time() - t, 1)}, open(out, "w"), default=str)
