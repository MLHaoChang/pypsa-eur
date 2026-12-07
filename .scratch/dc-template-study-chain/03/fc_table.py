import queue
import sys
import threading

sys.path.insert(0, ".")
import routers.results as R
from models.flex_archetypes import DataCentreLoadSpec
from project_templates import eh_templates as T
from services.pypsa_service import PyPSAService
from services.results.emissions import compute_emissions
from services.solver_service import SolverConfig, run_simulation


def run(tid, kind, scale=1.0):
    spec = {**T.dc_load_preset(tid), **({"fuel_cell_candidate": kind} if kind else {})}
    n = T.BUILDERS[tid](load_spec=DataCentreLoadSpec.model_validate(spec))
    fc = [x for x in n.generators.index if x.startswith("fuel_cell")]
    n.generators.loc[fc, "marginal_cost"] *= scale
    PyPSAService.set_network(n)
    st, c = run_simulation(
        SolverConfig(),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **k: None,
    )
    co2 = compute_emissions(n, "lopf", result_df=R._result_df)["total_tCO2"]
    mw = sum(float(n.generators.at[g, "p_nom_opt"]) for g in fc)
    print(
        f"| {tid} | {kind or 'off (default)'} | {f'x{scale:g}' if scale != 1 else 'template'} | {st} | {n.objective / 1e6:.4f} | {mw:.2f} | {co2:,.1f} |",
        flush=True,
    )


print(
    "| template | fuel cell | fuel price | status | objective (MEUR) | fuel cell built (MW) | CO2 (t) |"
)
for tid in ("eh_datacenter", "eh_datacenter_staged"):
    for kind in (None, "sofc", "pem"):
        run(tid, kind)
    for kind in ("sofc", "pem"):
        run(tid, kind, 0.1)
