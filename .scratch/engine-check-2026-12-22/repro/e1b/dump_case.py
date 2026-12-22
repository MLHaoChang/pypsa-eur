# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Solve a template through the API, run the investment case, and pickle network, ledger, finance case and result.

From pypsa-gui/backend: TID=eh_h2_hub OUT=<file>.pkl PYTHONPATH=.:../.. python -m pytest -q -p tests.conftest
--rootdir=. -c pytest.ini <this file>. PATCH holds Python run on `n` and `cfg` before the solve,
AFTER Python run between the solve and the finance case."""
import copy, dataclasses, os, pickle, time
import pytest

TID, OUT = os.environ["TID"], os.environ["OUT"]
COMPONENTS = ("generators", "links", "storage_units", "stores", "loads", "buses", "lines", "transformers", "carriers")


def strip(n):
    out = {"snapshots": n.snapshots.copy(), "w": n.snapshot_weightings.copy(), "periods": list(n.investment_periods),
           "ipw": n.investment_period_weightings.copy(), "objective": getattr(n, "objective", None), "meta": dict(n.meta)}
    for c in COMPONENTS:
        out[c] = getattr(n, c).copy()
        d = getattr(n, c + "_t", None)
        if d is not None:
            out[c + "_t"] = {k: d[k].copy() for k in d if len(d[k].columns)}
    return pickle.loads(pickle.dumps(out))


def plain(x):
    try:
        return pickle.loads(pickle.dumps(x))
    except Exception:  # noqa: BLE001
        return repr(x)[:2000]


@pytest.mark.live_solve
def test_dump(client, session_ctx, session_state, monkeypatch):
    def ok(r):
        assert r.status_code < 300, r.text[:800]
        return r.json()

    def body(r):
        return r.json() if r.status_code == 200 and "json" in r.headers.get("content-type", "") else (r.status_code, r.text[:300])

    def wait(url):
        while (st := client.get(url).json()).get("status") in ("running", "queued"):
            time.sleep(0.2)
        return st

    from services import site_location
    import services.finance.engine as E
    import services.results.value_flows as V
    monkeypatch.setattr(site_location, "active_refusal", lambda *a, **k: None)
    monkeypatch.setattr(site_location, "refusal", lambda *a, **k: None)
    got = {"cases": [], "ledgers": []}
    run_case, ledger = E.run_case, V.value_flow_ledger

    def spy_case(case, *a, **k):
        r = run_case(case, *a, **k)
        got["cases"].append((plain(case), plain(r.operating if hasattr(r, "operating") else r)))
        return r

    def spy_ledger(*a, **k):
        r = ledger(*a, **k)
        if r is not None:
            got["ledgers"].append(plain((r[2], r[3])))
        return r

    monkeypatch.setattr(E, "run_case", spy_case)
    monkeypatch.setattr(V, "value_flow_ledger", spy_ledger)
    ok(client.post(f"/api/projects/from_template/{TID}", params={"name": "Measure"}))
    ok(client.post("/api/projects/Measure"))
    n, cfg = session_ctx(client).network, session_state(client).get("solver_config")
    if os.environ.get("PATCH"):
        exec(os.environ["PATCH"], {"n": n, "cfg": cfg})  # noqa: S102
    out = {"pre": strip(n), "cfg": {k: copy.deepcopy(getattr(cfg, k)) for k in cfg.__dataclass_fields__}}
    t = time.time()
    ok(client.post("/api/simulation/run"))
    out["st"] = wait("/api/simulation/status")
    n = session_ctx(client).network
    out["post"] = strip(n)
    try:
        n.export_to_netcdf(OUT + ".nc")
    except TypeError as exc:  # a commitment solve leaves a flag netCDF cannot hold
        print("not saved:", str(exc)[:80])
    if os.environ.get("AFTER"):  # Python run after the solve, before the finance case
        exec(os.environ["AFTER"], {"n": n, "cfg": session_state(client).get("solver_config")})  # noqa: S102
    q = client.post("/api/results/investment_case", json={})
    out["ic_start"] = (q.status_code, q.text[:600])
    out["ic"] = wait("/api/results/investment_case") if q.status_code < 300 else {"status": "refused at start"}
    q = client.get("/api/results/investment_case/report")
    out["report"] = q.json() if q.status_code == 200 else (q.status_code, q.text[:500])
    out["value_flows"] = body(client.get("/api/results/value_flows"))
    out["billing"] = body(client.get("/api/results/billing"))
    out["cost_breakdown"] = body(client.get("/api/results/cost_breakdown"))
    out["cfe_score"] = body(client.get("/api/results/cfe_score"))
    out["unit_commitment"] = body(client.get("/api/results/unit_commitment"))
    ll = session_state(client).get("last_lost_load")
    out["lost_load"] = plain(ll)
    out.update(got)
    pickle.dump(out, open(OUT, "wb"))
    print(TID, out["st"].get("status"), out["ic"].get("status"), out["ic"].get("error"), len(got["cases"]), round(time.time() - t))
