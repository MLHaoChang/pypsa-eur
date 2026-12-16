"""
Seed a scratch app-data dir with a project holding the K7a contracts (PR #2799).

    PYPSAGUI_APP_DATA_DIR=<dir> python setup.py

Runs the real API in-process (TestClient) against <dir>: imports the backend
tests' edge fixture (build_edge_15min: on-site Generator `pv` on bus `site`, PoC
Link `import`) via POST /api/io/import/netcdf, saves it as a project, then PUTs
/api/simulation/solver_config with a commercial config holding three PPAs, the
party board through PUT /api/simulation/commercial/value_flows, moves `wind` off
site, and saves again. run.sh then starts uvicorn on :8010 on the same dir.

  ppa_solar    eligible: pay_as_produced, fixed, buyer = site, ["pv"], changes_dispatch
  ppa_offsite  seller "Windpark Nord GmbH", not on the party board
  ppa_wind     changes_dispatch on on-site Generator `wind`, which is then moved to the
               grid bus: the stored tick is kept and the rule refuses it (not on site).
               PUT /solver_config refuses to store a tick the LP cannot bind (e.g. a
               baseload PPA), so a refused stored tick is reached by a later network edit.
  ppa_offtake  the site sells to "Offtaker AG" (not on the board): the dispatch rule
               refuses it (site not the buyer); its asset `old_pv` is deleted after the
               save, so the form shows it "not in the network"
  dr_flex      counterparty "grid_operator" (not on the board), loads site_load (and a
               second load `office` to pick from). No stored asset list: PUT /solver_config
               refuses a DR with asset_ids (contract_asset_missing), so the form's
               "takes loads, not assets" row cannot be seeded through the API.
"""

import io
import os
import sys
import tempfile
from pathlib import Path

assert os.environ.get("PYPSAGUI_APP_DATA_DIR"), "set PYPSAGUI_APP_DATA_DIR"
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "pypsa-gui" / "backend"))
os.chdir(sys.path[0])

from app_paths import app_data_dir  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402
from tests.fixtures.investment_case.edge_15min import build_edge_15min  # noqa: E402

NAME = os.environ.get("K7A_SHOTS_PROJECT", "Edge Site")

PPA = {
    "type": "ppa",
    "kind": "pay_as_produced",
    "pricing": "fixed",
    "price": 80.0,
    "tenor_years": 15,
    "buyer": "site",
    "asset_ids": ["pv"],
}
# The party board goes through its own route (PUT /solver_config refuses value_flows).
BOARD = {
    "template": "custom",
    "participants": [
        {"id": "site", "name": "Site", "role": "offtaker"},
        {"id": "developer", "name": "Solar Dev Co", "role": "developer"},
    ],
}
COMMERCIAL = {
    "poc_link": "import",
    "site_party": "site",
    "contracts": [
        {**PPA, "id": "ppa_solar", "seller": "developer", "changes_dispatch": True},
        {
            **PPA,
            "id": "ppa_offsite",
            "seller": "Windpark Nord GmbH",
            "price": 72.0,
            "changes_dispatch": False,
        },
        {
            **PPA,
            "id": "ppa_wind",
            "seller": "developer",
            "asset_ids": ["wind"],
            "price": 65.0,
            "changes_dispatch": True,
        },
        {
            **PPA,
            "id": "ppa_offtake",
            "seller": "site",
            "buyer": "Offtaker AG",
            "price": 60.0,
            "tenor_years": 10,
            "asset_ids": ["wind", "old_pv"],
        },
        {
            "type": "dr",
            "id": "dr_flex",
            "counterparty": "grid_operator",
            "load_ids": ["site_load"],
            "availability_eur_per_mw_year": 1000.0,
            "activation_eur_per_mwh": 100.0,
        },
    ],
}


def ok(resp, code=200):
    assert resp.status_code == code, (
        f"{resp.request.method} {resp.request.url}: {resp.status_code} {resp.text[:500]}"
    )
    return resp


with TestClient(app) as c:
    pw = (app_data_dir() / "dev-admin-password").read_text().strip()
    ok(c.post("/api/auth/login", json={"email": "admin@example.com", "password": pw}))
    from settings import get_settings  # noqa: PLC0415

    c.headers["X-CSRF-Token"] = c.cookies.get(get_settings().csrf_cookie_name)
    c.headers["Origin"] = "http://127.0.0.1:5173"
    with tempfile.TemporaryDirectory() as tmp:
        nc = Path(tmp) / "edge.nc"
        build_edge_15min().export_to_netcdf(str(nc))
        data = nc.read_bytes()
    ok(
        c.post(
            "/api/io/import/netcdf",
            files={"file": ("edge.nc", io.BytesIO(data), "application/x-netcdf")},
        )
    )
    ok(c.post(f"/api/projects/{NAME}", params={"force": True, "rebind": True}))
    ok(
        c.post(
            "/api/network/generators",
            json={"name": "wind", "bus": "site", "carrier": "wind", "p_nom": 10.0},
        ),
        201,
    )
    ok(
        c.post(
            "/api/network/generators",
            json={"name": "old_pv", "bus": "site", "carrier": "solar", "p_nom": 5.0},
        ),
        201,
    )
    ok(
        c.post(
            "/api/network/loads", json={"name": "office", "bus": "site", "p_set": 2.0}
        ),
        201,
    )
    # The board route checks every contract's parties, so the off-board contracts come after it.
    onboard = [
        k
        for k in COMMERCIAL["contracts"]
        if k["id"] not in ("ppa_offsite", "ppa_offtake", "dr_flex")
    ]
    ok(
        c.put(
            "/api/simulation/solver_config",
            json={"commercial": {**COMMERCIAL, "contracts": onboard}},
        )
    )
    digest = ok(c.get("/api/simulation/commercial/value_flows")).json()["digest"]
    ok(
        c.put(
            "/api/simulation/commercial/value_flows",
            json={"value_flows": BOARD},
            headers={"If-Match": digest},
        )
    )
    ok(c.put("/api/simulation/solver_config", json={"commercial": COMMERCIAL}))
    ok(c.put("/api/network/generators/wind", json={"name": "wind", "bus": "grid"}))
    ok(c.delete("/api/network/generators/old_pv"), 204)
    ok(c.post(f"/api/projects/{NAME}", params={"force": True}))
    stored = ok(c.get("/api/simulation/solver_config")).json()["commercial"]
    print(
        NAME,
        [
            (k["id"], k.get("kind"), k.get("seller"), k.get("changes_dispatch"))
            for k in stored["contracts"]
        ],
    )
