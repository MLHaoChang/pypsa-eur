# ruff: noqa  (audit repro script, run by hand)
import json
import sys
import warnings

warnings.filterwarnings("ignore")
sys.path[:0] = ["/home/user/pypsa-eur/pypsa-gui/backend", "/home/user/pypsa-eur"]
from project_templates import eh_site
from project_templates import eh_templates as T
from services.adequacy.eh_report import served_energy_mwh_from_network as served
from services.adequacy.metrics import electrical_columns, horizon_years
from services.period_utils import snapshot_weights

ns = {"eh_site": eh_site.build_eh_site()}
for t in ("eh_microgrid", "eh_microgrid_staged", "eh_concentrator_staged"):
    ns[t] = T.BUILDERS[t]()
for t, n in ns.items():
    p = n.get_switchable_as_dense("Load", "p_set")
    w = snapshot_weights(n, "generators")
    el = electrical_columns(n, list(n.loads.index))
    true = float(p[el].mul(w, axis=0).sum().sum())
    print(
        f">> {t}: horizon {horizon_years(n):.0f} y; loads={dict(n.loads.carrier)} ts={list(n.loads_t.p_set.columns)}; served_energy_mwh_from_network={served(n):,.0f} MWh; electrical demand over the horizon={true:,.0f} MWh; ratio {true / served(n):.2f}"
    )
d = json.load(
    open(
        f"{sys.path[0] and '/tmp/claude-0/s/544671803912/scratchpad/rev-reliab'}/site.json"
    )
)["report"]
n = ns["eh_site"]
p = n.get_switchable_as_dense("Load", "p_set")
w = snapshot_weights(n, "generators")
c = d["cost_at_target_eur"]
print(
    ">> eh_site report: cost",
    round(c),
    d["period_basis"],
    "LCOE",
    d["tea"]["lcoe_eur_per_mwh"],
    "; same cost / horizon energy =",
    c / float(p.mul(w, axis=0).sum().sum()),
)
