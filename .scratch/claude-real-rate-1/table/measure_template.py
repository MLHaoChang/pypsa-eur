# ruff: noqa: UP031, F811, E402
"""
One template through the app's own routes: create, solve, investment case. Env: TID, OUT, KEEP (sizes to hold),
CYCLE_LIFE (cycles to end of life in the wear curve).
"""

import json
import math
import os
import time

import tests.conftest as _c

globals().update({k: v for k, v in vars(_c).items() if not k.startswith("__")})
TID, OUT, KEEP = os.environ["TID"], os.environ["OUT"], os.environ.get("KEEP")
FR = (
    ("generators", "p_nom"),
    ("links", "p_nom"),
    ("storage_units", "p_nom"),
    ("stores", "e_nom"),
    ("lines", "s_nom"),
    ("transformers", "s_nom"),
)


def wait(c, url, busy, limit=3000):
    t = time.time()
    while time.time() - t < limit:
        r = c.get(url).json()
        if r.get("status") not in busy:
            return r
        time.sleep(0.5)
    raise TimeoutError(url)


def ctx():
    from services.pypsa_service import PyPSAService

    got = [c for c in PyPSAService._contexts.values() if len(c.network.buses)]
    assert len(got) == 1, len(got)
    return got[0]


def test_measure(client):
    from routers.simulation import _state

    if os.environ.get(
        "CYCLE_LIFE"
    ):  # another wear curve, in the sizing and the finance step alike
        from services.finance.degradation import GENERIC_LFP

        object.__setattr__(GENERIC_LFP, "cycle_life", float(os.environ["CYCLE_LIFE"]))

    r = client.post(f"/api/projects/from_template/{TID}", params={"name": "t"})
    assert r.status_code in (200, 201), r.text
    out = {"tid": TID, "issues": r.json().get("solver_config_issues")}
    if KEEP:
        n = ctx().network
        old = json.load(open(KEEP))["sizes"]
        for f, nom in FR:
            df = getattr(n, f)
            for a in df.index[df[f"{nom}_extendable"].astype(bool)]:
                v = old[f"{f}:{a}"]
                if v > 1e-6:
                    df.loc[a, [f"{nom}_min", f"{nom}_max"]] = v
                else:
                    df.loc[a, [f"{nom}_min", f"{nom}_max"]] = [
                        0.0,
                        1e-6,
                    ]  # pre-flight refuses a fixed 0
    t = time.time()
    r = client.post("/api/simulation/run")
    assert r.status_code == 200, r.text
    st = wait(client, "/api/simulation/status", ("running", "queued"))
    out["solve_s"] = time.time() - t
    out["status"] = {k: st.get(k) for k in ("status", "condition", "objective")}
    n = ctx().network
    _state = ctx().solver_state
    cfg = _state["solver_config"]
    out["cfg"] = {
        k: getattr(cfg, k, None)
        for k in (
            "discount_rate",
            "inflation_rate",
            "annuity_rate_basis",
            "solver_options",
        )
    }
    out["objective"] = st.get("objective")
    out["sizes"], out["build_year"], out["overnight"], out["unserved_mwh"] = (
        {},
        {},
        {},
        0.0,
    )
    from services.asset_schema.access import upfront_per_unit

    cls = {
        "generators": "Generator",
        "links": "Link",
        "storage_units": "StorageUnit",
        "stores": "Store",
        "lines": "Line",
        "transformers": "Transformer",
    }
    for f, nom in FR:
        df = getattr(n, f)
        ext = df.index[df[f"{nom}_extendable"].astype(bool)]
        if not len(ext):
            continue
        up = upfront_per_unit(n, cls[f])
        for a in ext:
            out["sizes"][f"{f}:{a}"] = float(df.at[a, f"{nom}_opt"])
            out["build_year"][f"{f}:{a}"] = (
                float(df.at[a, "build_year"]) if "build_year" in df else None
            )
            u = float(up[a])
            out["overnight"][f"{f}:{a}"] = None if math.isnan(u) else u
    try:
        from services.solver.battery_wear import charged
    except ImportError:  # before issue 05
        out["wear"] = None
    else:
        out["wear"] = charged(n)
    from services.results.finance_case import short_lived_cells

    out["short_lived"] = short_lived_cells(n, cfg)
    ll = _state.get("last_lost_load")
    out["constant"] = float(getattr(n, "objective_constant", 0) or 0)
    fr = ll.get("lost_load_t") if isinstance(ll, dict) else None
    if fr is not None and len(fr):
        w = n.snapshot_weightings.objective
        e = fr.clip(lower=0).sum(axis=1)
        g = (
            (lambda x: x.groupby(level=0).sum())
            if fr.index.nlevels > 1
            else (lambda x: __import__("pandas").Series({0: x.sum()}))
        )
        out["unserved_by_period"] = {str(k): float(v) for k, v in g(e * w).items()}
        out["shortfall_h_by_period"] = {
            str(k): float(v) for k, v in g(w * (e > 1e-6)).items()
        }
    out["lost_load"] = None if ll is None else str(ll)[:2000]
    if not KEEP:
        r = client.post("/api/results/investment_case", json={})
        if r.status_code == 200:
            r = wait(client, "/api/results/investment_case", ("running",))
            out["ic_status"] = {k: r.get(k) for k in ("status", "error")}
            rep = client.get(
                "/api/results/investment_case/report", params={"detail": "full"}
            ).json()
            json.dump(rep, open(OUT + ".report", "w"))
            p = rep["sections"]["project"].get("payload") or {}
            out["npv"] = {
                k: p.get(k)
                for k in (
                    "project_post_tax_npv",
                    "project_pre_tax_npv",
                    "equity_post_tax_npv",
                    "lifecycle_npv",
                )
            }
            out["gates"] = rep["sections"].get("gates", {}).get("payload")
            out["kpis"] = {
                k: rep.get(k) for k in rep if isinstance(rep.get(k), (int, float))
            }
        else:
            out["ic_status"] = r.text[:600]
    json.dump(out, open(OUT, "w"), indent=1, default=str)
