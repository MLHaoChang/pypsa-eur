# SPDX-License-Identifier: MIT
"""Reference for E5-21: both sides re-solved with sizes fixed and the ageing units at q of their output."""

import os
import pickle
import time

import numpy as np
import pytest

TID = os.environ["TID"]


@pytest.mark.live_solve
def test_truth(client, session_ctx, session_state, monkeypatch):
    import services.results.baseline as B
    import services.results.finance_case as F
    from dump import poll
    from services.pypsa_service import PyPSAService

    CAP = {}
    real = F.build_finance_case

    def spy(n, cfg, fin, **k):
        c = real(n, cfg, fin, **k)
        CAP.update(
            n=n,
            cfg=cfg,
            fin=fin,
            case=c,
            base=k.get("baseline"),
            lost=k.get("lost_load"),
        )
        return c

    monkeypatch.setattr(F, "build_finance_case", spy)
    client.post(f"/api/projects/from_template/{TID}", params={"name": "M"})
    client.post("/api/projects/M")
    client.post("/api/simulation/run")
    st = poll(
        lambda: (lambda b: b if b.get("status") not in ("running", "queued") else None)(
            client.get("/api/simulation/status").json()
        )
    )
    assert st["status"] == "completed", st
    client.post("/api/projects/M", params={"force": True, "rebind": True})
    assert client.post("/api/results/investment_case", json={}).status_code < 300
    rec = poll(
        lambda: (lambda b: b if b.get("status") != "running" else None)(
            client.get("/api/results/investment_case").json()
        )
    )
    assert rec["status"] == "done", rec
    n, cfg, fin, base = CAP["n"], CAP["cfg"], CAP["fin"], CAP["base"]
    age = [
        a
        for a, v in fin.degradation_by_asset.items()
        if v and a in n.generators.index and n.generators.at[a, "marginal_cost"] == 0
    ]
    kept = {a for _c, a in base.plan.kept} if base else set()

    def fixed(net):
        out = []
        for comp, (fr, col) in B._FRAMES.items():
            df = getattr(net, fr)
            if f"{col}_extendable" in df:
                out += [
                    (comp, str(a), float(df.at[a, f"{col}_opt"]) * (1 + 1e-7))
                    for a in df.index[df[f"{col}_extendable"].astype(bool)]
                    if np.isfinite(df.at[a, f"{col}_opt"])
                ]
        return tuple(out)

    q = [1.0]
    orig = B.baseline_network

    def scaled(net, plan, supplies=()):
        b = orig(net, plan, supplies)
        for a in age:
            if a in b.generators_t.p_max_pu:
                b.generators_t.p_max_pu[a] = b.generators_t.p_max_pu[a] * q[0]
            else:
                b.generators.loc[a, "p_max_pu"] *= q[0]
        return b

    monkeypatch.setattr(B, "baseline_network", scaled)

    def cost(net):
        r = {}
        w = net.snapshot_weightings.objective.to_numpy(float)
        mc = net.get_switchable_as_dense("Generator", "marginal_cost")
        pr = net.links_t.get("ic_energy_price")
        for p in F._periods(net):
            m = F._mask(net, p)
            d = {}
            for g in net.generators.index:
                if (
                    g in net.generators_t.p
                    and abs(
                        v := float(
                            (w * net.generators_t.p[g].to_numpy() * mc[g].to_numpy())[
                                m
                            ].sum()
                        )
                    )
                    > 1
                ):
                    d[g] = v
            if pr is not None:
                for l in pr.columns:
                    if (
                        l in net.links_t.p0
                        and abs(
                            v := float(
                                (w * net.links_t.p0[l].to_numpy() * pr[l].to_numpy())[
                                    m
                                ].sum()
                            )
                        )
                        > 1
                    ):
                        d["price:" + l] = v
            r[F._key(p)] = d
        return r

    def lam(net):
        """What the hourly prices say 1 % less output costs, per period."""
        w = net.snapshot_weightings.objective.to_numpy(float)
        mp = net.buses_t.marginal_price
        r = {}
        pu = net.get_switchable_as_dense("Generator", "p_max_pu")
        for p in F._periods(net):
            m = F._mask(net, p)
            r[F._key(p)] = {
                a: 0.01
                * float(
                    (
                        w
                        * np.clip(mp[net.generators.at[a, "bus"]].to_numpy(), 0, None)
                        * pu[a].to_numpy()
                        * float(net.generators.at[a, "p_nom_opt"])
                    )[m].sum()
                )
                for a in age
                if a in net.generators_t.p
                and float(net.generators_t.p[a].to_numpy()[m].sum()) > 1e-6
            }
        return r

    assert session_ctx(client).storage_dir, "no project folder"
    out = {"tid": TID, "age": age, "kept": sorted(kept), "q": {}, "lam_opt": lam(n)}
    for side, net in (("project", n), ("today", base.network if base else None)):
        if net is None:
            continue
        plan = B.BaselinePlan(
            removed=(), kept=(), flags=(), fixed=fixed(net) if side == "project" else ()
        )
        for v in (1.0, 0.98, 0.95, 0.9):
            q[0] = v
            B.clear_cache()
            t = time.time()
            try:
                # The project's folder: without it island_config.json is not found
                # and the reserve rule is dropped without a word.
                ctx = PyPSAService.build_context()
                ctx.storage_dir = session_ctx(client).storage_dir
                with PyPSAService.solving_context(ctx):
                    g = B.solve_baseline(net, cfg, plan)
                out["q"][side, v] = dict(
                    cost=cost(g.network),
                    obj=float(g.network.objective),
                    flags=g.plan.flags,
                    s=time.time() - t,
                )
                if v == 1.0:
                    out["lam_" + side] = lam(g.network)
            except Exception as e:
                out["q"][side, v] = repr(e)[:300]
    pickle.dump(out, open(os.environ["OUT"], "wb"))
