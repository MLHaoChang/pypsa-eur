# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC COH 06: confirming the one site location fills the unset bus coordinates."""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import pytest

from tests.conftest import build_network

pytestmark = pytest.mark.unlocated


def _confirm(client, name, lat=52.52, lng=13.4):
    rev = client.get(f"/api/projects/{name}/site-anchor").json()["revision"]
    return client.put(
        f"/api/projects/{name}/site-anchor",
        json={
            "anchor": {"lat": lat, "lng": lng, "source": "manual", "confirmed": True},
            "expected_revision": rev,
        },
    )


def _open(client, install_network, name="Loc"):
    net = build_network()
    for b in ("B2", "B3"):
        net.add("Bus", b)
    net.buses.loc["B1", ["x", "y"]] = [8.5, 47.1]  # the user placed this one
    install_network(net, name=name)
    r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    r = client.get(f"/api/projects/{name}")  # open it: the network is resident
    assert r.status_code == 200, r.text
    return name


def _coords(client) -> dict:
    rows = client.get("/api/network/buses").json()
    return {b["name"]: (b["x"], b["y"]) for b in rows}


def test_confirming_the_anchor_places_only_the_unset_buses(
    client, install_network, tmp_projects_dir
):
    name = _open(client, install_network)
    assert _coords(client) == {"B1": (8.5, 47.1), "B2": (0.0, 0.0), "B3": (0.0, 0.0)}
    assert _confirm(client, name).status_code == 200
    assert _coords(client) == {
        "B1": (8.5, 47.1),
        "B2": (13.4, 52.52),
        "B3": (13.4, 52.52),
    }


def test_a_draft_anchor_places_nothing(client, install_network, tmp_projects_dir):
    name = _open(client, install_network)
    rev = client.get(f"/api/projects/{name}/site-anchor").json()["revision"]
    r = client.put(
        f"/api/projects/{name}/site-anchor",
        json={
            "anchor": {
                "lat": 52.52,
                "lng": 13.4,
                "source": "manual",
                "confirmed": False,
            },
            "expected_revision": rev,
        },
    )
    assert r.status_code == 200
    assert _coords(client)["B2"] == (0.0, 0.0)


def _blockers(client, name):
    body = client.get(f"/api/projects/{name}/flow").json()
    return [
        i
        for sec in body["sections"]
        for i in sec.get("items", [])
        if i["code"] == "site_location_missing"
    ]


def test_the_blocker_names_the_input_and_clears_with_the_buses_placed(
    client, install_network, tmp_projects_dir
):
    install_network(build_network(), name="Unloc")
    r = client.post("/api/projects/Unloc", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    assert client.get("/api/projects/Unloc").status_code == 200
    [item] = _blockers(client, "Unloc")
    assert item["target"]["field"] == "site_anchor"
    assert item["target"]["component"] is None
    assert _confirm(client, "Unloc").status_code == 200
    # Blocker and the Topology check ("Bus has no location") agree: both clear.
    assert _blockers(client, "Unloc") == []
    assert all(
        b["x"] == 13.4 and b["y"] == 52.52
        for b in client.get("/api/network/buses").json()
    )
