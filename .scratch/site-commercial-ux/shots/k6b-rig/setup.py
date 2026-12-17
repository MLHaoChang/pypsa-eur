"""
Seed a scratch app-data dir for the K6b shots (SCU04 K6b, sector party templates).

One project, "Edge Site", from the edge fixture through POST /api/io/import/netcdf:
a site with PV (`pv`) and a battery (`bess`) behind the `import` connection, an
`export` Link with an export price series reference, site party "site", an import
tariff and no contracts. IPP drafts a financial PPA against the export price.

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
        net = build_edge_15min()
        net.add("Link", "export", bus0="poc", bus1="grid", p_nom=80.0)
        net.export_to_netcdf(str(nc))
        data = nc.read_bytes()
    r = c.post(
        "/api/library/series",
        json={
            "name": "k6b_export_price",
            "timestamps": [t.isoformat() for t in net.snapshots],
            "values": [60.0] * len(net.snapshots),
            "meta": {"source": "k6b shots"},
        },
    )
    ok(r)
    ref = {
        k: v for k, v in r.json().items() if k in ("id", "version", "hash", "source")
    }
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
                    "export_link": "export",
                    # K6B_NO_EXPORT=1: no export price, so IPP is refused (the refusal shot).
                    **(
                        {}
                        if os.environ.get("K6B_NO_EXPORT")
                        else {"export_price_ref": ref}
                    ),
                }
            },
        )
    )
    ok(c.post("/api/projects/Edge Site", params={"force": True}))
    print("seeded Edge Site")
