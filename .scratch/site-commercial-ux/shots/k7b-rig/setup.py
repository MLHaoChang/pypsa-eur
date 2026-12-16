"""
Seed a scratch app-data dir for the K7b shots (SCU04 K7b, offsite PPA cards).

Two projects, each from the edge fixture through POST /api/io/import/netcdf:

"Edge Site" (the board shows three offsite cards and no card for the others):
  ppa_solar      on-site physical PPA on `pv` (no card)
  cfd_pv         a CfD on `pv` (no card: it stays in 7b)
  vppa_wind      financial (virtual) PPA, Windpark Nord GmbH -> site, on `wind_far`
                 (a generator on the grid bus), against the Library series
                 "de_day_ahead"; the negative-price clause on (the form's default)
  sleeved_wind   sleeved PPA, Windpark Nord GmbH -> site, sleeved by Stadtwerke Nord
                 for 4.5 per MWh
  sleeved_draft  sleeved PPA with no fee, sleeved by "Gone Energie GmbH", who is not
                 on the party board: stored after the board (the board route checks
                 every contract's parties), so the card shows "not set" and the
                 not-on-board chip
"Empty Site": only the on-site PPA: the empty state.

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

PPA = {
    "type": "ppa",
    "kind": "pay_as_produced",
    "pricing": "fixed",
    "price": 80.0,
    "tenor_years": 15,
    "buyer": "site",
    "asset_ids": ["pv"],
}
BOARD = {
    "template": "custom",
    "participants": [
        {"id": "site", "name": "Site", "role": "offtaker"},
        {"id": "developer", "name": "Solar Dev Co", "role": "developer"},
    ],
    "externals": ["Windpark Nord GmbH", "Stadtwerke Nord", "Federal agency"],
}


def ok(resp, code=200):
    assert resp.status_code == code, (
        f"{resp.request.method} {resp.request.url}: {resp.status_code} {resp.text[:500]}"
    )
    return resp


def seed(c, name, contracts, late=()):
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
    ok(c.post(f"/api/projects/{name}", params={"force": True, "rebind": True}))
    ok(
        c.post(
            "/api/network/generators",
            json={"name": "wind_far", "bus": "grid", "carrier": "wind", "p_nom": 20.0},
        ),
        201,
    )
    com = {"poc_link": "import", "site_party": "site"}
    ok(
        c.put(
            "/api/simulation/solver_config",
            json={"commercial": {**com, "contracts": contracts}},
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
    if late:
        ok(
            c.put(
                "/api/simulation/solver_config",
                json={"commercial": {**com, "contracts": [*contracts, *late]}},
            )
        )
    ok(c.post(f"/api/projects/{name}", params={"force": True}))
    stored = ok(c.get("/api/simulation/solver_config")).json()["commercial"]
    print(
        name,
        [(k["id"], k.get("kind"), k.get("settlement")) for k in stored["contracts"]],
    )


with TestClient(app) as c:
    pw = (app_data_dir() / "dev-admin-password").read_text().strip()
    ok(c.post("/api/auth/login", json={"email": "admin@example.com", "password": pw}))
    from settings import get_settings  # noqa: PLC0415

    c.headers["X-CSRF-Token"] = c.cookies.get(get_settings().csrf_cookie_name)
    c.headers["Origin"] = "http://127.0.0.1:5173"
    # The reference covers every snapshot (PUT /solver_config refuses a gap).
    stamps = [t.isoformat() for t in build_edge_15min().snapshots]
    ref = ok(
        c.post(
            "/api/library/series",
            json={
                "name": "de_day_ahead",
                "timestamps": stamps,
                "values": [40.0 + (i % 24) for i in range(len(stamps))],
                "meta": {"description": "DE day-ahead", "unit": "EUR/MWh"},
            },
        )
    ).json()
    ref = {k: ref[k] for k in ("id", "version", "hash", "source") if k in ref}
    onsite = {**PPA, "id": "ppa_solar", "seller": "developer"}
    seed(
        c,
        "Edge Site",
        [
            onsite,
            {
                "type": "cfd",
                "id": "cfd_pv",
                "strike": 70.0,
                "tenor_years": 15,
                "asset_ids": ["pv"],
                "generator_owner": "developer",
                "counterparty": "Federal agency",
                "reference_price": ref,
            },
            {
                **PPA,
                "id": "vppa_wind",
                "seller": "Windpark Nord GmbH",
                "price": 62.0,
                "asset_ids": ["wind_far"],
                "settlement": "financial",
                "reference_price": ref,
            },
            {
                **PPA,
                "id": "sleeved_wind",
                "kind": "sleeved",
                "seller": "Windpark Nord GmbH",
                "price": 68.0,
                "asset_ids": ["wind_far"],
                "sleeving_party": "Stadtwerke Nord",
                "sleeving_fee_eur_per_mwh": 4.5,
            },
        ],
        late=[
            {
                **PPA,
                "id": "sleeved_draft",
                "kind": "sleeved",
                "seller": "Windpark Nord GmbH",
                "price": 66.0,
                "asset_ids": ["wind_far"],
                "sleeving_party": "Gone Energie GmbH",
            },
        ],
    )
    seed(c, "Empty Site", [onsite])
