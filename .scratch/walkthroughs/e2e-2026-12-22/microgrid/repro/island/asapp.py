# ruff: noqa  (audit repro script, run by hand)
import sys

sys.path[:0] = [".", "project_templates"]
import logging
import pathlib

logging.disable(50)
S = pathlib.Path(__file__).parent
import eh_templates as T
from services.solver.link_ports import ensure_link_port_frames

n = T.BUILDERS["eh_microgrid"]()
ensure_link_port_frames(n)
print("OUT", n.optimize(solver_name="highs", log_to_console=False))
print(
    "OUT",
    n.storage_units.p_nom_opt.to_dict(),
    n.generators_t.p.iloc[6].round(2).to_dict(),
)
n.export_to_netcdf(str(S / "as_app.nc"))
