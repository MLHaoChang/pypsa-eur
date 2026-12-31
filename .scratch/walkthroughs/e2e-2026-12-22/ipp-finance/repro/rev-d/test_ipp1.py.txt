from tests.test_ic_sensitivity_e2e import ipp, _solve, _run_case  # noqa
import json
import pandas as pd


def test_a(ipp, session_ctx, seeded_identity):
    client, report, root = ipp
    ctx = session_ctx(client)
    n = ctx.network
    pd.set_option("display.width", 250, "display.max_columns", 40)
    print(
        n.generators[
            [
                "bus",
                "carrier",
                "p_nom_opt",
                "marginal_cost",
                "capital_cost",
                "overnight_cost",
            ]
        ]
    )
    print(
        n.links[
            [
                "bus0",
                "bus1",
                "carrier",
                "p_nom_opt",
                "marginal_cost",
                "capital_cost",
                "overnight_cost",
            ]
        ]
    )
    print(n.stores.T.to_string()[:1500])
    print(n.storage_units.T.to_string()[:3000])
    print(
        {
            k: list(v.columns)
            for k, v in {**n.links_t, **n.generators_t}.items()
            if len(v.columns)
        }
    )
    print(
        n.snapshots[:3],
        len(n.snapshots),
        n.objective,
        n.objective_constant,
        n.snapshot_weightings.iloc[0].to_dict(),
    )
    s = client.get("/api/projects/IPP sensitivities/results-summary").json()
    print("DISPATCH", json.dumps(s["dispatch"])[:1500])
    print("ECON", json.dumps(s["economics"])[:5000])
    c = client.get("/api/projects/IPP sensitivities/compare-state").json()
    print("STATE", c)
    print(
        "STATUS",
        {
            k: v
            for k, v in client.get("/api/simulation/status").json().items()
            if k in ("objective", "status")
        },
    )
    cb = client.get("/api/results/cost_breakdown")
    print("CB", cb.text[:1500])
    cfg = client.get("/api/simulation/solver_config").json()
    print(
        {
            k: v
            for k, v in cfg.items()
            if k not in ("commercial", "finance", "business_case")
        }
    )
    print(json.dumps(cfg["commercial"])[:3500])
    print(json.dumps(cfg["finance"])[:2500])
