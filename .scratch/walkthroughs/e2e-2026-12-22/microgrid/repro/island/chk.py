# ruff: noqa  (audit repro script, run by hand)
import sys

sys.path[:0] = [".", "project_templates"]
import logging
import pathlib
import pypsa

logging.disable(50)
S = pathlib.Path(__file__).parent
import eh_templates as T
from services.adequacy.island_config import validate
from services.solver.island import island_extra_functionality

isl = validate(T.island_config("eh_microgrid"))
print("OUT uc", isl["requirements"].get("linearised_uc"))
n = pypsa.Network(str(S / "eh_microgrid.nc"))
n.storage_units.loc["bess_new", "p_nom_max"] = 1.0
n.generators.loc["diesel_new", "p_nom_max"] = 0.0
print(
    "OUT",
    n.optimize(
        solver_name="highs",
        extra_functionality=island_extra_functionality(isl),
        log_to_console=False,
    ),
)
print(
    "OUT",
    n.storage_units[
        ["p_nom_opt", "p_nom_max", "p_nom_extendable", "p_nom_min"]
    ].to_dict(),
    n._island_facts["events"],
    n.generators_t.p.max().round(2).to_dict(),
)
print("OUT", n.storage_units_t.p.iloc[16:22], n.loads_t.p_set.max(axis=1).iloc[16:22])
