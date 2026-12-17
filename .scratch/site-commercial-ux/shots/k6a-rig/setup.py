"""
Seed a scratch app-data dir for the K6a shots (SCU04 K6a, sector party templates).

One project, "Edge Site", from the edge fixture through POST /api/io/import/netcdf:
a site with PV (`pv`) and a battery (`bess`) behind the `import` connection, site
party "site", an import tariff and no contracts. The data centre template then builds
without drafts; C&I drafts a behind-the-meter PPA and a battery service.

run.sh then starts uvicorn on :8010 on the same dir.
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

TARIFF = {
    "id": "t",
    "name": "Business tariff",
    "jurisdiction": "DE",
    "valid_from": "2029-01-01",
    "items": [
        {
            "id": "energy",
            "kind": "energy",
            "unit": "per_kwh",
            "periods": [{"name": "all", "rate": 0.2}],
        }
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
    ok(c.post("/api/projects/Edge Site", params={"force": True, "rebind": True}))
    ok(
        c.put(
            "/api/simulation/solver_config",
            json={
                "commercial": {
                    "poc_link": "import",
                    "site_party": "site",
                    "import_tariff": TARIFF,
                }
            },
        )
    )
    ok(c.post("/api/projects/Edge Site", params={"force": True}))
    print("seeded Edge Site")
