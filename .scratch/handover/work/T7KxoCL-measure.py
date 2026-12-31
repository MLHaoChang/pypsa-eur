import json, os, queue, threading, time
import numpy as np, pytest
from tests import test_eh_concentrator_staged as S  # noqa
C, T = S.C, S.T

@pytest.mark.live_solve
def test_measure(reset_backend):
    base = os.environ["BASE"]
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig, run_simulation
    import routers.simulation as sim
    from tests.conftest import install_network_into_backend
    n = C.build_eh_concentrator_staged(T, time_base=base)
    install_network_into_backend(n)
    cfg = SolverConfig(**T.solver_config(S.TID)); sim._state["solver_config"] = cfg
    n = PyPSAService.get_network()
    st = {}; t0 = time.monotonic()
    res = run_simulation(cfg, n, PyPSAService.get_lock(), threading.Event(), queue.SimpleQueue(),
                         state_update=lambda **k: st.update(k))
    out = {"base": base, "res": res, "seconds": time.monotonic() - t0, "hours": len(n.snapshots)}
    n.export_to_netcdf(os.environ["OUT"] + f"/{base}.nc")
    out["objective"] = float(n.objective) + float(getattr(n, "objective_constant", 0) or 0)
    w = n.snapshot_weightings.generators
    per = lambda s: {str(k): float(v) for k, v in s.items()}
    out["sizes"] = {}
    for c, a in (("generators", "p_nom_opt"), ("links", "p_nom_opt"), ("storage_units", "p_nom_opt"), ("stores", "e_nom_opt")):
        df = getattr(n, c)
        ext = df.index[df[a.replace("_opt", "_extendable")]]
        out["sizes"].update({i: float(df.at[i, a]) for i in ext})
    out["gen_energy"] = {g: per(n.generators_t.p[g].mul(w).groupby(level=0).sum()) for g in n.generators_t.p}
    out["carriers"] = n.generators.carrier.to_dict()
    short = [c for c in n.generators_t.p if "shortfall" in n.generators.carrier[c] or "shed" in n.generators.carrier[c].lower()]
    out["lost_hours"] = {g: per((n.generators_t.p[g] > 1e-3).mul(w).groupby(level=0).sum()) for g in short}
    imp = n.links_t.p0["grid_import"]
    cap = n.links_t.p_max_pu["grid_import"] * n.links.at["grid_import", "p_nom"]
    ev = (cap.loc[2027] < C.CONNECTION_MW[2027] - 1e-6)
    out["curtailed_hours_in_2027"] = int(ev.sum())
    out["state"] = {k: st.get(k) for k in ("last_lost_load", "last_process_uc_check", "sizing", "last_solve_settings")}
    json.dump(out, open(os.environ["OUT"] + f"/{base}.json", "w"), indent=1, default=str)
