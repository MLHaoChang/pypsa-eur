# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
import sys, time, contextlib

sys.path.insert(0, "/home/user/pypsa-eur/pypsa-gui/backend")


def wait(client, timeout=60):
    for _ in range(timeout * 10):
        s = client.get("/api/simulation/status").json()
        if s["status"] not in ("running", "solving", "queued"):
            return s
        time.sleep(0.1)
    raise AssertionError(s)


def solve(client, tag="solve"):
    r = client.post("/api/simulation/run", json={})
    if r.status_code >= 300:
        print(tag, "REFUSED", r.status_code, r.text[:300])
        return None
    s = wait(client)
    print(
        f"[{tag}] status={s['status']} condition={s.get('condition')} objective={s.get('objective')}"
    )
    return s


def save(client, name):
    r = client.post(f"/api/projects/{name}")
    assert r.status_code < 300, r.text
    print("[save]", r.status_code)


def row(name):
    from db import session as db
    from db.models import Project

    with db.SessionLocal() as s:
        p = s.query(Project).filter(Project.name == name).first()
        s.expunge(p)
        return p


def opt_state(client, name):
    r = client.get(f"/api/projects/{name}/flow")
    j = r.json()

    def find(o, k):
        if isinstance(o, dict):
            if k in o:
                return o[k]
            for v in o.values():
                x = find(v, k)
                if x is not None:
                    return x
        if isinstance(o, list):
            for v in o:
                x = find(v, k)
                if x is not None:
                    return x

    return (
        find(j, "optimisation")
        if r.status_code == 200
        else (r.status_code, r.text[:200])
    )


def results(client):
    r = client.get("/api/results/generators")
    return r.status_code, {
        k: v for k, v in r.headers.items() if k.startswith("x-results")
    }
