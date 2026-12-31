# ruff: noqa  (audit repro script, run by hand)
from h import *


def st(client, p, tag):
    J = lambda q: q.json() if q.status_code == 200 else {}
    e = J(client.get("/api/results/eh_study"))
    r = J(client.get("/api/results/eh_review"))
    f = client.get(f"/api/projects/{p}/flow").json()
    hk = client.get("/api/results/headline_kpis")
    m = client.get("/api/results/fmea_modes")
    mj = m.json() if m.status_code == 200 else {}
    lv = client.get("/api/results/eh_levers")
    rd = client.get("/api/results/eh_reference_design")
    print(
        f">> {tag}: study={e.get('status')} edited={e.get('edited_since_study')} review_stale={r.get('stale')} rev={r.get('status')} fresh={f.get('freshness')} by={f.get('freshness_by_kind')} hk={hk.status_code} {[(c['id'], c['state'], c.get('value')) for c in (hk.json()['cards'] if hk.status_code == 200 else [])]} fmea={m.status_code},{mj.get('source')},{len(mj.get('modes') or mj.get('rows') or [])} levers={lv.status_code} refdes={rd.status_code}",
        flush=True,
    )


def solve(client):
    r = client.post("/api/simulation/run", json={})
    print(">> run", r.status_code, r.text[:200])
    t = time.time()
    while (
        client.get("/api/simulation/status").json().get("status") in ("running",)
        and time.time() - t < 200
    ):
        time.sleep(0.3)
    print(
        ">> solved",
        {
            k: v
            for k, v in client.get("/api/simulation/status").json().items()
            if k in ("status", "condition", "objective")
        },
    )


def test_f(client):
    p = make(client, "eh_microgrid")["name"]
    print(">>", loc(client, p))
    st(client, p, "created")
    study(client)
    st(client, p, "after study")
    r = client.post(f"/api/projects/{p}")
    print(">> save", r.status_code, r.text[:100])
    st(client, p, "saved")
    solve(client)
    st(client, p, "after solve")
    client.post(f"/api/projects/{p}")
    st(client, p, "saved2")
    j = make2(client)
    st(client, "p2", "other project")
    print(">> act", client.post(f"/api/projects/{p}/activate").status_code)
    st(client, p, "reactivated")
    c = client.get("/api/simulation/solver_config").json()
    r = client.put("/api/simulation/solver_config", json={**c, "target_lole_h": 100.0})
    print(">> goal", r.status_code, r.text[:200])
    st(client, p, "goal 100")
    r = client.put("/api/simulation/solver_config", json={**c, "voll": 9000.0})
    print(">> voll", r.status_code)
    st(client, p, "voll")
    b = client.get("/api/network/loads").json()
    r = client.put(
        f"/api/network/loads/{b[0]['name']}",
        json={**b[0], "p_set": b[0].get("p_set") or 1},
    )
    print(">> load", r.status_code, r.text[:200])
    st(client, p, "load edit")


def make2(client):
    r = client.post("/api/projects/from_template/eh_microgrid", params={"name": "p2"})
    assert r.status_code < 300
