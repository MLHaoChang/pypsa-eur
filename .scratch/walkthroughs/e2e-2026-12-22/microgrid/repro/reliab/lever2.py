# ruff: noqa  (audit repro script, run by hand)
import queue
import sys
import threading
import warnings

warnings.filterwarnings("ignore")
sys.path[:0] = ["/home/user/pypsa-eur/pypsa-gui/backend", "/home/user/pypsa-eur"]
from project_templates import eh_templates as T
from services.adequacy.levers import apply_lever_scenario
from services.solver_service import SolverConfig, run_simulation

n0 = T.BUILDERS["eh_microgrid"]()
for h in (4.0, 24.0):
    n = n0.copy()
    undo, mut = apply_lever_scenario(n, "storage_duration", value=h)
    print(">>", h, "energy_costed", mut["energy_costed"], mut["autonomy_note"])
    m = {}
    import pypsa

    orig = pypsa.optimization.OptimizationAccessor.__call__

    def spy(self, *a, **k):
        m["cc"] = (
            float(self._n.storage_units.at["bess_new", "capital_cost"])
            if hasattr(self, "_n")
            else float(self.n.storage_units.at["bess_new", "capital_cost"])
        )
        return orig(self, *a, **k)

    pypsa.optimization.OptimizationAccessor.__call__ = spy
    cfg = SolverConfig(
        **{
            k: v
            for k, v in T.solver_config("eh_microgrid").items()
            if k in SolverConfig.__dataclass_fields__
        }
    )
    cfg.ens_cap_permyriad = 5.0
    st = run_simulation(
        cfg,
        n,
        threading.RLock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **k: None,
    )
    pypsa.optimization.OptimizationAccessor.__call__ = orig
    print(
        ">>",
        h,
        st,
        "obj",
        n.objective,
        "cap cost in LP",
        m,
        "p_nom_opt",
        n.storage_units.at["bess_new", "p_nom_opt"],
        "cc after",
        n.storage_units.at["bess_new", "capital_cost"],
    )
