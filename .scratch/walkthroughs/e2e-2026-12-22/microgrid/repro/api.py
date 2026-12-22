# ruff: noqa  (audit repro script, run by hand)
import json
import os

import httpx

B = "http://127.0.0.1:8000"
s = httpx.Client(trust_env=False, timeout=600)
pw = (
    open(os.path.expanduser("~/.local/share/PyPSA Studio/dev-admin-password"))
    .read()
    .strip()
)
r = s.post(B + "/api/auth/login", json={"email": "admin@example.com", "password": pw})
r.raise_for_status()


def call(m, p, **k):
    r = s.request(m, B + p, **k)
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, r.content


def get(p, **k):
    return call("GET", p, **k)


def post(p, j=None, **k):
    return call("POST", p, json=j, **k)


def show(x, n=1500):
    print(
        (json.dumps(x, default=str) if not isinstance(x, (bytes, str)) else str(x))[:n]
    )


s.headers["X-CSRF-Token"] = s.get(B + "/api/auth/me").json()["csrf_token"]


def act(n):
    r = get("/api/projects/" + n)
    return r


def ui():
    """Use the browser's session"""
    s.cookies.clear()
    for c in json.load(
        open(os.path.dirname(os.path.abspath(__file__)) + "/cookies.json")
    ):
        s.cookies.set(c["name"], c["value"], domain=c["domain"], path=c["path"])
    s.headers["X-CSRF-Token"] = s.get(B + "/api/auth/me").json()["csrf_token"]
