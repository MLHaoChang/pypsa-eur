# SPDX-License-Identifier: MIT
"""One template: create, solve, investment case; everything needed to rebuild it is pickled to $OUT."""

import os
import pickle
import time

import pytest

TID = os.environ["TID"]
OUT = os.environ["OUT"]


def poll(f, t=2400):
    end = time.time() + t
    while time.time() < end:
        g = f()
        if g:
            return g
        time.sleep(0.3)
    raise AssertionError("timed out")


def frames(n):
    out = {
        "snapshots": n.snapshots,
        "w": n.snapshot_weightings.copy(),
        "periods": list(getattr(n, "investment_periods", [])),
        "ipw": n.investment_period_weightings.copy(),
        "objective": getattr(n, "objective", None),
        "obj_const": getattr(n, "objective_constant", None),
        "meta": n.meta,
    }
    for c in (
        "generators",
        "links",
        "storage_units",
        "stores",
        "loads",
        "buses",
        "lines",
    ):
        out[c] = getattr(n, c).copy()
        d = getattr(n, c + "_t")
        out[c + "_t"] = {k: d[k].copy() for k in d if len(d[k].columns)}
    return out


@pytest.mark.live_solve
def test_dump(client, session_ctx, session_state, monkeypatch):
    import services.results.finance_case as F

    CAP = {}
    real = F.build_finance_case

    def spy(n, cfg, fin, **k):
        c = real(n, cfg, fin, **k)
        CAP.update(
            n=n, cfg=cfg, case=c, kw={x: v for x, v in k.items() if x != "result_df"}
        )
        return c

    monkeypatch.setattr(F, "build_finance_case", spy)

    def ok(r):
        assert r.status_code < 300, r.text[:800]
        return r.json()

    N = "Measure"
    ok(client.post(f"/api/projects/from_template/{TID}", params={"name": N}))
    ok(client.post(f"/api/projects/{N}"))
    if os.environ.get("PATCH"):
        n = session_ctx(client).network
        cfg = session_state(client).get("solver_config")
        exec(os.environ["PATCH"], {"n": n, "cfg": cfg})
    ok(client.post("/api/simulation/run"))
    st = poll(
        lambda: (lambda b: b if b.get("status") not in ("running", "queued") else None)(
            client.get("/api/simulation/status").json()
        )
    )
    assert st["status"] == "completed", st
    ok(client.post(f"/api/projects/{N}", params={"force": True, "rebind": True}))
    out = {"tid": TID, "status": st}
    r = client.post("/api/results/investment_case", json={})
    if r.status_code < 300:
        rec = poll(
            lambda: (lambda b: b if b.get("status") != "running" else None)(
                client.get("/api/results/investment_case").json()
            )
        )
        out["ic"] = rec
        if rec["status"] == "done":
            out["report"] = client.get(
                "/api/results/investment_case/report", params={"detail": "full"}
            ).json()
    else:
        out["ic"] = {"refused": r.text}
    if os.environ.get("SENS"):
        q = client.post("/api/results/investment_case/sensitivities", json={})
        out["sens0"] = (q.status_code, q.text[:500])
        if q.status_code < 300:
            out["sens"] = poll(
                lambda: (
                    lambda b: (
                        b if b.get("status") not in ("running", "queued") else None
                    )
                )(client.get("/api/results/investment_case/sensitivities").json())
            )
    for u in (
        "/api/simulation/finance",
        "/api/simulation/commercial",
        "/api/simulation/config",
        "/api/results/economics",
        "/api/results/billing",
    ):
        q = client.get(u)
        out[u] = (
            q.json()
            if q.status_code < 300
            and q.headers.get("content-type", "").startswith("application/json")
            else {"status": q.status_code, "text": q.text[:300]}
        )

    pass
    ctx = session_ctx(client)
    n = CAP.get("n") or ctx.network
    out["net"] = frames(n)
    cfg = CAP.get("cfg")
    out["cfg"] = (
        cfg.model_dump(mode="json")
        if hasattr(cfg, "model_dump")
        else getattr(cfg, "__dict__", None)
    )
    out["lost_load"] = session_state(client).get("last_lost_load")
    out["kw"] = {k: repr(v)[:300] for k, v in CAP.get("kw", {}).items()}
    from services.finance.engine import run_case
    from services.finance.packs.base import load_pack

    case = CAP.get("case")
    if case is not None:
        pack = (
            load_pack(case.inputs.tax_pack_id, as_of=case.inputs.financial_close)
            if case.inputs.tax_pack_id
            else None
        )
        out["case"] = case
        out["result"] = run_case(case, pack)
    for k in list(out):
        try:
            pickle.dumps(out[k])
        except Exception as e:
            out[k] = f"UNPICKLABLE {e!r}"
    pickle.dump(out, open(OUT, "wb"))
