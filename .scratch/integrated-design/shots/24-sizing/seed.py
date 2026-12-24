# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa: E402  (the path is set before the app is imported)
"""Seed a scratch app-data dir with the 80 MW import case and run the real campus study. argv: worktree."""

import json
import os
import sys
from pathlib import Path

W = Path(sys.argv[1])
sys.path[:0] = [str(W / "pypsa-gui/backend"), str(W)]
os.chdir(sys.path[0])
import yaml
from app_paths import app_data_dir
from db.models import Project
from db.session import SessionLocal
from fastapi.testclient import TestClient
from main import app
from services import campus_electrical_service as ce
from services.pypsa_service import PyPSAService
from sqlalchemy import select

NAME = "Harbour plant"
import importlib

try:
    site = importlib.import_module("tests.gridspine.test_one_connection_screens").site
except Exception:
    import importlib.util as u

    def load(n):
        s = u.spec_from_file_location(
            "tests.gridspine." + n, W / "tests/gridspine" / (n + ".py")
        )
        m = u.module_from_spec(s)
        sys.modules[s.name] = m
        s.loader.exec_module(m)
        return m

    import types

    t = types.ModuleType("tests")
    t.__path__ = [str(W / "tests")]
    g = types.ModuleType("tests.gridspine")
    g.__path__ = [str(W / "tests/gridspine")]
    sys.modules["tests"] = t
    sys.modules["tests.gridspine"] = g
    one = load("test_one_connection")
    if (W / "tests/gridspine/test_one_connection_screens.py").exists():
        site = load("test_one_connection_screens").site
    else:

        def site(texts, kv=20.0):
            n = one.import_plant(texts, kv)
            n.buses.loc["grid", "eh_sk_mva"] = 2000.0
            return n


n = site(None)
n.name = NAME
PyPSAService.set_network(n)
PyPSAService.set_loaded_project(NAME)


def ok(r, c=(200, 201, 202)):
    assert r.status_code in c, (r.request.url, r.status_code, r.text[:600])
    return r


with TestClient(app) as c:
    pw = (app_data_dir() / "dev-admin-password").read_text().strip()
    ok(c.post("/api/auth/login", json={"email": "admin@example.com", "password": pw}))
    from settings import get_settings

    c.headers["X-CSRF-Token"] = c.cookies.get(get_settings().csrf_cookie_name)
    c.headers["Origin"] = "http://127.0.0.1:5173"
    ok(c.post(f"/api/projects/{NAME}", params={"force": True, "rebind": True}))
    with SessionLocal() as db:
        p = db.execute(select(Project).where(Project.name == NAME)).scalar_one()
        db.expunge(p)
    ce.draft(p)
    f = ce.campus_dir(p) / ce.CAMPUS_FILE
    spec = yaml.safe_load(f.read_text())
    bus = next(
        b for b, e in spec["campus"]["buses"].items() if e.get("pypsa_name") == "poi"
    )
    spec["campus"]["compensation"] = [
        {
            "name": "CAP1",
            "bus": bus,
            "kind": "capacitor_bank",
            "q_mvar": {"value": 10.0, "source": "assumed"},
            "steps": 2,
        }
    ]
    print(json.dumps(spec["campus"].get("transformers"), default=str)[:1500])
    f.write_text(yaml.safe_dump(spec, sort_keys=False))
    from gridspine.templates.grid_codes import load_grid_code

    code = load_grid_code("generic_assumed", raw=True)
    code["harmonic_resonance_clearance_h"] = {
        "value": 0.6,
        "clause": "example clause 7.3",
        "source": "code",
    }
    code["title"] = "Example grid code"
    d = ce.grid_codes_dir(p)
    d.mkdir(parents=True, exist_ok=True)
    (d / "example_code.yaml").write_text(yaml.safe_dump(code))
    ce.run(
        p,
        {"k": 1, "invest": True, "profile": os.environ.get("PROFILE", "example_code")},
    )
    st = ce.get_state(p)
    r = st["results"]
    json.dump(st, open(f"/tmp/t/shots/state-{W.name}.json", "w"), default=str, indent=1)
    print(
        [
            (t["group"], t["adequate"], (t.get("note") or "")[:60])
            for t in r["transformers"]
        ]
    )
    print(
        [
            (x["check"], x["status_as_is"], x["status_with_measures"])
            for x in (r.get("compliance_invested") or r["compliance"])
        ]
    )
    hs = r.get("harmonic_scan") or {}
    print(
        hs.get("error"),
        [
            (x["case"], round(x["h_r"], 2), x["margin_h"], x["verdict"], x["note"])
            for x in hs.get("resonance", [])
        ],
    )
    print((r.get("harmonic_filter") or {}).get("state"))
    print(r["investment"][:0], r.get("unresolved"))

    card = ok(c.get(f"/api/campus-electrical/{NAME}/grid-readiness")).json()
    json.dump(card, open(f"/tmp/t/shots/card-{W.name}.json", "w"), indent=1)
    print([(x["id"], x["verdict"], (x.get("note") or "")[:70]) for x in card["rows"]])
