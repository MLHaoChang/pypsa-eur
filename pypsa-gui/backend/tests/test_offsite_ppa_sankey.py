"""A financial PPA never appears in the energy flows chart (SCU04 K7b, issue 17
criterion 2; GK B plan condition 4).

On the solved golden network, a financial PPA on the `solar` generator (whose
energy the chart does draw), with both parties on the party board, leaves the
`/results/energy_flows` payload byte-equal, and no row names the contract, its
parties or "PPA".
"""

from __future__ import annotations

import routers.simulation as sim_router
from tests.golden import fixture as gf

REF = {"id": "px", "version": 1, "hash": "a" * 64, "source": "t"}
COMMERCIAL = {
    "poc_link": "import",
    "contracts": [
        {
            "type": "ppa",
            "id": "vppa_solar",
            "kind": "pay_as_produced",
            "settlement": "financial",
            "price": 50.0,
            "tenor_years": 10,
            "seller": "Solar Seller BV",
            "buyer": "Offtaker AG",
            "asset_ids": ["solar"],
            "reference_price": REF,
        }
    ],
    "value_flows": {
        "participants": [
            {"id": "site", "name": "Site", "role": "site_owner"},
            {"id": "Offtaker AG", "name": "Offtaker AG", "role": "offtaker"},
        ],
        "externals": ["Solar Seller BV"],
    },
}


def _flows(client, period):
    r = client.get("/api/results/energy_flows", params={"period": period})
    assert r.status_code == 200 and r.json()["status"] == "ok"
    return r.json()


def test_a_financial_ppa_leaves_the_energy_flows_unchanged_and_unnamed(
    client, reset_backend
):
    gf.install_golden(gf.solve_golden_network())
    period = gf.GOLDEN_PERIODS[1]
    without = _flows(client, period)
    # The PPA's asset is drawn: the test can see the contract if it leaked in.
    assert any(r["source"] == "solar" for r in without["rows"])
    sim_router._state["solver_config"].commercial = COMMERCIAL
    with_ppa = _flows(client, period)
    assert with_ppa == without
    words = ("vppa_solar", "Solar Seller BV", "Offtaker AG", "PPA")
    for row in with_ppa["rows"]:
        for key in ("source", "via", "destination"):
            assert not any(w in str(row[key]) for w in words), row
