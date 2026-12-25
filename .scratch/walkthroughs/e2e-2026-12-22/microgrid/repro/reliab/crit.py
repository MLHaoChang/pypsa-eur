# ruff: noqa  (audit repro script, run by hand)
import sys
import warnings

warnings.filterwarnings("ignore")
sys.path[:0] = ["/home/user/pypsa-eur/pypsa-gui/backend", "/home/user/pypsa-eur"]
from project_templates import eh_site

n = eh_site.build_eh_site()
p = n.loads_t.p_set
print(p.groupby(level=0).agg(["min", "max"]))
print(n.generators[["bus", "carrier", "p_nom", "p_nom_extendable", "build_year"]])
print(n.links[["bus0", "bus1", "p_nom", "p_max_pu", "p_min_pu", "efficiency"]])
print(n.storage_units[["bus", "p_nom", "p_nom_extendable", "max_hours"]])
from services.period_utils import snapshot_weights

w = snapshot_weights(n, "generators")
print((p.mul(w, axis=0)).groupby(level=0).sum())
from services.adequacy.eh_study import default_stages_for
from services.adequacy.eh_study_runner import _PACK_FACTORY, apply_pack_overrides

pk = apply_pack_overrides(
    _PACK_FACTORY["weak_flexible"](),
    {
        "import_energy_mwh_per_year": 50000,
        "levers": {
            "import_energy": True,
            "import_cap": False,
            "storage_duration": False,
        },
    },
)
print(">> levers", pk.levers, "stages", default_stages_for(pk))
