"""
exp-cat 04c: the canvases' Assumed dot reads which assets hold Assumed values, for the whole network at once.

An Assumed value is a provenance stamp with status "default" (the panel's Assumed chip, `isAssumed` in
`catalogue/CatalogueField.tsx`). `provenance.assumed_fields` lists them per class and asset; the route
`GET /api/network/assumed_fields` serves it to the SLD, map and 3D. It only reads: no stamp and no meta key
changes.
"""

from __future__ import annotations

import json

import pypsa

from services.asset_schema import provenance as P

URL = "/api/network/assumed_fields"


def _net() -> pypsa.Network:
    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("Generator", "g1", bus="b")
    n.add("Generator", "g2", bus="b")
    n.add("StorageUnit", "s", bus="b")
    return n


def test_no_stamps_lists_nothing_and_adds_no_meta_key():
    n = _net()
    assert P.assumed_fields(n) == {}
    assert "asset_params" not in n.meta

    class NoMeta:  # an object whose meta is not a dict reads as empty
        meta = None

    assert P.assumed_fields(NoMeta()) == {}


def test_only_default_stamps_count_per_asset_with_sorted_fields():
    n = _net()
    P.record(n, "Generator", "g1", "marginal_cost", status="default", source="pack")
    P.record(n, "Generator", "g1", "capital_cost", status="default", source="pack")
    P.record(n, "Generator", "g1", "p_nom", status="customised")
    P.record(n, "Generator", "g2", "p_nom", status="measured")
    P.record(n, "StorageUnit", "s", "max_hours", status="default")
    assert P.assumed_fields(n) == {
        "Generator": {"g1": ["capital_cost", "marginal_cost"]},
        "StorageUnit": {"s": ["max_hours"]},
    }


def test_an_asset_gone_from_the_network_is_not_listed():
    n = _net()
    P.record(n, "Generator", "g2", "marginal_cost", status="default")
    n.remove("Generator", "g2")
    P.record(n, "Generator", "ghost", "marginal_cost", status="default")
    P.record(n, "NoSuchClass", "x", "f", status="default")
    assert P.assumed_fields(n) == {}


def test_the_route_answers_the_same_and_writes_nothing(client, install_network):
    # The request runs in the test client's own session context, so it is the network it read (`n`) that is
    # compared, as in test_provenance_graph_why.
    n = install_network(_net())
    P.record(n, "Generator", "g1", "marginal_cost", status="default")
    before = json.dumps(n.meta, sort_keys=True, default=str)
    r = client.get(URL)
    assert r.status_code == 200, r.text
    assert r.json() == {"assets": {"Generator": {"g1": ["marginal_cost"]}}}
    assert json.dumps(n.meta, sort_keys=True, default=str) == before
