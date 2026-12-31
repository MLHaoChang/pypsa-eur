# ruff: noqa  (audit repro script, run by hand)
import json
import time


def dump(tag, o, n=3000):
    print(
        f"[{tag}]",
        (o if isinstance(o, str) else json.dumps(o, default=str))[:n],
        flush=True,
    )


def make(client, tid, body=None):
    r = (
        client.post(
            f"/api/projects/from_template/{tid}", params={"name": "p1"}, json=body
        )
        if body
        else client.post(f"/api/projects/from_template/{tid}", params={"name": "p1"})
    )
    assert r.status_code < 300, r.text[:800]
    j = r.json()
    j["name"] = j["imported"]
    return j


def wait(client, url="/api/results/eh_study", t=600):
    t0 = time.time()
    while True:
        j = client.get(url).json()
        if j.get("status") != "running":
            return j
        if time.time() - t0 > t:
            raise SystemExit("timeout")
        time.sleep(0.3)


def study(client, body=None):
    t0 = time.time()
    r = client.post("/api/results/eh_study", json=body or {})
    assert r.status_code == 200, r.text[:1500]
    j = wait(client)
    print(
        "study s",
        round(time.time() - t0, 1),
        j.get("status"),
        j.get("error"),
        flush=True,
    )
    return j


def loc(client, p):
    r = client.put(
        f"/api/projects/{p}/site-anchor",
        json={"anchor": {"lat": 37.0, "lng": 25.0}, "expected_revision": 0},
    )
    return r.status_code, r.text[:300]
